"""Store images, video and audio attached to forum posts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "c2f8045b7e16"
down_revision = "3e7a91d5f4b8"


def upgrade():
    op.create_table(
        "media",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("post_id", sa.String(length=64), nullable=True),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column("mime", sa.String(length=64), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("meta", sa.JSON(), nullable=False),
        sa.Column(
            "created",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["owner"], ["users.id"]),
        sa.ForeignKeyConstraint(["post_id"], ["posts.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for name in ("owner", "post_id"):
        op.create_index(op.f(f"ix_media_{name}"), "media", [name], unique=False)


def downgrade():
    op.drop_table("media")
