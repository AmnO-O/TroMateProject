"""Add partial unique indexes for open votes/change requests and DISPUTED utility bills (C10, C11).

Revision ID: 20261218pr37idx
Revises: 20261214core
Create Date: 2026-12-18 17:45:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "20261218pr37idx"
down_revision: str | None = "20261214core"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_index(
        "uq_window_votes_open_room",
        "window_votes",
        ["room_id"],
        unique=True,
        postgresql_where=sa.text("status = 'OPEN'"),
    )
    op.create_index(
        "uq_window_change_requests_open_room",
        "window_change_requests",
        ["room_id"],
        unique=True,
        postgresql_where=sa.text("status = 'OPEN'"),
    )
    op.drop_index("uq_expenses_utility_billing_period", table_name="expenses")
    op.create_index(
        "uq_expenses_utility_billing_period",
        "expenses",
        ["room_id", "utility_type", "billing_period"],
        unique=True,
        postgresql_where=sa.text(
            "utility_type IN ('ELECTRICITY', 'WATER') AND billing_period IS NOT NULL "
            "AND status IN ('PENDING', 'CONFIRMED', 'DISPUTED')"
        ),
    )


def downgrade() -> None:
    op.drop_index("uq_expenses_utility_billing_period", table_name="expenses")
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
    op.drop_index("uq_window_change_requests_open_room", table_name="window_change_requests")
    op.drop_index("uq_window_votes_open_room", table_name="window_votes")
