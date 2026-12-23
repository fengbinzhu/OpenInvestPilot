"""Renaming, deleting and restoring private strategies, and the list of own posts."""

from datetime import date

from oip.db import Paper, Project, Session
from sqlalchemy import select, update
from test_api import client, register
from test_chat import own


async def names(c):
    return [s["name"] for s in (await c.get("/api/strategies")).json() if s["mine"]]


async def test_rename_delete_and_restore():
    async with client() as c, client() as other:
        await register(c)
        await register(other)
        v = await own(c)
        url = "/api/strategies/" + v["id"]
        r = await c.patch(url, json={"name": "  New   name "})
        assert r.status_code == 200 and r.json()["name"] == "New name"
        assert (await c.patch(url, json={"name": "  "})).status_code == 400
        assert (await other.patch(url, json={"name": "x"})).status_code == 404

        run = {"start": "2025-03-03", "end": "2025-03-28", "params": {}}
        run["version_id"] = v["version_id"]
        job = (await c.post("/api/backtests", json=run)).json()["id"]
        assert (await other.post(url + "/delete")).status_code == 404
        assert (await c.post("/api/strategies/trend/delete")).status_code == 404
        assert (await c.post(url + "/delete")).status_code == 200
        assert (await c.post(url + "/delete")).status_code == 404

        assert await names(c) == []
        assert (await c.get(url)).status_code == 404
        code = f"/api/versions/{v['version_id']}/code"
        assert (await c.get(code)).status_code == 404
        assert (await c.post("/api/backtests", json=run)).status_code == 404
        done = (await c.get("/api/tasks", params={"state": "finished"})).json()
        assert [(i["id"], i["status"], i["strategy_id"]) for i in done["items"]] == [
            (job, "cancelled", None)
        ]
        gone = (await c.get("/api/strategies/deleted")).json()
        assert [(i["id"], i["name"]) for i in gone] == [(v["id"], "New name")]
        assert (await other.get("/api/strategies/deleted")).json() == []

        assert (await other.post(url + "/restore")).status_code == 404
        assert (await c.post(url + "/restore")).status_code == 200
        assert (await c.post(url + "/restore")).status_code == 404
        assert await names(c) == ["New name"]
        assert (await c.get(code)).status_code == 200


async def test_what_cannot_be_deleted():
    async with client() as c:
        await register(c)
        v = await own(c)
        url = "/api/strategies/" + v["id"]
        async with Session.begin() as db:
            owner = await db.scalar(select(Project.owner).where(Project.id == v["id"]))
            paper = Paper(owner=owner, version_id=v["version_id"], initial_cash=7000)
            paper.start = date(2025, 3, 3)
            db.add(paper)
        # The money would be stuck in a strategy that is gone.
        assert (await c.post(url + "/delete")).status_code == 409
        assert (await c.get(url)).status_code == 200
        async with Session.begin() as db:
            await db.execute(update(Paper).values(closed=Paper.start))
        assert (await c.post(url + "/delete")).status_code == 200

        v = await own(c)
        url = f"/api/versions/{v['version_id']}/publish"
        body = {"name": "Shown", "code_public": False}
        shown = (await c.post(url, json=body)).json()
        path = "/api/strategies/" + shown["id"]
        assert (await c.patch(path, json={"name": "Else"})).status_code == 404
        assert (await c.post(path + "/delete")).status_code == 404


async def test_own_posts():
    async with client() as a, client() as b:
        await register(a)
        await register(b)

        async def post(c, text, parent=None):
            body = {"text": text} | ({"parent_id": parent} if parent else {})
            return (await c.post("/api/posts", json=body)).json()["id"]

        async def mine(c, **params):
            r = await c.get("/api/posts/own", params=params)
            assert r.status_code == 200, r.text
            return r.json()

        first = await post(a, "First")
        theirs = await post(b, "Theirs")
        await post(a, "Answer", theirs)
        last = await post(a, "Last")
        await post(b, "Not mine", first)

        got = await mine(a)
        assert [i["id"] for i in got["items"]] == [last, first]
        assert got["next"] is None and got["items"][1]["replies"] == 1
        assert [i["id"] for i in (await mine(a, offset=1))["items"]] == [first]
        (reply,) = (await mine(a, replies="true"))["items"]
        assert reply["text"] == "Answer"
        assert (reply["parent"]["id"], reply["parent"]["text"]) == (theirs, "Theirs")
        await b.post(f"/api/posts/{theirs}/delete")
        assert (await mine(a, replies="true"))["items"] == []
        async with client() as guest:
            assert (await guest.get("/api/posts/own")).status_code == 401
