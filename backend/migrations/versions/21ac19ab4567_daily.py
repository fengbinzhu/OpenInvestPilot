"""Add daily closes follows paper accounts and profiles"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import LONGTEXT

revision = "21ac19ab4567"
down_revision = "c5d9a112ea01"


def upgrade():
    op.create_table(
        "daily_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("step", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=64), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("error", sa.String(length=512), nullable=True),
        sa.Column("created", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_daily_logs_day"), "daily_logs", ["day"], unique=False)
    op.create_table(
        "daily_state",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("asof", sa.Date(), nullable=True),
        sa.Column("pending", sa.Date(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "follows",
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column("strategy_id", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["strategy_id"],
            ["strategies.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
        ),
        sa.PrimaryKeyConstraint("user_id", "strategy_id"),
    )
    op.create_table(
        "portfolio_closes",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("version_id", sa.String(length=64), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("series_ref", sa.String(length=300), nullable=False),
        sa.Column("cash", sa.Double(), nullable=False),
        sa.Column(
            "metrics", sa.JSON().with_variant(LONGTEXT(), "mysql"), nullable=False
        ),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column(
            "signal", sa.JSON().with_variant(LONGTEXT(), "mysql"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["strategy_versions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "paper_accounts",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("version_id", sa.String(length=64), nullable=False),
        sa.Column("start", sa.Date(), nullable=False),
        sa.Column("initial_cash", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("close_id", sa.String(length=64), nullable=True),
        sa.Column("error", sa.String(length=512), nullable=True),
        sa.ForeignKeyConstraint(
            ["close_id"],
            ["portfolio_closes.id"],
        ),
        sa.ForeignKeyConstraint(
            ["owner"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["strategy_versions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_paper_accounts_owner"), "paper_accounts", ["owner"], unique=False
    )
    op.create_table(
        "shared_results",
        sa.Column("version_id", sa.String(length=64), nullable=False),
        sa.Column("close_id", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["close_id"],
            ["portfolio_closes.id"],
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["strategy_versions.id"],
        ),
        sa.PrimaryKeyConstraint("version_id"),
    )
    op.add_column(
        "strategy_versions",
        sa.Column("profile_draft", sa.Boolean(), server_default="0", nullable=False),
    )
    op.add_column(
        "users", sa.Column("is_admin", sa.Boolean(), server_default="0", nullable=False)
    )


def downgrade():
    op.drop_column("users", "is_admin")
    op.drop_column("strategy_versions", "profile_draft")
    op.drop_table("shared_results")
    op.drop_index(op.f("ix_paper_accounts_owner"), table_name="paper_accounts")
    op.drop_table("paper_accounts")
    op.drop_table("portfolio_closes")
    op.drop_table("follows")
    op.drop_table("daily_state")
    op.drop_index(op.f("ix_daily_logs_day"), table_name="daily_logs")
    op.drop_table("daily_logs")
