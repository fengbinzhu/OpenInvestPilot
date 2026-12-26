import json
from datetime import date

import pytest
from oip.config import strategy_dir
from oip.db import Close, Job, Paper, Result, Session, Shared
from oip.metrics import period, summarize
from test_api import client, register
from test_compare_synthetic import compare, detail


async def test_range_uses_published_days_and_result_permissions():
    curve = [
        {"date": f"2025-03-{day:02d}", "nav": nav, "benchmark": benchmark}
        for day, nav, benchmark in [
            (6, 1.5, 1),
            (7, 1, 1.1),
            (10, 0.82, 1.08),
            (11, 1.1, 1.15),
            (12, 0.5, 1.2),
        ]
    ]
    folder = strategy_dir() / "range-fixture"
    folder.mkdir(parents=True)
    (folder / "curve.json").write_text(json.dumps(curve), "utf8")
    (folder / "personal.json").write_text(json.dumps(curve[:-1]), "utf8")
    (folder / "trades.json").write_text("[]", "utf8")
    metrics = summarize(curve[:-1], [], 100000, {}, 0, None)
    async with client() as owner, client() as other, client() as guest:
        await register(owner)
        await register(other)
        trend = await detail(owner, "trend")
        version = trend["version_id"]
        submitted = await owner.post(
            "/api/backtests",
            json={
                "version_id": version,
                "params": trend["params"],
                "start": "2025-03-06",
                "end": "2025-03-11",
                "request_id": "a" * 32,
            },
        )
        assert submitted.status_code == 202
        row = (await owner.get("/api/backtests")).json()["items"][0]
        assert row["inputs"]["request_id"] == "a" * 32
        async with Session.begin() as db:
            job = await db.get(Job, row["id"])
            job.status = "succeeded"
            close = Close(
                id="range-close",
                version_id=version,
                day=date(2025, 3, 11),
                cash=100000,
                series_ref=folder.name,
                snapshot=job.snapshot,
                metrics=metrics,
                signal={"items": []},
            )
            db.add_all([job, close])
            await db.flush()
            files = {
                "curve": "range-fixture/personal.json",
                "trades": "range-fixture/trades.json",
            }
            db.add(Result(job_id=job.id, metrics=metrics, files=files))
            db.add(Shared(version_id=version, close_id=close.id))
            paper = Paper(
                owner=job.owner,
                version_id=version,
                close_id=close.id,
                start=date(2025, 3, 6),
                initial_cash=100000,
            )
            db.add(paper)
            await db.flush()
            personal = f"/api/backtests/{job.id}/result"
            account = f"/api/papers/{paper.id}"
            key = "b:" + job.id
        start = "2025-03-09"
        aligned = (await compare(owner, key, "s:trend", start=start)).json()
        expected = period(curve[1:-1])
        assert expected["max_drawdown"] == pytest.approx(-0.18)
        for item in aligned["items"]:
            assert expected.items() <= item["metrics"].items()
        for path in [personal, account, "/api/strategies/trend/shared"]:
            url = path + "?start=" + start
            assert (await owner.get(url)).json() == {"range": expected}
            if path.endswith("/shared"):
                assert (await guest.get(url)).json() == {"range": expected}
            else:
                assert (await other.get(url)).status_code == 404
                assert (await guest.get(url)).status_code == 401
