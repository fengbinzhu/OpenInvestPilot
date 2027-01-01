"""Look up expired reservations without walking the complete call history."""

from alembic import op

revision = "c7392d14b610"
down_revision = "aa0102dae157"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index(
        "ix_platform_status_created", "ai_platform_uses", ["status", "created"]
    )


def downgrade():
    op.drop_index("ix_platform_status_created", table_name="ai_platform_uses")
