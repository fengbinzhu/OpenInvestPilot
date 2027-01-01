"""Pin a session to the role that was in force at sign-in."""

import sqlalchemy as sa
from alembic import op

revision = "9a41d13ffba0"
down_revision = "d05d9e67acb4"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "sessions",
        sa.Column("admin_at_login", sa.Boolean(), nullable=False, server_default="0"),
    )
    op.execute(
        "UPDATE sessions SET admin_at_login=1 WHERE user_id IN (SELECT id FROM users WHERE is_admin=1)"
    )


def downgrade():
    op.drop_column("sessions", "admin_at_login")
