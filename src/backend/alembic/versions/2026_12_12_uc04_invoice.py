"""UC04 landlord invoice breakdown."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "uc04invoice"
down_revision = "20261218pr37idx"


def upgrade():
    op.add_column("expenses", sa.Column("invoice_details", JSONB()))
    op.create_index(
        "uq_live_invoice_period",
        "expenses",
        ["room_id", "billing_period"],
        unique=True,
        postgresql_where=sa.text("invoice_details IS NOT NULL AND status <> 'CANCELLED'"),
    )


def downgrade():
    op.drop_index("uq_live_invoice_period", table_name="expenses")
    op.drop_column("expenses", "invoice_details")
