"""Separate the daily digest count from the shared mail budget."""

import sqlalchemy as sa
from alembic import op

revision = "d05d9e67acb4"
down_revision = "75d8ba81af12"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "mail_quota",
        sa.Column("rebalance_used", sa.Integer(), nullable=False, server_default="0"),
    )
    # Historical attempts have no purpose field. Never overshoot on upgrade day.
    op.execute("UPDATE mail_quota SET rebalance_used=used")


def downgrade():
    op.drop_column("mail_quota", "rebalance_used")
