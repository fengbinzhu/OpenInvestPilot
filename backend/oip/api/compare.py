"""Past backtests of the signed-in user, and several results over the same days."""

import asyncio
import json
from itertools import combinations, pairwise
from math import fsum
from statistics import StatisticsError, correlation

from sqlalchemy import and_, or_, select

from oip.api.handlers import (
    execution,
    job_error,
    missing,
    owned,
    personal_metrics,
    summary,
    visible,
)
from oip.api.previews import miniature
from oip.config import strategy_dir
from oip.data.securities import resolve
from oip.db import Close, Job, Project, Result, Session, Shared, Version
from oip.metrics import range_offset, summarize
from oip.series import read

PAGE = 30


def open_to(user, project):
    """A strategy withdrawn or deleted since the run can no longer be opened."""
    public = project.official or project.community
    live = not project.withdrawn and project.deleted is None
    return live and (public or project.owner == user)


def older(query, last):
    """Continue after a job. New ones may arrive between two pages."""
    return query.where(
        or_(
            Job.created < last.created,
            and_(Job.created == last.created, Job.id < last.id),
        )
    )


async def annotate(id, user, body):
    async with Session.begin() as db:
        job = await owned(db, id, user)
        if not job:
            return missing
        if "favorite" in body:
            job.favorite = body["favorite"]
        if "memo" in body:
            job.memo = body["memo"].strip() or None
    return None, 204


async def history(user, strategy=None, q="", before=None, favorite=False):
    async with Session() as db:
        query = (
            select(Job, Version, Project, Result.metrics, Result.files)
            .join(Version, Job.version_id == Version.id)
            .join(Project, Version.strategy_id == Project.id)
            .outerjoin(Result, Result.job_id == Job.id)
            .where(Job.owner == user, Job.kind == "backtest")
        )
        if strategy:
            query = query.where(Project.id == strategy)
        if favorite:
            query = query.where(Job.favorite)
        if q.strip():
            query = query.where(
                or_(
                    Project.name.icontains(q.strip(), autoescape=True),
                    Job.memo.icontains(q.strip(), autoescape=True),
                )
            )
        if before:
            last = await owned(db, before, user)
            if not last:
                return missing
            query = older(query, last)
        query = query.order_by(Job.created.desc(), Job.id.desc()).limit(PAGE + 1)
        rows = (await db.execute(query)).all()
    charts = await asyncio.to_thread(
        lambda: {
            job.id: miniature(files.get("curve"), job.id, metrics)
            for job, _, _, metrics, files in rows[:PAGE]
            if metrics and files
        }
    )
    return {
        "items": [
            {
                **summary(job, version),
                "favorite": job.favorite,
                "memo": job.memo,
                "metrics": personal_metrics(metrics) if metrics else None,
                "curve": charts.get(job.id, []),
                "created": job.created.isoformat() + "Z",
                "strategy_id": project.id if open_to(user, project) else None,
                "color_id": project.id,
                "version_id": version.id,
                "name": project.name,
                "revision": version.revision,
                "note": version.note
                if project.owner == user and not version.locked
                else None,
            }
            for job, version, project, metrics, _ in rows[:PAGE]
        ],
        "more": len(rows) > PAGE,
    }


async def load(db, key, user):
    """The stored result behind one key, or the error to answer with."""
    kind, id = key.split(":")
    if kind == "s":
        pair = (await db.execute(visible(user).where(Project.id == id))).first()
        pointer = pair and await db.get(Shared, pair[1].id)
        if not pointer or not (pair[0].official or pair[0].community):
            return missing
        project, version = pair
        close = await db.get(Close, pointer.close_id)
        day = close.day.isoformat()
        metrics, snapshot, params = close.metrics, close.snapshot, version.params

        def document(name):
            values = read(close.series_ref, name)
            if name == "snapshot":
                return values
            if name == "positions":
                return {d: rows for d, rows in values.items() if d <= day}
            return [x for x in values if x["date"] <= day]

    else:
        job = await owned(db, id, user) if user else None
        if not job:
            return missing
        stored = await db.get(Result, id)
        version = await db.get(Version, job.version_id)
        if job.status != "succeeded" or not stored:
            return {"detail": job_error(job, version) or job.status}, 409
        project = await db.get(Project, version.strategy_id)
        metrics, snapshot = stored.metrics, job.snapshot
        params = job.inputs["params"]

        def document(name):
            return json.loads((strategy_dir() / stored.files[name]).read_text("utf-8"))

    return {
        "about": {
            **execution(version),
            "key": key,
            "strategy_id": project.id if open_to(user, project) else None,
            "color_id": project.id,
            "version_id": version.id,
            "name": project.name,
            "revision": version.revision,
            "params": {} if version.locked else params,
            "shared": kind == "s",
        },
        "metrics": metrics,
        "snapshot": snapshot,
        "document": document,
    }


