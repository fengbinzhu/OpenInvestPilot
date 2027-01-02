"""Daily publisher. A single transaction makes each complete day visible."""

import argparse
import asyncio
import logging
import os
from datetime import date, timedelta
from time import perf_counter

from filelock import FileLock, Timeout
from sqlalchemy import select, update

from oip import corrections, shutdown
from oip.alerts import RECENT, rebalanced
from oip.api.handlers import visible
from oip.calendar_clock import due, poll_delay
from oip.config import strategy_dir
from oip.data import feeds
from oip.db import (
    Close,
    DailyLog,
    DailyState,
    DeviceSession,
    Paper,
    Session,
    Shared,
    Version,
    engine,
    now,
)
from oip.engine.bundle import STANDARD_CASH
from oip.errors import public_error
from oip.market import Market
from oip.runtime import beat, setup
from oip.series import Series, prepare

START_FAILED = "Account initialization failed. Retry daily run."
UPDATE_FAILED = "Daily update failed. Showing the last result."


def standard_start(version):
    if version.standard_start:
        return version.standard_start.isoformat()
    start = os.getenv("OIP_STANDARD_START") or "2021-01-01"
    if version.kind == "time":
        return os.getenv("OIP_TIME_START") or start
    return start


async def plans(only_accounts):
    async with Session.begin() as db:
        await db.execute(
            update(Paper)
            .where(
                Paper.owner.startswith("guest-"),
                ~Paper.frozen,
                Paper.owner.not_in(
                    select(DeviceSession.user_id).where(DeviceSession.expires > now())
                ),
            )
            .values(frozen=True)
        )
        official = [] if only_accounts else (await db.execute(visible(None))).all()
        accounts = (
            await db.execute(
                select(Paper, Version)
                .join(Version, Paper.version_id == Version.id)
                .where(~Paper.frozen)
            )
        ).all()
        state = await db.get(DailyState, 1) or DailyState(id=1)
    return (
        state,
        [
            (v, standard_start(v), STANDARD_CASH, None)
            for _, v in official
            if v.kind and v.engine == "aqtrader"
        ],
        [
            (v, p.start.isoformat(), STANDARD_CASH, p.id)
            for p, v in accounts
            if v.engine == "aqtrader" and (not only_accounts or not p.close_id)
        ],
    )


class Batch:
    """Compute each distinct series once. Limit decoded files during catch-up."""

    # Serialized input size. Leave room for Python objects and two active readers.
    CACHE_BYTES = 96 * 1024**2

    def __init__(self, end, stamp):
        self.end = end
        self.stamp = stamp
        self.series = {}
        self.refs = {}
        self.cached_bytes = 0
        self.failed = {}
        self.limit = asyncio.Semaphore(
            min(2, max(1, int(os.getenv("OIP_DAILY_WORKERS", "2"))))
        )

    def fail(self, k, exc):
        # One strategy must not hold back the others. Its last result stays visible.
        self.failed[k] = public_error(exc)
        logging.getLogger(__name__).error(
            "Strategy calculation failed: %s", self.failed[k], extra={"job": k[0]}
        )

    async def project(self, plans, day, closes, links):
        async def get(k, v):
            async with self.limit:
                if shutdown.requested():
                    raise asyncio.CancelledError
                try:
                    series = self.series.get(k)
                    if not series:
                        if k not in self.refs:
                            self.refs[k] = await asyncio.to_thread(
                                prepare, v, k[1], k[2], k[3], self.stamp
                            )
                        series = await asyncio.to_thread(Series, self.refs[k], day)
                    asof = min(day, date.fromisoformat(series.curve[-1]["date"]))
                    close = await asyncio.to_thread(series.close, v, asof)
                    if close.signal["asof"] != close.day.isoformat():
                        raise ValueError("Missing signal on trading day")
                    if (
                        not close.snapshot["synthetic"]
                        and close.snapshot["market_sha256"] != self.stamp
                    ):
                        raise ValueError(
                            "Market data changed during backtest. Retry later."
                        )
                    closes[k] = close
                    # Single-day runs keep no decoded series. Extra combinations
                    # can be read from their immutable files on subsequent days.
                    if day.isoformat() < self.end:
                        if (
                            k not in self.series
                            and self.cached_bytes + series.file_bytes
                            <= self.CACHE_BYTES
                        ):
                            self.series[k] = series
                            self.cached_bytes += series.file_bytes
                    elif self.series.pop(k, None) is not None:
                        self.cached_bytes -= series.file_bytes
                except Exception as exc:  # noqa: BLE001 - isolate each strategy
                    self.fail(k, exc)

        wanted = {}
        for v, start, cash, account in plans:
            if start > day.isoformat():
                continue
            end = (
                min(self.end, v.standard_end.isoformat())
                if not account and v.standard_end
                else self.end
            )
            if end < start:
                continue
            k = (v.id, start, cash, end)
            wanted[k] = v
            links.append((account, v.id, k))
        await asyncio.gather(
            *(
                get(k, v)
                for k, v in wanted.items()
                if k not in closes and k not in self.failed
            )
        )


