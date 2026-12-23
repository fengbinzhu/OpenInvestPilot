"""Synthetic public examples only."""

import asyncio
import json
import subprocess
import sys
from datetime import date

import pytest
from oip import engine
from oip.cli import backtest
from oip.config import ROOT
from oip.daily import process
from oip.db import Session, User
from oip.editing import check_code
from oip.metrics import classify, summarize
from oip.worker import once
from sqlalchemy import update
from test_api import client, inputs, register

BASE = "from akquant import Strategy\r\nclass A(Strategy):\r\n    def on_bar(self, bar):\r\n        pass\r\n"


@pytest.mark.parametrize(
    "value", ["getattr(obj,'public')", "hasattr(obj,'ok')", "getattr(obj,'price',0)"]
)
def test_literal(value):
    check_code(BASE.replace("pass", value))


@pytest.mark.parametrize(
    "value",
    [
        "getattr(obj, key)",
        "getattr(obj, f'{key}')",
        "getattr(obj,'x'+'y')",
        "hasattr(obj,'x' 'y')",
        "getattr(obj,'_x')",
        "obj._x",
        "obj.__class__",
        "setattr(obj,'x',1)",
        "delattr(obj,'x')",
        "vars(obj)",
        "dir(obj)",
        "globals()",
        "locals()",
        "fn=getattr",
        "hasattr(obj,'ok',None)",
        "import math",
        "open('test')",
        "if :",
    ],
)
def test_invalid_edit(value):
    with pytest.raises(ValueError, match="Line 4"):
        check_code(BASE.replace("pass", value))


def test_legacy_result_is_labelled_without_rewriting():
    from oip.api.handlers import personal_metrics

    original = {"full": {}}
    assert personal_metrics(original)["accounting_version"] == "akquant-legacy"
    assert "accounting_version" not in original


def test_line_endings():
    check_code(BASE.replace("\r\n", "\n"))
    with pytest.raises(ValueError, match="Line 1"):
        check_code(BASE.replace("\r\n", "\r"))


def test_costs_and_adjustments(monkeypatch):
    curve = [
        {"nav": 1, "benchmark": 1, "date": "2025-03-03"},
        {"nav": 1.2, "benchmark": 1, "date": "2025-03-04"},
    ]
    result = summarize(
        curve, [{"quantity": 2, "price": 11, "fee": 2, "slippage": 1}], 100, {}, 0, None
    )
    assert result["annual_trades"] == 126
    assert result["annual_turnover"] == pytest.approx(12.6)
    assert result["total_cost"] == 3
    assert result["cost_average"] == pytest.approx(3 / 110)
    assert result["cost_initial"] == 0.03

    def level(current, delta):
        return classify(
            {
                "current_weight": current,
                "weight_change": delta,
                "target_weight": current + delta,
            }
        )

    monkeypatch.setenv("OIP_SIGNAL_THRESHOLD", "0.01")
    assert level(0.1, 0.009) == "minor" and level(0.1, -0.01) == "major"
    assert (
        level(0, 0.001) == "entry"
        and level(0.001, -0.001) == "exit"
        and level(0.1, 0) == "hold"
    )
    monkeypatch.setenv("OIP_SIGNAL_THRESHOLD", "0.02")
    assert level(0.1, -0.01) == "minor"


async def admin(creds):
    async with Session.begin() as db:
        await db.execute(
            update(User).where(User.username == creds["username"]).values(is_admin=True)
        )


def dates(monkeypatch):
    for var in ("OIP_TIME_START", "OIP_STANDARD_START"):
        monkeypatch.setenv(var, "2025-03-03")
    monkeypatch.setenv("OIP_ASOF", "2025-03-14")


