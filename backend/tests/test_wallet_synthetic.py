"""The simulated account: funding, selling, daily totals and combined positions."""

import asyncio
from datetime import date

import pytest
from oip.daily import process
from oip.data.synthetic import generate
from oip.db import Paper, Session, User, Wallet
from sqlalchemy import select, update
from test_api import client, register, relogin


def day(d):
    return f"2025-03-{d:02d}"


@pytest.fixture
def market(tmp_path, monkeypatch):
    folder = tmp_path / "synthetic"
    generate(folder)
    monkeypatch.setenv("OIP_DATA_DIR", str(folder))
    monkeypatch.setenv("OIP_STANDARD_START", day(3))
    monkeypatch.setenv("OIP_TIME_START", day(3))
    monkeypatch.setenv("OIP_ASOF", day(14))
    monkeypatch.setenv("OIP_REPLAY", "1")
    monkeypatch.setenv("OIP_USD_CNY", "7")


async def promote(browser, creds):
    async with Session.begin() as db:
        await db.execute(
            update(User).where(User.username == creds["username"]).values(is_admin=True)
        )
    await relogin(browser, creds)


async def versions(c):
    found = [
        (await c.get("/api/strategies/" + k)).json() for k in ("trend", "rotation")
    ]
    return [v["version_id"] for v in found]


async def account(c):
    r = await c.get("/api/portfolio")
    assert r.status_code == 200, r.text
    return r.json()


async def invest(c, version, amount, **extra):
    body = {"version_id": version, "amount": amount, **extra}
    return await c.post("/api/papers", json=body)


