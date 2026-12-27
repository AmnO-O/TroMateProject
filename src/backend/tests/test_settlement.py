# ruff: noqa: E402
from __future__ import annotations

import base64
import os

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "123456:TEST_TOKEN")
os.environ.setdefault("TELEGRAM_WEBHOOK_SECRET", "test-secret-0123456789abcdef")
os.environ.setdefault("PUBLIC_BASE_URL", "http://testserver")
os.environ.setdefault("BOT_LIBRARY", "ptb")
os.environ.setdefault("AUTO_SET_WEBHOOK", "false")

import json
import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.adapters.image_store import LocalImageStore
from app.adapters.vietqr import verify_vietqr_crc
from app.api import settlement as settlement_api
from app.core.config import Settings
from app.db.enums import (
    ExpenseStatus,
    LedgerEntryType,
    MemberRole,
    MemberStatus,
    PaymentStatus,
    SourceType,
    SplitType,
)
from app.db.models import (
    Attachment,
    BankAccount,
    Expense,
    LedgerEntry,
    Payment,
    Room,
    RoomMember,
    User,
)
from app.services.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from app.services.settlement_service import SettlementService
from tests.helpers import TEST_BOT_TOKEN, TEST_WEBHOOK_SECRET, base_fields, sign_fields

# 1x1 valid PNG bytes
_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


# ---------------------------------------------------------------------------
# In-memory fake repositories & UnitOfWork for fast isolated unit tests
# ---------------------------------------------------------------------------


class InMemoryStore:
    def __init__(self) -> None:
        self.users: dict[uuid.UUID, User] = {}
        self.rooms: dict[uuid.UUID, Room] = {}
        self.members: dict[uuid.UUID, RoomMember] = {}
        self.bank_accounts: dict[uuid.UUID, BankAccount] = {}
        self.payments: dict[uuid.UUID, Payment] = {}
        self.attachments: dict[uuid.UUID, Attachment] = {}
        self.ledger_entries: list[LedgerEntry] = []
        self.expenses: list[Expense] = []
        self.committed = False
        self._seq = 0

    def next_now(self) -> datetime:
        self._seq += 1
        return datetime(2026, 12, 14, 12, 0, tzinfo=UTC) + timedelta(seconds=self._seq)


class FakeRoomRepo:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    async def get_room(self, room_id: uuid.UUID) -> Room | None:
        return self._store.rooms.get(room_id)

    async def get_room_by_chat_id(
        self, telegram_chat_id: int, *, for_update: bool = False
    ) -> Room | None:
        for room in self._store.rooms.values():
            if room.telegram_chat_id == telegram_chat_id:
                return room
        return None

    async def get_user_by_telegram_id(self, telegram_user_id: int) -> User | None:
        for user in self._store.users.values():
            if user.telegram_user_id == telegram_user_id:
                return user
        return None


class FakeLedgerRepo:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    async def append_many(self, entries) -> list[LedgerEntry]:
        items = list(entries)
        for entry in items:
            if entry.id is None:
                entry.id = uuid.uuid4()
            if entry.created_at is None:
                entry.created_at = datetime.now(UTC)
            self._store.ledger_entries.append(entry)
        return items

    async def net_balances(self, room_id: uuid.UUID) -> dict[uuid.UUID, int]:
        totals: dict[uuid.UUID, int] = defaultdict(int)
        for entry in self._store.ledger_entries:
            if entry.room_id == room_id:
                totals[entry.member_id] += entry.amount_delta
        return {k: v for k, v in totals.items() if v != 0}


