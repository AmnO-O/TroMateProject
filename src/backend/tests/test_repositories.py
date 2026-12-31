"""Unit tests of the data-access layer without PostgreSQL.

``FakeSession`` returns prepared rows and records every statement compiled for PostgreSQL, so the
tests check the filters, locks and conflict rules that each repository sends. ``tests/db`` runs
the same repositories against a real server.
"""

from __future__ import annotations

import uuid
from collections import deque
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy.dialects import postgresql

from app.db.enums import (
    ApprovalDecision,
    ExpenseStatus,
    PaymentStatus,
    PlanType,
    RejectionReason,
    ScheduledJobStatus,
    ScheduledJobType,
    SourceType,
    UtilityType,
)
from app.db.models import (
    Attachment,
    BankAccount,
    Category,
    Expense,
    ExpenseSplit,
    LedgerEntry,
    OperatorAccount,
    Payment,
    Room,
    RoomMember,
    RoomUtilitySetting,
    ScheduledJob,
    User,
    WindowChangeAgreement,
    WindowChangeRequest,
    WindowVote,
    WindowVoteBallot,
    WindowVoteProposal,
)
from app.repositories import ExpenseRepository, LedgerRepository, RoomRepository
from app.repositories.payment_repository import PaymentRepository
from app.repositories.scheduler_repository import SchedulerRepository
from app.repositories.usage_repository import UsageRepository, _generate_bucket_keys
from app.repositories.utility_repository import UtilityRepository
from app.repositories.window_vote_repository import WindowVoteRepository

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
ROOM, MEMBER, ITEM = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


class FakeResult:
    def __init__(self, rows: list[Any], rowcount: int | None) -> None:
        self._rows, self.rowcount = rows, rowcount

    def all(self) -> list[Any]:
        return self._rows

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def one_or_none(self) -> Any:
        assert len(self._rows) <= 1
        return self.first()

    def one(self) -> Any:
        assert len(self._rows) == 1
        return self._rows[0]


class FakeSession:
    """Stands in for ``AsyncSession``; each query takes the next prepared list of rows."""

    def __init__(self, *results: list[Any], rowcount: int | None = 0) -> None:
        self._results, self._rowcount = deque(results), rowcount
        self.statements: list[str] = []
        self.events: list[tuple[str, Any]] = []
        self.stored: dict[tuple[type, Any], Any] = {}

    def _record(self, stmt: Any) -> FakeResult:
        compiled = stmt.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
        self.statements.append(" ".join(str(compiled).split()))
        return FakeResult(self._results.popleft() if self._results else [], self._rowcount)

    async def scalars(self, stmt: Any) -> FakeResult:
        return self._record(stmt)

    async def execute(self, stmt: Any) -> FakeResult:
        return self._record(stmt)

    async def scalar(self, stmt: Any) -> Any:
        return self._record(stmt).first()

    async def get(self, model: type, key: Any) -> Any:
        return self.stored.get((model, key))

    def add(self, item: Any) -> None:
        self.events.append(("add", item))

    def add_all(self, items: list[Any]) -> None:
        self.events.extend(("add", item) for item in items)

    async def flush(self) -> None:
        self.events.append(("flush", None))

    async def delete(self, item: Any) -> None:
        self.events.append(("delete", item))

    @property
    def sql(self) -> str:
        return self.statements[-1]


# --- behaviour shared by the repositories -----------------------------------


@pytest.mark.parametrize(
    ("repository", "method", "item"),
    [
        (ExpenseRepository, "add", Expense()),
        (ExpenseRepository, "add_attachment", Attachment()),
        (LedgerRepository, "append", LedgerEntry()),
        (PaymentRepository, "add_payment", Payment()),
        (PaymentRepository, "add_attachment", Attachment()),
        (PaymentRepository, "add_bank_account", BankAccount()),
        (RoomRepository, "add_room", Room()),
        (RoomRepository, "add_user", User()),
        (RoomRepository, "add_member", RoomMember()),
        (UsageRepository, "add_operator", OperatorAccount()),
        (UtilityRepository, "add_attachment", Attachment()),
        (WindowVoteRepository, "add_vote", WindowVote()),
        (WindowVoteRepository, "add_proposal", WindowVoteProposal()),
        (WindowVoteRepository, "add_ballot", WindowVoteBallot()),
        (WindowVoteRepository, "add_change_request", WindowChangeRequest()),
        (WindowVoteRepository, "add_agreement", WindowChangeAgreement()),
    ],
    ids=lambda value: value if isinstance(value, str) else getattr(value, "__name__", ""),
)
async def test_add_inserts_then_flushes_and_never_commits(repository, method, item) -> None:
    session = FakeSession()  # has no commit(): a repository that commits would fail here
    assert await getattr(repository(session), method)(item) is item
    assert session.events == [("add", item), ("flush", None)]


