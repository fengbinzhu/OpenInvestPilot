"""Same-session corrections under the publisher lock. No new trading day or alerts."""

import json
import re
from datetime import date, datetime, time
from time import monotonic

from sqlalchemy import select

from oip import calendar_clock
from oip.config import strategy_dir
from oip.data import feeds
from oip.db import Close, DailyLog, DailyState, Paper, Session, Shared

STABLE_SECONDS = 180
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


async def correct(market, day, official, papers):
    import asyncio

    from oip.daily import Batch, Steps, log, publish

    if market.synthetic or blocked() or market.last != day.isoformat():
        return 0
    old = await previous(day)
    change = stable(day, market.markers, old)
    if not change:
        return 0
    key, weekly, stamp = change
    official, papers = await needed(day, official, papers, stamp)
    if weekly:

        def filter_plans():
            flags = {v.id: uses_weekly(v) for v, *_ in official + papers}
            return [r for r in official if flags[r[0].id]], [
                r for r in papers if flags[r[0].id]
            ]

        official, papers = await asyncio.to_thread(filter_plans)
    batch = Batch(day.isoformat(), stamp)
    logs = Steps()
    closes, links = {}, []
    logs.start("correction")
    await batch.project(official + papers, day, closes, links)
    if batch.failed or any(
        k not in closes or closes[k].day != day for _, _, k in links
    ):
        raise RuntimeError("Incomplete correction; retaining published results")
    logs.finish(day)
    logs.append(log(day, key, 0))
    logs.start("publish")
    await publish(day, closes, links, logs, False, correction=stamp)
    return int(bool(links))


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
