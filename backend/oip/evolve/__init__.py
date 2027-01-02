"""Evolution jobs. A base version is rewritten by the model for several rounds.

Every round is checked and backtested like any other strategy. The winner is chosen by its
training score alone, the later test period is only used to report how it held up."""

import asyncio
import json
import logging
import os
import shutil
from datetime import date, timedelta

import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from oip import backtests, shutdown
from oip.ai import accounts, settings
from oip.api import chat
from oip.config import strategy_dir
from oip.db import Job, Session, Version, now
from oip.evolve import checkpoints, score
from oip.evolve.checkpoints import folder as folder
from oip.evolve.search import Search, Unusable
from oip.metrics import period
from oip.permissions import ai_versions, protected
from oip.runtime import beat
from oip.strategy import fingerprint

log = logging.getLogger(__name__)
ROUNDS = 10
TRAIN = ("2018-01-01", "2023-12-31")
TEST = ("2024-01-01", "2025-12-31")
LEASE = 120  # Seconds without a sign of life before another worker takes over
STARTS = 5
REPAIRS = 2
WAITS = (5, 20, 60)
ANSWER = settings.EVOLVE_SECONDS
DAYS = (120, 60)  # Fewest sessions to train and to test


class Stopped(Exception):
    """The job was cancelled or taken over."""


class ModelStopped(Exception):
    """Pause at the last completed round without silently changing providers."""


MODEL_ERRORS = {
    "credits": "Insufficient credits for this round. Switch to your own model.",
    "site_limit": "Platform daily limit reached.",
    "restricted": "Source code is restricted",
    "model_missing": "Selected model unavailable. Select another model.",
    "model": "Selected model unavailable. Select another model.",
}
LOST = "Model connection unavailable. Reconnect or select another model."


class Silent(Exception):
    """The model service did not answer after several attempts."""


def daily():
    return int(os.getenv("OIP_EVOLVE_DAILY") or "3")


def ranges(market):
    """Default periods, cut to the data that exists."""
    first, last = market.first, market.last
    train, test = list(TRAIN), [TEST[0], min(TEST[1], last)]
    if first > TRAIN[0] or valid(market, train, test):
        days = sorted(d for d in market.dates if first <= d <= last)
        # Three quarters to train, but both periods get their minimum first.
        cut = len(days) * 3 // 4
        if len(days) >= sum(DAYS):
            cut = max(DAYS[0], min(cut, len(days) - DAYS[1]))
        train, test = [days[0], days[cut - 1]], [days[cut], last]
    return train, test


async def claim():
    async with Session.begin() as db:
        # A worker that died keeps its rounds. The job continues where it stopped.
        await db.execute(
            update(Job)
            .where(backtests.searches(), Job.status == "running", Job.deadline < now())
            .values(status="queued", slot=None)
        )
        await db.execute(
            update(Job)
            .where(
                backtests.searches(),
                Job.status == "queued",
                ~Job.version_id.in_(ai_versions()),
            )
            .values(status="failed", error="Source code is restricted", finished=now())
        )
        id = await db.scalar(backtests.waiting(True, available=True).limit(1))
        if not id or shutdown.requested():
            return None
        try:
            changed = await db.execute(
                update(Job)
                .where(Job.id == id, Job.status == "queued")
                .values(
                    status="running",
                    slot=2,
                    started=now(),
                    deadline=now() + timedelta(seconds=LEASE),
                )
            )
        except IntegrityError:
            await db.rollback()
            return None
        if not changed.rowcount:
            return None
        job = await db.get(Job, id)
        return job, await db.get(Version, job.version_id)


