"""Keep sold wallet receipts and retry post-commit file cleanup."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "e71c3b5269af"
down_revision = "d6a3c017be92"


def upgrade():
    op.create_table(
        "sold_investments",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("owner", sa.String(64), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("start", sa.Date(), nullable=False),
        sa.Column("closed", sa.Date(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("proceeds", sa.BigInteger(), nullable=False),
        sa.Column("detail", sa.JSON().with_variant(mysql.LONGTEXT(), "mysql")),
    )
    op.create_index("ix_sold_investments_owner", "sold_investments", ["owner"])
    op.create_table(
        "pending_removals", sa.Column("path", sa.String(300), primary_key=True)
    )


def downgrade():
    op.drop_table("pending_removals")
    op.drop_table("sold_investments")
