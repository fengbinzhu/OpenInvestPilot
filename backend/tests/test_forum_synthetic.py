from datetime import timedelta

from oip.db import Post, Project, Session, User, now
from sqlalchemy import select, update
from test_api import client, register


async def test_forum():
    async with client() as a, client() as b, client() as guest:
        name = (await register(a))["username"]
        await register(b)
        async with Session.begin() as db:
            await db.execute(
                update(Project).where(Project.official).values(hidden=False)
            )
            official = await db.scalar(select(Project).where(Project.official))
        text = f"Look at @{official.name} <b>now</b>"
        post = {"text": text, "strategies": [official.id]}

        assert (await guest.post("/api/posts", json=post)).status_code == 401
        assert (await a.post("/api/posts", json=post)).status_code == 403
        for bad in ("  ", "12", "a", "Bob<b>", "x\u202ey"):
            assert (await a.post("/api/me/name", json={"name": bad})).status_code == 400
        saved = await a.post("/api/me/name", json={"name": " 张  三 "})
        assert saved.json()["name"] == "张 三"
        assert (await a.get("/api/me")).json()["name"] == "张 三"
        await b.post("/api/me/name", json={"name": "Li Si"})

        made = await a.post("/api/posts", json=post)
        assert made.status_code == 201
        id = made.json()["id"]
        for bad in (
            {"text": "  "},
            {"text": "no mention", "strategies": [official.id]},
            {"text": "@x", "strategies": ["x"]},
        ):
            assert (await a.post("/api/posts", json=bad)).status_code == 400
        reply = {"text": "Agreed", "parent_id": id}
        answer = await b.post("/api/posts", json=reply)
        assert answer.status_code == 201
        nested = {"text": "x", "parent_id": answer.json()["id"]}
        assert (await b.post("/api/posts", json=nested)).status_code == 404

        like = f"/api/posts/{id}/like"
        for _ in range(2):
            assert (await b.post(like, json={"liked": True})).json()["likes"] == 1

        seen = (await b.get(f"/api/posts/{id}")).json()
        assert seen["post"]["text"] == text and seen["post"]["liked"]
        assert seen["post"]["name"] == "张 三" and not seen["post"]["can_delete"]
        assert seen["post"]["strategies"] == [
            {"id": official.id, "label": official.name}
        ]
        assert [r["text"] for r in seen["replies"]] == ["Agreed"]
        shown = (await guest.get(f"/api/posts/{id}")).json()["post"]
        assert shown["name"] is None and shown["username"] == name
        assert not shown["liked"] and not shown["can_delete"]

        # Popular beats newer; the strategy filter leaves other posts out.
        other = (await a.post("/api/posts", json={"text": "Plain"})).json()["id"]
        hot = (await guest.get("/api/posts")).json()["items"]
        assert [p["id"] for p in hot] == [id, other]
        new = (await guest.get("/api/posts?sort=new&limit=1")).json()
        assert new["items"][0]["id"] == other and new["next"] == 1
        async with Session.begin() as db:
            old = now() - timedelta(days=9)
            await db.execute(update(Post).where(Post.id == id).values(created=old))
        assert (await guest.get("/api/posts")).json()["items"][0]["id"] == other
        about = (await guest.get(f"/api/posts?strategy={official.id}")).json()
        assert [p["id"] for p in about["items"]] == [id]
        top = (await guest.get("/api/posts/trending")).json()
        assert top == [{"id": official.id, "name": official.name, "posts": 1}]

        # A strategy that leaves the public list keeps its label but not its link.
        async with Session.begin() as db:
            await db.execute(
                update(Project).where(Project.official).values(hidden=True)
            )
        shown = (await guest.get(f"/api/posts/{id}")).json()["post"]
        assert shown["strategies"][0]["id"] is None
        assert (await a.post("/api/posts", json=post)).status_code == 400
        assert (await guest.get("/api/posts/trending")).json() == []

        for _ in range(3):
            assert (await a.post("/api/posts", json={"text": "x"})).status_code in {
                201,
                429,
            }
        assert (await a.post("/api/posts", json={"text": "x"})).status_code in {
            201,
            429,
        }
        assert (await a.post("/api/posts", json={"text": "x"})).status_code == 429

        assert (await b.post(f"/api/posts/{id}/delete")).status_code == 403
        async with Session.begin() as db:
            await db.execute(
                update(User).where(User.username == name).values(is_admin=True)
            )
        remove = f"/api/posts/{answer.json()['id']}/delete"
        assert (await a.post(remove)).status_code == 200
        assert (await a.get(f"/api/posts/{id}")).json()["replies"] == []
        assert (await a.post(f"/api/posts/{id}/delete")).status_code == 200
        assert (await a.get(f"/api/posts/{id}")).status_code == 404
        assert (await b.post(like, json={"liked": True})).status_code == 404
