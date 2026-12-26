"""Backtest history and results side by side over the same days."""

import json

import pytest
from oip.config import strategy_dir
from oip.daily import process
from oip.db import Result, Session
from oip.metrics import period
from oip.worker import once
from test_api import client, register


@pytest.fixture(autouse=True)
def market(monkeypatch):
    monkeypatch.setenv("OIP_STANDARD_START", "2025-03-03")
    monkeypatch.setenv("OIP_TIME_START", "2025-03-03")
    monkeypatch.setenv("OIP_ASOF", "2025-03-14")


async def detail(c, id):
    return (await c.get("/api/strategies/" + id)).json()


async def run(c, v, start="2025-03-03", end="2025-03-28", **params):
    body = {
        "version_id": v["version_id"],
        "start": start,
        "end": end,
        "params": {**v["params"], **params},
    }
    r = await c.post("/api/backtests", json=body)
    assert r.status_code == 202, r.text
    assert await once()
    return r.json()["id"]


async def compare(c, *keys, **extra):
    return await c.get("/api/comparison", params={"items": ",".join(keys), **extra})


async def test_history(monkeypatch):
    async with client() as a, client() as b, client() as guest:
        await register(a)
        await register(b)
        assert (await guest.get("/api/backtests")).status_code == 401
        assert (await a.get("/api/backtests")).json() == {"items": [], "more": False}
        trend, rotation = await detail(a, "trend"), await detail(a, "rotation")
        first = await run(a, trend)
        second = await run(a, rotation)
        failed = await run(a, trend, "2030-01-01", "2030-02-01")
        await run(b, trend)

        rows = (await a.get("/api/backtests")).json()["items"]
        assert [r["id"] for r in rows] == [failed, second, first]
        assert rows[0]["status"] == "failed" and rows[0]["error"]
        assert rows[0]["metrics"] is None
        assert rows[2]["strategy_id"] == "trend" and rows[2]["revision"] == 1
        assert rows[2]["metrics"]["full"]["observations"] == 19
        assert rows[2]["inputs"]["params"] == trend["params"]

        async def ids(**params):
            r = await a.get("/api/backtests", params=params)
            return [x["id"] for x in r.json()["items"]]

        assert await ids(strategy="rotation") == [second]
        assert await ids(q=trend["name"][:4].upper()) == [failed, first]
        assert await ids(q="%") == []

        for id in (first, failed):
            path = "/api/backtests/" + id
            assert (await b.patch(path, json={"memo": "!"})).status_code == 404
            assert (await a.patch(path, json={"memo": "x" * 201})).status_code == 400
            assert (
                await a.patch(path, json={"memo": "only me %", "favorite": True})
            ).status_code == 204
            assert "memo" not in (await a.get(path)).json()
        assert await ids(favorite=True, q="%") == [failed, first]
        assert await ids(favorite=True, q="ONLY ME", before=failed) == [first]
        assert "only me" not in (await compare(a, "b:" + first, "b:" + second)).text
        assert "only me" not in (await b.get("/api/backtests")).text
        assert (await a.patch(path, json={"favorite": False})).status_code == 204
        assert await ids(favorite=True) == [first]
        assert await ids(q="%") == [failed, first]

        assert (await a.patch(path, json={"memo": "字" * 200})).status_code == 204
        assert await ids(q="%") == [first]
        assert (await a.patch(path, json={"memo": ""})).status_code == 204

        # A run that arrives between two pages neither repeats nor hides one.
        monkeypatch.setattr("oip.api.compare.PAGE", 2)
        page = (await a.get("/api/backtests")).json()
        assert page["more"] and len(page["items"]) == 2
        await run(a, trend)
        assert await ids(before=page["items"][-1]["id"]) == [first]
        r = await b.get("/api/backtests", params={"before": first})
        assert r.status_code == 404


