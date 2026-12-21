"""Add descriptions and finalization dates without changing strategy fingerprints."""

from datetime import date

import sqlalchemy as sa
from alembic import op

revision = "6cc32fbe2bf1"
down_revision = "23365b6f56d9"

columns = {
    "oos_start": sa.Date(),
    "tags": sa.JSON(),
    "summary": sa.Text(),
    "how_it_works": sa.Text(),
    "highlights": sa.Text(),
    "rebalance_frequency": sa.String(64),
    "rebalance_threshold": sa.Float(),
}

# Freeze the original public profiles here so upgrades never depend on future seed files.
examples = {
    "trend": {
        "oos_start": "2026-12-20",
        "tags": ["Trend", "Timing"],
        "summary": "Follow the trend of a single stock and hold cash when the trend weakens.",
        "how_it_works": "At each close, compare the stock price with its recent average. Hold one lot above the average and exit otherwise.",
        "highlights": "Cash can reduce exposure in a decline, but the rule may miss a rebound and frequent trades add costs.",
        "rebalance_frequency": "daily",
        "rebalance_threshold": 0,
    },
    "rotation": {
        "oos_start": "2026-12-20",
        "tags": ["Momentum", "Rotation"],
        "summary": "Rotate among three stocks based on their latest daily returns.",
        "how_it_works": "On each CSI 300 review date, rank stocks by their one-day return. Hold one lot of each of the top count stocks.",
        "highlights": "The holdings can change as leaders change. Concentration and turnover can increase risk relative to the index.",
        "rebalance_frequency": "hs300",
        "rebalance_threshold": 0,
    },
}


def upgrade():
    for name, kind in columns.items():
        op.add_column("strategy_versions", sa.Column(name, kind, nullable=True))
    versions = sa.table(
        "strategy_versions",
        sa.column("id"),
        sa.column("strategy_id"),
        sa.column("source_id"),
        *[sa.column(k, v) for k, v in columns.items()],
    )
    db = op.get_bind()
    rows = db.execute(
        sa.select(versions.c.id, versions.c.strategy_id, versions.c.source_id)
    ).all()
    parents = {row.id: row.source_id for row in rows}
    projects = {row.id: row.strategy_id for row in rows}
    for row in rows:
        root = row.id
        seen = set()
        while parents.get(root) and root not in seen:
            seen.add(root)
            root = parents[root]
        profile = examples.get(projects.get(root))
        if profile:
            fields = {**profile, "oos_start": date.fromisoformat(profile["oos_start"])}
            db.execute(
                versions.update().where(versions.c.id == row.id).values(**fields)
            )


def downgrade():
    for name in reversed(columns):
        op.drop_column("strategy_versions", name)
