"""The catalogue importer works on disposable sources, never editing the originals."""

from dataclasses import replace
from datetime import date

from oip.api.handlers import strategies
from oip.catalog import CATALOG, FEATURED
from oip.db import Project, Session, Version
from oip.library import inspect_library, refresh_boundaries, seed_library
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
    changed = "sector_vol_managed"
    edited = "global_slope_r2"
    with monkeypatch.context() as old:
        old.setitem(
            CATALOG,
            changed,
            replace(CATALOG[changed], summary="Old text", category="Old tag"),
        )
        assert await seed_library() == 28
    async with Session.begin() as db:
        entry = await db.scalar(select(Version).where(Version.strategy_id == edited))
        entry.summary = "Custom text"
        entry.tags = ["Custom tag"]
    assert await refresh_boundaries() == 0
    async with Session() as db:
        current = await db.scalar(select(Version).where(Version.strategy_id == changed))
        custom = await db.scalar(select(Version).where(Version.strategy_id == edited))
        assert current.summary == CATALOG[changed].summary
        assert custom.summary == "Custom text"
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
        assert {v.strategy_id for v in versions if v.signal_type == "time_series"} == {
            "single_broad_timing_510500"
        }
        assert sum(v.signal_type == "cross_sectional" for v in versions) == 27
        assert all(v.kind == "cross" and not v.pool for v in versions)
        by_id = {v.strategy_id: v for v in versions}
        assert all(by_id[f.parent.name].library_path == str(f.parent) for f in files)
        assert by_id[changed].summary == CATALOG[changed].summary
        assert by_id[changed].tags == CATALOG[changed].tags
        assert by_id[edited].summary == "Custom text"
        assert by_id[edited].tags == ["Custom tag"]
        assert all(
            v.oos_start == date(2026, 1, 1) and v.profile_draft and v.restricted
            for v in versions
        )
        assert all(v.standard_start.isoformat() == "2021-01-01" for v in versions)
        assert sum(v.market == "AShare" for v in versions) == 18
        assert sum(v.market == "AShareETF" for v in versions) == 10
        assert all(
            v.summary and v.tags and not v.params and not v.limits for v in versions
        )
        assert (await db.get(Project, "trend")).withdrawn
        assert (await db.get(Version, old_id)).engine == "akquant"
    async with Session.begin() as db:
        legacy = await db.get(Version, old_id)
        legacy.oos_start = date(2023, 10, 1)
        for v in await db.scalars(select(Version).where(Version.locked)):
            v.oos_start = None
            v.library_path = None
    assert await refresh_boundaries() == 0  # No closes published yet.
    async with Session() as db:
        assert (await db.get(Version, old_id)).oos_start == date(2023, 10, 1)
        assert all(
            v.oos_start == date(2026, 1, 1)
            and v.library_path
            == str(root / v.market / "strategy/library" / v.strategy_id)
            for v in await db.scalars(select(Version).where(Version.locked))
        )
    visible = await strategies()
    assert all(v["signal_type"] == CATALOG[v["id"]].signal_type for v in visible)
    featured = sorted(
        [v for v in visible if v["featured_rank"]], key=lambda v: v["featured_rank"]
    )
    assert [v["id"] for v in featured] == list(FEATURED)
    assert [v["featured_rank"] for v in featured] == list(range(1, 7))
    assert all(
        v["category"] == CATALOG[v["id"]].category
        and v["en"]["category"] == CATALOG[v["id"]].category_en
        for v in visible
    )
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
        assert not any(
            term in item.summary
            for term in ("每日收盘", "每个交易日收盘后重新选股", "每月末", "每周末")
        )
        assert not any(
            term in item.translation
            for term in ("at month-end", "after each trading day", "at each week-end")
        )


