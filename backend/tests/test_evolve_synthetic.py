import asyncio
import json
import re
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from oip import evolve, worker
from oip.api import chat
from oip.db import Job, Session, now
from oip.evolve import score
from oip.evolve.search import Search, Unusable, apply, split
from sqlalchemy import select
from test_api import client, register
from test_chat import GOOD, Model, fenced

BODY = {
    "train": ["2025-03-03", "2025-03-20"],
    "test": ["2025-03-21", "2025-03-28"],
    "goal": "Trade less",
    "lang": "en",
}


def test_edits():
    code = "a = 1\nb = 2\n"
    block = "<<<<<<< SEARCH\n{}\n=======\n{}\n>>>>>>> REPLACE\n"
    assert apply(code, "Why\n" + block.format("a = 1", "a = 3")) == "a = 3\nb = 2\n"
    # One mistranscribed block does not lose the other.
    text = block.format("missing", "x") + block.format("b = 2", "b = 4")
    assert apply(code, text) == "a = 1\nb = 4\n"
    with pytest.raises(Unusable):
        apply(code, block.format("missing", "x"))
    with pytest.raises(Unusable):
        apply(code, "no edit")
    answer = "<think>x</think>\n**Fewer trades.**\n```python\nclass A:\n    pass\n```"
    assert split(answer) == ("Fewer trades.", "class A:\n    pass\n")
    assert split("nothing")[1] is None
    assert (
        split("卖得更早。以下是完整代码：\n```python\nclass A: 1\n```")[0]
        == "卖得更早。"
    )


def curve(days, growth):
    return [{"date": d, "nav": growth**i, "benchmark": 1.0} for i, d in enumerate(days)]


def test_score():
    days = [
        f"{y}-{m:02d}-{d:02d}"
        for y in (2020, 2021)
        for m in range(1, 13)
        for d in range(1, 21)
    ]
    points = curve(days + ["2022-01-04"], 1.001)
    parts = score.windows(points)
    # The single day of 2022 joins 2021, and every year starts at the previous close.
    assert [(p[0]["date"], p[-1]["date"]) for p in parts] == [
        ("2020-01-01", "2020-12-20"),
        ("2020-12-20", "2022-01-04"),
    ]
    trades = [{"date": d, "side": "sell"} for d in days[::4]]
    base = score.evaluate(points, trades)
    assert 0 < base["score"] < 100 and len(base["windows"]) == 2
    # Hardly trading any more costs points, trading more earns nothing by itself.
    few = score.evaluate(points, trades[::20], base["floor"])
    assert few["score"] < base["score"] / 2
    assert score.evaluate(points, trades * 3, base["floor"])["score"] == base["score"]
    assert score.evaluate(points, [])["error"] == "No trades"
    assert score.reward(0.2, -0.15, 1, 1) == pytest.approx(50)


async def test_search_keeps_the_best_and_remembers():
    asked = []

    async def ask(system, request):
        asked.append(request)
        return "Summary"

    items = [
        {"n": i, "code": f"c{i}", "score": float(i), "windows": [], "error": None}
        for i in range(6)
    ]
    items[3]["error"] = "Broken"
    search = Search(ask, "", goal="Trade less", seed="s")
    base, _, feedback = await search.step(items, 6)
    assert feedback == "Summary" and base["n"] != 3
    # Five summaries, one shared memory and the gradient itself.
    assert len(asked) == 7 and search.memory == "Summary"
    assert "Trade less" in asked[-1] and "Past Experience" in asked[-1]
    assert (await search.step(items, 6))[0] == base  # Repeatable after a restart


