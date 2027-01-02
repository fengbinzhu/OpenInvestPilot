"""A planted synthetic marker must not cross any public result or AI boundary."""

import json
from pathlib import Path

from oip import evolve
from oip.config import strategy_dir
from oip.daily import process
from oip.db import AICall, Job, Session, User
from oip.projects import create
from oip.worker import once
from sqlalchemy import func, select, update
from test_api import client, inputs, register, relogin
from test_chat import Model

CODE = """from aqtrader import Strategy

class SyntheticHidden(Strategy):
    marker = "test_secret_marker_059"
    example = "dummy_expr_not_for_display(987)"
    def on_bar(self, bar):
        if not self.get_position(bar.symbol):
            self.buy(bar.symbol, 100)
"""
URL = "/api/strategies/locked_demo"
NOTE = "unpublished_note"


def safe(text):
    for name in (
        "test_secret_marker_059",
        "dummy_expr_not_for_display",
        "SyntheticHidden",
        "self.get_position",
        "def on_bar",
        "from aqtrader",
        NOTE,
        str(strategy_dir()),
        "/pan1/",
        "strategy.py",
        "Traceback",
    ):
        assert name not in text


async def install(tmp_path, monkeypatch):
    monkeypatch.setenv("OIP_TIME_START", "2025-03-03")
    monkeypatch.setenv("OIP_STANDARD_START", "2025-03-03")
    monkeypatch.setenv("OIP_ASOF", "2025-03-28")
    Model(monkeypatch)
    monkeypatch.setattr(evolve, "DAYS", (4, 4))
    folder = tmp_path / "locked_demo"
    folder.mkdir()
    (folder / "strategy.py").write_text(CODE)
    pool = ["sz.000001"]
    (folder / "version.json").write_text(json.dumps({"pool": pool}))
    async with Session.begin() as db:
        project, version = await create(db, folder, "Test", pool, {}, {})
        version.locked = version.restricted = True
        version.note = NOTE
        # A stale publication flag must not defeat a version lock.
        project.code_public = True
        return version.id


async def no_model(browser, version):
    messages = [{"role": "user", "text": "Hello"}]
    req = {"version_id": version, "messages": messages, "code": CODE}
    assert (await browser.post("/api/chat", json=req)).status_code == 404
    plan = {"train": ["2025-03-03", "2025-03-10"], "test": ["2025-03-11", "2025-03-18"]}
    assert (
        await browser.post(f"/api/versions/{version}/evolve", json=plan)
    ).status_code == 404


async def test_moderator_copy_publication_revocation_and_model(tmp_path, monkeypatch):
    key = await install(tmp_path, monkeypatch)
    version = "/api/versions/" + key
    async with client() as visitor, client() as member, client() as admin:
        await register(member)
        credentials = await register(admin)
        admin_name = credentials["username"]
        async with Session.begin() as db:
            await db.execute(
                update(User).where(User.username == admin_name).values(is_admin=True)
            )
            owner = await db.scalar(select(User.id).where(User.username == admin_name))
        await relogin(admin, credentials)
        for c in visitor, member:
            detail = await c.get(URL)
            safe(detail.text)
            info = detail.json()
            assert info["locked"] and info["runnable"]
            assert not any(
                info[k]
                for k in (
                    "readable",
                    "ai_allowed",
                    "can_copy",
                    "pool",
                    "params",
                    "limits",
                    "code_public",
                )
            )
            assert (await c.get(version + "/code")).status_code == 404
            code = 401 if c is visitor else 404
            assert (await c.post(URL + "/copy")).status_code == code
            assert (
                await c.post(version + "/edit", json={"code": CODE, "note": "n"})
            ).status_code == code
        await no_model(member, key)
        await no_model(admin, key)
        reply = await admin.get(version + "/code")
        assert "no-store" in reply.headers["cache-control"]
        assert reply.json()["code"] == CODE and not reply.json()["editable"]
        assert (
            await admin.patch(URL + "/profile", json={"code_public": True})
        ).status_code == 403
        assert (
            await admin.post(version + "/edit", json={"code": CODE, "note": "n"})
        ).status_code == 404
        copy = (await admin.post(URL + "/copy")).json()
        assert copy["locked"] and copy["readable"] and not copy["ai_allowed"]
        path = "/api/versions/" + copy["version_id"]
        assert (await admin.get(path + "/code")).json()["editable"]
        assert (await member.get(path + "/code")).status_code == 404
        edit = {"code": CODE.replace("100)", "200)"), "note": NOTE}
        saved = await admin.post(path + "/edit", json=edit)
        assert saved.status_code == 201
        new = saved.json()
        assert new["locked"] and new["readable"] and not new["ai_allowed"]
        newest = "/api/versions/" + new["version_id"]
        diff = (await admin.get(newest + "/code")).json()
        assert diff["base_id"] == copy["version_id"] and "200)" in diff["diff"]
        await no_model(admin, new["version_id"])
        public = {"code_public": True, "name": "Publication"}
        assert (await admin.post(newest + "/publish", json=public)).status_code == 403
        pub = (
            await admin.post(newest + "/publish", json=dict(public, code_public=False))
        ).json()
        assert pub["locked"] and not pub["code_public"]
        assert (
            await member.get("/api/versions/" + pub["version_id"] + "/code")
        ).status_code == 404
        assert (
            await member.post("/api/strategies/" + pub["id"] + "/copy")
        ).status_code == 404
        for text in (CODE, edit["code"]):
            message = {"messages": [{"role": "user", "text": text}]}
            assert (await admin.post("/api/chat", json=message)).status_code == 403
            assert (
                await admin.post("/api/strategies", json={"name": "x", "code": text})
            ).status_code == 403
        # Defensive check for a job left in the database by a previous release.
        async with Session.begin() as db:
            assert not await db.scalar(select(func.count()).select_from(AICall))
            job = Job(
                owner=owner,
                version_id=new["version_id"],
                kind="evolve",
                inputs={"goal": NOTE},
                snapshot={},
            )
            db.add(job)
            await db.flush()
            await db.execute(
                update(User).where(User.id == owner).values(is_admin=False)
            )
        await relogin(admin, credentials)
        assert not await evolve.claim()
        async with Session() as db:
            assert (await db.get(Job, job.id)).status == "failed"
        for item in (path, newest, version):
            assert (await admin.get(item + "/code")).status_code == 404
        assert (await admin.post(newest + "/edit", json=edit)).status_code == 404
        assert (
            await admin.post(newest + "/publish", json=dict(public, code_public=False))
        ).status_code == 404
        assert (
            await admin.post("/api/strategies/" + copy["id"] + "/copy")
        ).status_code == 404
        for route in (
            "/api/evolutions/" + job.id,
            "/api/evolutions/" + job.id + "/rounds/0",
        ):
            assert (await admin.get(route)).status_code == 404
        for route in (
            "/api/strategies",
            "/api/strategies/" + copy["id"],
            "/api/tasks?state=finished",
            "/api/evolutions?strategy=" + copy["id"],
        ):
            response = await admin.get(route)
            assert response.status_code == 200
            safe(response.text)
        await no_model(admin, new["version_id"])


