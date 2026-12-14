"""Persistence for window voting, window change requests, room queries, and BR12 checks."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import delete, func, or_, select

from app.db.enums import (
    ExpenseStatus,
    MemberStatus,
    PaymentStatus,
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
from app.repositories.base_repository import BaseRepository


class WindowVoteRepository(BaseRepository):
    """Queries and writes for UC12, UC13, UC15, multi-room listing, and BR12 membership checks."""

    # --- room & member helpers -----------------------------------------------

    async def list_active_members(self, room_id: uuid.UUID) -> list[RoomMember]:
        stmt = (
            select(RoomMember)
            .where(RoomMember.room_id == room_id, RoomMember.status == MemberStatus.ACTIVE)
            .order_by(RoomMember.joined_at, RoomMember.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def list_active_rooms_for_user(
        self, telegram_user_id: int
    ) -> list[tuple[Room, RoomMember]]:
        stmt = (
            select(Room, RoomMember)
            .join(RoomMember, RoomMember.room_id == Room.id)
            .join(User, User.id == RoomMember.user_id)
            .where(
                User.telegram_user_id == telegram_user_id,
                RoomMember.status == MemberStatus.ACTIVE,
            )
            .order_by(RoomMember.joined_at, Room.name, Room.id)
        )
        rows = await self._session.execute(stmt)
        return [(room, member) for room, member in rows.all()]

    async def count_active_custom_categories(self, room_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(Category)
            .where(
                Category.room_id == room_id,
                Category.is_default.is_(False),
                Category.is_archived.is_(False),
            )
        )
        return int((await self._session.scalar(stmt)) or 0)

    async def category_expense_counts(self, room_id: uuid.UUID) -> dict[uuid.UUID, int]:
        stmt = (
            select(Expense.category_id, func.count())
            .where(Expense.room_id == room_id)
            .group_by(Expense.category_id)
        )
        rows = await self._session.execute(stmt)
        return {category_id: int(count) for category_id, count in rows.all()}

    async def list_blocking_expenses_for_member(
        self, room_id: uuid.UUID, member_id: uuid.UUID
    ) -> list[Expense]:
        split_expense_ids = select(ExpenseSplit.expense_id).where(
            ExpenseSplit.member_id == member_id
        )
        stmt = (
            select(Expense)
            .where(
                Expense.room_id == room_id,
                Expense.status.in_([ExpenseStatus.PENDING, ExpenseStatus.DISPUTED]),
                or_(
                    Expense.created_by_member_id == member_id,
                    Expense.payer_member_id == member_id,
                    Expense.id.in_(split_expense_ids),
                ),
            )
            .order_by(Expense.created_at.desc(), Expense.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def list_blocking_payments_for_member(
        self, room_id: uuid.UUID, member_id: uuid.UUID
    ) -> list[Payment]:
        stmt = (
            select(Payment)
            .where(
                Payment.room_id == room_id,
                Payment.status.in_([PaymentStatus.PAID, PaymentStatus.UNDER_REVIEW]),
                or_(
                    Payment.payer_member_id == member_id,
                    Payment.recipient_member_id == member_id,
                ),
            )
            .order_by(Payment.created_at.desc(), Payment.id)
        )
        return list((await self._session.scalars(stmt)).all())

    # --- window votes --------------------------------------------------------

    async def get_vote(
        self, vote_id: uuid.UUID, *, for_update: bool = False
    ) -> WindowVote | None:
        stmt = (
            select(WindowVote)
            .where(WindowVote.id == vote_id)
            .execution_options(populate_existing=True)
        )
        if for_update:
            stmt = stmt.with_for_update(of=WindowVote)
        return (await self._session.scalars(stmt)).one_or_none()

    async def get_open_vote(
        self, room_id: uuid.UUID, *, for_update: bool = False
    ) -> WindowVote | None:
        stmt = (
            select(WindowVote)
            .where(WindowVote.room_id == room_id, WindowVote.status == WindowVoteStatus.OPEN)
            .execution_options(populate_existing=True)
        )
        if for_update:
            stmt = stmt.with_for_update(of=WindowVote)
        return (await self._session.scalars(stmt)).one_or_none()

    async def add_vote(self, vote: WindowVote) -> WindowVote:
        self._session.add(vote)
        await self._session.flush()
        return vote

    async def get_proposal(self, proposal_id: uuid.UUID) -> WindowVoteProposal | None:
        return await self._session.get(WindowVoteProposal, proposal_id)

    async def get_proposal_by_minutes(
        self, vote_id: uuid.UUID, proposed_minutes: int
    ) -> WindowVoteProposal | None:
        stmt = select(WindowVoteProposal).where(
            WindowVoteProposal.vote_id == vote_id,
            WindowVoteProposal.proposed_minutes == proposed_minutes,
        )
        return (await self._session.scalars(stmt)).one_or_none()

    async def list_proposals_for_vote(self, vote_id: uuid.UUID) -> list[WindowVoteProposal]:
        stmt = (
            select(WindowVoteProposal)
            .where(WindowVoteProposal.vote_id == vote_id)
            .order_by(WindowVoteProposal.proposed_minutes, WindowVoteProposal.id)
            .execution_options(populate_existing=True)
        )
        return list((await self._session.scalars(stmt)).all())

    async def add_proposal(self, proposal: WindowVoteProposal) -> WindowVoteProposal:
        self._session.add(proposal)
        await self._session.flush()
        return proposal

    async def get_ballot(
        self, proposal_id: uuid.UUID, member_id: uuid.UUID
    ) -> WindowVoteBallot | None:
        stmt = select(WindowVoteBallot).where(
            WindowVoteBallot.proposal_id == proposal_id,
            WindowVoteBallot.member_id == member_id,
        )
        return (await self._session.scalars(stmt)).one_or_none()

    async def add_ballot(self, ballot: WindowVoteBallot) -> WindowVoteBallot:
        self._session.add(ballot)
        await self._session.flush()
        return ballot

    async def count_ballots_for_proposal(self, proposal_id: uuid.UUID) -> int:
        stmt = (
            select(func.count())
            .select_from(WindowVoteBallot)
            .where(WindowVoteBallot.proposal_id == proposal_id)
        )
        return int((await self._session.scalar(stmt)) or 0)

    async def list_ballots_for_vote(self, vote_id: uuid.UUID) -> list[WindowVoteBallot]:
        stmt = (
            select(WindowVoteBallot)
            .where(WindowVoteBallot.vote_id == vote_id)
            .order_by(WindowVoteBallot.created_at, WindowVoteBallot.id)
            .execution_options(populate_existing=True)
        )
        return list((await self._session.scalars(stmt)).all())

    async def delete_ballot(self, proposal_id: uuid.UUID, member_id: uuid.UUID) -> bool:
        stmt = (
            delete(WindowVoteBallot)
            .where(
                WindowVoteBallot.proposal_id == proposal_id,
                WindowVoteBallot.member_id == member_id,
            )
            .execution_options(synchronize_session="fetch")
        )
        result = await self._session.execute(stmt)
        return (result.rowcount or 0) > 0

    async def delete_member_ballots_in_vote(
        self, vote_id: uuid.UUID, member_id: uuid.UUID
    ) -> int:
        stmt = (
            delete(WindowVoteBallot)
            .where(
                WindowVoteBallot.vote_id == vote_id,
                WindowVoteBallot.member_id == member_id,
            )
            .execution_options(synchronize_session="fetch")
        )
        result = await self._session.execute(stmt)
        return int(result.rowcount or 0)

    # --- window change requests ----------------------------------------------

    async def get_change_request(
        self, request_id: uuid.UUID, *, for_update: bool = False
    ) -> WindowChangeRequest | None:
        stmt = (
            select(WindowChangeRequest)
            .where(WindowChangeRequest.id == request_id)
            .execution_options(populate_existing=True)
        )
        if for_update:
            stmt = stmt.with_for_update(of=WindowChangeRequest)
        return (await self._session.scalars(stmt)).one_or_none()

    async def get_open_change_request(
        self, room_id: uuid.UUID, *, for_update: bool = False
    ) -> WindowChangeRequest | None:
        stmt = (
            select(WindowChangeRequest)
            .where(
                WindowChangeRequest.room_id == room_id,
                WindowChangeRequest.status == WindowRequestStatus.OPEN,
            )
            .execution_options(populate_existing=True)
        )
        if for_update:
            stmt = stmt.with_for_update(of=WindowChangeRequest)
        return (await self._session.scalars(stmt)).one_or_none()

    async def add_change_request(self, request: WindowChangeRequest) -> WindowChangeRequest:
        self._session.add(request)
        await self._session.flush()
        return request

    async def get_agreement(
        self, request_id: uuid.UUID, member_id: uuid.UUID
    ) -> WindowChangeAgreement | None:
        stmt = select(WindowChangeAgreement).where(
            WindowChangeAgreement.request_id == request_id,
            WindowChangeAgreement.member_id == member_id,
        )
        return (await self._session.scalars(stmt)).one_or_none()

    async def add_agreement(self, agreement: WindowChangeAgreement) -> WindowChangeAgreement:
        self._session.add(agreement)
        await self._session.flush()
        return agreement

    async def list_agreements_for_request(
        self, request_id: uuid.UUID
    ) -> list[WindowChangeAgreement]:
        stmt = (
            select(WindowChangeAgreement)
            .where(WindowChangeAgreement.request_id == request_id)
            .order_by(WindowChangeAgreement.created_at, WindowChangeAgreement.id)
            .execution_options(populate_existing=True)
        )
        return list((await self._session.scalars(stmt)).all())

    async def delete_member_agreements_in_request(
        self, request_id: uuid.UUID, member_id: uuid.UUID
    ) -> int:
        stmt = (
            delete(WindowChangeAgreement)
            .where(
                WindowChangeAgreement.request_id == request_id,
                WindowChangeAgreement.member_id == member_id,
            )
            .execution_options(synchronize_session="fetch")
        )
        result = await self._session.execute(stmt)
        return int(result.rowcount or 0)

    # --- cooldown timestamps (BR11) ------------------------------------------

    async def get_last_closed_vote_at(self, room_id: uuid.UUID) -> datetime | None:
        stmt = select(func.max(WindowVote.closed_at)).where(
            WindowVote.room_id == room_id,
            WindowVote.closed_at.is_not(None),
        )
        return await self._session.scalar(stmt)

    async def get_last_closed_change_request_at(self, room_id: uuid.UUID) -> datetime | None:
        stmt = select(func.max(WindowChangeRequest.closed_at)).where(
            WindowChangeRequest.room_id == room_id,
            WindowChangeRequest.closed_at.is_not(None),
        )
        return await self._session.scalar(stmt)

    async def get_last_closed_window_event_at(self, room_id: uuid.UUID) -> datetime | None:
        vote_closed = await self.get_last_closed_vote_at(room_id)
        req_closed = await self.get_last_closed_change_request_at(room_id)
        candidates = [ts for ts in (vote_closed, req_closed) if ts is not None]
        return max(candidates) if candidates else None
