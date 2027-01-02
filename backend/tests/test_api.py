import secrets
from datetime import timedelta

import httpx
import pytest
from oip.api.handlers import digest
from oip.app import app
from oip.db import DeviceSession, Session, Version, now
from oip.worker import claim, once
from sqlalchemy import update


def client():
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://localhost",
        headers={"X-OIP": "browser"},
    )


async def create_legacy(c, data):
    # The public UI and all other requests keep the default closed state.
    with pytest.MonkeyPatch.context() as config:
        config.setenv("OIP_TEST_USERNAME_REGISTRATION", "1")
        return await c.post("/api/auth/register", json=data)


async def register(c):
    login = {"username": secrets.token_hex(6), "password": secrets.token_hex(12)}
    r = await create_legacy(c, login)
    assert r.status_code == 201, r.text
    assert "httponly" in r.headers["set-cookie"].lower()
    return login


async def relogin(browser, credentials):
    """Fixture role changes now require an actual sign-in as the new role."""
    assert (await browser.post("/api/auth/login", json=credentials)).status_code == 200


async def test_edit_profile():
    url = "/api/strategies"
    async with client() as a, client() as b:
        await register(a)
        await register(b)
        fields = {
            "summary": "A simple rule",
            "highlights": "May lag",
            "how_it_works": "Daily",
        }
        assert (await a.patch(url + "/rotation", json=fields)).status_code == 404
        clone = (await a.post(url + "/rotation/copy")).json()
        assert clone["tags"] and clone["rebalance_frequency"] == "1d"
        assert clone["rebalance_threshold"] == 0 and clone["oos_start"] == "2026-12-20"
        path = url + "/" + clone["id"]
        assert (await b.patch(path, json=fields)).status_code == 404
        assert (
            await a.patch(path, json={"oos_start": "2020-01-01"})
        ).status_code == 400
        assert (
            await a.patch(path, headers={"X-OIP": ""}, json=fields)
        ).status_code == 403
        assert (await a.patch(path, json=fields)).status_code == 200
        assert fields.items() <= (await a.get(path)).json().items()
        assert (await a.get(url + "/rotation")).json()["summary"] != fields["summary"]


async def test_account():
    async with client() as c:
        assert (await c.get("/")).status_code == 200
        assert (await c.get("/api/me")).status_code == 401
        assert (
            await c.post("/api/auth/register", headers={"X-OIP": ""})
        ).status_code == 403
        creds = await register(c)
        assert (await create_legacy(c, creds)).status_code == 409
        me = (await c.get("/api/me")).json()
        assert me["username"] == creds["username"] and me["default_name"]
        assert me["name"] == "用户" + me["public_id"][-4:]
        token = c.cookies["oip"]
        assert (await c.post("/api/auth/logout")).status_code == 204
        assert (
            await c.get("/api/me", headers={"Cookie": "oip=" + token})
        ).status_code == 401
        assert (
            await c.post(
                "/api/auth/login", json={**creds, "password": secrets.token_hex(10)}
            )
        ).status_code == 401
        assert (await c.post("/api/auth/login", json=creds)).status_code == 200
        async with Session.begin() as db:
            await db.execute(
                update(DeviceSession)
                .where(DeviceSession.token_hash == digest(c.cookies["oip"]))
                .values(expires=now() - timedelta(seconds=1))
            )
        assert (await c.get("/api/me")).status_code == 401


def inputs(v):
    return {
        "version_id": v["version_id"],
        "params": v["params"],
        "start": "2025-03-03",
        "end": "2025-03-28",
    }


