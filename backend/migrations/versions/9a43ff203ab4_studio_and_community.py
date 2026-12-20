"""studio and community"""

from alembic import op
import sqlalchemy as sa


revision = "9a43ff203ab4"
down_revision = "21ac19ab4567"


def upgrade():
    op.create_table(
        "comments",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("version_id", sa.String(length=64), nullable=False),
        sa.Column("parent_id", sa.String(length=64), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("created", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner"],
            ["users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["comments.id"],
        ),
        sa.ForeignKeyConstraint(
            ["version_id"],
            ["strategy_versions.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_comments_owner"), "comments", ["owner"], unique=False)
    op.create_index(
        op.f("ix_comments_version_id"), "comments", ["version_id"], unique=False
    )
    op.add_column(
        "paper_accounts",
        sa.Column("replay", sa.Boolean(), server_default="0", nullable=False),
    )
    op.add_column(
        "paper_accounts",
        sa.Column("frozen", sa.Boolean(), server_default="0", nullable=False),
    )
    op.add_column(
        "paper_accounts",
        sa.Column("pending_start", sa.Boolean(), server_default="0", nullable=False),
    )
    op.add_column(
        "strategies",
        sa.Column("hidden", sa.Boolean(), server_default="0", nullable=False),
    )
    op.add_column(
        "strategies",
        sa.Column("community", sa.Boolean(), server_default="0", nullable=False),
    )
    op.add_column(
        "strategies",
        sa.Column("withdrawn", sa.Boolean(), server_default="0", nullable=False),
    )
    op.add_column(
        "strategies",
        sa.Column("code_public", sa.Boolean(), server_default="0", nullable=False),
    )
    op.add_column(
        "strategy_versions",
        sa.Column("restricted", sa.Boolean(), server_default="0", nullable=False),
    )
    op.add_column(
        "strategy_versions",
        sa.Column("placeholder", sa.Boolean(), server_default="0", nullable=False),
    )
    op.add_column("strategy_versions", sa.Column("note", sa.Text(), nullable=True))
    op.add_column(
        "strategy_versions", sa.Column("standard_start", sa.Date(), nullable=True)
    )
    op.add_column(
        "strategy_versions", sa.Column("standard_end", sa.Date(), nullable=True)
    )

    op.execute(
        "UPDATE strategies SET hidden=1 WHERE official=1 AND id IN ('trend','rotation')"
    )
    # Historical copies were created before an author could grant code access.
    op.execute("UPDATE strategy_versions SET restricted=1 WHERE source_id IS NOT NULL")
    op.execute("UPDATE paper_accounts SET replay=1")


def downgrade():
    op.drop_column("strategy_versions", "standard_end")
    op.drop_column("strategy_versions", "standard_start")
    op.drop_column("strategy_versions", "note")
    op.drop_column("strategy_versions", "placeholder")
    op.drop_column("strategy_versions", "restricted")
    op.drop_column("strategies", "code_public")
    op.drop_column("strategies", "withdrawn")
    op.drop_column("strategies", "community")
    op.drop_column("strategies", "hidden")
    op.drop_column("paper_accounts", "pending_start")
    op.drop_column("paper_accounts", "frozen")
    op.drop_column("paper_accounts", "replay")
    op.drop_index(op.f("ix_comments_version_id"), table_name="comments")
    op.drop_index(op.f("ix_comments_owner"), table_name="comments")
    op.drop_table("comments")
