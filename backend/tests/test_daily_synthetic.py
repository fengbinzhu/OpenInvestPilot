"""Synthetic settlements exercise both SQL backends and actual aqtrader workers."""

from datetime import date

import pytest
from oip.daily import process
from oip.data.synthetic import generate
from oip.db import Close, DailyLog, Paper, Session, User
from oip.metrics import period
from sqlalchemy import func, select, update
from test_api import client, register, relogin


def day(d):
    return f"2025-03-{d:02d}"


async def create(c, version, start, cash=200000):
    return await c.post(
        "/api/papers",
        json={"version_id": version, "amount": cash, "start": start},
    )


async def test_synthetic_daily(tmp_path, monkeypatch, example_investable):
    market = tmp_path / "synthetic"
    generate(market)
    monkeypatch.setenv("OIP_DATA_DIR", str(market))
    monkeypatch.setenv("OIP_STANDARD_START", day(3))
    monkeypatch.setenv("OIP_TIME_START", day(3))
    monkeypatch.setenv("OIP_ASOF", day(7))
    async with client() as a, client() as b, client() as guest:
        creds = await register(a)
        await register(b)
        url = "/api/strategies/"
        rotation = (await guest.get(url + "rotation")).json()
        trend = (await guest.get(url + "trend")).json()
        assert (
            await a.post(url + "rotation/follow", json={"following": True})
        ).status_code == 200
        assert (await a.get(url + "rotation")).json()["following"]
        assert not (await b.get(url + "rotation")).json()["following"]
        clone = (await a.post(url + "trend/copy")).json()
        assert (
            await b.post(url + clone["id"] + "/follow", json={"following": True})
        ).status_code == 404
        assert (await create(b, clone["version_id"], day(3))).status_code == 404
        assert (await create(a, trend["version_id"], day(3))).status_code == 403
        monkeypatch.setenv("OIP_REPLAY", "1")
        assert (await create(b, trend["version_id"], day(3))).status_code == 403
        async with Session.begin() as db:
            await db.execute(
                update(User)
                .where(User.username == creds["username"])
                .values(is_admin=True)
            )
        await relogin(a, creds)
        assert (await create(a, trend["version_id"], day(1))).status_code == 400
        ids = []
        for v in (trend, rotation, rotation):
            r = await create(a, v["version_id"], day(3))
            assert r.status_code == 201, r.text
            ids.append(r.json()["id"])
        assert (await b.get("/api/papers")).json() == []
        assert (await guest.get("/api/papers/" + ids[0])).status_code == 401
        assert (await b.get("/api/papers/" + ids[0])).status_code == 404
        assert await process(day(3), day(4)) == 2
        notes = (await a.get("/api/alerts")).json()["items"]
        found = [n for n in notes if n["strategy_id"] == "rotation"]
        # Two accounts and a follow of the same strategy give one notice.
        assert [(n["day"], n["account"]) for n in found] == [
            (day(4), True),
            (day(3), True),
        ]
        assert [(n["buys"], n["sells"], n["count"]) for n in found] == [
            (1, 1, 2),
            (1, 0, 2),
        ]
        assert (await b.get("/api/alerts")).json()["items"] == []
        public = url + "rotation/shared"
        first = (await guest.get(public)).json()
        assert first["snapshot"]["pythonhashseed"] == "0"
        assert first["snapshot"]["end"] == day(4)
        assert first["trade_days"] and max(first["trade_days"]) <= day(4)
        assert (await guest.get(public + "?day=" + day(5))).status_code == 404
        async with Session() as db:
            close = await db.scalar(
                select(Close).where(
                    Close.day == date.fromisoformat(day(3)),
                    Close.version_id == rotation["version_id"],
                    Close.cash == 10_000_000,
                )
            )
            signal = close.signal
            assert signal["rebalance"]
            item = signal["items"][0]
            shares = example_investable * 0.95 / 16.70
            assert item["quantity_change"] == shares
            assert item["side"] == "buy" and item["target_weight"] == pytest.approx(
                shares * 16.70 / 10_000_000
            )
            assert item["weight_change"] == item["target_weight"]
            assert (await db.get(Paper, ids[1])).close_id == (
                await db.get(Paper, ids[2])
            ).close_id
        assert first["signal"]["rebalance"]
        assert [r["side"] for r in first["signal"]["items"]] == ["buy", "sell"]
        # An exit submitted at today's close is for the following open.
        # A buy without the matching exit would double the intended exposure.
        buy, sell = first["signal"]["items"]
        assert sell["quantity_change"] == -shares
        assert sell["target_weight"] == pytest.approx(0)
        assert buy["target_weight"] == pytest.approx(
            example_investable * 0.95 / 10_000_000
        )
        # An incomplete OHLC row must also block the batch before publishing.
        stock = market / "CN/sh.600000.synthetic.csv"
        original = stock.read_text()
        stock.write_text(
            "\n".join(
                day(5) + ",,," if row.startswith(day(5)) else row
                for row in original.splitlines()
            )
        )
        assert await process(end=day(7)) == 0
        assert (await guest.get(public)).json() == first
        stock.write_text(original)
        index = market / "CN_index/sh.000300.synthetic.csv"
        text = index.read_text()
        index.write_text(
            "\n".join(line for line in text.splitlines() if not line.startswith(day(5)))
        )
        assert await process(end=day(7)) == 0
        assert (await guest.get(public)).json() == first
        feed = (await guest.get("/api/daily")).json()
        assert feed["pending"] == day(5) and feed["asof"] == day(4)
        index.write_text(text)
        assert await process(end=day(7)) == 3
        feed = (await guest.get("/api/daily")).json()
        assert feed["pending"] is None and feed["asof"] == day(7)
        results = (await a.get("/api/papers")).json()
        assert len(results) == 3
        async with Session() as db:
            logs = list(await db.scalars(select(DailyLog).order_by(DailyLog.id)))
            assert len(logs) == 27 and logs[10].status == "pending"
            assert [r.step for r in logs[-5:]] == [
                "check",
                "official",
                "accounts",
                "signals",
                "publish",
            ]
            assert all(r.seconds >= 0 for r in logs)
            count = await db.scalar(select(func.count(Close.id)))
        assert await process(end=day(7)) == 1
        assert results == (await a.get("/api/papers")).json()
        async with Session() as db:
            assert await db.scalar(select(func.count(Close.id))) == count
        from oip.cli import backtest
        from oip.config import ROOT

        for name, pid in zip(["trend", "rotation"], ids[:2]):
            _, direct = backtest(
                ROOT / "backend/examples" / name,
                day(3),
                day(7),
                daily=True,
                initial_cash=10_000_000.0,
            )
            output = (await a.get("/api/papers/" + pid)).json()
            # Independent projection for a 200,000 yuan investment.
            fraction = 200_000 / 10_000_000
            expected = direct["metrics"].copy()
            for key in (
                "initial_cash",
                "final_value",
                "total_fees",
                "total_slippage",
                "total_cost",
            ):
                expected[key] *= fraction
            expected["fees"] = dict(
                expected["fees"],
                min_commission=expected["fees"]["min_commission"] * fraction,
            )
            assert output["metrics"] == expected
            assert output["curve"] == direct["curve"]
            path = f"/api/papers/{pid}?start={day(4)}"
            assert (await a.get(path)).json() == {"range": period(direct["curve"][1:])}
            assert (await b.get(path)).status_code == 404
            assert (await guest.get(path)).status_code == 401
            for d in range(3, 8):
                detail = (await a.get("/api/papers/" + pid + "?day=" + day(d))).json()
                assert detail["cash"] == direct["ledger"][day(d)]["cash"] * fraction
                assert detail["positions"] == [
                    dict(row, quantity=row["quantity"] * fraction)
                    for row in direct["positions"][day(d)]
                ]
                assert detail["trades"] == [
                    dict(
                        t,
                        **{
                            key: t[key] * fraction
                            for key in ("fee", "slippage", "lots", "quantity")
                        },
                    )
                    for t in direct["trades"]
                    if t["date"] == day(d)
                ]
        admin = url + "rotation/profile"
        fields = {
            "name": "Synthetic",
            "summary": "Synthetic description",
            "oos_start": None,
            "profile_draft": True,
        }
        assert (await b.patch(admin, json=fields)).status_code == 403
        async with Session.begin() as db:
            await db.execute(
                update(User)
                .where(User.username == creds["username"])
                .values(is_admin=True)
            )
        await relogin(a, creds)
        assert (await a.patch(admin, json=fields)).status_code == 200
        assert (await guest.get(url + "rotation")).json()["profile_draft"]
        assert (await a.patch(admin, json={"oos_start": day(4)})).status_code == 200
        assert (await guest.get(public)).json()["metrics"]["oos_start"] == day(4)
        assert (await guest.get(url + "rotation")).json()["shared"]["metrics"]["oos"][
            "observations"
        ] == 3
        assert (
            await a.post(url + "rotation/follow", json={"following": False})
        ).status_code == 200
        assert not (await a.get(url + "rotation")).json()["following"]
        # Keep later tests independent of the edited display metadata.
        await a.patch(admin, json={k: rotation[k] for k in fields})


