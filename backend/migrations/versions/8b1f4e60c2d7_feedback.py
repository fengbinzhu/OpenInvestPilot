"""Store user feedback."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "8b1f4e60c2d7"
down_revision = "5d4ce82d10a1"


def upgrade():
    op.create_table(
        "feedback",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column(
            "created",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["owner"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_feedback_owner"), "feedback", ["owner"], unique=False)


def downgrade():
    op.drop_table("feedback")
