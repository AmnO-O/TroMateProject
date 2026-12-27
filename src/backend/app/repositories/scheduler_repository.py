from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import String, and_, cast, or_, select, update

from app.db.enums import (
    ExpenseStatus,
    MemberStatus,
    PaymentStatus,
    ScheduledJobStatus,
    ScheduledJobType,
    UtilityType,
    WindowRequestStatus,
    WindowVoteStatus,
)
from app.db.models import (
    Expense,
    Payment,
    RoomMember,
    RoomUtilitySetting,
    ScheduledJob,
    WindowChangeRequest,
    WindowVote,
)
from app.repositories.base_repository import BaseRepository


class SchedulerRepository(BaseRepository):
    """Persistence for durable scheduled jobs and time-based sweep queries."""

    # --- durable scheduled_jobs queue ---------------------------------------

    async def get_job(
        self, job_id: uuid.UUID, *, for_update: bool = False
    ) -> ScheduledJob | None:
        stmt = (
            select(ScheduledJob)
            .where(ScheduledJob.id == job_id)
            .execution_options(populate_existing=True)
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.scalars(stmt)).one_or_none()

    async def enqueue_job(
        self,
        job_type: ScheduledJobType,
        target_id: uuid.UUID,
        run_at: datetime,
        *,
        room_id: uuid.UUID | None = None,
        payload: dict[str, Any] | None = None,
    ) -> ScheduledJob:
        """Insert a ``PENDING`` job, deduplicating any existing ``PENDING`` job for the target."""

        normalized_payload = dict(payload or {})
        stmt = (
            select(ScheduledJob)
            .where(
                ScheduledJob.job_type == job_type,
                ScheduledJob.target_id == target_id,
                ScheduledJob.status == ScheduledJobStatus.PENDING,
            )
            .order_by(ScheduledJob.created_at, ScheduledJob.id)
        )
        existing = list((await self._session.scalars(stmt)).all())
        if len(existing) == 1:
            current = existing[0]
            if (
                current.run_at == run_at
                and current.room_id == room_id
                and current.payload == normalized_payload
            ):
                return current
        for obsolete in existing:
            obsolete.status = ScheduledJobStatus.CANCELLED

        job = ScheduledJob(
            job_type=job_type,
            status=ScheduledJobStatus.PENDING,
            room_id=room_id,
            target_id=target_id,
            run_at=run_at,
            payload=normalized_payload,
        )
        self._session.add(job)
        await self._session.flush()
        return job

    async def record_done_job(
        self,
        job_type: ScheduledJobType,
        target_id: uuid.UUID,
        now: datetime,
        *,
        room_id: uuid.UUID | None = None,
        payload: dict[str, Any] | None = None,
    ) -> ScheduledJob:
        """Record an already-executed one-shot sweep job as ``DONE``."""

        job = ScheduledJob(
            job_type=job_type,
            status=ScheduledJobStatus.DONE,
            room_id=room_id,
            target_id=target_id,
            run_at=now,
            completed_at=now,
            payload=dict(payload or {}),
        )
        self._session.add(job)
        await self._session.flush()
        return job

    async def has_done_deadline_reminder(
        self, expense_id: uuid.UUID, content_revision: int
    ) -> bool:
        """Return whether a deadline reminder was already sent for this expense revision."""

        stmt = (
            select(ScheduledJob.id)
            .where(
                ScheduledJob.job_type == ScheduledJobType.EXPENSE_DEADLINE_REMINDER,
                ScheduledJob.target_id == expense_id,
                ScheduledJob.status == ScheduledJobStatus.DONE,
                or_(
                    ScheduledJob.payload["content_revision"].astext.is_(None),
                    ScheduledJob.payload["content_revision"].astext == str(content_revision),
                ),
            )
            .limit(1)
        )
        return (await self._session.scalars(stmt)).first() is not None

    async def cancel_jobs(
        self,
        target_id: uuid.UUID,
        *,
        job_types: Collection[ScheduledJobType] | None = None,
    ) -> int:
        """Cancel ``PENDING`` jobs matching ``target_id`` (and optional ``job_types``)."""

        stmt = (
            update(ScheduledJob)
            .where(
                ScheduledJob.target_id == target_id,
                ScheduledJob.status == ScheduledJobStatus.PENDING,
            )
            .values(status=ScheduledJobStatus.CANCELLED)
            .execution_options(synchronize_session="fetch")
        )
        if job_types:
            stmt = stmt.where(ScheduledJob.job_type.in_(list(job_types)))
        result = await self._session.execute(stmt)
        return result.rowcount or 0

    async def claim_due_jobs(
        self,
        now: datetime,
        *,
        limit: int = 20,
        lease_timeout: timedelta = timedelta(minutes=5),
        max_attempts: int = 5,
    ) -> list[ScheduledJob]:
        """Claim due ``PENDING`` jobs or stale ``RUNNING`` jobs using ``FOR UPDATE SKIP LOCKED``."""

        stale_before = now - lease_timeout
        await self._session.execute(
            update(ScheduledJob)
            .where(
                ScheduledJob.status == ScheduledJobStatus.RUNNING,
                ScheduledJob.locked_at <= stale_before,
                ScheduledJob.attempts >= max_attempts,
            )
            .values(
                status=ScheduledJobStatus.FAILED,
                locked_at=None,
                last_error="Lease expired after max attempts",
            )
        )
        stmt = (
            select(ScheduledJob)
            .where(
                or_(
                    (ScheduledJob.status == ScheduledJobStatus.PENDING)
                    & (ScheduledJob.run_at <= now),
                    (ScheduledJob.status == ScheduledJobStatus.RUNNING)
                    & (ScheduledJob.locked_at <= stale_before)
                    & (ScheduledJob.attempts < max_attempts),
                )
            )
            .order_by(ScheduledJob.run_at, ScheduledJob.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        jobs = list((await self._session.scalars(stmt)).all())
        for job in jobs:
            if job.status == ScheduledJobStatus.RUNNING:
                job.attempts += 1
            job.status = ScheduledJobStatus.RUNNING
            job.locked_at = now
        if jobs:
            await self._session.flush()
        return jobs

    async def mark_done(self, job: ScheduledJob, now: datetime) -> None:
        job.status = ScheduledJobStatus.DONE
        job.completed_at = now
        job.locked_at = None
        job.last_error = None
        await self._session.flush()

    async def mark_failed(
        self,
        job: ScheduledJob,
        error: str,
        *,
        retry_at: datetime | None = None,
        max_attempts: int = 5,
    ) -> None:
        job.attempts += 1
        job.last_error = error
        job.locked_at = None
        if retry_at is not None and job.attempts < max_attempts:
            job.status = ScheduledJobStatus.PENDING
            job.run_at = retry_at
        else:
            job.status = ScheduledJobStatus.FAILED
        await self._session.flush()

    # --- sweep helpers ------------------------------------------------------

    async def find_overdue_pending_expenses(self, now: datetime) -> list[Expense]:
        """All rooms: ``PENDING`` expenses whose ``review_deadline <= now``."""

        stmt = (
            select(Expense)
            .where(
                Expense.status == ExpenseStatus.PENDING,
                Expense.auto_confirm_disabled.is_(False),
                Expense.review_deadline.is_not(None),
                Expense.review_deadline <= now,
            )
            .order_by(Expense.review_deadline, Expense.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def find_expenses_needing_deadline_reminder(
        self,
        now: datetime,
        before_delta: timedelta,
        min_window_minutes: int,
    ) -> list[Expense]:
        """UC06-AF05: pending expenses with window > min_window within ``before_delta``."""

        already_sent = (
            select(ScheduledJob.id)
            .where(
                ScheduledJob.job_type == ScheduledJobType.EXPENSE_DEADLINE_REMINDER,
                ScheduledJob.target_id == Expense.id,
                ScheduledJob.status == ScheduledJobStatus.DONE,
                or_(
                    ScheduledJob.payload["content_revision"].astext.is_(None),
                    ScheduledJob.payload["content_revision"].astext
                    == cast(Expense.content_revision, String),
                ),
            )
            .exists()
        )
        stmt = (
            select(Expense)
            .where(
                Expense.status == ExpenseStatus.PENDING,
                Expense.auto_confirm_disabled.is_(False),
                Expense.review_deadline.is_not(None),
                Expense.review_deadline > now,
                Expense.review_deadline <= now + before_delta,
                Expense.review_window_minutes.is_not(None),
                Expense.review_window_minutes > min_window_minutes,
                ~already_sent,
            )
            .order_by(Expense.review_deadline, Expense.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def find_overdue_window_votes(self, now: datetime) -> list[WindowVote]:
        """UC13: ``OPEN`` votes whose voting period ended at or before ``now``."""

        stmt = (
            select(WindowVote)
            .where(
                WindowVote.status == WindowVoteStatus.OPEN,
                WindowVote.ends_at <= now,
            )
            .order_by(WindowVote.ends_at, WindowVote.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def find_votes_needing_reminder(
        self, now: datetime, before_delta: timedelta
    ) -> list[WindowVote]:
        """UC13: ``OPEN`` votes within ``before_delta`` of closing without a reminder sent."""

        stmt = (
            select(WindowVote)
            .where(
                WindowVote.status == WindowVoteStatus.OPEN,
                WindowVote.reminder_sent.is_(False),
                WindowVote.ends_at > now,
                WindowVote.ends_at <= now + before_delta,
            )
            .order_by(WindowVote.ends_at, WindowVote.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def find_overdue_change_requests(self, now: datetime) -> list[WindowChangeRequest]:
        """UC15: ``OPEN`` window change requests whose 3-day window ended at or before ``now``."""

        stmt = (
            select(WindowChangeRequest)
            .where(
                WindowChangeRequest.status == WindowRequestStatus.OPEN,
                WindowChangeRequest.ends_at <= now,
            )
            .order_by(WindowChangeRequest.ends_at, WindowChangeRequest.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def find_payments_needing_confirm_reminder(
        self, now: datetime, confirm_delay: timedelta
    ) -> list[Payment]:
        """UC08-AF04: ``PAID`` payments waiting >= ``confirm_delay`` without a reminder."""

        cutoff = now - confirm_delay
        stmt = (
            select(Payment)
            .where(
                Payment.status == PaymentStatus.PAID,
                Payment.paid_at.is_not(None),
                Payment.paid_at <= cutoff,
                Payment.reminder_sent_at.is_(None),
            )
            .order_by(Payment.paid_at, Payment.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def find_members_for_debt_reminders(
        self,
        now: datetime,
        first_delay: timedelta,
        second_delay: timedelta,
    ) -> list[RoomMember]:
        """UC10: ``ACTIVE`` members whose continuous negative balance reached 24h or 48h."""

        first_cutoff = now - first_delay
        second_cutoff = now - second_delay
        stmt = (
            select(RoomMember)
            .where(
                RoomMember.status == MemberStatus.ACTIVE,
                RoomMember.debt_since.is_not(None),
                or_(
                    and_(
                        RoomMember.debt_reminder_stage == 0,
                        RoomMember.debt_since <= first_cutoff,
                    ),
                    and_(
                        RoomMember.debt_reminder_stage == 1,
                        RoomMember.debt_since <= second_cutoff,
                    ),
                ),
            )
            .order_by(RoomMember.debt_since, RoomMember.id)
        )
        return list((await self._session.scalars(stmt)).all())

    # --- targeted entity helpers --------------------------------------------

    async def list_inflight_payments(self, room_id: uuid.UUID) -> list[Payment]:
        """Payments in ``PAID`` or ``UNDER_REVIEW`` status (not yet posted to ledger)."""

        stmt = (
            select(Payment)
            .where(
                Payment.room_id == room_id,
                Payment.status.in_([PaymentStatus.PAID, PaymentStatus.UNDER_REVIEW]),
            )
            .order_by(Payment.created_at, Payment.id)
        )
        return list((await self._session.scalars(stmt)).all())

    async def get_room_member(
        self, member_id: uuid.UUID, *, for_update: bool = False
    ) -> RoomMember | None:
        stmt = (
            select(RoomMember)
            .where(RoomMember.id == member_id)
            .execution_options(populate_existing=True)
        )
        if for_update:
            # NO KEY UPDATE: inserts that reference the member (payments, splits) do not wait.
            stmt = stmt.with_for_update(of=RoomMember, key_share=True)
        return (await self._session.scalars(stmt)).one_or_none()

    async def get_payment(
        self, payment_id: uuid.UUID, *, for_update: bool = False
    ) -> Payment | None:
        stmt = (
            select(Payment)
            .where(Payment.id == payment_id)
            .execution_options(populate_existing=True)
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (await self._session.scalars(stmt)).one_or_none()

    async def get_window_vote(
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

    async def update_utility_last_reading(
        self,
        room_id: uuid.UUID,
        utility_type: UtilityType,
        reading: int,
        *,
        billing_period: str | None = None,
        unit_price: int | None = None,
        now: datetime | None = None,
    ) -> RoomUtilitySetting:
        """Persist the latest confirmed meter reading for a room's utility type."""

        stmt = select(RoomUtilitySetting).where(
            RoomUtilitySetting.room_id == room_id,
            RoomUtilitySetting.utility_type == utility_type,
        )
        setting = (await self._session.scalars(stmt)).one_or_none()
        if setting is None:
            setting = RoomUtilitySetting(
                room_id=room_id,
                utility_type=utility_type,
                unit_price=unit_price,
                last_reading=reading,
                last_billing_period=billing_period,
            )
            if now is not None:
                setting.updated_at = now
            self._session.add(setting)
        else:
            if setting.last_reading is None or reading >= setting.last_reading:
                setting.last_reading = reading
                if billing_period is not None:
                    setting.last_billing_period = billing_period
            if unit_price is not None:
                setting.unit_price = unit_price
            if now is not None:
                setting.updated_at = now
        await self._session.flush()
        return setting