class Writer(Model):
    """Answers by prompt, because the size of each step is drawn at random."""

    fail = False
    broken = False
    source = GOOD

    def __init__(self, monkeypatch):
        super().__init__(monkeypatch)
        self.prompts = []

    def reply(self, request):
        body = json.loads(request.content)
        system, text = (m["content"] for m in body["messages"])
        self.prompts.append(text)
        if self.fail and len(self.prompts) > 4:
            answer = 503
        elif text.startswith("# Task"):
            answer = "Change the window."
        elif text.startswith("Debug"):
            self.broken = False
            answer = "Fixed.\n" + fenced(self.fresh())
        elif "SEARCH/REPLACE" in system:
            answer = "no usable edit"
        else:
            code = "import os\n" + self.source if self.broken else self.fresh()
            answer = "Uses another window.\n" + fenced(code)
        self.answers = [answer]
        return super().reply(request)

    def fresh(self):
        return self.source.replace(
            "weight=0.95", f"weight={0.95 - len(self.prompts) * 0.01:.2f}"
        )


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(evolve, "DAYS", (5, 3))
    monkeypatch.setattr(evolve, "ROUNDS", 3)
    monkeypatch.setattr(evolve, "WAITS", ())
    runs = []

    async def compute(args, timeout, job):
        """Skip the engine: smaller target weights score better."""
        from pathlib import Path

        path = Path(args["path"])
        target = float(
            re.search(r"weight=(0\.\d+)", (path / "strategy.py").read_text())[1]
        )
        score = (96 - round(100 * target)) * 100
        runs.append((path.name, args["start"]))
        out = path / "runs" / args["job_id"]
        out.mkdir(parents=True)
        days = [f"2025-03-{d:02d}" for d in range(3, 21)]
        (out / "curve.json").write_text(json.dumps(curve(days, 1 + score / 1e6)))
        trades = [{"date": days[4], "side": s} for s in ("buy", "sell")]
        (out / "trades.json").write_text(json.dumps(trades))

    monkeypatch.setattr(worker, "compute", compute)
    return runs


async def begin(c, code=GOOD, **changes):
    fields = {"code": code, "name": "Mine", "symbol": "sz.000001"}
    v = (await c.post("/api/strategies", json=fields)).json()
    r = await c.post(
        f"/api/versions/{v['version_id']}/evolve", json={**BODY, **changes}
    )
    return v, r


async def test_evolution(monkeypatch, quick):
    model = Writer(monkeypatch)
    model.broken = True
    monkeypatch.setenv("OIP_EVOLVE_EFFORT", "low")
    monkeypatch.setenv("OIP_AI_MODEL", "o3-mini")
    async with client() as c, client() as other:
        assert (await c.get("/api/evolutions")).status_code == 401
        await register(c)
        await register(other)
        found = (await c.get("/api/evolutions")).json()
        assert found["rounds"] == 3 and found["train"][1] < found["test"][0]
        for bad in (
            {"test": ["2025-03-10", "2025-03-28"]},
            {"train": ["2025-03-19", "2025-03-20"]},
            {"train": ["2025-13-19", "2025-13-20"]},
            {"test": ["2025-03-21", "2030-03-28"]},
        ):
            assert (await begin(c, **bad))[1].status_code == 400
        v, r = await begin(c)
        assert r.status_code == 202 and r.json()["position"] == 1
        job = r.json()["id"]
        assert (await begin(c))[1].status_code == 409
        path = f"/api/versions/{v['version_id']}/evolve"
        assert (await other.post(path, json=BODY)).status_code == 404
        for url in (f"/api/evolutions/{job}", f"/api/evolutions/{job}/rounds/0"):
            assert (await other.get(url)).status_code == 404
        # The ordinary queue leaves it alone.
        assert await worker.claim(10) is None
        assert await evolve.once()
        done = (await c.get(f"/api/evolutions/{job}")).json()
        assert done["status"] == "succeeded" and done["step"] is None
        assert [i["n"] for i in done["items"]] == [0, 1, 2, 3]
        # The forbidden import was repaired within its round.
        assert not any(i["error"] for i in done["items"])
        assert any(t.startswith("Debug") for t in model.prompts)
        assert done["best"] == max(done["items"], key=lambda i: i["score"])["n"] > 0
        assert set(done["test_result"]) == {"base", "best"}
        assert done["tokens"]["input"] > 0
        assert all(s["reasoning_effort"] == "low" for s in model.seen)
        assert not {"memory", "floor"} & set(done)
        # The test period is only touched after the search has ended.
        assert [s for _, s in quick] == ["2025-03-03"] * 4 + ["2025-03-21"] * 2
        listed = await c.get("/api/evolutions", params={"strategy": v["id"]})
        assert [j["id"] for j in listed.json()["jobs"]] == [job]
        original = (await c.get(f"/api/evolutions/{job}/rounds/0")).json()["code"]
        assert original.replace("\r\n", "\n") == GOOD

        notes = (await c.get("/api/alerts")).json()
        assert notes["unread"] == 1 and notes["items"][0]["better"] is True
        assert (await other.get("/api/alerts")).json()["items"] == []
        id = notes["items"][0]["id"]
        await c.post("/api/alerts/read", json={"ids": [id]})
        assert (await c.get("/api/alerts")).json()["unread"] == 0

        adopt = f"/api/evolutions/{job}/adopt"
        assert (await other.post(adopt, json={"note": "x"})).status_code == 404
        saved = await c.post(adopt, json={"note": "Evolved"})
        assert saved.status_code == 201 and saved.json()["revision"] == 2
        assert (await c.post(adopt, json={"note": "Again"})).status_code == 409
        code = await c.get(f"/api/versions/{saved.json()['version_id']}/code")
        best = await c.get(f"/api/evolutions/{job}/rounds/{done['best']}")
        assert code.json()["code"] == best.json()["code"]