async def behind(day, official, papers):
    """Retry an incomplete publication on the next poll, including stale shares."""
    async with Session() as db:
        published = dict(
            (
                await db.execute(
                    select(Shared.version_id, Close.day).join(
                        Close, Shared.close_id == Close.id
                    )
                )
            ).all()
        )
        if any(
            start <= day.isoformat()
            and published.get(v.id, date.min) < min(day, v.standard_end or day)
            for v, start, _, _ in official
        ):
            return True
        if papers:
            return bool(
                await db.scalar(
                    select(Paper.id)
                    .outerjoin(Close, Paper.close_id == Close.id)
                    .join(Version, Paper.version_id == Version.id)
                    .where(
                        Version.engine == "aqtrader",
                        ~Paper.frozen,
                        Paper.start <= day,
                        (
                            Paper.error.is_not(None)
                            | Paper.close_id.is_(None)
                            | (Close.day < day)
                        ),
                    )
                    .limit(1)
                )
            )
    return False


async def pending(day, seconds, reason):
    async with Session.begin() as db:
        state = await db.get(DailyState, 1)
        if not state:
            state = DailyState(id=1)
            db.add(state)
        previous = await db.scalar(
            select(DailyLog.error)
            .where(DailyLog.day == day, DailyLog.status == "pending")
            .order_by(DailyLog.id.desc())
            .limit(1)
        )
        if state.pending != day or previous != reason:
            db.add(log(day, "check", seconds, "pending", reason))
        state.pending = day
    return False


async def publish(
    day,
    closes,
    links,
    logs,
    only_accounts,
    notify=False,
    *,
    replay=False,
    correction=None,
):
    async with Session.begin() as db:
        for close in closes.values():
            if not await db.get(Close, close.id):
                db.add(close)
        await db.flush()
        for account, version, k in links:
            if k not in closes:
                if account:
                    paper = await db.get(Paper, account, with_for_update=True)
                    paper.error = UPDATE_FAILED if paper.close_id else START_FAILED
                continue
            close_id = closes[k].id
            if account:
                paper = await db.get(Paper, account, with_for_update=True)
                if correction and (paper is None or paper.version_id != version):
                    continue
                if paper.frozen:
                    continue
                if paper.pending_start:
                    paper.start = date.fromisoformat(closes[k].snapshot["start"])
                    paper.pending_start = False
                paper.close_id = close_id
                paper.error = None
            else:
                await db.merge(Shared(version_id=version, close_id=close_id))
        if correction:
            await db.flush()
            await corrections.guard(db, day, correction)
        elif not only_accounts:
            await db.merge(DailyState(id=1, asof=day, pending=None))
            if notify:
                await rebalanced(db, day, closes, links, replay=replay)
        logs.append(log(day, "publish", perf_counter() - logs.timer))
        db.add_all(logs)


