"""One calculation at standard capital, two investments a thousand times apart."""

from datetime import date
from types import SimpleNamespace

import pytest
from oip import daily, participation
from oip.api import wallet
from oip.db import Paper, RebalanceMail, Session, Shared, User
from sqlalchemy import select, update
from test_api import client, register, relogin


def proportional(small, large, *keys):
    for k in keys:
        assert small[k] * 1000 == pytest.approx(large[k], abs=1e-8, rel=1e-12)


async def test_shared_execution_and_money(monkeypatch, example_investable):
    shares = example_investable * 0.95 / 16.70
    start = "2025-03-03"
    end = "2025-03-04"
    for key, value in {
        "OIP_REPLAY": "1",
        "OIP_USD_CNY": "7",
        "OIP_STANDARD_START": start,
        "OIP_TIME_START": start,
        "OIP_ASOF": "2025-03-10",
    }.items():
        monkeypatch.setenv(key, value)
    seen = []
    original = daily.prepare

    def count(v, first, cash, last, stamp):
        seen.append((v.id, first, cash, last))
        return original(v, first, cash, last, stamp)

    monkeypatch.setattr(daily, "prepare", count)
    async with client() as a, client() as b:
        entries = [await register(a), await register(b)]
        async with Session.begin() as db:
            for entry in entries:
                await db.execute(
                    update(User)
                    .where(User.username == entry["username"])
                    .values(is_admin=True, mail_subscription=entry["username"])
                )
        await relogin(a, entries[0])
        await relogin(b, entries[1])
        vid = (await a.get("/api/strategies/rotation")).json()["version_id"]
        keys = []
        for session, amount in ((a, 1000), (b, 1_000_000)):
            r = await session.post(
                "/api/papers",
                json={"version_id": vid, "amount": amount, "start": start},
            )
            assert r.status_code == 201
            assert r.json()["initial_cash"] == amount * 7
            keys.append(r.json()["id"])
        # Queue mail only. There is no mail process or remote provider.
        with monkeypatch.context() as settings:
            settings.setattr("oip.alerts.mail_enabled", lambda: True)
            assert await daily.process(end=end) == 1
        assert [x for x in seen if x[0] == vid] == [(vid, start, 10_000_000, end)]
        async with Session() as db:
            shared = await db.get(Shared, vid)
            assert shared.close_id
            assert [(await db.get(Paper, k)).close_id for k in keys] == [
                shared.close_id
            ] * 2
            mail = list(await db.scalars(select(RebalanceMail)))
            assert len(mail) == 2 and mail[0].items == mail[1].items
            digest = mail[0].items[0]
            assert set(digest) == {"id", "name", "buys", "sells", "instruments"}
            assert set(digest["instruments"]) == {"buy", "sell"}
            for labels in digest["instruments"].values():
                assert len(labels) == 1 and labels[0].startswith("Synthetic")
        notices = [(await s.get("/api/alerts")).json()["items"][0] for s in (a, b)]
        assert notices[0]["items"] == notices[1]["items"]
        assert (notices[0]["buys"], notices[0]["sells"]) == (1, 1)
        paths = [(a, "/api/papers/" + keys[0]), (b, "/api/papers/" + keys[1])]
        small, large = [(await s.get(path)).json() for s, path in paths]
        assert small["curve"] == large["curve"]
        assert small["metrics"]["full"] == large["metrics"]["full"]
        assert small["metrics"]["nav"] == large["metrics"]["nav"] != 1
        assert (
            small["snapshot"]["standard_cash"]
            == large["snapshot"]["standard_cash"]
            == 10_000_000
        )
        proportional(small, large, "cash")
        proportional(
            small["metrics"],
            large["metrics"],
            "initial_cash",
            "final_value",
            "total_fees",
            "total_slippage",
            "total_cost",
        )
        assert small["metrics"]["total_fees"] > 0
        assert small["signal"]["items"]
        for x, y in zip(
            small["signal"]["items"], large["signal"]["items"], strict=True
        ):
            proportional(x, y, "quantity_change")
            assert x["weight_change"] == y["weight_change"]
        for day in (start, end):
            low, high = [
                (await s.get(path + "?day=" + day)).json() for s, path in paths
            ]
            proportional(low, high, "cash")
            if day == end:
                assert low["positions"] and low["trades"]
                lots = low["trades"][0]["lots"]
                assert lots == pytest.approx(shares * 7000 / 10_000_000 / 100)
                assert 0 < lots % 1 < 1
            for x, y in zip(low["positions"], high["positions"], strict=True):
                proportional(x, y, "quantity")
                assert x["weight"] == y["weight"] and x["close"] == y["close"]
            for x, y in zip(low["trades"], high["trades"], strict=True):
                proportional(x, y, "quantity", "lots", "fee", "slippage")
                assert x["price"] == y["price"]

        async def check_wallet():
            for session, amount in ((a, 1000), (b, 1_000_000)):
                w = (await session.get("/api/portfolio")).json()
                pnl = amount * (small["metrics"]["nav"] - 1)
                assert (
                    w["total"] == round(1_000_000 + pnl, 2) == w["curve"][-1]["total"]
                )
                assert w["cash"] == 1_000_000 - amount
                assert w["pnl"] == round(pnl, 2) == w["contributions"][0]["pnl"]
                assert w["positions"][0]["quantity"] == pytest.approx(
                    shares * amount * 7 / 10_000_000
                )

        await check_wallet()
        returned = []
        for session, path in paths:
            quote = (await session.get("/api/papers")).json()[0]
            redemption = (await session.post(path + "/redeem")).json()
            assert redemption["proceeds"] == quote["returns"]
            returned.append(redemption["proceeds"])
            w = (await session.get("/api/portfolio")).json()
            assert w["cash"] == w["total"] == w["curve"][-1]["total"]
            assert w["pnl"] == round(redemption["proceeds"] - quote["amount"], 2)
            assert not w["positions"]
        assert abs(returned[0] - returned[1] / 1000) <= 0.00501
        transactions = [
            (await s.get("/api/portfolio/history?kind=trade")).json()["items"]
            for s in (a, b)
        ]
        assert [r["kind"] for r in transactions[0]] == ["sell", "buy"]
        for x, y in zip(*transactions, strict=True):
            proportional(x, y, "quantity", "fee", "value")
        for amount, rows, proceeds in zip(
            (1000, 1_000_000), transactions, returned, strict=True
        ):
            sale, buy = rows
            assert (
                round(
                    amount + sale["value"] - buy["value"] - sale["fee"] - buy["fee"], 2
                )
                == proceeds
            )

        # New investments each start on the next session and cannot rewrite history.
        before = (await a.get("/api/portfolio")).json()
        for amount in (1000, 2000):
            reply = await a.post(
                "/api/papers", json={"version_id": vid, "amount": amount}
            )
            assert reply.status_code == 201 and reply.json()["start"] == "2025-03-05"
        after = (await a.get("/api/portfolio")).json()
        assert after["waiting"] == 3000 and before["total"] == after["total"]
        assert before["curve"] == after["curve"]
        # Simulate a saturated publisher during a multi-day catch-up. Only
        # decoded files may be read again, never rerun the same combination.
        monkeypatch.setattr(daily.Batch, "CACHE_BYTES", 0)
        assert await daily.process(end="2025-03-10") == 4
        assert [x for x in seen if x[:2] == (vid, "2025-03-05")] == [
            (vid, "2025-03-05", 10_000_000, "2025-03-10")
        ]
        current = (await a.get("/api/portfolio")).json()
        assert current["curve"][:2] == before["curve"]
        assert (
            current["waiting"] == 0
            and current["total"] == current["curve"][-1]["total"]
        )


