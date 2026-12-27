"""Durable PostgreSQL background scheduler for deadlines, reminders, and votes."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from app.core.config import DurationSettings, get_duration_settings
from app.db.enums import (
    ExpenseStatus,
    LedgerEntryType,
    MemberStatus,
    PaymentStatus,
    ScheduledJobType,
    SourceType,
    WindowRequestStatus,
    WindowVoteStatus,
)
from app.db.models import (
    Expense,
    LedgerEntry,
    Payment,
    Room,
    RoomMember,
    ScheduledJob,
    WindowChangeRequest,
    WindowVote,
)
from app.db.unit_of_work import UnitOfWork, UnitOfWorkFactory
from app.repositories.scheduler_repository import SchedulerRepository
from app.services.balance_service import SuggestedTransfer
from app.services.debt_engine import simplify_debts
from app.services.errors import ValidationError

logger = logging.getLogger(__name__)


class SchedulerNotifier(Protocol):
    """Outbound notification interface triggered by scheduler sweeps and jobs."""

    async def notify_expense_auto_confirmed(
        self,
        *,
        room: Room,
        expense: Expense,
        members_by_id: dict[uuid.UUID, RoomMember],
    ) -> None: ...

    async def notify_expense_deadline_reminder(
        self,
        *,
        room: Room,
        expense: Expense,
        pending_members: list[RoomMember],
        remaining: timedelta,
    ) -> None: ...

    async def notify_dispute_reminder(
        self,
        *,
        room: Room,
        expense: Expense,
        members_by_id: dict[uuid.UUID, RoomMember],
    ) -> None: ...

    async def notify_debt_reminder(
        self,
        *,
        room: Room,
        member: RoomMember,
        stage: int,
        net_balance: int,
        transfers: tuple[SuggestedTransfer, ...],
    ) -> None: ...

    async def notify_payment_confirm_reminder(
        self,
        *,
        room: Room,
        payment: Payment,
        payer: RoomMember,
        recipient: RoomMember,
    ) -> None: ...

    async def notify_vote_reminder(
        self,
        *,
        room: Room,
        vote: WindowVote,
        non_voters: list[RoomMember],
        remaining: timedelta,
    ) -> None: ...

    async def notify_vote_closed(
        self,
        *,
        room: Room,
        vote: WindowVote,
    ) -> None: ...

    async def notify_change_request_expired(
        self,
        *,
        room: Room,
        request: WindowChangeRequest,
    ) -> None: ...


class NoopNotifier:
    """Default no-op notifier used when Telegram delivery is not wired."""

    async def notify_expense_auto_confirmed(
        self,
        *,
        room: Room,
        expense: Expense,
        members_by_id: dict[uuid.UUID, RoomMember],
    ) -> None:
        return None

    async def notify_expense_deadline_reminder(
        self,
        *,
        room: Room,
        expense: Expense,
        pending_members: list[RoomMember],
        remaining: timedelta,
    ) -> None:
        return None

    async def notify_dispute_reminder(
        self,
        *,
        room: Room,
        expense: Expense,
        members_by_id: dict[uuid.UUID, RoomMember],
    ) -> None:
        return None

    async def notify_debt_reminder(
        self,
        *,
        room: Room,
        member: RoomMember,
        stage: int,
        net_balance: int,
        transfers: tuple[SuggestedTransfer, ...],
    ) -> None:
        return None

    async def notify_payment_confirm_reminder(
        self,
        *,
        room: Room,
        payment: Payment,
        payer: RoomMember,
        recipient: RoomMember,
    ) -> None:
        return None

    async def notify_vote_reminder(
        self,
        *,
        room: Room,
        vote: WindowVote,
        non_voters: list[RoomMember],
        remaining: timedelta,
    ) -> None:
        return None

    async def notify_vote_closed(
        self,
        *,
        room: Room,
        vote: WindowVote,
    ) -> None:
        return None

    async def notify_change_request_expired(
        self,
        *,
        room: Room,
        request: WindowChangeRequest,
    ) -> None:
        return None


class VoteCloser(Protocol):
    async def __call__(
        self, uow: UnitOfWork, vote: WindowVote, now: datetime
    ) -> WindowVote | None: ...


class RequestExpirer(Protocol):
    async def __call__(
        self, uow: UnitOfWork, request: WindowChangeRequest, now: datetime
    ) -> WindowChangeRequest | None: ...


@dataclass(slots=True)
class SchedulerTickStats:
    """Counts of actions performed during a single :meth:`SchedulerService.tick`."""

    expenses_auto_confirmed: int = 0
    expense_deadline_reminders: int = 0
    debt_reminders_24h: int = 0
    debt_reminders_48h: int = 0
    payment_confirm_reminders: int = 0
    vote_reminders: int = 0
    votes_closed: int = 0
    change_requests_expired: int = 0
    jobs_dispatched: int = 0
    jobs_failed: int = 0


@dataclass(frozen=True, slots=True)
class _DebtReminderClaim:
    """A UC10 reminder recorded as sent; ``previous_stage`` restores it if sending fails."""

    room: Room
    member: RoomMember
    debt_since: datetime
    previous_stage: int
    stage: int
    net_balance: int
    transfers: tuple[SuggestedTransfer, ...]


def _scheduler_repo(uow: Any) -> SchedulerRepository:
    existing = getattr(uow, "scheduler", None)
    if existing is not None:
        return existing
    if hasattr(uow, "_require_session"):
        return SchedulerRepository(uow._require_session())
    session = getattr(uow, "_session", None) or getattr(uow, "session", None)
    if session is not None:
        return SchedulerRepository(session)
    raise RuntimeError("UnitOfWork does not expose a session or scheduler repository")


def _ensure_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(UTC)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


async def sync_room_debt_timers_in_uow(
    uow: UnitOfWork, room_id: uuid.UUID, now: datetime
) -> None:
    """Update continuous negative-balance ``debt_since`` timers for a room's members."""

    current_now = _ensure_utc(now)
    room = await uow.rooms.get_room(room_id)
    if room is None:
        return
    balances = dict(await uow.ledger.net_balances(room_id))
    if (
        getattr(uow, "scheduler", None) is not None
        or hasattr(uow, "_require_session")
        or getattr(uow, "_session", None) is not None
        or getattr(uow, "session", None) is not None
    ):
        inflight = await _scheduler_repo(uow).list_inflight_payments(room_id)
    elif hasattr(getattr(uow, "payments", None), "list_in_flight_payments_for_room"):
        all_in_flight = await uow.payments.list_in_flight_payments_for_room(room_id)
        inflight = [
            p for p in all_in_flight if p.status in {PaymentStatus.PAID, PaymentStatus.UNDER_REVIEW}
        ]
    else:
        inflight = []
    for payment in inflight:
        balances[payment.payer_member_id] = (
            balances.get(payment.payer_member_id, 0) + payment.amount
        )
        balances[payment.recipient_member_id] = (
            balances.get(payment.recipient_member_id, 0) - payment.amount
        )
    for member in room.members:
        balance = balances.get(member.id, 0)
        if member.status == MemberStatus.ACTIVE and balance < 0:
            if member.debt_since is None:
                member.debt_since = current_now
                member.debt_reminder_stage = 0
        else:
            member.debt_since = None
            member.debt_reminder_stage = 0
    await uow.flush()