def log(day, step, seconds, status="succeeded", error=None):
    return DailyLog(day=day, step=step, seconds=seconds, status=status, error=error)


class Steps(list):
    def start(self, step):
        self.step = step
        self.timer = perf_counter()

    def finish(self, day):
        self.append(log(day, self.step, perf_counter() - self.timer))


async def run(
    day,
    batch,
    official,
    papers,
    problem,
    check_time,
    only_accounts,
    *,
    replay=False,
    baseline=None,
):
    logging.getLogger(__name__).info(
        "Processing trading day", extra={"job": day.isoformat()}
    )
    logs = Steps()
    if problem:
        return await pending(day, check_time, problem)
    logs.append(log(day, "check", check_time))
    closes, links = {}, []
    try:
        for step, items in (("official", official), ("accounts", papers)):
            logs.start(step)
            seen = len(links)
            await batch.project(items, day, closes, links)
            logs.finish(day)
            for k in dict.fromkeys(k for _, _, k in links[seen:] if k not in closes):
                error = f"{k[0]} from {k[1]}: {batch.failed[k]}"[:500]
                logs.append(log(day, step, 0, "failed", error))
        if (
            not feeds.synthetic()
            and feeds.stamp(await asyncio.to_thread(feeds.read_feeds)) != batch.stamp
        ):
            return await pending(
                day, check_time, "Market data changed during publication"
            )
        logs.start("signals")
        if links and not closes:
            # Nothing worked, so the fault is in the service rather than a strategy.
            raise RuntimeError("Every strategy calculation failed")
        logs.finish(day)
        if baseline and not only_accounts:
            logs.append(log(day, baseline, 0))
        logs.start("publish")
        recent = (date.fromisoformat(batch.end) - day).days < RECENT
        await publish(day, closes, links, logs, only_accounts, recent, replay=replay)
        return True
    except Exception as exc:
        logs.append(
            log(
                day, logs.step, perf_counter() - logs.timer, "failed", public_error(exc)
            )
        )
        async with Session.begin() as db:
            db.add_all(logs)
            if not only_accounts:
                state = await db.get(DailyState, 1)
                if not state:
                    state = DailyState(id=1)
                    db.add(state)
                state.pending = day
            else:
                for _, _, _, account in papers:
                    (await db.get(Paper, account)).error = START_FAILED
        raise


async def process(
    start=None, end=None, *, explicit=False, only_accounts=False, watch=False
):
    directory = strategy_dir()
    directory.mkdir(exist_ok=True, parents=True)
    lock = FileLock(str(directory / ".daily.lock"), thread_local=False)
    # Waiting for the other scheduler must not strand a blocking executor
    # thread during shutdown (for example queue waiting on daily).
    while not shutdown.requested():
        try:
            lock.acquire(timeout=0)
            break
        except Timeout:
            await shutdown.pause(0.2)
    else:
        return 0
    try:
        count = await replay(start, end, explicit, only_accounts, watch)
    finally:
        lock.release()

    # The DB commit, strategy lock and outbound notifications are independent of
    # the regenerable chart projection. Retry on quiet watch ticks as well.
    if (
        not shutdown.requested()
        and not only_accounts
        and (count or watch)
        and os.getenv("OIP_CHART_DIR")
    ):
        await refresh_charts()
    return count


async def refresh_charts():
    from datetime import time

    from oip import calendar_clock

    # Never compete with collection for the daily data feeds, including a
    # first-time rebuild after a restart. The watch loop will catch up.
    if time(18, 20) <= calendar_clock.local_now().time() < time(19, 25):
        return
    try:
        from oip.charts import START, chart_dir, related
        from oip.charts.build import build, published

        stamp = await published()
        if stamp and stamp >= START:
            result = await asyncio.to_thread(build, chart_dir(), stamp)
            if result["changed"]:
                logging.getLogger(__name__).info(
                    "Market charts updated through %s in %.3f s",
                    stamp,
                    result["seconds"],
                )
            # New same-day public versions are picked up by behind(). A
            # withdrawal takes effect at read time, before this cleanup.
            await related.refresh(chart_dir(), stamp)
    except Exception:  # noqa: BLE001 - never block a published strategy or leak a path
        logging.getLogger(__name__).warning(
            "Chart publication deferred; the previous revision remains available"
        )


