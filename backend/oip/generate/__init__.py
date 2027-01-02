"""JSON over stdin/stdout with an administrator-configured argv. No shell."""

import asyncio
import json
import os
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from oip.config import ROOT
from oip.db import DailyState, Job, Session
from oip.market import Market
from oip.permissions import protected
from oip.projects import TEMPLATE, create
from oip.strategy import validate_strategy


def placeholder():
    return not os.getenv("OIP_GENERATOR_CMD")


async def build(job):
    base = (
        ROOT
        / "backend/examples"
        / ("trend" if job.inputs["kind"] == "time" else "rotation")
    )
    code = (base / "strategy.py").read_bytes().decode("utf8")
    if job.inputs["kind"] == "cross":
        if group := job.inputs.get("universe"):
            code = code.replace('universe = "CSI300"', f'universe = "{group}"')
        else:
            code = code.replace('    universe = "CSI300"\n', "")
    if job.snapshot["placeholder"]:
        return {"code": code, "summary": TEMPLATE}
    async with Session() as db:
        if await protected(db, job.inputs["constraints"]):
            raise ValueError("Source code is restricted")
    argv = json.loads(os.environ["OIP_GENERATOR_CMD"])
    if (
        not isinstance(argv, list)
        or not argv
        or not all(isinstance(x, str) for x in argv)
    ):
        raise ValueError("OIP_GENERATOR_CMD must be a JSON argument array")
    with TemporaryDirectory(prefix="oip-job-") as cwd:
        return await invoke(argv, job, code, cwd)


async def invoke(argv, job, code, cwd):
    from oip.api.chat import limits

    request = dict(
        job.inputs, base=code, instructions=limits(job.inputs.get("market", "AShare"))
    )
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=cwd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        output, _ = await proc.communicate(json.dumps(request).encode())
        if proc.returncode or len(output) > 1000000:
            raise ValueError("Generator failed or output too large")
        return json.loads(output)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()


def stage(path, job, result):
    if (
        not isinstance(result, dict)
        or not isinstance(result.get("code"), str)
        or not isinstance(result.get("summary"), str)
        or not 0 < len(result["summary"].strip()) <= 500
    ):
        raise ValueError("Expected code and a short summary")
    base = (
        ROOT
        / "backend/examples"
        / ("trend" if job.inputs["kind"] == "time" else "rotation")
    )
    meta = json.loads((base / "version.json").read_text("utf8"))
    meta.update(pool=job.inputs["pool"], market=job.inputs.get("market", "AShare"))
    if "universe" in job.inputs:
        meta["universe"] = job.inputs["universe"]
    (path / "strategy.py").write_bytes(result["code"].encode("utf8"))
    (path / "version.json").write_text(json.dumps(meta), "utf8")
    (path / "params.json").write_text(json.dumps(meta["params"]), "utf8")
    return validate_strategy(path)


async def save(db, job, result):
    from oip.daily import standard_start

    market = await asyncio.to_thread(Market)
    state = await db.get(DailyState, 1)
    end = state.asof.isoformat() if state and state.asof else market.last
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        _, meta, params = await asyncio.to_thread(stage, path, job, result)
        if await protected(db, result["code"], result["summary"]):
            raise ValueError("Source code is restricted")
        if (
            meta["pool"] != job.inputs["pool"]
            or not set(meta["pool"]) <= market.pools[meta["market"]]
        ):
            raise ValueError("Unknown instruments")
        if (
            job.inputs.get("universe")
            and meta.get("universe") != job.inputs["universe"]
        ):
            raise ValueError("The selected universe changed")
        project, v = await create(
            db,
            path,
            "Studio " + job.id[-8:],
            meta["pool"],
            params,
            meta["limits"],
            job.owner,
        )
    v.summary = result["summary"]
    v.oos_start = date.today()
    v.placeholder = job.snapshot["placeholder"]

    if not end:
        raise ValueError("No benchmark sessions for automatic backtest")
    backtest = Job(
        owner=job.owner,
        version_id=v.id,
        inputs={"start": standard_start(v), "end": end, "params": v.params},
    )
    db.add(backtest)
    await db.flush()
    return dict(
        job.snapshot, project_id=project.id, backtest_id=backtest.id, version_id=v.id
    )