@pytest.mark.parametrize(
    ("repository", "method", "model"),
    [
        (ExpenseRepository, "get_attachment", Attachment),
        (PaymentRepository, "get_attachment", Attachment),
        (PaymentRepository, "get_bank_account", BankAccount),
        (RoomRepository, "get_room", Room),
        (RoomRepository, "get_user", User),
        (RoomRepository, "get_member", RoomMember),
        (RoomRepository, "get_category", Category),
        (UsageRepository, "get_operator_by_id", OperatorAccount),
        (UtilityRepository, "get_attachment", Attachment),
        (WindowVoteRepository, "get_proposal", WindowVoteProposal),
    ],
    ids=lambda value: value if isinstance(value, str) else getattr(value, "__name__", ""),
)
async def test_primary_key_lookup_returns_the_row_or_none(repository, method, model) -> None:
    session, row = FakeSession(), object()
    session.stored[(model, ITEM)] = row
    lookup = getattr(repository(session), method)
    assert await lookup(ITEM) is row
    assert await lookup(uuid.uuid4()) is None


@pytest.mark.parametrize(
    ("repository", "method", "key", "table"),
    [
        (ExpenseRepository, "get", ITEM, "expenses"),
        (PaymentRepository, "get_payment", ITEM, "payments"),
        (RoomRepository, "get_room_by_chat_id", -1001, "rooms"),
        (SchedulerRepository, "get_job", ITEM, "scheduled_jobs"),
        (SchedulerRepository, "get_payment", ITEM, "payments"),
        (SchedulerRepository, "get_window_vote", ITEM, "window_votes"),
        (SchedulerRepository, "get_change_request", ITEM, "window_change_requests"),
        (WindowVoteRepository, "get_vote", ITEM, "window_votes"),
        (WindowVoteRepository, "get_open_vote", ROOM, "window_votes"),
        (WindowVoteRepository, "get_change_request", ITEM, "window_change_requests"),
        (WindowVoteRepository, "get_open_change_request", ROOM, "window_change_requests"),
    ],
    ids=lambda value: value if isinstance(value, str) else getattr(value, "__name__", ""),
)
async def test_row_lock_is_taken_only_on_request(repository, method, key, table) -> None:
    row = object()
    session = FakeSession([row], [])
    lookup = getattr(repository(session), method)
    assert await lookup(key, for_update=True) is row
    lock = "FOR NO KEY UPDATE" if table == "rooms" else "FOR UPDATE"
    assert f"FROM {table}" in session.sql and lock in session.sql
    assert str(key) in session.sql
    assert await lookup(key) is None
    assert lock not in session.sql


