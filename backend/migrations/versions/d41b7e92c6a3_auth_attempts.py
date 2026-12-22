"""Share the login and registration limit between API processes."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "d41b7e92c6a3"
down_revision = "c2f8045b7e16"


def upgrade():
    op.create_table(
        "auth_attempts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column(
            "created",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    for name in ("key", "created"):
        op.create_index(
            op.f(f"ix_auth_attempts_{name}"), "auth_attempts", [name], unique=False
        )


def downgrade():
    op.drop_table("auth_attempts")
