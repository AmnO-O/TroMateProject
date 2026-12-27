from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.adapters.image_store import LocalImageStore
from app.adapters.vietqr import verify_vietqr_crc
from app.db.enums import ExpenseStatus, LedgerEntryType, PaymentStatus
from app.db.models import LedgerEntry
from app.repositories.payment_repository import PaymentRepository
from app.services.errors import ConflictError, PermissionDeniedError, ValidationError
from app.services.settlement_service import SettlementService
from tests.db.conftest import pytestmark  # noqa: F401
from tests.db.helpers import CHAT_ID, make_expense, make_room

_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


async def _seed_confirmed_balances(uow_factory, room) -> None:
    expense = await make_expense(uow_factory, room, total=300_000, status=ExpenseStatus.PENDING)
    now = datetime.now(UTC)
    async with uow_factory() as uow:
        db_expense = await uow.expenses.get(expense.id)
        db_expense.status = ExpenseStatus.CONFIRMED
        db_expense.confirmed_at = now
        await uow.ledger.append_many(
            (
                LedgerEntry(
                    room_id=room.room_id,
                    member_id=room.rep.member_id,
                    entry_type=LedgerEntryType.EXPENSE,
                    expense_id=expense.id,
                    amount_delta=200_000,
                    effective_at=now,
                ),
                LedgerEntry(
                    room_id=room.room_id,
                    member_id=room.lan.member_id,
                    entry_type=LedgerEntryType.EXPENSE,
                    expense_id=expense.id,
                    amount_delta=-100_000,
                    effective_at=now,
                ),
                LedgerEntry(
                    room_id=room.room_id,
                    member_id=room.minh.member_id,
                    entry_type=LedgerEntryType.EXPENSE,
                    expense_id=expense.id,
                    amount_delta=-100_000,
                    effective_at=now,
                ),
            )
        )
        lan = await uow.rooms.get_member(room.lan.member_id)
        minh = await uow.rooms.get_member(room.minh.member_id)
        lan.debt_since = now - timedelta(hours=30)
        lan.debt_reminder_stage = 1
        minh.debt_since = now - timedelta(hours=50)
        minh.debt_reminder_stage = 2
        await uow.commit()


async def test_bank_account_crud_in_db(uow_factory) -> None:
    await make_room(uow_factory)
    service = SettlementService(uow_factory)

    acc1 = await service.add_bank_account(1, "970436", "0123456789", "NGUYEN VAN HAO")
    acc2 = await service.add_bank_account(
        1, "970407", "19034567890", "NGUYEN VAN HAO", set_default=False
    )

    listed = await service.list_bank_accounts(1)
    assert [(a.id, a.is_default) for a in listed] == [(acc1.id, True), (acc2.id, False)]

    await service.set_default_bank_account(1, acc2.id)
    await service.delete_bank_account(1, acc2.id)

    remaining = await service.list_bank_accounts(1)
    assert [(a.id, a.is_default) for a in remaining] == [(acc1.id, False)]


async def test_full_settlement_lifecycle_with_proof_and_ledger_in_db(
    uow_factory, tmp_path: Path
) -> None:
    room = await make_room(uow_factory)
    await _seed_confirmed_balances(uow_factory, room)
    # Add 1 PENDING and 1 DISPUTED expense to verify unconfirmed_expense_count (UC07-AF04)
    await make_expense(uow_factory, room, total=60_000, status=ExpenseStatus.PENDING)
    await make_expense(uow_factory, room, total=30_000, status=ExpenseStatus.DISPUTED)

    image_store = LocalImageStore(tmp_path)
    service = SettlementService(uow_factory, image_store=image_store)

    # UC09-AF01: missing recipient bank account raises ValidationError
    with pytest.raises(ValidationError) as exc_info:
        await service.create_payment(CHAT_ID, 2, room.rep.member_id, 100_000)
    assert exc_info.value.code == "RECIPIENT_NO_BANK_ACCOUNT"

    await service.add_bank_account(1, "970436", "0123456789", "NGUYEN VAN HAO")

    plan_initial = await service.get_settlement_plan(CHAT_ID, 2)
    assert plan_initial.unconfirmed_expense_count == 2
    assert len(plan_initial.suggested_transfers) == 2

    # Lan creates payment -> marks paid with proof
    p_lan = await service.create_payment(CHAT_ID, 2, room.rep.member_id, 100_000)
    assert verify_vietqr_crc(p_lan.vietqr_payload)

    paid_lan = await service.mark_paid(
        p_lan.payment_id,
        CHAT_ID,
        2,
        proof_bytes=_TINY_PNG,
        proof_content_type="image/png",
    )
    assert paid_lan.status == PaymentStatus.PAID
    assert paid_lan.proof_attachment_id is not None

    async with uow_factory() as uow:
        attachment = await PaymentRepository(uow._require_session()).get_attachment(
            paid_lan.proof_attachment_id
        )
        assert attachment is not None
        assert await image_store.exists(attachment.object_key)

    # Plan hides Lan's in-flight transfer while keeping ledger balance unchanged
    plan_in_flight = await service.get_settlement_plan(CHAT_ID, 2)
    assert len(plan_in_flight.pending_payments) == 1
    assert [
        (t.from_member_id, t.to_member_id, t.amount)
        for t in plan_in_flight.suggested_transfers
    ] == [(room.minh.member_id, room.rep.member_id, 100_000)]

    # Only recipient can confirm
    with pytest.raises(PermissionDeniedError):
        await service.confirm_received(p_lan.payment_id, CHAT_ID, 2)

    confirmed = await service.confirm_received(p_lan.payment_id, CHAT_ID, 1)
    assert confirmed.status == PaymentStatus.RECEIVED

    async with uow_factory() as uow:
        lan_member = await uow.rooms.get_member(room.lan.member_id)
        minh_member = await uow.rooms.get_member(room.minh.member_id)
        net = await uow.ledger.net_balances(room.room_id)
        assert net[room.lan.member_id] == 0
        assert net[room.rep.member_id] == 100_000
        assert lan_member.debt_since is None
        assert lan_member.debt_reminder_stage == 0
        assert minh_member.debt_since is not None
        assert minh_member.debt_reminder_stage == 2