async def test_isolation_and_worker(example_investable):
    async with client() as a, client() as b:
        url = "/api/strategies"
        listing = (await a.get(url)).json()
        assert not any(v["id"] in {"trend", "rotation"} for v in listing)
        await register(a)
        await register(b)
        for owner, other in [(b, a), (a, b)]:
            clone = await owner.post(url + "/rotation/copy")
            assert clone.status_code == 201, clone.text
            v = clone.json()
            assert (
                v["source_id"]
                == (await owner.get(url + "/rotation")).json()["version_id"]
            )
            private = url + "/" + v["id"]
            assert (await owner.get(private)).status_code == 200
            assert (await other.get(private)).status_code == 404
            assert (await other.post(private + "/copy")).status_code == 404
            assert v["id"] not in [s["id"] for s in (await other.get(url)).json()]
            assert (
                await other.post("/api/backtests", json=inputs(v))
            ).status_code == 404
        payload = inputs(v)
        assert (
            await a.post("/api/backtests", json={**payload, "params": {"count": 5}})
        ).status_code == 400
        response = await a.post("/api/backtests", json=payload)
        assert response.status_code == 202, response.text
        assert response.json()["status"] == "queued"
        assert response.json()["snapshot"]["engine"]["initial_cash"] == 10_000_000
        path = "/api/backtests/" + response.json()["id"]
        assert (await b.get(path)).status_code == 404
        import asyncio

        task = asyncio.create_task(once())
        for _ in range(100):
            if (await a.get(path)).json()["status"] == "running":
                break
            await asyncio.sleep(0.02)
        else:
            assert False, "No running status"
        assert await task
        job = (await a.get(path)).json()
        assert job["status"] == "succeeded", job
        assert (await b.get(path + "/result")).status_code == 404
        result = (await a.get(path + "/result")).json()
        assert result["metrics"]["trades"] > 0
        assert result["snapshot"]["synthetic"]
        assert "2025-03-04" in result["trade_days"]
        assert result["trade_days"] == sorted(set(result["trade_days"]))
        assert result["snapshot"]["missing_symbols"] == ["sz.000099"]
        assert result["snapshot"]["engine"] == response.json()["snapshot"]["engine"]
        day = (await a.get(path + "/result?day=2025-03-04")).json()
        # Size the order at the prior synthetic close after the cash reserve.
        expected = example_investable * 0.95 / 16.70
        assert (
            day["positions"][0]["quantity"] == day["trades"][0]["quantity"] == expected
        )
        assert (await a.get(private)).json()["latest"]["id"] == job["id"]


async def test_failures_and_concurrency():
    async with client() as c:
        await register(c)
        payload = inputs((await c.get("/api/strategies/trend")).json())
        payload.update(start="2020-01-01", end="2020-02-01")
        ids = [
            (await c.post("/api/backtests", json=payload)).json()["id"]
            for _ in range(2)
        ]
        latest = (await c.get("/api/strategies/trend")).json()["latest"]
        assert latest["id"] == ids[-1]
        job, _ = await claim(1)
        assert job.id == ids[0]
        assert not await claim(1)
        from oip.db import Job

        async with Session.begin() as db:
            await db.execute(
                update(Job)
                .where(Job.id == job.id)
                .values(deadline=now() - timedelta(seconds=1))
            )
        assert await once(timeout=0.01)
        errors = [(await c.get("/api/backtests/" + i)).json()["error"] for i in ids]
        assert set(errors) == {"Worker deadline expired", "Backtest timed out"}
        failed = (await c.post("/api/backtests", json=payload)).json()
        assert await once()
        status = (await c.get("/api/backtests/" + failed["id"])).json()
        assert status["status"] == "failed" and "benchmark" in status["error"]


async def test_independent_sessions():
    async with client() as a, client() as b:
        credentials = await register(a)
        assert (await b.post("/api/auth/login", json=credentials)).status_code == 200
        assert (await a.get("/api/me")).status_code == 200
        assert a.cookies["oip"] != b.cookies["oip"]
        assert (await a.post("/api/auth/logout")).status_code == 204
        assert (await a.get("/api/me")).status_code == 401
        assert (await b.get("/api/me")).status_code == 200


async def test_latest_revision():
    async with client() as c:
        await register(c)
        clone = (await c.post("/api/strategies/trend/copy")).json()
        async with Session.begin() as db:
            first = await db.get(Version, clone["version_id"])
            latest = Version(
                strategy_id=first.strategy_id,
                revision=2,
                pool=first.pool,
                digest=first.digest,
                code_ref=first.code_ref,
                params={},
                limits={},
            )
            db.add(latest)
        items = (await c.get("/api/strategies")).json()
        assert [v["version_id"] for v in items if v["id"] == clone["id"]] == [latest.id]