def related(a, b):
    try:
        return max(-1.0, min(1.0, correlation(a, b)))
    except StatisticsError:  # A strategy that never traded has no variation.
        return None


def align(found, start):
    """Every result over the days they all have, rebased to one at the first of them."""
    data = []
    for item in found:
        curve, trades = (item["document"](name) for name in ("curve", "trades"))
        data.append(({p["date"]: p for p in curve}, trades, curve))
    days = sorted(set.intersection(*(set(points) for points, _, _ in data)))
    if len(days) < 2:
        return None
    bounds = {"start": days[0], "end": days[-1]}
    marks = [item["metrics"].get("oos_start") for item in found]
    boundary = max(marks) if all(marks) else None
    if boundary and not days[0] < boundary < days[-1]:
        boundary = None
    if start:
        # As for the trailing returns, the last close on or before the date is the base.
        days = days[range_offset(days, start) :]
        if len(days) < 2:
            return None

    first, items, moves, bases = days[0], [], [], []
    for item, (points, trades, curve) in zip(found, data):
        part = [points[d] for d in days]
        # Comparison starts at the common close. Strip the pre-window opening
        # marker so both chart and statistics use this same denominator.
        if "opening_nav" in part[0]:
            part[0] = {k: v for k, v in part[0].items() if k != "opening_nav"}
        metrics = item["metrics"]
        # Runs from before the accounting change do not record slippage on each fill.
        exact = metrics.get("accounting_version") in ("fills-v1", "aqtrader-v1")
        within = [
            t
            for t in trades
            if t["date"] <= days[-1]
            and (t["date"] > first or first == curve[0]["date"] == t["date"])
        ]
        full = summarize(
            part,
            within if exact else [],
            metrics.get("initial_cash") or 1_000_000.0,
            metrics.get("fees"),
            metrics.get("slippage_bps"),
            None,
        )
        nav = [p["nav"] / part[0]["nav"] for p in part]
        bases.append([p["benchmark"] / part[0]["benchmark"] for p in part])
        moves.append([b / a - 1 for a, b in pairwise(nav)])
        items.append(
            {
                **item["about"],
                "start": curve[0]["date"],
                "end": curve[-1]["date"],
                "nav": [round(n, 6) for n in nav],
                "benchmark": item["snapshot"]["benchmark"],
                "base": [round(n, 6) for n in bases[-1]],
                "metrics": {
                    **full["full"],
                    "trades": len(within),
                    "annual_turnover": full["annual_turnover"] if exact else None,
                    "cost_initial": full["cost_initial"] if exact else None,
                },
            }
        )

    def differs(read):
        return len({json.dumps(read(x), sort_keys=True) for x in found}) > 1

    checks = {
        "benchmark": differs(lambda x: x["snapshot"]["benchmark"]),
        "fees": differs(lambda x: x["metrics"].get("fees")),
        "slippage": differs(lambda x: x["metrics"].get("slippage_bps")),
        "cash": differs(lambda x: x["metrics"].get("initial_cash")),
        "accounting": differs(lambda x: x["metrics"].get("accounting_version")),
    }
    # File identities depend on the range of a run, so compare what was read instead.
    checks["data"] = not checks["benchmark"] and any(
        abs(a - b) > 1e-9 for other in bases[1:] for a, b in zip(bases[0], other)
    )
    return {
        "bounds": bounds,
        "start": first,
        "end": days[-1],
        "oos_start": boundary,
        "synthetic": any(x["snapshot"].get("synthetic") for x in found),
        "benchmark": None if checks["benchmark"] else found[0]["snapshot"]["benchmark"],
        "dates": days,
        "base": [] if checks["benchmark"] else [round(n, 6) for n in bases[0]],
        "items": items,
        "correlation": [[related(a, b) for b in moves] for a in moves],
        "differs": [k for k, different in checks.items() if different],
    }


