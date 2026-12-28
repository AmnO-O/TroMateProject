"""Unit tests of BalanceService (UC07, UC11) with mocked repositories."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.db.enums import ExpenseStatus, MemberStatus
from app.db.models import Expense, ExpenseSplit, Room, RoomMember, User
from app.services.balance_service import LISTED_STATUSES, BalanceService
from app.services.errors import PermissionDeniedError

CHAT = -1001


def make_member(telegram_id: int, name: str, **values) -> RoomMember:
    user = User(id=uuid.uuid4(), telegram_user_id=telegram_id, display_name=name, username=None)
    defaults = dict(id=uuid.uuid4(), user_id=user.id, user=user, status=MemberStatus.ACTIVE)
    return RoomMember(**defaults | values)


@pytest.fixture
def uow() -> MagicMock:
    uow = MagicMock(rooms=AsyncMock(), expenses=AsyncMock(), ledger=AsyncMock(), commit=AsyncMock())
    uow.__aenter__.return_value = uow
    uow.__aexit__.return_value = None
    return uow


@pytest.fixture
def room(uow) -> Room:
    members = [make_member(1, "Hao"), make_member(2, "an"), make_member(3, "Binh")]
    room = Room(id=uuid.uuid4(), telegram_chat_id=CHAT, name="P302", members=members)
    uow.rooms.get_room_by_chat_id.return_value = room
    return room


async def test_balances_are_sorted_and_settled_by_the_suggested_transfers(uow, room) -> None:
    hao, an, binh = (m.id for m in room.members)
    uow.ledger.net_balances.return_value = {hao: 200_000, an: -100_000, binh: -100_000}
    summary = await BalanceService(lambda: uow).get_room_balances(CHAT, telegram_user_id=2)
    # Largest creditor first; equal amounts sort by name whatever their case.
    assert [(b.display_name, b.amount) for b in summary.balances] == [
        ("Hao", 200_000),
        ("an", -100_000),
        ("Binh", -100_000),
    ]
    assert {(t.from_name, t.to_name, t.amount) for t in summary.transfers} == {
        ("an", "Hao", 100_000),
        ("Binh", "Hao", 100_000),
    }
    assert summary.viewer_member_id == an
    assert summary.is_settled is False


async def test_room_without_entries_is_settled(uow, room) -> None:
    uow.ledger.net_balances.return_value = {}
    summary = await BalanceService(lambda: uow).get_room_balances(CHAT)
    assert (summary.is_settled, summary.transfers, summary.viewer_member_id) == (True, (), None)
    assert [b.amount for b in summary.balances] == [0, 0, 0]


async def test_unknown_room_and_outsider_get_no_balances(uow, room) -> None:
    service = BalanceService(lambda: uow)
    with pytest.raises(PermissionDeniedError):
        await service.get_room_balances(CHAT, telegram_user_id=99)
    with pytest.raises(PermissionDeniedError):
        await service.list_expenses(CHAT, telegram_user_id=99)
    uow.ledger.net_balances.assert_not_awaited()
    uow.rooms.get_room_by_chat_id.return_value = None
    assert await service.get_room_balances(CHAT) is None
    assert await service.list_expenses(CHAT, telegram_user_id=1) is None


async def test_history_shows_the_viewers_share(uow, room) -> None:
    hao, an, _ = room.members
    category = SimpleNamespace(id=uuid.uuid4(), name="Rent")
    uow.rooms.list_categories.return_value = [category]
    values = dict(total_amount=100, status=ExpenseStatus.CONFIRMED, created_at=datetime.now(UTC))
    uow.expenses.list_by_room.return_value = [
        Expense(
            id=uuid.uuid4(),
            description="Tiền phòng",
            payer_member_id=hao.id,
            category_id=category.id,
            splits=[ExpenseSplit(member_id=an.id, share_amount=60)],
            **values,
        ),
        Expense(
            id=uuid.uuid4(),
            description="Cũ",
            payer_member_id=uuid.uuid4(),
            category_id=uuid.uuid4(),
            splits=[],
            **values,
        ),
    ]
    records = await BalanceService(lambda: uow).list_expenses(CHAT, telegram_user_id=2)
    assert [(r.payer_name, r.category_name, r.viewer_share) for r in records] == [
        ("Hao", "Rent", 60),
        ("Thành viên", "", None),
    ]
    assert ExpenseStatus.DRAFT not in LISTED_STATUSES
    assert uow.expenses.list_by_room.await_args.kwargs["statuses"] == LISTED_STATUSES


@pytest.mark.parametrize(("limit", "used"), [(-1, 1), (0, 1), (1, 1), (100, 100), (101, 100)])
async def test_history_limit_is_clamped(uow, room, limit, used) -> None:
    uow.expenses.list_by_room.return_value = []
    uow.rooms.list_categories.return_value = []
    await BalanceService(lambda: uow).list_expenses(CHAT, telegram_user_id=1, limit=limit)
    assert uow.expenses.list_by_room.await_args.kwargs["limit"] == used


async def test_left_member_gets_empty_balances_and_no_expenses(uow, room) -> None:
    room.members[1].status = MemberStatus.LEFT
    service = BalanceService(lambda: uow)
    summary = await service.get_room_balances(CHAT, telegram_user_id=2)
    assert summary is not None
    assert (
        summary.viewer_is_active,
        summary.viewer_is_left,
        summary.balances,
        summary.transfers,
        summary.is_settled,
    ) == (False, True, (), (), True)
    uow.ledger.net_balances.assert_not_awaited()
    with pytest.raises(PermissionDeniedError):
        await service.list_expenses(CHAT, telegram_user_id=2)
    uow.expenses.list_by_room.assert_not_awaited()


async def test_left_pending_settlement_can_still_view_balances_and_expenses(uow, room) -> None:
    hao, an, binh = room.members
    an.status = MemberStatus.LEFT_PENDING_SETTLEMENT
    uow.ledger.net_balances.return_value = {hao.id: 100_000, an.id: -100_000, binh.id: 0}
    uow.expenses.list_by_room.return_value = []
    uow.rooms.list_categories.return_value = []
    service = BalanceService(lambda: uow)
    summary = await service.get_room_balances(CHAT, telegram_user_id=2)
    assert summary is not None
    assert summary.viewer_is_active is False
    assert summary.viewer_is_left is False
    assert len(summary.balances) == 3
    assert len(summary.transfers) == 1
    assert await service.list_expenses(CHAT, telegram_user_id=2) == ()


async def test_left_member_blocked_on_ledger_settlement_and_not_reactivated(uow, room) -> None:
    from app.services.bill_and_draft_service import BillAndDraftService
    from app.services.room_service import RoomService
    from app.services.settlement_service import SettlementService

    left_member = room.members[1]
    left_member.status = MemberStatus.LEFT

    with pytest.raises(PermissionDeniedError):
        await BillAndDraftService(uow_factory=lambda: uow).get_filtered_ledger(CHAT, 2)
    with pytest.raises(PermissionDeniedError):
        await SettlementService(uow_factory=lambda: uow).get_settlement_plan(CHAT, 2)

    await RoomService(lambda: uow).register_member(
        telegram_chat_id=CHAT,
        chat_title="P302",
        telegram_user_id=2,
        display_name="an",
        reactivate=False,
    )
    assert left_member.status == MemberStatus.LEFT


async def test_rejoin_promotes_to_room_rep_when_no_active_rep(uow, room) -> None:
    from app.db.enums import MemberRole
    from app.services.room_service import RoomService

    for m in room.members:
        m.status = MemberStatus.LEFT
        m.role = MemberRole.MEMBER

    await RoomService(lambda: uow).register_member(
        telegram_chat_id=CHAT,
        chat_title="P302",
        telegram_user_id=2,
        display_name="an",
        reactivate=True,
    )
    assert room.members[1].status == MemberStatus.ACTIVE
    assert room.members[1].role == MemberRole.ROOM_REP


async def test_create_category_reactivates_archived_name(uow, room) -> None:
    from app.db.enums import MemberRole
    from app.db.models import Category
    from app.services.room_settings_service import RoomSettingsService

    room.members[0].role = MemberRole.ROOM_REP
    archived = Category(
        id=uuid.uuid4(),
        room_id=room.id,
        name="Tiền mạng",
        is_default=False,
        is_archived=True,
        created_by_member_id=room.members[0].id,
        created_at=datetime.now(UTC),
    )
    uow.rooms.get_category_by_name.return_value = archived
    uow.window_votes = AsyncMock(
        count_active_custom_categories=AsyncMock(return_value=1),
        category_expense_counts=AsyncMock(return_value={archived.id: 3}),
    )

    restored = await RoomSettingsService(lambda: uow).create_category(CHAT, 1, "Tiền mạng")
    assert restored.id == archived.id
    assert restored.is_archived is False
    assert restored.expense_count == 3


async def test_finalize_scan_quota_records_image_scan_event(uow, room) -> None:
    from app.db.enums import PlanType
    from app.services.bill_and_draft_service import BillAndDraftService

    room.plan_type = PlanType.PRO
    uow._session = MagicMock(add=MagicMock(), flush=AsyncMock())
    await BillAndDraftService._finalize_scan_quota(
        uow,
        room,
        counts_towards_quota=True,
        now=datetime.now(UTC),
        user_id=room.members[0].user_id,
    )
    uow._session.add.assert_called_once()
    event = uow._session.add.call_args.args[0]
    assert event.event_type == "IMAGE_SCAN"
    assert event.room_id == room.id


async def test_share_expense_draft_rejects_departed_creator_or_participant(uow, room) -> None:
    from app.db.enums import SourceType, SplitType
    from app.services.errors import ValidationError
    from app.services.expense_service import CreatedSplitLine, ExpenseDraft, ExpenseService

    hao, an, binh = room.members
    uow.rooms.get_room.return_value = room
    draft = ExpenseDraft(
        draft_id=uuid.uuid4(),
        room_id=room.id,
        telegram_chat_id=CHAT,
        chat_title="P302",
        creator_telegram_user_id=2,
        creator_member_id=an.id,
        creator_display_name="an",
        creator_username=None,
        description="Đi chợ",
        total_amount=150_000,
        payer_member_id=an.id,
        payer_name="an",
        category_id=uuid.uuid4(),
        category_name="Groceries",
        split_type=SplitType.EQUAL,
        splits=(
            CreatedSplitLine(hao.id, "Hao", 75_000),
            CreatedSplitLine(an.id, "an", 75_000),
        ),
        source_type=SourceType.TEXT,
        room_window_minutes=1440,
        auto_confirm_eligible=True,
        auto_confirm_enabled=True,
        manual_reason=None,
        extraction_source="fallback",
    )
    service = ExpenseService(extractor=MagicMock(), uow_factory=lambda: uow)

    # Creator left after drafting -> PermissionDeniedError
    an.status = MemberStatus.LEFT
    with pytest.raises(PermissionDeniedError):
        await service.share_expense_draft(draft)

    # Participant left after drafting -> ValidationError
    an.status = MemberStatus.ACTIVE
    hao.status = MemberStatus.LEFT_PENDING_SETTLEMENT
    with pytest.raises(ValidationError):
        await service.share_expense_draft(draft)