async def test_failed_strategy_is_isolated(tmp_path, monkeypatch):
    """A broken strategy keeps its last result while the others move on."""
    from oip import daily

    market = tmp_path / "synthetic"
    generate(market)
    monkeypatch.setenv("OIP_DATA_DIR", str(market))
    monkeypatch.setenv("OIP_STANDARD_START", day(3))
    monkeypatch.setenv("OIP_TIME_START", day(3))
    monkeypatch.setenv("OIP_ASOF", day(13))
    monkeypatch.setenv("OIP_REPLAY", "1")
    original = daily.prepare
    async with client() as a:
        creds = await register(a)
        async with Session.begin() as db:
            await db.execute(
                update(User)
                .where(User.username == creds["username"])
                .values(is_admin=True)
            )
        await relogin(a, creds)
        trend = (await a.get("/api/strategies/trend")).json()["version_id"]
        rotation = (await a.get("/api/strategies/rotation")).json()["version_id"]
        assert await process(end=day(10)) >= 1
        old = (await create(a, trend, day(3))).json()["id"]
        good = (await create(a, rotation, day(3))).json()["id"]
        await process(only_accounts=True)

        def prepare(version, *args):
            if version.id == trend:
                raise ValueError("IndexError")
            return original(version, *args)

        async def papers():
            return {p["id"]: p for p in (await a.get("/api/papers")).json()}

        monkeypatch.setattr(daily, "prepare", prepare)
        assert await process(end=day(11)) == 1
        assert (await a.get("/api/daily")).json()["asof"] == day(11)
        shared = "/api/strategies/{}/shared"
        ends = [
            (await a.get(shared.format(k))).json()["snapshot"]["end"]
            for k in ("trend", "rotation")
        ]
        assert ends == [day(10), day(11)]
        found = await papers()
        assert found[old]["asof"] == day(10) and "last result" in found[old]["error"]
        assert found[good]["asof"] == day(11) and found[good]["error"] is None
        async with Session() as db:
            failed = list(
                await db.scalars(select(DailyLog).where(DailyLog.status == "failed"))
            )
        assert [r.step for r in failed] == ["official", "accounts"]
        assert all(trend in r.error and "IndexError" in r.error for r in failed)

        # A new account of the broken strategy does not stop another new account.
        bad = (await create(a, trend, day(4))).json()["id"]
        fine = (await create(a, rotation, day(4))).json()["id"]
        await process(only_accounts=True)
        found = await papers()
        assert found[bad]["error"] and not found[bad]["asof"]
        assert found[fine]["asof"] == day(11) and found[fine]["error"] is None

        # With no new session, the next poll still repairs the stale accounts.
        monkeypatch.setattr(daily, "prepare", original)
        monkeypatch.setattr(daily, "due", lambda market: day(11))
        assert await process(watch=True) == 1
        found = await papers()
        assert all(
            found[k]["asof"] == day(11) and not found[k]["error"]
            for k in (old, good, bad, fine)
        )
        assert (await a.get(shared.format("trend"))).json()["snapshot"]["end"] == day(
            11
        )
        assert await process(watch=True) == 0

        # When nothing can be calculated the day is not published at all.
        def broken(*args):
            raise OSError("no workers")

        monkeypatch.setattr(daily, "prepare", broken)
        with pytest.raises(RuntimeError):
            await process(end=day(12))
        feed = (await a.get("/api/daily")).json()
        assert feed["asof"] == day(11) and feed["pending"] == day(12)

        # The next successful day catches up and clears the message.
        monkeypatch.setattr(daily, "prepare", original)
        assert await process(end=day(12)) == 1
        found = await papers()
        assert {found[i]["asof"] for i in (old, good, bad, fine)} == {day(12)}
        assert not any(found[i]["error"] for i in (old, good, bad, fine))