def test_sub_lot_precision():
    trade = {"lots": 1, "quantity": 100, "fee": 5, "slippage": 1}
    (scaled,) = participation.trades([trade], 7000 / 10_000_000)
    assert 0 < scaled["lots"] < 1
    assert scaled == pytest.approx(
        {"lots": 0.0007, "quantity": 0.07, "fee": 0.0035, "slippage": 0.0007}
    )


def test_corporate_action_does_not_double_the_cost(monkeypatch):
    # Buy ten units before a two-for-one split, then sell half of the new shares.
    day = "2025-03-06"
    close = SimpleNamespace(
        day=date.fromisoformat(day),
        series_ref="test",
        metrics={},
        snapshot={
            "engine": {
                "slippage": {"value": 0},
                "stamp_tax_rate": 0,
                "commission_rate": 0,
            }
        },
    )
    data = {
        "curve": [{"date": day, "nav": 1}],
        "trades": [
            {
                "date": "2025-03-03",
                "symbol": "X",
                "quantity": 10,
                "price": 20,
                "adjustment": 1,
                "fee": 2,
                "side": "buy",
            },
            {
                "date": day,
                "symbol": "X",
                "quantity": 10,
                "price": 11,
                "adjustment": 2,
                "fee": 1,
                "side": "sell",
            },
        ],
        "positions": {day: [{"symbol": "X", "quantity": 10, "close": 11}]},
        "snapshot": {"names": {}},
    }
    monkeypatch.setattr(wallet, "read", lambda ref, key: data[key])
    book = wallet.extract(close)
    assert book["positions"][0]["cost"] == 101
    assert book["realized"]["X"] == 8