@pytest.mark.parametrize(
    ("repository", "method", "args", "conditions"),
    [
        (PaymentRepository, "list_bank_accounts_by_user", (ITEM,), ["bank_accounts.user_id ="]),
        (
            PaymentRepository,
            "list_in_flight_payments_for_room",
            (ROOM,),
            ["payments.room_id =", "IN ('PAID', 'UNDER_REVIEW')"],
        ),
        (RoomRepository, "list_members", (ROOM,), ["room_members.room_id =", "joined_at"]),
        (RoomRepository, "list_memberships_of_user", (ITEM,), ["room_members.user_id ="]),
        (
            SchedulerRepository,
            "find_overdue_pending_expenses",
            (NOW,),
            ["status = 'PENDING'", "auto_confirm_disabled IS false", "review_deadline <="],
        ),
        (
            SchedulerRepository,
            "find_overdue_window_votes",
            (NOW,),
            ["window_votes.status = 'OPEN'", "ends_at <="],
        ),
        (
            SchedulerRepository,
            "find_votes_needing_reminder",
            (NOW, timedelta(hours=2)),
            ["reminder_sent IS false", "ends_at >", "'2026-12-20 14:00:00+00:00'"],
        ),
        (
            SchedulerRepository,
            "find_overdue_change_requests",
            (NOW,),
            ["window_change_requests.status = 'OPEN'", "ends_at <="],
        ),
        (
            SchedulerRepository,
            "find_payments_needing_confirm_reminder",
            (NOW, timedelta(hours=24)),
            ["status = 'PAID'", "reminder_sent_at IS NULL", "'2026-12-19 12:00:00+00:00'"],
        ),
        (
            SchedulerRepository,
            "find_members_for_debt_reminders",
            (NOW, timedelta(hours=24), timedelta(hours=48)),
            [
                "stage = 0 AND room_members.debt_since <= '2026-12-19 12:00:00+00:00'",
                "stage = 1 AND room_members.debt_since <= '2026-12-18 12:00:00+00:00'",
            ],
        ),
        (
            SchedulerRepository,
            "find_expenses_needing_deadline_reminder",
            (NOW, timedelta(hours=24), 1440),
            ["review_window_minutes > 1440", "NOT (EXISTS", "status = 'DONE'"],
        ),
        (
            SchedulerRepository,
            "list_inflight_payments",
            (ROOM,),
            ["payments.room_id =", "IN ('PAID', 'UNDER_REVIEW')"],
        ),
        (UtilityRepository, "list_settings", (ROOM,), ["room_utility_settings.room_id ="]),
        (WindowVoteRepository, "list_active_members", (ROOM,), ["status = 'ACTIVE'"]),
        (
            WindowVoteRepository,
            "list_blocking_expenses_for_member",
            (ROOM, MEMBER),
            ["IN ('PENDING', 'DISPUTED')", "payer_member_id =", "expense_splits.member_id ="],
        ),
        (
            WindowVoteRepository,
            "list_blocking_payments_for_member",
            (ROOM, MEMBER),
            ["IN ('PAID', 'UNDER_REVIEW')", "recipient_member_id ="],
        ),
        (WindowVoteRepository, "list_proposals_for_vote", (ITEM,), ["ORDER BY", "vote_id ="]),
        (WindowVoteRepository, "list_ballots_for_vote", (ITEM,), ["ORDER BY", "vote_id ="]),
        (WindowVoteRepository, "list_agreements_for_request", (ITEM,), ["request_id ="]),
    ],
    ids=lambda value: value if isinstance(value, str) else getattr(value, "__name__", ""),
)
async def test_list_queries_filter_rows(repository, method, args, conditions) -> None:
    rows = [object(), object()]
    session = FakeSession(rows, [])
    query = getattr(repository(session), method)
    assert await query(*args) == rows
    for condition in conditions:
        assert condition in session.sql
    assert await query(*args) == []


@pytest.mark.parametrize(
    ("repository", "method", "args", "conditions"),
    [
        (ExpenseRepository, "get_by_attachment", (ITEM,), ["status != 'CANCELLED'", "LIMIT 1"]),
        (
            ExpenseRepository,
            "invoice_for_period",
            (ROOM, "2026-12"),
            ["billing_period = '2026-12'", "invoice_details IS NOT NULL", "!= 'CANCELLED'"],
        ),
        (RoomRepository, "get_user_by_telegram_id", (42,), ["telegram_user_id = 42"]),
        (RoomRepository, "get_member_by_user", (ROOM, ITEM), ["room_id =", "user_id ="]),
        (UsageRepository, "get_operator_by_username", ("ops",), ["username = 'ops'"]),
        (UtilityRepository, "get_setting", (ROOM, UtilityType.WATER), ["utility_type = 'WATER'"]),
        (
            UtilityRepository,
            "find_duplicate_utility_bill",
            (ROOM, UtilityType.WATER, "2026-12"),
            ["utility_type = 'WATER'", "'water'", "IN ('PENDING', 'CONFIRMED', 'DISPUTED')"],
        ),
        (WindowVoteRepository, "get_proposal_by_minutes", (ITEM, 2880), ["= 2880"]),
        (WindowVoteRepository, "get_ballot", (ITEM, MEMBER), ["proposal_id =", "member_id ="]),
        (WindowVoteRepository, "get_agreement", (ITEM, MEMBER), ["request_id =", "member_id ="]),
    ],
    ids=lambda value: value if isinstance(value, str) else getattr(value, "__name__", ""),
)
async def test_single_row_queries(repository, method, args, conditions) -> None:
    row = object()
    session = FakeSession([row], [])
    query = getattr(repository(session), method)
    assert await query(*args) is row
    for condition in conditions:
        assert condition in session.sql
    assert await query(*args) is None


@pytest.mark.parametrize(
    ("repository", "method", "args"),
    [
        (PaymentRepository, "count_unconfirmed_expenses", (ROOM,)),
        (RoomRepository, "count_members", (ROOM,)),
        (UsageRepository, "count_distinct_active_users", (NOW, NOW)),
        (UsageRepository, "count_new_rooms", (NOW, NOW)),
        (UsageRepository, "count_active_rooms", (NOW, NOW)),
        (WindowVoteRepository, "count_active_custom_categories", (ROOM,)),
        (WindowVoteRepository, "count_ballots_for_proposal", (ITEM,)),
    ],
    ids=lambda value: value if isinstance(value, str) else getattr(value, "__name__", ""),
)
async def test_counts_default_to_zero(repository, method, args) -> None:
    session = FakeSession([4], [None])
    count = getattr(repository(session), method)
    assert await count(*args) == 4
    assert "count(" in session.sql
    assert await count(*args) == 0