async def compare(items, start=None, user=None, day=None, *, _overlap=False):
    keys = list(dict.fromkeys(items.split(",")))
    if len(keys) < 2:
        return {"detail": "Choose at least two results"}, 400
    found = []
    async with Session() as db:
        for key in keys:
            item = await load(db, key, user)
            if isinstance(item, tuple):
                return item
            found.append(item)
    try:
        if _overlap:
            return await asyncio.to_thread(overlap, found, start, day)
        aligned = await asyncio.to_thread(align, found, start)
    except (OSError, json.JSONDecodeError):
        return {"detail": "Result files unavailable. Check storage or run again."}, 503
    return aligned or ({"detail": "No common trading days"}, 409)


async def result_rows(item, kind, user=None):
    """One read per download, with exactly the same ACL and published cutoff as compare."""
    async with Session() as db:
        found = await load(db, item, user)
        if isinstance(found, tuple):
            return found
    try:
        rows = await asyncio.to_thread(found["document"], kind)
        groups = rows.values() if kind == "positions" else (rows,)
        symbols = {i["symbol"] for group in groups for i in group}
        names = resolve(found["snapshot"].get("market"), symbols)
        return {"rows": rows, "names": names}
    except (KeyError, OSError, json.JSONDecodeError):
        return {"detail": "Result files unavailable. Check storage or run again."}, 503


def overlap(found, start, day):
    # Only prepare the sparse weight maps after all result permissions have passed.
    days = sorted(
        set.intersection(*({p["date"] for p in f["document"]("curve")} for f in found))
    )
    if start:
        days = days[range_offset(days, start) :]
    if not days or (day and day not in days):
        return missing
    day = day or days[-1]
    books = []
    for f in found:
        try:
            rows = f["document"]("positions")
            book = {}
            for d in days:
                weights = {x["symbol"]: x["weight"] for x in rows[d] if x["weight"] > 0}
                book[d] = (weights, sum(weights.values()))
            books.append(book)
        except (KeyError, TypeError, OSError, json.JSONDecodeError):
            books.append(None)

    pairs = []
    for a, b in combinations(range(len(books)), 2):
        item = {
            "a": a,
            "b": b,
            "score": None,
            "average": None,
            "common": [],
            "count": 0,
        }
        pairs.append(item)
        if books[a] is None or books[b] is None:
            continue
        scores = []
        for d in days:
            left, x = books[a][d]
            right, y = books[b][d]
            if not min(x, y):
                continue
            common = left.keys() & right.keys()
            score = min(1.0, fsum(min(left[k], right[k]) for k in common) / min(x, y))
            scores.append(score)
            if day == d:
                item.update(score=score, common=sorted(common))
        if scores:
            item.update(count=len(scores), average=fsum(scores) / len(scores))
    names, shared = {}, {symbol for pair in pairs for symbol in pair["common"]}
    for f in found if shared else ():
        try:
            names |= f["document"]("snapshot").get("names") or {}
        except (KeyError, OSError, json.JSONDecodeError):
            pass  # The codes are enough
        names = resolve(f.get("snapshot", {}).get("market"), shared, names)
    return {
        "day": day,
        "pairs": pairs,
        "names": {symbol: names[symbol] for symbol in shared if symbol in names},
        "unavailable": [i for i, book in enumerate(books) if book is None],
    }


async def compare_positions(items, start=None, day=None, user=None):
    return await compare(items, start, user, day, _overlap=True)
