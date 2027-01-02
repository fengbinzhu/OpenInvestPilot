"""Public like Explore. Resolve the DB watermark on every request, including 304s."""

import asyncio
from functools import lru_cache

from oip.api.previews import conditional
from oip.charts import INTERVALS, TRENDS, chart_dir
from oip.data.securities import lookup, names_stamp
from oip.db import DailyState, Session


async def watermark():
    async with Session() as db:
        state = await db.get(DailyState, 1)
        return state.asof.isoformat() if state and state.asof else None


@lru_cache(maxsize=64)
def series_page(
    directory, revision, symbol, interval, before, limit, labels, projection
):
    from oip.charts import projections, series, store, timeline

    data = store.catalog(directory, revision)
    doc = (
        projections.document(directory / "overview", projection) if projection else None
    )
    if interval in TRENDS:
        market, venue = series.find_market(data, symbol)
        result = {
            "market": market,
            "interval": interval,
            "revision": revision,
            "asof": data["asof"],
            "quote": series.public_quote(
                data["asof"], venue["quotes_by_symbol"][symbol], lookup(market)
            ),
            "sessions": timeline.sessions(
                directory, data, doc, market, symbol, interval
            ),
            "before": None,
        }
    else:
        result = series.history(directory, data, symbol, interval, before, limit)
    if doc:
        result["stats"] = doc["quotes"].get(symbol, {})
    return result


def load(directory, asof, *, search=None, bars=None):
    from oip.charts import projections, series, store

    data = store.current(directory, asof)
    projection, doc = projections.find(directory / "overview", data)
    if search:
        return series.quote_page(data, *search, overview=doc)
    try:
        return series_page(
            directory, data["revision"], *bars, names_stamp(), projection
        )
    except (OSError, ValueError):
        references = store.pointer(directory)
        previous = references.get("previous")
        if not previous or references.get("active") != data["revision"]:
            raise
        fallback = store.catalog(directory, previous)
        if fallback["asof"] > asof:
            raise
        projection, _ = projections.find(directory / "overview", fallback)
        return series_page(directory, previous, *bars, names_stamp(), projection)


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
    market="AShare",
    q="",
    offset=0,
    limit=40,
    fallback=False,
    industry=None,
    group_id=None,
    user=None,
):
    if industry is not None and group_id is not None:
        return {"detail": "Choose one group"}, 400
    if industry is not None and market != "AShare":
        return {"detail": "Industry filter requires A-shares"}, 400
    return await response(
        user, search=(market, q, offset, limit, fallback, industry, group_id)
    )


async def bars(symbol, interval="1d", limit=480, before=None, user=None):
    from oip.charts.series import cursor

    if interval in TRENDS:
        if before is not None:
            return {"detail": "Intraday views do not paginate"}, 400
        return await response(
            user, bars=(symbol.upper(), interval, None, TRENDS[interval])
        )
    if interval not in INTERVALS:
        return {"detail": "Unsupported market interval"}, 400
    try:
        cursor(before, interval)
    except ValueError:
        return {"detail": "Invalid market cursor"}, 400
    return await response(user, bars=(symbol.upper(), interval, before, limit))


async def related(symbol, user=None):
    from oip.charts import related as index

    directory = chart_dir()
    asof = await watermark()
    if not directory or not asof:
        return {"detail": "Related strategies unavailable"}, 503
    try:
        data, revisions = await index.page(directory, asof, symbol.upper())
    except (KeyError, ValueError, TypeError, OSError):
        return {"detail": "Related strategies unavailable"}, 503
    except LookupError:
        return {"detail": "Instrument unavailable"}, 404
    return conditional(data, user, revisions)


async def overview(market="AShare", user=None):
    from oip.charts import breadth, related

    directory = chart_dir()
    asof = await watermark()
    if directory and asof:
        try:
            snapshot = await asyncio.to_thread(breadth.current, directory, asof)
            public = await related.released(asof)
            data = await asyncio.to_thread(breadth.page, snapshot, market, public)
            # The body is the complete visible state. No digest of hidden rows.
            return conditional(data, user)
        except (KeyError, OSError, TypeError, ValueError):
            pass
    return {"detail": "Market overview unavailable"}, 503