class SchedulerService:
    """Executes durable sweeps and queued ``ScheduledJob`` tasks across all rooms."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory = UnitOfWork,
        durations: DurationSettings | None = None,
        notifier: SchedulerNotifier | None = None,
        vote_closer: VoteCloser | None = None,
        request_expirer: RequestExpirer | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._durations = durations or get_duration_settings()
        self._notifier: SchedulerNotifier = notifier or NoopNotifier()
        self._vote_closer = vote_closer
        self._request_expirer = request_expirer
        self._task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None

    # --- public lifecycle & debt sync ---------------------------------------

    async def sync_room_debt_timers(
        self, uow: UnitOfWork, room_id: uuid.UUID, now: datetime
    ) -> None:
        """Update continuous negative-balance ``debt_since`` timers for a room's members."""

        await sync_room_debt_timers_in_uow(uow, room_id, now)

    async def tick(self, now: datetime | None = None) -> SchedulerTickStats:
        """Execute one full, idempotent sweep across all scheduled workflows."""

        current_now = _ensure_utc(now)
        stats = SchedulerTickStats()
        await self._sweep_auto_confirm_expenses(current_now, stats)
        await self._sweep_expense_deadline_reminders(current_now, stats)
        await self._sweep_debt_reminders(current_now, stats)
        await self._sweep_payment_confirm_reminders(current_now, stats)
        await self._sweep_window_votes(current_now, stats)
        await self._sweep_change_requests(current_now, stats)
        await self._process_due_jobs(current_now, stats)
        return stats

    def start_background_loop(self, poll_interval_seconds: float = 15.0) -> asyncio.Task[None]:
        """Start the background scheduler loop for FastAPI lifespan."""

        if self._task is not None and not self._task.done():
            return self._task
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(
            self._run_loop(poll_interval_seconds), name="scheduler-loop"
        )
        return self._task

    async def stop_background_loop(self) -> None:
        """Gracefully stop the background scheduler loop."""

        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run_loop(self, poll_interval_seconds: float) -> None:
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Scheduler tick failed")
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=max(0.05, poll_interval_seconds)
                )
            except TimeoutError:
                continue

    # --- 1. UC06 Auto-Confirm -----------------------------------------------

    async def _sweep_auto_confirm_expenses(
        self, now: datetime, stats: SchedulerTickStats
    ) -> None:
        async with self._uow_factory() as uow:
            candidates = await _scheduler_repo(uow).find_overdue_pending_expenses(now)
        for candidate in candidates:
            outcome: tuple[Room, Expense] | None = None
            async with self._uow_factory() as uow:
                expense = await uow.expenses.get(candidate.id, for_update=True)
                if (
                    expense is not None
                    and expense.status == ExpenseStatus.PENDING
                    and not expense.auto_confirm_disabled
                    and expense.review_deadline is not None
                    and _ensure_utc(expense.review_deadline) <= now
                ):
                    outcome = await self._confirm_overdue_expense_in_uow(uow, expense, now)
                    await uow.commit()
            if outcome is not None:
                room, confirmed_expense = outcome
                members_by_id = {m.id: m for m in room.members}
                await self._safe_notify(
                    self._notifier.notify_expense_auto_confirmed(
                        room=room, expense=confirmed_expense, members_by_id=members_by_id
                    ),
                    context=f"expense auto-confirm {confirmed_expense.id}",
                )
                stats.expenses_auto_confirmed += 1

    async def _confirm_overdue_expense_in_uow(
        self, uow: UnitOfWork, expense: Expense, now: datetime
    ) -> tuple[Room, Expense] | None:
        deadline = expense.review_deadline
        if deadline is None:
            return None
        old_version = expense.version
        updated = await uow.expenses.update_if_version(
            expense.id,
            old_version,
            expected_statuses=[ExpenseStatus.PENDING],
            status=ExpenseStatus.CONFIRMED,
            auto_resolved=True,
            confirmed_at=deadline,
            cancelled_at=None,
            review_deadline=None,
        )
        if not updated:
            return None

        for approval in expense.approvals:
            if approval.expense_version == old_version:
                approval.expense_version = old_version + 1

        uow.expenses.enqueue(expense)
        await self._post_expense_ledger(uow, expense, deadline)

        repo = _scheduler_repo(uow)
        if (
            expense.source_type == SourceType.METER
            and expense.utility_type is not None
            and expense.meter_curr_reading is not None
        ):
            await repo.update_utility_last_reading(
                expense.room_id,
                expense.utility_type,
                expense.meter_curr_reading,
                billing_period=expense.billing_period,
                unit_price=expense.meter_unit_price,
                now=now,
            )

        await repo.cancel_jobs(
            expense.id,
            job_types=(
                ScheduledJobType.EXPENSE_AUTO_CONFIRM,
                ScheduledJobType.EXPENSE_DEADLINE_REMINDER,
            ),
        )
        await self.sync_room_debt_timers(uow, expense.room_id, now)
        await uow.flush()

        room = await uow.rooms.get_room(expense.room_id)
        refreshed = await uow.expenses.get(expense.id)
        if room is None or refreshed is None:
            return None
        return room, refreshed

    @staticmethod
    async def _post_expense_ledger(
        uow: UnitOfWork, expense: Expense, effective_at: datetime
    ) -> None:
        deltas = {s.member_id: -s.share_amount for s in expense.splits}
        payer = expense.payer_member_id
        deltas[payer] = deltas.get(payer, 0) + expense.total_amount
        if sum(deltas.values()):
            raise ValidationError("Split amounts must add up to the total.")
        entries = [
            LedgerEntry(
                room_id=expense.room_id,
                member_id=member_id,
                expense_id=expense.id,
                entry_type=LedgerEntryType.EXPENSE,
                amount_delta=delta,
                effective_at=effective_at,
            )
            for member_id, delta in deltas.items()
            if delta
        ]
        if entries:
            await uow.ledger.append_many(entries)

    # --- 2. UC06-AF05 Deadline Reminder -------------------------------------

    async def _sweep_expense_deadline_reminders(
        self, now: datetime, stats: SchedulerTickStats
    ) -> None:
        async with self._uow_factory() as uow:
            candidates = await _scheduler_repo(uow).find_expenses_needing_deadline_reminder(
                now,
                self._durations.deadline_reminder_before,
                self._durations.deadline_reminder_min_window_minutes,
            )
        for candidate in candidates:
            async with self._uow_factory() as uow:
                repo = _scheduler_repo(uow)
                expense = await uow.expenses.get(candidate.id, for_update=True)
                if (
                    expense is None
                    or expense.status != ExpenseStatus.PENDING
                    or expense.auto_confirm_disabled
                    or expense.review_deadline is None
                ):
                    continue
                deadline = _ensure_utc(expense.review_deadline)
                if not (
                    now < deadline <= now + self._durations.deadline_reminder_before
                    and self._durations.needs_deadline_reminder(expense.review_window_minutes)
                ):
                    continue
                if await repo.has_done_deadline_reminder(expense.id, expense.content_revision):
                    continue

                room = await uow.rooms.get_room(expense.room_id)
                if room is None:
                    continue
                pending_members = self._pending_expense_members(room, expense)
                if pending_members:
                    notified = await self._safe_notify(
                        self._notifier.notify_expense_deadline_reminder(
                            room=room,
                            expense=expense,
                            pending_members=pending_members,
                            remaining=deadline - now,
                        ),
                        context=f"expense deadline reminder {expense.id}",
                    )
                    if not notified:
                        continue
                    stats.expense_deadline_reminders += 1

                await repo.record_done_job(
                    ScheduledJobType.EXPENSE_DEADLINE_REMINDER,
                    expense.id,
                    now,
                    room_id=expense.room_id,
                    payload={
                        "content_revision": expense.content_revision,
                        "version": expense.version,
                    },
                )
                await uow.commit()

    @staticmethod
    def _pending_expense_members(room: Room, expense: Expense) -> list[RoomMember]:
        involved = {expense.payer_member_id, *(s.member_id for s in expense.splits)}
        responded = {
            approval.member_id
            for approval in expense.approvals
            if approval.expense_version == expense.version
        }
        members_by_id = {m.id: m for m in room.members}
        return [
            members_by_id[mid]
            for mid in sorted(involved - responded, key=str)
            if mid in members_by_id and members_by_id[mid].status == MemberStatus.ACTIVE
        ]

    # --- 3. UC10 Continuous Debt Reminders (24h & 48h) ----------------------

    async def _sweep_debt_reminders(self, now: datetime, stats: SchedulerTickStats) -> None:
        async with self._uow_factory() as uow:
            candidates = await _scheduler_repo(uow).find_members_for_debt_reminders(
                now,
                self._durations.debt_reminder_first,
                self._durations.debt_reminder_second,
            )
        for candidate in candidates:
            # The stage is committed before sending, so neither another worker nor a retry
            # after a crash can send the same reminder again.
            claim = await self._claim_debt_reminder(candidate.id, now)
            if claim is None:
                continue
            notified = await self._safe_notify(
                self._notifier.notify_debt_reminder(
                    room=claim.room,
                    member=claim.member,
                    stage=claim.stage,
                    net_balance=claim.net_balance,
                    transfers=claim.transfers,
                ),
                context=f"debt reminder stage={claim.stage} member={claim.member.id}",
            )
            if not notified:
                await self._release_debt_reminder(claim)
            elif claim.stage == 1:
                stats.debt_reminders_24h += 1
            else:
                stats.debt_reminders_48h += 1

    async def _claim_debt_reminder(
        self, member_id: uuid.UUID, now: datetime
    ) -> _DebtReminderClaim | None:
        """Recheck eligibility under the member's row lock and record the stage as sent."""

        async with self._uow_factory() as uow:
            member = await _scheduler_repo(uow).get_room_member(member_id, for_update=True)
            if (
                member is None
                or member.status != MemberStatus.ACTIVE
                or member.debt_since is None
            ):
                return None
            room = await uow.rooms.get_room(member.room_id)
            if room is None:
                return None

            effective = await self._compute_effective_balances(uow, room.id)
            balance = effective.get(member.id, 0)
            if balance >= 0:
                # UC10-AF01/AF02: cleared by ledger or in-flight PAID/UNDER_REVIEW payment.
                member.debt_since = None
                member.debt_reminder_stage = 0
                await uow.commit()
                return None

            previous_stage = member.debt_reminder_stage
            elapsed = now - _ensure_utc(member.debt_since)
            if previous_stage < 2 and elapsed >= self._durations.debt_reminder_second:
                # Also after downtime past 48h: one reminder, not the 24h and 48h ones in a row.
                stage = 2
            elif previous_stage == 0 and elapsed >= self._durations.debt_reminder_first:
                stage = 1
            else:
                return None

            users_with_bank = await self._users_with_bank_accounts(uow, room)
            transfers = self._transfers_for_debtor(
                room, effective, member.id, users_with_bank=users_with_bank
            )
            member.debt_reminder_stage = stage
            await uow.commit()
            return _DebtReminderClaim(
                room=room,
                member=member,
                debt_since=member.debt_since,
                previous_stage=previous_stage,
                stage=stage,
                net_balance=balance,
                transfers=transfers,
            )

    async def _release_debt_reminder(self, claim: _DebtReminderClaim) -> None:
        """Undo the claim of a reminder that failed to send, so the next sweep retries it."""

        async with self._uow_factory() as uow:
            member = await _scheduler_repo(uow).get_room_member(claim.member.id, for_update=True)
            if (
                member is not None
                and member.debt_since == claim.debt_since
                and member.debt_reminder_stage == claim.stage
            ):
                member.debt_reminder_stage = claim.previous_stage
                await uow.commit()

    async def _compute_effective_balances(
        self, uow: UnitOfWork, room_id: uuid.UUID
    ) -> dict[uuid.UUID, int]:
        balances = dict(await uow.ledger.net_balances(room_id))
        inflight = await _scheduler_repo(uow).list_inflight_payments(room_id)
        for payment in inflight:
            balances[payment.payer_member_id] = (
                balances.get(payment.payer_member_id, 0) + payment.amount
            )
            balances[payment.recipient_member_id] = (
                balances.get(payment.recipient_member_id, 0) - payment.amount
            )
        return balances

    @staticmethod
    async def _users_with_bank_accounts(uow: UnitOfWork, room: Room) -> set[uuid.UUID]:
        session = getattr(uow, "_session", None) or getattr(uow, "session", None)
        if session is None and hasattr(uow, "_require_session"):
            session = uow._require_session()
        if session is None:
            return set()
        from sqlalchemy import select as sa_select

        from app.db.models import BankAccount

        user_ids = [m.user_id for m in room.members]
        if not user_ids:
            return set()
        rows = (
            await session.scalars(
                sa_select(BankAccount.user_id).where(BankAccount.user_id.in_(user_ids))
            )
        ).all()
        return set(rows)

    @staticmethod
    def _transfers_for_debtor(
        room: Room,
        balances: dict[uuid.UUID, int],
        debtor_id: uuid.UUID,
        *,
        users_with_bank: set[uuid.UUID] | None = None,
    ) -> tuple[SuggestedTransfer, ...]:
        names = {m.id: m.user.display_name for m in room.members}
        user_ids = {m.id: m.user_id for m in room.members}
        bank_users = users_with_bank or set()
        return tuple(
            SuggestedTransfer(
                from_member_id=t.debtor,
                from_name=names.get(t.debtor, "Thành viên"),
                to_member_id=t.creditor,
                to_name=names.get(t.creditor, "Thành viên"),
                amount=t.amount,
                recipient_has_bank_account=user_ids.get(t.creditor) in bank_users,
            )
            for t in simplify_debts(balances)
            if t.debtor == debtor_id
        )

    # --- 4. UC08-AF04 Payment Confirm Reminder ------------------------------

    async def _sweep_payment_confirm_reminders(
        self, now: datetime, stats: SchedulerTickStats
    ) -> None:
        async with self._uow_factory() as uow:
            candidates = await _scheduler_repo(uow).find_payments_needing_confirm_reminder(
                now, self._durations.payment_confirm_reminder
            )
        for candidate in candidates:
            async with self._uow_factory() as uow:
                repo = _scheduler_repo(uow)
                payment = await repo.get_payment(candidate.id, for_update=True)
                if (
                    payment is None
                    or payment.status != PaymentStatus.PAID
                    or payment.paid_at is None
                    or payment.reminder_sent_at is not None
                    or _ensure_utc(payment.paid_at) > now - self._durations.payment_confirm_reminder
                ):
                    continue

                room = await uow.rooms.get_room(payment.room_id)
                if room is None:
                    continue
                members_by_id = {m.id: m for m in room.members}
                payer = members_by_id.get(payment.payer_member_id)
                recipient = members_by_id.get(payment.recipient_member_id)
                if payer is not None and recipient is not None:
                    notified = await self._safe_notify(
                        self._notifier.notify_payment_confirm_reminder(
                            room=room,
                            payment=payment,
                            payer=payer,
                            recipient=recipient,
                        ),
                        context=f"payment confirm reminder {payment.id}",
                    )
                    if not notified:
                        continue

                payment.reminder_sent_at = now
                await uow.commit()
                stats.payment_confirm_reminders += 1

    # --- 5. UC13 Window Votes & UC15 Change Requests ------------------------

    async def _sweep_window_votes(self, now: datetime, stats: SchedulerTickStats) -> None:
        async with self._uow_factory() as uow:
            repo = _scheduler_repo(uow)
            to_remind = await repo.find_votes_needing_reminder(
                now, self._durations.vote_reminder_before_end
            )
            to_close = await repo.find_overdue_window_votes(now)

        for candidate in to_remind:
            async with self._uow_factory() as uow:
                vote = await _scheduler_repo(uow).get_window_vote(candidate.id, for_update=True)
                if (
                    vote is None
                    or vote.status != WindowVoteStatus.OPEN
                    or vote.reminder_sent
                ):
                    continue
                ends_at = _ensure_utc(vote.ends_at)
                if not (now < ends_at <= now + self._durations.vote_reminder_before_end):
                    continue
                room = await uow.rooms.get_room(vote.room_id)
                if room is None:
                    continue
                voter_ids = {b.member_id for b in vote.ballots}
                non_voters = [
                    m
                    for m in room.members
                    if m.status == MemberStatus.ACTIVE and m.id not in voter_ids
                ]
                if non_voters:
                    notified = await self._safe_notify(
                        self._notifier.notify_vote_reminder(
                            room=room,
                            vote=vote,
                            non_voters=non_voters,
                            remaining=ends_at - now,
                        ),
                        context=f"vote reminder {vote.id}",
                    )
                    if not notified:
                        continue
                    stats.vote_reminders += 1
                vote.reminder_sent = True
                await uow.commit()

        for candidate in to_close:
            closed_pair: tuple[Room, WindowVote] | None = None
            async with self._uow_factory() as uow:
                repo = _scheduler_repo(uow)
                vote = await repo.get_window_vote(candidate.id, for_update=True)
                if (
                    vote is None
                    or vote.status != WindowVoteStatus.OPEN
                    or _ensure_utc(vote.ends_at) > now
                ):
                    continue
                room = await uow.rooms.get_room(vote.room_id)
                if room is None:
                    continue
                closed_vote = await self._close_vote_in_uow(uow, room, vote, now)
                await repo.cancel_jobs(
                    vote.id,
                    job_types=(
                        ScheduledJobType.WINDOW_VOTE_CLOSE,
                        ScheduledJobType.WINDOW_VOTE_REMINDER,
                    ),
                )
                await uow.commit()
                closed_pair = (room, closed_vote)

            if closed_pair is not None:
                room, closed_vote = closed_pair
                await self._safe_notify(
                    self._notifier.notify_vote_closed(room=room, vote=closed_vote),
                    context=f"vote closed {closed_vote.id}",
                )
                stats.votes_closed += 1

    async def _close_vote_in_uow(
        self, uow: UnitOfWork, room: Room, vote: WindowVote, now: datetime
    ) -> WindowVote:
        if self._vote_closer is not None:
            result = await self._vote_closer(uow, vote, now)
            return result or vote

        counts = Counter(b.proposal_id for b in vote.ballots)
        if counts:
            max_votes = max(counts.values())
            winners = [p for p in vote.proposals if counts.get(p.id, 0) == max_votes]
        else:
            winners = []

        if winners:
            # UC13-AF10: single winner or median tie-breaker among tied top proposals.
            ordered = sorted(winners, key=lambda p: p.proposed_minutes)
            winner = ordered[len(ordered) // 2]
            vote.status = WindowVoteStatus.ADOPTED
            vote.adopted_window_minutes = winner.proposed_minutes
            room.review_timeout_minutes = winner.proposed_minutes
        else:
            vote.status = WindowVoteStatus.FAILED
            vote.adopted_window_minutes = None
        vote.closed_at = now
        await uow.flush()
        return vote

    async def _sweep_change_requests(self, now: datetime, stats: SchedulerTickStats) -> None:
        async with self._uow_factory() as uow:
            overdue = await _scheduler_repo(uow).find_overdue_change_requests(now)

        for candidate in overdue:
            expired_pair: tuple[Room, WindowChangeRequest] | None = None
            async with self._uow_factory() as uow:
                repo = _scheduler_repo(uow)
                req = await repo.get_change_request(candidate.id, for_update=True)
                if (
                    req is None
                    or req.status != WindowRequestStatus.OPEN
                    or _ensure_utc(req.ends_at) > now
                ):
                    continue
                room = await uow.rooms.get_room(req.room_id)
                if room is None:
                    continue
                expired_req = await self._expire_request_in_uow(uow, req, now)
                await repo.cancel_jobs(
                    req.id, job_types=(ScheduledJobType.WINDOW_REQUEST_EXPIRE,)
                )
                await uow.commit()
                expired_pair = (room, expired_req)

            if expired_pair is not None:
                room, expired_req = expired_pair
                await self._safe_notify(
                    self._notifier.notify_change_request_expired(room=room, request=expired_req),
                    context=f"change request expired {expired_req.id}",
                )
                stats.change_requests_expired += 1

    async def _expire_request_in_uow(
        self, uow: UnitOfWork, req: WindowChangeRequest, now: datetime
    ) -> WindowChangeRequest:
        if self._request_expirer is not None:
            result = await self._request_expirer(uow, req, now)
            return result or req

        req.status = WindowRequestStatus.EXPIRED
        req.closed_at = now
        await uow.flush()
        return req

    # --- 6. Generic ScheduledJob processor ----------------------------------

    async def _process_due_jobs(self, now: datetime, stats: SchedulerTickStats) -> None:
        async with self._uow_factory() as uow:
            claimed = await _scheduler_repo(uow).claim_due_jobs(now)
            await uow.commit()

        for job in claimed:
            try:
                async with self._uow_factory() as uow:
                    repo = _scheduler_repo(uow)
                    persisted = await repo.get_job(job.id, for_update=True)
                    if persisted is None:
                        continue
                    await self._dispatch_job(uow, repo, persisted, now)
                    await repo.mark_done(persisted, now)
                    await uow.commit()
                stats.jobs_dispatched += 1
            except Exception as exc:
                logger.warning("ScheduledJob %s (%s) failed: %s", job.id, job.job_type, exc)
                async with self._uow_factory() as uow:
                    repo = _scheduler_repo(uow)
                    persisted = await repo.get_job(job.id, for_update=True)
                    if persisted is not None:
                        delay_seconds = min(3600, 30 * (2 ** min(persisted.attempts, 10)))
                        await repo.mark_failed(
                            persisted,
                            f"{type(exc).__name__}: {exc}",
                            retry_at=now + timedelta(seconds=delay_seconds),
                        )
                        await uow.commit()
                stats.jobs_failed += 1

    async def _dispatch_job(
        self,
        uow: UnitOfWork,
        repo: SchedulerRepository,
        job: ScheduledJob,
        now: datetime,
    ) -> None:
        if job.job_type == ScheduledJobType.DISPUTE_REMINDER:
            await self._handle_dispute_reminder_job(uow, repo, job, now)
        elif job.job_type == ScheduledJobType.EXPENSE_AUTO_CONFIRM:
            expense = await uow.expenses.get(job.target_id, for_update=True)
            if (
                expense is not None
                and expense.status == ExpenseStatus.PENDING
                and not expense.auto_confirm_disabled
                and expense.review_deadline is not None
                and _ensure_utc(expense.review_deadline) <= now
            ):
                outcome = await self._confirm_overdue_expense_in_uow(uow, expense, now)
                if outcome is not None:
                    room, confirmed = outcome
                    await self._notifier.notify_expense_auto_confirmed(
                        room=room,
                        expense=confirmed,
                        members_by_id={m.id: m for m in room.members},
                    )
        elif job.job_type == ScheduledJobType.EXPENSE_DEADLINE_REMINDER:
            expense = await uow.expenses.get(job.target_id, for_update=True)
            if (
                expense is not None
                and expense.status == ExpenseStatus.PENDING
                and not expense.auto_confirm_disabled
                and expense.review_deadline is not None
                and _ensure_utc(expense.review_deadline) > now
            ):
                room = await uow.rooms.get_room(expense.room_id)
                if room is not None:
                    pending = self._pending_expense_members(room, expense)
                    if pending:
                        await self._notifier.notify_expense_deadline_reminder(
                            room=room,
                            expense=expense,
                            pending_members=pending,
                            remaining=_ensure_utc(expense.review_deadline) - now,
                        )
        elif job.job_type == ScheduledJobType.PAYMENT_CONFIRM_REMINDER:
            payment = await repo.get_payment(job.target_id, for_update=True)
            if (
                payment is not None
                and payment.status == PaymentStatus.PAID
                and payment.reminder_sent_at is None
            ):
                room = await uow.rooms.get_room(payment.room_id)
                if room is not None:
                    members_by_id = {m.id: m for m in room.members}
                    payer = members_by_id.get(payment.payer_member_id)
                    recipient = members_by_id.get(payment.recipient_member_id)
                    if payer is not None and recipient is not None:
                        await self._notifier.notify_payment_confirm_reminder(
                            room=room, payment=payment, payer=payer, recipient=recipient
                        )
                    payment.reminder_sent_at = now
        elif job.job_type in (
            ScheduledJobType.DEBT_REMINDER_24H,
            ScheduledJobType.DEBT_REMINDER_48H,
        ):
            member = await uow.rooms.get_member(job.target_id)
            if member is not None and member.status == MemberStatus.ACTIVE:
                room = await uow.rooms.get_room(member.room_id)
                if room is not None:
                    effective = await self._compute_effective_balances(uow, room.id)
                    balance = effective.get(member.id, 0)
                    if balance >= 0:
                        member.debt_since = None
                        member.debt_reminder_stage = 0
                    else:
                        stage = 1 if job.job_type == ScheduledJobType.DEBT_REMINDER_24H else 2
                        if member.debt_reminder_stage < stage:
                            users_with_bank = await self._users_with_bank_accounts(uow, room)
                            transfers = self._transfers_for_debtor(
                                room, effective, member.id, users_with_bank=users_with_bank
                            )
                            await self._notifier.notify_debt_reminder(
                                room=room,
                                member=member,
                                stage=stage,
                                net_balance=balance,
                                transfers=transfers,
                            )
                            member.debt_reminder_stage = stage
        elif job.job_type == ScheduledJobType.WINDOW_VOTE_REMINDER:
            vote = await repo.get_window_vote(job.target_id, for_update=True)
            if vote is not None and vote.status == WindowVoteStatus.OPEN and not vote.reminder_sent:
                room = await uow.rooms.get_room(vote.room_id)
                if room is not None:
                    voter_ids = {b.member_id for b in vote.ballots}
                    non_voters = [
                        m
                        for m in room.members
                        if m.status == MemberStatus.ACTIVE and m.id not in voter_ids
                    ]
                    if non_voters:
                        await self._notifier.notify_vote_reminder(
                            room=room,
                            vote=vote,
                            non_voters=non_voters,
                            remaining=_ensure_utc(vote.ends_at) - now,
                        )
                    vote.reminder_sent = True
        elif job.job_type == ScheduledJobType.WINDOW_VOTE_CLOSE:
            vote = await repo.get_window_vote(job.target_id, for_update=True)
            if (
                vote is not None
                and vote.status == WindowVoteStatus.OPEN
                and _ensure_utc(vote.ends_at) <= now
            ):
                room = await uow.rooms.get_room(vote.room_id)
                if room is not None:
                    closed_vote = await self._close_vote_in_uow(uow, room, vote, now)
                    await self._notifier.notify_vote_closed(room=room, vote=closed_vote)
        elif job.job_type == ScheduledJobType.WINDOW_REQUEST_EXPIRE:
            req = await repo.get_change_request(job.target_id, for_update=True)
            if (
                req is not None
                and req.status == WindowRequestStatus.OPEN
                and _ensure_utc(req.ends_at) <= now
            ):
                room = await uow.rooms.get_room(req.room_id)
                if room is not None:
                    expired_req = await self._expire_request_in_uow(uow, req, now)
                    await self._notifier.notify_change_request_expired(
                        room=room, request=expired_req
                    )

    async def _handle_dispute_reminder_job(
        self,
        uow: UnitOfWork,
        repo: SchedulerRepository,
        job: ScheduledJob,
        now: datetime,
    ) -> None:
        expense = await uow.expenses.get(job.target_id, for_update=True)
        if expense is None or expense.status != ExpenseStatus.DISPUTED:
            return
        expected_revision = (job.payload or {}).get("content_revision")
        if expected_revision is not None and expense.content_revision != expected_revision:
            return
        room = await uow.rooms.get_room(expense.room_id)
        if room is None:
            return
        members_by_id = {m.id: m for m in room.members}
        await self._notifier.notify_dispute_reminder(
            room=room, expense=expense, members_by_id=members_by_id
        )
        await repo.enqueue_job(
            ScheduledJobType.DISPUTE_REMINDER,
            expense.id,
            now + self._durations.dispute_reminder_interval,
            room_id=expense.room_id,
            payload={"content_revision": expense.content_revision},
        )

    @staticmethod
    async def _safe_notify(coro: Any, *, context: str) -> bool:
        try:
            await coro
        except Exception:
            logger.exception("Scheduler notification failed (%s)", context)
            return False
        return True
