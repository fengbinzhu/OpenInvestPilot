"""The same admission and fairness tests run on SQLite and MySQL."""

import asyncio
from datetime import timedelta

import pytest
import test_evolve_synthetic as evolution
from oip import backtests, evolve, worker
from oip.db import BacktestUse, Job, Session, User, now, uid
from sqlalchemy import delete, func, select, update
from test_api import client, inputs, register
from test_studio_synthetic import dates
from test_tasks_synthetic import drain

quick = evolution.quick
GENERATION = {"pool": ["sz.000001"], "kind": "time", "constraints": "synthetic"}


async def prepare(browser):
    login = await register(browser)
    version = (await browser.get("/api/strategies/trend")).json()
    async with Session() as db:
        owner = await db.scalar(select(User.id).filter_by(username=login["username"]))
    return owner, inputs(version)


async def cancel(browser, ids):
    for job in ids:
        assert (await browser.post(f"/api/tasks/{job}/cancel")).status_code == 200


def limited(result, kind, n):
    assert result.status_code == 429
    info = result.json()
    assert info["code"] == "backtest_" + kind and info["limit"] == n
    assert "backtests" in info["detail"] and "回测" in info["detail_zh"]
    assert all(str(n) in info[k] for k in ("detail", "detail_zh"))


async def test_parallel_mixed_admission_counts_running_and_queued(monkeypatch):
    await drain()
    dates(monkeypatch)
    async with client() as browser:
        owner, body = await prepare(browser)
        posts = [
            browser.post("/api/generations", json=GENERATION)
            if i % 2
            else browser.post("/api/backtests", json=body)
            for i in range(10)
        ]
        replies = await asyncio.gather(*posts)
        jobs = [r.json()["id"] for r in replies if r.status_code == 202]
        assert len(jobs) == 3
        for answer in replies:
            if answer.status_code != 202:
                limited(answer, "active", 3)
        job, _ = await worker.claim(50)
        assert job.owner == owner and job.status == "running"
        limited(await browser.post("/api/backtests", json=body), "active", 3)
        limited(await browser.post("/api/generations", json=GENERATION), "active", 3)
        async with Session() as db:
            assert (
                await db.scalar(select(func.count()).where(BacktestUse.owner == owner))
                == 3
            )
        await cancel(browser, jobs)


async def test_rolling_24_hours_counts_failures_and_cancelled_even_after_history_removed(
    monkeypatch,
):
    async with client() as browser:
        owner, body = await prepare(browser)
        async with Session.begin() as db:
            db.add_all(
                BacktestUse(owner=owner, id=uid(), created=now() - timedelta(hours=23))
                for _ in range(49)
            )
            db.add(
                BacktestUse(owner=owner, created=now() - timedelta(hours=24, seconds=1))
            )
        results = await asyncio.gather(
            *(browser.post("/api/backtests", json=body) for _ in range(6))
        )
        accepted = [r.json()["id"] for r in results if r.status_code == 202]
        assert len(accepted) == 1
        for r in results:
            if r.status_code != 202:
                limited(r, "daily", 50)
        await cancel(browser, accepted)
        async with Session.begin() as db:
            await db.execute(delete(Job).where(Job.id.in_(accepted)))
        limited(await browser.post("/api/backtests", json=body), "daily", 50)
        async with Session.begin() as db:
            await db.execute(
                update(BacktestUse)
                .where(BacktestUse.owner == owner)
                .values(created=now() - timedelta(days=1))
            )
        monkeypatch.setenv("OIP_BACKTEST_ACTIVE", "1")
        monkeypatch.setenv("OIP_BACKTEST_DAILY", "2")
        first = await browser.post("/api/backtests", json=body)
        assert first.status_code == 202
        limited(await browser.post("/api/backtests", json=body), "active", 1)
        async with Session.begin() as db:
            await db.execute(
                update(Job).where(Job.id == first.json()["id"]).values(status="failed")
            )
        second = await browser.post("/api/backtests", json=body)
        await cancel(browser, [second.json()["id"]])
        limited(await browser.post("/api/backtests", json=body), "daily", 2)


