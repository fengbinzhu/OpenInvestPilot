"""Add nicknames, forum posts, likes and strategy mentions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "3e7a91d5f4b8"
down_revision = "8b1f4e60c2d7"


def upgrade():
    op.add_column("users", sa.Column("nickname", sa.String(length=64), nullable=True))
    op.create_table(
        "posts",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("parent_id", sa.String(length=64), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column(
            "created",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["owner"], ["users.id"]),
        sa.ForeignKeyConstraint(["parent_id"], ["posts.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for name in ("owner", "parent_id", "created"):
        op.create_index(op.f(f"ix_posts_{name}"), "posts", [name], unique=False)
    op.create_table(
        "post_likes",
        sa.Column("post_id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["post_id"], ["posts.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("post_id", "user_id"),
    )
    op.create_table(
        "post_mentions",
        sa.Column("post_id", sa.String(length=64), nullable=False),
        sa.Column("strategy_id", sa.String(length=64), nullable=False),
        sa.Column("label", sa.String(length=128), nullable=False),
        sa.ForeignKeyConstraint(["post_id"], ["posts.id"]),
        sa.ForeignKeyConstraint(["strategy_id"], ["strategies.id"]),
        sa.PrimaryKeyConstraint("post_id", "strategy_id"),
    )
    op.create_index(
        op.f("ix_post_mentions_strategy_id"),
        "post_mentions",
        ["strategy_id"],
        unique=False,
    )


def downgrade():
    op.drop_table("post_mentions")
    op.drop_table("post_likes")
    op.drop_table("posts")
    op.drop_column("users", "nickname")
