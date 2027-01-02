"""The MySQL foreign keys must retain their supporting indexes until DROP TABLE."""

import io
import runpy

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from oip.config import ROOT


@pytest.mark.parametrize(
    ("revision", "table"),
    [("21ac19ab4567", "paper_accounts"), ("9a43ff203ab4", "comments")],
)
def test_mysql_drops_foreign_key_indexes_with_the_table(revision, table):
    migration = next((ROOT / "backend/migrations/versions").glob(f"{revision}_*.py"))
    sql = io.StringIO()
    context = MigrationContext.configure(
        dialect_name="mysql", opts={"as_sql": True, "output_buffer": sql}
    )
    with Operations.context(context):
        runpy.run_path(str(migration))["downgrade"]()
    assert f"DROP TABLE {table}" in sql.getvalue()
    assert f"DROP INDEX ix_{table}_" not in sql.getvalue()