async def test_paths_and_dates(monkeypatch):
    dates(monkeypatch)
    async with client() as a:
        await admin(await register(a))
        path = "/api/strategies/rotation"
        assert (
            await a.patch(
                path + "/profile",
                json={"standard_start": "2025-03-03", "standard_end": "2025-03-14"},
            )
        ).status_code == 200
        v = (await a.get(path)).json()
        payload = dict(inputs(v), end="2025-03-14")
        paper = {
            "version_id": v["version_id"],
            "amount": 1000000,
            "start": payload["start"],
        }
        monkeypatch.setenv("OIP_REPLAY", "0")
        assert (await a.post("/api/papers", json=paper)).status_code == 403
        monkeypatch.setenv("OIP_REPLAY", "1")
        replay = (await a.post("/api/papers", json=paper)).json()
        assert replay["replay"]
        await process(end=payload["end"])
        del paper["start"]
        # The whole account is invested, so the first position has to go first.
        assert (await a.post("/api/papers", json=paper)).status_code == 409
        sold = await a.post("/api/papers/" + replay["id"] + "/redeem")
        assert sold.status_code == 200
        paper["amount"] = 100000
        actual = (await a.post("/api/papers", json=paper)).json()
        assert not actual["replay"] and actual["start"] == "2025-03-17"
        j = (await a.post("/api/backtests", json=payload)).json()
        assert await once()
        data = (await a.get("/api/backtests/" + j["id"] + "/result")).json()
        shared = (await a.get(path + "/shared")).json()
        sim = (await a.get("/api/papers/" + replay["id"])).json()
        raw = await asyncio.to_thread(
            subprocess.check_output,
            [
                sys.executable,
                "-m",
                "oip.cli",
                "backtest",
                "--strategy",
                str(ROOT / "backend/examples/rotation"),
                "--start",
                payload["start"],
                "--end",
                payload["end"],
            ],
        )
        cli = json.loads(raw.splitlines()[-1])
        assert cli["curve"] == sim["curve"] == shared["curve"] == data["curve"]
        assert cli["metrics"]["accounting_version"] == "fills-v1"
        assert data["metrics"] == shared["metrics"] == sim["metrics"]
        assert (
            await a.patch(path + "/profile", json={"standard_end": "2025-03-10"})
        ).status_code == 200
        await process(end=payload["end"])
        assert (await a.get(path + "/shared")).json()["curve"][-1][
            "date"
        ] == "2025-03-10"
        await a.patch(
            path + "/profile", json={"standard_start": None, "standard_end": None}
        )


async def test_injected_mismatch(monkeypatch):
    from oip import worker

    original = engine.settle

    def broken(curve, *args):
        cash = original(curve, *args)
        curve[-1]["nav"] += 1
        return cash

    async def execute(job, version, timeout):
        backtest(ROOT / "backend/examples/trend", **job.inputs)
        pytest.fail("Expected reconciliation failure")

    monkeypatch.setattr(engine, "settle", broken)
    monkeypatch.setattr(worker, "execute", execute)
    async with client() as a:
        await register(a)
        j = (
            await a.post(
                "/api/backtests",
                json=inputs((await a.get("/api/strategies/trend")).json()),
            )
        ).json()
        assert await once()
        job = (await a.get("/api/backtests/" + j["id"])).json()
        assert job["status"] == "failed" and "terminal equity" in job["error"]


async def test_studio_and_community(monkeypatch):
    dates(monkeypatch)
    async with client() as a, client() as b, client() as guest, client() as moderator:
        await register(a)
        await register(b)
        await admin(await register(moderator))
        url = "/api/strategies/trend"

        def version(v):
            return "/api/versions/" + v["version_id"]

        locked = (await a.post(url + "/copy")).json()
        assert (await a.get(version(locked) + "/code")).status_code == 404
        assert (
            await a.post(
                version(locked) + "/publish",
                json={"name": "Locked", "code_public": True},
            )
        ).status_code == 403
        assert (
            await moderator.patch(
                url + "/profile", json={"code_public": True, "hidden": False}
            )
        ).status_code == 200
        original = (await a.get(url)).json()
        clone = (await a.post(url + "/copy")).json()
        assert (await guest.get(version(clone) + "/code")).status_code == 404
        code = (await a.get(version(clone) + "/code")).json()["code"]
        edit = {
            # Constants, helpers and the class name sit outside the old markers.
            "code": code.replace("class Trend", "LOT = 200\n\n\nclass Renamed").replace(
                "quantity=100", "quantity=LOT"
            ),
            "note": "Two lots",
        }
        assert edit["code"] != code
        assert (await a.post(version(original) + "/edit", json=edit)).status_code == 404
        for bad in (
            code.replace("Strategy)", "object)"),
            code.replace(
                "on_bar(self, bar)", "on_cross_section(self, trading_date, timestamp)"
            ),
            code.replace("quantity=100", "quantity=obj._x"),
        ):
            r = await a.post(version(clone) + "/edit", json=dict(edit, code=bad))
            assert r.status_code == 400 and "Line" in r.json()["detail"]
        saved = (await a.post(version(clone) + "/edit", json=edit)).json()
        assert saved["revision"] == 2 and saved["source_id"] == clone["version_id"]
        assert "LOT = 200" in (await a.get(version(saved) + "/code")).json()["diff"]
        for item in (clone, saved):
            j = (await a.post("/api/backtests", json=inputs(item))).json()
            assert await once()
            assert (await a.get("/api/backtests/" + j["id"])).json()[
                "status"
            ] == "succeeded"
        pub = (
            await a.post(
                version(saved) + "/publish",
                json={"name": "Synthetic", "code_public": True},
            )
        ).json()
        path = "/api/strategies/" + pub["id"]
        await a.patch(
            "/api/strategies/" + saved["id"], json={"summary": "private change"}
        )
        assert (await guest.get(path)).json()["summary"] != "private change"
        assert (await guest.get(path)).json()["latest"] is None
        assert (await guest.get(version(pub) + "/code")).status_code == 200
        assert (
            await b.post(path + "/follow", json={"following": True})
        ).status_code == 200
        copy = (await b.post(path + "/copy")).json()
        await process(end="2025-03-14")
        assert (await guest.get(path + "/shared")).status_code == 200
        paper = (
            await b.post(
                "/api/papers",
                json={"version_id": pub["version_id"], "amount": 100000},
            )
        ).json()
        monkeypatch.setenv("OIP_ASOF", "2025-03-17")
        await process(end="2025-03-17")
        history = (await b.get("/api/papers/" + paper["id"])).json()
        assert history["curve"]
        thread = version(pub) + "/comments"
        text = "<img src=x onerror=alert(1)>"
        c = (await b.post(thread, json={"text": text})).json()["id"]
        assert (await guest.get(thread)).json()[0]["text"] == text
        assert "esc(c.text" in (ROOT / "web/strategy.js").read_text("utf8")
        reply = (await a.post(thread, json={"text": "reply", "parent_id": c})).json()[
            "id"
        ]
        assert (
            await a.post(thread, json={"text": "nested", "parent_id": reply})
        ).status_code == 400

        def remove(id):
            return "/api/comments/" + id + "/delete"

        assert (await b.post(remove(reply))).status_code == 403
        assert (await moderator.post(remove(reply))).status_code == 200
        assert (await b.post(remove(c))).status_code == 200
        for i in range(4):
            assert (await b.post(thread, json={"text": "ok"})).status_code == 201
        assert (await b.post(thread, json={"text": "slow"})).status_code == 429
        assert (await b.post(path + "/withdraw")).status_code == 404
        assert (await a.post(path + "/withdraw")).status_code == 200
        for link in (path, path + "/shared", thread, version(pub) + "/code"):
            assert (await b.get(link)).status_code == 404
        assert (await b.get(version(copy) + "/code")).status_code == 200
        assert (await b.get("/api/papers")).json()[0]["frozen"]
        monkeypatch.setenv("OIP_ASOF", "2025-03-18")
        await process(end="2025-03-18")
        assert (await b.get("/api/papers/" + paper["id"])).json() == history
        await moderator.patch(
            url + "/profile", json={"code_public": False, "hidden": True}
        )