# --- expenses ---------------------------------------------------------------


async def test_expense_list_applies_optional_status_and_limit() -> None:
    session = FakeSession()
    repo = ExpenseRepository(session)
    await repo.list_by_room(ROOM, statuses=[ExpenseStatus.PENDING], limit=5)
    assert "IN ('PENDING')" in session.sql and session.sql.endswith("LIMIT 5")
    await repo.list_by_room(ROOM)
    assert " IN (" not in session.sql and "LIMIT" not in session.sql


async def test_overdue_includes_a_deadline_exactly_now() -> None:
    session = FakeSession()
    await ExpenseRepository(session).list_overdue(ROOM, NOW)
    assert "review_deadline <= '2026-12-20 12:00:00+00:00'" in session.sql
    assert "status = 'PENDING'" in session.sql


async def test_optimistic_update_increments_version_and_reports_a_stale_write() -> None:
    session = FakeSession([(ITEM,)], [])
    repo = ExpenseRepository(session)
    assert await repo.update_if_version(
        ITEM, 3, expected_statuses=[ExpenseStatus.PENDING], status=ExpenseStatus.CONFIRMED
    )
    assert "version=(expenses.version + 1)" in session.sql
    assert "expenses.version = 3" in session.sql and "IN ('PENDING')" in session.sql
    assert await repo.update_if_version(ITEM, 3, description="x") is False


async def test_optimistic_update_refuses_an_explicit_version() -> None:
    session = FakeSession()
    with pytest.raises(ValueError, match="incremented automatically"):
        await ExpenseRepository(session).update_if_version(ITEM, 1, version=9)
    assert session.statements == []


async def test_replace_splits_removes_old_rows_before_inserting() -> None:
    session = FakeSession()
    old, new = ExpenseSplit(share_amount=1), ExpenseSplit(share_amount=2)
    expense = Expense(splits=[old])
    await ExpenseRepository(session).replace_splits(expense, [new])
    assert expense.splits == [new]
    assert session.events == [("flush", None), ("flush", None)]


async def test_approval_upsert_replaces_the_members_vote() -> None:
    row = object()
    session = FakeSession([row])
    saved = await ExpenseRepository(session).upsert_approval(
        expense_id=ITEM,
        member_id=MEMBER,
        decision=ApprovalDecision.REJECT,
        expense_version=2,
        reason_code=RejectionReason.OTHER,
        reason_note="note",
    )
    assert saved is row
    assert "ON CONFLICT (expense_id, member_id) DO UPDATE" in session.sql
    assert "'REJECT'" in session.sql and "'note'" in session.sql


async def test_approvals_can_be_listed_by_version_and_cleared_except_one_member() -> None:
    session = FakeSession(rowcount=2)
    repo = ExpenseRepository(session)
    await repo.list_approvals(ITEM, expense_version=2)
    assert "expense_version = 2" in session.sql
    await repo.list_approvals(ITEM)
    assert "expense_version =" not in session.sql
    assert await repo.clear_approvals(ITEM, keep_member_id=MEMBER) == 2
    assert f"member_id != '{MEMBER}'" in session.sql
    assert await repo.clear_approvals(ITEM) == 2
    assert "member_id" not in session.sql


async def test_delivery_queue() -> None:
    job = object()
    session = FakeSession([job])
    repo = ExpenseRepository(session)
    expense = Expense(id=ITEM, content_revision=4)
    repo.enqueue(expense)
    repo.enqueue(expense, "notice", recipient=42, body="hi", available_at=NOW)
    card, notice = (item for _, item in session.events)
    assert (card.expense_id, card.revision, card.kind, card.recipient) == (ITEM, 4, "card", None)
    assert (notice.kind, notice.recipient, notice.body) == ("notice", 42, "hi")
    assert notice.available_at == NOW
    assert await repo.next_delivery(NOW) is job
    assert "FOR UPDATE SKIP LOCKED" in session.sql
    await repo.finish_delivery(job)
    assert session.events[-1] == ("delete", job)


# --- ledger -----------------------------------------------------------------


async def test_ledger_append_many_and_net_balances() -> None:
    session = FakeSession([(MEMBER, 150_000), (ITEM, -150_000)], [])
    repo = LedgerRepository(session)
    entries = [LedgerEntry(), LedgerEntry()]
    assert await repo.append_many(iter(entries)) == entries
    assert [name for name, _ in session.events] == ["add", "add", "flush"]
    assert await repo.net_balances(ROOM) == {MEMBER: 150_000, ITEM: -150_000}
    assert await repo.net_balances(ROOM) == {}