async def test_newer_version_is_not_replaced_silently(monkeypatch, quick):
    Writer(monkeypatch)
    async with client() as c:
        await register(c)
        v, r = await begin(c)
        job = r.json()["id"]
        assert await evolve.once()
        edited = GOOD + "\n# My own edit\n"
        url = f"/api/versions/{v['version_id']}/edit"
        mine = (await c.post(url, json={"note": "Mine", "code": edited})).json()
        adopt = f"/api/evolutions/{job}/adopt"
        for body in ({}, {"onto": v["version_id"]}):
            r = await c.post(adopt, json={"note": "Evolved", **body})
            assert r.status_code == 409
            newer = {"version_id": mine["version_id"], "revision": 2}
            assert r.json()["latest"] == newer
        # As a strategy of its own it leaves the edited one alone.
        copy = await c.post(adopt, json={"note": "Evolved", "copy": True})
        assert copy.status_code == 201, copy.text
        assert copy.json()["id"] != v["id"] and copy.json()["mine"]
        now = (await c.get("/api/strategies/" + v["id"])).json()
        assert now["version_id"] == mine["version_id"]
        assert (await c.post(adopt, json={"note": "Again"})).status_code == 409

        v, r = await begin(c)
        assert await evolve.once()
        url = f"/api/versions/{v['version_id']}/edit"
        mine = (await c.post(url, json={"note": "Mine", "code": edited})).json()
        adopt = f"/api/evolutions/{r.json()['id']}/adopt"
        body = {"note": "Evolved", "onto": mine["version_id"]}
        saved = await c.post(adopt, json=body)
        assert saved.status_code == 201 and saved.json()["revision"] == 3


def test_default_periods_are_always_valid():
    first = date(2024, 6, 3)
    for n in (180, 200, 218, 236, 400):
        days = [(first + timedelta(days=k)).isoformat() for k in range(n)]
        market = SimpleNamespace(first=days[0], last=days[-1], dates=days)
        train, test = evolve.ranges(market)
        assert evolve.valid(market, train, test) is None, n
    # Long history that ends soon after the usual start of the test period.
    days = [(date(2018, 1, 1) + timedelta(days=k)).isoformat() for k in range(2200)]
    market = SimpleNamespace(first=days[0], last=days[-1], dates=days)
    assert evolve.valid(market, *evolve.ranges(market)) is None


async def test_evolution_resumes_and_cancels(monkeypatch, quick):
    model = Writer(monkeypatch)
    async with client() as c:
        await register(c)
        _, r = await begin(c)
        url = f"/api/evolutions/{r.json()['id']}"
        # Two rounds in, the worker disappears.
        run = evolve.Run(*await evolve.claim())
        first = evolve.Run.round

        async def crash(self, search, items, n):
            if n == 2:
                raise asyncio.CancelledError
            await first(self, search, items, n)

        monkeypatch.setattr(evolve.Run, "round", crash)
        with pytest.raises(asyncio.CancelledError):
            await run.work()
        monkeypatch.setattr(evolve.Run, "round", first)
        assert not await evolve.once()  # Still leased
        async with Session.begin() as db:
            (await db.get(Job, run.job.id)).deadline = now()
        before = (await c.get(url)).json()["items"]
        assert await evolve.once()
        done = (await c.get(url)).json()
        assert done["status"] == "succeeded" and done["items"][:2] == before
        assert [i["n"] for i in done["items"]] == [0, 1, 2, 3]

        # The service goes away: keep what was found instead of failing.
        _, r = await begin(c)
        model.prompts.clear()
        model.fail = True
        assert await evolve.once()
        done = (await c.get(f"/api/evolutions/{r.json()['id']}")).json()
        assert done["status"] == "succeeded" and done["stopped"] == "service"
        assert 1 < len(done["items"]) < 4
        model.fail = False

        _, r = await begin(c)
        url = f"/api/evolutions/{r.json()['id']}"
        run = evolve.Run(*await evolve.claim())
        assert (await c.post(url + "/cancel")).status_code == 200
        with pytest.raises(evolve.Stopped):
            await run.save("base")
        assert (await c.post(url + "/cancel")).status_code == 404
        # Cancelled runs count, the model was already asked.
        assert (await begin(c))[1].status_code == 429
        async with Session() as db:
            row = await db.scalar(select(Job).where(Job.id == run.job.id))
            assert (row.status, row.slot) == ("cancelled", None)