async def test_guest_and_member_result_exports(tmp_path, monkeypatch):
    import os

    from oip.db import Project

    key = await install(tmp_path, monkeypatch)
    monkeypatch.setenv("OIP_GUEST_ENABLED", "1")
    # Use only the synthetic marker in this publishing run.
    async with Session.begin() as db:
        await db.execute(
            update(Project).where(Project.id != "locked_demo").values(withdrawn=True)
        )
    assert await process(end="2025-03-14") == 1
    async with client() as guest, client() as member:
        await register(member)
        safe((await guest.get(URL + "/shared")).text)
        assert (
            await guest.post("/api/auth/guest", headers={"X-OIP": ""})
        ).status_code == 403
        trial = await guest.post("/api/auth/guest")
        assert trial.status_code == 201 and trial.json()["guest"]
        assert (await guest.get("/api/me")).json() == trial.json()
        assert (await guest.post("/api/auth/guest")).json() == trial.json()
        for route in (
            "/api/chat",
            URL + "/copy",
            "/api/versions/" + key + "/edit",
            "/api/strategies",
            "/api/posts",
        ):
            assert (await guest.post(route, json={})).status_code == 401
        jobs = []
        for c in (guest, member):
            v = (await c.get(URL)).json()
            r = await c.post(
                "/api/backtests", json=dict(inputs(v), params={"dummy": 1})
            )
            assert r.status_code == 400
            safe(r.text)
            job = await c.post("/api/backtests", json=inputs(v))
            assert job.status_code == 202
            safe(job.text)
            jobs.append(job.json()["id"])
            assert await once()
            paper = await c.post(
                "/api/papers", json={"version_id": key, "amount": 1000}
            )
            assert paper.status_code == 201
            assert paper.json()["start"] == "2025-03-17"
            safe(paper.text)
        assert await process(end="2025-03-17") == 1
        for n, c in enumerate((guest, member)):
            job = jobs[n]
            assert (await c.get("/api/backtests/" + jobs[1 - n])).status_code == 404
            accounts = (await c.get("/api/papers")).json()
            assert len(accounts) == 1
            paper = accounts[0]["id"]
            item = "b:" + job
            pair = item + ",s:locked_demo"
            for route in (
                "/strategies",
                "/strategies/locked_demo",
                "/strategies/locked_demo/shared",
                "/strategies/locked_demo/shared?day=2025-03-14",
                "/papers",
                "/papers/" + paper,
                "/papers/" + paper + "?day=2025-03-17",
                "/portfolio",
                "/portfolio/history",
                "/tasks?state=finished",
                "/alerts",
                "/backtests",
                "/backtests/" + job,
                "/backtests/" + job + "/result",
                "/backtests/" + job + "/result?day=2025-03-04",
                "/comparison?items=" + pair,
                "/comparison/overlap?items=" + pair,
                *(
                    "/result-rows?kind=" + kind + "&item=" + k
                    for k in pair.split(",")
                    for kind in ("trades", "positions")
                ),
            ):
                response = await c.get("/api" + route)
                assert response.status_code == 200, (route, response.status_code)
                safe(response.text)
        assert (await guest.post("/api/auth/logout")).status_code == 204
        assert (await guest.get("/api/papers")).status_code == 401
    files = [
        p for p in (strategy_dir() / "locked_demo").glob("*/runs/*/*") if p.is_file()
    ]
    assert {p.name for p in files} >= {
        "metrics.json",
        "positions.json",
        "ledger.json",
        "trades.json",
        "snapshot.json",
        "inputs.json",
        "metrics_df.csv",
    }
    for path in [*files, *Path(os.environ["OIP_LOG_DIR"]).glob("*.log")]:
        safe(path.read_text())