@pytest.mark.parametrize(
    ("method", "column"), [("list_by_room", "room_id"), ("list_by_member", "member_id")]
)
async def test_ledger_period_includes_the_start_and_excludes_the_end(method, column) -> None:
    session = FakeSession()
    query = getattr(LedgerRepository(session), method)
    await query(ITEM, since=NOW, until=NOW + timedelta(days=1))
    assert "effective_at >= '2026-12-20 12:00:00+00:00'" in session.sql
    assert "effective_at < '2026-12-21 12:00:00+00:00'" in session.sql
    await query(ITEM)
    assert f"{column} = '{ITEM}' ORDER BY" in session.sql


async def test_ledger_list_by_expense() -> None:
    session = FakeSession(["entry"])
    assert await LedgerRepository(session).list_by_expense(ITEM) == ["entry"]
    assert f"expense_id = '{ITEM}'" in session.sql


# --- rooms ------------------------------------------------------------------


async def test_scan_is_consumed_only_while_some_remain() -> None:
    session = FakeSession([(ROOM,)], [])
    repo = RoomRepository(session)
    assert await repo.try_consume_scan(ROOM) is True
    assert "scans_remaining > 0" in session.sql
    assert "scans_remaining=(rooms.scans_remaining - 1)" in session.sql
    assert await repo.try_consume_scan(ROOM) is False


async def test_category_lookup_ignores_case_and_spaces() -> None:
    session = FakeSession(["row"])
    assert await RoomRepository(session).get_category_by_name(ROOM, "  RENT ") == "row"
    assert "lower(categories.name) = 'rent'" in session.sql


async def test_categories_hide_archived_ones_by_default() -> None:
    session = FakeSession()
    repo = RoomRepository(session)
    await repo.list_categories(ROOM)
    assert "is_archived IS false" in session.sql
    await repo.list_categories(ROOM, include_archived=True)
    assert "is_archived IS false" not in session.sql
    items = [Category(), Category()]
    assert await repo.add_categories(iter(items)) == items
    assert [name for name, _ in session.events] == ["add", "add", "flush"]


# --- payments ---------------------------------------------------------------


async def test_payment_lists_apply_optional_filters() -> None:
    session = FakeSession()
    repo = PaymentRepository(session)
    await repo.list_payments_by_room(ROOM, statuses=[PaymentStatus.PAID], limit=1)
    assert "IN ('PAID')" in session.sql and session.sql.endswith("LIMIT 1")
    await repo.list_payments_by_room(ROOM)
    assert " IN (" not in session.sql and "LIMIT" not in session.sql
    await repo.list_payments_by_member(MEMBER, statuses=[PaymentStatus.RECEIVED])
    assert "payer_member_id" in session.sql and "OR payments.recipient_member_id" in session.sql
    assert "IN ('RECEIVED')" in session.sql
    await repo.list_payments_by_member(MEMBER)
    assert " IN (" not in session.sql


async def test_bank_account_default_and_delete() -> None:
    session = FakeSession()
    repo = PaymentRepository(session)
    await repo.set_user_default_bank_account(MEMBER, None)
    assert "default_bank_account_id=NULL" in session.sql
    account = BankAccount()
    await repo.delete_bank_account(account)
    assert session.events[-2:] == [("delete", account), ("flush", None)]


# --- utilities --------------------------------------------------------------


async def test_reading_never_replaces_a_newer_period() -> None:
    session = FakeSession()
    await UtilityRepository(session).advance_reading(ROOM, UtilityType.WATER, 120, "2026-12")
    assert "ON CONFLICT (room_id, utility_type) DO UPDATE" in session.sql
    assert "last_billing_period IS NULL OR" in session.sql
    assert "last_billing_period < '2026-12'" in session.sql


async def test_setting_upsert_updates_only_given_values() -> None:
    session = FakeSession(["row"], ["row"])
    repo = UtilityRepository(session)
    await repo.upsert_setting(ROOM, UtilityType.WATER, unit_price=20_000)
    changed = session.sql.split("DO UPDATE SET")[1]
    assert "unit_price = 20000" in changed and "last_reading =" not in changed
    await repo.upsert_setting(
        ROOM, UtilityType.WATER, last_reading=7, last_billing_period="2026-12"
    )
    changed = session.sql.split("DO UPDATE SET")[1]
    assert "last_reading = 7" in changed and "unit_price =" not in changed