class FakePaymentRepo:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store

    async def list_bank_accounts_by_user(self, user_id: uuid.UUID) -> list[BankAccount]:
        accounts = [a for a in self._store.bank_accounts.values() if a.user_id == user_id]
        return sorted(accounts, key=lambda a: (a.created_at, a.id))

    async def get_bank_account(self, bank_account_id: uuid.UUID) -> BankAccount | None:
        return self._store.bank_accounts.get(bank_account_id)

    async def add_bank_account(self, bank_account: BankAccount) -> BankAccount:
        if bank_account.id is None:
            bank_account.id = uuid.uuid4()
        if bank_account.created_at is None:
            bank_account.created_at = self._store.next_now()
        self._store.bank_accounts[bank_account.id] = bank_account
        return bank_account

    async def delete_bank_account(self, bank_account: BankAccount) -> None:
        self._store.bank_accounts.pop(bank_account.id, None)
        for user in self._store.users.values():
            if user.default_bank_account_id == bank_account.id:
                user.default_bank_account_id = None

    async def set_user_default_bank_account(
        self, user_id: uuid.UUID, bank_account_id: uuid.UUID | None
    ) -> None:
        self._store.users[user_id].default_bank_account_id = bank_account_id

    async def add_payment(self, payment: Payment) -> Payment:
        if payment.id is None:
            payment.id = uuid.uuid4()
        if payment.created_at is None:
            payment.created_at = self._store.next_now()
        self._store.payments[payment.id] = payment
        return payment

    async def get_payment(
        self, payment_id: uuid.UUID, *, for_update: bool = False
    ) -> Payment | None:
        return self._store.payments.get(payment_id)

    async def list_in_flight_payments_for_room(self, room_id: uuid.UUID) -> list[Payment]:
        items = [
            p
            for p in self._store.payments.values()
            if p.room_id == room_id
            and p.status in {PaymentStatus.PAID, PaymentStatus.UNDER_REVIEW}
        ]
        return sorted(items, key=lambda p: (p.created_at, p.id))

    async def add_attachment(self, attachment: Attachment) -> Attachment:
        if attachment.id is None:
            attachment.id = uuid.uuid4()
        if attachment.created_at is None:
            attachment.created_at = datetime.now(UTC)
        self._store.attachments[attachment.id] = attachment
        return attachment

    async def get_attachment(self, attachment_id: uuid.UUID) -> Attachment | None:
        return self._store.attachments.get(attachment_id)

    async def count_unconfirmed_expenses(self, room_id: uuid.UUID) -> int:
        return sum(
            1
            for e in self._store.expenses
            if e.room_id == room_id
            and e.status in {ExpenseStatus.PENDING, ExpenseStatus.DISPUTED}
        )


