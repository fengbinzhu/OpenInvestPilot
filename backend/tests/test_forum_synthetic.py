from datetime import timedelta

from oip.db import Post, Project, Session, User, now
from sqlalchemy import select, update
from test_api import client, register, relogin


async def test_forum():
    async with client() as a, client() as b, client() as guest:
        credentials = await register(a)
        name = credentials["username"]
        await register(b)
        async with Session.begin() as db:
            await db.execute(
                update(Project).where(Project.official).values(hidden=False)
            )
            official = await db.scalar(select(Project).where(Project.official))
        text = f"Look at @{official.name} <b>now</b>"
        post = {"text": text, "strategies": [official.id]}

        assert (await guest.post("/api/posts", json=post)).status_code == 401
        for path in ("/api/posts", "/api/posts/trending", "/api/posts/x"):
            assert (await guest.get(path)).status_code == 401
        for bad in ("x\u202ey", "a\u200bb", "\x00", "n" * 31):
            assert (await a.post("/api/me/name", json={"name": bad})).status_code == 400
        for good, kept in (("  ", None), ("7", "7"), (" 量化  小王🚀 ", "量化 小王🚀")):
            saved = await a.post("/api/me/name", json={"name": good})
            profile = saved.json()
            assert profile["username"] == name and profile["default_name"] == (
                kept is None
            )
            assert profile["name"] == (kept or "用户" + profile["public_id"][-4:])
        assert (await a.get("/api/me")).json()["name"] == "量化 小王🚀"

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
        assert seen["post"]["name"] == "量化 小王🚀" and not seen["post"]["can_delete"]
        assert seen["post"]["strategies"] == [
            {"id": official.id, "label": official.name}
        ]
        assert [r["text"] for r in seen["replies"]] == ["Agreed"]
        assert "username" not in seen["post"] and seen["replies"][0]["default_name"]

        # Popular beats newer; the strategy filter leaves other posts out.
        other = (await a.post("/api/posts", json={"text": "Plain"})).json()["id"]
        hot = (await b.get("/api/posts")).json()["items"]
        assert [p["id"] for p in hot] == [id, other]
        new = (await b.get("/api/posts?sort=new&limit=1")).json()
        assert new["items"][0]["id"] == other and new["next"] == 1
        async with Session.begin() as db:
            old = now() - timedelta(days=9)
            await db.execute(update(Post).where(Post.id == id).values(created=old))
        assert (await b.get("/api/posts")).json()["items"][0]["id"] == other
        about = (await b.get(f"/api/posts?strategy={official.id}")).json()
        assert [p["id"] for p in about["items"]] == [id]
        top = (await b.get("/api/posts/trending")).json()
        assert top == [{"id": official.id, "name": official.name, "posts": 1}]

        # A strategy that leaves the public list keeps its label but not its link.
        async with Session.begin() as db:
            await db.execute(
                update(Project).where(Project.official).values(hidden=True)
            )
        shown = (await b.get(f"/api/posts/{id}")).json()["post"]
        assert shown["strategies"][0]["id"] is None
        assert (await a.post("/api/posts", json=post)).status_code == 400
        assert (await b.get("/api/posts/trending")).json() == []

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
        await relogin(a, credentials)
        remove = f"/api/posts/{answer.json()['id']}/delete"
        assert (await a.post(remove)).status_code == 200
        assert (await a.get(f"/api/posts/{id}")).json()["replies"] == []
        assert (await a.post(f"/api/posts/{id}/delete")).status_code == 200
        assert (await a.get(f"/api/posts/{id}")).status_code == 404
        assert (await b.post(like, json={"liked": True})).status_code == 404