async def test_draft_deletion_is_flushed() -> None:
    session, draft = FakeSession(), Expense()
    await UtilityRepository(session).delete_draft(draft)
    assert session.events == [("delete", draft), ("flush", None)]


async def test_filtered_expenses_never_include_drafts() -> None:
    session = FakeSession()
    repo = UtilityRepository(session)
    await repo.list_filtered_expenses(ROOM)
    assert "status != 'DRAFT'" in session.sql and session.sql.endswith("LIMIT 50")
    start, end = NOW, NOW + timedelta(days=30)
    await repo.list_filtered_expenses(ROOM, period_start=start, period_end=end)
    assert "billing_period =" not in session.sql
    await repo.list_filtered_expenses(
        ROOM,
        period_label="2026-12",
        period_start=start,
        period_end=end,
        category_id=ITEM,
        status=ExpenseStatus.CONFIRMED,
        settled_since=NOW,
        limit=3,
    )
    for condition in (
        "billing_period = '2026-12' OR",
        "billing_period IS NULL",
        f"category_id = '{ITEM}'",
        "status = 'CONFIRMED'",
        "IN ('PENDING', 'DISPUTED') OR",
        "LIMIT 3",
    ):
        assert condition in session.sql


async def test_category_spending_and_empty_period() -> None:
    session = FakeSession([(ITEM, "Rent", 3_000_000, 1)])
    repo = UtilityRepository(session)
    rows = await repo.aggregate_category_spending(ROOM, since=NOW, until=NOW + timedelta(days=1))
    assert [(r.category_name, r.total_amount, r.expense_count) for r in rows] == [
        ("Rent", 3_000_000, 1)
    ]
    assert "status = 'CONFIRMED'" in session.sql
    # The Free plan's history limit starts exactly where the period ends: nothing to query.
    until = NOW + timedelta(days=1)
    assert (
        await repo.aggregate_category_spending(ROOM, since=NOW, until=until, settled_since=until)
        == []
    )
    assert len(session.statements) == 1


# --- scheduler --------------------------------------------------------------


def make_job(**values: Any) -> ScheduledJob:
    defaults = dict(
        job_type=ScheduledJobType.DISPUTE_REMINDER,
        status=ScheduledJobStatus.PENDING,
        room_id=ROOM,
        target_id=ITEM,
        run_at=NOW,
        payload={},
        attempts=0,
    )
    return ScheduledJob(**defaults | values)


async def test_enqueue_keeps_an_identical_job() -> None:
    current = make_job()
    session = FakeSession([current])
    job = await SchedulerRepository(session).enqueue_job(
        ScheduledJobType.DISPUTE_REMINDER, ITEM, NOW, room_id=ROOM
    )
    assert job is current and session.events == []


async def test_enqueue_replaces_a_rescheduled_job() -> None:
    old = make_job()
    session = FakeSession([old])
    job = await SchedulerRepository(session).enqueue_job(
        ScheduledJobType.DISPUTE_REMINDER, ITEM, NOW + timedelta(days=1), payload={"a": 1}
    )
    assert old.status == ScheduledJobStatus.CANCELLED
    assert (job.status, job.payload) == (ScheduledJobStatus.PENDING, {"a": 1})
    assert session.events == [("add", job), ("flush", None)]


async def test_done_job_is_recorded_and_found() -> None:
    session = FakeSession([ITEM], [])
    repo = SchedulerRepository(session)
    job = await repo.record_done_job(ScheduledJobType.EXPENSE_DEADLINE_REMINDER, ITEM, NOW)
    assert (job.status, job.completed_at) == (ScheduledJobStatus.DONE, NOW)
    assert await repo.has_done_deadline_reminder(ITEM, 2) is True
    assert "= '2'" in session.sql
    assert await repo.has_done_deadline_reminder(ITEM, 2) is False


async def test_cancel_jobs_can_be_limited_to_types() -> None:
    session = FakeSession(rowcount=None)
    repo = SchedulerRepository(session)
    assert await repo.cancel_jobs(ITEM, job_types=[ScheduledJobType.DISPUTE_REMINDER]) == 0
    assert "IN ('DISPUTE_REMINDER')" in session.sql
    await repo.cancel_jobs(ITEM)
    assert "job_type" not in session.sql


async def test_claim_counts_an_attempt_only_for_an_expired_lease() -> None:
    due = make_job()
    stale = make_job(status=ScheduledJobStatus.RUNNING, attempts=2)
    session = FakeSession([], [due, stale])
    assert await SchedulerRepository(session).claim_due_jobs(NOW) == [due, stale]
    assert "status='FAILED'" in session.statements[0]
    assert "FOR UPDATE SKIP LOCKED" in session.sql
    assert (due.attempts, stale.attempts) == (0, 3)
    assert {due.status, stale.status} == {ScheduledJobStatus.RUNNING}
    assert due.locked_at == NOW


