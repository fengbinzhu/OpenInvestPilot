"""Public like Explore. Resolve the DB watermark on every request, including 304s."""

import asyncio
from functools import lru_cache

from oip.api.previews import conditional
from oip.charts import INTERVALS, chart_dir
from oip.data.securities import names_stamp
from oip.db import DailyState, Session


async def watermark():
    async with Session() as db:
        state = await db.get(DailyState, 1)
        return state.asof.isoformat() if state and state.asof else None


@lru_cache(maxsize=64)
def series_page(directory, revision, symbol, interval, before, limit, labels):
    from oip.charts import series, store

    data = store.catalog(directory, revision)
    return series.history(directory, data, symbol, interval, before, limit)


def load(directory, asof, *, search=None, bars=None):
    from oip.charts import series, store

    data = store.current(directory, asof)
    if search:
        return series.quote_page(data, *search)
    try:
        return series_page(directory, data["revision"], *bars, names_stamp())
    except (OSError, ValueError):
        # A file could have become unreadable since the catalog was loaded.
        references = store.pointer(directory)
        previous = references.get("previous")
        if not previous or references.get("active") != data["revision"]:
            raise
        fallback = store.catalog(directory, previous)
        if fallback["asof"] > asof:
            raise
        return series_page(directory, previous, *bars, names_stamp())


async def response(user, **params):
    directory = chart_dir()
    asof = await watermark()
    if not directory or not asof:
        return {"detail": "Market charts unavailable"}, 503
    try:
        data = await asyncio.to_thread(load, directory, asof, **params)
    except KeyError:
        return {"detail": "Market charts unavailable"}, 503
    except LookupError:
        return {"detail": "Instrument unavailable"}, 404
    except (OSError, ValueError, TypeError):
        return {"detail": "Market charts unavailable"}, 503
    return conditional(data, user, [data["revision"]])


async def instruments(
    market="AShare", q="", offset=0, limit=40, fallback=False, user=None
):
    return await response(user, search=(market, q, offset, limit, fallback))


async def bars(symbol, interval="1d", limit=480, before=None, user=None):
    from oip.charts.series import cursor

    if interval not in INTERVALS:
        return {"detail": "Unsupported market interval"}, 400
    try:
        cursor(before, interval)
    except ValueError:
        return {"detail": "Invalid market cursor"}, 400
    return await response(user, bars=(symbol.upper(), interval, before, limit))
