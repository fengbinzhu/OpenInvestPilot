"""Verified addresses, verification codes, shared limits and daily mail."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "042aa81b65c9"
down_revision = "e71c3b5269af"

stamp = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")


def upgrade():
    op.add_column("users", sa.Column("email", sa.String(254)))
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.add_column("users", sa.Column("email_verified", stamp))
    op.add_column("users", sa.Column("mail_language", sa.String(2)))
    op.add_column("users", sa.Column("mail_subscription", sa.String(64)))

    op.create_table(
        "mail_codes",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("purpose", sa.String(64), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("users.id")),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("errors", sa.Integer(), nullable=False),
        sa.Column("expires", stamp, nullable=False),
        sa.Column("created", stamp, nullable=False),
    )
    for key in ("email", "user_id", "source", "created"):
        op.create_index("ix_mail_codes_" + key, "mail_codes", [key])

    op.create_table(
        "mail_quota",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("used", sa.Integer(), nullable=False),
    )
    op.create_table(
        "turnstile_tokens",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("expires", stamp, nullable=False),
    )
    op.create_index("ix_turnstile_tokens_expires", "turnstile_tokens", ["expires"])
    op.create_table(
        "rebalance_mail",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("owner", sa.String(64), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("due", stamp),
        sa.Column("lease", sa.String(64)),
        sa.Column("status", sa.String(64), nullable=False),
        sa.UniqueConstraint("owner", "day", name="one_mail_per_day"),
    )
    op.create_index("ix_rebalance_mail_due", "rebalance_mail", ["due"])


def downgrade():
    for table in ("rebalance_mail", "turnstile_tokens", "mail_quota", "mail_codes"):
        op.drop_table(table)
    op.drop_index("ix_users_email", table_name="users")
    for key in ("mail_subscription", "mail_language", "email_verified", "email"):
        op.drop_column("users", key)