async def test_claim_without_due_jobs_writes_nothing() -> None:
    session = FakeSession()
    assert await SchedulerRepository(session).claim_due_jobs(NOW) == []
    assert session.events == []


@pytest.mark.parametrize(
    ("attempts", "retry_at", "expected"),
    [
        (0, NOW, ScheduledJobStatus.PENDING),
        (3, NOW, ScheduledJobStatus.PENDING),
        (4, NOW, ScheduledJobStatus.FAILED),
        (0, None, ScheduledJobStatus.FAILED),
    ],
)
async def test_failed_job_is_retried_until_the_last_attempt(attempts, retry_at, expected) -> None:
    job = make_job(attempts=attempts)
    await SchedulerRepository(FakeSession()).mark_failed(job, "boom", retry_at=retry_at)
    assert (job.status, job.attempts, job.last_error) == (expected, attempts + 1, "boom")


async def test_done_job_clears_its_lock_and_error() -> None:
    job = make_job(locked_at=NOW, last_error="boom")
    await SchedulerRepository(FakeSession()).mark_done(job, NOW)
    assert (job.status, job.locked_at, job.last_error) == (ScheduledJobStatus.DONE, None, None)


async def test_first_confirmed_reading_creates_the_setting() -> None:
    session = FakeSession()
    setting = await SchedulerRepository(session).update_utility_last_reading(
        ROOM, UtilityType.WATER, 10, billing_period="2026-12", unit_price=5, now=NOW
    )
    assert (setting.last_reading, setting.unit_price, setting.updated_at) == (10, 5, NOW)
    assert session.events == [("add", setting), ("flush", None)]


@pytest.mark.parametrize(
    ("reading", "expected"),
    [(99, (100, "2026-11")), (100, (100, "2026-12")), (101, (101, "2026-12"))],
)
async def test_confirmed_reading_never_goes_backwards(reading, expected) -> None:
    setting = RoomUtilitySetting(last_reading=100, last_billing_period="2026-11", unit_price=1)
    await SchedulerRepository(FakeSession([setting])).update_utility_last_reading(
        ROOM, UtilityType.WATER, reading, billing_period="2026-12", unit_price=7, now=NOW
    )
    assert (setting.last_reading, setting.last_billing_period) == expected
    assert (setting.unit_price, setting.updated_at) == (7, NOW)


# --- window votes -----------------------------------------------------------


async def test_rooms_and_category_counts() -> None:
    session = FakeSession([("room", "member")], [(ITEM, 3)])
    repo = WindowVoteRepository(session)
    assert await repo.list_active_rooms_for_user(42) == [("room", "member")]
    assert "telegram_user_id = 42" in session.sql and "status = 'ACTIVE'" in session.sql
    assert await repo.category_expense_counts(ROOM) == {ITEM: 3}


@pytest.mark.parametrize(("rowcount", "deleted"), [(1, True), (0, False), (None, False)])
async def test_ballot_deletion_reports_whether_a_row_existed(rowcount, deleted) -> None:
    session = FakeSession(rowcount=rowcount)
    repo = WindowVoteRepository(session)
    assert await repo.delete_ballot(ITEM, MEMBER) is deleted
    assert await repo.delete_member_ballots_in_vote(ITEM, MEMBER) == (rowcount or 0)
    assert await repo.delete_member_agreements_in_request(ITEM, MEMBER) == (rowcount or 0)


@pytest.mark.parametrize(
    ("vote_closed", "request_closed", "expected"),
    [
        (None, None, None),
        (NOW, None, NOW),
        (None, NOW, NOW),
        (NOW, NOW + timedelta(seconds=1), NOW + timedelta(seconds=1)),
    ],
)
async def test_cooldown_starts_at_the_latest_closed_event(
    vote_closed, request_closed, expected
) -> None:
    session = FakeSession([vote_closed], [request_closed])
    assert await WindowVoteRepository(session).get_last_closed_window_event_at(ROOM) == expected


# --- operator statistics ----------------------------------------------------


@pytest.mark.parametrize(
    ("grouping", "start", "end", "expected"),
    [
        ("day", date(2026, 12, 31), date(2027, 1, 1), ["2026-12-31", "2027-01-01"]),
        ("day", date(2026, 12, 2), date(2026, 12, 1), []),
        ("week", date(2026, 12, 20), date(2026, 12, 21), ["2026-12-14", "2026-12-21"]),
        ("month", date(2026, 12, 31), date(2027, 1, 1), ["2026-12", "2027-01"]),
    ],
)
def test_statistics_periods(grouping, start, end, expected) -> None:
    assert _generate_bucket_keys(start, end, grouping) == expected


