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