async def test_note_during_an_active_run():
    from oip.db import Job

    async with client() as a:
        await register(a)
        v = await detail(a, "trend")
        submitted = await a.post(
            "/api/backtests",
            json={
                "request_id": "a" * 32,
                "version_id": v["version_id"],
                "params": v["params"],
                "start": "2025-03-03",
                "end": "2025-03-28",
            },
        )
        key = submitted.json()["id"]
        path = "/api/backtests/" + key
        assert (await a.patch(path, json={"favorite": True})).status_code == 204
        async with Session.begin() as db:
            (await db.get(Job, key)).status = "running"
        assert (await a.patch(path, json={"memo": "active"})).status_code == 204
        row = (await a.get("/api/backtests?favorite=true&q=active")).json()["items"][0]
        assert row["inputs"]["request_id"] == "a" * 32
        assert (
            row["id"] == key and row["memo"] == "active" and row["status"] == "running"
        )
        async with Session.begin() as db:
            (await db.get(Job, key)).status = "cancelled"


async def test_comparison():
    async with client() as a, client() as b, client() as guest:
        await register(a)
        await register(b)
        trend, rotation = await detail(a, "trend"), await detail(a, "rotation")
        whole = await run(a, trend)
        late = await run(a, rotation, "2025-03-10", "2025-03-21")
        one, two = "b:" + whole, "b:" + late

        got = (await compare(a, one, two)).json()
        assert got["start"] == "2025-03-10" and got["end"] == "2025-03-21"
        assert got["dates"][0] == got["start"] and len(got["dates"]) == 10
        assert got["differs"] == [] and got["synthetic"]
        long, short = got["items"]
        assert long["start"] == "2025-03-03" and short["start"] == "2025-03-10"
        assert long["nav"][0] == short["nav"][0] == got["base"][0] == 1
        for kind in ("positions", "trades"):
            path = f"/api/result-rows?item={one}&kind={kind}"
            assert (await b.get(path)).status_code == 404
            assert (await guest.get(path)).status_code == 404
            records = (await a.get(path)).json()["rows"]
            assert records
            d = got["end"]
            day = (await a.get(f"/api/backtests/{whole}/result?day={d}")).json()
            assert (
                records[d]
                if kind == "positions"
                else [t for t in records if t["date"] == d]
            ) == day[kind]
        assert (
            await a.get(f"/api/result-rows?item={one}&kind=inputs")
        ).status_code == 400
        curve = (await a.get(f"/api/backtests/{whole}/result")).json()["curve"]
        part = [p for p in curve if "2025-03-10" <= p["date"] <= "2025-03-21"]
        want = period(part)
        assert all(long["metrics"][k] == v for k, v in want.items())
        # Fills before the shared window are not counted in it.
        full = (await a.get(f"/api/backtests/{late}/result")).json()["metrics"]
        assert short["metrics"]["trades"] == full["trades"]
        assert short["metrics"]["cost_initial"] == pytest.approx(full["cost_initial"])
        assert short["metrics"]["sharpe"] == full["full"]["sharpe"]
        matrix = got["correlation"]
        assert matrix[0][1] == matrix[1][0] and matrix[0][0] == pytest.approx(1)

        # A weekend counts from the Friday before it.
        later = (await compare(a, one, two, start="2025-03-16")).json()
        path = f"/api/backtests/{late}/result?start=2025-03-16"
        assert (await guest.get(path)).status_code == 401
        assert (await b.get(path)).status_code == 404
        selected = (await a.get(path)).json()["range"]
        assert selected["start"] == "2025-03-14" and selected["end"] == "2025-03-21"
        assert selected.items() <= later["items"][1]["metrics"].items()
        assert selected["benchmark_return"] == pytest.approx(
            selected["cumulative"] - selected["excess"]
        )
        assert later["start"] == "2025-03-14" and later["bounds"] == {
            "start": "2025-03-10",
            "end": "2025-03-21",
        }

        assert (await compare(a, one, one)).status_code == 400
        assert (await compare(a, one)).status_code == 400
        assert (await compare(a, one, "x:1")).status_code == 400
        assert (await compare(a, *[f"b:{i}" for i in range(6)])).status_code == 400
        assert (await compare(b, one, two)).status_code == 404
        overlap = f"/api/comparison/overlap?items={one},{two}"
        assert (await b.get(overlap)).status_code == 404
        assert (await guest.get(overlap)).status_code == 404
        assert (await a.get(overlap + "&day=2025-03-03")).status_code == 404
        assert (await a.get(overlap)).json()["day"] == got["end"]
        assert (await compare(guest, one, two)).status_code == 404
        early = await run(a, trend, "2025-03-03", "2025-03-07")
        assert (await compare(a, "b:" + early, two)).status_code == 409
        failed = await run(a, trend, "2030-01-01", "2030-02-01")
        assert (await compare(a, one, "b:" + failed)).status_code == 409


