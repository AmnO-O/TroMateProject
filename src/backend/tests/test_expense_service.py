"""Unit tests of ExpenseService (UC01, UC04 sharing, UC05, UC06) with in-memory repositories."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.adapters.vnd_parser import RawExtractionResult
from app.core.config import DurationSettings
from app.db.enums import (
    ApprovalDecision,
    ExpenseStatus,
    MemberRole,
    MemberStatus,
    RejectionReason,
    SourceType,
    SplitType,
    UtilityType,
)
from app.db.models import Category, Expense, ExpenseApproval, ExpenseSplit, Room, RoomMember, User
from app.services import expense_service as module
from app.services.errors import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.services.expense_service import ExpenseEdit, ExpenseService
from app.services.invoice import Invoice

CHAT, HAO, LAN, MINH, STRANGER = -1001, 101, 102, 103, 999
SECRET = "bot-secret"


class FakeRooms:
    def __init__(self, room: Room, categories: list[Category]) -> None:
        self.room, self.categories = room, categories

    async def get_room(self, room_id):
        return self.room if room_id == self.room.id else None

    async def get_room_by_chat_id(self, chat_id, *, for_update=False):
        return self.room if chat_id == self.room.telegram_chat_id else None

    async def get_category(self, category_id):
        return next((c for c in self.categories if c.id == category_id), None)

    async def get_category_by_name(self, room_id, name):
        return next((c for c in self.categories if c.name == name), None)

    async def list_categories(self, room_id):
        return self.categories


class FakeExpenses:
    def __init__(self) -> None:
        self.rows: dict[uuid.UUID, Expense] = {}
        self.jobs: list[SimpleNamespace] = []
        self.lose_race = False

    async def add(self, expense):
        expense.id = expense.id or uuid.uuid4()
        expense.version = expense.version or 1
        expense.content_revision = expense.content_revision or 1
        expense.last_change = expense.last_change or ""
        self.rows[expense.id] = expense
        return expense

    async def get(self, expense_id, *, for_update=False):
        return self.rows.get(expense_id)

    async def invoice_for_period(self, room_id, period):
        return next((e for e in self.rows.values() if e.billing_period == period), None)

    async def list_overdue(self, room_id, now):
        return [
            e
            for e in self.rows.values()
            if e.status == ExpenseStatus.PENDING and e.review_deadline and e.review_deadline <= now
        ]

    async def update_if_version(self, expense_id, version, *, expected_statuses, **values):
        row = self.rows[expense_id]
        if self.lose_race or row.version != version or row.status not in expected_statuses:
            return False
        for name, value in values.items():
            setattr(row, name, value)
        row.version += 1
        return True

    async def replace_splits(self, expense, splits):
        expense.splits = list(splits)

    async def clear_approvals(self, expense_id):
        self.rows[expense_id].approvals = []

    async def upsert_approval(self, *, expense_id, member_id, **values):
        row = self.rows[expense_id]
        others = [a for a in row.approvals if a.member_id != member_id]
        row.approvals = [*others, ExpenseApproval(member_id=member_id, **values)]

    def enqueue(self, expense, kind="card", *, recipient=None, body="", available_at=None):
        self.jobs.append(
            SimpleNamespace(
                id=uuid.uuid4(),
                expense_id=expense.id,
                revision=expense.content_revision,
                kind=kind,
                recipient=recipient,
                body=body,
                available_at=available_at,
                attempts=0,
            )
        )

    async def next_delivery(self, now):
        due = [j for j in self.jobs if j.available_at is None or j.available_at <= now]
        return due[0] if due else None

    async def finish_delivery(self, job):
        self.jobs.remove(job)


class FakeLedger:
    def __init__(self) -> None:
        self.entries: list[Any] = []

    async def append_many(self, entries):
        self.entries.extend(entries)

    async def net_balances(self, room_id):
        net: dict[uuid.UUID, int] = {}
        for entry in self.entries:
            net[entry.member_id] = net.get(entry.member_id, 0) + entry.amount_delta
        return net


class FakeUtilities:
    """Replaces ``UtilityRepository``, which the service builds from the open session."""

    def __init__(self) -> None:
        self.prices: dict[UtilityType, int] = {}
        self.readings: list[tuple[UtilityType, int, str]] = []
        self.duplicate: Expense | None = None

    async def list_settings(self, room_id):
        return [SimpleNamespace(utility_type=k, unit_price=v) for k, v in self.prices.items()]

    async def upsert_setting(self, room_id, utility, *, unit_price):
        self.prices[utility] = unit_price

    async def find_duplicate_utility_bill(self, room_id, kind, period):
        return self.duplicate

    async def advance_reading(self, room_id, kind, reading, period):
        self.readings.append((kind, reading, period))


class World:
    """One room (Hao is Room Rep, Lan, Minh) and a service over in-memory repositories."""

    def __init__(self) -> None:
        self.room = Room(
            id=uuid.uuid4(), telegram_chat_id=CHAT, name="P302", review_timeout_minutes=1440
        )
        self.hao, self.lan, self.minh = (
            self._member(HAO, "Hao", MemberRole.ROOM_REP),
            self._member(LAN, "Lan"),
            self._member(MINH, "Minh"),
        )
        self.room.members = [self.hao, self.lan, self.minh]
        self.categories = {
            name: Category(id=uuid.uuid4(), room_id=self.room.id, name=name, is_archived=False)
            for name in ("Groceries", "Rent", "Other")
        }
        self.rooms = FakeRooms(self.room, list(self.categories.values()))
        self.expenses, self.ledger, self.utilities = FakeExpenses(), FakeLedger(), FakeUtilities()
        self.commits = 0
        self.commit_errors: list[Exception] = []
        self.extractor = AsyncMock()
        self.service = ExpenseService(
            extractor=self.extractor, uow_factory=lambda: self, durations=DurationSettings()
        )
        self._session = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def flush(self):
        return None

    async def commit(self):
        if self.commit_errors:
            raise self.commit_errors.pop()
        self.commits += 1

    def _member(self, telegram_id, name, role=MemberRole.MEMBER):
        user = User(
            id=uuid.uuid4(),
            telegram_user_id=telegram_id,
            display_name=name,
            username=name.lower(),
        )
        return RoomMember(
            id=uuid.uuid4(),
            room_id=self.room.id,
            user_id=user.id,
            user=user,
            role=role,
            status=MemberStatus.ACTIVE,
        )

    async def expense(self, **values) -> Expense:
        """A 300,000đ expense that Hao paid and shared equally."""

        members = (self.hao, self.lan, self.minh)
        defaults = dict(
            room_id=self.room.id,
            category_id=self.categories["Groceries"].id,
            created_by_member_id=self.hao.id,
            payer_member_id=self.hao.id,
            description="Đi chợ",
            total_amount=300_000,
            split_type=SplitType.EQUAL,
            status=ExpenseStatus.PENDING,
            source_type=SourceType.TEXT,
            review_window_minutes=1440,
            review_deadline=datetime.now(UTC) + timedelta(days=1),
            splits=[ExpenseSplit(member_id=m.id, share_amount=100_000) for m in members],
            approvals=[
                ExpenseApproval(
                    member_id=self.hao.id, decision=ApprovalDecision.AGREE, expense_version=1
                )
            ],
        )
        return await self.expenses.add(Expense(**defaults | values))

    async def review(self, expense, user, action, **values):
        arguments = dict(version=expense.version, telegram_chat_id=CHAT) | values
        return await self.service.review(
            expense_id=expense.id, action=action, telegram_user_id=user, **arguments
        )

    def edit(self, **values) -> ExpenseEdit:
        defaults = dict(
            description="Đi chợ",
            total_amount=300_000,
            category_id=self.categories["Groceries"].id,
            payer_id=self.hao.id,
            shares={m.id: 1 for m in self.room.members},
            split_type=SplitType.EQUAL,
        )
        return ExpenseEdit(**defaults | values)

    def balances(self) -> dict[uuid.UUID, int]:
        return {entry.member_id: entry.amount_delta for entry in self.ledger.entries}


@pytest.fixture
def world(monkeypatch) -> World:
    world = World()
    monkeypatch.setattr(module, "UtilityRepository", lambda session: world.utilities)
    return world


def raw(**values) -> RawExtractionResult:
    defaults = dict(
        raw_amount="300k",
        description="Đi chợ",
        payer_hint="sender",
        participant_hints=[],
        split_type="EQUAL",
        custom_splits={},
        category_hint="Groceries",
        source="fallback",
    )
    return RawExtractionResult(**defaults | values)


def message(text="Đi chợ 300k") -> dict[str, Any]:
    return dict(
        telegram_chat_id=CHAT,
        chat_title="P302",
        telegram_user_id=HAO,
        sender_display_name="Hao",
        sender_username="hao",
        text=text,
    )


# --- UC01: draft and share --------------------------------------------------


async def test_draft_is_not_saved_until_it_is_shared(world) -> None:
    world.extractor.extract.return_value = raw()
    draft = await world.service.prepare_expense_draft(**message())
    assert (draft.total_amount, draft.category_name, draft.payer_name) == (
        300_000,
        "Groceries",
        "Hao",
    )
    assert (draft.auto_confirm_eligible, draft.manual_reason) == (True, None)
    assert world.expenses.rows == {}

    now = datetime(2026, 12, 20, tzinfo=UTC)
    created = await world.service.share_expense_draft(draft, card_message_id=7, now=now)
    assert created.status == ExpenseStatus.PENDING
    assert created.review_deadline == now + timedelta(days=1)
    row = world.expenses.rows[created.expense_id]
    assert [(a.member_id, a.decision) for a in row.approvals] == [
        (world.hao.id, ApprovalDecision.AGREE)
    ]
    assert [job.kind for job in world.expenses.jobs] == ["card"]
    assert world.ledger.entries == []


async def test_message_without_an_expense_creates_nothing(world) -> None:
    world.extractor.extract.return_value = None
    assert await world.service.prepare_expense_draft(**message("chào")) is None
    assert await world.service.log_expense_from_text(**message("chào")) is None
    assert world.commits == 0


async def test_departed_members_are_left_out_of_a_new_split(world) -> None:
    world.minh.status = MemberStatus.LEFT_PENDING_SETTLEMENT
    world.extractor.extract.return_value = raw()
    draft = await world.service.prepare_expense_draft(**message())
    assert {s.display_name: s.share_amount for s in draft.splits} == {
        "Hao": 150_000,
        "Lan": 150_000,
    }


async def test_archived_category_falls_back_to_other(world) -> None:
    world.categories["Groceries"].is_archived = True
    world.extractor.extract.return_value = raw()
    assert (await world.service.prepare_expense_draft(**message())).category_name == "Other"
    world.rooms.categories.clear()
    with pytest.raises(NotFoundError):
        await world.service.prepare_expense_draft(**message())


@pytest.mark.parametrize("method", ["prepare_expense_draft", "log_expense_from_text"])
async def test_registration_race_is_retried_once(world, method) -> None:
    world.extractor.extract.return_value = raw()
    race = IntegrityError("INSERT", {}, Exception("duplicate"))
    world.commit_errors = [race]
    assert await getattr(world.service, method)(**message()) is not None
    world.commit_errors = [race, race]
    with pytest.raises(IntegrityError):
        await getattr(world.service, method)(**message())


async def test_sharing_to_an_unknown_room_fails(world) -> None:
    world.extractor.extract.return_value = raw()
    draft = await world.service.prepare_expense_draft(**message())
    world.room.id = uuid.uuid4()
    with pytest.raises(NotFoundError):
        await world.service.share_expense_draft(draft)


async def test_creator_can_turn_off_auto_confirmation(world) -> None:
    world.extractor.extract.return_value = raw()
    created = await world.service.log_expense_from_text(**message(), auto_confirm=False)
    assert (created.review_deadline, created.review_window_minutes) == (None, None)


# --- UC05: agree, reject, cancel --------------------------------------------


async def test_last_agreement_confirms_and_posts_a_balanced_ledger_once(world) -> None:
    expense = await world.expense()
    first = await world.review(expense, LAN, "agree")
    assert (first.status, first.agreed_count, first.voter_count) == (ExpenseStatus.PENDING, 2, 3)
    assert world.ledger.entries == []

    last = await world.review(expense, MINH, "agree")
    assert last.status == ExpenseStatus.CONFIRMED
    assert expense.review_deadline is None and expense.confirmed_at is not None
    assert world.balances() == {
        world.hao.id: 200_000,
        world.lan.id: -100_000,
        world.minh.id: -100_000,
    }
    assert dict(last.balances) == {"Hao": 200_000, "Lan": -100_000, "Minh": -100_000}

    with pytest.raises(ConflictError):
        await world.review(expense, MINH, "agree")
    assert len(world.ledger.entries) == 3


async def test_rejection_disputes_the_expense_and_schedules_a_reminder(world) -> None:
    expense = await world.expense()
    result = await world.review(expense, LAN, "reject", reason=RejectionReason.WRONG_AMOUNT)
    assert result.status == ExpenseStatus.DISPUTED
    assert result.rejection == "Lan: Sai số tiền"
    assert expense.review_deadline is None
    assert [(j.kind, j.recipient) for j in world.expenses.jobs] == [
        ("notice", None),
        ("notice", MINH),
        ("reminder", None),
        ("card", None),
    ]
    assert world.ledger.entries == []


@pytest.mark.parametrize(
    ("reason", "note"),
    [(None, None), (RejectionReason.OTHER, None), (RejectionReason.OTHER, "   ")],
)
async def test_rejection_needs_a_reason(world, reason, note) -> None:
    expense = await world.expense()
    with pytest.raises(ValidationError):
        await world.review(expense, LAN, "reject", reason=reason, note=note)
    assert expense.status == ExpenseStatus.PENDING


async def test_more_reasons_can_be_added_to_a_dispute(world) -> None:
    expense = await world.expense()
    await world.review(expense, LAN, "reject", reason=RejectionReason.WRONG_AMOUNT)
    expense.dispute_reasons = []  # disputes saved before the history column existed
    result = await world.review(
        expense, MINH, "addreason", reason=RejectionReason.OTHER, note=" thiếu bill "
    )
    assert result.rejection == "Lan: Sai số tiền\nMinh: Lý do khác · thiếu bill"
    assert result.status == ExpenseStatus.DISPUTED


async def test_creator_cancels_without_touching_the_ledger(world) -> None:
    expense = await world.expense()
    result = await world.review(expense, HAO, "cancel")
    assert result.status == ExpenseStatus.CANCELLED
    assert expense.cancelled_by_member_id == world.hao.id
    assert world.ledger.entries == []
    assert not (result.can_edit or result.can_cancel or result.can_vote)


@pytest.mark.parametrize(
    ("user", "action"),
    [(LAN, "edit"), (LAN, "cancel"), (HAO, "agree"), (HAO, "reject"), (STRANGER, "refresh")],
)
async def test_actions_are_limited_to_the_right_person(world, user, action) -> None:
    expense = await world.expense()
    with pytest.raises(PermissionDeniedError):
        await world.review(expense, user, action, reason=RejectionReason.DUPLICATE)
    assert (expense.status, expense.version) == (ExpenseStatus.PENDING, 1)


async def test_member_outside_the_split_cannot_vote(world) -> None:
    splits = [ExpenseSplit(member_id=m.id, share_amount=150_000) for m in (world.hao, world.lan)]
    expense = await world.expense(splits=splits)
    with pytest.raises(PermissionDeniedError):
        await world.review(expense, MINH, "agree")
    assert (await world.review(expense, MINH, "refresh")).can_vote is False


async def test_stale_unknown_and_concurrent_votes_are_refused(world) -> None:
    expense = await world.expense()
    with pytest.raises(ConflictError):
        await world.review(expense, LAN, "agree", version=9)
    with pytest.raises(NotFoundError):
        await world.review(expense, LAN, "agree", telegram_chat_id=-5)
    with pytest.raises(NotFoundError):
        await world.review(SimpleNamespace(id=uuid.uuid4(), version=1), LAN, "agree")
    world.expenses.lose_race = True
    with pytest.raises(ConflictError):
        await world.review(expense, LAN, "reject", reason=RejectionReason.DUPLICATE)
    assert world.commits == 0


# --- UC05: edit -------------------------------------------------------------


async def test_edit_clears_votes_and_restarts_the_review(world) -> None:
    expense = await world.expense()
    await world.review(expense, LAN, "agree")
    shares = {world.hao.id: 1, world.lan.id: 1}
    result = await world.review(
        expense, HAO, "edit", edit=world.edit(total_amount=100_001, shares=shares)
    )
    assert (result.status, result.content_revision) == (ExpenseStatus.PENDING, 2)
    assert (result.agreed_count, result.voter_count) == (1, 2)
    # BR05: the payer takes the đồng that cannot be divided.
    assert result.shares == {world.hao.id: 50_001, world.lan.id: 50_000}
    assert result.last_change == "Phiên bản 2: tổng tiền, người tham gia, phần chia"
    notices = [j for j in world.expenses.jobs if j.kind == "notice"]
    assert [(j.recipient, "bỏ khỏi" in j.body) for j in notices] == [(MINH, True)]


async def test_edit_by_ratio_and_to_a_manual_category(world) -> None:
    expense = await world.expense()
    shares = {world.hao.id: 3333, world.lan.id: 3333, world.minh.id: 3334}
    result = await world.review(
        expense,
        HAO,
        "edit",
        edit=world.edit(
            category_id=world.categories["Rent"].id,
            shares=shares,
            split_type=SplitType.CUSTOM_RATIO,
        ),
    )
    assert sum(result.shares.values()) == 300_000
    assert result.ratios == shares
    assert result.review_deadline is None  # BR02: rent always needs manual approval


async def test_edit_to_the_creator_alone_confirms_without_debt(world) -> None:
    expense = await world.expense()
    result = await world.review(expense, HAO, "edit", edit=world.edit(shares={world.hao.id: 1}))
    assert result.status == ExpenseStatus.CONFIRMED
    assert world.ledger.entries == []


@pytest.mark.parametrize(
    "change",
    [
        lambda w: dict(description="  "),
        lambda w: dict(description="x" * 501),
        lambda w: dict(payer_id=w.lan.id),
        lambda w: dict(shares={}),
        lambda w: dict(shares={uuid.uuid4(): 1}),
        lambda w: dict(category_id=uuid.uuid4()),
        lambda w: dict(total_amount=2),
        lambda w: dict(split_type=SplitType.CUSTOM_AMOUNT, shares={w.hao.id: 1, w.lan.id: 299_998}),
        lambda w: dict(split_type=SplitType.CUSTOM_AMOUNT, shares={w.hao.id: 300_000, w.lan.id: 0}),
        lambda w: dict(split_type=SplitType.CUSTOM_RATIO, shares={w.hao.id: 9_999}),
    ],
    ids=[
        "blank description",
        "501 characters",
        "other payer",
        "nobody",
        "outsider",
        "unknown category",
        "below 1đ each",
        "sum differs",
        "zero share",
        "ratio not 100%",
    ],
)
async def test_invalid_edits_change_nothing(world, change) -> None:
    expense = await world.expense()
    with pytest.raises(ValidationError):
        await world.review(expense, HAO, "edit", edit=world.edit(**change(world)))
    assert (expense.version, expense.total_amount, len(expense.splits)) == (1, 300_000, 3)
    assert world.commits == 0


async def test_description_of_500_characters_is_accepted(world) -> None:
    expense = await world.expense()
    await world.review(expense, HAO, "edit", edit=world.edit(description="x" * 500))
    assert len(expense.description) == 500


async def test_shared_invoice_keeps_its_total_and_category(world) -> None:
    expense = await world.expense(
        invoice_details={"period": "2026-12"}, category_id=world.categories["Rent"].id
    )
    rent = world.categories["Rent"].id
    world.minh.status = MemberStatus.LEFT
    for change in (
        dict(category_id=rent),  # Minh has left the room
        dict(category_id=rent, shares={world.hao.id: 1}),
        dict(category_id=rent, shares={world.hao.id: 1, world.lan.id: 1}, total_amount=5),
        dict(shares={world.hao.id: 1, world.lan.id: 1}),
    ):
        with pytest.raises(ValidationError):
            await world.review(expense, HAO, "edit", edit=world.edit(**change))
    assert expense.version == 1


# --- UC06: deadline ---------------------------------------------------------


async def test_overdue_expense_is_confirmed_once_at_its_deadline(world) -> None:
    deadline = datetime.now(UTC) - timedelta(minutes=1)
    expense = await world.expense(review_deadline=deadline)
    later = await world.expense()
    assert await world.service.resolve_room(CHAT, user_id=LAN) == [(expense.id, HAO)]
    assert (expense.status, expense.auto_resolved) == (ExpenseStatus.CONFIRMED, True)
    assert expense.confirmed_at == deadline
    assert later.status == ExpenseStatus.PENDING
    assert sum(entry.amount_delta for entry in world.ledger.entries) == 0
    assert await world.service.resolve_room(CHAT) == []
    assert len(world.ledger.entries) == 3


async def test_resolving_checks_the_room_and_the_caller(world) -> None:
    assert await world.service.resolve_room(-5) == []
    with pytest.raises(PermissionDeniedError):
        await world.service.resolve_room(CHAT, user_id=STRANGER)


async def test_vote_after_the_deadline_confirms_instead(world) -> None:
    expense = await world.expense(review_deadline=datetime.now(UTC) - timedelta(seconds=1))
    with pytest.raises(ConflictError, match="hết hạn"):
        await world.review(expense, LAN, "reject", reason=RejectionReason.DUPLICATE)
    assert expense.status == ExpenseStatus.CONFIRMED
    assert world.commits == 1


async def test_ledger_refuses_splits_that_do_not_add_up(world) -> None:
    expense = await world.expense(
        total_amount=300_001, review_deadline=datetime.now(UTC) - timedelta(seconds=1)
    )
    with pytest.raises(ValidationError):
        await world.service.resolve_room(CHAT)
    assert world.ledger.entries == [] and world.commits == 0
    assert expense.id in world.expenses.rows


# --- UC04: landlord invoice -------------------------------------------------


def invoice(**values) -> Invoice:
    defaults = dict(
        period="2026-12",
        rent=3_000_000,
        electricity=dict(previous=100, current=150, unit_price=3_500),
    )
    return Invoice(**defaults | values)


async def test_invoice_is_shared_only_with_the_token_of_its_preview(world) -> None:
    form = await world.service.review_invoice(CHAT, HAO, None, None, SECRET)
    assert form["members"] == {m.id: m.user.display_name for m in world.room.members}

    preview = await world.service.review_invoice(CHAT, HAO, invoice(), None, SECRET)
    assert preview["total"] == 3_175_000
    assert world.expenses.rows == {}
    with pytest.raises(ConflictError):
        await world.service.review_invoice(
            CHAT, HAO, invoice(rent=1_000_000), preview["token"], SECRET
        )

    shared = await world.service.review_invoice(CHAT, HAO, invoice(), preview["token"], SECRET)
    row = world.expenses.rows[shared["expense_id"]]
    assert (row.status, row.review_deadline) == (ExpenseStatus.PENDING, None)
    assert (row.utility_type, row.billing_period) == (UtilityType.RENT, "2026-12")
    assert world.utilities.prices == {UtilityType.ELECTRICITY: 3_500}

    with pytest.raises(ConflictError):  # one invoice per period
        await world.service.review_invoice(CHAT, HAO, invoice(), None, SECRET)

    await world.review(row, LAN, "agree")
    assert world.utilities.readings == []
    await world.review(row, MINH, "agree")
    assert world.utilities.readings == [(UtilityType.ELECTRICITY, 150, "2026-12")]


async def test_invoice_conflicts_with_a_meter_bill_of_the_period(world) -> None:
    world.utilities.duplicate = await world.expense(description="Tiền điện")
    with pytest.raises(ConflictError, match="Tiền điện"):
        await world.service.review_invoice(CHAT, HAO, invoice(), None, SECRET)


async def test_invoice_needs_the_rent_category(world) -> None:
    world.categories["Rent"].is_archived = True
    with pytest.raises(ValidationError):
        await world.service.review_invoice(CHAT, HAO, invoice(), None, SECRET)


async def test_only_the_active_room_rep_handles_invoices(world) -> None:
    for user in (LAN, STRANGER):
        with pytest.raises(PermissionDeniedError):
            await world.service.review_invoice(CHAT, user, None, None, SECRET)
    world.hao.status = MemberStatus.LEFT
    with pytest.raises(PermissionDeniedError):
        await world.service.save_invoice_tariff(CHAT, HAO, "water", 20_000)


@pytest.mark.parametrize(("utility", "price"), [("gas", 1), ("water", 0), ("water", -1)])
async def test_invalid_tariff_is_refused(world, utility, price) -> None:
    with pytest.raises(ValidationError):
        await world.service.save_invoice_tariff(CHAT, HAO, utility, price)
    assert world.utilities.prices == {}


async def test_tariff_of_one_dong_is_saved(world) -> None:
    await world.service.save_invoice_tariff(CHAT, HAO, "water", 1)
    assert world.utilities.prices == {UtilityType.WATER: 1}


# --- Telegram delivery queue ------------------------------------------------


async def test_card_delivery_is_finished_and_an_old_card_retired(world) -> None:
    assert await world.service.deliver_next(AsyncMock()) is False
    expense = await world.expense()
    await world.service.queue_refresh(expense.id, CHAT, LAN, 55)
    assert expense.card_message_id == 55
    deliver = AsyncMock(return_value=44)
    assert await world.service.deliver_next(deliver) is True
    job, sent, review, chat_id, creator = deliver.await_args.args
    assert (job.kind, sent, review.expense_id, chat_id, creator) == (
        "card",
        expense,
        expense.id,
        CHAT,
        HAO,
    )
    assert [(j.kind, j.recipient) for j in world.expenses.jobs] == [("retire", 44)]


async def test_failed_delivery_is_retried_later(world) -> None:
    expense = await world.expense()
    world.expenses.enqueue(expense)
    job = world.expenses.jobs[0]
    error = RuntimeError("Telegram is down")
    before = datetime.now(UTC)
    assert await world.service.deliver_next(AsyncMock(side_effect=error)) is True
    assert job.attempts == 1 and job in world.expenses.jobs
    assert timedelta(seconds=9) < job.available_at - before < timedelta(seconds=12)
    assert await world.service.deliver_next(AsyncMock()) is False

    job.available_at, error.retry_after = None, 600  # Telegram asks to wait longer
    await world.service.deliver_next(AsyncMock(side_effect=error))
    assert job.available_at - before > timedelta(seconds=599)


async def test_reminder_repeats_while_disputed_and_stops_afterwards(world) -> None:
    expense = await world.expense(status=ExpenseStatus.DISPUTED, review_deadline=None)
    world.expenses.enqueue(expense, "reminder")
    job, deliver = world.expenses.jobs[0], AsyncMock(return_value=None)
    await world.service.deliver_next(deliver)
    assert job.available_at > datetime.now(UTC) + timedelta(days=2, hours=23)
    expense.status, job.available_at = ExpenseStatus.CANCELLED, None
    await world.service.deliver_next(deliver)
    assert deliver.await_count == 1
    assert world.expenses.jobs == []
