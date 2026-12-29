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


async def test_purge_ownership_dependencies_and_retry(monkeypatch):
    from oip.api import purge
    from oip.config import strategy_dir
    from oip.db import Alert, Comment, Follow, Job, Result, Version
    from oip.worker import once

    async with client() as a, client() as b:
        await register(a)
        await register(b)
        from test_chat import NEW

        v = (
            await a.post(
                "/api/strategies",
                json={"code": NEW, "name": "Synthetic", "symbol": "sz.000001"},
            )
        ).json()
        url = "/api/strategies/" + v["id"]
        vid = v["version_id"]
        assert (await a.post(url + "/purge")).status_code == 404
        clone = (await a.post(url + "/copy")).json()
        public = (
            await a.post(
                "/api/versions/" + vid + "/publish",
                json={"name": "shared", "code_public": True},
            )
        ).json()
        theirs = (await b.post("/api/strategies/" + public["id"] + "/copy")).json()
        run = {
            "start": "2025-03-03",
            "end": "2025-03-28",
            "params": {},
            "version_id": vid,
        }
        job = (await a.post("/api/backtests", json=run)).json()["id"]
        assert await once()
        assert (await a.post(url + "/delete")).status_code == 200
        assert (await b.post(url + "/purge")).status_code == 404
        async with Session.begin() as db:
            assert await db.get(Result, job)
            ref = (await db.get(Version, vid)).code_ref
            folder = strategy_dir() / ref
            owner = (await db.get(Project, v["id"])).owner
            evolution = Job(
                version_id=vid, owner=owner, kind="evolve", status="running", inputs={}
            )
            comment = Comment(owner=owner, version_id=vid, text="old")
            db.add_all(
                [
                    evolution,
                    Alert(
                        owner=owner,
                        key="test",
                        kind="test",
                        strategy_id=v["id"],
                        data={},
                    ),
                    Follow(user_id=owner, strategy_id=v["id"]),
                    comment,
                ]
            )
            await db.flush()
            db.add(
                Comment(owner=owner, version_id=vid, parent_id=comment.id, text="reply")
            )
            path = strategy_dir() / "evolve" / evolution.id
            path.mkdir(parents=True)
        assert (await a.post("/api/strategies/purge-deleted")).status_code == 409
        async with Session.begin() as db:
            (await db.get(Job, evolution.id)).status = "failed"
        with monkeypatch.context() as m:

            def locked(ref):
                raise PermissionError()

            m.setattr(purge, "remove_files", locked)
            assert (await a.post(url + "/purge")).status_code == 200
        assert folder.is_dir() and path.is_dir()
        assert (await a.post(url + "/restore")).status_code == 404
        assert await purge.retry() == 0
        assert not folder.exists() and not path.exists()
        for c, item in [(a, clone), (b, public), (b, theirs)]:
            assert (
                await c.get("/api/versions/" + item["version_id"] + "/code")
            ).status_code == 200
        async with Session() as db:
            assert (await db.get(Version, clone["version_id"])).source_id is None
            for model, key in [
                (Project, v["id"]),
                (Version, vid),
                (Job, job),
                (Job, evolution.id),
                (Result, job),
            ]:
                assert await db.get(model, key) is None
            assert not await db.scalar(select(Comment).where(Comment.version_id == vid))
            for model in (Alert, Follow):
                assert not await db.scalar(
                    select(model).where(model.strategy_id == v["id"])
                )


async def test_empty_trash_preserves_shared_code_and_checks_paths():
    import pytest
    from oip.api.purge import remove_files
    from oip.config import strategy_dir
    from oip.db import Version

    async with client() as a, client() as b:
        await register(a)
        await register(b)
        v, second, other = await own(a), await own(a), await own(b)
        async with Session.begin() as db:
            ref = (await db.get(Version, v["version_id"])).code_ref
            (await db.get(Version, other["version_id"])).code_ref = ref
        for c, item in ((a, v), (a, second), (b, other)):
            assert (
                await c.post("/api/strategies/" + item["id"] + "/delete")
            ).status_code == 200
        path = "/api/strategies/purge-deleted"
        assert (await a.post(path, json={"expected": [v["id"]]})).status_code == 409
        assert (await a.post(path, json={"expected": [v["id"], second["id"]]})).json()[
            "removed"
        ] == 2
        assert (await a.get("/api/strategies/deleted")).json() == []
        assert len((await b.get("/api/strategies/deleted")).json()) == 1
        for bad in ("", "../" + ref, "evolve", "/", "trend/v1", ref + "/../v1"):
            with pytest.raises(ValueError):
                remove_files(bad)
        assert (strategy_dir() / ref / "strategy.py").is_file()
        assert (await b.post(path)).json()["removed"] == 1
        assert not (strategy_dir() / ref).exists()