async def test_usage_event_and_audit_log() -> None:
    session = FakeSession()
    repo = UsageRepository(session)
    event = await repo.record_event("IMAGE_SCAN", room_id=ROOM)
    assert (event.event_type, event.room_id, event.user_id) == ("IMAGE_SCAN", ROOM, None)
    assert (await repo.add_audit_log(ITEM, "LOGIN")).details == {}
    assert (await repo.add_audit_log(ITEM, "PLAN", {"a": 1})).details == {"a": 1}


async def test_plan_change_returns_only_anonymous_fields() -> None:
    row = SimpleNamespace(id=ROOM, plan_type="PRO", scans_remaining=200)
    repo = UsageRepository(FakeSession([row], []))
    changed = await repo.set_room_plan(ROOM, PlanType.PRO, scans_remaining=200, reset_at=NOW)
    assert changed == {
        "room_id": ROOM,
        "plan_type": PlanType.PRO,
        "scans_remaining": 200,
        "updated_at": NOW,
    }
    assert await repo.set_room_plan(ROOM, PlanType.PRO, scans_remaining=200, reset_at=NOW) is None


async def test_breakdowns_fill_missing_groups_with_zero() -> None:
    repo = UsageRepository(
        FakeSession(
            [(PlanType.PRO, 2)],
            [(SourceType.PHOTO, 5), ("TEXT", 1)],
            [(True, 3), (False, 4)],
            [],
        )
    )
    assert await repo.count_rooms_by_plan() == {"FREE": 0, "PRO": 2}
    assert await repo.get_expense_source_breakdown(NOW, NOW) == {"TEXT": 1, "PHOTO": 5, "METER": 0}
    assert await repo.get_expense_confirmation_breakdown(NOW, NOW) == {"manual": 4, "auto": 3}
    assert await repo.get_expense_confirmation_breakdown(NOW, NOW) == {"manual": 0, "auto": 0}


async def test_heatmap_ignores_values_outside_the_week() -> None:
    rows = [(1, 0, 2), (7, 23, 3), (8, 0, 9), (1, 24, 9)]
    heatmap = await UsageRepository(FakeSession(rows)).get_peak_hours_heatmap(NOW, NOW)
    assert (len(heatmap), len(heatmap[0])) == (7, 24)
    assert (heatmap[0][0], heatmap[6][23], sum(map(sum, heatmap))) == (2, 3, 5)


async def test_peak_months_cross_the_year() -> None:
    end = datetime(2027, 2, 1, tzinfo=UTC)
    months = await UsageRepository(FakeSession([("2026-12", 4)])).get_peak_months(end, months=3)
    assert months == [
        {"month": "2026-11", "count": 0},
        {"month": "2026-12", "count": 4},
        {"month": "2027-01", "count": 0},
    ]


@pytest.mark.parametrize(("events", "photos"), [(3, 1), (1, 3), (3, None)])
async def test_image_scans_use_the_larger_source(events, photos) -> None:
    repo = UsageRepository(FakeSession([events], [photos]))
    assert await repo.count_image_scans_used(NOW, NOW) == 3


async def test_activity_series_merges_every_source_per_day() -> None:
    first, second = datetime(2026, 12, 1), datetime(2026, 12, 2)
    session = FakeSession(
        [(first, 2)], [(second, 1)], [(first, 5)], [(first, 1)], [(first, 4), (second, 1)]
    )
    series = await UsageRepository(session).get_activity_series(
        first.replace(tzinfo=UTC), datetime(2026, 12, 3, tzinfo=UTC)
    )
    keys = ("period", "active_users", "new_rooms", "expenses_count", "image_scans")
    assert [tuple(day[key] for key in keys) for day in series] == [
        ("2026-12-01", 2, 0, 5, 4),
        ("2026-12-02", 0, 1, 0, 1),
    ]


async def test_statistics_never_select_personal_columns() -> None:
    """BR09: the Operator Console sees no names, descriptions or bank details."""

    session = FakeSession()
    repo = UsageRepository(session)
    end = NOW + timedelta(days=1)
    await repo.get_activity_series(NOW, end)
    await repo.get_peak_hours_heatmap(NOW, end)
    await repo.get_peak_months(end)
    await repo.count_distinct_active_users(NOW, end)
    await repo.count_active_rooms(NOW, end)
    for statement in session.statements:
        for column in ("display_name", "username", "rooms.name", "description", "account_number"):
            assert column not in statement