async def replay(start, end, explicit, only_accounts, watch):
    before = perf_counter()
    market = await asyncio.to_thread(Market, publication=True)
    if watch:
        end = due(market)
        if not end:
            return 0
    state, official, papers = await plans(only_accounts)
    if only_accounts and (not state.asof or not papers):
        return 0
    end = state.asof.isoformat() if only_accounts else end or market.last
    if not end or (market.cap and end > market.cap):
        raise ValueError("Date is outside OIP_ASOF or benchmark is unavailable")
    date.fromisoformat(end)
    if start and date.fromisoformat(start) > date.fromisoformat(end):
        raise ValueError("Invalid replay interval")
    if state.asof and end < state.asof.isoformat():
        return 0
    if not market.synthetic and explicit and end not in market.calendar:
        return 0
    low = start or end
    if watch and not state.asof and market.last and end > market.last:
        low = market.last
    if state.asof and end > state.asof.isoformat():
        low = (state.asof + timedelta(days=1)).isoformat()
    elif state.asof:
        if (
            watch
            and not state.pending
            and not await behind(state.asof, official, papers)
        ):
            return await corrections.correct(market, state.asof, official, papers)
        low = end
    if state.pending and not only_accounts:
        if end < state.pending.isoformat() and watch:
            return 0
        low = min(low, state.pending.isoformat())
    if only_accounts:
        low = end
    fixed = {s for v, _, _, _ in official + papers for s in v.pool}
    if market.synthetic:
        fixed.discard("sh.000300")
    days, failures = await asyncio.to_thread(market.inspect, low, end, fixed)
    if explicit and end in market.calendar and end not in market.dates:
        failures[end] = "Missing benchmark session"
        days = sorted(set(days) | {end})
    if state.pending and low <= state.pending.isoformat() <= end and not only_accounts:
        pending = state.pending.isoformat()
        if pending not in days and (market.synthetic or pending in market.calendar):
            failures[pending] = "Missing benchmark session"
            days = sorted([*days, pending])
    if not days:
        return 0
    invalid = min(failures, default=None)
    valid = [d for d in days if not invalid or d < invalid]
    stamp = await asyncio.to_thread(market.identity, fixed)
    batch = Batch(valid[-1] if valid else end, stamp)
    elapsed = (perf_counter() - before) / len(days)
    count = 0
    for d in days:
        if shutdown.requested():
            break
        if not await run(
            date.fromisoformat(d),
            batch,
            official,
            papers,
            failures.get(d),
            elapsed,
            only_accounts,
            replay=start is not None,
            baseline=corrections.baseline(market, date.fromisoformat(d)),
        ):
            print(f"{d} pending", flush=True)
            break
        count += 1
    return count


async def main():
    setup("daily")
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("run").add_argument("--date")
    replay_cmd = commands.add_parser("replay")
    replay_cmd.add_argument("--from", dest="start", required=True)
    replay_cmd.add_argument("--to", dest="end", required=True)
    commands.add_parser("watch")
    args = parser.parse_args()
    try:
        if args.action == "watch":
            while not shutdown.requested():
                beat("daily")
                try:
                    await process(watch=True)
                except Exception:  # noqa: BLE001 - keep retrying without leaking worker input
                    logging.getLogger(__name__).error(
                        "Daily watch retry", exc_info=False
                    )
                await shutdown.pause(poll_delay())
        elif args.action == "run":
            print("Published days", await process(end=args.date, explicit=True))
        else:
            print("Published days", await process(args.start, args.end))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    shutdown.run(main())