async def test_generation(monkeypatch):
    dates(monkeypatch)
    monkeypatch.setenv("OIP_GENERATOR_CMD", "")
    async with client() as a, client() as b:
        await register(a)
        await register(b)
        payload = {"pool": ["sz.000001"], "kind": "time", "constraints": "synthetic"}
        path = "/api/generations"
        assert (
            await a.post(path, json=dict(payload, pool=["sz.999999"]))
        ).status_code == 400

        async def submit():
            job = (await a.post(path, json=payload)).json()
            assert job["position"] == 1 and job["status"] == "queued"
            return path + "/" + job["id"]

        url = await submit()
        assert (await b.post(url + "/cancel")).status_code == 404
        assert (await a.post(url + "/cancel")).json()["status"] == "cancelled"
        url = await submit()
        assert await once()
        result = (await a.get(url)).json()
        assert result["placeholder"] and result["status"] == "succeeded", result
        assert await once()
        v = (await a.get("/api/strategies/" + result["project_id"])).json()
        assert v["placeholder"] and v["oos_start"] == date.today().isoformat()
        assert v["latest"]["status"] == "succeeded"
        monkeypatch.setenv(
            "OIP_GENERATOR_CMD",
            json.dumps([sys.executable, "-c", "import time;time.sleep(10)"]),
        )
        monkeypatch.setenv("OIP_GENERATION_TIMEOUT", "0.15")
        url = await submit()
        assert await once()
        assert "timed out" in (await a.get(url)).json()["error"]
        monkeypatch.setenv("OIP_GENERATION_TIMEOUT", "30")
        url = await submit()
        task = asyncio.create_task(once())
        for _ in range(100):
            if (await a.get(url)).json()["status"] == "running":
                break
            await asyncio.sleep(0.02)
        assert (await a.post(url + "/cancel")).status_code == 200
        await asyncio.wait_for(task, 3)
        assert (await a.get(url)).json()["status"] == "cancelled"
        external = """import sys,json
data=json.load(sys.stdin)
assert data['kind']=='time' and data['pool']==['sz.000001'] and data['constraints']=='synthetic'
print(json.dumps({'code':data['base'].replace('quantity=100','quantity=200'),'summary':'Synthetic adapter'}))
"""
        monkeypatch.setenv(
            "OIP_GENERATOR_CMD", json.dumps([sys.executable, "-c", external])
        )
        url = await submit()
        assert await once()
        result = (await a.get(url)).json()
        assert not result["placeholder"] and result["status"] == "succeeded", result
        assert await once()
        strategy = (await a.get("/api/strategies/" + result["project_id"])).json()
        assert (
            strategy["summary"] == "Synthetic adapter"
            and strategy["latest"]["status"] == "succeeded"
        )