async def test_account_lifecycle(market):
    async with client() as a, client() as b, client() as guest:
        await promote(a, await register(a))
        await register(b)
        assert (await guest.get("/api/portfolio")).status_code == 401
        new = await account(a)
        assert new["total"] == new["cash"] == new["initial"] == 1_000_000
        assert new["currency"] == "USD" and not new["curve"] and not new["positions"]

        trend, rotation = await versions(a)
        assert await process(end=day(10)) >= 1
        assert (await invest(a, trend, 999.99)).status_code == 400
        assert (await invest(a, trend, 2000.001)).status_code == 400
        assert (await invest(a, trend, 1_000_000.01)).status_code == 409
        first = (await invest(a, trend, 200_000, start=day(3))).json()
        second = (await invest(a, rotation, 100_000, start=day(5))).json()
        assert first["initial_cash"] == 1_400_000 and first["value"] == 200_000
        waiting = await account(a)
        assert waiting["cash"] == 700_000 and waiting["waiting"] == 300_000
        assert waiting["total"] == 1_000_000 and waiting["pnl"] == 0
        await process(only_accounts=True)

        got = await account(a)
        rows = {p["id"]: p for p in (await a.get("/api/papers")).json()}
        value = sum(p["value"] for p in rows.values())
        assert got["waiting"] == 0 and got["cash"] == 700_000
        assert got["total"] == pytest.approx(700_000 + value, abs=0.02)
        assert got["curve"][0]["date"] == day(3)
        assert got["curve"][-1] == {"date": day(10), "total": got["total"]}
        # Every day equals the starting money plus the profit of what had started.
        curves = [
            (amount, {p["date"]: p["nav"] for p in detail["curve"]})
            for amount, detail in [
                (200_000, (await a.get("/api/papers/" + first["id"])).json()),
                (100_000, (await a.get("/api/papers/" + second["id"])).json()),
            ]
        ]
        for point in got["curve"]:
            profit = sum(n * (c.get(point["date"], 1) - 1) for n, c in curves)
            assert point["total"] == pytest.approx(1_000_000 + profit, abs=0.01)
        held = {}
        for id in rows:
            detail = await a.get(f"/api/papers/{id}?day={day(10)}")
            for p in detail.json()["positions"]:
                held[p["symbol"]] = held.get(p["symbol"], 0) + p["quantity"]
        assert held and {p["symbol"]: p["quantity"] for p in got["positions"]} == held
        assert sum(p["value"] for p in got["positions"]) <= got["invested"]
        # Profit by share adds up to the profit of the account.
        assert sum(s["pnl"] for s in got["symbols"]) == pytest.approx(
            got["pnl"], abs=0.1
        )

        log = (await a.get("/api/portfolio/history?limit=200")).json()
        kinds = [i["kind"] for i in log["items"]]
        assert kinds.count("invest") == 2 and "buy" in kinds
        assert log["total"] == len(kinds)
        days = [i["date"] for i in log["items"]]
        assert days == sorted(days, reverse=True)
        money = (await a.get("/api/portfolio/history?kind=cash&limit=1")).json()
        assert money["total"] == 2 and len(money["items"]) == 1

        url = "/api/portfolio/history?kind=pnl"
        assert (await guest.get(url)).status_code == 401
        assert not (await b.get(url)).json()["items"]
        assert (await b.get(url + "&day=" + day(5))).status_code == 404
        grid = (await a.get(url)).json()
        assert day(8) not in grid["sessions"] and day(3) in grid["sessions"]
        assert [i["total"] for i in grid["items"]] == [i["total"] for i in got["curve"]]
        previous = got["initial"]
        for i in grid["items"]:
            assert i["pnl"] == round(i["total"] - previous, 2)
            assert i["rate"] == pytest.approx(i["pnl"] / previous)
            split = (await a.get(url + "&day=" + i["date"])).json()
            assert round(sum(x["pnl"] for x in split["items"]), 2) == i["pnl"]
            previous = i["total"]
        assert round(sum(i["pnl"] for i in grid["items"]), 2) == got["pnl"]

        # Others neither see nor sell it.
        url = f"/api/papers/{first['id']}/redeem"
        assert (await b.post(url)).status_code == 404
        assert (await account(b))["total"] == 1_000_000
        sold = (await a.post(url)).json()
        assert sold["closed"] == day(10)
        assert sold["proceeds"] == rows[first["id"]]["returns"]
        assert 0 < sold["proceeds"] <= rows[first["id"]]["value"]
        assert (await a.post(url)).status_code == 409
        after = await account(a)
        closed_grid = (await a.get("/api/portfolio/history?kind=pnl")).json()
        assert round(sum(i["pnl"] for i in closed_grid["items"]), 2) == after["pnl"]
        assert after["cash"] == pytest.approx(700_000 + sold["proceeds"], abs=0.001)
        assert after["curve"][-1]["total"] == pytest.approx(after["total"], abs=0.02)
        # The costs of selling are part of the profit by share and of the history.
        assert sum(s["pnl"] for s in after["symbols"]) == pytest.approx(
            after["pnl"], abs=0.1
        )
        trades = (await a.get("/api/portfolio/history?kind=trade&limit=200")).json()
        mine = [i for i in trades["items"] if i["paper"] == first["id"]]
        flow = sum(
            (1 if i["kind"] == "sell" else -1) * i["value"] - i["fee"] for i in mine
        )
        assert flow == pytest.approx(sold["proceeds"] - 200_000, abs=0.1)

        # A sold investment no longer moves, the other one does.
        assert await process(end=day(11)) == 1
        rows = {p["id"]: p for p in (await a.get("/api/papers")).json()}
        assert rows[first["id"]]["asof"] == day(10)
        assert rows[first["id"]]["value"] == sold["proceeds"]
        assert not rows[first["id"]]["frozen"]
        assert rows[second["id"]]["asof"] == day(11)
        last = await account(a)
        assert last["curve"][-1] == {"date": day(11), "total": last["total"]}

        # An order that has not started gives all its money back.
        later = (await invest(a, trend, 50_000)).json()
        assert later["start"] == day(12)
        back = (await a.post(f"/api/papers/{later['id']}/redeem")).json()
        assert back["proceeds"] == 50_000
        assert (await account(a))["cash"] == last["cash"]
        assert await process(end=day(12)) == 1
        items = (await a.get("/api/portfolio/history?kind=cash")).json()["items"]
        assert sorted(i["kind"] for i in items) == [
            "cancel",
            "invest",
            "invest",
            "invest",
            "redeem",
        ]


