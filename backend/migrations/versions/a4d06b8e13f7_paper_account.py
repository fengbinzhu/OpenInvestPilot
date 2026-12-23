"""One simulated securities account per user, funding every paper investment."""

import sqlalchemy as sa
from alembic import op

revision = "a4d06b8e13f7"
down_revision = "f7a3c91e5b20"


def upgrade():
    op.create_table(
        "wallets",
        sa.Column("owner", sa.String(length=64), nullable=False),
        sa.Column("initial", sa.BigInteger(), nullable=False),
        sa.Column("cash", sa.BigInteger(), nullable=False),
        sa.Column("rate", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.ForeignKeyConstraint(["owner"], ["users.id"]),
        sa.PrimaryKeyConstraint("owner"),
    )
    op.add_column("paper_accounts", sa.Column("amount", sa.BigInteger()))
    op.add_column("paper_accounts", sa.Column("proceeds", sa.BigInteger()))
    op.add_column("paper_accounts", sa.Column("closed", sa.Date()))


def downgrade():
    op.drop_column("paper_accounts", "closed")
    op.drop_column("paper_accounts", "proceeds")
    op.drop_column("paper_accounts", "amount")
    op.drop_table("wallets")
