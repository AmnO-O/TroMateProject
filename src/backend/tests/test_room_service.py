"""Unit tests of RoomService (joining a room, BR09) with mocked repositories."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.db.enums import DEFAULT_CATEGORIES, MemberRole, MemberStatus
from app.db.models import Category, Room, RoomMember, User
from app.services.room_service import RoomService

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


def registration(**values) -> dict:
    defaults = dict(
        telegram_chat_id=CHAT, chat_title="P302", telegram_user_id=1, display_name="Hao"
    )
    return defaults | values


def store_new_rows(uow) -> None:
    async def save(row):
        row.id = uuid.uuid4()
        return row

    uow.rooms.get_room_by_chat_id.return_value = None
    uow.rooms.get_user_by_telegram_id.return_value = None
    uow.rooms.get_member_by_user.return_value = None
    for method in (uow.rooms.add_room, uow.rooms.add_user, uow.rooms.add_member):
        method.side_effect = save


async def test_first_member_creates_the_room_and_becomes_room_rep(uow) -> None:
    store_new_rows(uow)
    joined = await RoomService(lambda: uow).register_member(**registration(chat_title="x" * 200))
    assert (joined.room_created, joined.member_created, joined.role) == (
        True,
        True,
        MemberRole.ROOM_REP,
    )
    assert len(uow.rooms.add_room.await_args.args[0].name) == 128
    seeded = [c.name for c in uow.rooms.add_categories.await_args.args[0]]
    assert seeded == list(DEFAULT_CATEGORIES)
    uow.commit.assert_awaited_once()


async def test_next_member_joins_as_a_regular_member(uow, room) -> None:
    room.members = [make_member(1, "Hao")]
    known = User(id=uuid.uuid4(), telegram_user_id=9, display_name="Old", username="old")
    uow.rooms.get_user_by_telegram_id.return_value = known
    uow.rooms.get_member_by_user.return_value = None

    async def save(row):
        row.id = uuid.uuid4()
        return row

    uow.rooms.add_member.side_effect = save
    joined = await RoomService(lambda: uow).register_member(
        **registration(telegram_user_id=9, display_name="New", username="new")
    )
    assert (joined.room_created, joined.member_created, joined.role) == (
        False,
        True,
        MemberRole.MEMBER,
    )
    assert (known.display_name, known.username) == ("New", "new")
    assert len(room.members) == 2


async def test_returning_member_is_reactivated_and_renamed(uow, room) -> None:
    member = room.members[0]
    member.status, member.left_at = MemberStatus.LEFT, datetime.now(UTC)
    joined = await RoomService(lambda: uow).register_member(**registration(display_name="Hao N."))
    assert (joined.member_id, joined.member_created) == (member.id, False)
    assert (member.status, member.left_at) == (MemberStatus.ACTIVE, None)
    assert member.user.display_name == "Hao N."
    uow.rooms.add_member.assert_not_awaited()


async def test_membership_missing_from_the_loaded_room_is_reactivated(uow, room) -> None:
    member = make_member(9, "Nam", status=MemberStatus.LEFT, left_at=datetime.now(UTC))
    uow.rooms.get_user_by_telegram_id.return_value = member.user
    uow.rooms.get_member_by_user.return_value = member
    joined = await RoomService(lambda: uow).register_member(
        **registration(telegram_user_id=9, display_name="Nam")
    )
    assert joined.member_created is False
    assert (member.status, member.left_at) == (MemberStatus.ACTIVE, None)


async def test_registration_race_is_retried_once(uow, room) -> None:
    race = IntegrityError("INSERT", {}, Exception("duplicate"))
    uow.commit.side_effect = [race, None]
    service = RoomService(lambda: uow)
    assert (await service.register_member(**registration())).member_id == room.members[0].id
    uow.commit.side_effect = [race, race]
    with pytest.raises(IntegrityError):
        await service.register_member(**registration())


async def test_active_categories(uow) -> None:
    row = Category(id=uuid.uuid4(), name="Rent", is_default=True)
    uow.rooms.list_categories.return_value = [row]
    categories = await RoomService(lambda: uow).list_active_categories(uuid.uuid4())
    assert [(c.id, c.name, c.is_default) for c in categories] == [(row.id, "Rent", True)]
