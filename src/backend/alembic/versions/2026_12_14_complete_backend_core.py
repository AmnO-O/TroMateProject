"""Complete backend core schema: rooms, members, expenses, payments, votes, jobs, operators.

Revision ID: 20261214core
Revises: uc05soloshare
Create Date: 2026-12-14 12:30:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "20261214core"
down_revision: str | Sequence[str] | None = "uc05soloshare"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _payment_statuses(include_extended: bool) -> None:
    values = "'PENDING', 'PAID', 'RECEIVED'"
    if include_extended:
        values = "'PENDING', 'PAID', 'UNDER_REVIEW', 'RECEIVED', 'CANCELLED'"
    name = op.f("ck_payments_payment_status")
    op.drop_constraint(name, "payments", type_="check")
    op.create_check_constraint(name, "payments", f"status IN ({values})")


def upgrade() -> None:
    # --- rooms ----------------------------------------------------------------
    op.drop_column("rooms", "review_default_action")
    op.add_column("rooms", sa.Column("scans_reset_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "rooms",
        sa.Column(
            "ocr_error_count_window",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "rooms", sa.Column("ocr_error_window_start", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        op.f("ck_rooms_ocr_error_count_non_negative"),
        "rooms",
        "ocr_error_count_window >= 0",
    )

    # --- room_members ---------------------------------------------------------
    op.add_column(
        "room_members",
        sa.Column(
            "status",
            sa.Enum(
                "ACTIVE",
                "LEFT_PENDING_SETTLEMENT",
                "LEFT",
                name="member_status",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            server_default=sa.text("'ACTIVE'"),
            nullable=False,
        ),
    )
    op.add_column("room_members", sa.Column("left_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "room_members", sa.Column("debt_since", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "room_members",
        sa.Column(
            "debt_reminder_stage",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f("ck_room_members_debt_reminder_stage_valid"),
        "room_members",
        "debt_reminder_stage IN (0, 1, 2)",
    )
    op.drop_index("uq_room_members_one_room_rep", table_name="room_members")
    op.create_index(
        "uq_room_members_one_room_rep",
        "room_members",
        ["room_id"],
        unique=True,
        postgresql_where=sa.text("role = 'ROOM_REP' AND status = 'ACTIVE'"),
    )

    # --- expenses -------------------------------------------------------------
    op.add_column(
        "expenses",
        sa.Column(
            "utility_type",
            sa.Enum(
                "ELECTRICITY",
                "WATER",
                "RENT",
                "INTERNET",
                "OTHER",
                name="utility_type",
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            nullable=True,
        ),
    )
    op.add_column("expenses", sa.Column("billing_period", sa.String(length=16), nullable=True))
    op.add_column("expenses", sa.Column("meter_prev_reading", sa.Integer(), nullable=True))
    op.add_column("expenses", sa.Column("meter_curr_reading", sa.Integer(), nullable=True))
    op.add_column("expenses", sa.Column("meter_unit_price", sa.BigInteger(), nullable=True))
    op.add_column(
        "expenses",
        sa.Column(
            "auto_confirm_disabled",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column("expenses", sa.Column("draft_message_id", sa.BigInteger(), nullable=True))
    op.create_index(
        "uq_expenses_utility_billing_period",
        "expenses",
        ["room_id", "utility_type", "billing_period"],
        unique=True,
        postgresql_where=sa.text(
            "utility_type IN ('ELECTRICITY', 'WATER') AND billing_period IS NOT NULL "
            "AND status IN ('PENDING', 'CONFIRMED')"
        ),
    )

    # --- payments -------------------------------------------------------------
    _payment_statuses(True)
    op.add_column(
        "payments",
        sa.Column(
            "reference_code",
            sa.String(length=64),
            server_default=sa.text("''"),
            nullable=False,
        ),
    )
    op.add_column("payments", sa.Column("transaction_ref", sa.String(length=128), nullable=True))
    op.add_column("payments", sa.Column("dispute_note", sa.Text(), nullable=True))
    op.add_column("payments", sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("payments", sa.Column("cancelled_by_member_id", sa.Uuid(), nullable=True))
    op.add_column(
        "payments", sa.Column("reminder_sent_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_payments_cancelled_by_member_id_room_members"),
        "payments",
        "room_members",
        ["cancelled_by_member_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    # --- room_utility_settings ------------------------------------------------
    op.create_table(
        "room_utility_settings",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column(
            "utility_type",
            sa.Enum(
                "ELECTRICITY",
                "WATER",
                "RENT",
                "INTERNET",
                "OTHER",
                name="utility_type",
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            nullable=False,
        ),
        sa.Column("unit_price", sa.BigInteger(), nullable=True),
        sa.Column("last_reading", sa.Integer(), nullable=True),
        sa.Column("last_billing_period", sa.String(length=16), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "unit_price IS NULL OR unit_price > 0",
            name=op.f("ck_room_utility_settings_unit_price_positive"),
        ),
        sa.CheckConstraint(
            "last_reading IS NULL OR last_reading >= 0",
            name=op.f("ck_room_utility_settings_last_reading_non_negative"),
        ),
        sa.ForeignKeyConstraint(
            ["room_id"],
            ["rooms.id"],
            name=op.f("fk_room_utility_settings_room_id_rooms"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_room_utility_settings")),
        sa.UniqueConstraint(
            "room_id", "utility_type", name=op.f("uq_room_utility_settings_room_id_utility_type")
        ),
    )

    # --- window_votes & change requests ---------------------------------------
    op.create_table(
        "window_votes",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("opened_by_member_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("voting_period_minutes", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "OPEN",
                "ADOPTED",
                "FAILED",
                name="window_vote_status",
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            server_default=sa.text("'OPEN'"),
            nullable=False,
        ),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("adopted_window_minutes", sa.Integer(), nullable=True),
        sa.Column("message_id", sa.BigInteger(), nullable=True),
        sa.Column("reminder_sent", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "source IN ('REP_INIT', 'CHANGE_REQUEST')",
            name=op.f("ck_window_votes_valid_source"),
        ),
        sa.CheckConstraint(
            "voting_period_minutes > 0",
            name=op.f("ck_window_votes_voting_period_positive"),
        ),
        sa.CheckConstraint(
            "adopted_window_minutes IS NULL OR adopted_window_minutes > 0",
            name=op.f("ck_window_votes_adopted_window_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["opened_by_member_id"],
            ["room_members.id"],
            name=op.f("fk_window_votes_opened_by_member_id_room_members"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["room_id"],
            ["rooms.id"],
            name=op.f("fk_window_votes_room_id_rooms"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_window_votes")),
    )
    op.create_index(
        "ix_window_votes_room_id_status", "window_votes", ["room_id", "status"], unique=False
    )

    op.create_table(
        "window_vote_proposals",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("vote_id", sa.Uuid(), nullable=False),
        sa.Column("proposed_minutes", sa.Integer(), nullable=False),
        sa.Column("created_by_member_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "proposed_minutes > 0",
            name=op.f("ck_window_vote_proposals_proposed_minutes_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_member_id"],
            ["room_members.id"],
            name=op.f("fk_window_vote_proposals_created_by_member_id_room_members"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["vote_id"],
            ["window_votes.id"],
            name=op.f("fk_window_vote_proposals_vote_id_window_votes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_window_vote_proposals")),
        sa.UniqueConstraint(
            "vote_id",
            "proposed_minutes",
            name=op.f("uq_window_vote_proposals_vote_id_proposed_minutes"),
        ),
    )
    op.create_index(
        op.f("ix_window_vote_proposals_vote_id"),
        "window_vote_proposals",
        ["vote_id"],
        unique=False,
    )

    op.create_table(
        "window_vote_ballots",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("vote_id", sa.Uuid(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["member_id"],
            ["room_members.id"],
            name=op.f("fk_window_vote_ballots_member_id_room_members"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["window_vote_proposals.id"],
            name=op.f("fk_window_vote_ballots_proposal_id_window_vote_proposals"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["vote_id"],
            ["window_votes.id"],
            name=op.f("fk_window_vote_ballots_vote_id_window_votes"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_window_vote_ballots")),
        sa.UniqueConstraint(
            "proposal_id",
            "member_id",
            name=op.f("uq_window_vote_ballots_proposal_id_member_id"),
        ),
    )
    op.create_index(
        op.f("ix_window_vote_ballots_vote_id"),
        "window_vote_ballots",
        ["vote_id"],
        unique=False,
    )

    op.create_table(
        "window_change_requests",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by_member_id", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "OPEN",
                "APPROVED",
                "EXPIRED",
                name="window_request_status",
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            server_default=sa.text("'OPEN'"),
            nullable=False,
        ),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("message_id", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_member_id"],
            ["room_members.id"],
            name=op.f("fk_window_change_requests_requested_by_member_id_room_members"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["room_id"],
            ["rooms.id"],
            name=op.f("fk_window_change_requests_room_id_rooms"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_window_change_requests")),
    )
    op.create_index(
        "ix_window_change_requests_room_id_status",
        "window_change_requests",
        ["room_id", "status"],
        unique=False,
    )

    op.create_table(
        "window_change_agreements",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("member_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["member_id"],
            ["room_members.id"],
            name=op.f("fk_window_change_agreements_member_id_room_members"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["request_id"],
            ["window_change_requests.id"],
            name=op.f("fk_window_change_agreements_request_id_window_change_requests"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_window_change_agreements")),
        sa.UniqueConstraint(
            "request_id",
            "member_id",
            name=op.f("uq_window_change_agreements_request_id_member_id"),
        ),
    )
    op.create_index(
        op.f("ix_window_change_agreements_request_id"),
        "window_change_agreements",
        ["request_id"],
        unique=False,
    )

    # --- scheduled_jobs -------------------------------------------------------
    op.create_table(
        "scheduled_jobs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "job_type",
            sa.Enum(
                "EXPENSE_AUTO_CONFIRM",
                "EXPENSE_DEADLINE_REMINDER",
                "DISPUTE_REMINDER",
                "DEBT_REMINDER_24H",
                "DEBT_REMINDER_48H",
                "PAYMENT_CONFIRM_REMINDER",
                "WINDOW_VOTE_REMINDER",
                "WINDOW_VOTE_CLOSE",
                "WINDOW_REQUEST_EXPIRE",
                name="scheduled_job_type",
                native_enum=False,
                create_constraint=True,
                length=40,
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "PENDING",
                "RUNNING",
                "DONE",
                "CANCELLED",
                "FAILED",
                name="scheduled_job_status",
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            server_default=sa.text("'PENDING'"),
            nullable=False,
        ),
        sa.Column("room_id", sa.Uuid(), nullable=True),
        sa.Column("target_id", sa.Uuid(), nullable=False),
        sa.Column("run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("attempts >= 0", name=op.f("ck_scheduled_jobs_attempts_non_negative")),
        sa.ForeignKeyConstraint(
            ["room_id"],
            ["rooms.id"],
            name=op.f("fk_scheduled_jobs_room_id_rooms"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scheduled_jobs")),
    )
    op.create_index(op.f("ix_scheduled_jobs_room_id"), "scheduled_jobs", ["room_id"], unique=False)
    op.create_index(
        "ix_scheduled_jobs_status_run_at", "scheduled_jobs", ["status", "run_at"], unique=False
    )
    op.create_index(
        "ix_scheduled_jobs_job_type_target_id_status",
        "scheduled_jobs",
        ["job_type", "target_id", "status"],
        unique=False,
    )

    # --- operator_accounts & audit logs ---------------------------------------
    op.create_table(
        "operator_accounts",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("password_hash", sa.String(length=256), nullable=False),
        sa.Column("totp_secret", sa.String(length=64), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operator_accounts")),
        sa.UniqueConstraint("username", name=op.f("uq_operator_accounts_username")),
    )
    op.create_table(
        "operator_audit_logs",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("operator_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column(
            "details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["operator_id"],
            ["operator_accounts.id"],
            name=op.f("fk_operator_audit_logs_operator_id_operator_accounts"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operator_audit_logs")),
    )
    op.create_index(
        op.f("ix_operator_audit_logs_operator_id"),
        "operator_audit_logs",
        ["operator_id"],
        unique=False,
    )
    op.create_index(
        "ix_operator_audit_logs_created_at", "operator_audit_logs", ["created_at"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_operator_audit_logs_created_at", table_name="operator_audit_logs")
    op.drop_index(op.f("ix_operator_audit_logs_operator_id"), table_name="operator_audit_logs")
    op.drop_table("operator_audit_logs")
    op.drop_table("operator_accounts")

    op.drop_index("ix_scheduled_jobs_job_type_target_id_status", table_name="scheduled_jobs")
    op.drop_index("ix_scheduled_jobs_status_run_at", table_name="scheduled_jobs")
    op.drop_index(op.f("ix_scheduled_jobs_room_id"), table_name="scheduled_jobs")
    op.drop_table("scheduled_jobs")

    op.drop_index(
        op.f("ix_window_change_agreements_request_id"), table_name="window_change_agreements"
    )
    op.drop_table("window_change_agreements")
    op.drop_index("ix_window_change_requests_room_id_status", table_name="window_change_requests")
    op.drop_table("window_change_requests")
    op.drop_index(op.f("ix_window_vote_ballots_vote_id"), table_name="window_vote_ballots")
    op.drop_table("window_vote_ballots")
    op.drop_index(op.f("ix_window_vote_proposals_vote_id"), table_name="window_vote_proposals")
    op.drop_table("window_vote_proposals")
    op.drop_index("ix_window_votes_room_id_status", table_name="window_votes")
    op.drop_table("window_votes")

    op.drop_table("room_utility_settings")

    op.drop_constraint(
        op.f("fk_payments_cancelled_by_member_id_room_members"), "payments", type_="foreignkey"
    )
    op.drop_column("payments", "reminder_sent_at")
    op.drop_column("payments", "cancelled_by_member_id")
    op.drop_column("payments", "cancelled_at")
    op.drop_column("payments", "dispute_note")
    op.drop_column("payments", "transaction_ref")
    op.drop_column("payments", "reference_code")
    op.execute("UPDATE payments SET status = 'PAID' WHERE status = 'UNDER_REVIEW'")
    op.execute("UPDATE payments SET status = 'PENDING' WHERE status = 'CANCELLED'")
    _payment_statuses(False)

    op.drop_index("uq_expenses_utility_billing_period", table_name="expenses")
    op.drop_column("expenses", "draft_message_id")
    op.drop_column("expenses", "auto_confirm_disabled")
    op.drop_column("expenses", "meter_unit_price")
    op.drop_column("expenses", "meter_curr_reading")
    op.drop_column("expenses", "meter_prev_reading")
    op.drop_column("expenses", "billing_period")
    op.drop_column("expenses", "utility_type")

    op.drop_index("uq_room_members_one_room_rep", table_name="room_members")
    op.create_index(
        "uq_room_members_one_room_rep",
        "room_members",
        ["room_id"],
        unique=True,
        postgresql_where=sa.text("role = 'ROOM_REP'"),
    )
    op.drop_constraint(
        op.f("ck_room_members_debt_reminder_stage_valid"), "room_members", type_="check"
    )
    op.drop_column("room_members", "debt_reminder_stage")
    op.drop_column("room_members", "debt_since")
    op.drop_column("room_members", "left_at")
    op.drop_column("room_members", "status")

    op.drop_constraint(op.f("ck_rooms_ocr_error_count_non_negative"), "rooms", type_="check")
    op.drop_column("rooms", "ocr_error_window_start")
    op.drop_column("rooms", "ocr_error_count_window")
    op.drop_column("rooms", "scans_reset_at")
    op.add_column(
        "rooms",
        sa.Column(
            "review_default_action",
            sa.Enum(
                "CONFIRM",
                "DECLINE",
                name="review_default_action",
                native_enum=False,
                create_constraint=True,
                length=16,
            ),
            server_default=sa.text("'CONFIRM'"),
            nullable=False,
        ),
    )
