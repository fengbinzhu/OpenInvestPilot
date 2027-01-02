"""Generation starts from a bundled public template, without a strategy FK."""

import sqlalchemy as sa
from alembic import op

revision = "43b1f209ce62"
down_revision = "386c926db320"
branch_labels = None
depends_on = None
CHECK = "version_required_for_execution"


def upgrade():
    with op.batch_alter_table("jobs") as batch:
        batch.alter_column("version_id", existing_type=sa.String(64), nullable=True)
        batch.create_check_constraint(
            CHECK, "kind = 'generate' OR version_id IS NOT NULL"
        )


def downgrade():
    # Older releases require a source. Use the output where it still exists.
    # Refuse to discard or silently reassign incomplete jobs during a rollback.
    db = op.get_bind()
    jobs = sa.table(
        "jobs",
        sa.column("id"),
        sa.column("version_id"),
        sa.column("snapshot", sa.JSON()),
    )
    versions = sa.table("strategy_versions", sa.column("id"))
    pending = db.execute(
        sa.select(jobs.c.id, jobs.c.snapshot).where(jobs.c.version_id.is_(None))
    ).all()
    for key, snapshot in pending:
        ref = (snapshot or {}).get("version_id")
        if not ref or not db.scalar(
            sa.select(versions.c.id).where(versions.c.id == ref)
        ):
            raise RuntimeError(
                "Archive generation jobs without an output before downgrading"
            )
        db.execute(jobs.update().where(jobs.c.id == key).values(version_id=ref))
    with op.batch_alter_table("jobs") as batch:
        batch.drop_constraint(CHECK, type_="check")
        batch.alter_column("version_id", existing_type=sa.String(64), nullable=False)