async def test_turns_use_submission_order_and_rotate_after_claim():
    await drain()
    async with client() as a, client() as b, client() as c:
        _, body = await prepare(a)
        await register(b)
        await register(c)

        async def put(browser, count):
            return [
                (await browser.post("/api/backtests", json=body)).json()["id"]
                for _ in range(count)
            ]

        first, second, third = await put(a, 3), await put(b, 2), await put(c, 1)
        order = [first[0], second[0], third[0], first[1], second[1], first[2]]
        expected = dict(zip(order, range(1, 7), strict=True))
        for browser in (a, b, c):
            for item in (await browser.get("/api/tasks")).json()["items"]:
                assert item["position"] == expected[item["id"]]
        for expected_id in order:
            job, _ = await worker.claim(30)
            assert job.id == expected_id
            async with Session.begin() as db:
                await db.execute(
                    update(Job)
                    .where(Job.id == expected_id)
                    .values(status="succeeded", slot=None, finished=now())
                )


async def test_automatic_test_reuses_one_admission(monkeypatch):
    await drain()
    dates(monkeypatch)
    monkeypatch.setenv("OIP_BACKTEST_ACTIVE", "1")
    monkeypatch.setenv("OIP_BACKTEST_DAILY", "1")
    async with client() as c:
        owner, body = await prepare(c)
        result = await c.post("/api/generations", json=GENERATION)
        assert result.status_code == 202
        assert await worker.once()
        data = (await c.get("/api/generations/" + result.json()["id"])).json()
        assert data["status"] == "succeeded"
        limited(await c.post("/api/backtests", json=body), "active", 1)
        await cancel(c, [data["backtest_id"]])
        limited(await c.post("/api/generations", json=GENERATION), "daily", 1)
        async with Session() as db:
            tickets = (
                await db.scalars(select(BacktestUse).filter_by(owner=owner))
            ).all()
            assert len(tickets) == 1 and not tickets[0].pending


async def test_evolution_uses_slots_and_stops_before_an_extra_computation(
    monkeypatch, quick
):
    evolution.Writer(monkeypatch)
    monkeypatch.setenv("OIP_BACKTEST_ACTIVE", "1")
    monkeypatch.setenv("OIP_BACKTEST_DAILY", "2")
    async with client() as c:
        _, body = await prepare(c)
        v, queued = await evolution.begin(c)
        limited(queued, "daily", 2)
        assert queued.json()["required"] == 6 and not quick
        monkeypatch.setenv("OIP_BACKTEST_DAILY", "6")
        queued = await c.post(
            f"/api/versions/{v['version_id']}/evolve", json=evolution.BODY
        )
        assert queued.status_code == 202
        limited(await c.post("/api/backtests", json=body), "active", 1)
        monkeypatch.setenv("OIP_BACKTEST_ACTIVE", "2")
        limited(await c.post("/api/backtests", json=body), "daily", 6)
        # If an operator changes the limit after admission, still enforce it.
        monkeypatch.setenv("OIP_BACKTEST_DAILY", "2")
        assert await evolve.once()
        done = (await c.get("/api/evolutions/" + queued.json()["id"])).json()
        assert done["status"] == "failed" and done["error"] == backtests.EXHAUSTED
        assert len(quick) == 2 and done["items"]
        limited(
            await c.post(
                f"/api/versions/{v['version_id']}/evolve", json=evolution.BODY
            ),
            "daily",
            2,
        )


@pytest.mark.parametrize("variable", ["OIP_BACKTEST_DAILY", "OIP_BACKTEST_ACTIVE"])
def test_backtest_limits_must_be_positive_integers(variable, monkeypatch):
    from oip.runtime import validate

    for invalid in ("0", "-1", "1.2", "xx"):
        monkeypatch.setenv(variable, invalid)
        with pytest.raises(ValueError, match=variable):
            validate("api")