class FakeUoW:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store
        self.rooms = FakeRoomRepo(store)
        self.ledger = FakeLedgerRepo(store)
        self.payments = FakePaymentRepo(store)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def commit(self) -> None:
        self._store.committed = True

    async def flush(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


def _seed_room(store: InMemoryStore, *, chat_id: int = -100302) -> dict[str, RoomMember]:
    hao_user = User(id=uuid.uuid4(), telegram_user_id=101, display_name="Hao", username="hao")
    lan_user = User(id=uuid.uuid4(), telegram_user_id=102, display_name="Lan", username="lan")
    minh_user = User(id=uuid.uuid4(), telegram_user_id=103, display_name="Minh", username="minh")
    for u in (hao_user, lan_user, minh_user):
        u.created_at = datetime.now(UTC)
        store.users[u.id] = u

    room = Room(id=uuid.uuid4(), telegram_chat_id=chat_id, name="P302", members=[])
    room.created_at = datetime.now(UTC)

    hao = RoomMember(
        id=uuid.uuid4(),
        room_id=room.id,
        user_id=hao_user.id,
        role=MemberRole.ROOM_REP,
        status=MemberStatus.ACTIVE,
        joined_at=datetime.now(UTC),
        debt_reminder_stage=0,
        user=hao_user,
    )
    lan = RoomMember(
        id=uuid.uuid4(),
        room_id=room.id,
        user_id=lan_user.id,
        role=MemberRole.MEMBER,
        status=MemberStatus.ACTIVE,
        joined_at=datetime.now(UTC),
        debt_since=datetime.now(UTC) - timedelta(hours=30),
        debt_reminder_stage=1,
        user=lan_user,
    )
    minh = RoomMember(
        id=uuid.uuid4(),
        room_id=room.id,
        user_id=minh_user.id,
        role=MemberRole.MEMBER,
        status=MemberStatus.ACTIVE,
        joined_at=datetime.now(UTC),
        debt_since=datetime.now(UTC) - timedelta(hours=50),
        debt_reminder_stage=2,
        user=minh_user,
    )
    room.members = [hao, lan, minh]
    store.rooms[room.id] = room
    for m in (hao, lan, minh):
        store.members[m.id] = m
    return {"hao": hao, "lan": lan, "minh": minh, "room": room}


def _seed_confirmed_debt(store: InMemoryStore, members: dict[str, RoomMember]) -> None:
    room = members["room"]
    expense_id = uuid.uuid4()
    now = datetime.now(UTC)
    store.ledger_entries.extend(
        [
            LedgerEntry(
                id=uuid.uuid4(),
                room_id=room.id,
                member_id=members["hao"].id,
                entry_type=LedgerEntryType.EXPENSE,
                expense_id=expense_id,
                amount_delta=200_000,
                effective_at=now,
            ),
            LedgerEntry(
                id=uuid.uuid4(),
                room_id=room.id,
                member_id=members["lan"].id,
                entry_type=LedgerEntryType.EXPENSE,
                expense_id=expense_id,
                amount_delta=-100_000,
                effective_at=now,
            ),
            LedgerEntry(
                id=uuid.uuid4(),
                room_id=room.id,
                member_id=members["minh"].id,
                entry_type=LedgerEntryType.EXPENSE,
                expense_id=expense_id,
                amount_delta=-100_000,
                effective_at=now,
            ),
        ]
    )


# ---------------------------------------------------------------------------
# Service unit tests: Bank Accounts
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_bank_account_crud_and_validation() -> None:
    store = InMemoryStore()
    members = _seed_room(store)
    service = SettlementService(uow_factory=lambda: FakeUoW(store))

    assert await service.list_bank_accounts(999999) == []

    with pytest.raises(ValidationError):
        await service.add_bank_account(101, "999999", "0123456789", "NGUYEN VAN HAO")
    with pytest.raises(ValidationError):
        await service.add_bank_account(101, "970436", "123", "NGUYEN VAN HAO")
    with pytest.raises(ValidationError):
        await service.add_bank_account(101, "970436", "0123456789", "   ")

    acc1 = await service.add_bank_account(101, "970436", "0123 456 789", "NGUYEN VAN HAO")
    assert acc1.bank_bin == "970436"
    assert acc1.bank_code == "VCB"
    assert acc1.bank_name == "Vietcombank"
    assert acc1.account_number == "0123456789"
    assert acc1.is_default is True

    acc2 = await service.add_bank_account(
        101, "970407", "19034567890", "NGUYEN VAN HAO", set_default=False
    )
    assert acc2.is_default is False

    accounts = await service.list_bank_accounts(101)
    assert [a.id for a in accounts] == [acc1.id, acc2.id]
    assert [a.is_default for a in accounts] == [True, False]

    # Non-owner cannot set default or delete
    with pytest.raises(PermissionDeniedError):
        await service.set_default_bank_account(102, acc2.id)
    with pytest.raises(PermissionDeniedError):
        await service.delete_bank_account(102, acc1.id)

    updated = await service.set_default_bank_account(101, acc2.id)
    assert updated.is_default is True
    assert members["hao"].user.default_bank_account_id == acc2.id

    await service.delete_bank_account(101, acc2.id)
    assert members["hao"].user.default_bank_account_id is None
    remaining = await service.list_bank_accounts(101)
    assert [a.id for a in remaining] == [acc1.id]
    assert remaining[0].is_default is False


# ---------------------------------------------------------------------------
# Service unit tests: UC07 Settlement Plan + UC08 + UC09 Lifecycle
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_settlement_plan_accounts_for_in_flight_and_unconfirmed_expenses() -> None:
    store = InMemoryStore()
    members = _seed_room(store)
    _seed_confirmed_debt(store, members)
    service = SettlementService(uow_factory=lambda: FakeUoW(store))
    await service.add_bank_account(101, "970436", "0123456789", "NGUYEN VAN HAO")

    room = members["room"]
    # Add 2 unconfirmed expenses (PENDING + DISPUTED) and 1 CONFIRMED expense
    cat_id = uuid.uuid4()
    for status in (ExpenseStatus.PENDING, ExpenseStatus.DISPUTED, ExpenseStatus.CONFIRMED):
        store.expenses.append(
            Expense(
                id=uuid.uuid4(),
                room_id=room.id,
                category_id=cat_id,
                created_by_member_id=members["hao"].id,
                payer_member_id=members["hao"].id,
                description="Test",
                total_amount=50_000,
                split_type=SplitType.EQUAL,
                source_type=SourceType.TEXT,
                status=status,
            )
        )

    plan_before = await service.get_settlement_plan(-100302, 102)
    assert plan_before.unconfirmed_expense_count == 2
    assert plan_before.is_settled is False
    assert len(plan_before.suggested_transfers) == 2
    assert all(t.recipient_has_bank_account is True for t in plan_before.suggested_transfers)

    # Lan creates a PENDING payment -> does NOT reduce suggested_transfers yet
    p_lan = await service.create_payment(-100302, 102, members["hao"].id, 100_000)
    assert p_lan.status == PaymentStatus.PENDING
    assert verify_vietqr_crc(p_lan.vietqr_payload)
    assert "TROMATE P302 LAN TRA HAO" in p_lan.reference_code
    assert "<svg" in p_lan.vietqr_svg

    plan_pending = await service.get_settlement_plan(-100302, 102)
    assert len(plan_pending.pending_payments) == 0
    assert len(plan_pending.suggested_transfers) == 2

    # Lan marks PAID -> in-flight payment hides Lan's transfer so she doesn't double-pay
    await service.mark_paid(p_lan.payment_id, -100302, 102)
    plan_paid = await service.get_settlement_plan(-100302, 102)
    assert len(plan_paid.pending_payments) == 1
    assert plan_paid.pending_payments[0].status == PaymentStatus.PAID
    assert [
        (t.from_member_id, t.to_member_id, t.amount) for t in plan_paid.suggested_transfers
    ] == [(members["minh"].id, members["hao"].id, 100_000)]

    # Partial PAID payment from Minh (60k out of 100k) leaves 40k remaining transfer
    p_minh = await service.create_payment(-100302, 103, members["hao"].id, 60_000)
    await service.mark_paid(p_minh.payment_id, -100302, 103)
    plan_partial = await service.get_settlement_plan(-100302, 103)
    assert len(plan_partial.pending_payments) == 2
    assert [
        (t.from_member_id, t.to_member_id, t.amount) for t in plan_partial.suggested_transfers
    ] == [(members["minh"].id, members["hao"].id, 40_000)]


@pytest.mark.asyncio
async def test_create_payment_requires_recipient_bank_account_af01() -> None:
    store = InMemoryStore()
    members = _seed_room(store)
    _seed_confirmed_debt(store, members)
    service = SettlementService(uow_factory=lambda: FakeUoW(store))

    with pytest.raises(ValidationError) as exc_info:
        await service.create_payment(-100302, 102, members["hao"].id, 100_000)
    assert exc_info.value.code == "RECIPIENT_NO_BANK_ACCOUNT"
    assert "Hao" in exc_info.value.message


@pytest.mark.asyncio
async def test_confirm_received_writes_ledger_and_clears_debt_since(tmp_path: Path) -> None:
    store = InMemoryStore()
    members = _seed_room(store)
    _seed_confirmed_debt(store, members)
    image_store = LocalImageStore(tmp_path)
    service = SettlementService(uow_factory=lambda: FakeUoW(store), image_store=image_store)
    await service.add_bank_account(101, "970436", "0123456789", "NGUYEN VAN HAO")

    # Partial payment from Lan (40k of 100k) with proof image
    p1 = await service.create_payment(-100302, 102, members["hao"].id, 40_000)
    paid1 = await service.mark_paid(
        p1.payment_id, -100302, 102, proof_bytes=_TINY_PNG, proof_content_type="image/png"
    )
    assert paid1.status == PaymentStatus.PAID
    assert paid1.proof_attachment_id is not None
    att = store.attachments[paid1.proof_attachment_id]
    assert await image_store.exists(att.object_key)

    # Payer CANNOT confirm their own payment
    with pytest.raises(PermissionDeniedError):
        await service.confirm_received(p1.payment_id, -100302, 102)
    # Unrelated member CANNOT confirm
    with pytest.raises(PermissionDeniedError):
        await service.confirm_received(p1.payment_id, -100302, 103)

    # Recipient confirms partial payment -> Lan still owes -60k, so debt_since stays set
    confirmed1 = await service.confirm_received(p1.payment_id, -100302, 101)
    assert confirmed1.status == PaymentStatus.RECEIVED
    assert confirmed1.received_at is not None
    assert members["lan"].debt_since is not None
    assert members["lan"].debt_reminder_stage == 1

    # Lan pays remaining 60k -> debt_since & debt_reminder_stage reset!
    p2 = await service.create_payment(-100302, 102, members["hao"].id, 60_000)
    await service.mark_paid(p2.payment_id, -100302, 102)
    await service.confirm_received(p2.payment_id, -100302, 101)

    assert members["lan"].debt_since is None
    assert members["lan"].debt_reminder_stage == 0
    assert members["minh"].debt_since is not None  # Minh still owes 100k

    net = await FakeLedgerRepo(store).net_balances(members["room"].id)
    assert net.get(members["lan"].id, 0) == 0
    assert net.get(members["hao"].id) == 100_000
    assert net.get(members["minh"].id) == -100_000


@pytest.mark.asyncio
async def test_uc08_af03_under_review_tx_ref_confirm_and_cancel() -> None:
    store = InMemoryStore()
    members = _seed_room(store)
    _seed_confirmed_debt(store, members)
    service = SettlementService(uow_factory=lambda: FakeUoW(store))
    await service.add_bank_account(101, "970436", "0123456789", "NGUYEN VAN HAO")

    p1 = await service.create_payment(-100302, 102, members["hao"].id, 100_000)
    await service.mark_paid(p1.payment_id, -100302, 102)

    # Payer cannot mark not received
    with pytest.raises(PermissionDeniedError):
        await service.mark_not_received(p1.payment_id, -100302, 102, note="nope")

    # Recipient marks not received -> UNDER_REVIEW
    under_review = await service.mark_not_received(
        p1.payment_id, -100302, 101, note="Chưa thấy biến động số dư"
    )
    assert under_review.status == PaymentStatus.UNDER_REVIEW
    assert under_review.dispute_note == "Chưa thấy biến động số dư"

    # Recipient cannot submit tx_ref; payer can
    with pytest.raises(PermissionDeniedError):
        await service.submit_transaction_ref(p1.payment_id, -100302, 101, "FT12345")
    with pytest.raises(ValidationError):
        await service.submit_transaction_ref(p1.payment_id, -100302, 102, "   ")

    with_ref = await service.submit_transaction_ref(p1.payment_id, -100302, 102, "FT26348991")
    assert with_ref.transaction_ref == "FT26348991"

    # Recipient confirms UNDER_REVIEW -> RECEIVED
    confirmed = await service.confirm_received(p1.payment_id, -100302, 101)
    assert confirmed.status == PaymentStatus.RECEIVED
    assert members["lan"].debt_since is None

    # Second flow: Minh enters UNDER_REVIEW and then payer/recipient cancels it
    p2 = await service.create_payment(-100302, 103, members["hao"].id, 100_000)
    await service.mark_paid(p2.payment_id, -100302, 103)
    await service.mark_not_received(p2.payment_id, -100302, 101, note="Không thấy")

    # Third party cannot cancel under review
    with pytest.raises(PermissionDeniedError):
        await service.cancel_under_review(p2.payment_id, -100302, 102)

    cancelled = await service.cancel_under_review(
        p2.payment_id, -100302, 103, note="Chuyển nhầm STK"
    )
    assert cancelled.status == PaymentStatus.CANCELLED
    assert cancelled.cancelled_by_member_id == members["minh"].id
    assert cancelled.dispute_note == "Chuyển nhầm STK"

    # Balance returns to unpaid cleanly in settlement plan
    plan = await service.get_settlement_plan(-100302, 103)
    assert plan.pending_payments == ()
    assert [(t.from_member_id, t.to_member_id, t.amount) for t in plan.suggested_transfers] == [
        (members["minh"].id, members["hao"].id, 100_000)
    ]


@pytest.mark.asyncio
async def test_one_debt_is_settled_at_most_once() -> None:
    """SYS-DEF-06: two payments opened for Lan's 100,000 debt cannot both be reported."""

    store = InMemoryStore()
    members = _seed_room(store)
    _seed_confirmed_debt(store, members)
    service = SettlementService(uow_factory=lambda: FakeUoW(store))
    await service.add_bank_account(101, "970436", "0123456789", "NGUYEN VAN HAO")
    hao = members["hao"].id

    first = await service.create_payment(-100302, 102, hao, 100_000)
    second = await service.create_payment(-100302, 102, hao, 100_000)
    partial = await service.create_payment(-100302, 102, hao, 40_000)
    await service.mark_paid(partial.payment_id, -100302, 102)
    with pytest.raises(ConflictError) as exc_info:
        await service.mark_paid(first.payment_id, -100302, 102)
    assert exc_info.value.code == "EXCEEDS_OUTSTANDING_DEBT"
    assert "60,000đ" in exc_info.value.message

    # Once the partial report is withdrawn the whole debt can be paid, but only once.
    await service.cancel_payment_report(partial.payment_id, -100302, 102)
    await service.mark_paid(first.payment_id, -100302, 102)
    for _ in range(2):  # while the first is in flight, then after it is settled
        with pytest.raises(ConflictError) as exc_info:
            await service.mark_paid(second.payment_id, -100302, 102)
        assert exc_info.value.code == "NO_OUTSTANDING_DEBT"
        with pytest.raises(ConflictError):
            await service.create_payment(-100302, 102, hao, 100_000)
        if store.payments[first.payment_id].status == PaymentStatus.PAID:
            await service.confirm_received(first.payment_id, -100302, 101)

    net = await FakeLedgerRepo(store).net_balances(members["room"].id)
    assert net.get(members["lan"].id, 0) == 0 and net[hao] == 100_000


@pytest.mark.asyncio
async def test_payment_must_match_a_debt() -> None:
    """No payment above the debt, to someone who is owed nothing, or from a creditor."""

    store = InMemoryStore()
    members = _seed_room(store)
    _seed_confirmed_debt(store, members)
    service = SettlementService(uow_factory=lambda: FakeUoW(store))
    for payer, recipient, amount in ((102, "hao", 100_001), (102, "minh", 1), (101, "lan", 1)):
        with pytest.raises(ConflictError):
            await service.create_payment(-100302, payer, members[recipient].id, amount)
    assert store.payments == {}


@pytest.mark.asyncio
async def test_wrong_bank_details_and_cancel_payment_report() -> None:
    store = InMemoryStore()
    members = _seed_room(store)
    _seed_confirmed_debt(store, members)
    service = SettlementService(uow_factory=lambda: FakeUoW(store))
    await service.add_bank_account(101, "970436", "0123456789", "NGUYEN VAN HAO")

    # UC09-AF02: wrong bank details cancels PENDING payment
    p1 = await service.create_payment(-100302, 102, members["hao"].id, 100_000)
    wrong = await service.report_wrong_bank_details(p1.payment_id, -100302, 102)
    assert wrong.payment.status == PaymentStatus.CANCELLED
    assert "Hao" in wrong.notice

    # Cannot mark paid after cancelled
    with pytest.raises(ConflictError):
        await service.mark_paid(p1.payment_id, -100302, 102)

    # Cancel accidental PAID click
    p2 = await service.create_payment(-100302, 102, members["hao"].id, 100_000)
    await service.mark_paid(p2.payment_id, -100302, 102)
    with pytest.raises(PermissionDeniedError):
        await service.cancel_payment_report(p2.payment_id, -100302, 101)
    cancelled = await service.cancel_payment_report(p2.payment_id, -100302, 102)
    assert cancelled.status == PaymentStatus.CANCELLED
    assert cancelled.cancelled_by_member_id == members["lan"].id


@pytest.mark.asyncio
async def test_permission_and_validation_guards() -> None:
    store = InMemoryStore()
    members = _seed_room(store)
    service = SettlementService(uow_factory=lambda: FakeUoW(store))
    await service.add_bank_account(101, "970436", "0123456789", "NGUYEN VAN HAO")

    with pytest.raises(NotFoundError):
        await service.get_settlement_plan(-999999, 101)
    with pytest.raises(PermissionDeniedError):
        await service.get_settlement_plan(-100302, 999)
    with pytest.raises(ValidationError):
        await service.create_payment(-100302, 102, members["hao"].id, 0)
    with pytest.raises(ValidationError):
        await service.create_payment(-100302, 101, members["hao"].id, 50_000)
    with pytest.raises(NotFoundError):
        await service.create_payment(-100302, 102, uuid.uuid4(), 50_000)


# ---------------------------------------------------------------------------
# FastAPI Router Integration Tests
# ---------------------------------------------------------------------------


def _make_api_app(service: SettlementService, settings: Settings) -> FastAPI:
    app = FastAPI()
    app.state.settings = settings
    app.state.settlement_service = service
    app.state.bot_engine = AsyncMock()
    app.state.bot_engine.resolve_room = AsyncMock()
    app.include_router(settlement_api.router, prefix="/api/miniapp")
    return app


def _auth_header(tg_user_id: int, chat_id: int | None, settings: Settings) -> dict[str, str]:
    user_json = json.dumps(
        {"id": tg_user_id, "first_name": "Test", "username": f"user_{tg_user_id}"},
        separators=(",", ":"),
    )
    fields = base_fields(
        user=user_json,
        start_param=f"room_{chat_id}" if chat_id is not None else "group",
    )
    return {"X-Telegram-Init-Data": sign_fields(fields, settings.telegram_bot_token)}


@pytest.mark.asyncio
async def test_settlement_api_full_lifecycle(tmp_path: Path) -> None:
    store = InMemoryStore()
    members = _seed_room(store, chat_id=-100302)
    _seed_confirmed_debt(store, members)
    image_store = LocalImageStore(tmp_path)
    service = SettlementService(uow_factory=lambda: FakeUoW(store), image_store=image_store)
    settings = Settings(
        app_env="test",
        public_base_url="http://testserver",
        auto_set_webhook=False,
        bot_library="ptb",
        telegram_bot_token=TEST_BOT_TOKEN,
        telegram_webhook_secret=TEST_WEBHOOK_SECRET,
    )
    app = _make_api_app(service, settings)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        # 1. Public bank catalog
        banks_res = await client.get("/api/miniapp/banks")
        assert banks_res.status_code == 200
        assert any(b["bin"] == "970436" and b["code"] == "VCB" for b in banks_res.json()["banks"])

        # 2. Missing auth -> 401; missing room context -> 400
        assert (await client.get("/api/miniapp/bank-accounts")).status_code == 401
        no_room_res = await client.get(
            "/api/miniapp/settlement-plan", headers=_auth_header(101, None, settings)
        )
        assert no_room_res.status_code == 400
        assert no_room_res.json()["detail"]["code"] == "MISSING_ROOM_CONTEXT"

        # 3. Hao manages bank accounts
        hao_headers = _auth_header(101, -100302, settings)
        add_acc_res = await client.post(
            "/api/miniapp/bank-accounts",
            headers=hao_headers,
            json={
                "bank_bin": "970436",
                "account_number": "0123456789",
                "account_name": "NGUYEN VAN HAO",
                "set_default": True,
            },
        )
        assert add_acc_res.status_code == 200
        acc1_id = add_acc_res.json()["bank_account"]["id"]

        add_acc2_res = await client.post(
            "/api/miniapp/bank-accounts",
            headers=hao_headers,
            json={
                "bank_bin": "970407",
                "account_number": "19034567890",
                "account_name": "NGUYEN VAN HAO",
                "set_default": False,
            },
        )
        acc2_id = add_acc2_res.json()["bank_account"]["id"]
        def2_res = await client.post(
            f"/api/miniapp/bank-accounts/{acc2_id}/default", headers=hao_headers
        )
        assert def2_res.json()["bank_account"]["is_default"] is True
        def1_res = await client.post(
            f"/api/miniapp/bank-accounts/{acc1_id}/default", headers=hao_headers
        )
        assert def1_res.json()["bank_account"]["is_default"] is True
        del_res = await client.delete(
            f"/api/miniapp/bank-accounts/{acc2_id}", headers=hao_headers
        )
        assert del_res.status_code == 200
        list_acc_res = await client.get("/api/miniapp/bank-accounts", headers=hao_headers)
        assert len(list_acc_res.json()["bank_accounts"]) == 1

        # 4. Lan checks settlement plan
        lan_headers = _auth_header(102, -100302, settings)
        plan_res = await client.get("/api/miniapp/settlement-plan", headers=lan_headers)
        assert plan_res.status_code == 200
        plan_body = plan_res.json()
        assert plan_body["settled"] is False
        assert len(plan_body["transfers"]) == 2

        # 5. Lan creates payment & fetches it
        create_res = await client.post(
            "/api/miniapp/payments",
            headers=lan_headers,
            json={"recipient_member_id": str(members["hao"].id), "amount": 100_000},
        )
        assert create_res.status_code == 200
        p1_id = create_res.json()["payment"]["id"]

        get_res = await client.get(f"/api/miniapp/payments/{p1_id}", headers=lan_headers)
        assert get_res.status_code == 200
        assert get_res.json()["payment"]["status"] == "PENDING"

        # 6. Lan marks paid with JSON data-URI base64 proof
        data_uri = f"data:image/png;base64,{base64.b64encode(_TINY_PNG).decode('ascii')}"
        paid_res = await client.post(
            f"/api/miniapp/payments/{p1_id}/paid",
            headers=lan_headers,
            json={"proof_base64": data_uri},
        )
        assert paid_res.status_code == 200
        assert paid_res.json()["payment"]["status"] == "PAID"
        assert paid_res.json()["payment"]["proof_attachment_id"] is not None

        # 7. Hao marks not received -> Lan submits tx-ref -> Hao confirms
        not_recv_res = await client.post(
            f"/api/miniapp/payments/{p1_id}/not-received",
            headers=hao_headers,
            json={"note": "Đợi kiểm tra"},
        )
        assert not_recv_res.status_code == 200
        assert not_recv_res.json()["payment"]["status"] == "UNDER_REVIEW"

        tx_res = await client.post(
            f"/api/miniapp/payments/{p1_id}/tx-ref",
            headers=lan_headers,
            json={"transaction_ref": "FT998877"},
        )
        assert tx_res.status_code == 200
        assert tx_res.json()["payment"]["transaction_ref"] == "FT998877"

        confirm_res = await client.post(
            f"/api/miniapp/payments/{p1_id}/confirm", headers=hao_headers
        )
        assert confirm_res.status_code == 200
        assert confirm_res.json()["payment"]["status"] == "RECEIVED"

        # 8. Minh marks paid with multipart/form-data proof upload & cancels
        minh_headers = _auth_header(103, -100302, settings)
        p2_res = await client.post(
            "/api/miniapp/payments",
            headers=minh_headers,
            json={"recipient_member_id": str(members["hao"].id), "amount": 100_000},
        )
        p2_id = p2_res.json()["payment"]["id"]

        multipart_res = await client.post(
            f"/api/miniapp/payments/{p2_id}/paid",
            headers=minh_headers,
            files={"proof": ("receipt.png", _TINY_PNG, "image/png")},
        )
        assert multipart_res.status_code == 200
        assert multipart_res.json()["payment"]["status"] == "PAID"
        assert multipart_res.json()["payment"]["proof_attachment_id"] is not None

        cancel_res = await client.post(
            f"/api/miniapp/payments/{p2_id}/cancel", headers=minh_headers
        )
        assert cancel_res.status_code == 200
        assert cancel_res.json()["payment"]["status"] == "CANCELLED"

        # 9. Minh reports wrong bank details on a fresh PENDING payment
        p3_res = await client.post(
            "/api/miniapp/payments",
            headers=minh_headers,
            json={"recipient_member_id": str(members["hao"].id), "amount": 100_000},
        )
        p3_id = p3_res.json()["payment"]["id"]
        wrong_res = await client.post(
            f"/api/miniapp/payments/{p3_id}/wrong-bank", headers=minh_headers
        )
        assert wrong_res.status_code == 200
        assert wrong_res.json()["payment"]["status"] == "CANCELLED"
        assert "Hao" in wrong_res.json()["notice"]

        # 10. Invalid base64 returns 422
        p4_res = await client.post(
            "/api/miniapp/payments",
            headers=minh_headers,
            json={"recipient_member_id": str(members["hao"].id), "amount": 100_000},
        )
        p4_id = p4_res.json()["payment"]["id"]
        bad_b64 = await client.post(
            f"/api/miniapp/payments/{p4_id}/paid",
            headers=minh_headers,
            json={"proof_base64": "not-valid-base64!!!", "proof_content_type": "image/png"},
        )
        assert bad_b64.status_code == 422
