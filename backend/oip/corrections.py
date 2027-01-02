"""Same-session corrections under the publisher lock. No new trading day or alerts."""

import asyncio
import hashlib
import json
import os
import re
from datetime import date, datetime, time
from time import monotonic

from sqlalchemy import select

from oip import calendar_clock
from oip.config import strategy_dir
from oip.data import feeds
from oip.db import Close, DailyLog, DailyState, Paper, Project, Session, Shared, now

STABLE_SECONDS = 180
OFFICIAL_DELAYS = (180, 360, 720, 1440, 2880, 3600)
_candidate = None
PREFIX = "feed:"
MARKETS = ("AShare", "AShareETF")


def blocked():
    return time(18, 20) <= calendar_clock.local_now().time() < time(19, 25)


def revision(markers, day):
    """Keep the two market fingerprints separate in an existing publisher log step."""
    if any(markers[m]["last_date"] != day.isoformat() for m in MARKETS):
        return None
    metadata = [json.loads(feeds.manifest(m).read_bytes()) for m in MARKETS]
    weeks = {date.fromisoformat(d["last_week"]) for d in metadata}
    built = [datetime.fromisoformat(d["built_at"]) for d in metadata]
    if (
        len(weeks) != 1
        or max(weeks) > day
        or any(d["last_date"] != day.isoformat() for d in metadata)
    ):
        return None
    week = weeks.pop().strftime("%Y%m%d")
    return PREFIX + week + ":" + ":".join(
        markers[m]["sha256"][:24] for m in MARKETS
    ), built


def baseline(market, day):
    if market.synthetic:
        return None
    try:
        pair = revision(market.markers, day)
        return pair[0] if pair else None
    except (OSError, KeyError, TypeError, ValueError):
        # Optional weekly metadata must never prevent regular daily publication.
        return None


def uses_weekly(version):
    if version.strategy_id in ("chinext_1d", "chinext_5d"):
        return True
    # Include private copies and community versions without executing user code.
    path = strategy_dir() / version.code_ref / "strategy.py"
    return bool(
        re.search(r"wk_|weeklyK|weekly/", path.read_text(encoding="utf-8"))
        or re.search(r"wk_|weeklyK|weekly/", json.dumps(version.params))
    )


async def previous(day):
    async with Session() as db:
        return await db.scalar(
            select(DailyLog.step)
            .where(
                DailyLog.day == day,
                DailyLog.step.startswith(PREFIX),
                DailyLog.status == "succeeded",
            )
            .order_by(DailyLog.id.desc())
            .limit(1)
        )


async def needed(day, official, papers, stamp):
    async with Session() as db:
        versions = {v.id for v, *_ in official}
        accounts = {p for *_, p in papers}
        shared = dict(
            (
                await db.execute(
                    select(Shared.version_id, Close.snapshot)
                    .join(Close, Shared.close_id == Close.id)
                    .where(Close.day == day, Shared.version_id.in_(versions))
                )
            ).all()
        )
        running = dict(
            (
                await db.execute(
                    select(Paper.id, Close.snapshot)
                    .join(Close, Paper.close_id == Close.id)
                    .where(Close.day == day, Paper.id.in_(accounts), ~Paper.frozen)
                )
            ).all()
        )
    return (
        [
            r
            for r in official
            if r[0].id in shared and shared[r[0].id].get("market_sha256") != stamp
        ],
        [
            r
            for r in papers
            if r[3] in running and running[r[3]].get("market_sha256") != stamp
        ],
    )


def stable(day, markers, old):
    global _candidate
    try:
        pair = revision(markers, day)
    except (KeyError, ValueError, OSError, TypeError):
        # Legacy daily-only metadata and files being replaced cannot certify
        # a weekly revision. Discard even a partially elapsed stability window.
        pair = None
    if not pair:
        _candidate = None
        return None
    key, built = pair
    if key == old:
        _candidate = None
        return None
    _, week, *parts = key.split(":")
    if old:
        _, last, *before = old.split(":")
        if week < last or any(a == b for a, b in zip(parts, before, strict=True)):
            _candidate = None
            return None
        weekly = week > last
    else:
        # Upgrade from a release with only a combined digest. One updated
        # manifest must never bootstrap a partial two-market correction.
        weekly = any(t.weekday() == 5 for t in built)
    if built[0].date() != built[1].date() or any(t.date() < day for t in built):
        _candidate = None
        return None
    if (
        weekly
        and built[0].weekday() == 5
        and min(t.time() for t in built) < time(8, 30)
    ):
        _candidate = None
        return None
    stamp = feeds.stamp(markers)
    if not _candidate or _candidate[0] != stamp:
        _candidate = (stamp, monotonic())
        return None
    if monotonic() - _candidate[1] < STABLE_SECONDS:
        return None
    return key, weekly, stamp


def retry_step(stamp, plan):
    version, start, cash, account = plan
    identity = json.dumps([version.id, start, str(cash), account]).encode()
    return f"retry:{stamp[:20]}:{hashlib.sha256(identity).hexdigest()[:32]}"


