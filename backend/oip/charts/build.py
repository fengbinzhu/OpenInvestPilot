"""Build from the site's published watermark. A failed build cannot advance CURRENT."""

import argparse
import asyncio
import json
import resource
import time
from datetime import date
from pathlib import Path

import numpy as np
from filelock import FileLock

from oip import shutdown
from oip.data import feeds
from oip.engine.bundle import MARKETS

from . import INTERVALS, START, ChartError, chart_dir, overview, projections, store
from .feed import Feed
from .warmup import seed

BLOCK_DAYS = 5
ARCHIVE_DAYS = 64


def archive(directory, feed, old):
    """Build once. There are no pre-cutoff minute blocks or minute projections."""
    expected = feed.days[feed.daily_start : feed.start]
    if "archive" in old:
        if [d for p in old["archive"] for d in p["days"]] != expected:
            raise ChartError("Historical calendar changed; rebuild required")
        return old["archive"]
    blocks = []
    for start in range(feed.daily_start, feed.start, ARCHIVE_DAYS):
        end = min(start + ARCHIVE_DAYS, feed.start)
        daily = feed.daily(start, end)
        blocks.append(
            {
                "days": feed.days[start:end],
                "width": feed.n,
                "daily": store.put_dense(directory, daily.transpose(1, 0, 2)),
            }
        )
        del daily
    return blocks


def summaries(feed, old, initial):
    previous = {row["symbol"]: row for row in old.get("quotes", [])}
    for i, code in enumerate(feed.symbols):
        name, listing, retired = feed.basic.get(code, ("", "", ""))
        if (listing and listing > feed.asof) or (retired and retired < START):
            continue
        was = previous.get(code, {})
        last = was.get("last")
        if not last and initial is not None:
            last = initial[i, INTERVALS.index("1d"), 0]
            last = float(last) if last > 0 else None
        factor = feed.factors[-1, i]
        if not np.isfinite(factor):
            if was:
                raise ChartError("Missing current factor")
            continue
        yield {
            "symbol": code,
            "name": name or code,
            "day": was.get("day"),
            "last": last,
            "prior": was.get("prior"),
            "factor": float(factor),
            "amount": 0.0,
            "delisted": bool(retired and retired <= feed.asof),
        }


def update_quotes(rows, symbols, days, matrix):
    for col, code in enumerate(symbols):
        if code not in rows:
            continue
        item = rows[code]
        data = matrix[:, col, :]
        for d in np.flatnonzero(np.isfinite(data[:, 3])):
            item["prior"] = item["last"]
            item["last"] = float(data[d, 3])
            item["day"] = days[d]
        if np.isfinite(data[-1, 5]):
            item["amount"] = float(data[-1, 5])
        else:
            item["amount"] = 0.0


def append(directory, feed, old):
    known = old.get("symbols", [])
    parts = list(old.get("parts", []))
    days = [day for item in parts for day in item["days"]]
    begin = feed.start + len(days)
    if known != feed.symbols[: len(known)] or days != feed.days[feed.start : begin]:
        raise ChartError("Feed axes changed; a verified rebuild is required")
    history = archive(directory, feed, old)
    if parts and begin == len(feed.days):
        # An in-place v1 upgrade only attaches historical prices. Preserve
        # the exact quotes, indicators and minute references users have seen.
        return {
            key: old[key]
            for key in ("parts", "symbols", "seed", "seed_width", "next_day", "quotes")
        } | {"archive": history}
    initial = None
    if parts:
        state_digest = old["seed"]
        seed_width = old["seed_width"]
    else:
        initial = seed(feed)
        state_digest = store.put_dense(directory, initial)
        seed_width = feed.n
    rows = {q["symbol"]: q for q in summaries(feed, old, initial)}
    del initial
    for start in range(begin, len(feed.days), BLOCK_DAYS):
        if shutdown.requested():
            raise ChartError("Projection interrupted")
        end = min(len(feed.days), start + BLOCK_DAYS)
        session_days = feed.days[start:end]
        daily = feed.daily(start, end)
        update_quotes(rows, feed.symbols, session_days, daily)
        bars = feed.minutes(start, end, daily)
        digest, size = store.put_minutes(directory, bars)
        del bars
        part = {
            "days": session_days,
            "width": feed.n,
            "daily": store.put_dense(directory, daily.transpose(1, 0, 2)),
            "minute": digest,
            "size": size,
        }
        parts.append(part)
    if not rows or not parts or parts[-1]["days"][-1] != feed.asof:
        raise ChartError("No published sessions")
    return {
        "archive": history,
        "parts": parts,
        "symbols": feed.symbols,
        "seed": state_digest,
        "seed_width": seed_width,
        "next_day": feed.next_day,
        "quotes": sorted(rows.values(), key=lambda q: (-q["amount"], q["symbol"])),
    }


