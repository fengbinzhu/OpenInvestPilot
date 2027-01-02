import gzip
import json
from datetime import date

import numpy as np
import pytest
from chart_samples import DAY, LATER, setup_data
from oip.charts import ChartError, store
from oip.charts.build import build
from oip.charts.feed import Feed
from oip.charts.series import history, quote_page
from oip.db import DailyState, Session
from test_api import client, register

SYMBOL = "SH.600036"


@pytest.fixture
def files(tmp_path, monkeypatch):
    data = tmp_path / "feed"
    directory = tmp_path / "chart-store"
    setup_data(data)
    monkeypatch.setenv("OIP_DATA_DIR", str(data))
    monkeypatch.setenv("OIP_CHART_DIR", str(directory))
    build(directory, DAY)
    return data, directory


def read(directory, interval="1d", symbol=SYMBOL, **kwargs):
    latest = store.current(directory, kwargs.get("asof", DAY))
    return history(
        directory,
        latest,
        symbol,
        interval,
        kwargs.get("before"),
        kwargs.get("limit", 480),
    )


def test_daily_splits_warmup_and_cumulative_volume(files):
    _, d = files
    result = read(d)
    start, end = result["bars"]
    assert start["time"] == "2026-01-05" and end["time"] == DAY
    assert end["close"] - start["close"] == pytest.approx(0.05)
    assert start["volume"] == 25000 and end["volume"] == 50000
    assert end["turnover"] == 0.42 and end["change"] > 0
    assert end["change"] == pytest.approx(
        (end["close"] / start["close"] - 1) * 100, abs=1e-5
    )
    assert start["ma5"] == pytest.approx(start["close"] - 0.1)
    assert start["ma30"] == pytest.approx(start["close"] - 0.725)
    assert start["diff"] > 0 and start["dea"] > 0
    assert end["macd"] == pytest.approx(2 * (end["diff"] - end["dea"]), abs=3e-8)
    assert start["vma10"] == 25000
    assert end["vma5"] == 30000
    assert start["open"] != read(d, "1m")["bars"][0]["open"]
    for period in ("1w", "1M"):
        record = read(d, period)["bars"][-1]
        assert record["partial"]
        assert record["open"] == start["open"] and record["high"] == end["high"]
        assert record["volume"] == 75000 and record["turnover"] == 0.84


