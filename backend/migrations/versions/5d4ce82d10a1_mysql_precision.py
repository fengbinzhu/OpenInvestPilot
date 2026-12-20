"""Preserve SQLite metadata precision on MySQL."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "5d4ce82d10a1"
down_revision = "9a43ff203ab4"


def change(reverse=False):
    if op.get_bind().dialect.name != "mysql":
        return

    def alter(table, field, old, new, nullable=False):
        if reverse:
            old, new = new, old
        op.alter_column(
            table, field, existing_type=old, type_=new, existing_nullable=nullable
        )

    for table, columns in {
        "sessions": ["expires"],
        "jobs": ["created", "started", "finished", "deadline"],
        "daily_logs": ["created"],
        "comments": ["created"],
    }.items():
        for field in columns:
            alter(
                table,
                field,
                sa.DateTime(),
                mysql.DATETIME(fsp=6),
                field in {"started", "finished", "deadline"},
            )
    alter("daily_logs", "seconds", sa.Float(), sa.Double())
    alter("strategy_versions", "rebalance_threshold", sa.Float(), sa.Double(), True)
    alter("backtest_results", "metrics", sa.JSON(), mysql.LONGTEXT())


def upgrade():
    change()


def downgrade():
    change(True)