async def ready_retries(day, stamp, plans):
    """Read durable per-plan attempts only for this published day and exact feed."""
    async with Session() as db:
        steps = await db.execute(
            select(DailyLog.step, DailyLog.status, DailyLog.created)
            .where(
                DailyLog.day == day, DailyLog.step.startswith(f"retry:{stamp[:20]}:")
            )
            .order_by(DailyLog.id)
        )
    pending = {}
    for step, status, created in steps:
        if status == "queued":
            pending[step] = (0, created)
        elif status == "retry" and step in pending:
            pending[step] = (pending[step][0] + 1, created)
        else:
            pending.pop(step, None)
    if not pending:
        return []
    current = now()
    interval = max(1.0, float(os.getenv("OIP_WATCH_SECONDS", "180")))
    due = []
    for plan in plans:
        state = pending.get(retry_step(stamp, plan))
        if state:
            failures, last = state
            delay = min(3600, interval * 2 ** min(12, max(0, failures - 1)))
            if not failures or (current - last).total_seconds() >= delay:
                due.append(plan)
    return due


async def publish_dependents(day, stamp, plans, closes):
    """Failed simulations keep their prior close. Never put them on daily's error path."""
    from oip.daily import Batch, Steps, log, publish

    if not plans or blocked():
        return 0
    batch = Batch(day.isoformat(), stamp)
    logs = Steps()
    logs.start("correction_dependents")
    links = []
    await batch.project(plans, day, closes, links)
    success = [
        link
        for link in links
        if link[2] not in batch.failed
        and link[2] in closes
        and closes[link[2]].day == day
    ]
    finished = {(account, version) for account, version, _ in success}
    logs.finish(day)
    for plan in plans:
        status = "succeeded" if (plan[3], plan[0].id) in finished else "retry"
        entry = log(day, retry_step(stamp, plan), 0, status)
        entry.created = now()
        logs.append(entry)
    logs.start("publish")
    results = {key: closes[key] for _, _, key in success}
    await publish(day, results, success, logs, False, correction=stamp)
    return int(bool(success))


async def official_ready(day, key):
    """Consecutive failures of this revision only, including across restarts."""
    async with Session() as db:
        history = await db.execute(
            select(DailyLog.step, DailyLog.status, DailyLog.created)
            .where(DailyLog.day == day, DailyLog.step.startswith(PREFIX))
            .order_by(DailyLog.id.desc())
            .limit(len(OFFICIAL_DELAYS))
        )
    failures = []
    for step, status, created in history:
        if step != key or status != "retry":
            break
        failures.append(created)
    if not failures:
        return True
    return (now() - failures[0]).total_seconds() >= OFFICIAL_DELAYS[len(failures) - 1]


async def groups(shared, papers, *, weekly):
    # daily.plans includes public community releases in the shared list too.
    async with Session() as db:
        primary = set(await db.scalars(select(Project.id).where(Project.official)))

    def group():
        required, dependent = [], []
        flags = {}
        for plan in shared + papers:
            version, _, _, account = plan
            mandatory = account is None and version.strategy_id in primary
            if weekly and version.id not in flags:
                try:
                    flags[version.id] = uses_weekly(version)
                except (OSError, UnicodeError):
                    if mandatory:
                        raise
                    # An unreadable private version must not abort official publication.
                    # Let the isolated calculation report it and retry normally.
                    flags[version.id] = True
            if not weekly or flags[version.id]:
                (required if mandatory else dependent).append(plan)
        return required, dependent

    return await asyncio.to_thread(group)


async def correct(market, day, official, papers):
    from oip.daily import log

    if market.synthetic or blocked() or market.last != day.isoformat():
        return 0
    old = await previous(day)
    change = stable(day, market.markers, old)
    if not change:
        if not old or baseline(market, day) != old:
            return 0
        stamp = feeds.stamp(market.markers)
        retry = await ready_retries(day, stamp, official + papers)
        if not retry:
            return 0
        shared, accounts = await needed(
            day,
            [r for r in retry if r[3] is None],
            [r for r in retry if r[3] is not None],
            stamp,
        )
        return await publish_dependents(day, stamp, shared + accounts, {})

    key, weekly, stamp = change
    if not await official_ready(day, key):
        return 0
    shared, accounts = await needed(day, official, papers, stamp)
    try:
        required, dependent = await groups(shared, accounts, weekly=weekly)
        closes = await publish_official(day, key, stamp, required, dependent)
    except Exception:
        # Never acknowledge an incomplete revision. A superseded feed or a
        # publication window change isn't a failure of the next official batch.
        async with Session.begin() as db:
            await guard(db, day, stamp)
            failure = log(day, key, 0, "retry")
            failure.created = now()
            db.add(failure)
        raise
    updated = await publish_dependents(day, stamp, dependent, closes)
    return int(bool(required) or updated)


async def publish_official(day, key, stamp, required, dependent):
    from oip.daily import Batch, Steps, log, publish

    batch = Batch(day.isoformat(), stamp)
    logs = Steps()
    closes, links = {}, []
    logs.start("correction")
    await batch.project(required, day, closes, links)
    if (
        batch.failed
        or len(links) != len(required)
        or any(k not in closes or closes[k].day != day for _, _, k in links)
    ):
        raise RuntimeError("Incomplete correction; retaining published results")
    logs.finish(day)
    logs.append(log(day, key, 0))
    # Persist the follow-up work in the official transaction so a restart
    # between the two phases cannot lose it or replay the official release.
    logs.extend(log(day, retry_step(stamp, plan), 0, "queued") for plan in dependent)
    logs.start("publish")
    await publish(day, closes, links, logs, False, correction=stamp)
    return closes


async def guard(db, day, stamp):
    state = await db.get(DailyState, 1, with_for_update=True)
    if (
        not state
        or state.asof != day
        or state.pending
        or blocked()
        or feeds.stamp(feeds.read_feeds()) != stamp
    ):
        raise RuntimeError("Correction superseded; retaining published results")