async def test_erased_while_running(monkeypatch):
    """The run ends after its strategy is gone. Nothing it writes may stay."""
    from oip import worker
    from oip.api import purge
    from oip.config import strategy_dir
    from oip.db import Job, PendingRemoval, Version

    async with client() as a:
        await register(a)
        from test_chat import NEW

        v = (
            await a.post(
                "/api/strategies",
                json={"code": NEW, "name": "Synthetic", "symbol": "sz.000001"},
            )
        ).json()
        url = "/api/strategies/" + v["id"]
        async with Session() as db:
            version = await db.get(Version, v["version_id"])
        folder = strategy_dir() / version.code_ref
        body = {
            "start": "2025-03-03",
            "end": "2025-03-28",
            "params": {},
            "version_id": v["version_id"],
        }
        assert (await a.post("/api/backtests", json=body)).status_code == 202
        compute = worker.compute

        async def late(args, timeout, job):
            await compute(args, timeout, job)
            # Offline runs are not interrupted, so this one ends after the removal.
            monkeypatch.setenv("OIP_DISPATCH", "offline")
            files = {p.name: p.read_bytes() for p in folder.glob("runs/*/*")}
            assert (await a.post(url + "/delete")).status_code == 200
            assert (await a.post(url + "/purge")).status_code == 200
            assert not folder.exists()
            output = folder / "runs" / args["job_id"]
            output.mkdir(parents=True)
            for name, data in files.items():
                (output / name).write_bytes(data)

        monkeypatch.setattr(worker, "compute", late)
        assert await worker.once()
        assert await purge.retry() == 0
        assert not folder.parent.exists()

        gone = Job(id="a" * 32, kind="evolve")
        path = strategy_dir() / "evolve" / gone.id / "1"
        path.mkdir(parents=True)
        await purge.leftovers(gone, version)
        assert await purge.retry() == 0
        assert not path.parent.exists()
        async with Session() as db:
            assert not (await db.scalars(select(PendingRemoval))).all()


def test_offline_result_does_not_restore_an_erased_folder(tmp_path, monkeypatch):
    import json
    import shutil
    import time
    from types import SimpleNamespace

    import pytest
    from oip import spool

    monkeypatch.setattr(spool, "IN", tmp_path / "in")
    monkeypatch.setattr(spool, "OUT", tmp_path / "out")
    spool.IN.mkdir()
    (spool.OUT / "runs").mkdir(parents=True)

    def run(erase):
        source = tmp_path / "project" / "v1"
        source.mkdir(parents=True)

        def engine(seconds):  # Runs while the dispatcher waits
            request = json.loads((spool.IN / "request.json").read_text())
            token = request["args"]["job_id"]
            (spool.OUT / "runs" / token).mkdir()
            for name in spool.RESULTS:
                (spool.OUT / "runs" / token / name).write_text("{}")
            if erase:
                shutil.rmtree(source.parent)
            status = json.dumps({"token": token, "error": None})
            (spool.OUT / "status").write_text(status)

        clock = SimpleNamespace(monotonic=time.monotonic, sleep=engine)
        monkeypatch.setattr(spool, "time", clock)
        spool.dispatch({"path": str(source), "job_id": "job"}, 20)
        return source

    with pytest.raises(ValueError, match="removed"):
        run(erase=True)
    assert not (tmp_path / "project").exists()
    assert (run(erase=False) / "runs" / "job" / "curve.json").is_file()
