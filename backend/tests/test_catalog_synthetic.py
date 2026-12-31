"""The catalogue importer works on disposable sources, never editing the originals."""

from oip.catalog import CATALOG
from oip.db import Project, Session, Version
from oip.library import inspect_library, seed_library
from sqlalchemy import func, select

EXAMPLE = """from aqtrader import Strategy

class Fixture(Strategy):
    def on_rebalance(self, dt):
        pass
"""


async def test_idempotent_refresh_and_legacy_history(tmp_path, monkeypatch):
    root = tmp_path / "dummy"
    monkeypatch.setenv("OIP_LIBRARY_ROOT", str(root))
    monkeypatch.setenv("OIP_STRATEGY_DIR", str(tmp_path / "installed"))
    files = []
    for name, entry in CATALOG.items():
        path = root / entry.market / "strategy/library" / name / "strategy.py"
        path.parent.mkdir(parents=True)
        path.write_text(EXAMPLE)
        files.append(path)
    assert len(CATALOG) == len(inspect_library()) == 28
    assert not (tmp_path / "installed").exists()
    async with Session.begin() as db:
        old = await db.scalar(select(Version).where(Version.strategy_id == "trend"))
        old.engine = "akquant"
        old_id = old.id
    assert await seed_library() == await seed_library() == 28
    async with Session() as db:
        items = list(
            await db.scalars(
                select(Project).where(Project.official, ~Project.withdrawn)
            )
        )
        assert len(items) == 28
        assert all(not p.code_public and not p.hidden for p in items)
        versions = list(await db.scalars(select(Version).where(Version.locked)))
        assert len(versions) == 28
        assert all(
            v.oos_start is None and v.profile_draft and v.restricted for v in versions
        )
        assert all(v.standard_start.isoformat() == "2021-01-01" for v in versions)
        assert sum(v.market == "AShare" for v in versions) == 18
        assert sum(v.market == "AShareETF" for v in versions) == 10
        assert all(
            v.summary and v.tags and not v.params and not v.limits for v in versions
        )
        assert (await db.get(Project, "trend")).withdrawn
        assert (await db.get(Version, old_id)).engine == "akquant"
    assert all(path.read_text() == EXAMPLE for path in files)
    files[0].write_text(EXAMPLE + "# Revised\n")
    assert await seed_library() == 28
    async with Session() as db:
        assert (
            await db.scalar(
                select(func.count()).select_from(Version).where(Version.locked)
            )
            == 29
        )
        revised = await db.scalar(
            select(Version).where(Version.locked, Version.revision == 2)
        )
        assert revised.strategy_id == files[0].parent.name
        assert (
            tmp_path / "installed" / revised.strategy_id / "v1/strategy.py"
        ).read_text() == EXAMPLE
        assert (
            tmp_path / "installed" / revised.code_ref / "strategy.py"
        ).read_text() == files[0].read_text()


def test_labels():
    assert len({entry.name for entry in CATALOG.values()}) == 28
    assert len({entry.english for entry in CATALOG.values()}) == 28
    for item in CATALOG.values():
        assert item.localized(item.name, item.summary)["name"] == item.english
        assert item.localized("Custom", "Text")["summary"] == "Text"
        assert len(item.tags) == 2
