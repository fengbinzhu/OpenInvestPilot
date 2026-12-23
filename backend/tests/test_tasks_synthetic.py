import asyncio

from oip import worker
from oip.db import Job, Result, Session, Version
from oip.projects import TEMPLATE
from sqlalchemy import update
from test_api import client, register
from test_chat import own


async def drain():
    while await worker.once():
        pass


async def test_tasks_and_cancelling(monkeypatch):
    await drain()
    async with client() as c, client() as other:
        await register(c)
        await register(other)
        v = (await c.get("/api/strategies/trend")).json()
        body = {
            "version_id": v["version_id"],
            "start": "2025-03-03",
            "end": "2025-03-20",
            "params": v["params"],
        }
        ids = [
            (await c.post("/api/backtests", json=body)).json()["id"] for _ in range(3)
        ]
        page = (await c.get("/api/tasks")).json()
        assert [i["id"] for i in page["items"]] == ids[::-1] and page["active"] == 3
        assert [i["position"] for i in page["items"]] == [3, 2, 1]
        assert page["items"][0]["kind"] == "backtest" and page["items"][0]["name"]
        assert (await c.get("/api/alerts")).json()["active"] == 3
        assert (await other.get("/api/tasks")).json()["items"] == []
        assert (await other.post(f"/api/tasks/{ids[0]}/cancel")).status_code == 404
        r = await other.get("/api/tasks", params={"before": ids[0]})
        assert r.status_code == 404
        assert (await c.post(f"/api/tasks/{ids[1]}/cancel")).status_code == 200

        # A running backtest is stopped, not only hidden.
        stopped = asyncio.Event()

        async def endless(*args):
            try:
                await asyncio.sleep(60)
            finally:
                stopped.set()

        with monkeypatch.context() as m:
            m.setattr(worker, "execute", endless)
            turn = asyncio.create_task(worker.once())
            while (await c.get(f"/api/backtests/{ids[0]}")).json()["status"] == (
                "queued"
            ):
                await asyncio.sleep(0.05)
            assert (await c.post(f"/api/tasks/{ids[0]}/cancel")).status_code == 200
            assert await asyncio.wait_for(turn, 10)
        assert stopped.is_set()
        await drain()
        done = (await c.get("/api/tasks", params={"state": "finished"})).json()
        assert [i["status"] for i in done["items"]] == [
            "succeeded",
            "cancelled",
            "cancelled",
        ]
        assert done["active"] == 0 and done["items"][0]["metrics"]
        assert (await c.post(f"/api/tasks/{ids[2]}/cancel")).status_code == 404
        r = await c.get("/api/tasks", params={"state": "finished", "before": ids[2]})
        assert [i["id"] for i in r.json()["items"]] == [ids[1], ids[0]]
        async with Session() as db:
            assert not await db.get(Result, ids[0])
            assert (await db.get(Job, ids[0])).slot is None


async def test_editing_ends_the_template_mark():
    async with client() as c:
        await register(c)
        copy = await own(c)
        async with Session.begin() as db:
            await db.execute(
                update(Version)
                .where(Version.id == copy["version_id"])
                .values(placeholder=True, summary=TEMPLATE)
            )
        code = (await c.get(f"/api/versions/{copy['version_id']}/code")).json()["code"]
        url = "/api/versions/{}/edit"
        same = await c.post(
            url.format(copy["version_id"]), json={"code": code, "note": "Same"}
        )
        if same.status_code == 201:
            assert same.json()["placeholder"]
            copy = same.json()
        new = await c.post(
            url.format(copy["version_id"]),
            json={"code": code + "\n# Mine\n", "note": "Edited"},
        )
        assert new.status_code == 201, new.text
        assert new.json()["placeholder"] is False and not new.json()["summary"]
