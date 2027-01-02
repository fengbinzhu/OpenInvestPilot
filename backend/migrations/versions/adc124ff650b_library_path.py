"""Record the discovered server folder for official strategy versions."""

import sqlalchemy as sa
from alembic import op

revision = "adc124ff650b"
down_revision = "ee041e12418b"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "strategy_versions",
        sa.Column("library_path", sa.String(1024), nullable=True),
    )


def downgrade():
    op.drop_column("strategy_versions", "library_path")