def test_calendar_month_boundary_and_zero_denominator(market):
    from types import SimpleNamespace

    from oip.api.wallet import profit_history

    receipt = SimpleNamespace(id="a", name="A", amount=10000, closed=None)
    series = {
        "days": ["2025-03-28", "2025-03-31", "2025-04-01", "2025-04-02"],
        "nav": [1, 0, 0.5, 1.5],
    }
    grid = profit_history(100, [(receipt, receipt, None, receipt)], {"a": series})[
        "items"
    ]
    assert [x["pnl"] for x in grid] == [0, -100, 50, 100]
    assert grid[0]["rate"] == 0 and grid[2]["rate"] is None
    assert sum(x["pnl"] for x in grid if x["date"].startswith("2025-04")) == 150
    assert sum(x["pnl"] for x in grid) == grid[-1]["total"] - 100


def test_missing_documents():
    """An investment without a result yet joins to nothing."""
    from oip.db import ExactDocument
    from sqlalchemy.dialects import mysql, sqlite

    for dialect in (mysql.dialect(), sqlite.dialect()):
        assert ExactDocument().process_result_value(None, dialect) is None
    assert ExactDocument().process_result_value("[1]", mysql.dialect()) == [1]


async def test_cash_is_spent_once(market):
    async with client() as a:
        await register(a)
        trend, _ = await versions(a)
        await process(end=day(10))
        answers = await asyncio.gather(*(invest(a, trend, 400_000) for _ in range(4)))
        codes = sorted(r.status_code for r in answers)
        assert codes == [201, 201, 409, 409]
        assert (await account(a))["cash"] == 200_000


async def test_earlier_accounts_move_in(market):
    async with client() as a:
        creds = await register(a)
        trend, _ = await versions(a)
        async with Session.begin() as db:
            owner = await db.scalar(
                select(User.id).where(User.username == creds["username"])
            )
            for yuan in (1_400_000, 6_300_000, 700_000):
                db.add(
                    Paper(
                        owner=owner,
                        version_id=trend,
                        start=date(2025, 3, 3),
                        initial_cash=yuan,
                    )
                )
        found = await asyncio.gather(account(a), account(a))
        rows = (await a.get("/api/papers")).json()
        got = {p["initial_cash"]: p["amount"] for p in rows}
        # Whatever does not fit in the money left stays outside the account.
        spent = sum(v or 0 for v in got.values())
        assert 0 < spent <= 1_000_000 and None in got.values()
        assert all(f["cash"] == 1_000_000 - spent for f in found)
        async with Session() as db:
            assert (await db.get(Wallet, owner)).cash == (1_000_000 - spent) * 100


async def test_sold_receipt_survives_purge(market):
    from oip.api.wallet import loaded
    from oip.db import Project, now

    async with client() as a:
        await promote(a, await register(a))
        v = (await a.post("/api/strategies/rotation/copy")).json()
        url = "/api/strategies/" + v["id"]
        await process(end=day(14))
        investment = (await invest(a, v["version_id"], 100000, start=day(3))).json()
        await process(only_accounts=True)
        async with Session.begin() as db:
            await db.execute(
                update(Project).where(Project.id == v["id"]).values(deleted=now())
            )
        assert (await a.post(url + "/purge")).status_code == 409
        assert (
            await a.post("/api/papers/" + investment["id"] + "/redeem")
        ).status_code == 200

        async def history():
            return [await account(a)] + [
                (await a.get("/api/portfolio/history" + query)).json()
                for query in (
                    "",
                    "?kind=trade",
                    "?kind=pnl",
                    "?kind=pnl&day=" + day(14),
                )
            ]

        before = await history()
        assert before[2]["items"] and before[4]["items"]
        assert (await a.post(url + "/purge")).status_code == 200
        loaded.clear()
        assert await history() == before
        assert (await a.get("/api/papers")).json() == []
        assert (await a.get(url)).status_code == 404
