"""Synthetic manifests exercise the real dual-market gate independently of inference."""

import json
from datetime import date, datetime
from types import SimpleNamespace

import pytest
from oip import calendar_clock as clock
from oip import daily
from oip.api.portfolios import daily_status
from oip.api.system import health
from oip.api.wallet import profit_history
from oip.data import feeds
from oip.db import DailyLog, DailyState, Session
from oip.engine.bundle import MARKETS
from oip.market import Market
from sqlalchemy import select


def stamp(n):
    return f"2025-03-{n:02d}"


@pytest.fixture
def pair(tmp_path, monkeypatch):
    def publish(name, day):
        meta = tmp_path / name / "data/cache/meta"
        (meta / "manifest.json").write_text(json.dumps({"last_date": stamp(day)}))

    for name in MARKETS:
        feed = tmp_path / name / "data"
        (feed / "cache/meta").mkdir(parents=True)
        (feed / "cache/meta/symbol.csv").write_text("symbol\n")
        (feed / "raw").mkdir()
        (feed / "raw/trade_calendar.csv").write_text(
            "date\n" + "".join(stamp(n) + "\n" for n in [10, 7, 6, 5, 4, 3])
        )
        publish(name, 3)
    monkeypatch.setenv("OIP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OIP_PUBLISH_TIME", "19:30")
    monkeypatch.setenv("OIP_WATCH_SECONDS", "180")

    async def plans(only_accounts):
        async with Session() as db:
            state = await db.get(DailyState, 1)
        return state or DailyState(id=1), [], []

    monkeypatch.setattr(daily, "plans", plans)
    return publish


def set_clock(monkeypatch, day, time="19:30"):
    monkeypatch.setattr(
        clock,
        "local_now",
        lambda: datetime.fromisoformat(f"{stamp(day)}T{time}").replace(
            tzinfo=clock.ZONE
        ),
    )


async def test_late_and_out_of_order(pair, monkeypatch, tmp_path):
    set_clock(monkeypatch, 3, "19:29:59")
    assert clock.poll_delay() == 1
    assert await daily.process(watch=True) == 0
    assert (await daily_status())["asof"] is None
    set_clock(monkeypatch, 3)
    assert clock.poll_delay() == 180
    assert await daily.process(watch=True) == 1
    assert await daily.process(watch=True) == 0
    assert (await daily_status())["asof"] == stamp(3)
    set_clock(monkeypatch, 4)
    assert await daily.process(watch=True) == 0
    # A-share data arrived, but the ETF publisher has not finished.
    pair("AShare", 7)
    assert await daily.process(watch=True) == 0
    pending = await daily_status()
    assert pending["asof"] == stamp(3) and pending["pending"] == stamp(4)
    assert pending["available"] == stamp(3)
    assert pending["data_dates"] == {"AShare": stamp(7), "AShareETF": stamp(3)}
    assert pending["timezone"] == "Asia/Shanghai" and pending["publish_time"] == "19:30"
    assert clock.next_investment(Market(), date.fromisoformat(stamp(3))) == (
        stamp(5),
        False,
    )

    # Exercise both the missing-file and the partial-write intervals.
    marker = tmp_path / "AShareETF/data/cache/meta/manifest.json"
    marker.rename(marker.with_suffix(".staged"))
    for fragment in (None, "{"):
        if fragment is not None:
            marker.write_text(fragment)
        assert await daily.process(watch=True) == 0
        report = await daily_status()
        assert report["asof"] == stamp(3) and report["pending"] == stamp(4)
        assert report["first"] is None and report["available"] is None
        assert report["data_dates"] == {"AShare": stamp(7), "AShareETF": None}
        probe, status = await health()
        assert status == 503 and probe["database"] and not probe["market"]
        assert probe["asof"] == stamp(3) and probe["pending"] == stamp(4)
        with pytest.raises(ValueError, match="Market manifest"):
            feeds.read_feeds()
        with pytest.raises(ValueError, match="Market manifest"):
            Market()
        assert profit_history(100, [], {}) == {"items": [], "sessions": []}

    pair("AShareETF", 5)
    calendar = tmp_path / "AShareETF/data/raw/trade_calendar.csv"
    original = calendar.read_bytes()
    calendar.write_text("date\n2025-03-")
    assert await daily.process(watch=True) == 0
    waiting = await daily_status()
    assert waiting["asof"] == stamp(3) and waiting["pending"] == stamp(4)
    assert waiting["available"] is None
    calendar.write_bytes(original)

    set_clock(monkeypatch, 7)
    assert await daily.process(watch=True) == 2
    partial = await daily_status()
    assert partial["asof"] == stamp(5) and partial["pending"] == stamp(6)
    pair("AShareETF", 7)
    assert await daily.process(watch=True) == 2
    assert await daily.process(watch=True) == 0
    full = await daily_status()
    assert full["asof"] == stamp(7) and full["pending"] is None
    set_clock(monkeypatch, 8)
    assert await daily.process(watch=True) == 0
    assert await daily.process(end=stamp(8), explicit=True) == 0
    assert clock.next_investment(Market(), date.fromisoformat(stamp(7))) == (
        stamp(10),
        False,
    )
    async with Session() as db:
        rows = list(await db.scalars(select(DailyLog).order_by(DailyLog.id)))
    assert [r.day.isoformat() for r in rows if r.step == "publish"] == [
        stamp(i) for i in range(3, 8)
    ]
    assert [r.day.isoformat() for r in rows if r.status == "pending"] == [
        stamp(4),
        stamp(6),
    ]


def test_gate_and_missing_future_calendar(monkeypatch, pair):
    assert clock.ZONE.key == "Asia/Shanghai"
    set_clock(monkeypatch, 5, "20:10")
    monkeypatch.setenv("OIP_PUBLISH_TIME", "20:11")
    assert clock.poll_delay() == 60
    assert clock.due(Market()) is None
    set_clock(monkeypatch, 5, "20:11")
    assert clock.due(Market()) == stamp(5)
    monkeypatch.setenv("OIP_ASOF", stamp(4))
    assert clock.due(Market()) is None
    monkeypatch.setenv("OIP_PUBLISH_TIME", "24:35")
    with pytest.raises(ValueError, match="OIP_PUBLISH_TIME"):
        clock.publish_time()
    set_clock(monkeypatch, 10)
    assert clock.next_investment(Market(), date.fromisoformat(stamp(3))) == (
        stamp(11),
        True,
    )
    market = SimpleNamespace(
        synthetic=False, calendars={"a": {stamp(11), stamp(12)}, "b": {stamp(12)}}
    )
    assert clock.next_investment(market, date.fromisoformat(stamp(3))) == (
        stamp(12),
        False,
    )
