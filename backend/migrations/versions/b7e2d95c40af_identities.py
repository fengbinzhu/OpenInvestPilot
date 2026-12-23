"""Sign-in providers, and the template mark only on code that still is the template."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "b7e2d95c40af"
down_revision = "a4d06b8e13f7"
OLD = "占位生成器，非 AI 结果"
NEW = "由内置模板生成"


def upgrade():
    op.create_table(
        "identities",
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("user_id", sa.String(length=64), nullable=False),
        sa.Column(
            "created",
            sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("provider", "subject"),
        sa.UniqueConstraint("user_id", "provider", name="one_login_per_provider"),
    )
    # Edited copies used to inherit the mark.
    db = op.get_bind()
    v = sa.table(
        "strategy_versions",
        *(sa.column(c) for c in ("id", "source_id", "digest", "summary")),
        sa.column("placeholder", sa.Boolean),
    )
    rows = {r.id: r for r in db.execute(sa.select(v).where(v.c.placeholder))}

    def untouched(row):
        while parent := rows.get(row.source_id):
            if parent.digest != row.digest:
                return False
            row = parent
        return True

    for row in rows.values():
        keep = untouched(row)
        values = {"placeholder": keep}
        if row.summary == OLD:
            values["summary"] = NEW if keep else None
        db.execute(v.update().where(v.c.id == row.id).values(values))


def downgrade():
    op.drop_table("identities")
