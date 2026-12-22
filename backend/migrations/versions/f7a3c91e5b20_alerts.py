"""Notices on the site and a switch per user."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "f7a3c91e5b20"
down_revision = "e58c20d7f1b4"


def upgrade():
    op.add_column(
        "users",
        sa.Column("alerts", sa.Boolean(), server_default="1", nullable=False),
    )
    op.create_table(
        "alerts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("strategy_id", sa.String(length=64), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("seen", sa.Boolean(), server_default="0", nullable=False),
        sa.Column(
            "created",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["owner"], ["users.id"]),
        sa.ForeignKeyConstraint(["strategy_id"], ["strategies.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner", "key", name="one_alert"),
    )
    op.create_index(op.f("ix_alerts_owner"), "alerts", ["owner"], unique=False)


def downgrade():
    op.drop_table("alerts")
    op.drop_column("users", "alerts")
