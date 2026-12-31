"""Calendar-only hints use the same periodic anchors as the engine."""

from datetime import date
from types import SimpleNamespace

import pytest
from oip import calendar_clock as clock
from oip.api.portfolios import summary
from oip.db import DailyState, Session, Version
from sqlalchemy import select
from test_api import client, register


@pytest.mark.parametrize(
    ("frequency", "sessions", "expected"),
    [
        ("weekly:last", ["2025-04-02", "2025-04-03", "2025-04-07"], "2025-04-03"),
        ("monthly:last", ["2025-05-29", "2025-05-30", "2025-06-03"], "2025-05-30"),
        ("quarterly:last", ["2025-09-29", "2025-09-30", "2025-10-09"], "2025-09-30"),
        ("monthly:last", ["2025-09-29", "2025-09-30", "2025-10-09"], "2025-09-30"),
        ("weekly:wed", ["2025-04-01", "2025-04-02", "2025-04-03"], "2025-04-02"),
        ("monthly:last", ["2025-04-28", "2025-04-29"], None),
        ("5d", ["2025-04-07", "2025-04-08"], None),
        ("daily", ["2025-04-07", "2025-04-08"], None),
        (None, ["2025-04-07", "2025-04-08"], None),
    ],
)
def test_period_boundary(frequency, sessions, expected):
    market = SimpleNamespace(synthetic=True, calendar=sessions)
    assert (
        clock.next_rebalance(market, frequency, date.fromisoformat(sessions[0]))
        == expected
    )


def test_waiting_and_closed_accounts():
    market = SimpleNamespace(
        synthetic=True,
        calendar=["2025-03-03", "2025-03-06", "2025-03-10", "2025-03-14", "2025-03-17"],
    )
    p = SimpleNamespace(
        id="paper",
        start=date(2025, 3, 3),
        amount=None,
        initial_cash=7000,
        pending_start=False,
        frozen=False,
        closed=None,
        replay=False,
        version_id="v",
        error=None,
    )
    v = SimpleNamespace(
        engine="aqtrader",
        market="AShareETF",
        rebalance_frequency="weekly:last",
        revision=1,
        benchmark="synthetic",
    )
    project = SimpleNamespace(name="Demo", id="demo")
    close = SimpleNamespace(
        day=date(2025, 3, 6), signal={"items": []}, metrics={}, cash=7000, snapshot={}
    )

    def upcoming(current):
        return summary(p, project, v, current, 7, market)["next_rebalance"]

    assert upcoming(None) == "2025-03-06"
    assert upcoming(close) == "2025-03-14"
    close.signal = {
        "items": [
            {
                "symbol": "sh.111111",
                "current_weight": 0.4,
                "target_weight": 0.4,
                "weight_change": 0,
            }
        ]
    }
    assert upcoming(close) is None
    p.frozen = True
    assert upcoming(None) is None
    p.frozen = False
    p.closed = date(2025, 3, 6)
    assert upcoming(None) is None


def test_start_date_and_wall_clock(monkeypatch):
    calendar = {"2025-03-03", "2025-03-06", "2025-03-10", "2025-03-14", "2025-03-17"}
    market = SimpleNamespace(
        synthetic=False, calendars={"AShare": calendar, "AShareETF": calendar}
    )
    monkeypatch.setattr(
        clock, "local_now", lambda: clock.datetime(2025, 3, 7, 8, tzinfo=clock.ZONE)
    )
    assert clock.next_rebalance(market, "weekly:last", date(2025, 3, 3)) == "2025-03-14"
    assert clock.next_rebalance(market, "weekly:last", date(2025, 3, 17)) is None


async def test_matching_investment_panel_and_paper():
    async with Session.begin() as db:
        await db.merge(DailyState(id=1, asof=date(2025, 3, 14)))
        v = await db.scalar(select(Version).where(Version.strategy_id == "trend"))
        v.rebalance_frequency = "weekly:last"
    async with client() as c:
        await register(c)
        payload = (await c.get("/api/strategies/trend")).json()
        assert payload["next_rebalance"] == "2025-03-21"
        created = await c.post(
            "/api/papers", json={"amount": 1000, "version_id": payload["version_id"]}
        )
        assert created.status_code == 201
        assert created.json()["start"] == "2025-03-17"
        assert created.json()["next_rebalance"] == payload["next_rebalance"]
        assert (await c.get("/api/papers")).json()[0]["next_rebalance"] == payload[
            "next_rebalance"
        ]
