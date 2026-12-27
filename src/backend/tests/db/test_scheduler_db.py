"""PostgreSQL integration tests for SchedulerRepository and SchedulerService."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.core.config import DurationSettings
from app.db.enums import (
    ExpenseStatus,
    PaymentStatus,
    ScheduledJobStatus,
    ScheduledJobType,
    SourceType,
    SplitType,
    UtilityType,
    WindowRequestStatus,
    WindowVoteStatus,
)
from app.db.models import (
    Expense,
    ExpenseSplit,
    Payment,
    RoomUtilitySetting,
    ScheduledJob,
    WindowChangeRequest,
    WindowVote,
    WindowVoteBallot,
    WindowVoteProposal,
)
from app.repositories.scheduler_repository import SchedulerRepository
from app.services.room_service import RoomService
from app.services.scheduler_service import SchedulerService
from tests.db.conftest import pytestmark  # noqa: F401
from tests.db.helpers import make_expense, make_room


class _RecordingNotifier:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def notify_expense_auto_confirmed(self, **kwargs: Any) -> None:
        self.calls.append(("expense_auto_confirmed", kwargs))

    async def notify_expense_deadline_reminder(self, **kwargs: Any) -> None:
        self.calls.append(("expense_deadline_reminder", kwargs))

    async def notify_dispute_reminder(self, **kwargs: Any) -> None:
        self.calls.append(("dispute_reminder", kwargs))

    async def notify_debt_reminder(self, **kwargs: Any) -> None:
        self.calls.append(("debt_reminder", kwargs))

    async def notify_payment_confirm_reminder(self, **kwargs: Any) -> None:
        self.calls.append(("payment_confirm_reminder", kwargs))

    async def notify_vote_reminder(self, **kwargs: Any) -> None:
        self.calls.append(("vote_reminder", kwargs))

    async def notify_vote_closed(self, **kwargs: Any) -> None:
        self.calls.append(("vote_closed", kwargs))

    async def notify_change_request_expired(self, **kwargs: Any) -> None:
        self.calls.append(("change_request_expired", kwargs))


async def test_db_uc06_auto_confirm_meter_reading_and_deadline_reminder(
    uow_factory, session_factory
) -> None:
    room = await make_room(uow_factory)
    t0 = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    due_deadline = t0 + timedelta(hours=24)
    long_deadline = t0 + timedelta(hours=48)

    # 1. Overdue meter expense across room
    async with uow_factory() as uow:
        cat = await uow.rooms.get_category_by_name(room.room_id, "utilities")
        meter_exp = Expense(
            room_id=room.room_id,
            category_id=cat.id,
            created_by_member_id=room.rep.member_id,
            payer_member_id=room.rep.member_id,
            description="Electricity Dec",
            total_amount=300_000,
            split_type=SplitType.EQUAL,
            source_type=SourceType.METER,
            utility_type=UtilityType.ELECTRICITY,
            billing_period="2026-12",
            meter_prev_reading=1000,
            meter_curr_reading=1100,
            meter_unit_price=3000,
            status=ExpenseStatus.PENDING,
            review_deadline=due_deadline,
            review_window_minutes=1440,
            splits=[
                ExpenseSplit(member_id=room.rep.member_id, share_amount=100_000),
                ExpenseSplit(member_id=room.lan.member_id, share_amount=100_000),
                ExpenseSplit(member_id=room.minh.member_id, share_amount=100_000),
            ],
        )
        await uow.expenses.add(meter_exp)
        await uow.commit()

    # 2. Long-window expense (48h) eligible for 24h deadline reminder
    long_exp = await make_expense(uow_factory, room, deadline=long_deadline)
    async with session_factory.begin() as session:
        saved_long = await session.get(Expense, long_exp.id)
        saved_long.review_window_minutes = 2880

    notifier = _RecordingNotifier()
    service = SchedulerService(
        uow_factory=uow_factory,
        durations=DurationSettings(_env_file=None),
        notifier=notifier,
    )

    # Before deadline: no auto-confirm, no reminder yet
    early = await service.tick(now=due_deadline - timedelta(minutes=1))
    assert early.expenses_auto_confirmed == 0
    assert early.expense_deadline_reminders == 0

    # At due_deadline: meter_exp auto-confirms, long_exp gets 24h deadline reminder
    stats = await service.tick(now=due_deadline)
    assert stats.expenses_auto_confirmed == 1
    assert stats.expense_deadline_reminders == 1

    async with uow_factory() as uow:
        confirmed = await uow.expenses.get(meter_exp.id)
        assert confirmed.status == ExpenseStatus.CONFIRMED
        assert confirmed.auto_resolved is True
        assert confirmed.confirmed_at == due_deadline
        entries = await uow.ledger.list_by_expense(meter_exp.id)
        assert len(entries) == 3
        assert all(e.effective_at == due_deadline for e in entries)
        lan_member = await uow.rooms.get_member(room.lan.member_id)
        assert lan_member.debt_since == due_deadline

    async with session_factory() as session:
        setting = (
            await session.scalars(
                select(RoomUtilitySetting).where(
                    RoomUtilitySetting.room_id == room.room_id,
                    RoomUtilitySetting.utility_type == UtilityType.ELECTRICITY,
                )
            )
        ).one()
        assert setting.last_reading == 1100
        assert setting.last_billing_period == "2026-12"

    # Double-tick is idempotent
    dup = await service.tick(now=due_deadline + timedelta(seconds=10))
    assert dup.expenses_auto_confirmed == 0
    assert dup.expense_deadline_reminders == 0


async def test_db_uc10_debt_reminders_and_uc08_payment_confirm_reminder(
    uow_factory, session_factory
) -> None:
    room = await make_room(uow_factory)
    t0 = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
    await make_expense(uow_factory, room, deadline=t0, total=300_000)

    notifier = _RecordingNotifier()
    service = SchedulerService(
        uow_factory=uow_factory,
        durations=DurationSettings(_env_file=None),
        notifier=notifier,
    )
    await service.tick(now=t0)

    # Lan creates a PAID payment at t0 + 1h (covers Lan's 100k debt, waits for Hao's confirm)
    async with session_factory.begin() as session:
        payment = Payment(
            room_id=room.room_id,
            payer_member_id=room.lan.member_id,
            recipient_member_id=room.rep.member_id,
            amount=100_000,
            vietqr_payload="QR-DATA",
            status=PaymentStatus.PAID,
            paid_at=t0 + timedelta(hours=1),
        )
        session.add(payment)

    # At t0 + 24h: Minh gets 24h debt reminder; Lan's debt timer resets (no reminder)
    s24 = await service.tick(now=t0 + timedelta(hours=24))
    assert s24.debt_reminders_24h == 1
    assert s24.payment_confirm_reminders == 0

    # At t0 + 25h: Hao gets UC08-AF04 payment confirm reminder (24h after paid_at)
    s25 = await service.tick(now=t0 + timedelta(hours=25))
    assert s25.payment_confirm_reminders == 1

    # At t0 + 48h: Minh gets 48h debt reminder; payment reminder is NOT repeated
    s48 = await service.tick(now=t0 + timedelta(hours=48))
    assert s48.debt_reminders_48h == 1
    assert s48.payment_confirm_reminders == 0

    # Double-tick at t0 + 49h: completely idempotent
    s49 = await service.tick(now=t0 + timedelta(hours=49))
    assert s49.debt_reminders_24h == 0
    assert s49.debt_reminders_48h == 0
    assert s49.payment_confirm_reminders == 0


async def test_db_uc10_concurrent_schedulers_send_each_debt_reminder_once(uow_factory) -> None:
    room = await make_room(uow_factory)
    t0 = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
    await make_expense(uow_factory, room, deadline=t0, total=300_000)

    class _SlowNotifier(_RecordingNotifier):
        async def notify_debt_reminder(self, **kwargs: Any) -> None:
            await super().notify_debt_reminder(**kwargs)
            await asyncio.sleep(0.2)

    notifier = _SlowNotifier()
    workers = [
        SchedulerService(
            uow_factory=uow_factory,
            durations=DurationSettings(_env_file=None),
            notifier=notifier,
        )
        for _ in range(3)
    ]
    await workers[0].tick(now=t0)

    for hours, stage in ((24, 1), (48, 2)):
        notifier.calls.clear()
        await asyncio.gather(*(w.tick(now=t0 + timedelta(hours=hours)) for w in workers))
        reminders = [kwargs for name, kwargs in notifier.calls if name == "debt_reminder"]
        assert sorted(str(r["member"].id) for r in reminders) == sorted(
            [str(room.lan.member_id), str(room.minh.member_id)]
        )
        assert {r["stage"] for r in reminders} == {stage}


async def test_db_uc13_vote_uc15_expiry_and_skip_locked_jobs(
    uow_factory, session_factory
) -> None:
    room = await make_room(uow_factory)
    # Also ensure RoomService second room can coexist
    await RoomService(uow_factory).register_member(
        telegram_chat_id=-100999, chat_title="Other", telegram_user_id=99, display_name="Other"
    )
    t0 = datetime(2026, 12, 14, 8, 0, tzinfo=UTC)

    async with session_factory.begin() as session:
        vote = WindowVote(
            id=uuid.uuid4(),
            room_id=room.room_id,
            opened_by_member_id=room.rep.member_id,
            source="REP_INIT",
            voting_period_minutes=1440,
            status=WindowVoteStatus.OPEN,
            ends_at=t0 + timedelta(hours=24),
        )
        p1 = WindowVoteProposal(
            id=uuid.uuid4(),
            vote_id=vote.id,
            proposed_minutes=2880,
            created_by_member_id=room.rep.member_id,
        )
        b1 = WindowVoteBallot(
            vote_id=vote.id,
            proposal_id=p1.id,
            member_id=room.rep.member_id,
        )
        req = WindowChangeRequest(
            id=uuid.uuid4(),
            room_id=room.room_id,
            requested_by_member_id=room.lan.member_id,
            reason="Change to 48h",
            status=WindowRequestStatus.OPEN,
            ends_at=t0 + timedelta(days=3),
        )
        session.add(vote)
        await session.flush()
        session.add(p1)
        await session.flush()
        session.add_all([b1, req])

        repo = SchedulerRepository(session)
        await repo.enqueue_job(
            ScheduledJobType.DISPUTE_REMINDER,
            uuid.uuid4(),
            t0 + timedelta(hours=1),
            room_id=room.room_id,
        )

    notifier = _RecordingNotifier()
    service = SchedulerService(
        uow_factory=uow_factory,
        durations=DurationSettings(_env_file=None),
        notifier=notifier,
    )

    # At +22h: vote reminder sent once, queued job dispatched
    s22 = await service.tick(now=t0 + timedelta(hours=22))
    assert s22.vote_reminders == 1
    assert s22.jobs_dispatched == 1

    # At +24h: vote closes -> ADOPTED 2880
    s24 = await service.tick(now=t0 + timedelta(hours=24))
    assert s24.votes_closed == 1

    # At +72h: change request expires
    s72 = await service.tick(now=t0 + timedelta(days=3))
    assert s72.change_requests_expired == 1

    async with session_factory() as session:
        saved_vote = await session.get(WindowVote, vote.id)
        saved_req = await session.get(WindowChangeRequest, req.id)
        assert saved_vote.status == WindowVoteStatus.ADOPTED
        assert saved_vote.adopted_window_minutes == 2880
        assert saved_req.status == WindowRequestStatus.EXPIRED
        jobs = list((await session.scalars(select(ScheduledJob))).all())
        assert all(j.status == ScheduledJobStatus.DONE for j in jobs)

    async with uow_factory() as check_uow:
        db_room = await check_uow.rooms.get_room(room.room_id)
        assert db_room.review_timeout_minutes == 2880
