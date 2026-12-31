"""Record immutable execution identity and distinguish legacy and locked sources."""

import sqlalchemy as sa
from alembic import op

revision = "386c926db320"
down_revision = "042aa81b65c9"
branch_labels = None
depends_on = None


def upgrade():
    # The server default labels every row installed before the engine migration.
    op.add_column(
        "strategy_versions",
        sa.Column("engine", sa.String(64), nullable=False, server_default="akquant"),
    )
    for name in ("market", "universe", "benchmark"):
        op.add_column("strategy_versions", sa.Column(name, sa.String(64)))
    op.add_column(
        "strategy_versions",
        sa.Column("locked", sa.Boolean(), nullable=False, server_default="0"),
    )


def downgrade():
    for name in ("locked", "benchmark", "universe", "market", "engine"):
        op.drop_column("strategy_versions", name)
