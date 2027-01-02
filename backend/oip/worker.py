"""Polling worker. Each process handles one job at a time. Run more workers to scale."""

import asyncio
import json
import logging
import os
import sys
import time
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from oip import backtests, shutdown
from oip.config import generation_timeout, strategy_dir
from oip.db import Job, Result, Session, Version, now
from oip.errors import clean, public_error
from oip.isolation import compute_slot, constrain, environment
from oip.runtime import beat, setup


async def claim(timeout):
    async with Session.begin() as session:
        # Manual checks have resumable admissions and their own short heartbeat.
        # Recover expired checks even when the evolution loop is busy or offline.
        await session.execute(
            update(Job)
            .where(
                Job.kind == "evolve",
                Job.inputs["check_for"].as_string().is_not(None),
                Job.status == "running",
                Job.deadline < now(),
            )
            .values(status="queued", slot=None)
        )
        await session.execute(
            update(Job)
            .where(
                Job.kind != "evolve",
                Job.status == "running",
                Job.deadline < now(),
            )
            .values(
                status="failed",
                slot=None,
                error="Worker deadline expired",
                finished=now(),
            )
        )
        candidate = await session.scalar(backtests.waiting(available=True).limit(1))
        if candidate is None or shutdown.requested():
            return
        try:
            changed = await session.execute(
                update(Job)
                .where(Job.id == candidate, Job.status == "queued")
                .values(
                    status="running",
                    started=now(),
                    deadline=now() + timedelta(seconds=timeout + 10),
                    slot=1,
                )
            )
        except IntegrityError:
            await session.rollback()
            return
        if changed.rowcount:
            job = await session.get(Job, candidate)
            if job.kind == "evolve":
                from oip.evolve import LEASE

                job.deadline = now() + timedelta(seconds=LEASE)
            if job.kind == "generate":
                job.deadline = now() + timedelta(seconds=generation_timeout() + 10)
            version = (
                await session.get(Version, job.version_id) if job.version_id else None
            )
            return job, version


async def compute(args, timeout, job):
    """Run one backtest in isolation. The files appear in runs/<job_id>."""
    if os.getenv("OIP_DISPATCH") == "offline":
        from threading import Event

        from oip.spool import dispatch

        cancelled = Event()
        try:
            await asyncio.to_thread(dispatch, args, timeout, cancelled)
        finally:
            cancelled.set()
        return
    with TemporaryDirectory(prefix="oip-job-") as cwd:
        _, returncode = await launch(args, timeout, cwd)
    if returncode:
        logging.getLogger(__name__).error(
            "Engine exited with status %d", returncode, extra={"job": job}
        )
        if returncode == 86:
            raise ValueError("Backtest memory limit exceeded")
        error = Path(args["path"]) / "runs" / args["job_id"] / "error.txt"
        raise ValueError(
            clean(error.read_text("utf-8")) if error.is_file() else "EngineError"
        )


async def execute(job, version, timeout):
    if version.engine != "aqtrader":
        from oip.engine.bundle import LEGACY

        raise ValueError(LEGACY)
    folder = strategy_dir() / version.code_ref
    args = dict(job.inputs, path=str(folder), job_id=job.id, digest=version.digest)
    if version.locked:
        args.update(params=version.params, locked=True)
    args.pop("request_id", None)
    args.setdefault("slippage_bps", None)
    args.setdefault(
        "oos_start", version.oos_start.isoformat() if version.oos_start else None
    )
    await compute(args, timeout, job.id)
    return collect(job, version)


async def launch(args, timeout, cwd):
    child = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "oip.worker",
        "--child",
        env=environment(),
        cwd=cwd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        _, err = await asyncio.wait_for(
            child.communicate(json.dumps(args).encode()), timeout
        )
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()
    return err, child.returncode


def collect(job, version):
    files = {
        key: f"{version.code_ref}/runs/{job.id}/{key}.json"
        for key in ("curve", "trades", "positions", "metrics", "snapshot", "inputs")
    }

    def read(key):
        return json.loads((strategy_dir() / files[key]).read_text("utf-8"))

    files["metrics_df"] = f"{version.code_ref}/runs/{job.id}/metrics_df.csv"
    return Result(job_id=job.id, metrics=read("metrics"), files=files), read("snapshot")


async def watched(job, work):
    """Do the work, but stop it when the user cancels the job. Then there is no result."""
    task = asyncio.create_task(work)
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=0.5)
            if task.done():
                continue
            async with Session() as db:
                status = await db.scalar(select(Job.status).where(Job.id == job.id))
                if status != "running":
                    return None
        return task.result()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def generate(job):
    from oip.generate import build, save

    async with asyncio.timeout(generation_timeout()):
        result = await watched(job, build(job))
        if result is None:
            return
        async with Session.begin() as db:
            await backtests.lock(db, job.owner)
            change = await db.execute(
                update(Job)
                .where(Job.id == job.id, Job.status == "running")
                .values(status="succeeded", slot=None, finished=now())
            )
            if change.rowcount:
                await backtests.consume(db, job)
                snapshot = await save(db, job, result)
                await db.execute(
                    update(Job).where(Job.id == job.id).values(snapshot=snapshot)
                )


