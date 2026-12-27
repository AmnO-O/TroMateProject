"""Unit tests for SchedulerService, SchedulerNotifier, and all scheduled UCs."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.core.config import DurationSettings
from app.db.enums import (
    ApprovalDecision,
    ExpenseStatus,
    MemberRole,
    MemberStatus,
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
    ExpenseApproval,
    ExpenseSplit,
    LedgerEntry,
    Payment,
    Room,
    RoomMember,
    RoomUtilitySetting,
    ScheduledJob,
    User,
    WindowChangeRequest,
    WindowVote,
    WindowVoteBallot,
    WindowVoteProposal,
)
from app.services.scheduler_service import NoopNotifier, SchedulerService

# ---------------------------------------------------------------------------
# In-memory fake store / repos / UnitOfWork
# ---------------------------------------------------------------------------


class _FakeStore:
    def __init__(self) -> None:
        self.rooms: dict[uuid.UUID, Room] = {}
        self.members: dict[uuid.UUID, RoomMember] = {}
        self.expenses: dict[uuid.UUID, Expense] = {}
        self.ledger: list[LedgerEntry] = []
        self.payments: dict[uuid.UUID, Payment] = {}
        self.votes: dict[uuid.UUID, WindowVote] = {}
        self.requests: dict[uuid.UUID, WindowChangeRequest] = {}
        self.jobs: dict[uuid.UUID, ScheduledJob] = {}
        self.utility_settings: dict[tuple[uuid.UUID, UtilityType], RoomUtilitySetting] = {}
        self.deliveries: list[tuple[uuid.UUID, str]] = []


class _FakeRoomRepo:
    def __init__(self, store: _FakeStore) -> None:
        self._store = store

    async def get_room(self, room_id: uuid.UUID) -> Room | None:
        return self._store.rooms.get(room_id)

    async def get_member(self, member_id: uuid.UUID) -> RoomMember | None:
        return self._store.members.get(member_id)


class _FakeExpenseRepo:
    def __init__(self, store: _FakeStore) -> None:
        self._store = store

    async def get(self, expense_id: uuid.UUID, *, for_update: bool = False) -> Expense | None:
        return self._store.expenses.get(expense_id)

    async def update_if_version(
        self,
        expense_id: uuid.UUID,
        expected_version: int,
        *,
        expected_statuses=None,
        **values: Any,
    ) -> bool:
        exp = self._store.expenses.get(expense_id)
        if exp is None or exp.version != expected_version:
            return False
        if expected_statuses and exp.status not in set(expected_statuses):
            return False
        for key, val in values.items():
            setattr(exp, key, val)
        exp.version += 1
        return True

    def enqueue(self, expense: Expense, kind: str = "card", **kwargs: Any) -> None:
        self._store.deliveries.append((expense.id, kind))


class _FakeLedgerRepo:
    def __init__(self, store: _FakeStore) -> None:
        self._store = store

    async def append_many(self, entries) -> list[LedgerEntry]:
        items = list(entries)
        self._store.ledger.extend(items)
        return items

    async def net_balances(self, room_id: uuid.UUID) -> dict[uuid.UUID, int]:
        totals: dict[uuid.UUID, int] = {}
        for entry in self._store.ledger:
            if entry.room_id == room_id:
                totals[entry.member_id] = totals.get(entry.member_id, 0) + entry.amount_delta
        return totals


class _FakeSchedulerRepo:
    def __init__(self, store: _FakeStore) -> None:
        self._store = store

    async def get_job(self, job_id: uuid.UUID, *, for_update: bool = False) -> ScheduledJob | None:
        return self._store.jobs.get(job_id)

    async def enqueue_job(
        self,
        job_type: ScheduledJobType,
        target_id: uuid.UUID,
        run_at: datetime,
        *,
        room_id: uuid.UUID | None = None,
        payload: dict[str, Any] | None = None,
    ) -> ScheduledJob:
        norm = dict(payload or {})
        existing = [
            j
            for j in self._store.jobs.values()
            if j.job_type == job_type
            and j.target_id == target_id
            and j.status == ScheduledJobStatus.PENDING
        ]
        if len(existing) == 1:
            cur = existing[0]
            if cur.run_at == run_at and cur.room_id == room_id and cur.payload == norm:
                return cur
        for old in existing:
            old.status = ScheduledJobStatus.CANCELLED
        job = ScheduledJob(
            id=uuid.uuid4(),
            job_type=job_type,
            status=ScheduledJobStatus.PENDING,
            room_id=room_id,
            target_id=target_id,
            run_at=run_at,
            payload=norm,
            attempts=0,
        )
        self._store.jobs[job.id] = job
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
        job = ScheduledJob(
            id=uuid.uuid4(),
            job_type=job_type,
            status=ScheduledJobStatus.DONE,
            room_id=room_id,
            target_id=target_id,
            run_at=now,
            completed_at=now,
            payload=dict(payload or {}),
            attempts=0,
        )
        self._store.jobs[job.id] = job
        return job

    async def has_done_deadline_reminder(
        self, expense_id: uuid.UUID, content_revision: int
    ) -> bool:
        for job in self._store.jobs.values():
            if (
                job.job_type == ScheduledJobType.EXPENSE_DEADLINE_REMINDER
                and job.target_id == expense_id
                and job.status == ScheduledJobStatus.DONE
            ):
                rev = (job.payload or {}).get("content_revision")
                if rev is None or rev == content_revision:
                    return True
        return False

    async def cancel_jobs(
        self, target_id: uuid.UUID, *, job_types=None
    ) -> int:
        allowed = set(job_types) if job_types else None
        count = 0
        for job in self._store.jobs.values():
            if (
                job.target_id == target_id
                and job.status == ScheduledJobStatus.PENDING
                and (allowed is None or job.job_type in allowed)
            ):
                job.status = ScheduledJobStatus.CANCELLED
                count += 1
        return count

    async def claim_due_jobs(self, now: datetime, *, limit: int = 20) -> list[ScheduledJob]:
        due = sorted(
            (
                j
                for j in self._store.jobs.values()
                if j.status == ScheduledJobStatus.PENDING and j.run_at <= now
            ),
            key=lambda j: (j.run_at, str(j.id)),
        )[:limit]
        for job in due:
            job.status = ScheduledJobStatus.RUNNING
            job.locked_at = now
        return due

    async def mark_done(self, job: ScheduledJob, now: datetime) -> None:
        job.status = ScheduledJobStatus.DONE
        job.completed_at = now
        job.locked_at = None
        job.last_error = None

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

    async def find_overdue_pending_expenses(self, now: datetime) -> list[Expense]:
        return sorted(
            (
                e
                for e in self._store.expenses.values()
                if e.status == ExpenseStatus.PENDING
                and not e.auto_confirm_disabled
                and e.review_deadline is not None
                and e.review_deadline <= now
            ),
            key=lambda e: (e.review_deadline, str(e.id)),  # type: ignore[arg-type]
        )

    async def find_expenses_needing_deadline_reminder(
        self, now: datetime, before_delta: timedelta, min_window_minutes: int
    ) -> list[Expense]:
        res = []
        for e in self._store.expenses.values():
            if (
                e.status == ExpenseStatus.PENDING
                and not e.auto_confirm_disabled
                and e.review_deadline is not None
                and now < e.review_deadline <= now + before_delta
                and e.review_window_minutes is not None
                and e.review_window_minutes > min_window_minutes
                and not await self.has_done_deadline_reminder(e.id, e.content_revision)
            ):
                res.append(e)
        return sorted(res, key=lambda e: (e.review_deadline, str(e.id)))  # type: ignore[arg-type]

    async def find_overdue_window_votes(self, now: datetime) -> list[WindowVote]:
        return sorted(
            (
                v
                for v in self._store.votes.values()
                if v.status == WindowVoteStatus.OPEN and v.ends_at <= now
            ),
            key=lambda v: (v.ends_at, str(v.id)),
        )

    async def find_votes_needing_reminder(
        self, now: datetime, before_delta: timedelta
    ) -> list[WindowVote]:
        return sorted(
            (
                v
                for v in self._store.votes.values()
                if v.status == WindowVoteStatus.OPEN
                and not v.reminder_sent
                and now < v.ends_at <= now + before_delta
            ),
            key=lambda v: (v.ends_at, str(v.id)),
        )

    async def find_overdue_change_requests(self, now: datetime) -> list[WindowChangeRequest]:
        return sorted(
            (
                r
                for r in self._store.requests.values()
                if r.status == WindowRequestStatus.OPEN and r.ends_at <= now
            ),
            key=lambda r: (r.ends_at, str(r.id)),
        )

    async def find_payments_needing_confirm_reminder(
        self, now: datetime, confirm_delay: timedelta
    ) -> list[Payment]:
        cutoff = now - confirm_delay
        return sorted(
            (
                p
                for p in self._store.payments.values()
                if p.status == PaymentStatus.PAID
                and p.paid_at is not None
                and p.paid_at <= cutoff
                and p.reminder_sent_at is None
            ),
            key=lambda p: (p.paid_at, str(p.id)),  # type: ignore[arg-type]
        )

    async def find_members_for_debt_reminders(
        self, now: datetime, first_delay: timedelta, second_delay: timedelta
    ) -> list[RoomMember]:
        first_cutoff = now - first_delay
        second_cutoff = now - second_delay
        return sorted(
            (
                m
                for m in self._store.members.values()
                if m.status == MemberStatus.ACTIVE
                and m.debt_since is not None
                and (
                    (m.debt_reminder_stage == 0 and m.debt_since <= first_cutoff)
                    or (m.debt_reminder_stage == 1 and m.debt_since <= second_cutoff)
                )
            ),
            key=lambda m: (m.debt_since, str(m.id)),  # type: ignore[arg-type]
        )

    async def list_inflight_payments(self, room_id: uuid.UUID) -> list[Payment]:
        return [
            p
            for p in self._store.payments.values()
            if p.room_id == room_id
            and p.status in (PaymentStatus.PAID, PaymentStatus.UNDER_REVIEW)
        ]

    async def get_room_member(
        self, member_id: uuid.UUID, *, for_update: bool = False
    ) -> RoomMember | None:
        return self._store.members.get(member_id)

    async def get_payment(
        self, payment_id: uuid.UUID, *, for_update: bool = False
    ) -> Payment | None:
        return self._store.payments.get(payment_id)

    async def get_window_vote(
        self, vote_id: uuid.UUID, *, for_update: bool = False
    ) -> WindowVote | None:
        return self._store.votes.get(vote_id)

    async def get_change_request(
        self, request_id: uuid.UUID, *, for_update: bool = False
    ) -> WindowChangeRequest | None:
        return self._store.requests.get(request_id)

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
        key = (room_id, utility_type)
        setting = self._store.utility_settings.get(key)
        if setting is None:
            setting = RoomUtilitySetting(
                id=uuid.uuid4(),
                room_id=room_id,
                utility_type=utility_type,
                unit_price=unit_price,
                last_reading=reading,
                last_billing_period=billing_period,
                updated_at=now or datetime.now(UTC),
            )
            self._store.utility_settings[key] = setting
        else:
            if setting.last_reading is None or reading >= setting.last_reading:
                setting.last_reading = reading
                if billing_period is not None:
                    setting.last_billing_period = billing_period
            if unit_price is not None:
                setting.unit_price = unit_price
            if now is not None:
                setting.updated_at = now
        return setting


class _FakeUoW:
    def __init__(self, store: _FakeStore) -> None:
        self.rooms = _FakeRoomRepo(store)
        self.expenses = _FakeExpenseRepo(store)
        self.ledger = _FakeLedgerRepo(store)
        self.scheduler = _FakeSchedulerRepo(store)

    async def __aenter__(self) -> _FakeUoW:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def commit(self) -> None:
        return None

    async def rollback(self) -> None:
        return None

    async def flush(self) -> None:
        return None


class _RecordingNotifier:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    async def notify_expense_auto_confirmed(self, **kwargs: Any) -> None:
        self.events.append(("expense_auto_confirmed", kwargs))

    async def notify_expense_deadline_reminder(self, **kwargs: Any) -> None:
        self.events.append(("expense_deadline_reminder", kwargs))

    async def notify_dispute_reminder(self, **kwargs: Any) -> None:
        self.events.append(("dispute_reminder", kwargs))

    async def notify_debt_reminder(self, **kwargs: Any) -> None:
        self.events.append(("debt_reminder", kwargs))

    async def notify_payment_confirm_reminder(self, **kwargs: Any) -> None:
        self.events.append(("payment_confirm_reminder", kwargs))

    async def notify_vote_reminder(self, **kwargs: Any) -> None:
        self.events.append(("vote_reminder", kwargs))

    async def notify_vote_closed(self, **kwargs: Any) -> None:
        self.events.append(("vote_closed", kwargs))

    async def notify_change_request_expired(self, **kwargs: Any) -> None:
        self.events.append(("change_request_expired", kwargs))


def _make_room(
    store: _FakeStore, *, chat_id: int = -1001, name: str = "P302"
) -> tuple[Room, list[RoomMember]]:
    room = Room(id=uuid.uuid4(), telegram_chat_id=chat_id, name=name, members=[])
    members = []
    for tg_id, disp, role in (
        (101, "Hao", MemberRole.ROOM_REP),
        (102, "Lan", MemberRole.MEMBER),
        (103, "Minh", MemberRole.MEMBER),
    ):
        user = User(
            id=uuid.uuid4(), telegram_user_id=tg_id, display_name=disp, username=disp.lower()
        )
        member = RoomMember(
            id=uuid.uuid4(),
            room_id=room.id,
            user_id=user.id,
            user=user,
            role=role,
            status=MemberStatus.ACTIVE,
            debt_since=None,
            debt_reminder_stage=0,
        )
        members.append(member)
        store.members[member.id] = member
    room.members = members
    store.rooms[room.id] = room
    return room, members


def _make_expense(
    store: _FakeStore,
    room: Room,
    members: list[RoomMember],
    *,
    deadline: datetime | None,
    window_minutes: int | None = 1440,
    total: int = 300_000,
    source_type: SourceType = SourceType.TEXT,
    status: ExpenseStatus = ExpenseStatus.PENDING,
    auto_confirm_disabled: bool = False,
    utility_type: UtilityType | None = None,
    meter_curr_reading: int | None = None,
    billing_period: str | None = None,
) -> Expense:
    payer = members[0]
    share = total // len(members)
    exp = Expense(
        id=uuid.uuid4(),
        room_id=room.id,
        category_id=uuid.uuid4(),
        created_by_member_id=payer.id,
        payer_member_id=payer.id,
        description="Test expense",
        total_amount=total,
        split_type=SplitType.EQUAL,
        status=status,
        source_type=source_type,
        utility_type=utility_type,
        billing_period=billing_period,
        meter_curr_reading=meter_curr_reading,
        review_deadline=deadline,
        review_window_minutes=window_minutes,
        auto_resolved=False,
        auto_confirm_disabled=auto_confirm_disabled,
        content_revision=1,
        version=1,
        splits=[
            ExpenseSplit(id=uuid.uuid4(), member_id=m.id, share_amount=share) for m in members
        ],
        approvals=[
            ExpenseApproval(
                id=uuid.uuid4(),
                member_id=payer.id,
                decision=ApprovalDecision.AGREE,
                expense_version=1,
            )
        ],
    )
    store.expenses[exp.id] = exp
    return exp


def _build_service(
    store: _FakeStore,
    *,
    notifier: Any = None,
    durations: DurationSettings | None = None,
    vote_closer=None,
    request_expirer=None,
) -> SchedulerService:
    return SchedulerService(
        uow_factory=lambda: _FakeUoW(store),  # type: ignore[arg-type,return-value]
        durations=durations or DurationSettings(_env_file=None),
        notifier=notifier,
        vote_closer=vote_closer,
        request_expirer=request_expirer,
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


async def test_uc06_auto_confirm_never_early_and_idempotent() -> None:
    store = _FakeStore()
    notifier = _RecordingNotifier()
    service = _build_service(store, notifier=notifier)

    room1, members1 = _make_room(store, chat_id=-1001, name="Room 1")
    room2, members2 = _make_room(store, chat_id=-1002, name="Room 2")
    t0 = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    deadline = t0 + timedelta(hours=24)

    exp1 = _make_expense(store, room1, members1, deadline=deadline)
    exp2 = _make_expense(
        store,
        room2,
        members2,
        deadline=deadline,
        source_type=SourceType.METER,
        utility_type=UtilityType.ELECTRICITY,
        meter_curr_reading=1250,
        billing_period="2026-12",
    )
    manual = _make_expense(store, room1, members1, deadline=None, window_minutes=None)
    disabled = _make_expense(
        store, room1, members1, deadline=deadline, auto_confirm_disabled=True
    )

    # 1 second before deadline: NEVER confirm
    early = await service.tick(now=deadline - timedelta(seconds=1))
    assert early.expenses_auto_confirmed == 0
    assert exp1.status == ExpenseStatus.PENDING
    assert exp2.status == ExpenseStatus.PENDING
    assert store.ledger == []

    # At deadline: confirms exp1 & exp2 across both rooms, leaves manual & disabled PENDING
    stats = await service.tick(now=deadline)
    assert stats.expenses_auto_confirmed == 2
    assert exp1.status == ExpenseStatus.CONFIRMED
    assert exp1.auto_resolved is True
    assert exp1.confirmed_at == deadline
    assert exp1.review_deadline is None
    assert exp1.approvals[0].expense_version == 2
    assert exp2.status == ExpenseStatus.CONFIRMED
    assert manual.status == ExpenseStatus.PENDING
    assert disabled.status == ExpenseStatus.PENDING

    # Ledger entries dated at review_deadline
    assert len(store.ledger) == 6
    assert all(e.effective_at == deadline for e in store.ledger)

    # Utility reading updated for meter expense
    setting = store.utility_settings[(room2.id, UtilityType.ELECTRICITY)]
    assert setting.last_reading == 1250
    assert setting.last_billing_period == "2026-12"

    # Debt timers synced for debtors
    assert members1[0].debt_since is None
    assert members1[1].debt_since == deadline
    assert members1[2].debt_since == deadline

    # Notifier fired twice
    assert [name for name, _ in notifier.events] == [
        "expense_auto_confirmed",
        "expense_auto_confirmed",
    ]

    # Double-tick is idempotent
    second = await service.tick(now=deadline + timedelta(seconds=5))
    assert second.expenses_auto_confirmed == 0
    assert len(store.ledger) == 6


async def test_uc06_af05_deadline_reminder_once_for_non_responders_and_long_windows() -> None:
    store = _FakeStore()
    notifier = _RecordingNotifier()
    service = _build_service(store, notifier=notifier)
    room, members = _make_room(store)
    t0 = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)

    # 48h window (> 24h min_window): eligible at 24h before deadline
    long_exp = _make_expense(
        store, room, members, deadline=t0 + timedelta(hours=48), window_minutes=2880
    )
    # Lan voted already; only Minh has not responded
    long_exp.approvals.append(
        ExpenseApproval(
            id=uuid.uuid4(),
            member_id=members[1].id,
            decision=ApprovalDecision.AGREE,
            expense_version=1,
        )
    )
    # 24h window (== min_window): NOT eligible
    short_exp = _make_expense(
        store, room, members, deadline=t0 + timedelta(hours=24), window_minutes=1440
    )
    assert short_exp.status == ExpenseStatus.PENDING

    # At t0 + 12h (36h left): too early for 24h reminder
    assert (await service.tick(now=t0 + timedelta(hours=12))).expense_deadline_reminders == 0

    # At t0 + 24h (24h left for long_exp): short_exp auto-confirms; long_exp reminds Minh only
    stats = await service.tick(now=t0 + timedelta(hours=24))
    assert stats.expenses_auto_confirmed == 1
    assert stats.expense_deadline_reminders == 1

    reminders = [p for name, p in notifier.events if name == "expense_deadline_reminder"]
    assert len(reminders) == 1
    assert reminders[0]["expense"].id == long_exp.id
    assert [m.id for m in reminders[0]["pending_members"]] == [members[2].id]
    assert reminders[0]["remaining"] == timedelta(hours=24)

    # Double-tick sends zero duplicate reminders
    again = await service.tick(now=t0 + timedelta(hours=25))
    assert again.expense_deadline_reminders == 0

    # If expense is edited (content_revision increments), new revision gets reminded again
    long_exp.content_revision = 2
    long_exp.version = 2
    long_exp.review_deadline = t0 + timedelta(hours=72)
    edited_stats = await service.tick(now=t0 + timedelta(hours=50))
    assert edited_stats.expense_deadline_reminders == 1


async def test_uc10_debt_reminders_24h_48h_and_cancel_on_payment() -> None:
    store = _FakeStore()
    notifier = _RecordingNotifier()
    service = _build_service(store, notifier=notifier)
    room, members = _make_room(store)
    hao, lan, minh = members
    t0 = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)

    # Expense confirmed at t0: Lan owes 100k, Minh owes 100k, Hao +200k
    exp = _make_expense(store, room, members, deadline=t0, total=300_000)
    await service.tick(now=t0)
    assert lan.debt_since == t0 and lan.debt_reminder_stage == 0
    assert minh.debt_since == t0 and minh.debt_reminder_stage == 0

    # At +23h59m: no debt reminders yet
    assert (await service.tick(now=t0 + timedelta(hours=23, minutes=59))).debt_reminders_24h == 0

    # Lan submits an in-flight PAID payment for 100k (UC10-AF01) BEFORE 24h tick
    lan_payment = Payment(
        id=uuid.uuid4(),
        room_id=room.id,
        payer_member_id=lan.id,
        recipient_member_id=hao.id,
        amount=100_000,
        vietqr_payload="QR",
        status=PaymentStatus.PAID,
        paid_at=t0 + timedelta(hours=20),
    )
    store.payments[lan_payment.id] = lan_payment

    # At +24h: Lan is NOT reminded (debt_since reset!); Minh gets 24h stage-1 reminder
    stats_24 = await service.tick(now=t0 + timedelta(hours=24))
    assert stats_24.debt_reminders_24h == 1
    assert lan.debt_since is None and lan.debt_reminder_stage == 0
    assert minh.debt_reminder_stage == 1

    debt_events = [p for name, p in notifier.events if name == "debt_reminder"]
    assert len(debt_events) == 1
    assert debt_events[0]["member"].id == minh.id
    assert debt_events[0]["stage"] == 1
    assert debt_events[0]["net_balance"] == -100_000
    assert debt_events[0]["transfers"][0].to_member_id == hao.id
    assert debt_events[0]["transfers"][0].amount == 100_000

    # Double-tick at +24h1m: idempotent
    assert (await service.tick(now=t0 + timedelta(hours=24, minutes=1))).debt_reminders_24h == 0

    # At +48h: Minh gets stage-2 reminder
    stats_48 = await service.tick(now=t0 + timedelta(hours=48))
    assert stats_48.debt_reminders_48h == 1
    assert minh.debt_reminder_stage == 2
    assert [p["stage"] for name, p in notifier.events if name == "debt_reminder"] == [1, 2]

    # At +72h: stage 2 never fires again
    stats_72 = await service.tick(now=t0 + timedelta(hours=72))
    assert stats_72.debt_reminders_24h == 0 and stats_72.debt_reminders_48h == 0

    # If Minh settles via UNDER_REVIEW payment and sync runs, timer resets
    minh_payment = Payment(
        id=uuid.uuid4(),
        room_id=room.id,
        payer_member_id=minh.id,
        recipient_member_id=hao.id,
        amount=100_000,
        vietqr_payload="QR2",
        status=PaymentStatus.UNDER_REVIEW,
        paid_at=t0 + timedelta(hours=50),
    )
    store.payments[minh_payment.id] = minh_payment
    async with _FakeUoW(store) as uow:
        await service.sync_room_debt_timers(uow, room.id, t0 + timedelta(hours=51))
    assert minh.debt_since is None and minh.debt_reminder_stage == 0
    assert exp.status == ExpenseStatus.CONFIRMED


async def _world_with_debts(
    notifier: Any, durations: DurationSettings | None = None
) -> tuple[_FakeStore, SchedulerService, list[RoomMember], datetime]:
    """Lan and Minh each owe Hao 100k from ``t0``."""

    store = _FakeStore()
    service = _build_service(store, notifier=notifier, durations=durations)
    room, members = _make_room(store)
    t0 = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
    _make_expense(store, room, members, deadline=t0, total=300_000)
    await service.tick(now=t0)
    return store, service, members, t0


async def test_uc10_overlapping_sweep_does_not_repeat_a_reminder_being_sent() -> None:
    sent: list[uuid.UUID] = []

    class _SweepingNotifier(_RecordingNotifier):
        async def notify_debt_reminder(self, **kwargs: Any) -> None:
            sent.append(kwargs["member"].id)
            if len(sent) < 10:  # another worker sweeps while Telegram is still answering
                await service.tick(now=t0 + timedelta(hours=24))

    _, service, (_, lan, minh), t0 = await _world_with_debts(_SweepingNotifier())
    await service.tick(now=t0 + timedelta(hours=24))
    assert sorted(sent, key=str) == sorted([lan.id, minh.id], key=str)


async def test_uc10_failed_reminder_is_retried_until_sent_once() -> None:
    class _FlakyNotifier(_RecordingNotifier):
        failures = 2  # both members' first attempt

        async def notify_debt_reminder(self, **kwargs: Any) -> None:
            if self.failures:
                self.failures -= 1
                raise RuntimeError("Telegram is down")
            await super().notify_debt_reminder(**kwargs)

    notifier = _FlakyNotifier()
    _, service, (_, lan, minh), t0 = await _world_with_debts(notifier)

    failed = await service.tick(now=t0 + timedelta(hours=24))
    assert failed.debt_reminders_24h == 0
    assert (lan.debt_reminder_stage, minh.debt_reminder_stage) == (0, 0)

    counts = [
        (await service.tick(now=t0 + timedelta(hours=24, minutes=m))).debt_reminders_24h
        for m in (1, 2)
    ]
    assert counts == [2, 0]
    assert [name for name, _ in notifier.events].count("debt_reminder") == 2


async def test_uc10_scheduler_downtime_past_48h_sends_one_reminder() -> None:
    notifier = _RecordingNotifier()
    _, service, (_, lan, minh), t0 = await _world_with_debts(notifier)

    for minutes in (0, 1, 2):
        await service.tick(now=t0 + timedelta(hours=50, minutes=minutes))

    reminders = [p for name, p in notifier.events if name == "debt_reminder"]
    assert sorted(str(p["member"].id) for p in reminders) == sorted([str(lan.id), str(minh.id)])
    assert [p["stage"] for p in reminders] == [2, 2]


async def test_uc10_reminder_times_come_from_settings() -> None:
    durations = DurationSettings(
        _env_file=None,
        app_env="test",
        debt_reminder_first_minutes=5,
        debt_reminder_second_minutes=10,
    )
    _, service, _, t0 = await _world_with_debts(_RecordingNotifier(), durations)

    sent = []
    for minutes in (4, 5, 9, 10, 60):
        stats = await service.tick(now=t0 + timedelta(minutes=minutes))
        sent.append((stats.debt_reminders_24h, stats.debt_reminders_48h))
    assert sent == [(0, 0), (2, 0), (0, 0), (0, 2), (0, 0)]


async def test_uc08_af04_payment_confirm_reminder_after_24h() -> None:
    store = _FakeStore()
    notifier = _RecordingNotifier()
    service = _build_service(store, notifier=notifier)
    room, members = _make_room(store)
    hao, lan, _ = members
    t0 = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)

    paid_old = Payment(
        id=uuid.uuid4(),
        room_id=room.id,
        payer_member_id=lan.id,
        recipient_member_id=hao.id,
        amount=150_000,
        vietqr_payload="QR",
        status=PaymentStatus.PAID,
        paid_at=t0,
    )
    paid_recent = Payment(
        id=uuid.uuid4(),
        room_id=room.id,
        payer_member_id=lan.id,
        recipient_member_id=hao.id,
        amount=50_000,
        vietqr_payload="QR2",
        status=PaymentStatus.PAID,
        paid_at=t0 + timedelta(hours=2),
    )
    store.payments[paid_old.id] = paid_old
    store.payments[paid_recent.id] = paid_recent

    # At +24h: only paid_old qualifies
    stats = await service.tick(now=t0 + timedelta(hours=24))
    assert stats.payment_confirm_reminders == 1
    assert paid_old.reminder_sent_at == t0 + timedelta(hours=24)
    assert paid_recent.reminder_sent_at is None

    # Double-tick does not repeat for paid_old
    again = await service.tick(now=t0 + timedelta(hours=25))
    assert again.payment_confirm_reminders == 0


async def test_uc13_vote_reminder_and_auto_close_plus_uc15_expiry() -> None:
    store = _FakeStore()
    notifier = _RecordingNotifier()
    service = _build_service(store, notifier=notifier)
    room, members = _make_room(store)
    hao, lan, minh = members
    t0 = datetime(2026, 12, 14, 8, 0, tzinfo=UTC)

    vote = WindowVote(
        id=uuid.uuid4(),
        room_id=room.id,
        opened_by_member_id=hao.id,
        source="REP_INIT",
        voting_period_minutes=1440,
        status=WindowVoteStatus.OPEN,
        ends_at=t0 + timedelta(hours=24),
        reminder_sent=False,
        proposals=[],
        ballots=[],
    )
    prop_24h = WindowVoteProposal(
        id=uuid.uuid4(),
        vote_id=vote.id,
        proposed_minutes=1440,
        created_by_member_id=hao.id,
    )
    prop_48h = WindowVoteProposal(
        id=uuid.uuid4(),
        vote_id=vote.id,
        proposed_minutes=2880,
        created_by_member_id=lan.id,
    )
    vote.proposals = [prop_24h, prop_48h]
    # Hao and Minh vote for 48h; Lan has not voted yet
    vote.ballots = [
        WindowVoteBallot(
            id=uuid.uuid4(), vote_id=vote.id, proposal_id=prop_48h.id, member_id=hao.id
        ),
        WindowVoteBallot(
            id=uuid.uuid4(), vote_id=vote.id, proposal_id=prop_48h.id, member_id=minh.id
        ),
    ]
    store.votes[vote.id] = vote

    req = WindowChangeRequest(
        id=uuid.uuid4(),
        room_id=room.id,
        requested_by_member_id=lan.id,
        reason="Need longer review window",
        status=WindowRequestStatus.OPEN,
        ends_at=t0 + timedelta(days=3),
        agreements=[],
    )
    store.requests[req.id] = req

    # At +22h (2h before vote ends): reminds Lan (the only non-voter)
    s_rem = await service.tick(now=t0 + timedelta(hours=22))
    assert s_rem.vote_reminders == 1
    assert vote.reminder_sent is True
    vote_rem_events = [p for name, p in notifier.events if name == "vote_reminder"]
    assert len(vote_rem_events) == 1
    assert [m.id for m in vote_rem_events[0]["non_voters"]] == [lan.id]

    # Double-tick at +22h30m: no duplicate vote reminder
    assert (await service.tick(now=t0 + timedelta(hours=22, minutes=30))).vote_reminders == 0

    # At +24h: vote closes and adopts 2880 minutes on room
    s_close = await service.tick(now=t0 + timedelta(hours=24))
    assert s_close.votes_closed == 1
    assert vote.status == WindowVoteStatus.ADOPTED
    assert vote.adopted_window_minutes == 2880
    assert vote.closed_at == t0 + timedelta(hours=24)
    assert room.review_timeout_minutes == 2880
    assert req.status == WindowRequestStatus.OPEN

    # At +72h (3 days): change request expires
    s_exp = await service.tick(now=t0 + timedelta(days=3))
    assert s_exp.change_requests_expired == 1
    assert req.status == WindowRequestStatus.EXPIRED
    assert req.closed_at == t0 + timedelta(days=3)

    # Double-tick is idempotent
    s_dup = await service.tick(now=t0 + timedelta(days=3, minutes=1))
    assert s_dup.votes_closed == 0 and s_dup.change_requests_expired == 0


async def test_uc13_vote_tie_fails_and_callbacks_work() -> None:
    store = _FakeStore()
    notifier = _RecordingNotifier()
    room, members = _make_room(store)
    hao, lan, _ = members
    t0 = datetime(2026, 12, 14, 8, 0, tzinfo=UTC)

    # Tied vote with built-in closer -> median tie-breaker (UC13-AF10)
    tied = WindowVote(
        id=uuid.uuid4(),
        room_id=room.id,
        opened_by_member_id=hao.id,
        source="REP_INIT",
        voting_period_minutes=720,
        status=WindowVoteStatus.OPEN,
        ends_at=t0,
        reminder_sent=True,
    )
    p1 = WindowVoteProposal(
        id=uuid.uuid4(), vote_id=tied.id, proposed_minutes=1440, created_by_member_id=hao.id
    )
    p2 = WindowVoteProposal(
        id=uuid.uuid4(), vote_id=tied.id, proposed_minutes=2880, created_by_member_id=lan.id
    )
    tied.proposals = [p1, p2]
    tied.ballots = [
        WindowVoteBallot(id=uuid.uuid4(), vote_id=tied.id, proposal_id=p1.id, member_id=hao.id),
        WindowVoteBallot(id=uuid.uuid4(), vote_id=tied.id, proposal_id=p2.id, member_id=lan.id),
    ]
    store.votes[tied.id] = tied

    # Zero-ballot vote -> FAILED
    empty_vote = WindowVote(
        id=uuid.uuid4(),
        room_id=room.id,
        opened_by_member_id=hao.id,
        source="REP_INIT",
        voting_period_minutes=720,
        status=WindowVoteStatus.OPEN,
        ends_at=t0,
        reminder_sent=True,
        proposals=[p1],
        ballots=[],
    )
    store.votes[empty_vote.id] = empty_vote

    service = _build_service(store, notifier=notifier)
    stats = await service.tick(now=t0)
    assert stats.votes_closed == 2
    assert tied.status == WindowVoteStatus.ADOPTED
    assert tied.adopted_window_minutes == 2880
    assert room.review_timeout_minutes == 2880
    assert empty_vote.status == WindowVoteStatus.FAILED
    assert empty_vote.adopted_window_minutes is None

    # Custom callbacks invoked when provided
    closer_calls: list[uuid.UUID] = []
    expirer_calls: list[uuid.UUID] = []

    async def custom_closer(uow, vote, now):
        closer_calls.append(vote.id)
        vote.status = WindowVoteStatus.ADOPTED
        vote.adopted_window_minutes = 4320
        vote.closed_at = now
        return vote

    async def custom_expirer(uow, req, now):
        expirer_calls.append(req.id)
        req.status = WindowRequestStatus.EXPIRED
        req.closed_at = now
        return req

    vote2 = WindowVote(
        id=uuid.uuid4(),
        room_id=room.id,
        opened_by_member_id=hao.id,
        source="CHANGE_REQUEST",
        voting_period_minutes=1440,
        status=WindowVoteStatus.OPEN,
        ends_at=t0,
        reminder_sent=True,
    )
    req2 = WindowChangeRequest(
        id=uuid.uuid4(),
        room_id=room.id,
        requested_by_member_id=lan.id,
        reason="Change",
        status=WindowRequestStatus.OPEN,
        ends_at=t0,
    )
    store.votes[vote2.id] = vote2
    store.requests[req2.id] = req2

    cb_service = _build_service(
        store,
        notifier=notifier,
        vote_closer=custom_closer,
        request_expirer=custom_expirer,
    )
    cb_stats = await cb_service.tick(now=t0)
    assert cb_stats.votes_closed == 1
    assert cb_stats.change_requests_expired == 1
    assert closer_calls == [vote2.id]
    assert expirer_calls == [req2.id]


async def test_generic_scheduled_jobs_dispute_reminder_dedup_and_retry() -> None:
    store = _FakeStore()
    notifier = _RecordingNotifier()
    service = _build_service(store, notifier=notifier)
    room, members = _make_room(store)
    t0 = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)

    disputed = _make_expense(
        store, room, members, deadline=None, status=ExpenseStatus.DISPUTED
    )

    # Deduplication: enqueueing twice with same params returns same PENDING job
    async with _FakeUoW(store) as uow:
        j1 = await uow.scheduler.enqueue_job(
            ScheduledJobType.DISPUTE_REMINDER,
            disputed.id,
            t0 + timedelta(days=3),
            room_id=room.id,
            payload={"content_revision": 1},
        )
        j2 = await uow.scheduler.enqueue_job(
            ScheduledJobType.DISPUTE_REMINDER,
            disputed.id,
            t0 + timedelta(days=3),
            room_id=room.id,
            payload={"content_revision": 1},
        )
        assert j1.id == j2.id

    # Due at t0 + 3d: dispatches reminder and re-schedules next 3d reminder
    s1 = await service.tick(now=t0 + timedelta(days=3))
    assert s1.jobs_dispatched == 1
    assert j1.status == ScheduledJobStatus.DONE
    assert [n for n, _ in notifier.events] == ["dispute_reminder"]

    pending_next = [
        j
        for j in store.jobs.values()
        if j.job_type == ScheduledJobType.DISPUTE_REMINDER
        and j.status == ScheduledJobStatus.PENDING
    ]
    assert len(pending_next) == 1
    assert pending_next[0].run_at == t0 + timedelta(days=6)

    # If expense is cancelled before t0 + 6d, next job marks DONE without notifying
    disputed.status = ExpenseStatus.CANCELLED
    s2 = await service.tick(now=t0 + timedelta(days=6))
    assert s2.jobs_dispatched == 1
    assert len(notifier.events) == 1
    assert not any(j.status == ScheduledJobStatus.PENDING for j in store.jobs.values())

    # Retry on failure: failing notifier retries then moves to FAILED after max_attempts
    disputed.status = ExpenseStatus.DISPUTED

    class _FailingNotifier(NoopNotifier):
        async def notify_dispute_reminder(self, **kwargs: Any) -> None:
            raise RuntimeError("telegram 500")

    failing_svc = _build_service(store, notifier=_FailingNotifier())
    async with _FakeUoW(store) as uow:
        failing_job = await uow.scheduler.enqueue_job(
            ScheduledJobType.DISPUTE_REMINDER,
            disputed.id,
            t0 + timedelta(days=7),
            room_id=room.id,
        )
    s_fail = await failing_svc.tick(now=t0 + timedelta(days=7))
    assert s_fail.jobs_failed == 1
    assert failing_job.attempts == 1
    assert failing_job.status == ScheduledJobStatus.PENDING
    assert failing_job.run_at > t0 + timedelta(days=7)

    # Exhaust attempts -> FAILED
    failing_job.attempts = 4
    failing_job.run_at = t0 + timedelta(days=8)
    await failing_svc.tick(now=t0 + timedelta(days=8))
    assert failing_job.attempts == 5
    assert failing_job.status == ScheduledJobStatus.FAILED


async def test_background_loop_lifecycle() -> None:
    store = _FakeStore()
    service = _build_service(store)
    task = service.start_background_loop(poll_interval_seconds=0.05)
    # Starting twice returns the same running task
    assert service.start_background_loop(poll_interval_seconds=0.05) is task
    await asyncio.sleep(0.08)
    await service.stop_background_loop()
    assert task.done()
    # Stopping again is a safe no-op
    await service.stop_background_loop()
