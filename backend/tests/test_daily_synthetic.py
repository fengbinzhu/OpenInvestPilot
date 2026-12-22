"""Synthetic settlements exercise both SQL backends and actual AKQuant workers."""

from datetime import date

import pytest
from oip.daily import process
from oip.data.synthetic import generate
from oip.db import Close, DailyLog, Paper, Session, User
from sqlalchemy import func, select, update
from test_api import client, register


def day(d):
    return f"2025-03-{d:02d}"


async def create(c, version, start, cash=200000):
    return await c.post(
        "/api/papers",
        json={"version_id": version, "initial_cash": cash, "start": start},
    )


async def test_synthetic_daily(tmp_path, monkeypatch):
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
                    Close.cash == 200000,
                )
            )
            signal = close.signal
            assert signal["rebalance"]
            item = signal["items"][0]
            assert item["side"] == "buy" and item["target_weight"] == pytest.approx(
                100 * 16.36 / 200000
            )
            assert item["weight_change"] == item["target_weight"]
            assert (await db.get(Paper, ids[1])).close_id == (
                await db.get(Paper, ids[2])
            ).close_id
        assert not first["signal"]["rebalance"]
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
                initial_cash=200000.0,
            )
            output = (await a.get("/api/papers/" + pid)).json()
            assert output["metrics"] == direct["metrics"]
            assert output["curve"] == direct["curve"]
            for d in range(3, 8):
                detail = (await a.get("/api/papers/" + pid + "?day=" + day(d))).json()
                assert detail["cash"] == direct["ledger"][day(d)]["cash"]
                assert detail["positions"] == direct["positions"][day(d)]
                assert detail["trades"] == [
                    t for t in direct["trades"] if t["date"] == day(d)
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
