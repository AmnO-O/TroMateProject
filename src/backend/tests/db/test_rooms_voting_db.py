"""PostgreSQL integration tests for RoomSettingsService and WindowVoteRepository."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import DurationSettings
from app.db.enums import (
    ExpenseStatus,
    LedgerEntryType,
    MemberRole,
    MemberStatus,
    PaymentStatus,
    WindowRequestStatus,
    WindowVoteStatus,
)
from app.db.models import LedgerEntry, Payment
from app.services.errors import ConflictError, PermissionDeniedError, ValidationError
from app.services.room_service import RoomService
from app.services.room_settings_service import RoomSettingsService
from tests.db.conftest import pytestmark  # noqa: F401
from tests.db.helpers import CHAT_ID, make_expense, make_room


async def test_db_multi_room_and_categories_crud_and_limit(uow_factory) -> None:
    room1 = await make_room(uow_factory)
    room_service = RoomService(uow_factory)
    await room_service.register_member(
        telegram_chat_id=CHAT_ID + 1,
        chat_title="P405",
        telegram_user_id=2,
        display_name="Lan",
    )
    await make_expense(uow_factory, room1)

    settings_svc = RoomSettingsService(uow_factory=uow_factory)
    lan_rooms = await settings_svc.list_user_rooms(2)
    assert len(lan_rooms) == 2

    overview = await settings_svc.get_room_settings(CHAT_ID, 1)
    assert overview.viewer_role == MemberRole.ROOM_REP
    assert len(overview.members) == 3

    cat = await settings_svc.create_category(CHAT_ID, 1, "  Snacks  ")
    assert cat.name == "Snacks"

    with pytest.raises(ConflictError):
        await settings_svc.create_category(CHAT_ID, 1, "SNACKS")

    renamed = await settings_svc.rename_category(CHAT_ID, 1, cat.id, "Đồ ăn vặt")
    assert renamed.name == "Đồ ăn vặt"

    archived = await settings_svc.archive_category(CHAT_ID, 1, cat.id)
    assert archived.is_archived is True

    cats = await settings_svc.list_categories(CHAT_ID, 2)
    groceries = next(c for c in cats if c.name == "Groceries")
    assert groceries.expense_count == 1
    assert all(c.id != cat.id for c in cats)

    # Create 20 active custom categories -> 21st rejected
    for i in range(20):
        await settings_svc.create_category(CHAT_ID, 1, f"Custom {i:02d}")
    with pytest.raises(ValidationError):
        await settings_svc.create_category(CHAT_ID, 1, "Custom 20")


async def test_db_uc13_vote_early_close_and_uc15_change_request(uow_factory) -> None:
    room = await make_room(uow_factory)
    durations = DurationSettings(
        rep_vote_period_minutes=15,
        proposal_cooldown_minutes=7 * 24 * 60,
        change_request_open_period_minutes=3 * 24 * 60,
        change_request_vote_period_minutes=24 * 60,
    )
    svc = RoomSettingsService(uow_factory=uow_factory, durations=durations)
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)

    await svc.open_initial_vote(CHAT_ID, 1, 24, now=t0)
    p1 = await svc.add_proposal(CHAT_ID, 1, 1440, now=t0)
    p2 = await svc.add_proposal(CHAT_ID, 2, 2880, now=t0)
    assert not p2.early_closed

    dup = await svc.add_proposal(CHAT_ID, 3, 1440, now=t0)
    assert dup.already_exists is True

    # Minh votes on 1440 -> 3/3 active members voted -> early close!
    closed = await svc.cast_vote(CHAT_ID, 3, p1.proposal.id, now=t0 + timedelta(minutes=3))
    assert closed.status == WindowVoteStatus.ADOPTED
    assert closed.adopted_window_minutes == 1440

    async with uow_factory() as uow:
        db_room = await uow.rooms.get_room(room.room_id)
        assert db_room is not None and db_room.review_timeout_minutes == 1440

    # Cooldown enforced
    with pytest.raises(ConflictError):
        await svc.create_change_request(CHAT_ID, 2, "Too soon", now=t0 + timedelta(days=2))

    # After cooldown, Lan + Minh (> 3/2) approve without Room Rep Hao
    t_req = t0 + timedelta(days=7, minutes=5)
    cr = await svc.create_change_request(CHAT_ID, 2, "Switch to 48h", now=t_req)
    assert cr.request.status == WindowRequestStatus.OPEN
    approved = await svc.agree_change_request(CHAT_ID, 3, cr.request.id, now=t_req)
    assert approved.request.status == WindowRequestStatus.APPROVED
    assert approved.opened_vote is not None
    assert approved.opened_vote.source == "CHANGE_REQUEST"


async def test_db_br09_transfer_rep_and_br12_leave_and_telegram_left(uow_factory) -> None:
    room = await make_room(uow_factory)
    svc = RoomSettingsService(uow_factory=uow_factory)
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)

    # Transfer rep checks partial unique index uq_room_members_one_room_rep
    new_rep = await svc.transfer_room_rep(CHAT_ID, 1, room.minh.member_id)
    assert new_rep.role == MemberRole.ROOM_REP
    with pytest.raises(PermissionDeniedError):
        await svc.create_category(CHAT_ID, 1, "NoLongerRep")

    # Add PENDING expense + PAID payment + ledger entry blocking Lan
    expense = await make_expense(uow_factory, room, status=ExpenseStatus.PENDING)
    async with uow_factory() as uow:
        uow._require_session().add(
            Payment(
                room_id=room.room_id,
                payer_member_id=room.lan.member_id,
                recipient_member_id=room.rep.member_id,
                amount=50_000,
                vietqr_payload="QR",
                status=PaymentStatus.PAID,
            )
        )
        await uow.ledger.append_many(
            [
                LedgerEntry(
                    room_id=room.room_id,
                    member_id=room.lan.member_id,
                    entry_type=LedgerEntryType.EXPENSE,
                    expense_id=expense.id,
                    amount_delta=-50_000,
                ),
                LedgerEntry(
                    room_id=room.room_id,
                    member_id=room.rep.member_id,
                    entry_type=LedgerEntryType.EXPENSE,
                    expense_id=expense.id,
                    amount_delta=50_000,
                ),
            ]
        )
        await uow.commit()

    with pytest.raises(ValidationError):
        await svc.leave_room(CHAT_ID, 2, now=t0)

    # Lan leaves Telegram directly while unsettled -> LEFT_PENDING_SETTLEMENT
    tg_left = await svc.handle_telegram_member_left(CHAT_ID, 2, now=t0)
    assert tg_left is not None and tg_left.status == MemberStatus.LEFT_PENDING_SETTLEMENT

    # Rep Minh has no blockers if we clear expense and ledger for Minh (Minh had 0 ledger entry)
    async with uow_factory() as uow:
        exp = await uow.expenses.get(expense.id)
        assert exp is not None
        exp.status = ExpenseStatus.CONFIRMED
        exp.confirmed_at = t0
        await uow.commit()

    left_minh = await svc.leave_room(CHAT_ID, 3, now=t0 + timedelta(minutes=1))
    assert left_minh.status == MemberStatus.LEFT
    assert left_minh.new_rep_member_id == room.rep.member_id
