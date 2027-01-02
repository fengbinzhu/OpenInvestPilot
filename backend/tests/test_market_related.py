"""The chart contains projections of shared closes, never a directory of private versions."""

import json
from datetime import date, datetime

import pytest
from chart_samples import DAY, LATER, setup_data
from oip.charts import related, store
from oip.charts.build import build
from oip.config import strategy_dir
from oip.db import Close, DailyState, Project, Session, Shared, Version
from test_api import client, register

STOCK = "SH.600036"
URL = "/api/markets/" + STOCK + "/related"


def fixtures(ref, weight=None):
    root = strategy_dir() / ref
    root.mkdir(exist_ok=True)
    held = (
        [{"symbol": STOCK.lower(), "weight": weight, "quantity": 517.1, "close": 123}]
        if weight
        else []
    )
    (root / "positions.json").write_text(
        json.dumps(
            {
                DAY: held,
                LATER: [{"symbol": STOCK.lower(), "weight": 0.95}],
            }
        )
    )
    (root / "trades.json").write_text(
        json.dumps(
            [
                {"date": "2025-10-01", "symbol": "SH.600000", "side": "buy"},
                {
                    "date": "2026-01-05",
                    "symbol": STOCK.lower(),
                    "side": "buy",
                    "price": 20,
                },
                {"date": "2026-01-05", "symbol": STOCK, "side": "buy", "lots": 45},
                {"date": DAY, "symbol": STOCK, "side": "sell", "fee": 33},
                {"date": LATER, "symbol": "SH.603409", "side": "buy"},
            ]
        )
    )


async def public(db, name, weight=None, **changes):
    fields = {"official": False, "community": True, **changes}
    db.add(Project(id=name, name=name, **fields))
    await db.flush()
    vid = name + "-v1"
    db.add(
        Version(
            id=vid,
            strategy_id=name,
            revision=1,
            code_ref="not-public",
            digest="secret-field",
            pool=[],
            params={"restricted": True},
            limits={},
            library_path="/internal-only",
        )
    )
    await db.flush()
    ref = "linked-" + name
    fixtures(ref, weight)
    db.add(
        Close(
            id=name + "-1",
            version_id=vid,
            day=date.fromisoformat(DAY),
            series_ref=ref,
            cash=1,
            metrics={},
            snapshot={},
            signal={},
        )
    )
    await db.flush()
    db.add(Shared(version_id=vid, close_id=name + "-1"))


@pytest.fixture
def release(tmp_path, monkeypatch):
    feed = tmp_path / "feed"
    out = tmp_path / "charts"
    setup_data(feed)
    monkeypatch.setenv("OIP_DATA_DIR", str(feed))
    monkeypatch.setenv("OIP_CHART_DIR", str(out))
    monkeypatch.setenv("OIP_GUEST_ENABLED", "1")
    build(out, DAY)
    return out


async def test_current_authorizations_checked_before_not_modified(release, monkeypatch):
    async with Session.begin() as db:
        await db.merge(DailyState(id=1, asof=date.fromisoformat(DAY)))
        await public(db, "official", 0.35, community=False, official=True)
        await public(db, "community")
        await public(db, "private-source", 0.72, community=False)
        await public(db, "hidden-source", 0.9, hidden=True)
        await public(db, "deleted-source", 0.5, deleted=datetime(2026, 1, 1))
        await public(db, "withdrawn-source", 0.1, withdrawn=True)
        await public(db, "future-source", 0.6)
        (await db.get(Close, "future-source-1")).day = date.fromisoformat(LATER)
    initial = await related.refresh(release, DAY)
    assert initial["read"] == 2 and initial["symbols"] == 1
    real = related.project
    opened = []

    def counted(row, *args):
        opened.append(row.id)
        return real(row, *args)

    monkeypatch.setattr(related, "project", counted)
    assert not (await related.refresh(release, DAY))["changed"]
    async with client() as anon, client() as guest, client() as member:
        await register(member)
        assert (await guest.post("/api/auth/guest")).status_code == 201
        viewers = [anon, guest, member]
        validators = []
        for c in viewers:
            response = await c.get(URL)
            assert response.status_code == 200
            assert "no-cache" in response.headers["cache-control"]
            assert "cookie" in response.headers["vary"].lower()
            header = {"If-None-Match": response.headers["etag"]}
            validators.append(header)
            assert (await c.get(URL, headers=header)).status_code == 304
            items = response.json()["items"]
            assert [x["id"] for x in items] == ["official", "community"]
            assert [x["weight"] for x in items] == [0.35, 0]
            assert items[0]["marks"] == [["2026-01-05", "B"], [DAY, "S"]]
            assert items[1]["last"] == [DAY, "S"]
            assert set(items[0]) == {"id", "name", "name_en", "weight", "last", "marks"}
            assert not any(
                s in response.text
                for s in (
                    "source",
                    "not-public",
                    "secret-field",
                    "internal-only",
                    "restricted",
                    LATER,
                )
            )
            for code in ["SH.600000", "SH.603409", "SH.510010"]:
                assert not (await c.get(URL.replace(STOCK, code))).json()["items"]
            assert (await c.get(URL.replace(STOCK, "SH.999999"))).status_code == 404
        assert len({h["If-None-Match"] for h in validators}) == 3
        assert opened == []
        async with Session.begin() as db:
            (await db.get(Project, "community")).withdrawn = True
            (await db.get(Project, "official")).name = "Renamed"
        for c, header in zip(viewers, validators, strict=True):
            response = await c.get(URL, headers=header)
            assert response.status_code == 200
            assert [x["name"] for x in response.json()["items"]] == ["Renamed"]
        async with Session.begin() as db:
            await public(db, "published-today", 0.5)
        assert (await related.refresh(release, DAY))["read"] == 1
        assert opened == ["published-today"]
        response = await anon.get(URL)
        assert [v["id"] for v in response.json()["items"]] == [
            "published-today",
            "official",
        ]
        async with Session.begin() as db:
            (await db.get(Project, "official")).hidden = True
            (await db.get(Project, "published-today")).community = False
        after = await anon.get(URL, headers={"If-None-Match": response.headers["etag"]})
        assert after.status_code == 200 and not after.json()["items"]
        assert not (await guest.get(URL)).json()["items"]
        assert not (await member.get(URL)).json()["items"]
        assert opened == ["published-today"]