class Run:
    def __init__(self, job, version):
        self.job, self.version = job, version
        self.choice = accounts.Choice.load(job.inputs.get("model") or {})
        self.state = json.loads(json.dumps(job.snapshot))
        self.usage = self.state.setdefault("tokens", {"input": 0, "output": 0})
        self.lock = asyncio.Lock()

    async def save(self, step=None, **values):
        """Store the progress. Raises if the job no longer belongs to this run."""
        if step:
            self.state["step"] = step
        async with self.lock, Session.begin() as db:
            changed = await db.execute(
                update(Job)
                .where(
                    Job.id == self.job.id,
                    Job.status == "running",
                    Job.started == self.job.started,
                )
                .values(
                    snapshot=json.loads(json.dumps(self.state)),
                    deadline=now() + timedelta(seconds=LEASE),
                    **values,
                )
            )
            if not changed.rowcount:
                raise Stopped

    async def alive(self):
        """Keep the lease and notice a cancellation within a few seconds."""
        ticks = 0
        while True:
            await asyncio.sleep(2)
            ticks += 1
            beat("evolve")
            try:
                async with Session.begin() as db:
                    if ticks % 10 == 0:
                        await db.execute(
                            update(Job)
                            .where(
                                Job.id == self.job.id,
                                Job.status == "running",
                                Job.started == self.job.started,
                            )
                            .values(deadline=now() + timedelta(seconds=LEASE))
                        )
                    status = await db.scalar(
                        select(Job.status).where(
                            Job.id == self.job.id, Job.started == self.job.started
                        )
                    )
                    if status == "running" and self.choice.connection_id:
                        try:
                            await accounts.personal(db, self.job.owner, self.choice)
                        except chat.Upstream:
                            raise ModelStopped("connection") from None
            except DBAPIError:
                continue
            if status != "running":
                raise Stopped

    async def ask(self, system, request):
        async with Session() as db:
            if not await db.scalar(
                ai_versions().where(Version.id == self.version.id)
            ) or await protected(db, system, request):
                raise ValueError("Source code is restricted")
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": request},
        ]
        for wait in (*WAITS, None):
            usage, parts = {}, []
            try:
                async with asyncio.timeout(ANSWER), chat.connect() as http:
                    effort = os.getenv("OIP_EVOLVE_EFFORT")
                    async for text in chat.ask(
                        http,
                        messages,
                        usage,
                        effort,
                        owner=self.job.owner,
                        choice=self.choice,
                        purpose="evolve",
                    ):
                        parts.append(text)
                if answer := "".join(parts).strip():
                    return answer
                reason = "empty answer"
            except chat.Upstream as e:
                reason = e.reason
                if reason not in {"service", "busy", "length", "interrupted"}:
                    raise ModelStopped(reason) from None
            except (TimeoutError, httpx.HTTPError) as e:
                reason = type(e).__name__
            finally:
                for key in self.usage:
                    self.usage[key] += usage.get(key) or 0
            log.warning("Model failed: %s", reason, extra={"job": self.job.id})
            if wait is not None:
                await asyncio.sleep(wait)
        raise Silent

    def write(self, n, code):
        """Install one program next to the unchanged parameters of the base version."""
        target = folder(self.job.id, n)
        target.mkdir(parents=True, exist_ok=True)
        source = strategy_dir() / self.version.code_ref
        for name in ("params.json", "version.json"):
            if (source / name).is_file():
                shutil.copyfile(source / name, target / name)
        (target / "strategy.py").write_bytes(code.encode("utf8"))
        return target

    async def backtest(self, path, span):
        from oip.worker import compute

        digest = await asyncio.to_thread(fingerprint, path)
        # An interrupted evaluation resumes the same admitted unit of work.
        unit = [path.name, span[0], span[1], digest]
        async with Session.begin() as db:
            await backtests.lock(db, self.job.owner)
            if not await db.scalar(
                select(Job.id).where(
                    Job.id == self.job.id,
                    Job.status == "running",
                    Job.started == self.job.started,
                )
            ):
                raise Stopped()
            if self.state.get("admitted_evaluation") != unit:
                await backtests.consume(db, self.job)
                if self.state.get("remaining_tests"):
                    self.state["remaining_tests"] -= 1
                self.state["admitted_evaluation"] = unit
                if not (
                    await db.execute(
                        update(Job)
                        .where(
                            Job.id == self.job.id,
                            Job.status == "running",
                            Job.started == self.job.started,
                        )
                        .values(snapshot=json.loads(json.dumps(self.state)))
                    )
                ).rowcount:
                    raise Stopped()
        id = f"{self.job.id}-{span[0]}"
        output = path / "runs" / id
        await asyncio.to_thread(shutil.rmtree, output, True)
        args = {
            "path": str(path),
            "job_id": id,
            "digest": digest,
            "start": span[0],
            "end": span[1],
            "params": self.version.params,
            "slippage_bps": None,
            "oos_start": None,
        }
        try:
            await compute(args, float(os.getenv("OIP_TIMEOUT", "900")), self.job.id)
            self.state.pop("admitted_evaluation", None)
            return [
                json.loads((output / f"{k}.json").read_text("utf8"))
                for k in ("curve", "trades")
            ]
        finally:
            # Positions of every round would fill the disk. Keep only code and samples.
            await asyncio.to_thread(shutil.rmtree, path / "runs", True)

    async def measure(self, n, code):
        path = await asyncio.to_thread(self.write, n, code)
        curve, trades = await self.backtest(path, self.state["train"])
        result = score.evaluate(curve, trades, self.state.get("floor"))
        self.state["floor"] = result.pop("floor")
        result.setdefault("error", None)
        result["trades"] = len(trades)
        if not result["error"]:
            await asyncio.to_thread(checkpoints.write_curve, path, curve)
            result["sampled"] = True
        full = period(curve) or {}
        for key in ("annualized", "max_drawdown", "sharpe", "cumulative"):
            result[key] = full.get(key)
        return result

    async def round(self, search, items, n):
        """Add one round to `items`. A round that cannot be repaired counts as failed."""
        resume = self.state.get("pending_round")
        code = None
        first = 0
        if resume and resume["item"]["n"] == n:
            item = resume["item"]
            first = resume["attempt"]
            base = next(x for x in items if x["n"] == item["parent"])
            code = (folder(self.job.id, n) / "strategy.py").read_text("utf-8")
        else:
            await self.save("thinking")
            base, large, feedback = await search.step(items, n)
            self.state["memory"] = search.memory
            item = {
                "n": n,
                "parent": base["n"],
                "large": large,
                "note": "",
                "score": None,
                "windows": [],
                "error": None,
            }
        try:
            if code is None:
                item["note"], code = await search.revise(base, large, feedback)
            for attempt in range(first, REPAIRS + 1):
                if code.strip() == base["code"].replace("\r\n", "\n").strip():
                    raise Unusable("No change")
                _, error = await asyncio.to_thread(
                    chat.inspect, code, self.version.kind, self.version.market
                )
                if not error:
                    # Persist the generated version before reserving its test.
                    # A lease restart can resume it without another model request.
                    await asyncio.to_thread(self.write, n, code)
                    self.state["pending_round"] = {"item": item, "attempt": attempt}
                    await self.save("testing")
                    try:
                        item.update(await self.measure(n, code))
                        error = item["error"]
                    except TimeoutError:
                        error = "Backtest timed out"
                    except ValueError as e:
                        error = str(e)
                item["error"] = error
                if not error or attempt == REPAIRS:
                    break
                await self.save("repairing")
                code = await search.repair(code, error)
        except Unusable as e:
            item["error"] = str(e)
        if item["error"]:
            item.update(score=None, windows=[])
        if code:
            await asyncio.to_thread(self.write, n, code)
        self.state.pop("pending_round", None)
        if item["error"]:
            item.pop("sampled", None)
        self.state["items"].append(item)
        await self.save()
        items.append(dict(item, code=code or base["code"]))

    async def report(self, items):
        """Run the original and the winner on the period the search never saw."""
        best = max(
            (i for i in items if not i["error"]),
            key=lambda i: (i["score"], -i["n"]),
            default=items[0],
        )
        self.state["best"] = best["n"]
        await self.save("checking")
        # Once "checking" is visible, the API won't enqueue another test of
        # the winner. A manual check started earlier already owns its result.
        async with Session() as db:
            inputs = await db.scalar(select(Job.inputs).where(Job.id == self.job.id))
            if inputs is None:
                raise Stopped()
            checks = inputs.get("checks", {})
        result = self.state.setdefault("test_result", {}) or {}
        self.state["test_result"] = result
        for name, item in (("base", items[0]), ("best", best)):
            if name in result or str(item["n"]) in checks:
                continue
            if name == "best" and best is items[0]:
                break
            path = folder(self.job.id, item["n"])
            try:
                curve, trades = await self.backtest(path, self.state["test"])
            except (ValueError, TimeoutError) as e:
                result[name] = {"error": str(e) or "Backtest timed out"}
            else:
                result[name] = checkpoints.holdout(curve, trades)
            await self.save()

    async def check_round(self):
        # A separate admitted job, no model, no access to search or scoring.
        parent = self.job.inputs["check_for"]
        n = self.job.inputs["round"]
        code = await asyncio.to_thread(read, parent, n)
        async with Session() as db:
            if (
                not code
                or await protected(db, code)
                or not await db.scalar(
                    select(Job.id).where(
                        Job.id == parent,
                        Job.owner == self.job.owner,
                        Job.version_id == self.job.version_id,
                    )
                )
            ):
                raise ValueError("Source code is restricted")
        path = folder(parent, n)
        curve, trades = await self.backtest(path, self.state["test"])
        self.state["checked"] = checkpoints.holdout(curve, trades)

    async def restore(self):
        items = []
        for item in self.state["items"]:
            path = folder(self.job.id, item["n"]) / "strategy.py"
            code = path.read_bytes().decode("utf8") if path.is_file() else ""
            items.append(dict(item, code=code))
        return items

    async def work(self):
        if (
            self.version.locked
            or self.version.restricted
            or self.version.engine != "aqtrader"
        ):
            raise ValueError("Source code is restricted")
        if self.job.inputs.get("check_for"):
            return await self.check_round()
        try:
            async with Session() as db:
                await accounts.resolve(db, self.job.owner, self.choice)
        except chat.Upstream as exc:
            raise ModelStopped(exc.reason) from None
        self.state["starts"] = self.state.get("starts", 0) + 1
        if self.state["starts"] > STARTS:
            raise ValueError("Interrupted too often")
        await self.save("base")
        items = await self.restore()
        if not items:
            source = strategy_dir() / self.version.code_ref / "strategy.py"
            code = source.read_bytes().decode("utf8")
            item = {"n": 0, "note": "", **await self.measure(0, code)}
            self.state["items"].append(item)
            items.append(dict(item, code=code))
            await self.save()
        inputs = self.job.inputs
        search = Search(
            self.ask,
            chat.limits(self.version.market)
            + "\nThese self attributes have fixed values for all rounds: "
            + json.dumps(self.version.params),
            goal=inputs.get("goal", ""),
            language="English" if inputs.get("lang") == "en" else "Chinese",
            memory=self.state.get("memory", ""),
            seed=self.job.id,
        )
        for n in range(len(items), self.state["rounds"] + 1):
            if shutdown.requested():
                raise asyncio.CancelledError
            try:
                await self.round(search, items, n)
            except Silent:
                if len(items) == 1:
                    raise ValueError("The AI service did not answer") from None
                self.state["stopped"] = "service"
                break
        await self.report(items)