async def test_evolution_with_the_engine(monkeypatch):
    """One round through the real isolated backtest."""
    monkeypatch.setattr(evolve, "DAYS", (5, 3))
    monkeypatch.setattr(evolve, "ROUNDS", 1)
    plain = GOOD
    Writer(monkeypatch).source = plain
    async with client() as c:
        await register(c)
        _, r = await begin(c, plain)
        assert await evolve.once()
        done = (await c.get(f"/api/evolutions/{r.json()['id']}")).json()
        assert done["status"] == "succeeded", done["error"]
        assert done["items"][0]["windows"], done
        assert "curve" not in done["test_result"]["base"]
        assert (await c.get(f"/api/evolutions/{r.json()['id']}/rounds/0/curve")).json()[
            "curve"
        ]
    folder = evolve.folder(r.json()["id"], 0)
    assert not (folder / "runs").exists()


async def test_off(monkeypatch):
    async with client() as c:
        await register(c)
        monkeypatch.delenv("OIP_AI_URL", raising=False)
        assert not chat.configured()
        assert (await begin(c))[1].status_code == 503


async def test_resume_mid_evaluation_without_rebilling(quick, monkeypatch):
    from oip.db import BacktestUse
    from sqlalchemy import select

    model = Writer(monkeypatch)
    async with client() as c:
        await register(c)
        await begin(c)
        run = evolve.Run(*await evolve.claim())
        real = worker.compute

        async def interrupt(args, timeout, job):
            if args["path"].endswith("/1"):
                raise asyncio.CancelledError
            return await real(args, timeout, job)

        monkeypatch.setattr(worker, "compute", interrupt)
        with pytest.raises(asyncio.CancelledError):
            await run.work()
        count = len(model.prompts)
        async with Session.begin() as db:
            task = await db.get(Job, run.job.id)
            assert task.snapshot["pending_round"]["item"]["n"] == 1
            before = list(
                await db.scalars(select(BacktestUse.id).filter_by(owner=task.owner))
            )
            task.deadline = now()
        retry = evolve.Run(*await evolve.claim())
        with pytest.raises(asyncio.CancelledError):
            await retry.work()
        assert len(model.prompts) == count
        async with Session.begin() as db:
            assert set(
                await db.scalars(select(BacktestUse.id).filter_by(owner=task.owner))
            ) == set(before)
            (await db.get(Job, task.id)).deadline = now()
        monkeypatch.setattr(worker, "compute", real)
        assert await evolve.once()
        async with Session() as db:
            assert (await db.get(Job, task.id)).status == "succeeded"


