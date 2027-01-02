"""Published-day overview and minute lines, independent of period and crosshair."""

from datetime import date

import numpy as np
import pytest
from chart_samples import DAY, LATER, setup_data
from oip.api.markets import load
from oip.charts import ChartError, overview, projections, store, timeline
from oip.charts.build import build
from oip.db import DailyState, Session
from test_api import client

STOCK = "SH.600036"


@pytest.fixture
def release(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    out = tmp_path / "published"
    setup_data(raw)
    monkeypatch.setenv("OIP_DATA_DIR", str(raw))
    monkeypatch.setenv("OIP_CHART_DIR", str(out))
    build(out, DAY)
    return raw, out


def get(out, code=STOCK, period="1d", asof=DAY):
    return load(out, asof, bars=(code, period, None, 480))


def test_summary_last_trade_and_industry(release):
    raw, out = release
    result = get(out)
    stats = result["stats"]
    assert stats["open"] == result["bars"][-1]["open"]
    assert stats["amount"] == pytest.approx(result["quote"]["price"] * 2 * 25000)
    assert stats["turnover"] == 0.42
    assert stats["market_cap"] == 14903381236
    assert stats["pe_ttm"] == 68.442
    assert "pe_ttm" not in get(out, "SH.603409")["stats"]
    assert "pe_ttm" not in get(out, "SH.600519")["stats"]
    for period in ("1w", "5m", "intraday", "5d"):
        assert stats == get(out, period=period)["stats"]
    paused = get(out, "SH.600000")
    assert paused["quote"]["status"] == "suspended"
    assert paused["stats"]["high"] == paused["bars"][-1]["high"]
    assert (
        paused["stats"]["pe_ttm"]
        == len(np.load(raw / "AShare/data/cache/dailyK_adjusted/close.npy")) - 4
    )
    sector = stats["industry"]
    assert sector["id"] == 71 and sector["name"] == "汽车零部件"
    # A missing previous exchange close, a halt and a retired symbol cannot enter the mean.
    assert sector["count"] == 2
    ret = [get(out, s)["quote"]["change"] for s in (STOCK, "SH.603409")]
    assert sector["change"] == pytest.approx(sum(ret) / 2, abs=1e-5)
    fund = get(out, "SH.510010")["stats"]
    assert "industry" not in fund and "turnover" not in fund and "pe_ttm" not in fund
    assert fund["size"] == 292049457944.19 and fund["premium"] == 0.0566
    assert fund["nav"] == 4.0647 and fund["index_name"] == "沪深300"


def test_split_uses_actual_volumes_and_daily_vwap_resets(release):
    raw, out = release
    result = get(out, period="5d")
    first, second = result["sessions"]
    assert first["date"] == "2026-01-05" and second["date"] == DAY
    assert second["previous"] == get(out)["bars"][0]["close"]
    assert first["points"][0][1:] == [None, 0]
    assert get(out, period="intraday")["sessions"] == [second]
    for d, factor in [(first, 1), (second, 2)]:
        assert len(d["points"]) == 240
        assert d["points"][1][2] == factor * 100
        assert d["points"][1][1] == pytest.approx(d["points"][1][0], abs=2e-6)
        for i in [119, 120, 239]:
            p = d["points"]
            assert p[i][1] == pytest.approx(
                sum(x[0] for x in p[1 : i + 1]) / i, abs=2e-6
            )
    assert abs(first["points"][-1][0] - second["points"][-1][0]) < 0.1
    assert get(out, "SH.603409", "intraday")["sessions"][0]["points"][2] is None
    for symbol in ("SH.600000", "SZ.159991"):
        assert get(out, symbol, "intraday")["sessions"][0]["points"] == [None] * 240
    ipo = get(out, "SH.600519", "5d")["sessions"]
    assert ipo[0]["points"] == [None] * 240 and ipo[1]["previous"] is None
    # A missing amount cannot be silently converted to a made-up VWAP.
    path = raw / "AShare/data/cache/1minK_adjusted/amount.npy"
    matrix = np.load(path)
    matrix[-3, 4, 0] = np.nan
    np.save(path, matrix)
    build(out, DAY, refresh_overview=True)
    points = get(out, period="intraday")["sessions"][0]["points"]
    assert points[3][1] and points[5][1] is None and points[5][0]


def test_derived_catalog_staging_and_rollback(release, monkeypatch):
    raw, out = release
    base = store.pointer(out)
    prior = store.pointer(out / "overview")
    old = get(out, period="5d")
    data = store.current(out, DAY)
    origin = {p: p.stat().st_mtime_ns for p in out.glob("*.bin")}
    assert not build(out, DAY)["overview"]
    (out / "overview").rename(out / "first-overview")
    assert build(out, DAY)["overview"]
    assert not build(out, DAY, refresh_overview=True)["changed"]
    assert store.pointer(out) == base and store.pointer(out / "overview") == prior
    assert all(p.stat().st_mtime_ns == stamp for p, stamp in origin.items())

    def fail(*args):
        raise OSError("overview write failed")

    with monkeypatch.context() as ctx:
        ctx.setattr(projections, "publish", fail)
        with pytest.raises(OSError):
            build(out, LATER)
    assert store.pointer(out) == base and store.pointer(out / "overview") == prior
    assert get(out, period="5d", asof=LATER) == old
    build(out, LATER)
    assert get(out, period="5d", asof=LATER)["sessions"][-1]["date"] == LATER
    assert get(out, period="5d") == old
    assert projections.find(out / "overview", data)[0] == prior["active"]
    invalid = raw / "AShare/data/cache/1minK_adjusted/amount.npy"
    values = np.load(invalid)
    values[-1] = -1
    np.save(invalid, values)
    # Malformed data past the watermark must not affect a prior-day refresh.
    build(out, LATER, refresh_overview=True)
    with pytest.raises(ChartError):
        build(out, "2026-01-08")
    assert store.current(out, "2026-01-08")["asof"] == LATER


async def test_intraday_http_validation_and_filters(release):
    _, out = release
    async with client() as anon:
        path = "/api/markets/" + STOCK + "/bars"
        async with Session.begin() as db:
            await db.merge(DailyState(id=1, asof=date(2025, 12, 31)))
        assert (await anon.get(path + "?interval=5d")).status_code == 503
        async with Session.begin() as db:
            await db.merge(DailyState(id=1, asof=date.fromisoformat(DAY)))
        for interval in ("intraday", "5d"):
            url = path + "?interval=" + interval
            r = await anon.get(url)
            assert r.status_code == 200 and r.headers["content-encoding"] == "gzip"
            assert r.json()["sessions"][-1]["date"] == DAY
            assert r.json()["before"] is None
            tag = r.headers["etag"]
            assert (
                await anon.get(url, headers={"If-None-Match": tag})
            ).status_code == 304
            assert (await anon.get(url + "&before=" + DAY)).status_code == 400
        page = (await anon.get("/api/markets?industry=71&limit=1")).json()
        assert page["total"] == 4 and len(page["items"]) == 1
        page = (await anon.get("/api/markets?industry=71&fallback=true&q=基金")).json()
        assert page["total"] == 0 and page["market"] == "AShare"
        for spec in ("industry=-1", "industry=1.5", "industry=1&market=AShareETF"):
            assert (await anon.get("/api/markets?" + spec)).status_code == 400
        build(out, LATER)
        assert (await anon.get(url, headers={"If-None-Match": tag})).status_code == 304
        async with Session.begin() as db:
            await db.merge(DailyState(id=1, asof=date.fromisoformat(LATER)))
        assert (await anon.get(url, headers={"If-None-Match": tag})).status_code == 200


@pytest.mark.parametrize(
    ("market", "symbol"), [("AShare", "SZ.300100"), ("AShareETF", "SH.510300")]
)
def test_fixed_overview_and_vwap(external_market, market, symbol):
    """Read a single published day and one column of minutes, never a full archive."""
    from oip.charts.feed import Feed

    asof = "2026-12-31"
    feed = Feed(market, asof)
    n = len(feed.days)
    pos = feed.symbols.index(symbol)
    basis = feed.factors[-1, pos]
    quotes = {s: {"day": None} for s in feed.symbols}
    quotes[symbol] = {"day": asof, "factor": basis}
    venue = {"quotes_by_symbol": quotes, "positions": {symbol: pos}}
    stats = overview.latest(market, venue, feed.root, feed.days, feed.symbols)[symbol]
    daily = feed.daily(n - 2, n)[:, pos]
    if market == "AShare":
        assert [
            round(stats[k], 2)
            for k in ("open", "high", "low", "turnover", "volume_ratio", "pe_ttm")
        ] == [24.61, 26.10, 24.37, 5.68, 0.77, 68.44]
        assert round(daily[-1, 3] / basis, 2) == 25.74
        assert round((daily[-1, 3] / daily[0, 3] - 1) * 100, 2) == 2.92
        assert [
            round(stats[k] / 1e8, 2) for k in ("amount", "market_cap", "float_cap")
        ] == [8.07, 149.03, 143.52]
        sector = stats["industry"]
        assert (sector["name"], sector["count"], round(sector["change"], 2)) == (
            "汽车零部件",
            244,
            2.75,
        )

        def one(key):
            return feed.field(
                "1minK_adjusted/" + key, n - 1, n, minute=True, columns=pos
            )[0]

        values = timeline.points(
            [None, None, None, one("close"), one("volume")], one("amount"), basis, basis
        )
        assert round(values[-1][1], 2) == 25.51
    else:
        assert round(daily[-1, 3] / basis, 3) == 4.067
        assert [round(stats[k] / 1e8, 2) for k in ("amount", "size")] == [
            206.29,
            2920.49,
        ]
        assert stats["nav"] == 4.0647 and round(stats["premium"], 2) == 0.06
        assert stats["index_name"] == "沪深300"


def test_published_breadth_bounds_and_limits(release):
    from oip.charts import breadth

    root, out = release
    folder = root / "AShare/data/cache/dailyK_adjusted"
    for field, idx in [("limit_up", 0), ("limit_down", 1)]:
        v = np.load(folder / (field + ".npy"), mmap_mode="r+")
        v[-3, idx] = np.load(folder / "close.npy")[-3, idx] + 0.002
        v.flush()
    build(out, DAY, refresh_overview=True)
    d = breadth.current(out, DAY)[2]["breadth"]["AShare"]
    assert d["limits"] == [1, 1]
    assert d["bins"][0] == d["bins"][-1] == 1
    assert STOCK in d["ranks"]["up"]
    assert "SH.600519" not in d["ranks"]["up"]
    assert "SH.600519" in d["ranks"]["amount"]
    assert "SH.600000" not in d["ranks"]["amount"]
    assert "SZ.000001" not in d["ranks"]["amount"]
    assert (
        breadth.distribution(
            np.array([-7, -5, -3, -0.01, 0, 0.01, 3, 5, 7]), None, None
        )
        == [1] * 9
    )


def test_index_missing_stale_future_and_history(tmp_path):
    from oip.charts import breadth

    assert not breadth.benchmarks(tmp_path, DAY)
    (tmp_path / "SSE.csv").write_text("date,close\n2026-01-05,4\n")
    (tmp_path / "SZCOMP.csv").write_text(
        "date,close\n2026-01-05,4\n2026-01-06,5\n2026-01-07,20\n"
    )
    assert breadth.benchmarks(tmp_path, DAY) == {
        "SZCOMP": {"points": [4, 5], "change": 25}
    }


def test_holders_sort_and_threshold():
    from oip.charts.breadth import public_holders

    weights = {
        s: {"p": {"weight": v}, "q": {"weight": 0.1}}
        for s, v in [("z", 0.2), ("b", 0.3), ("a", 0.3)]
    }
    quotes = {s: {"delisted": False} for s in weights}
    assert [v["symbol"] for v in public_holders(weights, {"p": 1, "q": 2}, quotes)] == [
        "a",
        "b",
        "z",
    ]
    assert not public_holders(weights, {"p": 1, "q": 1}, quotes)


def test_overview_empty_primary_industry_and_resumed_security(release):
    from oip.charts import breadth

    root, out = release
    cache = root / "AShare/data/cache"
    ids = np.load(cache / "industry/SW_L1.npy", mmap_mode="r+")
    ids[-3, :] = -1
    ids.flush()
    status = np.load(cache / "status/is_tradable.npy", mmap_mode="r+")
    status[-4, 0] = 0  # Previously traded but suspended the preceding day.
    status.flush()
    build(out, DAY, refresh_overview=True)
    doc = breadth.current(out, DAY)[2]
    d = doc["breadth"]["AShare"]
    assert d["groups"] == []
    assert STOCK in d["ranks"]["amount"] and STOCK in d["ranks"]["turnover"]
    assert STOCK not in d["ranks"]["down"] and STOCK not in d["ranks"]["up"]
    assert d["items"][STOCK]["change"] is None
    assert doc["quotes"][STOCK]["industry"]["id"] == 71
    assert "group" not in doc["quotes"][STOCK]


@pytest.mark.parametrize(
    "bad",
    [
        b"date,close\n2026-01-05,\n",
        b"date,close\n2026-01-05,PRIVATE_VALUE\n",
        b"date,wrong\n2026-01-05,2\n",
        b"",
        b"\xff\xfe\xfa",
        None,
    ],
)
def test_bad_index_isolated_at_publication(release, caplog, monkeypatch, bad):
    from pathlib import Path

    from oip.charts import breadth

    raw, out = release
    folder = raw / "AShare/data/raw/index"
    folder.mkdir(parents=True, exist_ok=True)
    broken = folder / "CSI300.csv"
    broken.write_bytes(bad or b"")
    if bad is None:
        original = Path.open

        def denied(path, *args, **kwargs):
            if path == broken:
                raise PermissionError("PRIVATE_VALUE")
            return original(path, *args, **kwargs)

        monkeypatch.setattr(Path, "open", denied)
    (folder / "CSI500.csv").write_text(f"date,close\n{DAY},4\n{LATER},5\n")
    build(out, LATER)
    doc = breadth.current(out, LATER)[2]
    assert "CSI300" not in doc["benchmarks"]
    assert doc["benchmarks"]["CSI500"]["change"] == 25
    assert doc["breadth"]["AShare"]["groups"]
    assert get(out, period="1d", asof=LATER)["asof"] == LATER
    assert "Skipping unavailable index CSI300" in caplog.text
    assert "PRIVATE_VALUE" not in caplog.text and str(folder) not in caplog.text
