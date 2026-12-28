"""Unit and Mini App API tests for Room Settings, UC12, UC13/UC15, and BR09/BR12."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import rooms as rooms_api
from app.core.config import DurationSettings
from app.db.enums import (
    DEFAULT_CATEGORIES,
    ExpenseStatus,
    MemberRole,
    MemberStatus,
    PaymentStatus,
    PlanType,
    SourceType,
    SplitType,
    WindowRequestStatus,
    WindowVoteStatus,
)
from app.db.models import (
    Category,
    Expense,
    ExpenseSplit,
    Payment,
    Room,
    RoomMember,
    User,
    WindowChangeAgreement,
    WindowChangeRequest,
    WindowVote,
    WindowVoteBallot,
    WindowVoteProposal,
)
from app.main import create_app
from app.services.errors import (
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from app.services.room_settings_service import RoomSettingsService
from tests.helpers import base_fields, sign_fields

CHAT_ID = -100111222333
CHAT_ID_2 = -100444555666


@dataclass
class InMemoryStore:
    rooms: dict[uuid.UUID, Room] = field(default_factory=dict)
    users: dict[uuid.UUID, User] = field(default_factory=dict)
    members: dict[uuid.UUID, RoomMember] = field(default_factory=dict)
    categories: dict[uuid.UUID, Category] = field(default_factory=dict)
    expenses: dict[uuid.UUID, Expense] = field(default_factory=dict)
    payments: dict[uuid.UUID, Payment] = field(default_factory=dict)
    net_balances: dict[uuid.UUID, dict[uuid.UUID, int]] = field(default_factory=dict)
    votes: dict[uuid.UUID, WindowVote] = field(default_factory=dict)
    proposals: dict[uuid.UUID, WindowVoteProposal] = field(default_factory=dict)
    ballots: dict[uuid.UUID, WindowVoteBallot] = field(default_factory=dict)
    change_requests: dict[uuid.UUID, WindowChangeRequest] = field(default_factory=dict)
    change_agreements: dict[uuid.UUID, WindowChangeAgreement] = field(default_factory=dict)


class FakeRoomRepo:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def get_room(self, room_id: uuid.UUID) -> Room | None:
        return self._s.rooms.get(room_id)

    async def get_room_by_chat_id(self, telegram_chat_id: int) -> Room | None:
        return next(
            (r for r in self._s.rooms.values() if r.telegram_chat_id == telegram_chat_id),
            None,
        )

    async def get_member(self, member_id: uuid.UUID) -> RoomMember | None:
        return self._s.members.get(member_id)

    async def get_category(self, category_id: uuid.UUID) -> Category | None:
        return self._s.categories.get(category_id)

    async def get_category_by_name(self, room_id: uuid.UUID, name: str) -> Category | None:
        target = name.strip().lower()
        return next(
            (
                c
                for c in self._s.categories.values()
                if c.room_id == room_id and c.name.lower() == target
            ),
            None,
        )

    async def list_categories(
        self, room_id: uuid.UUID, *, include_archived: bool = False
    ) -> list[Category]:
        items = [
            c
            for c in self._s.categories.values()
            if c.room_id == room_id and (include_archived or not c.is_archived)
        ]
        return sorted(items, key=lambda c: (not c.is_default, c.created_at, c.name))

    async def add_categories(self, categories) -> list[Category]:
        now = datetime.now(UTC)
        saved: list[Category] = []
        for cat in categories:
            if getattr(cat, "id", None) is None:
                cat.id = uuid.uuid4()
            if getattr(cat, "created_at", None) is None:
                cat.created_at = now
            if cat.is_archived is None:
                cat.is_archived = False
            if cat.is_default is None:
                cat.is_default = False
            self._s.categories[cat.id] = cat
            saved.append(cat)
        return saved


class FakeLedgerRepo:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def net_balances(self, room_id: uuid.UUID) -> dict[uuid.UUID, int]:
        return dict(self._s.net_balances.get(room_id, {}))


class FakeWindowVoteRepo:
    def __init__(self, store: InMemoryStore) -> None:
        self._s = store

    async def list_active_members(self, room_id: uuid.UUID) -> list[RoomMember]:
        return sorted(
            [
                m
                for m in self._s.members.values()
                if m.room_id == room_id and m.status == MemberStatus.ACTIVE
            ],
            key=lambda m: (m.joined_at, m.id),
        )

    async def list_active_rooms_for_user(
        self, telegram_user_id: int
    ) -> list[tuple[Room, RoomMember]]:
        rows = [
            (self._s.rooms[m.room_id], m)
            for m in self._s.members.values()
            if m.user.telegram_user_id == telegram_user_id and m.status == MemberStatus.ACTIVE
        ]
        return sorted(rows, key=lambda pair: (pair[1].joined_at, pair[0].name, pair[0].id))

    async def count_active_custom_categories(self, room_id: uuid.UUID) -> int:
        return sum(
            1
            for c in self._s.categories.values()
            if c.room_id == room_id and not c.is_default and not c.is_archived
        )

    async def category_expense_counts(self, room_id: uuid.UUID) -> dict[uuid.UUID, int]:
        counts: dict[uuid.UUID, int] = {}
        for exp in self._s.expenses.values():
            if exp.room_id == room_id:
                counts[exp.category_id] = counts.get(exp.category_id, 0) + 1
        return counts

    async def list_blocking_expenses_for_member(
        self, room_id: uuid.UUID, member_id: uuid.UUID
    ) -> list[Expense]:
        result: list[Expense] = []
        for exp in self._s.expenses.values():
            if exp.room_id != room_id or exp.status not in (
                ExpenseStatus.PENDING,
                ExpenseStatus.DISPUTED,
            ):
                continue
            participant_ids = {sp.member_id for sp in exp.splits}
            if (
                exp.created_by_member_id == member_id
                or exp.payer_member_id == member_id
                or member_id in participant_ids
            ):
                result.append(exp)
        return result

    async def list_blocking_payments_for_member(
        self, room_id: uuid.UUID, member_id: uuid.UUID
    ) -> list[Payment]:
        return [
            p
            for p in self._s.payments.values()
            if p.room_id == room_id
            and p.status in (PaymentStatus.PAID, PaymentStatus.UNDER_REVIEW)
            and (p.payer_member_id == member_id or p.recipient_member_id == member_id)
        ]

    async def get_vote(
        self, vote_id: uuid.UUID, *, for_update: bool = False
    ) -> WindowVote | None:
        return self._s.votes.get(vote_id)

    async def get_open_vote(
        self, room_id: uuid.UUID, *, for_update: bool = False
    ) -> WindowVote | None:
        return next(
            (
                v
                for v in self._s.votes.values()
                if v.room_id == room_id and v.status == WindowVoteStatus.OPEN
            ),
            None,
        )

    async def add_vote(self, vote: WindowVote) -> WindowVote:
        if getattr(vote, "id", None) is None:
            vote.id = uuid.uuid4()
        if getattr(vote, "created_at", None) is None:
            vote.created_at = datetime.now(UTC)
        self._s.votes[vote.id] = vote
        return vote

    async def get_proposal(self, proposal_id: uuid.UUID) -> WindowVoteProposal | None:
        return self._s.proposals.get(proposal_id)

    async def get_proposal_by_minutes(
        self, vote_id: uuid.UUID, proposed_minutes: int
    ) -> WindowVoteProposal | None:
        return next(
            (
                p
                for p in self._s.proposals.values()
                if p.vote_id == vote_id and p.proposed_minutes == proposed_minutes
            ),
            None,
        )

    async def list_proposals_for_vote(self, vote_id: uuid.UUID) -> list[WindowVoteProposal]:
        return sorted(
            [p for p in self._s.proposals.values() if p.vote_id == vote_id],
            key=lambda p: (p.proposed_minutes, p.id),
        )

    async def add_proposal(self, proposal: WindowVoteProposal) -> WindowVoteProposal:
        if getattr(proposal, "id", None) is None:
            proposal.id = uuid.uuid4()
        if getattr(proposal, "created_at", None) is None:
            proposal.created_at = datetime.now(UTC)
        self._s.proposals[proposal.id] = proposal
        return proposal

    async def get_ballot(
        self, proposal_id: uuid.UUID, member_id: uuid.UUID
    ) -> WindowVoteBallot | None:
        return next(
            (
                b
                for b in self._s.ballots.values()
                if b.proposal_id == proposal_id and b.member_id == member_id
            ),
            None,
        )

    async def add_ballot(self, ballot: WindowVoteBallot) -> WindowVoteBallot:
        if getattr(ballot, "id", None) is None:
            ballot.id = uuid.uuid4()
        if getattr(ballot, "created_at", None) is None:
            ballot.created_at = datetime.now(UTC)
        self._s.ballots[ballot.id] = ballot
        return ballot

    async def list_ballots_for_vote(self, vote_id: uuid.UUID) -> list[WindowVoteBallot]:
        return [b for b in self._s.ballots.values() if b.vote_id == vote_id]

    async def delete_ballot(self, proposal_id: uuid.UUID, member_id: uuid.UUID) -> bool:
        ids = [
            bid
            for bid, b in self._s.ballots.items()
            if b.proposal_id == proposal_id and b.member_id == member_id
        ]
        for bid in ids:
            del self._s.ballots[bid]
        return bool(ids)

    async def delete_member_ballots_in_vote(
        self, vote_id: uuid.UUID, member_id: uuid.UUID
    ) -> int:
        ids = [
            bid
            for bid, b in self._s.ballots.items()
            if b.vote_id == vote_id and b.member_id == member_id
        ]
        for bid in ids:
            del self._s.ballots[bid]
        return len(ids)

    async def get_change_request(
        self, request_id: uuid.UUID, *, for_update: bool = False
    ) -> WindowChangeRequest | None:
        return self._s.change_requests.get(request_id)

    async def get_open_change_request(
        self, room_id: uuid.UUID, *, for_update: bool = False
    ) -> WindowChangeRequest | None:
        return next(
            (
                r
                for r in self._s.change_requests.values()
                if r.room_id == room_id and r.status == WindowRequestStatus.OPEN
            ),
            None,
        )

    async def add_change_request(self, request: WindowChangeRequest) -> WindowChangeRequest:
        if getattr(request, "id", None) is None:
            request.id = uuid.uuid4()
        if getattr(request, "created_at", None) is None:
            request.created_at = datetime.now(UTC)
        self._s.change_requests[request.id] = request
        return request

    async def get_agreement(
        self, request_id: uuid.UUID, member_id: uuid.UUID
    ) -> WindowChangeAgreement | None:
        return next(
            (
                a
                for a in self._s.change_agreements.values()
                if a.request_id == request_id and a.member_id == member_id
            ),
            None,
        )

    async def add_agreement(self, agreement: WindowChangeAgreement) -> WindowChangeAgreement:
        if getattr(agreement, "id", None) is None:
            agreement.id = uuid.uuid4()
        if getattr(agreement, "created_at", None) is None:
            agreement.created_at = datetime.now(UTC)
        self._s.change_agreements[agreement.id] = agreement
        return agreement

    async def list_agreements_for_request(
        self, request_id: uuid.UUID
    ) -> list[WindowChangeAgreement]:
        return [a for a in self._s.change_agreements.values() if a.request_id == request_id]

    async def delete_member_agreements_in_request(
        self, request_id: uuid.UUID, member_id: uuid.UUID
    ) -> int:
        ids = [
            aid
            for aid, a in self._s.change_agreements.items()
            if a.request_id == request_id and a.member_id == member_id
        ]
        for aid in ids:
            del self._s.change_agreements[aid]
        return len(ids)

    async def get_last_closed_window_event_at(self, room_id: uuid.UUID) -> datetime | None:
        candidates = [
            v.closed_at
            for v in self._s.votes.values()
            if v.room_id == room_id and v.closed_at is not None
        ] + [
            r.closed_at
            for r in self._s.change_requests.values()
            if r.room_id == room_id and r.closed_at is not None
        ]
        return max(candidates) if candidates else None


class FakeUnitOfWork:
    def __init__(self, store: InMemoryStore) -> None:
        self._store = store
        self.rooms = FakeRoomRepo(store)
        self.ledger = FakeLedgerRepo(store)
        self.window_votes = FakeWindowVoteRepo(store)
        self.committed = False

    async def __aenter__(self) -> FakeUnitOfWork:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def commit(self) -> None:
        self.committed = True

    async def flush(self) -> None:
        return None

    async def rollback(self) -> None:
        return None


def _seed_room(
    store: InMemoryStore,
    *,
    chat_id: int = CHAT_ID,
    name: str = "P302",
    member_specs: tuple[tuple[int, str, MemberRole], ...] = (
        (1, "Hao", MemberRole.ROOM_REP),
        (2, "Lan", MemberRole.MEMBER),
        (3, "Minh", MemberRole.MEMBER),
    ),
    review_timeout_minutes: int | None = None,
) -> tuple[Room, list[RoomMember]]:
    room_id = uuid.uuid4()
    base_time = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)
    members: list[RoomMember] = []
    for idx, (tg_id, display_name, role) in enumerate(member_specs):
        user = next((u for u in store.users.values() if u.telegram_user_id == tg_id), None)
        if user is None:
            user = User(
                id=uuid.uuid4(),
                telegram_user_id=tg_id,
                username=display_name.lower(),
                display_name=display_name,
            )
            store.users[user.id] = user
        member = RoomMember(
            id=uuid.uuid4(),
            room_id=room_id,
            user_id=user.id,
            user=user,
            role=role,
            status=MemberStatus.ACTIVE,
            joined_at=base_time + timedelta(minutes=idx),
        )
        store.members[member.id] = member
        members.append(member)

    room = Room(
        id=room_id,
        telegram_chat_id=chat_id,
        name=name,
        plan_type=PlanType.FREE,
        scans_remaining=10,
        review_timeout_minutes=review_timeout_minutes,
        members=members,
    )
    store.rooms[room.id] = room

    for idx, cat_name in enumerate(DEFAULT_CATEGORIES):
        cat = Category(
            id=uuid.uuid4(),
            room_id=room.id,
            name=cat_name,
            is_default=True,
            is_archived=False,
            created_at=base_time + timedelta(seconds=idx),
        )
        store.categories[cat.id] = cat

    return room, members


def _make_service(
    store: InMemoryStore, durations: DurationSettings | None = None
) -> RoomSettingsService:
    return RoomSettingsService(uow_factory=lambda: FakeUnitOfWork(store), durations=durations)


# --- Multi-room & Overview tests ---------------------------------------------


@pytest.mark.asyncio
async def test_list_user_rooms_and_get_room_settings() -> None:
    store = InMemoryStore()
    room1, members1 = _seed_room(store, chat_id=CHAT_ID, name="P302")
    room2, _ = _seed_room(
        store,
        chat_id=CHAT_ID_2,
        name="P405",
        member_specs=(
            (2, "Lan", MemberRole.ROOM_REP),
            (1, "Hao", MemberRole.MEMBER),
        ),
        review_timeout_minutes=2880,
    )
    # Mark member 1 as LEFT in room2 -> should not appear in active room list
    for m in room2.members:
        if m.user.telegram_user_id == 1:
            m.status = MemberStatus.LEFT

    service = _make_service(store)
    hao_rooms = await service.list_user_rooms(1)
    assert [r.telegram_chat_id for r in hao_rooms] == [CHAT_ID]
    assert hao_rooms[0].role == MemberRole.ROOM_REP

    lan_rooms = await service.list_user_rooms(2)
    assert [r.telegram_chat_id for r in lan_rooms] == [CHAT_ID_2, CHAT_ID]

    overview = await service.get_room_settings(CHAT_ID, 1)
    assert overview.room_id == room1.id
    assert overview.viewer_member_id == members1[0].id
    assert overview.plan_type == PlanType.FREE
    assert overview.scans_remaining == 10
    assert len(overview.members) == 3

    with pytest.raises(PermissionDeniedError):
        await service.get_room_settings(CHAT_ID_2, 1)

    with pytest.raises(NotFoundError):
        await service.get_room_settings(-999999, 1)


# --- UC12 Custom Categories tests --------------------------------------------


@pytest.mark.asyncio
async def test_uc12_custom_categories_lifecycle_and_validation() -> None:
    store = InMemoryStore()
    room, members = _seed_room(store)
    groceries = next(
        c for c in store.categories.values() if c.room_id == room.id and c.name == "Groceries"
    )
    exp = Expense(
        id=uuid.uuid4(),
        room_id=room.id,
        category_id=groceries.id,
        created_by_member_id=members[0].id,
        payer_member_id=members[0].id,
        description="Market",
        total_amount=100_000,
        split_type=SplitType.EQUAL,
        source_type=SourceType.TEXT,
        status=ExpenseStatus.CONFIRMED,
    )
    store.expenses[exp.id] = exp

    service = _make_service(store)

    # Member cannot create
    with pytest.raises(PermissionDeniedError):
        await service.create_category(CHAT_ID, 2, "Snacks")

    # Length validation (2-30 stripped)
    with pytest.raises(ValidationError):
        await service.create_category(CHAT_ID, 1, " A ")
    with pytest.raises(ValidationError):
        await service.create_category(CHAT_ID, 1, "x" * 31)

    # Duplicate of default (case-insensitive)
    with pytest.raises(ConflictError):
        await service.create_category(CHAT_ID, 1, "  groceries ")

    created = await service.create_category(CHAT_ID, 1, "  Pet Care  ")
    assert created.name == "Pet Care"
    assert not created.is_default

    # Duplicate of custom (case-insensitive)
    with pytest.raises(ConflictError):
        await service.create_category(CHAT_ID, 1, "pet care")

    # Case-only rename on same category succeeds
    renamed_case = await service.rename_category(CHAT_ID, 1, created.id, "pet care")
    assert renamed_case.name == "pet care"

    renamed = await service.rename_category(CHAT_ID, 1, created.id, "Thú cưng")
    assert renamed.name == "Thú cưng"

    # Cannot rename or archive default categories
    with pytest.raises(ValidationError):
        await service.rename_category(CHAT_ID, 1, groceries.id, "Market")
    with pytest.raises(ValidationError):
        await service.archive_category(CHAT_ID, 1, groceries.id)

    # Archive custom category
    archived = await service.archive_category(CHAT_ID, 1, created.id)
    assert archived.is_archived is True

    listed_active = await service.list_categories(CHAT_ID, 2)
    assert all(not c.is_archived for c in listed_active)
    assert any(c.id == groceries.id and c.expense_count == 1 for c in listed_active)

    listed_all = await service.list_categories(CHAT_ID, 2, include_archived=True)
    assert any(c.id == created.id and c.is_archived for c in listed_all)

    # Re-adding an archived category name reactivates it instead of failing permanently.
    restored = await service.create_category(CHAT_ID, 1, "thú cưng")
    assert restored.id == created.id
    assert restored.is_archived is False
    await service.archive_category(CHAT_ID, 1, restored.id)


@pytest.mark.asyncio
async def test_uc12_max_20_active_custom_categories() -> None:
    store = InMemoryStore()
    _seed_room(store)
    service = _make_service(store)

    cats = []
    for i in range(20):
        cats.append(await service.create_category(CHAT_ID, 1, f"Custom {i:02d}"))

    with pytest.raises(ValidationError):
        await service.create_category(CHAT_ID, 1, "Custom 20")

    # Archiving one frees a slot for another active custom category
    await service.archive_category(CHAT_ID, 1, cats[0].id)
    created_21 = await service.create_category(CHAT_ID, 1, "Custom 20")
    assert created_21.name == "Custom 20"


# --- UC13 Window Vote tests --------------------------------------------------


@pytest.mark.asyncio
async def test_uc13_open_vote_validation_and_multi_choice_and_early_close() -> None:
    store = InMemoryStore()
    room, members = _seed_room(store)
    durations = DurationSettings(rep_vote_period_minutes=10)
    service = _make_service(store, durations=durations)
    t0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

    # Non-rep cannot open
    with pytest.raises(PermissionDeniedError):
        await service.open_initial_vote(CHAT_ID, 2, 24, now=t0)

    # Invalid period hours
    with pytest.raises(ValidationError):
        await service.open_initial_vote(CHAT_ID, 1, 36, now=t0)

    vote = await service.open_initial_vote(CHAT_ID, 1, 24, now=t0)
    assert vote.status == WindowVoteStatus.OPEN
    assert vote.voting_period_minutes == 10
    assert vote.ends_at == t0 + timedelta(minutes=10)

    # Cannot open second vote while open
    with pytest.raises(ConflictError):
        await service.open_initial_vote(CHAT_ID, 1, 48, now=t0)

    # Out-of-range proposal rejected (AF05)
    with pytest.raises(ValidationError):
        await service.add_proposal(CHAT_ID, 1, 60, now=t0)
    with pytest.raises(ValidationError):
        await service.add_proposal(CHAT_ID, 1, 31 * 1440, now=t0)

    # Hao proposes 2 days (auto-casts Hao's ballot)
    p1 = await service.add_proposal(CHAT_ID, 1, 2880, now=t0)
    assert not p1.already_exists and not p1.early_closed
    assert p1.proposal.ballot_count == 1 and p1.proposal.voted_by_me

    # Lan proposes same value 2880 -> already_exists=True without auto-casting (AF06)
    dup = await service.add_proposal(CHAT_ID, 2, 2880, now=t0)
    assert dup.already_exists is True
    assert dup.proposal.id == p1.proposal.id
    assert dup.proposal.ballot_count == 1
    assert dup.proposal.voted_by_me is False

    # Lan proposes 3 days (4320) -> auto-casts for 4320
    p2 = await service.add_proposal(CHAT_ID, 2, 4320, now=t0)
    assert not p2.early_closed
    assert p2.vote.voted_member_count == 2

    # Multi-choice: Lan also votes for 2880 (idempotent if repeated)
    after_multi = await service.cast_vote(CHAT_ID, 2, p1.proposal.id, now=t0)
    assert after_multi.status == WindowVoteStatus.OPEN
    await service.cast_vote(CHAT_ID, 2, p1.proposal.id, now=t0)
    p1_state = next(p for p in after_multi.proposals if p.id == p1.proposal.id)
    assert p1_state.ballot_count == 2

    # Lan removes vote on 2880 (AF08)
    after_rm = await service.remove_vote(CHAT_ID, 2, p1.proposal.id)
    assert next(p for p in after_rm.proposals if p.id == p1.proposal.id).ballot_count == 1

    # Lan votes back on 2880, then Minh (3rd/last member) votes -> 100% voted -> EARLY CLOSE!
    await service.cast_vote(CHAT_ID, 2, p1.proposal.id, now=t0)
    closed = await service.cast_vote(CHAT_ID, 3, p1.proposal.id, now=t0 + timedelta(minutes=2))
    assert closed.status == WindowVoteStatus.ADOPTED
    assert closed.adopted_window_minutes == 2880
    assert closed.closed_at == t0 + timedelta(minutes=2)
    assert room.review_timeout_minutes == 2880

    # AF02: cannot open initial vote once room has a window
    with pytest.raises(ConflictError):
        await service.open_initial_vote(CHAT_ID, 1, 24, now=t0)


@pytest.mark.asyncio
async def test_uc13_solo_room_early_close_and_tie_breaker_and_zero_ballots() -> None:
    # 1-member room early close
    store1 = InMemoryStore()
    room1, _ = _seed_room(store1, member_specs=((1, "Solo", MemberRole.ROOM_REP),))
    svc1 = _make_service(store1)
    await svc1.open_initial_vote(CHAT_ID, 1, 12)
    res1 = await svc1.add_proposal(CHAT_ID, 1, 1440)
    assert res1.early_closed is True
    assert res1.vote.status == WindowVoteStatus.ADOPTED
    assert room1.review_timeout_minutes == 1440

    # Tie-breaker (even count: 2 tied -> round((a+b)/2))
    store2 = InMemoryStore()
    room2, _ = _seed_room(store2)
    svc2 = _make_service(store2)
    t0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    v2 = await svc2.open_initial_vote(CHAT_ID, 1, 24, now=t0)
    await svc2.add_proposal(CHAT_ID, 1, 1440, now=t0)  # 1 vote
    await svc2.add_proposal(CHAT_ID, 2, 2880, now=t0)  # 1 vote
    # Finalize before Minh votes -> 1440 and 2880 tied with 1 vote each
    final2 = await svc2.finalize_vote(v2.id, now=t0 + timedelta(hours=24))
    assert final2.status == WindowVoteStatus.ADOPTED
    assert final2.adopted_window_minutes == 2160
    assert room2.review_timeout_minutes == 2160

    # Tie-breaker (odd count: 3 tied -> middle value)
    store3 = InMemoryStore()
    room3, _ = _seed_room(store3)
    svc3 = _make_service(store3)
    await svc3.open_initial_vote(CHAT_ID, 1, 24, now=t0)
    await svc3.add_proposal(CHAT_ID, 1, 1440, now=t0)
    await svc3.add_proposal(CHAT_ID, 2, 4320, now=t0)
    # 3rd member adds 7200 -> triggers early close with 1 vote each!
    res3 = await svc3.add_proposal(CHAT_ID, 3, 7200, now=t0)
    assert res3.early_closed is True
    assert res3.vote.adopted_window_minutes == 4320
    assert room3.review_timeout_minutes == 4320

    # 0 ballots -> FAILED, window unchanged
    store4 = InMemoryStore()
    room4, _ = _seed_room(store4)
    svc4 = _make_service(store4)
    v4 = await svc4.open_initial_vote(CHAT_ID, 1, 24, now=t0)
    final4 = await svc4.finalize_vote(v4.id, now=t0 + timedelta(hours=24))
    assert final4.status == WindowVoteStatus.FAILED
    assert final4.adopted_window_minutes is None
    assert room4.review_timeout_minutes is None


# --- UC15 Window Change Request tests ----------------------------------------


@pytest.mark.asyncio
async def test_uc15_change_request_cooldown_majority_no_rep_veto_and_expiry() -> None:
    store = InMemoryStore()
    room, _ = _seed_room(store, review_timeout_minutes=None)
    durations = DurationSettings(
        proposal_cooldown_minutes=7 * 24 * 60,
        change_request_open_period_minutes=3 * 24 * 60,
        change_request_vote_period_minutes=24 * 60,
    )
    service = _make_service(store, durations=durations)
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)

    # AF01: cannot request change when room has no window
    with pytest.raises(ConflictError):
        await service.create_change_request(CHAT_ID, 2, "Quá lâu", now=t0)

    # Complete initial vote at t0 + 1h
    v_init = await service.open_initial_vote(CHAT_ID, 1, 24, now=t0)
    await service.add_proposal(CHAT_ID, 1, 1440, now=t0)
    await service.finalize_vote(v_init.id, now=t0 + timedelta(hours=1))
    assert room.review_timeout_minutes == 1440

    # AF04: 7-day cooldown enforced after initial vote closed
    with pytest.raises(ConflictError):
        await service.create_change_request(
            CHAT_ID, 2, "Đổi sang 2 ngày", now=t0 + timedelta(days=3)
        )

    # After 7 days, member Lan creates change request (Rep Hao has NO veto)
    t_req = t0 + timedelta(hours=1, days=7)
    cr1 = await service.create_change_request(CHAT_ID, 2, "Đổi sang 2 ngày", now=t_req)
    assert cr1.request.status == WindowRequestStatus.OPEN
    assert cr1.request.agreement_count == 1
    assert cr1.request.required_count == 2  # > 3/2
    assert cr1.opened_vote is None

    # AF02: cannot open second change request
    with pytest.raises(ConflictError):
        await service.create_change_request(CHAT_ID, 3, "Other", now=t_req + timedelta(hours=1))

    # Member Minh agrees -> 2/3 (> 1.5) -> APPROVED without Room Rep! Opens CHANGE_REQUEST vote
    cr2 = await service.agree_change_request(
        CHAT_ID, 3, cr1.request.id, now=t_req + timedelta(hours=2)
    )
    assert cr2.request.status == WindowRequestStatus.APPROVED
    assert cr2.opened_vote is not None
    assert cr2.opened_vote.source == "CHANGE_REQUEST"
    assert cr2.opened_vote.voting_period_minutes == 24 * 60

    # AF03: cannot open change request while vote is open
    with pytest.raises(ConflictError):
        await service.create_change_request(CHAT_ID, 2, "Again", now=t_req + timedelta(hours=3))

    # Finalize the change vote, wait cooldown, then test expiration
    await service.finalize_vote(cr2.opened_vote.id, now=t_req + timedelta(hours=26))
    t_req2 = t_req + timedelta(hours=26, days=7)
    cr3 = await service.create_change_request(CHAT_ID, 2, "Thử lại", now=t_req2)
    # Not expired before ends_at
    still_open = await service.expire_change_request(
        cr3.request.id, now=t_req2 + timedelta(days=2)
    )
    assert still_open.status == WindowRequestStatus.OPEN
    # Expired at ends_at
    expired = await service.expire_change_request(
        cr3.request.id, now=t_req2 + timedelta(days=3)
    )
    assert expired.status == WindowRequestStatus.EXPIRED


@pytest.mark.asyncio
async def test_uc15_two_member_room_requires_both_agreements() -> None:
    store = InMemoryStore()
    _seed_room(
        store,
        review_timeout_minutes=1440,
        member_specs=((1, "Hao", MemberRole.ROOM_REP), (2, "Lan", MemberRole.MEMBER)),
    )
    service = _make_service(store)
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    cr = await service.create_change_request(CHAT_ID, 2, "Need 2/2", now=t0)
    assert cr.request.status == WindowRequestStatus.OPEN  # 1 is NOT > 2/2
    assert cr.request.required_count == 2
    res = await service.agree_change_request(CHAT_ID, 1, cr.request.id, now=t0)
    assert res.request.status == WindowRequestStatus.APPROVED
    assert res.opened_vote is not None


# --- BR09 & BR12 Membership & Room Rep Transfer tests ------------------------


@pytest.mark.asyncio
async def test_br09_transfer_room_rep_and_br12_leave_room() -> None:
    store = InMemoryStore()
    room, members = _seed_room(store, review_timeout_minutes=1440)
    hao, lan, minh = members
    service = _make_service(store)
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)

    # Non-rep cannot transfer
    with pytest.raises(PermissionDeniedError):
        await service.transfer_room_rep(CHAT_ID, 2, minh.id)

    # Rep transfers to Minh
    new_rep = await service.transfer_room_rep(CHAT_ID, 1, minh.id)
    assert new_rep.member_id == minh.id and new_rep.role == MemberRole.ROOM_REP
    assert hao.role == MemberRole.MEMBER

    # Blockers for Lan: PENDING expense, PAID payment, non-zero net balance
    groceries = next(c for c in store.categories.values() if c.room_id == room.id)
    exp = Expense(
        id=uuid.uuid4(),
        room_id=room.id,
        category_id=groceries.id,
        created_by_member_id=minh.id,
        payer_member_id=minh.id,
        description="Tiền nước",
        total_amount=200_000,
        split_type=SplitType.EQUAL,
        source_type=SourceType.TEXT,
        status=ExpenseStatus.PENDING,
        splits=[ExpenseSplit(id=uuid.uuid4(), member_id=lan.id, share_amount=100_000)],
    )
    store.expenses[exp.id] = exp
    pay = Payment(
        id=uuid.uuid4(),
        room_id=room.id,
        payer_member_id=lan.id,
        recipient_member_id=minh.id,
        amount=50_000,
        vietqr_payload="QR",
        status=PaymentStatus.PAID,
    )
    store.payments[pay.id] = pay
    store.net_balances[room.id] = {lan.id: -50_000, minh.id: 50_000}

    with pytest.raises(ValidationError) as exc_info:
        await service.leave_room(CHAT_ID, 2, now=t0)
    msg = exc_info.value.message
    assert "Tiền nước" in msg
    assert "50,000đ" in msg

    # Clear Lan's blockers
    exp.status = ExpenseStatus.CONFIRMED
    pay.status = PaymentStatus.RECEIVED
    store.net_balances[room.id] = {}

    # Open a change request agreed by Lan (1/3) — when Lan leaves, her agreement is removed
    cr = await service.create_change_request(CHAT_ID, 2, "Change", now=t0)
    left_lan = await service.leave_room(CHAT_ID, 2, now=t0 + timedelta(minutes=5))
    assert left_lan.status == MemberStatus.LEFT
    assert lan.status == MemberStatus.LEFT
    assert not [a for a in store.change_agreements.values() if a.member_id == lan.id]
    assert cr.request.id in store.change_requests

    # Rep Minh leaves cleanly -> transfers ROOM_REP to longest-standing active member (Hao)
    left_minh = await service.leave_room(CHAT_ID, 3, now=t0 + timedelta(minutes=10))
    assert left_minh.status == MemberStatus.LEFT
    assert left_minh.new_rep_member_id == hao.id
    assert hao.role == MemberRole.ROOM_REP
    assert minh.role == MemberRole.MEMBER


@pytest.mark.asyncio
async def test_leave_room_cleans_ballots_and_triggers_early_close_and_telegram_left() -> None:
    store = InMemoryStore()
    room, members = _seed_room(store)
    hao, lan, minh = members
    service = _make_service(store)
    t0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)

    vote = await service.open_initial_vote(CHAT_ID, 1, 24, now=t0)
    await service.add_proposal(CHAT_ID, 1, 1440, now=t0)
    await service.add_proposal(CHAT_ID, 2, 2880, now=t0)
    # Hao & Lan voted, Minh has not voted.
    # Minh has unsettled balance and leaves Telegram directly -> LEFT_PENDING_SETTLEMENT
    store.net_balances[room.id] = {minh.id: -100_000, hao.id: 100_000}
    res = await service.handle_telegram_member_left(CHAT_ID, 3, now=t0 + timedelta(minutes=1))
    assert res is not None
    assert res.status == MemberStatus.LEFT_PENDING_SETTLEMENT
    assert minh.status == MemberStatus.LEFT_PENDING_SETTLEMENT
    # Remaining 2 active members (Hao, Lan) both voted -> early close triggered!
    assert store.votes[vote.id].status == WindowVoteStatus.ADOPTED
    assert room.review_timeout_minutes == 2160  # median of 1440 and 2880

    # Rep leaves Telegram directly while unsettled -> transfers rep & LEFT_PENDING_SETTLEMENT
    res_rep = await service.handle_telegram_member_left(CHAT_ID, 1, now=t0 + timedelta(minutes=2))
    assert res_rep is not None
    assert res_rep.status == MemberStatus.LEFT_PENDING_SETTLEMENT
    assert res_rep.new_rep_member_id == lan.id
    assert lan.role == MemberRole.ROOM_REP


# --- Mini App HTTP Router tests ----------------------------------------------


@pytest.fixture
def rooms_app(settings, fake_engine):
    application = create_app(settings=settings, engine=fake_engine)
    application.include_router(rooms_api.router, prefix="/api/miniapp")
    return application


@pytest.fixture
async def rooms_client(rooms_app):
    async with rooms_app.router.lifespan_context(rooms_app):
        transport = ASGITransport(app=rooms_app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as http_client:
            yield http_client


def _auth_header(
    bot_token: str, user_id: int, start_param: str = f"room_{CHAT_ID}"
) -> dict[str, str]:
    import json

    fields = base_fields(
        user=json.dumps(
            {"id": user_id, "first_name": "User", "username": f"u{user_id}"},
            separators=(",", ":"),
        ),
        start_param=start_param,
    )
    return {"X-Telegram-Init-Data": sign_fields(fields, bot_token)}


@pytest.mark.asyncio
async def test_rooms_api_endpoints_end_to_end(rooms_app, rooms_client, settings) -> None:
    store = InMemoryStore()
    room, members = _seed_room(store)
    hao, lan, minh = members
    rooms_app.state.room_settings_service = _make_service(
        store, durations=DurationSettings(proposal_cooldown_minutes=1)
    )

    rep_headers = _auth_header(settings.telegram_bot_token, 1)
    lan_headers = _auth_header(settings.telegram_bot_token, 2)
    minh_headers = _auth_header(settings.telegram_bot_token, 3)

    # Auth required
    assert (await rooms_client.get("/api/miniapp/rooms")).status_code == 401

    # Missing room context
    no_room_headers = _auth_header(settings.telegram_bot_token, 1, start_param="group")
    assert (
        await rooms_client.get("/api/miniapp/rooms/current", headers=no_room_headers)
    ).status_code == 400

    # GET /rooms and GET /rooms/current (also via ?chat_id=)
    resp = await rooms_client.get("/api/miniapp/rooms", headers=rep_headers)
    assert resp.status_code == 200 and len(resp.json()["rooms"]) == 1

    cur = await rooms_client.get(
        f"/api/miniapp/rooms/current?chat_id={CHAT_ID}", headers=no_room_headers
    )
    assert cur.status_code == 200 and cur.json()["name"] == "P302"

    # Categories CRUD
    cat_list = await rooms_client.get("/api/miniapp/categories", headers=lan_headers)
    assert cat_list.status_code == 200 and len(cat_list.json()["categories"]) == 7

    forbidden_cat = await rooms_client.post(
        "/api/miniapp/categories", headers=lan_headers, json={"name": "Snacks"}
    )
    assert forbidden_cat.status_code == 403

    created_cat = await rooms_client.post(
        "/api/miniapp/categories", headers=rep_headers, json={"name": "Snacks"}
    )
    assert created_cat.status_code == 200
    cat_id = created_cat.json()["category"]["id"]

    renamed_cat = await rooms_client.patch(
        f"/api/miniapp/categories/{cat_id}", headers=rep_headers, json={"name": "Đồ ăn vặt"}
    )
    assert renamed_cat.status_code == 200 and renamed_cat.json()["category"]["name"] == "Đồ ăn vặt"

    archived_cat = await rooms_client.delete(
        f"/api/miniapp/categories/{cat_id}", headers=rep_headers
    )
    assert archived_cat.status_code == 200 and archived_cat.json()["category"]["is_archived"]

    # Window vote flow
    opened = await rooms_client.post(
        "/api/miniapp/window-vote/open", headers=rep_headers, json={"voting_period_hours": 24}
    )
    assert opened.status_code == 200 and opened.json()["vote"]["status"] == "OPEN"

    prop1 = await rooms_client.post(
        "/api/miniapp/window-vote/proposals",
        headers=rep_headers,
        json={"proposed_minutes": 1440},
    )
    assert prop1.status_code == 200 and not prop1.json()["already_exists"]
    prop1_id = prop1.json()["proposal"]["id"]

    prop2 = await rooms_client.post(
        "/api/miniapp/window-vote/proposals",
        headers=lan_headers,
        json={"proposed_minutes": 2880},
    )
    prop2_id = prop2.json()["proposal"]["id"]

    ballot = await rooms_client.post(
        f"/api/miniapp/window-vote/ballots/{prop1_id}", headers=lan_headers
    )
    assert ballot.status_code == 200

    unballot = await rooms_client.delete(
        f"/api/miniapp/window-vote/ballots/{prop2_id}", headers=lan_headers
    )
    assert unballot.status_code == 200

    final_ballot = await rooms_client.post(
        f"/api/miniapp/window-vote/ballots/{prop1_id}", headers=minh_headers
    )
    assert final_ballot.status_code == 200
    assert final_ballot.json()["vote"]["status"] == "ADOPTED"
    assert final_ballot.json()["vote"]["adopted_window_minutes"] == 1440

    # Backdate closed_at so 1-minute cooldown is elapsed for change request test
    for v in store.votes.values():
        v.closed_at = datetime.now(UTC) - timedelta(minutes=5)

    cr = await rooms_client.post(
        "/api/miniapp/window-change-request",
        headers=lan_headers,
        json={"reason": "Cần thêm thời gian"},
    )
    assert cr.status_code == 200
    req_id = cr.json()["request"]["id"]

    agree = await rooms_client.post(
        f"/api/miniapp/window-change-request/{req_id}/agree", headers=minh_headers
    )
    assert agree.status_code == 200
    assert agree.json()["request"]["status"] == "APPROVED"
    assert agree.json()["opened_vote"]["source"] == "CHANGE_REQUEST"

    # Transfer rep & leave room
    transfer = await rooms_client.post(
        "/api/miniapp/room/transfer-rep",
        headers=rep_headers,
        json={"new_rep_member_id": str(lan.id)},
    )
    assert transfer.status_code == 200
    assert transfer.json()["new_rep"]["member_id"] == str(lan.id)

    leave = await rooms_client.post("/api/miniapp/room/leave", headers=minh_headers)
    assert leave.status_code == 200
    assert leave.json()["result"]["status"] == "LEFT"