@pytest.mark.parametrize("rounds", [1, 20])
async def test_checkpoints_and_admission(monkeypatch, quick, rounds):
    Writer(monkeypatch)
    async with client() as c, client() as stranger:
        await register(c)
        await register(stranger)
        for invalid in (True, 0, -1, 21, 1.1, "4"):
            assert (await begin(c, rounds=invalid))[1].status_code == 400
        monkeypatch.setenv("OIP_BACKTEST_DAILY", str(rounds + 2))
        assert (await begin(c, rounds=rounds))[1].status_code == 429
        monkeypatch.setenv("OIP_BACKTEST_DAILY", "50")
        monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
        monkeypatch.setenv("OIP_AI_INITIAL_CREDITS", "1")
        assert (await begin(c, rounds=rounds))[1].status_code == 429
        monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "0")
        v, r = await begin(c, rounds=rounds)
        assert r.status_code == 202
        url = "/api/evolutions/" + r.json()["id"]
        assert await evolve.once()
        state = (await c.get(url)).json()
        assert state["status"] == "succeeded" and state["rounds"] == rounds
        assert len(state["items"]) == rounds + 1
        assert "curve" not in json.dumps(state)
        assert state["items"][0]["trades"] == 2
        for n in (0, 1):
            path = f"{url}/rounds/{n}"
            points = (await c.get(path + "/curve")).json()["curve"]
            assert points and len(points) <= 160
            assert (await stranger.get(path + "/curve")).status_code == 404
            assert (await stranger.post(path + "/check")).status_code == 404
        assert (await c.post(url + "/rounds/0/check")).status_code == 200
        assert not await evolve.once()
        info = (await c.get("/api/evolutions?strategy=" + v["id"])).json()
        assert info["estimate"]["tokens_per_round"] > 0
        target = evolve.folder(r.json()["id"], 0) / "train.json"
        assert target.is_file()
        project = "/api/strategies/" + v["id"]
        assert (await c.post(project + "/delete")).status_code == 200
        assert (await c.get(url + "/rounds/0/curve")).status_code == 404
        assert (await c.post(project + "/purge")).status_code == 200
        assert not target.exists()


async def test_round_checks_saves_and_legacy(monkeypatch, quick):
    Writer(monkeypatch)
    async with client() as c:
        await register(c)
        v, r = await begin(c)
        ident = r.json()["id"]
        url = "/api/evolutions/" + ident
        assert await evolve.once()
        state = (await c.get(url)).json()
        n, m = [i["n"] for i in state["items"] if i["n"] and i["n"] != state["best"]]
        checks = f"{url}/rounds/{n}/check"
        before = len(quick)
        pair = await asyncio.gather(c.post(checks), c.post(checks))
        assert sorted(r.status_code for r in pair) == [200, 202]
        assert not await evolve.once()
        assert await worker.once()
        assert (await c.post(checks)).json()["result"]["trades"] == 2
        assert len(quick) == before + 1 and not await evolve.once()
        state = (await c.get(url)).json()
        assert state["checks"][str(n)]["status"] == "succeeded"
        assert (await c.get("/api/evolutions?strategy=" + v["id"])).json()["jobs"][0][
            "id"
        ] == ident
        adopt = url + "/adopt"
        body = {"round": n, "note": "Selected"}
        saved = await c.post(adopt, json=body)
        assert saved.status_code == 201
        assert (await c.post(adopt, json=dict(body, copy=True))).status_code == 409
        assert (await c.post(adopt, json=dict(body, round=m))).status_code == 409
        other = await c.post(adopt, json=dict(body, round=m, copy=True))
        assert other.status_code == 201
        from oip.db import Version

        async with Session.begin() as db:
            version = await db.get(Version, other.json()["version_id"])
            assert version.note.startswith(("[未检验]", "[Untested]"))
            job = await db.get(Job, ident)
            legacy = json.loads(json.dumps(job.snapshot))
            for item in legacy["items"]:
                item.pop("sampled", None)
            legacy["test_result"]["base"]["curve"] = [["2019-01-01", 1.1]]
            job.snapshot = dict(legacy, adopted=2)
        legacy = (await c.get(url)).json()
        assert "curve" not in json.dumps(legacy)
        assert len(legacy["saved"]) == 3
        assert (await c.post(adopt, json={"note": "Legacy"})).status_code == 409
        assert (await c.get(url + "/rounds/1/curve")).json()["curve"] is None
        assert not await evolve.once()


async def test_cancelled_checkpoints_keep_previous_saves(monkeypatch, quick):
    Writer(monkeypatch)
    async with client() as c:
        await register(c)
        _, r = await begin(c)
        url = "/api/evolutions/" + r.json()["id"]
        original = evolve.Run.round

        async def interrupt(self, search, items, n):
            await original(self, search, items, n)
            if n == 1:
                assert (
                    await c.post(
                        url + "/adopt", json={"round": 1, "note": "Live", "copy": True}
                    )
                ).status_code == 201
            if n == 2:
                assert (await c.post(url + "/cancel")).status_code == 200

        monkeypatch.setattr(evolve.Run, "round", interrupt)
        assert await evolve.once()
        status = (await c.get(url)).json()
        assert status["status"] == "cancelled" and "1" in status["saved"]
        assert (
            await c.post(url + "/adopt", json={"round": 2, "note": "After"})
        ).status_code == 201
        assert (await c.post(url + "/rounds/2/check")).status_code == 202
        assert await worker.once()
        assert (await c.get(url)).json()["status"] == "cancelled"