async def finish(run, status, error=None):
    from oip.alerts import evolved

    run.state.pop("admitted_evaluation", None)
    run.state.pop("pending_round", None)
    run.state["step"] = None
    async with Session.begin() as db:
        changed = await db.execute(
            update(Job)
            .where(
                Job.id == run.job.id,
                Job.status == "running",
                Job.started == run.job.started,
            )
            .values(
                status=status,
                slot=None,
                finished=now(),
                error=error,
                snapshot=json.loads(json.dumps(run.state)),
            )
        )
        if changed.rowcount and not run.job.inputs.get("check_for"):
            await evolved(db, run.job, run.version, run.state, status)


async def once():
    """Run one evolution. Returns False when nothing is waiting."""
    found = await claim()
    if not found:
        return False
    log.info("Claimed evolution", extra={"job": found[0].id})
    return await execute_claimed(*found)


async def execute_claimed(job, version):
    """Shared cancellation, admission recovery and lease for either worker."""
    from oip.api.purge import leftovers

    run = Run(job, version)
    work, alive = asyncio.create_task(run.work()), asyncio.create_task(run.alive())
    try:
        await asyncio.wait({work, alive}, return_when=asyncio.FIRST_COMPLETED)
        await (work if work.done() else alive)
        await finish(run, "succeeded")
    except backtests.LimitReached:
        await finish(run, "failed", backtests.EXHAUSTED)
    except ModelStopped as exc:
        work.cancel()
        await asyncio.gather(work, return_exceptions=True)
        reason = str(exc)
        run.state["stopped"] = reason
        await finish(run, "failed", MODEL_ERRORS.get(reason, LOST))
    except Stopped:
        log.info("Evolution stopped", extra={"job": run.job.id})
    except DBAPIError:
        # The lease runs out and the job continues from its last round.
        log.warning("Database unavailable", extra={"job": run.job.id})
    except (ValueError, TimeoutError) as e:
        await finish(run, "failed", str(e)[:500] or "Backtest timed out")
    except Exception:
        log.exception("Evolution failed", extra={"job": run.job.id})
        await finish(run, "failed", "Worker failed. Check logs.")
    finally:
        for task in (work, alive):
            task.cancel()
        await asyncio.gather(work, alive, return_exceptions=True)
        await leftovers(run.job, run.version)
    return True


async def poll():
    while not shutdown.requested():
        beat("evolve")
        pause = 1
        try:
            if await once():
                pause = 0
        except Exception:
            log.exception("Evolution loop failed, retrying")
            pause = 5
        await shutdown.pause(pause)


def valid(market, train, test):
    """Return why two periods cannot be used, or None."""
    for value in (*train, *test):
        date.fromisoformat(value)
    if not train[0] < train[1] < test[0] <= test[1]:
        return "The test period must start after the training period"
    if train[0] < market.first or test[1] > market.last:
        return "Outside the available data"
    for (low, high), days in zip((train, test), DAYS):
        if sum(low <= d <= high for d in market.dates) < days:
            return f"Use at least {DAYS[0]} trading days to train and {DAYS[1]} to test"
    return None


def read(job, n):
    path = folder(job, n) / "strategy.py"
    return path.read_bytes().decode("utf8") if path.is_file() else None
