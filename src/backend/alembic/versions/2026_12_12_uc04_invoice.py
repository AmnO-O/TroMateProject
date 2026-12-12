"""UC04 landlord invoice breakdown and reusable room tariffs."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "uc04invoice"
down_revision = "uc05soloshare"


def upgrade():
    op.add_column("rooms", sa.Column("electricity_price", sa.BigInteger()))
    op.add_column("rooms", sa.Column("water_price", sa.BigInteger()))
    op.add_column("expenses", sa.Column("invoice_period", sa.Text()))
    op.add_column("expenses", sa.Column("invoice_details", JSONB()))
    op.create_index(
        "uq_live_invoice_period",
        "expenses",
        ["room_id", "invoice_period"],
        unique=True,
        postgresql_where=sa.text("invoice_period IS NOT NULL AND status <> 'CANCELLED'"),
    )


def downgrade():
    op.drop_index("uq_live_invoice_period", table_name="expenses")
    op.drop_column("expenses", "invoice_details")
    op.drop_column("expenses", "invoice_period")
    op.drop_column("rooms", "water_price")
    op.drop_column("rooms", "electricity_price")
