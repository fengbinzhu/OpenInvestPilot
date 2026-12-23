"""Private strategies can be deleted and restored."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "c3f1a7d86e24"
down_revision = "b7e2d95c40af"


def upgrade():
    kind = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")
    op.add_column("strategies", sa.Column("deleted", kind, nullable=True))


def downgrade():
    op.drop_column("strategies", "deleted")
