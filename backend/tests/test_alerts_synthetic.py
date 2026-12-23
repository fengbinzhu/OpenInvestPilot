from datetime import date

from oip.alerts import changes, rebalanced
from oip.db import Alert, Close, Follow, Paper, Session, User
from sqlalchemy import select
from test_api import client, register


def item(symbol, now, target):
    return {
        "symbol": symbol,
        "name": symbol,
        "side": "buy" if target > now else "sell" if target < now else "hold",
        "current_weight": now,
        "target_weight": target,
        "weight_change": target - now,
    }


def test_changes():
    signal = {
        "items": [
            item("a", 0, 0.2),
            item("b", 0.3, 0),
            item("c", 0.1, 0.1),
            item("d", 0.1, 0.101),
        ]
    }
    found = changes(signal)
    assert (found["buys"], found["sells"]) == (1, 1)
    assert [i["symbol"] for i in found["items"]] == ["b", "a"]


async def test_rebalance_notices():
    day = date(2025, 3, 27)

    def close(items):
        return Close(day=day, signal={"asof": str(day), "items": items})

    async with client() as c, client() as other, client() as quiet, client() as none:
        for x in (c, other, quiet, none):
            await register(x)
        v = (await c.get("/api/strategies/trend")).json()
        for x in (c, other, quiet):
            await x.post(f"/api/strategies/{v['id']}/follow", json={"following": True})
        r = await quiet.post("/api/me/alerts", json={"enabled": False})
        assert r.status_code == 200
        async with Session.begin() as db:
            name = (await c.get("/api/me")).json()["username"]
            owner = await db.scalar(select(User.id).where(User.username == name))
            paper = Paper(
                owner=owner, version_id=v["version_id"], start=day, initial_cash=1000
            )
            db.add(paper)
            await db.flush()
            links = [
                (None, v["version_id"], "shared"),
                (paper.id, v["version_id"], "own"),
            ]
            closes = {
                "shared": close([item("a", 0, 0.2)]),
                "own": close([item("a", 0.1, 0.4)]),
                "second": close([item("a", 0.4, 0), item("b", 0, 0.4)]),
            }
            for _ in range(2):  # A repeated run of the same day
                await rebalanced(db, day, closes, links)
            # Two investments in one strategy share the notice, which names both.
            twin = Paper(
                owner=owner, version_id=v["version_id"], start=day, initial_cash=1000
            )
            db.add(twin)
            await db.flush()
            closes = {
                k: Close(day=date(2025, 3, 26), signal=c.signal)
                for k, c in closes.items()
            }
            links.append((twin.id, v["version_id"], "second"))
            await rebalanced(db, date(2025, 3, 26), closes, links)
            still = {"shared": close([item("a", 0.2, 0.2)])}
            await rebalanced(db, date(2025, 3, 28), still, links[:1])
            assert await db.scalar(
                select(Follow.user_id).where(Follow.user_id == owner)
            )
        mine = (await c.get("/api/alerts")).json()
        assert mine["unread"] == 2 and mine["enabled"] and not mine["more"]
        both = mine["items"].pop(0)
        assert both["count"] == 2
        assert [(p["buys"], p["sells"]) for p in both["papers"]] == [(1, 0), (1, 1)]
        # The paper account shows its own holdings, not those of the shared result.
        assert mine["items"][0]["account"] is True
        assert mine["items"][0]["items"][0]["target_weight"] == 0.4
        theirs = (await other.get("/api/alerts")).json()
        assert theirs["unread"] == 2 and theirs["items"][0]["account"] is False
        assert (await quiet.get("/api/alerts")).json()["items"] == []
        assert (await none.get("/api/alerts")).json()["items"] == []


async def test_older_notices_stay_unread():
    async with client() as c:
        await register(c)
        me = (await c.get("/api/me")).json()["username"]
        async with Session.begin() as db:
            owner = await db.scalar(select(User.id).where(User.username == me))
            for n in range(60):
                data = {"day": "2025-03-27", "account": False, "items": []}
                db.add(
                    Alert(
                        owner=owner,
                        key=str(n),
                        kind="rebalance",
                        strategy_id="trend",
                        data=data,
                    )
                )
        page = (await c.get("/api/alerts")).json()
        assert page["unread"] == 60 and page["more"] and len(page["items"]) == 50
        ids = [i["id"] for i in page["items"]]
        await c.post("/api/alerts/read", json={"ids": ids})
        rest = (await c.get("/api/alerts", params={"before": ids[-1]})).json()
        assert rest["unread"] == len(rest["items"]) == 10 and not rest["more"]
        assert not {i["id"] for i in rest["items"]} & set(ids)
        listed = (await c.get("/api/alerts", params={"unread": "true"})).json()
        assert [i["id"] for i in listed["items"]] == [i["id"] for i in rest["items"]]
        again = {"ids": ids[:2], "seen": False}
        assert (await c.post("/api/alerts/read", json=again)).json()["changed"] == 2
        assert (await c.get("/api/alerts")).json()["unread"] == 12
        none = (await c.get("/api/alerts", params={"kind": "evolve"})).json()
        assert none["items"] == [] and none["unread"] == 12
        assert (await c.post("/api/alerts/read", json={})).status_code == 400
        async with client() as other:
            await register(other)
            r = await other.post("/api/alerts/read", json={"ids": ids})
            assert r.json()["changed"] == 0
        await c.post("/api/alerts/read", json={"upto": ids[0]})
        assert (await c.get("/api/alerts")).json()["unread"] == 0
