"""Store investment scope independently of the execution callback."""

import sqlalchemy as sa
from alembic import op

revision = "bc0101f53e20"
down_revision = "43b1f209ce62"
branch_labels = None
depends_on = None

# Freeze the catalogue at migration time, including entries with no static pool.
OFFICIAL = {
    "chinext_1d": "cross_sectional",
    "chinext_5d": "cross_sectional",
    "csi1000_1d": "cross_sectional",
    "csi1000_5d": "cross_sectional",
    "csi300_1d": "cross_sectional",
    "csi300_5d": "cross_sectional",
    "csi_ai_1d": "cross_sectional",
    "csi_ai_5d": "cross_sectional",
    "csi_cons_1d": "cross_sectional",
    "csi_cons_5d": "cross_sectional",
    "csi_it_1d": "cross_sectional",
    "csi_it_5d": "cross_sectional",
    "csi_med_1d": "cross_sectional",
    "csi_med_5d": "cross_sectional",
    "csi_semi_1d": "cross_sectional",
    "csi_semi_5d": "cross_sectional",
    "standard_1d": "cross_sectional",
    "standard_5d": "cross_sectional",
    "allweather_permanent": "cross_sectional",
    "contrarian_mr_alloc": "cross_sectional",
    "core_satellite_vg": "cross_sectional",
    "equity_alpha_bond_defense": "cross_sectional",
    "global_dual_momentum": "cross_sectional",
    "global_slope_r2": "cross_sectional",
    "min_variance_macro": "cross_sectional",
    "risk_parity_allweather": "cross_sectional",
    "sector_vol_managed": "cross_sectional",
    "single_broad_timing_510500": "time_series",
}


def upgrade():
    op.add_column("strategy_versions", sa.Column("signal_type", sa.String(16)))
    versions = sa.table(
        "strategy_versions",
        sa.column("id"),
        sa.column("strategy_id"),
        sa.column("pool", sa.JSON()),
        sa.column("signal_type", sa.String(16)),
    )
    projects = sa.table(
        "strategies", sa.column("id"), sa.column("official", sa.Boolean())
    )
    db = op.get_bind()
    query = sa.select(
        versions.c.id, versions.c.strategy_id, versions.c.pool, projects.c.official
    ).join_from(versions, projects, projects.c.id == versions.c.strategy_id)
    updates = []
    for vid, sid, pool, official in db.execute(query):
        value = OFFICIAL.get(sid) if official else None
        if (
            not value
            and pool
            and isinstance(pool, list)
            and all(isinstance(s, str) and s for s in pool)
        ):
            value = "time_series" if len(set(pool)) == 1 else "cross_sectional"
        if value:
            updates.append({"record": vid, "signal": value})
    if updates:
        db.execute(
            versions.update()
            .where(versions.c.id == sa.bindparam("record"))
            .values(signal_type=sa.bindparam("signal")),
            updates,
        )


def downgrade():
    op.drop_column("strategy_versions", "signal_type")
