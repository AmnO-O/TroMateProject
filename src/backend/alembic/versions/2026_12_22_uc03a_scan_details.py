"""Keep the UC03a reading of a receipt photo next to its attachment."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "20261222uc03a"
down_revision = "uc04invoice"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("attachments", sa.Column("scan_details", JSONB()))


def downgrade() -> None:
    op.drop_column("attachments", "scan_details")
