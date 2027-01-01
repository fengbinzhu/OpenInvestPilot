"""Explicit, version-scoped consent to release official strategy source."""

import sqlalchemy as sa
from alembic import op

revision = "ee041e12418b"
down_revision = "bc0101f53e20"
branch_labels = None
depends_on = None


def upgrade():
    # Existing project-level flags were never permission to release locked files.
    op.add_column(
        "strategy_versions",
        sa.Column("source_released", sa.Boolean(), nullable=False, server_default="0"),
    )


def downgrade():
    op.drop_column("strategy_versions", "source_released")