async def test_shared_and_different_settings(monkeypatch):
    async with client() as a, client() as guest:
        await register(a)
        trend = await detail(a, "trend")
        assert (await compare(guest, "s:trend", "s:rotation")).status_code == 404
        path = "/api/strategies/trend/shared?start=2025-03-09"
        assert (await guest.get(path)).status_code == 404
        await process(end="2025-03-14")
        got = (await compare(guest, "s:trend", "s:rotation")).json()
        assert [i["shared"] for i in got["items"]] == [True, True]
        assert got["end"] == "2025-03-14"
        records = (
            await guest.get("/api/result-rows?item=s:rotation&kind=positions")
        ).json()["rows"]
        assert max(records) == got["end"]
        # Every shared holding comes with its name.
        same = "/api/comparison/overlap?items=s:rotation,s:trend"
        held = (await guest.get(same)).json()
        common = held["pairs"][0]["common"]
        assert set(held["names"]) == set(common)
        public = (await guest.get("/api/strategies/trend/shared")).json()
        selected = (await guest.get(path)).json()["range"]
        aligned = (
            await compare(guest, "s:trend", "s:rotation", start="2025-03-09")
        ).json()
        assert selected["start"] == "2025-03-07" and selected["end"] == got["end"]
        assert selected.items() <= aligned["items"][0]["metrics"].items()
        assert (
            got["items"][0]["metrics"]["sharpe"] == public["metrics"]["full"]["sharpe"]
        )

        plain = await run(a, trend)
        monkeypatch.setenv("OIP_SLIPPAGE_BPS", "50")
        dear = await run(a, trend)
        got = (await compare(a, "b:" + plain, "b:" + dear, "s:trend")).json()
        assert got["differs"] == ["slippage"]

        # Results from before the accounting change lack slippage per fill.
        async with Session.begin() as db:
            stored = await db.get(Result, plain)
            stored.metrics = {
                k: stored.metrics[k] for k in ("nav", "cumulative", "sharpe")
            }
            path = strategy_dir() / stored.files["trades"]
        fills = json.loads(path.read_text("utf-8"))
        for t in fills:
            t.pop("slippage")
        path.write_text(json.dumps(fills), "utf-8")
        got = (await compare(a, "b:" + plain, "b:" + dear)).json()
        assert "accounting" in got["differs"]
        assert got["items"][0]["metrics"]["cost_initial"] is None
        assert got["items"][0]["metrics"]["trades"] == len(fills)

        path.unlink()
        r = await compare(a, "b:" + plain, "b:" + dear)
        assert r.status_code == 503


def test_weight_overlap():
    from oip.api.compare import overlap

    def book(weights):
        rows = {
            d: [{"symbol": s, "weight": w} for s, w in holdings.items()]
            for d, holdings in zip(("a", "b", "c"), weights)
        }
        return {
            "document": {
                "curve": [{"date": d} for d in rows],
                "positions": rows,
                "snapshot": {"names": {"x": "Shared", "z": "Other"}},
            }.__getitem__
        }

    a = book([{}, {"x": 0.4}, {"x": 0.3, "y": 0.3}])
    b = book([{"y": 0.1}, {"z": 0.4}, {"x": 0.2, "z": 0.2}])
    got = overlap([a, b], None, None)["pairs"][0]
    assert got == {
        "a": 0,
        "b": 1,
        "score": 0.5,
        "common": ["x"],
        "average": 0.25,
        "count": 2,
    }
    # Only instruments in the answer are named.
    assert overlap([a, b], None, None)["names"] == {"x": "Shared"}
    assert overlap([a, b], None, "a")["pairs"][0]["score"] is None
    assert overlap([a, b], "b", "b")["pairs"][0]["score"] == 0
    assert len(overlap([a, b, a, b, b], None, None)["pairs"]) == 10
    missing = {"document": lambda name: a["document"](name) if name == "curve" else {}}
    hidden = overlap([a, missing], None, None)
    assert hidden["unavailable"] == [1] and not hidden["pairs"][0]["common"]
