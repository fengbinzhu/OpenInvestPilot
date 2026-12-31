"""Archived result access must survive removal of the old public catalogue."""

from oip.db import Project, Session, Version
from oip.engine.bundle import LEGACY
from oip.worker import once
from test_api import client, inputs, register


async def test_archive_visible_only_to_its_owner():
    async with client() as owner, client() as other:
        await register(owner)
        await register(other)
        paths = []
        for item in ("trend", "rotation"):
            v = (await owner.get("/api/strategies/" + item)).json()
            req = inputs(v)
            run = await owner.post("/api/backtests", json=req)
            assert run.status_code == 202
            assert await once()
            paths.append(run.json()["id"])
        path = "/api/backtests/" + paths[-1]
        before = (await owner.get(path + "/result")).json()
        async with Session.begin() as db:
            old = await db.get(Version, v["version_id"])
            old.engine = "akquant"
            old.market = old.benchmark = None
        assert (await owner.post("/api/backtests", json=req)).json() == {
            "detail": LEGACY
        }
        for target in ("/api/strategies/rotation/copy", "/api/papers"):
            response = await owner.post(
                target,
                json={"version_id": v["version_id"], "amount": 1000}
                if target.endswith("papers")
                else None,
            )
            assert response.status_code == 409 and response.json() == {"detail": LEGACY}
        async with Session.begin() as db:
            (await db.get(Project, "rotation")).withdrawn = True
        assert (await owner.get("/api/strategies/rotation")).status_code == 404
        assert (await other.get(path + "/result")).status_code == 404
        assert (
            await other.get("/api/result-rows?item=b:" + paths[-1] + "&kind=trades")
        ).status_code == 404
        for target in (path, path + "/result"):
            row = (await owner.get(target)).json()
            assert (
                row["engine"] == "akquant"
                and row["runnable"] is False
                and row["disabled_reason"] == LEGACY
            )
        assert row["curve"] == before["curve"] and row["metrics"] == before["metrics"]
        for target in ("/api/backtests", "/api/tasks?state=finished"):
            rows = (await owner.get(target)).json()["items"]
            archived = next(x for x in rows if x["id"] == paths[-1])
            assert archived["strategy_id"] is None and not archived["runnable"]
            assert (
                archived["disabled_reason"] == LEGACY
                and archived["metrics"] == before["metrics"]
            )
        compared = (
            await owner.get("/api/comparison?items=b:" + ",b:".join(paths))
        ).json()
        assert [x["runnable"] for x in compared["items"]] == [True, False]
        assert compared["items"][-1]["disabled_reason"] == LEGACY
