"""Preserve the rolling backtest budget independently of job history."""

from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.mysql import DATETIME

revision = "75d8ba81af12"
down_revision = "c7392d14b610"
branch_labels = None
depends_on = None


def upgrade():
    stamp = sa.DateTime().with_variant(DATETIME(fsp=6), "mysql")
    usage = op.create_table(
        "backtest_uses",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "owner",
            sa.String(64),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created", stamp, nullable=False),
        sa.Column("pending", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_backtest_owner_created", "backtest_uses", ["owner", "created"])
    op.create_index("ix_job_owner_started", "jobs", ["owner", "started"])
    # Completed generation requests have a separate automatic backtest row.
    job = sa.table(
        "jobs", *(sa.column(k) for k in ("id", "owner", "kind", "status", "created"))
    )
    j = job.c
    cutoff = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=24)
    active = j.status.in_(("queued", "running"))
    op.execute(
        usage.insert().from_select(
            ["id", "owner", "created", "pending"],
            sa.select(j.id, j.owner, j.created, (j.kind != "backtest") & active).where(
                j.created > cutoff,
                (j.kind != "generate") | active | (j.status != "succeeded"),
            ),
        )
    )


def downgrade():
    op.drop_index("ix_job_owner_started", table_name="jobs")
    op.drop_table("backtest_uses")