async def test_failed_round_not_adoptable(monkeypatch, quick):
    Writer(monkeypatch)

    async def no_code(*args):
        raise Unusable("No change")

    monkeypatch.setattr(Search, "revise", no_code)
    async with client() as c:
        await register(c)
        _, r = await begin(c, rounds=1)
        assert await evolve.once()
        url = "/api/evolutions/" + r.json()["id"]
        assert (await c.get(url)).json()["items"][1]["error"] == "No change"
        assert (await c.get(url + "/rounds/1/curve")).status_code == 404
        assert (await c.post(url + "/rounds/1/check")).status_code == 404
        assert (
            await c.post(url + "/adopt", json={"round": 1, "note": "Invalid"})
        ).status_code == 404


@pytest.mark.parametrize("same_user", [True, False], ids=["own", "other"])
async def test_manual_holdout_does_not_wait_for_search(quick, monkeypatch, same_user):
    Writer(monkeypatch)
    async with client() as c, client() as other:
        await register(c)
        await register(other)
        _, first = await begin(c, rounds=2)
        assert await evolve.once()
        path = "/api/evolutions/" + first.json()["id"] + "/rounds/1/check"
        _, second = await begin(c if same_user else other, rounds=1)
        assert second.status_code == 202
        entered, release = asyncio.Event(), asyncio.Event()
        original = evolve.Run.round

        async def hold(self, *args):
            entered.set()
            await release.wait()
            return await original(self, *args)

        monkeypatch.setattr(evolve.Run, "round", hold)
        search = asyncio.create_task(evolve.once())
        try:
            await asyncio.wait_for(entered.wait(), 10)
            assert (await other.post(path)).status_code == 404
            assert (await c.post(path)).status_code == 202
            before = len(quick)
            assert await asyncio.wait_for(worker.once(), 10)
            assert not search.done()
            assert (await c.post(path)).json()["status"] == "succeeded"
            assert len(quick) == before + 1 and not await worker.once()
        finally:
            release.set()
            assert await search


async def test_manual_check_during_own_search_reuses_winner(monkeypatch, quick):
    Writer(monkeypatch)
    async with client() as c:
        await register(c)
        _, r = await begin(c, rounds=1)
        url = "/api/evolutions/" + r.json()["id"]
        original = evolve.Run.round

        async def checked(self, *args):
            await original(self, *args)
            assert (await c.post(url + "/rounds/1/check")).status_code == 202
            assert await worker.once()

        monkeypatch.setattr(evolve.Run, "round", checked)
        assert await evolve.once()
        final = (await c.get(url)).json()
        assert final["status"] == "succeeded" and final["best"] == 1
        assert final["checks"]["1"]["result"]["trades"] == 2
        assert quick.count(("1", BODY["test"][0])) == 1
        assert (await c.post(url + "/rounds/1/check")).status_code == 200


async def test_expired_manual_holdout_resumes_without_second_charge(monkeypatch, quick):
    from oip.db import BacktestUse
    from sqlalchemy import func, select

    Writer(monkeypatch)
    async with client() as c:
        await register(c)
        _, r = await begin(c, rounds=2)
        assert await evolve.once()
        path = "/api/evolutions/" + r.json()["id"] + "/rounds/1/check"
        assert (await c.post(path)).status_code == 202
        # Simulate a worker killed after it consumed the ticket but before finishing.
        child, version = await worker.claim(60)
        assert child.slot == 1

        async def interrupt(*args):
            raise asyncio.CancelledError

        with monkeypatch.context() as patch:
            patch.setattr(worker, "compute", interrupt)
            with pytest.raises(asyncio.CancelledError):
                await evolve.Run(child, version).work()
        total = select(func.count()).where(BacktestUse.owner == child.owner)
        async with Session.begin() as db:
            row = await db.get(Job, child.id)
            assert row.snapshot["admitted_evaluation"]
            row.deadline = now() - timedelta(seconds=1)
            count = await db.scalar(total)
        assert not await evolve.once()
        assert await worker.once()
        assert (await c.post(path)).json()["status"] == "succeeded"
        async with Session() as db:
            assert await db.scalar(total) == count
