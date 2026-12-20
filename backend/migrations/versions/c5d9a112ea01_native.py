"""Separate device sessions and identify current native strategy revisions."""

import sqlalchemy as sa
from alembic import op

revision = "c5d9a112ea01"
down_revision = "6cc32fbe2bf1"


def upgrade():
    sessions = op.create_table(
        "sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("expires", sa.DateTime(), nullable=False),
    )
    users = sa.table(
        "users", sa.column("id"), sa.column("session_hash"), sa.column("expires")
    )
    op.execute(
        sessions.insert().from_select(
            ["token_hash", "user_id", "expires"],
            sa.select(users.c.session_hash, users.c.id, users.c.expires).where(
                users.c.session_hash.is_not(None), users.c.expires.is_not(None)
            ),
        )
    )
    with op.batch_alter_table("users") as batch:
        batch.drop_column("session_hash")
        batch.drop_column("expires")
    op.add_column(
        "strategy_versions",
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "strategy_versions", sa.Column("edit_regions", sa.JSON(), nullable=True)
    )
    op.add_column("strategy_versions", sa.Column("kind", sa.String(64), nullable=True))


def downgrade():
    for column in ("kind", "edit_regions", "revision"):
        op.drop_column("strategy_versions", column)
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("session_hash", sa.String(64)))
        batch.add_column(sa.Column("expires", sa.DateTime()))
        batch.create_unique_constraint("uq_users_session_hash", ["session_hash"])
    op.drop_table("sessions")
