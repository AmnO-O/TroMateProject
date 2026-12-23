from __future__ import annotations

import inspect
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import CheckConstraint

from app.db.enums import (
    MemberStatus,
    PaymentStatus,
    ScheduledJobStatus,
    ScheduledJobType,
    UtilityType,
    WindowRequestStatus,
    WindowVoteStatus,
)
from app.db.models import (
    Base,
    Expense,
    LedgerEntry,
    Payment,
    Room,
    RoomMember,
    ScheduledJob,
)
from app.repositories import LedgerRepository

EXPECTED_TABLES = {
    "users",
    "bank_accounts",
    "rooms",
    "room_members",
    "room_utility_settings",
    "categories",
    "attachments",
    "expenses",
    "expense_deliveries",
    "expense_splits",
    "expense_approvals",
    "payments",
    "ledger_entries",
    "usage_events",
    "webhook_state",
    "window_votes",
    "window_vote_proposals",
    "window_vote_ballots",
    "window_change_requests",
    "window_change_agreements",
    "scheduled_jobs",
    "operator_accounts",
    "operator_audit_logs",
}


def test_metadata_contains_every_table_with_scrum_122_names() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_expense_has_optimistic_locking_version_column() -> None:
    column = Expense.__table__.c.version
    assert not column.nullable
    assert column.server_default is not None
    assert column.server_default.arg.text == "1"


def test_money_columns_are_bigint_vnd() -> None:
    for table, column in [
        ("expenses", "total_amount"),
        ("expense_splits", "share_amount"),
        ("payments", "amount"),
        ("ledger_entries", "amount_delta"),
    ]:
        assert Base.metadata.tables[table].c[column].type.python_type is int


def test_ledger_repository_is_append_only() -> None:
    public = {
        name
        for name, _ in inspect.getmembers(LedgerRepository, inspect.isfunction)
        if not name.startswith("_")
    }
    mutating = {n for n in public if n.startswith(("update", "delete", "remove", "set", "edit"))}

    assert mutating == set()
    assert {"append", "append_many"} <= public


def test_ledger_entry_has_effective_and_created_timestamps() -> None:
    columns = LedgerEntry.__table__.c
    assert columns.effective_at.type.timezone
    assert columns.created_at.type.timezone


def test_room_review_timeout_column_is_nullable_with_no_default() -> None:
    column = Room.__table__.c.review_timeout_minutes
    assert column.nullable is True
    assert column.server_default is None
    assert column.default is None or column.default.arg is None
    assert Room(telegram_chat_id=1, name="P302").review_timeout_minutes is None


def test_room_review_timeout_check_constraint_only_requires_positive() -> None:
    # SCRUM-138: the BR03 range is configurable and validated by the application.
    constraints = {c.name: c for c in Room.__table__.constraints if isinstance(c, CheckConstraint)}
    sql = str(constraints["ck_rooms_review_timeout_allowed"].sqltext)
    assert sql == "review_timeout_minutes IS NULL OR review_timeout_minutes > 0"


def test_alembic_single_head_for_v3_room_window() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    config = Config(str(backend_dir / "alembic.ini"))
    config.set_main_option("script_location", str(backend_dir / "alembic"))
    script = ScriptDirectory.from_config(config)

    assert script.get_heads() == ["20261222uc03a"]
    assert script.get_revision("20261222uc03a").down_revision == "uc04invoice"
    assert script.get_revision("uc04invoice").down_revision == "20261218pr37idx"
    assert script.get_revision("20261218pr37idx").down_revision == "20261214core"
    assert script.get_revision("20261214core").down_revision == "uc05soloshare"
    assert script.get_revision("uc05soloshare").down_revision == "scrum138window"
    assert script.get_revision("scrum138window").down_revision == "uc05creatorvote"
    assert script.get_revision("uc05creatorvote").down_revision == "uc05delivery"
    assert script.get_revision("uc05delivery").down_revision == "uc01uc05merge"
    assert set(script.get_revision("uc01uc05merge").down_revision) == {"124draft", "a3c7e91f4b20"}
    rev = script.get_revision("a3c7e91f4b20")
    assert rev is not None
    assert rev.down_revision == "bd5bbd1d9957"


def test_new_enums_and_schema_columns() -> None:
    assert "review_default_action" not in set(Room.__table__.c.keys())
    assert {"scans_reset_at", "ocr_error_count_window", "ocr_error_window_start"} <= set(
        Room.__table__.c.keys()
    )
    assert {"status", "left_at", "debt_since", "debt_reminder_stage"} <= set(
        RoomMember.__table__.c.keys()
    )
    assert {
        "utility_type",
        "billing_period",
        "meter_prev_reading",
        "meter_curr_reading",
        "meter_unit_price",
        "auto_confirm_disabled",
        "draft_message_id",
    } <= set(Expense.__table__.c.keys())
    assert {
        "reference_code",
        "transaction_ref",
        "dispute_note",
        "cancelled_at",
        "cancelled_by_member_id",
        "reminder_sent_at",
    } <= set(Payment.__table__.c.keys())
    assert "uq_expenses_utility_billing_period" in {idx.name for idx in Expense.__table__.indexes}
    assert set(MemberStatus) == {"ACTIVE", "LEFT_PENDING_SETTLEMENT", "LEFT"}
    assert set(PaymentStatus) == {"PENDING", "PAID", "UNDER_REVIEW", "RECEIVED", "CANCELLED"}
    assert set(UtilityType) == {"ELECTRICITY", "WATER", "RENT", "INTERNET", "OTHER"}
    assert set(WindowVoteStatus) == {"OPEN", "ADOPTED", "FAILED"}
    assert set(WindowRequestStatus) == {"OPEN", "APPROVED", "EXPIRED"}
    assert set(ScheduledJobStatus) == {"PENDING", "RUNNING", "DONE", "CANCELLED", "FAILED"}
    assert "DEBT_REMINDER_24H" in set(ScheduledJobType)
    assert ScheduledJob.__table__.c.job_type.type.length >= max(
        len(v.value) for v in ScheduledJobType
    )
    assert RoomMember.__table__.c.status.type.length >= max(len(v.value) for v in MemberStatus)
