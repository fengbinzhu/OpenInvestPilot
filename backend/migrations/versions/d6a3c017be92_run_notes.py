"""Private annotations on a user's individual backtests."""

import sqlalchemy as sa
from alembic import op

revision = "d6a3c017be92"
down_revision = "c3f1a7d86e24"


def upgrade():
    op.add_column(
        "jobs", sa.Column("favorite", sa.Boolean(), nullable=False, server_default="0")
    )
    op.add_column("jobs", sa.Column("memo", sa.String(200)))


def downgrade():
    op.drop_column("jobs", "memo")
    op.drop_column("jobs", "favorite")