async def test_same_day_changes_cannot_reuse_stale_close_or_break_candles(
    release, monkeypatch
):
    async with Session.begin() as db:
        await db.merge(DailyState(id=1, asof=date.fromisoformat(DAY)))
        await public(db, "same-day", 0.2)
    await related.refresh(release, DAY)
    before = store.pointer(release / "related")
    async with client() as c:
        old = await c.get(URL)
        async with Session.begin() as db:
            shared = await db.get(Shared, "same-day-v1")
            db.add(
                Close(
                    id="new-shared",
                    version_id=shared.version_id,
                    day=date.fromisoformat(DAY),
                    series_ref="next-close",
                    cash=1,
                    metrics={},
                    snapshot={},
                    signal={},
                )
            )
            await db.flush()
            shared.close_id = "new-shared"
        changed = await c.get(URL, headers={"If-None-Match": old.headers["etag"]})
        assert changed.status_code == 200 and not changed.json()["items"]
        with pytest.raises(OSError):
            await related.refresh(release, DAY)
        assert store.pointer(release / "related") == before
        assert (await c.get(URL.replace("related", "bars"))).status_code == 200
        fixtures("next-close", 0.7)
        assert (await related.refresh(release, DAY))["read"] == 1
        after = await c.get(URL)
        assert after.json()["items"][0]["weight"] == 0.7
        async with Session.begin() as db:
            db.add(
                Version(
                    id="different-revision",
                    strategy_id="same-day",
                    revision=2,
                    code_ref="new",
                    digest="v2",
                    pool=[],
                    params={},
                    limits={},
                )
            )
        assert (
            await c.get(URL, headers={"If-None-Match": after.headers["etag"]})
        ).json()["items"] == []


def test_read_only_exact_day_and_twentieth_trading_session(tmp_path):
    folder = strategy_dir() / "only-prefix"
    folder.mkdir(exist_ok=True)
    # The tail stands for another date in a longer replay. Neither file's
    # later records are required to decode this published day.
    (folder / "trades.json").write_text(
        '[{"date":"2025-12-08","symbol":"SH.600036","side":"sell"},{"date":"2026-01-07",BROKEN'
    )
    (folder / "positions.json").write_text('{"2026-01-06": [], "2026-01-07": BROKEN')
    pub = related.Published(
        "current",
        "Current",
        True,
        "v1",
        "close",
        date.fromisoformat(DAY),
        "only-prefix",
    )
    assert related.project(pub, "2025-12-08", {STOCK})[STOCK] == {
        "weight": 0,
        "last": ["2025-12-08", "S"],
        "marks": [],
    }
    assert related.project(pub, "2025-12-09", {STOCK}) == {}


async def test_overview_rechecks_public_weights_and_etags(release):
    async with Session.begin() as db:
        await db.merge(DailyState(id=1, asof=date.fromisoformat(DAY)))
        await public(db, "ov-official", 0.3, official=True, community=False)
        await public(db, "ov-community", 0.2)
        await public(db, "ov-private", 0.8, community=False)
        await public(db, "ov-hidden", 0.4, hidden=True)
        await public(db, "ov-withdrawn", 0.9, withdrawn=True)
        await public(db, "ov-deleted", 0.6, deleted=datetime(2026, 1, 1))
    await related.refresh(release, DAY)
    url = "/api/markets/overview"
    async with client() as anon, client() as guest, client() as member:
        await register(member)
        assert (await guest.post("/api/auth/guest")).status_code == 201
        viewers = [anon, guest, member]
        headers = []
        for viewer in viewers:
            r = await viewer.get(url)
            assert r.status_code == 200
            data = r.json()
            assert [(row["symbol"], row["count"]) for row in data["holders"]] == [
                (STOCK, 2)
            ]
            assert not any(
                x in r.text
                for x in (
                    "internal-only",
                    "secret-field",
                    "code_ref",
                    "private",
                    "withdrawn",
                )
            )
            h = {"If-None-Match": r.headers["etag"]}
            assert (await viewer.get(url, headers=h)).status_code == 304
            headers.append(h)
        async with Session.begin() as db:
            (await db.get(Project, "ov-community")).withdrawn = True
        for viewer, h in zip(viewers, headers, strict=True):
            out = await viewer.get(url, headers=h)
            assert out.status_code == 200 and out.json()["holders"] == []
        async with Session.begin() as db:
            await public(db, "ov-replacement", 0.1)
        await related.refresh(release, DAY)
        assert (await anon.get(url)).json()["holders"][0]["count"] == 2
        assert (await anon.get(url + "?market=invalid")).status_code == 400
        assert (
            await anon.get("/api/markets?group_id=71&industry=71")
        ).status_code == 400
        assert (await anon.get("/api/markets?group_id=71")).json()["total"] == 3
        assert (await anon.get("/api/markets?group_id=99")).json()["total"] == 0
        assert (await anon.get(url + "?market=AShareETF")).json()["limits"] is None