async def test_strategy_post_order():
    async with client() as a, client() as b:
        await register(a)
        await register(b)
        async with Session.begin() as db:
            strategy = await db.scalar(select(Project).where(Project.official))
            strategy.hidden = False
        ids = []
        for n in range(4):
            post = {"text": f"@{strategy.name} {n}", "strategies": [strategy.id]}
            ids.append((await a.post("/api/posts", json=post)).json()["id"])
        other = await a.post("/api/posts", json={"text": "Unrelated"})
        assert other.status_code == 201
        # Give the posts distinct times even on databases with second precision.
        async with Session.begin() as db:
            start = now() - timedelta(minutes=4)
            for n, id in enumerate(ids):
                await db.execute(
                    update(Post)
                    .where(Post.id == id)
                    .values(created=start + timedelta(minutes=n))
                )

        async def order(sort):
            response = await b.get(
                f"/api/posts?sort={sort}&strategy={strategy.id}&limit=3"
            )
            assert response.json()["next"] == 3
            return [p["id"] for p in response.json()["items"]]

        assert await order("hot") == await order("new") == ids[::-1][:3]
        await b.post(f"/api/posts/{ids[0]}/like", json={"liked": True})
        assert await order("hot") == [ids[0], ids[3], ids[2]]
        assert await order("new") == ids[::-1][:3]


async def test_long_thread_and_own_totals(monkeypatch):
    from oip.api import forum

    monkeypatch.setattr(forum, "REPLIES", 2)
    async with client() as a, client() as b:
        await register(a)
        await register(b)
        id = (await a.post("/api/posts", json={"text": "root"})).json()["id"]
        for n in range(3):
            reply = {"text": f"reply {n}", "parent_id": id}
            last = (await b.post("/api/posts", json=reply)).json()["id"]
        liked = await a.post(f"/api/posts/{last}/like", json={"liked": True})
        assert liked.status_code == 200
        first = (await a.get(f"/api/posts/{id}")).json()
        assert [r["text"] for r in first["replies"]] == ["reply 0", "reply 1"]
        assert first["next"] == 2
        rest = (await a.get(f"/api/posts/{id}?offset=2")).json()
        assert [r["text"] for r in rest["replies"]] == ["reply 2"]
        assert rest["next"] is None

        mine = "/api/posts/mine"
        totals = {"posts": 0, "replies": 3, "likes": 1}
        assert (await b.get(mine)).json() == totals
        assert (await a.post(f"/api/posts/{id}/delete")).status_code == 200
        totals = {"posts": 0, "replies": 0, "likes": 0}
        assert (await b.get(mine)).json() == totals


async def test_reserved_names_and_author_badges_track_current_role():
    async with client() as a, client() as b:
        credentials = await register(a)
        await register(b)
        for name in (
            "官 方",
            "我是管理員",
            "管\u200d理 员",
            "admin",
            "aＤｍ iＮ",
            "Official 账户",
            "OpenＩＮＶＥＳＴ Pilot",
            "O.p.e.n-Investpilot",
            "平台OIP",
        ):
            response = await a.post("/api/me/name", json={"name": name})
            assert (
                response.status_code == 400
                and response.json()["code"] == "reserved_nickname"
            )
        assert (
            await a.post("/api/me/name", json={"name": "Badminton"})
        ).status_code == 200

        async def update_role(enabled):
            async with Session.begin() as db:
                await db.execute(
                    update(User)
                    .where(User.username == credentials["username"])
                    .values(is_admin=enabled)
                )
            await relogin(a, credentials)

        await update_role(True)
        assert (await a.post("/api/me/name", json={"name": "平台管理员"})).json()[
            "name"
        ] == "平台管理员"
        post = (await a.post("/api/posts", json={"text": "Hello"})).json()["id"]
        assert (
            await b.post(
                "/api/posts", json={"text": "hello", "parent_id": post, "admin": True}
            )
        ).status_code == 400
        for caller in a, b:
            assert (
                await caller.post("/api/posts", json={"text": "hi", "parent_id": post})
            ).status_code == 201
        path = "/api/posts/" + post
        for caller in a, b:
            data = (await caller.get(path)).json()
            assert data["post"]["admin"] is True
            assert data["post"]["name"] == "平台管理员"
            assert sorted(item["admin"] for item in data["replies"]) == [False, True]
        mine = (await b.get("/api/posts/own?replies=true")).json()["items"][0]
        assert mine["parent"]["admin"] and not mine["admin"]
        await update_role(False)
        for route in (path, "/api/posts", "/api/posts/own?replies=true"):
            response = await b.get(route)
            assert "平台管理员" not in str(response.json())
            if "post" in response.json():
                assert response.json()["post"]["admin"] is False