def build(directory, asof, *, rebuild=False, refresh_overview=False):
    if date.fromisoformat(asof).isoformat() != asof or asof < START:
        raise ChartError("No sessions since chart inception")
    directory = Path(directory).resolve()
    if any(directory.is_relative_to(feeds.cache(m).parent.resolve()) for m in MARKETS):
        raise ChartError("A separate chart directory is required")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with FileLock(str(directory / ".build.lock"), timeout=0):
        before = store.pointer(directory)
        prior = before.get("active")
        baseline = {}
        if prior and not rebuild:
            baseline = store.catalog(directory, prior)
            if baseline["asof"] > asof:
                raise ChartError("Publication cannot move backwards")
            if baseline["asof"] == asof and baseline["format"] == store.FORMAT:
                attached = overview.prepare(directory, baseline, force=refresh_overview)
                if attached:
                    projections.prune(directory / "overview")
                return {"asof": asof, "changed": False, "overview": attached}
        start = time.monotonic()
        markers = feeds.read_feeds()
        data = {"format": store.FORMAT, "asof": asof, "markets": {}}
        counts = {}
        for market in MARKETS:
            if shutdown.requested():
                raise ChartError("Projection interrupted")
            if markers[market]["last_date"] < asof:
                raise ChartError("Feed is behind publication")
            feed = Feed(market, asof)
            old = baseline.get("markets", {}).get(market, {})
            venue = append(directory, feed, old)
            venue["verified"] = store.check_files(
                directory, venue, baseline=old.get("verified", {})
            )
            data["markets"][market] = venue
            counts[market] = dict(
                feed.stats,
                listed=len(venue["quotes"]),
                columns=feed.n,
                blocks=len(venue["parts"]),
            )
            del feed
        if feeds.read_feeds() != markers:
            raise ChartError("Input changed while building")

        def prepare(staged):
            previous = baseline or (store.catalog(directory, prior) if prior else None)
            upgrade = baseline.get("asof") == asof
            folder = directory / "overview"
            digest, current = (
                projections.find(folder, baseline) if upgrade else (None, None)
            )
            if (
                current
                and not refresh_overview
                and overview.ready(folder, current, staged)
            ):
                projections.publish(
                    folder, dict(current, source=staged["revision"]), digest
                )
            else:
                overview.prepare(directory, staged, previous, force=True)
            if upgrade:
                with FileLock(str(directory / ".related.lock"), timeout=0):
                    folder = directory / "related"
                    digest, current = projections.find(folder, baseline)
                    if current:
                        projections.publish(
                            folder, dict(current, source=staged["revision"]), digest
                        )
            if feeds.read_feeds() != markers:
                raise ChartError("Market input changed while staging")

        store.activate(directory, data, prior, prepare=prepare)
        projections.prune(directory / "overview")
        return {
            "asof": asof,
            "changed": True,
            "counts": counts,
            "seconds": round(time.monotonic() - start, 3),
            "peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        }


async def published():
    from oip.db import DailyState, Session

    async with Session() as db:
        state = await db.get(DailyState, 1)
        return state.asof.isoformat() if state and state.asof else None


async def main():
    from datetime import time as local_time

    from oip import calendar_clock
    from oip.db import engine

    from . import related

    parser = argparse.ArgumentParser()
    parser.add_argument("--through", type=date.fromisoformat)
    parser.add_argument("--rebuild", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument(
        "--refresh-overview",
        action="store_true",
        help="Refresh derived market fields without rebuilding any price block",
    )
    args = parser.parse_args()
    if local_time(18, 20) <= calendar_clock.local_now().time() < local_time(19, 25):
        raise SystemExit(
            "Market collection in progress. Retry after 19:25 Asia/Shanghai."
        )
    directory = chart_dir()
    try:
        stamp = await published()
    finally:
        await engine.dispose()
    if not directory or not stamp:
        raise SystemExit("No chart directory or published trading day")
    if args.through and args.through.isoformat() > stamp:
        raise SystemExit("Requested day has not been published")
    through = args.through.isoformat() if args.through else stamp
    if args.verify:
        data = store.current(directory, through)
        if data["asof"] != through:
            raise SystemExit("Published chart data is behind")
        for venue in data["markets"].values():
            store.check_files(directory, venue, full=True)
        _, doc = projections.find(directory / "overview", data)
        if not doc or not overview.ready(directory / "overview", doc, data):
            raise SystemExit("Market overview is not current")
        for sessions in doc["amounts"].values():
            for digest in sessions.values():
                overview.check_amount(directory / "overview", digest)
        _, index = projections.find(directory / "related", data)
        if not index:
            raise SystemExit("Missing related strategy index")
        print("Charts verified", through)
    else:
        result = build(
            directory,
            through,
            rebuild=args.rebuild,
            refresh_overview=args.refresh_overview,
        )
        try:
            result["related"] = await related.refresh(directory, through)
        finally:
            await engine.dispose()
        print(json.dumps(result), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
