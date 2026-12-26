"""Unit tests of each queued ``ScheduledJob`` type, without the sweeps that cover the same rules."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.db.enums import (
    ExpenseStatus,
    LedgerEntryType,
    MemberStatus,
    PaymentStatus,
    ScheduledJobStatus,
    ScheduledJobType,
    WindowRequestStatus,
    WindowVoteStatus,
)
from app.db.models import LedgerEntry, Payment, WindowChangeRequest, WindowVote, WindowVoteBallot
from app.services.scheduler_service import SchedulerTickStats
from tests.test_scheduler import (
    _build_service,
    _FakeStore,
    _FakeUoW,
    _make_expense,
    _make_room,
    _RecordingNotifier,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
SOON, PAST = NOW + timedelta(hours=1), NOW - timedelta(hours=1)
Job = ScheduledJobType


class World:
    def __init__(self) -> None:
        self.store, self.notifier = _FakeStore(), _RecordingNotifier()
        self.room, self.members = _make_room(self.store)
        self.hao, self.lan, self.minh = self.members

    async def run(self, job_type: ScheduledJobType, target_id: uuid.UUID) -> list[str]:
        """Run one due job; return the notifications it sent."""

        async with _FakeUoW(self.store) as uow:
            job = await uow.scheduler.enqueue_job(job_type, target_id, NOW)
        service, stats = _build_service(self.store, notifier=self.notifier), SchedulerTickStats()
        self.notifier.events.clear()
        await service._process_due_jobs(NOW, stats)
        assert (stats.jobs_dispatched, stats.jobs_failed) == (1, 0)
        assert job.status == ScheduledJobStatus.DONE
        return [name for name, _ in self.notifier.events]

    def payment(self, **values) -> Payment:
        defaults = dict(
            id=uuid.uuid4(),
            room_id=self.room.id,
            payer_member_id=self.lan.id,
            recipient_member_id=self.hao.id,
            amount=100_000,
            vietqr_payload="QR",
            status=PaymentStatus.PAID,
            paid_at=PAST,
        )
        payment = Payment(**defaults | values)
        self.store.payments[payment.id] = payment
        return payment

    def vote(self, ends_at: datetime, **values) -> WindowVote:
        defaults = dict(
            id=uuid.uuid4(),
            room_id=self.room.id,
            status=WindowVoteStatus.OPEN,
            ends_at=ends_at,
            reminder_sent=False,
            proposals=[],
            ballots=[],
        )
        vote = WindowVote(**defaults | values)
        self.store.votes[vote.id] = vote
        return vote

    def owe(self, amount: int) -> None:
        for member, delta in ((self.lan, -amount), (self.hao, amount)):
            self.store.ledger.append(
                LedgerEntry(
                    room_id=self.room.id,
                    member_id=member.id,
                    entry_type=LedgerEntryType.EXPENSE,
                    amount_delta=delta,
                )
            )


@pytest.fixture
def world() -> World:
    return World()


@pytest.mark.parametrize(
    "job_type",
    [
        Job.DISPUTE_REMINDER,
        Job.EXPENSE_AUTO_CONFIRM,
        Job.EXPENSE_DEADLINE_REMINDER,
        Job.PAYMENT_CONFIRM_REMINDER,
        Job.DEBT_REMINDER_24H,
        Job.WINDOW_VOTE_REMINDER,
        Job.WINDOW_VOTE_CLOSE,
        Job.WINDOW_REQUEST_EXPIRE,
    ],
)
async def test_job_for_a_deleted_target_finishes_quietly(world, job_type) -> None:
    assert await world.run(job_type, uuid.uuid4()) == []


async def test_auto_confirm_job_waits_for_the_deadline(world) -> None:
    early = _make_expense(world.store, world.room, world.members, deadline=SOON)
    assert await world.run(Job.EXPENSE_AUTO_CONFIRM, early.id) == []
    assert early.status == ExpenseStatus.PENDING

    due = _make_expense(world.store, world.room, world.members, deadline=NOW)
    assert await world.run(Job.EXPENSE_AUTO_CONFIRM, due.id) == ["expense_auto_confirmed"]
    assert due.status == ExpenseStatus.CONFIRMED
    assert sum(entry.amount_delta for entry in world.store.ledger) == 0

    manual = _make_expense(
        world.store, world.room, world.members, deadline=PAST, auto_confirm_disabled=True
    )
    assert await world.run(Job.EXPENSE_AUTO_CONFIRM, manual.id) == []


async def test_deadline_reminder_goes_to_members_who_have_not_voted(world) -> None:
    expense = _make_expense(world.store, world.room, world.members, deadline=SOON)
    assert await world.run(Job.EXPENSE_DEADLINE_REMINDER, expense.id) == [
        "expense_deadline_reminder"
    ]
    _, sent = world.notifier.events[0]
    assert {m.id for m in sent["pending_members"]} == {world.lan.id, world.minh.id}
    assert sent["remaining"] == timedelta(hours=1)
    expense.review_deadline = NOW
    assert await world.run(Job.EXPENSE_DEADLINE_REMINDER, expense.id) == []


async def test_payment_reminder_is_sent_once_and_only_while_paid(world) -> None:
    payment = world.payment()
    assert await world.run(Job.PAYMENT_CONFIRM_REMINDER, payment.id) == ["payment_confirm_reminder"]
    assert payment.reminder_sent_at == NOW
    assert await world.run(Job.PAYMENT_CONFIRM_REMINDER, payment.id) == []
    received = world.payment(status=PaymentStatus.RECEIVED)
    assert await world.run(Job.PAYMENT_CONFIRM_REMINDER, received.id) == []


async def test_debt_reminders_advance_the_stage_once(world) -> None:
    world.owe(100_000)
    world.lan.debt_since = NOW - timedelta(days=2)
    assert await world.run(Job.DEBT_REMINDER_24H, world.lan.id) == ["debt_reminder"]
    assert world.notifier.events[0][1]["net_balance"] == -100_000
    assert await world.run(Job.DEBT_REMINDER_24H, world.lan.id) == []
    assert await world.run(Job.DEBT_REMINDER_48H, world.lan.id) == ["debt_reminder"]
    assert world.lan.debt_reminder_stage == 2


async def test_debt_timer_resets_once_the_debt_is_paid(world) -> None:
    world.owe(100_000)
    world.lan.debt_since, world.lan.debt_reminder_stage = PAST, 1
    world.payment()  # reported but not confirmed yet: enough to stop reminders (UC10-AF01)
    assert await world.run(Job.DEBT_REMINDER_48H, world.lan.id) == []
    assert (world.lan.debt_since, world.lan.debt_reminder_stage) == (None, 0)


async def test_former_member_gets_no_debt_reminder(world) -> None:
    world.owe(100_000)
    world.lan.status = MemberStatus.LEFT_PENDING_SETTLEMENT
    assert await world.run(Job.DEBT_REMINDER_24H, world.lan.id) == []


async def test_vote_reminder_skips_members_who_voted(world) -> None:
    vote = world.vote(SOON, ballots=[WindowVoteBallot(member_id=world.hao.id)])
    assert await world.run(Job.WINDOW_VOTE_REMINDER, vote.id) == ["vote_reminder"]
    assert {m.id for m in world.notifier.events[0][1]["non_voters"]} == {
        world.lan.id,
        world.minh.id,
    }
    assert await world.run(Job.WINDOW_VOTE_REMINDER, vote.id) == []
    everyone = world.vote(SOON, ballots=[WindowVoteBallot(member_id=m.id) for m in world.members])
    assert await world.run(Job.WINDOW_VOTE_REMINDER, everyone.id) == []
    assert everyone.reminder_sent is True


async def test_vote_closes_only_at_its_end(world) -> None:
    running = world.vote(SOON)
    assert await world.run(Job.WINDOW_VOTE_CLOSE, running.id) == []
    assert running.status == WindowVoteStatus.OPEN
    ended = world.vote(NOW)
    assert await world.run(Job.WINDOW_VOTE_CLOSE, ended.id) == ["vote_closed"]
    assert ended.status == WindowVoteStatus.FAILED  # nobody voted


async def test_change_request_expires_only_at_its_end(world) -> None:
    request = WindowChangeRequest(
        id=uuid.uuid4(),
        room_id=world.room.id,
        status=WindowRequestStatus.OPEN,
        ends_at=SOON,
        agreements=[],
    )
    world.store.requests[request.id] = request
    assert await world.run(Job.WINDOW_REQUEST_EXPIRE, request.id) == []
    request.ends_at = NOW
    assert await world.run(Job.WINDOW_REQUEST_EXPIRE, request.id) == ["change_request_expired"]
    assert request.status == WindowRequestStatus.EXPIRED
