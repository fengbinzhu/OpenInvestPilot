"""Count AI chat requests per user. Messages and answers are not stored."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "e58c20d7f1b4"
down_revision = "d41b7e92c6a3"


def upgrade():
    op.create_table(
        "ai_calls",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=64), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column(
            "created",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["owner"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_ai_calls_owner"), "ai_calls", ["owner"], unique=False)


def downgrade():
    op.drop_table("ai_calls")