def test_categories_and_bilingual_descriptions():
    for key, item in CATALOG.items():
        if item.market == "AShare":
            expected = ("多因子选股", "Multi-factor stock selection")
        elif key == "single_broad_timing_510500":
            expected = ("择时", "Market timing")
        elif key in {"global_dual_momentum", "global_slope_r2", "sector_vol_managed"}:
            expected = ("轮动", "Rotation")
        else:
            expected = ("资产配置", "Asset allocation")
        en = item.localized(item.name, item.summary)
        assert (
            (item.category, en["category"]) == expected == (item.tags[1], en["tags"][1])
        )
    sector = CATALOG["sector_vol_managed"]
    assert all(word in sector.summary for word in ("拥挤", "承接", "国债 ETF"))
    assert "相对强势" not in sector.summary
    assert (
        "government bond ETF" in sector.translation and "crowded" in sector.translation
    )
    timing = CATALOG["single_broad_timing_510500"]
    assert all(
        word in timing.summary
        for word in ("全市场股票 ETF", "资金流向", "广度", "现金")
    )
    assert all(
        word in timing.translation for word in ("money flows", "equity ETFs", "cash")
    )
    assert all("%" not in v.summary + v.translation for v in (sector, timing))


def test_fixed_featured_mix():
    assert len(FEATURED) == 6
    assert len({k.removesuffix("_1d").removesuffix("_5d") for k in FEATURED}) == 6
    assert sum(CATALOG[k].market == "AShare" for k in FEATURED) <= 2
    assert {CATALOG[k].category for k in FEATURED} == {
        "多因子选股",
        "资产配置",
        "轮动",
        "择时",
    }


def test_scope_uses_definition_only():
    from oip.engine.identity import signal_type

    assert signal_type([]) is None
    assert signal_type(["sh.510500"]) == "time_series"
    assert signal_type(["sh.510500", "sh.510300"]) == "cross_sectional"


async def test_library_folder_requires_current_admin_role(tmp_path, monkeypatch):
    from oip.db import User
    from sqlalchemy import update
    from test_api import client, register, relogin

    root = tmp_path / "fixture-server"
    monkeypatch.setenv("OIP_GUEST_ENABLED", "1")
    monkeypatch.setenv("OIP_LIBRARY_ROOT", str(root))
    monkeypatch.setenv("OIP_STRATEGY_DIR", str(tmp_path / "installed"))
    for key, item in CATALOG.items():
        folder = root / item.market / "strategy/library" / key
        folder.mkdir(parents=True)
        (folder / "strategy.py").write_text(EXAMPLE)
    await seed_library()
    url = "/api/strategies"
    detail = url + "/chinext_1d"
    location = str(root / "AShare/strategy/library/chinext_1d")

    async def hide(c, headers):
        for route in (url, detail, url + "?signals=true"):
            response = await c.get(route, headers=headers)
            assert response.status_code == 200
            assert (
                "library_path" not in response.text and str(root) not in response.text
            )

    async with (
        client() as anon,
        client() as guest,
        client() as member,
        client() as admin,
    ):
        who = await register(admin)
        await register(member)
        assert (await guest.post("/api/auth/guest")).status_code == 201

        async def role(enabled):
            async with Session.begin() as db:
                await db.execute(
                    update(User)
                    .where(User.username == who["username"])
                    .values(is_admin=enabled)
                )
            await relogin(admin, who)

        await role(True)
        listing = await admin.get(url)
        etag = {"If-None-Match": listing.headers["etag"]}
        assert len(listing.json()) == 28
        assert all(v["library_path"].endswith("/" + v["id"]) for v in listing.json())
        assert (await admin.get(detail)).json()["library_path"] == location
        assert (await admin.get(url, headers=etag)).status_code == 304
        for visitor in (anon, guest, member):
            await hide(visitor, etag)
        copy = await admin.post(detail + "/copy")
        assert copy.status_code == 201
        assert "library_path" not in copy.text
        assert (
            "library_path"
            not in (await admin.get(url + "/" + copy.json()["id"])).json()
        )
        await role(False)
        await hide(admin, etag)
