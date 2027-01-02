"""Small, immutable result projections. No access decisions are cached."""

import asyncio
import hashlib
import json
from bisect import bisect_right
from collections import OrderedDict
from functools import lru_cache

from connexion import request
from sqlalchemy import select
from starlette.responses import Response

from oip.config import strategy_dir
from oip.db import Close

MAX_POINTS = 120
PERIOD = (
    "start",
    "end",
    "observations",
    "cumulative",
    "annualized",
    "excess",
    "max_drawdown",
    "sharpe",
    "calmar",
    "return_1m",
    "return_3m",
)
COSTS = (
    "annual_turnover",
    "cost_initial",
    "slippage_bps",
    "fees",
    "initial_cash",
    "accounting_version",
    "oos_start",
    "min_oos_observations",
)


def subset(source, fields):
    return {k: source[k] for k in fields if k in source}


def sample(curve, end, boundary):
    """Include both sides of a cut, including cuts over a non-trading day."""
    dates = [p["date"] for p in curve]
    size = bisect_right(dates, end) if end else len(dates)
    if not size:
        return []
    keep = {0, size - 1}
    cut = bisect_right(dates, boundary) if boundary else 0
    if 0 < cut < size:
        keep.update((cut - 1, cut))
    if size <= MAX_POINTS:
        indices = range(size)
    else:
        # Fill the remaining slots uniformly across the entire visible interval.
        slots = MAX_POINTS - len(keep)
        keep.update(round(i * (size - 1) / (slots + 1)) for i in range(1, slots + 1))
        indices = sorted(keep)
    return [subset(curve[i], ("date", "nav", "benchmark")) for i in indices]


@lru_cache(maxsize=256)
def _curve(path, revision, end, boundary):
    # revision disambiguates overwritten paths, including republished closes.
    return sample(json.loads(path.read_bytes()), end, boundary)


def miniature(path, revision, metrics, end=None):
    if not path:
        return []
    try:
        return _curve(strategy_dir() / path, revision, end, metrics.get("oos_start"))
    except (OSError, KeyError, TypeError, ValueError):
        # One missing/corrupt file must not hide the rest of the catalogue.
        return []


def preview(metrics, snapshot, curve):
    compact = subset(metrics, COSTS)
    for field in ("full", "oos"):
        period = metrics.get(field)
        compact[field] = subset(period, PERIOD) if period else None
    return {
        "status": "succeeded",
        "snapshot": subset(snapshot or {}, ("start", "end", "synthetic")),
        "metrics": compact,
        "curve": curve,
    }


def published(row):
    stamp = row.day.isoformat()
    curve = miniature(f"{row.series_ref}/curve.json", row.id, row.metrics, stamp)
    return dict(preview(row.metrics, row.snapshot, curve), asof=stamp)


# The only shared cache contains result data keyed by immutable publication id.
# Never put project metadata, follows, viewer rights or private jobs in it.
_publications = OrderedDict()


async def published_previews(db, pointers):
    root = strategy_dir()
    found, missing = {}, set()
    for key in pointers.values():
        if (root, key) in _publications:
            found[key] = _publications[root, key]
            _publications.move_to_end((root, key))
        else:
            missing.add(key)
    if missing:
        rows = (
            await db.execute(
                select(
                    Close.id, Close.series_ref, Close.day, Close.metrics, Close.snapshot
                ).where(Close.id.in_(missing))
            )
        ).all()
        batch = await asyncio.to_thread(
            lambda: {row.id: published(row) for row in rows}
        )
        for key, item in batch.items():
            if item["curve"]:
                _publications[root, key] = item
                if len(_publications) > 256:
                    _publications.popitem(last=False)
        found.update(batch)
    return {vid: found[key] for vid, key in pointers.items() if key in found}


def conditional(data, viewer, revisions=()):
    """Always called after authentication, authorization and personalization."""
    body = json.dumps(
        data, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()
    epoch = json.dumps([viewer, sorted(revisions)]).encode()
    etag = '"' + hashlib.sha256(epoch + body).hexdigest() + '"'
    headers = {
        "ETag": "W/" + etag,
        "Cache-Control": "private, no-cache",
        "Vary": "Cookie",
    }
    tags = request.headers.get("if-none-match", "").split(",")
    if any(t.strip().removeprefix("W/") in (etag, "*") for t in tags):
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/json", headers=headers)