async def once(timeout=None):
    from oip.api.purge import leftovers

    timeout = timeout or float(os.getenv("OIP_TIMEOUT", "900"))
    pair = await claim(timeout)
    if not pair:
        return False
    job, version = pair
    logging.getLogger(__name__).info("Claimed %s", job.kind, extra={"job": job.id})
    result = error = None
    snapshot = job.snapshot
    try:
        if job.kind == "evolve":
            from oip.evolve import execute_claimed

            assert job.inputs.get("check_for")
            return await execute_claimed(job, version)
        if job.kind == "generate":
            await generate(job)
            return True
        done = await watched(job, execute(job, version, timeout))
        if not done:
            await leftovers(job, version)
            return True
        result, snapshot = done
    except asyncio.CancelledError:
        if shutdown.requested():
            # Reuse the original job and admission, including an unconsumed generation.
            async with Session.begin() as db:
                await db.execute(
                    update(Job)
                    .where(
                        Job.id == job.id,
                        Job.status == "running",
                        Job.started == job.started,
                    )
                    .values(status="queued", slot=None, deadline=None)
                )
        raise
    except backtests.LimitReached:
        error = backtests.EXHAUSTED
    except TimeoutError:
        error = (
            "Generation timed out" if job.kind == "generate" else "Backtest timed out"
        )
    except ValueError as exc:
        error = (
            clean(str(exc))
            if job.kind == "backtest"
            else "Generation failed validation"
        )
    except Exception:  # noqa: BLE001 - never expose exception data across the worker boundary
        logging.getLogger(__name__).error("Task failed", extra={"job": job.id})
        error = "Worker failed. Check logs."
    async with Session.begin() as session:
        changed = await session.execute(
            update(Job)
            .where(Job.id == job.id, Job.status == "running")
            .values(
                status="failed" if error else "succeeded",
                slot=None,
                finished=now(),
                error=error,
                snapshot=snapshot,
            )
        )
        if changed.rowcount and result:
            session.add(result)
    if not changed.rowcount:
        await leftovers(job, version)
    return True


async def initialize_accounts():
    from oip.daily import process
    from oip.db import DailyState, Paper

    async with Session() as db:
        pending = await db.scalar(
            select(Paper.id)
            .where(
                ~Paper.frozen,
                Paper.start
                <= select(DailyState.asof).where(DailyState.id == 1).scalar_subquery(),
                Paper.close_id.is_(None),
                Paper.error.is_(None),
            )
            .limit(1)
        )
    if pending:
        await process(only_accounts=True)


async def poll():
    from oip.api.purge import retry

    setup("queue")
    cleaned = 0
    while not shutdown.requested():
        beat("queue")
        try:
            if time.monotonic() - cleaned > 60:
                cleaned = time.monotonic()
                await retry()
            if (
                not shutdown.requested()
                and not await once()
                and not shutdown.requested()
            ):
                try:
                    await initialize_accounts()
                except Exception:
                    logging.getLogger(__name__).exception(
                        "Account initialization failed"
                    )
                await shutdown.pause(1)
        except DBAPIError:
            # Temporary disconnect or lock contention. Deadlines reclaim interrupted jobs.
            logging.getLogger(__name__).warning(
                "Database unavailable or busy, retrying"
            )
            await shutdown.pause(3)


async def serve():
    from oip.api.chat import configured
    from oip.evolve import poll as evolve

    # In Docker the queue has no way out to the model, so `oip.evolve` runs on its own.
    await asyncio.gather(poll(), *([evolve()] if configured() else []))


def child():
    os.environ["OIP_RUN_CHILD"] = "1"
    constrain()
    from oip.cli import backtest

    args = json.load(sys.stdin)
    try:
        with compute_slot():
            backtest(**args)
    except Exception as exc:  # noqa: BLE001 - never forward arbitrary exceptions
        folder = (
            strategy_dir()
            / ("." if os.getenv("OIP_OFFLINE") == "1" else args["path"])
            / "runs"
            / args["job_id"]
        )
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "error.txt").write_text(public_error(exc), encoding="utf-8")
        raise SystemExit(1) from None


if __name__ == "__main__":
    if sys.argv[1:2] == ["--cli"]:
        os.environ["OIP_RUN_CHILD"] = "1"
        constrain()
        from oip.cli import run_cli

        try:
            with compute_slot():
                run_cli(sys.argv[2:])
        except Exception as exc:  # noqa: BLE001 - sanitize the CLI boundary
            raise SystemExit(public_error(exc)) from None
    elif "--child" in sys.argv:
        child()
    else:
        shutdown.run(serve())