@pytest.mark.parametrize(
    ("interval", "count"), [("1m", 240), ("5m", 48), ("15m", 16), ("1h", 4)]
)
def test_sessions_and_indicator_seams(files, interval, count):
    _, d = files
    bars = read(d, interval)["bars"]
    assert len(bars) == 2 * count
    assert bars[count - 1]["time"] == "2026-01-05T15:00"
    assert bars[count]["time"].startswith(DAY)
    assert bars[count // 2 - 1]["time"].endswith("11:30")
    assert bars[-1]["time"].endswith("15:00")
    assert "ma30" in bars[0] and "vma10" in bars[0]
    assert not any("11:30" < b["time"][-5:] < "13:01" for b in bars)
    if interval == "1h":
        assert [b["time"][-5:] for b in bars[:4]] == [
            "10:30",
            "11:30",
            "14:00",
            "15:00",
        ]
    page = read(d, interval, limit=3)
    more = read(d, interval, limit=480, before=page["before"])
    assert more["bars"] + page["bars"] == bars
    assert more["before"] is None


def test_warmup_skips_halts_and_previously_retired_columns():
    from oip.charts.warmup import Accumulator, minute_sessions

    class Calendar:
        start = 145
        stop = np.array([146, 146, 110, 146])

        def active(self, start, end):
            data = np.ones((end - start, 4), dtype=bool)
            data[40:140, 1] = False
            data[:144, 3] = False
            return data

    sessions = list(minute_sessions(Calendar()))
    assert len(sessions) == 144
    assert [d for d, indices in sessions if 0 in indices] == list(range(144, 40, -1))
    assert [d for d, indices in sessions if 1 in indices] == list(
        range(144, 139, -1)
    ) + list(range(39, -1, -1))
    assert not any(2 in indices for _, indices in sessions)
    state = Accumulator(4)
    for d, cols in reversed(sessions):
        state.add(10 * cols + d + 1, 100 * cols + d + 1, cols)
    assert state.count.tolist() == [104, 45, 0, 1]
    data = state.snapshot()
    assert data[1, 5] == sum([x + 11 for x in [39, 140, 141, 142, 143, 144]])
    assert data[3, 29] == 445 and np.isnan(data[3, 1])


def test_period_close_uses_next_scheduled_session(files):
    root, directory = files
    for market in ("AShare", "AShareETF"):
        calendar = root / market / "data/raw/trade_calendar.csv"
        days = calendar.read_text().splitlines()
        calendar.write_text("\n".join(days[: days.index(DAY) + 1] + ["2026-02-02"]))
    build(directory, DAY, rebuild=True)
    for interval in ("1w", "1M"):
        bar = read(directory, interval)["bars"][-1]
        assert "partial" not in bar
        assert bar["time"] == DAY


def test_suspended_new_retired_missing_and_zero_volume(files):
    _, d = files
    assert len(read(d, symbol="SH.600000")["bars"]) == 1
    assert read(d, symbol="SH.600000")["quote"]["status"] == "suspended"
    listing = read(d, symbol="SH.600519")["bars"]
    assert (
        len(listing) == 1 and listing[0]["change"] is None and "ma5" not in listing[0]
    )
    retired = read(d, symbol="SZ.000001")
    assert retired["quote"]["status"] == "delisted"
    assert len(retired["bars"]) == 1
    etf = read(d, "1m", "SH.510010")
    first = etf["bars"][0]
    assert first["volume"] == 0 and first["close"] > 0 and "turnover" not in first
    assert not read(d, "1m", "SZ.159991")["bars"]
    broken = read(d, "1m", "SH.603409")["bars"]
    assert len(broken) == 478 and all(not b["time"].endswith("09:33") for b in broken)
    partial = read(d, "5m", "SH.603409")["bars"][0]
    assert partial["partial"] and partial["volume"] == 300


def test_increment_publication_failure_and_rollback(files, monkeypatch):
    raw, d = files
    original = store.pointer(d)
    assert not build(d, DAY)["changed"]
    old = store.current(d, DAY)
    assert old["asof"] == DAY and all(
        "2025" not in p["days"][0] for p in old["markets"]["AShare"]["parts"]
    )
    with monkeypatch.context() as fault:
        fault.setattr(store, "put_minutes", lambda *_: (_ for _ in ()).throw(OSError()))
        with pytest.raises(OSError):
            build(d, LATER)
    assert store.pointer(d) == original and store.current(d, LATER)["asof"] == DAY
    assert build(d, LATER)["changed"]
    new = store.current(d, LATER)
    assert new["markets"]["AShare"]["parts"][0] == old["markets"]["AShare"]["parts"][0]
    assert store.current(d, DAY)["asof"] == DAY
    assert len(read(d, asof=LATER)["bars"]) == 3
    with pytest.raises(ChartError):
        store.current(d, "2026-01-05")
    with pytest.raises(ChartError):
        build(d, "2026-01-09")
    (raw / "AShareETF/data/raw/adjust_factor/SH.510010.csv").unlink()
    with pytest.raises(OSError):
        build(d, "2026-01-08")
    assert store.current(d, "2026-01-08")["asof"] == LATER
    # A truncated newest block can be excluded by a new reader or the health probe.
    last = new["markets"]["AShare"]["parts"][-1]
    store.resource(d, last["minute"]).write_bytes(b"")
    assert store.current(d, LATER, probe=True)["asof"] == DAY
    from oip.api.markets import load

    fallback = load(d, LATER, bars=(SYMBOL, "1m", None, 6))
    assert fallback["asof"] == DAY


def test_changed_blocks_do_not_propagate_to_the_next_publication(files):
    _, directory = files
    assert build(directory, LATER)["changed"]
    before = store.pointer(directory)
    latest = store.current(directory, LATER)
    part = latest["markets"]["AShareETF"]["parts"][-1]
    path = store.resource(directory, part["daily"])
    original = path.read_bytes()
    # An in-place edit has the same length and inode. Size checks alone miss it.
    path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    with pytest.raises(ChartError, match="digest"):
        build(directory, "2026-01-08")
    assert store.pointer(directory) == before
    assert store.current(directory, LATER, probe=True)["asof"] == DAY
    assert store.current(directory, LATER)["asof"] == DAY
    path.write_bytes(original)
    assert build(directory, "2026-01-08")["changed"]


def test_new_listing_in_reserved_column_has_no_history(files):
    root, directory = files
    data = root / "AShare/data"
    raw = data / "raw"
    meta = data / "cache/meta"
    symbol = "SZ.300001"
    # The reserved storage in this fixture contains otherwise valid values.
    with (raw / "stock_basic.csv").open("a") as names:
        names.write(f"{symbol},IPO,{LATER},\n")
    (raw / "adjust_factor" / (symbol + ".csv")).write_text(
        f"date,adj_factor\n{LATER},1\n"
    )
    with (meta / "symbol.csv").open("a") as symbols:
        symbols.write("\n" + symbol)
    manifest = meta / "manifest.json"
    marker = json.loads(manifest.read_bytes())
    marker["n_symbol"] += 1
    manifest.write_text(json.dumps(marker))
    build(directory, LATER)
    daily = read(directory, symbol=symbol, asof=LATER)
    assert len(daily["bars"]) == 1
    assert daily["quote"]["change"] is None
    assert daily["bars"][0]["time"] == LATER
    assert "ma5" not in daily["bars"][0]
    assert len(read(directory, "1m", symbol=symbol, asof=LATER)["bars"]) == 240
    build(directory, LATER, rebuild=True)
    assert read(directory, symbol=symbol, asof=LATER)["bars"] == daily["bars"]


def test_directory_and_spare_columns(files):
    _, d = files
    catalog = store.current(d, DAY)
    row = quote_page(catalog, "AShare", "银行", 0, 1)
    assert row["total"] == 3 and row["items"][0]["symbol"] == SYMBOL
    assert quote_page(catalog, "AShare", "600519", 0, 20)["total"] == 1
    assert quote_page(catalog, "AShare", "", 0, 1)["items"][0]["symbol"] == "SH.600519"
    assert quote_page(catalog, "AShareETF", "", 0, 20)["total"] == 2
    assert len(catalog["markets"]["AShare"]["symbols"]) == 5


async def test_publication_gate_validation_and_etag(files, monkeypatch):
    _, d = files
    monkeypatch.setenv("OIP_GUEST_ENABLED", "1")
    endpoint = "/api/markets"
    path = endpoint + "/" + SYMBOL + "/bars"
    async with client() as anon, client() as member, client() as guest:
        await register(member)
        assert (await guest.post("/api/auth/guest")).status_code == 201
        async with Session.begin() as db:
            await db.merge(DailyState(id=1, asof=date(2025, 12, 31)))
        assert (await anon.get(path)).status_code == 503
        async with Session.begin() as db:
            await db.merge(DailyState(id=1, asof=date.fromisoformat(DAY)))
        validators = set()
        for c in [anon, member, guest]:
            assert (
                (await c.get(endpoint)).status_code
                == (await c.get("/api/strategies")).status_code
                == 200
            )
            reply = await c.get(path + "?interval=1m")
            assert (
                reply.status_code == 200 and reply.headers["content-encoding"] == "gzip"
            )
            assert reply.json()["bars"][-1]["time"][:10] == DAY
            assert "factor" not in reply.text and str(d) not in reply.text
            etag = reply.headers["etag"]
            assert "cookie" in reply.headers["vary"].lower()
            assert "private" in reply.headers["cache-control"]
            validators.add(etag)
            again = await c.get(path + "?interval=1m", headers={"If-None-Match": etag})
            assert again.status_code == 304 and not again.content
        assert len(validators) == 3
        cross = await anon.get(path + "?interval=1m", headers={"If-None-Match": etag})
        assert cross.status_code == 200
        assert (await anon.get(endpoint + "?market=AShareETF&limit=1&offset=1")).json()[
            "total"
        ] == 2
        # Match Explore's public read access, but no client can advance a
        # publication or write even with a cached response validator.
        for c in [anon, member, guest]:
            denied = await c.post(
                path,
                json={},
                headers={"Sec-Fetch-Site": "cross-site", "If-None-Match": etag},
            )
            assert denied.status_code == 403
            assert (await c.post(endpoint, json={})).status_code in (403, 405)
            assert (await c.get("/api/markets/CURRENT")).status_code in (400, 404)
        for invalid in [
            "interval=4h",
            "interval=3d",
            "limit=0",
            "limit=601",
            "before=2016-01-03",
            "interval=1m&before=2025-12-31T15:00",
            "before=2026-02-30",
            "interval=5m&before=2026-01-06T11:31",
            "file=other",
            "asof=2030-01-01",
        ]:
            assert (await anon.get(path + "?" + invalid)).status_code == 400
        for query in [
            "/SZ.999999/bars",
            "/SH.600036%2fprivate/bars",
            "/other/bars",
            "/CURRENT",
            "?market=Crypto",
            "?path=other",
            "?offset=-1",
            "?limit=101",
        ]:
            assert (await anon.get(endpoint + query)).status_code in (400, 404)
        build(d, LATER)
        previous = await anon.get(path)
        assert previous.json()["asof"] == DAY
        async with Session.begin() as db:
            await db.merge(DailyState(id=1, asof=date.fromisoformat(LATER)))
        reply = await anon.get(
            path, headers={"If-None-Match": previous.headers["etag"]}
        )
        assert reply.status_code == 200 and reply.json()["asof"] == LATER


def test_real_reference_daily_values(external_market, tmp_path):
    """A small, read-only daily projection. Never build a year's minutes in pytest."""
    feed = Feed("AShare", "2026-12-31")
    records = feed.daily(feed.start, len(feed.days))
    from oip.charts import INTERVALS, SEED_SIZE

    symbols = ["SH.600036", "SH.600519", "SH.603409"]
    data = records[:, [feed.symbols.index(s) for s in symbols]].transpose(1, 0, 2)
    days = feed.days[feed.start :]
    empty = np.full((3, len(INTERVALS), SEED_SIZE), np.nan)
    venue = {
        "symbols": symbols,
        "parts": [{"days": days, "width": 3, "daily": store.put_dense(tmp_path, data)}],
        "seed": store.put_dense(tmp_path, empty),
        "seed_width": 3,
        "positions": dict(zip(symbols, range(3), strict=True)),
        "quotes_by_symbol": {
            s: {
                "symbol": s,
                "name": s,
                "factor": data[i, -1, 7],
                "day": days[-1],
                "last": None,
                "prior": None,
                "delisted": False,
            }
            for i, s in enumerate(symbols)
        },
    }
    db = {"markets": {"AShare": venue}, "asof": days[-1], "revision": "test"}

    def result(name):
        return history(tmp_path, db, name, "1d", None, 480)

    bank = result(SYMBOL)
    assert len(gzip.compress(store.encode(bank), 5)) < 60000
    last = bank["bars"][-1]
    for key, value in {
        "close": 44.85,
        "change": -0.97,
        "ma5": 44.64,
        "ma10": 43.92,
        "ma20": 43.15,
        "ma30": 43.05,
        "turnover": 0.42,
    }.items():
        assert last[key] == pytest.approx(value, abs=0.00500001)
    assert last["volume"] / 1e6 == pytest.approx(86.70, abs=0.005)
    assert result("SH.600519")["bars"][-1]["close"] == 1568
    a, b = [
        b
        for b in result("SH.603409")["bars"]
        if b["time"] in ("2026-06-17", "2026-06-18")
    ]
    assert (round(a["close"], 2), b["close"], round(b["change"], 1)) == (
        21.07,
        21.42,
        1.7,
    )


def test_chart_declarations_and_no_future_factor(files):
    root, d = files
    data = Feed("AShare", DAY)
    assert data.factors[-1, 0] == 2.0
    assert read(d)["bars"][0]["close"] * 2 == pytest.approx(
        data.daily(data.start, data.start + 1)[0, 0, 3]
    )
    times = root / "AShare/data/cache/meta/minute.csv"
    times.write_text(times.read_text().replace("13:01:00", "12:01:00"))
    with pytest.raises(ChartError):
        Feed("AShare", DAY)


async def test_daily_after_commit_retries_without_holding_strategy_lock(
    files, monkeypatch
):
    from datetime import datetime

    from filelock import FileLock
    from oip import calendar_clock, daily
    from oip.api.system import chart_status
    from oip.config import strategy_dir

    root, directory = files
    monkeypatch.setattr(
        calendar_clock, "local_now", lambda: datetime(2026, 1, 7, 19, 30)
    )
    assert chart_status(LATER) == {"status": "behind", "asof": DAY}

    async def publish(*args):
        async with Session.begin() as db:
            await db.merge(DailyState(id=1, asof=date.fromisoformat(LATER)))
        return 1

    async def idle(*args):
        return 0

    monkeypatch.setattr(daily, "replay", publish)
    factor = root / "AShare/data/raw/adjust_factor/SH.600036.csv"
    original = factor.read_bytes()
    factor.write_text("date,adj_factor\n2026-01-05,-1\n")
    assert await daily.process(explicit=True) == 1
    assert chart_status(LATER)["asof"] == DAY
    async with Session() as db:
        assert (await db.get(DailyState, 1)).asof.isoformat() == LATER
    monkeypatch.setattr(daily, "replay", idle)
    factor.write_bytes(original)

    def unlocked(*args):
        with FileLock(str(strategy_dir() / ".daily.lock"), timeout=0):
            return build(*args)

    monkeypatch.setattr("oip.charts.build.build", unlocked)
    with monkeypatch.context() as blocked:
        blocked.setattr(
            calendar_clock, "local_now", lambda: datetime(2026, 1, 7, 18, 30)
        )
        assert await daily.process(watch=True) == 0
        assert chart_status(LATER)["status"] == "behind"
    assert await daily.process(watch=True) == 0
    assert chart_status(LATER) == {"status": "ready", "asof": LATER}
    monkeypatch.setenv("OIP_CHART_DIR", str(directory / "absent"))
    assert chart_status(LATER) == {"status": "unavailable", "asof": None}


async def test_legacy_catalog_uses_current_names_for_search_and_bars(
    files, monkeypatch
):
    data, directory = files
    stock = data / "AShare/data/raw/stock_basic.csv"
    catalog = store.current(directory, DAY)
    old = catalog["markets"]["AShare"]["quotes_by_symbol"]["SH.600519"]
    monkeypatch.setitem(old, "name", "XD贵州茅")
    stock.unlink()
    assert quote_page(catalog, "AShare", "茅台", 0, 1)["items"][0]["name"] == "贵州茅台"
    stock.write_text(
        "symbol,name\nSH.600519,XD贵州茅\nSH.600036,万 科Ａ\nSZ.000001,深振业Ａ\n"
    )
    async with Session.begin() as db:
        await db.merge(DailyState(id=1, asof=date.fromisoformat(DAY)))
    async with client() as anon:
        for key, label in [
            ("茅台", "贵州茅台"),
            ("ｓｈ．６００５１９", "贵州茅台"),
            ("万科", "万科A"),
            ("万科A", "万科A"),
            ("万 科　ａ", "万科A"),
            ("深振业A", "深振业A"),
        ]:
            page = (await anon.get("/api/markets", params={"q": key})).json()
            assert page["total"] == 1 and page["items"][0]["name"] == label
        url = "/api/markets/SH.600519/bars"
        first = await anon.get(url)
        assert first.json()["quote"]["name"] == "贵州茅台"
        stock.write_text("symbol,name\nSH.600519,茅台新名\n")
        again = await anon.get(url, headers={"If-None-Match": first.headers["etag"]})
        assert again.status_code == 200 and again.json()["quote"]["name"] == "茅台新名"
        assert again.json()["bars"] == first.json()["bars"]
        assert again.json()["revision"] == catalog["revision"]
        assert old["name"] == "XD贵州茅"


async def test_market_fallback_only_when_current_search_has_no_matches(files):
    async with Session.begin() as db:
        await db.merge(DailyState(id=1, asof=date.fromisoformat(DAY)))
    async with client() as anon:

        async def search(q, market="AShare", **params):
            result = await anon.get(
                "/api/markets", params=dict(q=q, market=market, **params)
            )
            assert result.status_code == 200
            return result.json()

        assert not (await search("基金"))["total"]
        assert (await search("基金", fallback=True))["market"] == "AShareETF"
        other = await search("600036", "AShareETF", fallback=True)
        assert other["market"] == "AShare" and other["items"][0]["symbol"] == SYMBOL
        assert (await search("0", fallback=True))["market"] == "AShare"
        miss = await search("无此名称", "AShareETF", fallback=True)
        assert miss["market"] == "AShareETF" and miss["total"] == 0
        assert (await search("基金", offset=1, fallback=True))["market"] == "AShare"


@pytest.mark.parametrize("frame", ["1d", "1w", "1M"])
def test_daily_archive_pages_and_first_window(files, frame):
    _, d = files
    from oip.charts.series import cursor

    assert cursor("2016-01-04", frame) == "2016-01-04"
    recent = read(d, frame, limit=480 if frame == "1d" else 1)
    assert (
        recent["before"] == recent["bars"][0]["time"]
        and recent["before"] >= "2026-01-01"
    )
    full = read(d, frame, before=recent["before"])
    assert not full["before"]
    older = full["bars"]
    assert older[-1]["time"] == "2025-12-31"
    assert older[0]["previous"] is None and older[0]["diff"] == 0
    assert "ma5" not in older[0] and "vma5" not in older[0]
    if frame == "1d":
        assert older[0]["time"] == "2025-10-01"
        for n in (5, 10, 20, 30):
            assert f"ma{n}" not in older[n - 2]
            assert f"ma{n}" in older[n - 1]
        assert recent["bars"][0]["previous"] == older[-1]["close"]
    all_bars = []
    before = None
    for _ in range(40):
        result = read(d, frame, before=before, limit=3)
        all_bars = result["bars"] + all_bars
        if result["before"] is None:
            break
        assert not before or result["before"] < before
        before = result["before"]
    assert all_bars == older + recent["bars"]
    assert read(d, frame, before=older[0]["time"])["bars"] == []
    assert not read(d, frame, "SH.600519")["before"]
    assert not read(d, frame, "SH.600519", before=DAY)["bars"]


def test_upgrade_v1_without_minutes_or_early_switch(files, monkeypatch):
    _, d = files
    old = json.loads(store.resource(d, store.pointer(d)["active"]).read_bytes())
    old["format"] = 1
    for venue in old["markets"].values():
        for block in venue.pop("archive"):
            venue["verified"].pop(block["daily"], None)
    prior = store.activate(d, old)
    assert store.current(d, DAY)["format"] == 1
    page = read(d)
    assert not page["before"]

    def forbid(*args):
        pytest.fail("immutable blocks should not be rebuilt")

    monkeypatch.setattr(Feed, "minutes", forbid)
    with monkeypatch.context() as fault:

        def fail(*args, **kwargs):
            raise ChartError("staging")

        from oip.charts import overview

        fault.setattr(overview, "prepare", fail)
        with pytest.raises(ChartError, match="staging"):
            build(d, DAY)
    assert store.pointer(d)["active"] == prior and read(d) == page
    assert build(d, DAY)["changed"]
    new = store.current(d, DAY)
    assert new["format"] == 2 and read(d)["bars"] == page["bars"]
    assert store.pointer(d)["previous"] == prior
    for key in ("parts", "seed", "quotes"):
        assert new["markets"]["AShare"][key] == old["markets"]["AShare"][key]
    assert not build(d, DAY)["changed"]
    p = store.resource(d, new["markets"]["AShare"]["archive"][0]["daily"])
    p.write_bytes(b"broken")
    assert store.current(d, DAY, probe=True)["revision"] == prior


def test_increment_does_not_rewrite_history(files, monkeypatch):
    _, d = files
    data = store.current(d, DAY)
    orig = Feed.daily

    def recent(feed, start, end):
        assert start >= feed.start
        return orig(feed, start, end)

    monkeypatch.setattr(Feed, "daily", recent)
    assert build(d, LATER)["changed"]
    for market, v in store.current(d, LATER)["markets"].items():
        assert v["archive"] == data["markets"][market]["archive"]
        assert all("minute" not in b for b in v["archive"])


def test_archive_halts_delist_and_etf_open(files):
    raw, d = files
    f = raw / "AShareETF/data/cache"
    basic = raw / "AShareETF/data/raw/etf_basic.csv"
    basic.write_text(
        basic.read_text().replace(
            "SZ.159991,测试基金,2025-10-01,,",
            "SZ.159991,测试基金,2025-10-01,2025-12-31,",
        )
    )
    valid = np.load(f / "status/is_tradable.npy", mmap_mode="r+")
    valid[2:20, 0] = 0
    prices = np.load(f / "dailyK_adjusted/open.npy", mmap_mode="r+")
    prices[1, 0] = 30
    result = build(d, DAY, rebuild=True)
    assert result["counts"]["AShareETF"]["historical_open_outside"] == 1
    before = read(d, "1d", "SH.510010")["before"]
    bars = read(d, "1d", "SH.510010", before=before)["bars"]
    assert bars[1]["open"] == 15 and bars[1]["high"] < 15
    assert bars[2]["time"] > "2025-10-20" and bars[2]["previous"] == bars[1]["close"]
    with pytest.raises(LookupError):
        read(d, "1d", "SZ.159991")
    prices[-3, 0] = 60
    with pytest.raises(ChartError, match="extremes"):
        build(d, DAY, rebuild=True)


@pytest.mark.parametrize("interval,page_size", [("1w", 128), ("1M", 80)])
def test_first_period_page_spans_checkpoint_and_retains_exact_indicators(
    files, interval, page_size
):
    _, d = files
    # A one-bar page exercises the original post-checkpoint calculation.
    recent = read(d, interval, limit=1)
    prior = read(d, interval, before=recent["before"])
    complete = read(d, interval, limit=page_size)
    assert complete["bars"] == prior["bars"] + recent["bars"]
    assert complete["before"] is None
    assert prior["bars"][-1]["time"] == "2025-12-31"
    assert recent["bars"][0]["previous"] == prior["bars"][-1]["close"]
    head = read(d, interval, limit=2)
    assert head["bars"] == complete["bars"][-2:]
    assert head["before"] == "2025-12-31"
    rest = read(d, interval, before=head["before"], limit=page_size)
    assert rest["bars"] + head["bars"] == complete["bars"]
    assert rest["before"] is None
    new = read(d, interval, "SH.600519", limit=page_size)
    assert len(new["bars"]) == 1 and new["before"] is None
