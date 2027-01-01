"""Optional personal model connections, immutable charges and one-off balances."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision = "aa0102dae157"
down_revision = "adc124ff650b"
branch_labels = None
depends_on = None


def stamp(name="created", nullable=False):
    return sa.Column(
        name, sa.DateTime().with_variant(DATETIME(fsp=6), "mysql"), nullable=nullable
    )


def owner(*, primary=False, index=False):
    return sa.Column(
        "owner",
        sa.String(64),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=primary,
        index=index,
        nullable=False,
    )


def text(name, length=64, *, nullable=False):
    return sa.Column(name, sa.String(length), nullable=nullable)


def identifier():
    return sa.Column("id", sa.String(64), primary_key=True)


OWNED = (
    "model_accounts",
    "model_connections",
    "model_authorizations",
    "ai_platform_uses",
    "ai_credit_entries",
)


def upgrade():
    op.create_table(
        "model_accounts",
        owner(primary=True),
        text("provider", nullable=True),
        text("connection_id", nullable=True),
        text("model", 160, nullable=True),
        stamp("consented", True),
        sa.Column("tokens", sa.BigInteger()),
    )
    op.create_table(
        "model_connections",
        identifier(),
        owner(),
        text("provider"),
        text("endpoint", 512),
        sa.Column("sealed", sa.Text(), nullable=False),
        text("suffix", 4),
        sa.Column("models", sa.JSON(), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False),
        sa.Column("usable", sa.Boolean(), nullable=False),
        stamp(),
        sa.UniqueConstraint("owner", "provider", name="provider_per_account"),
    )
    op.create_table(
        "model_authorizations",
        owner(primary=True),
        sa.Column("state_hash", sa.String(64), nullable=False, unique=True),
        text("browser_hash"),
        text("session_hash"),
        sa.Column("verifier", sa.Text(), nullable=False),
        text("previous", nullable=True),
        stamp("expires"),
    )
    op.create_table(
        "ai_platform_days",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("used", sa.Integer(), nullable=False),
    )
    op.create_table(
        "ai_platform_uses",
        identifier(),
        owner(index=True),
        text("model", 160),
        text("purpose"),
        sa.Column("reserved", sa.BigInteger(), nullable=False),
        sa.Column("charged", sa.BigInteger()),
        sa.Column("input_tokens", sa.BigInteger()),
        sa.Column("output_tokens", sa.BigInteger()),
        sa.Column("estimated", sa.Boolean(), nullable=False),
        text("status"),
        stamp(),
    )
    op.create_table(
        "ai_credit_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        owner(index=True),
        text("actor", nullable=True),
        text("use_id", nullable=True),
        text("reason"),
        sa.Column("delta", sa.BigInteger(), nullable=False),
        sa.Column("balance", sa.BigInteger(), nullable=False),
        stamp(),
    )
    if op.get_bind().dialect.name == "sqlite":
        # Connections to pre-existing SQLite sites can have foreign_keys off.
        op.execute(
            "CREATE TRIGGER model_user_cleanup AFTER DELETE ON users BEGIN "
            + "".join(f"DELETE FROM {t} WHERE owner=OLD.id; " for t in OWNED)
            + "END"
        )


def downgrade():
    if op.get_bind().dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS model_user_cleanup")
    for name in reversed(OWNED):
        op.drop_table(name)
    op.drop_table("ai_platform_days")