async def test_uc08_af03_and_uc09_af02_in_db(uow_factory) -> None:
    room = await make_room(uow_factory)
    await _seed_confirmed_balances(uow_factory, room)
    service = SettlementService(uow_factory)
    await service.add_bank_account(1, "970436", "0123456789", "NGUYEN VAN HAO")

    # UC09-AF02: wrong bank details cancels PENDING payment
    p_wrong = await service.create_payment(CHAT_ID, 3, room.rep.member_id, 100_000)
    wrong_notice = await service.report_wrong_bank_details(p_wrong.payment_id, CHAT_ID, 3)
    assert wrong_notice.payment.status == PaymentStatus.CANCELLED
    with pytest.raises(ConflictError):
        await service.mark_paid(p_wrong.payment_id, CHAT_ID, 3)

    # UC08-AF03: PAID -> UNDER_REVIEW -> tx_ref -> CANCELLED
    p_review = await service.create_payment(CHAT_ID, 3, room.rep.member_id, 100_000)
    await service.mark_paid(p_review.payment_id, CHAT_ID, 3)
    await service.mark_not_received(p_review.payment_id, CHAT_ID, 1, note="Chưa nhận được")
    with_ref = await service.submit_transaction_ref(p_review.payment_id, CHAT_ID, 3, "FT123456")
    assert with_ref.status == PaymentStatus.UNDER_REVIEW
    assert with_ref.transaction_ref == "FT123456"

    cancelled = await service.cancel_under_review(
        p_review.payment_id, CHAT_ID, 1, note="Xác nhận không có giao dịch"
    )
    assert cancelled.status == PaymentStatus.CANCELLED

    plan = await service.get_settlement_plan(CHAT_ID, 3)
    assert plan.pending_payments == ()
    assert len(plan.suggested_transfers) == 2


@pytest.mark.parametrize("confirm_first", [False, True])
async def test_concurrent_reports_settle_a_debt_once(uow_factory, confirm_first: bool) -> None:
    """SYS-DEF-06: reports racing each other, or a confirmation, never cover one debt twice."""

    room = await make_room(uow_factory)
    await _seed_confirmed_balances(uow_factory, room)
    service = SettlementService(uow_factory)
    await service.add_bank_account(1, "970436", "0123456789", "NGUYEN VAN HAO")
    payments = [
        await service.create_payment(CHAT_ID, 2, room.rep.member_id, 100_000) for _ in range(4)
    ]
    racing = [service.mark_paid(p.payment_id, CHAT_ID, 2) for p in payments[1:]]
    if confirm_first:
        await service.mark_paid(payments[0].payment_id, CHAT_ID, 2)
        racing.append(service.confirm_received(payments[0].payment_id, CHAT_ID, 1))
    results = await asyncio.gather(*racing, return_exceptions=True)
    assert sum(not isinstance(r, Exception) for r in results) == 1
    assert all(isinstance(r, ConflictError) for r in results if isinstance(r, Exception))

    plan = await service.get_settlement_plan(CHAT_ID, 2)
    for payment in plan.pending_payments:
        await service.confirm_received(payment.payment_id, CHAT_ID, 1)
    async with uow_factory() as uow:
        net = await uow.ledger.net_balances(room.room_id)
    assert net[room.lan.member_id] == 0
    assert net[room.rep.member_id] == 100_000


async def test_slow_proof_upload_does_not_block_the_room(uow_factory, tmp_path) -> None:
    """The room stays usable during an upload, and a proof that lost the race is deleted."""

    room = await make_room(uow_factory)
    await _seed_confirmed_balances(uow_factory, room)
    uploading, resume = asyncio.Event(), asyncio.Event()

    class SlowImageStore(LocalImageStore):
        async def put(self, *args):
            stored = await super().put(*args)
            uploading.set()
            await resume.wait()
            return stored

    service = SettlementService(uow_factory, image_store=SlowImageStore(tmp_path))
    await service.add_bank_account(1, "970436", "0123456789", "NGUYEN VAN HAO")
    slow, fast = [
        await service.create_payment(CHAT_ID, 2, room.rep.member_id, 100_000) for _ in range(2)
    ]
    report = asyncio.create_task(
        service.mark_paid(
            slow.payment_id, CHAT_ID, 2, proof_bytes=_TINY_PNG, proof_content_type="image/png"
        )
    )
    await asyncio.wait_for(uploading.wait(), 5)
    try:
        await asyncio.wait_for(service.mark_paid(fast.payment_id, CHAT_ID, 2), 5)
    finally:
        resume.set()
        [result] = await asyncio.gather(report, return_exceptions=True)
    assert isinstance(result, ConflictError)
    assert not [path for path in tmp_path.rglob("*") if path.is_file()]
