"""Read a single instrument. Indicators are independent of which page is requested."""

import math
from datetime import date, datetime
from itertools import groupby

import numpy as np

from oip.data import securities

from . import DAILY_START, MINUTE_ENDS, MINUTE_START, MINUTES, ChartError, store
from .feed import period_key

# After 420 warm-up bars the contribution of the initial EMA26 is below 1e-14.
WARM = 420


def stamp(day, index):
    end = MINUTE_ENDS[index]
    return f"{day}T{end // 60:02}:{end % 60:02}"


def cursor(value, interval):
    if value is None:
        return None
    if interval in MINUTES:
        point = datetime.strptime(value, "%Y-%m-%dT%H:%M")
        day = point.date().isoformat()
        n = MINUTE_ENDS.index(point.hour * 60 + point.minute)
        if stamp(day, n) != value or (n + 1) % MINUTES[interval]:
            raise ValueError("Invalid intraday cursor")
    elif date.fromisoformat(value).isoformat() != value:
        raise ValueError("Invalid daily cursor")
    if value[:10] < (MINUTE_START if interval in MINUTES else DAILY_START):
        raise ValueError("Invalid history range")
    return value


def public_quote(asof, q, names):
    last = q["last"]
    prior = q["prior"]
    return {
        "symbol": q["symbol"],
        "name": securities.label(names, q["symbol"], q["name"]),
        "day": q["day"],
        "status": "delisted"
        if q["delisted"]
        else "trading"
        if q["day"] == asof
        else "suspended",
        "price": round(last / q["factor"], 6) if last and q["day"] else None,
        "change": round((last / prior - 1) * 100, 5)
        if last and prior and q["day"]
        else None,
    }


def find_market(data, symbol):
    for market, venue in data["markets"].items():
        if symbol in venue["quotes_by_symbol"]:
            return market, venue
    raise LookupError


def quote_page(
    data,
    market,
    q,
    offset,
    limit,
    fallback=False,
    industry=None,
    group_id=None,
    *,
    overview=None,
):
    venue = data["markets"][market]
    # Labels can change without a price publication. Keep the immutable
    # price catalogue and use current labels for both matches and output.
    names = securities.lookup(market)
    key = securities.search_key(q)
    rows = venue["quotes"]
    if group_id is not None:
        details = overview["quotes"] if overview else {}
        rows = [
            item
            for item in rows
            if details.get(item["symbol"], {}).get("group") == group_id
        ]
    if industry is not None:
        details = overview["quotes"] if overview else {}
        rows = [
            item
            for item in rows
            if details.get(item["symbol"], {}).get("industry", {}).get("id") == industry
        ]
    if key:
        rows = [
            item
            for item in rows
            if key in item["symbol"].casefold()
            or key
            in securities.search_key(
                securities.label(names, item["symbol"], item["name"])
            )
        ]
        if (
            fallback
            and group_id is None
            and industry is None
            and not rows
            and not offset
        ):
            other = "AShareETF" if market == "AShare" else "AShare"
            alternate = quote_page(data, other, q, 0, limit)
            if alternate["total"]:
                return alternate
    return {
        "asof": data["asof"],
        "revision": data["revision"],
        "market": market,
        "total": len(rows),
        "items": [
            public_quote(data["asof"], item, names)
            for item in rows[offset : offset + limit]
        ],
    }


def daily_bars(directory, venue, pos, frequency, asof, *, archive=False):
    rows = []
    for part in venue["archive" if archive else "parts"]:
        matrix = store.read_days(directory, part, pos)
        for day, (op, hi, lo, cl, vol, _, turn, factor) in zip(
            part["days"], matrix.tolist(), strict=True
        ):
            if math.isfinite(cl):
                rows.append(
                    (
                        day,
                        op,
                        hi,
                        lo,
                        cl,
                        round(vol * factor),
                        turn if math.isfinite(turn) else None,
                        False,
                    )
                )
    if frequency == "1d":
        return rows
    result = []
    following = venue.get("next_day")
    current = period_key(asof, frequency)
    live = not following or period_key(following, frequency) == current
    for key, group in groupby(rows, lambda r: period_key(r[0], frequency)):
        days = list(group)
        turns = [r[6] for r in days]
        result.append(
            (
                days[-1][0],
                days[0][1],
                max(r[2] for r in days),
                min(r[3] for r in days),
                days[-1][4],
                sum(r[5] for r in days),
                sum(turns) if None not in turns else None,
                live and key == current,
            )
        )
    return result


def intraday(day, bars, daily, span):
    """Indices are session-relative right edges. Each session is exactly 120 minutes."""
    turnover = daily[6]
    factor = daily[7]
    if not math.isfinite(daily[3]):
        return []
    # A zero volume can be accompanied by an exchange-supplied quote. Neither
    # the price nor the minute exists when the source row itself is missing.
    valid = np.isfinite(bars[3])
    raw_volume = np.where(valid, np.rint(bars[4].astype(float) * factor), 0.0)
    scale = (
        turnover / (daily[4] * factor)
        if math.isfinite(turnover) and daily[4] > 0
        else None
    )
    output = []
    for session in (0, 120):
        for i in range(session, session + 120, span):
            j = i + span
            if span == 1:
                if not valid[i]:
                    continue
                op, hi, lo, cl = bars[:4, i]
                volume = int(raw_volume[i])
                partial = False
            else:
                ix = np.flatnonzero(valid[i:j]) + i
                if not len(ix):
                    continue
                op = bars[0, ix[0]]
                hi = bars[1, ix].max()
                lo = bars[2, ix].min()
                cl = bars[3, ix[-1]]
                volume = int(raw_volume[i:j].sum())
                partial = len(ix) != span
            output.append(
                (
                    stamp(day, j - 1),
                    float(op),
                    float(hi),
                    float(lo),
                    float(cl),
                    volume,
                    float(volume * scale) if scale is not None else None,
                    partial,
                )
            )
    return output


def minute_bars(directory, venue, pos, span, before, limit):
    rows = []
    for idx in range(len(venue["parts"]) - 1, -1, -1):
        part = venue["parts"][idx]
        if before and part["days"][0] > before[:10]:
            continue
        values = store.read_minutes(directory, part, pos)
        if values is None:
            continue
        prices = store.read_days(directory, part, pos)
        for i in reversed(range(len(part["days"]))):
            day = part["days"][i]
            if before and day > before[:10]:
                continue
            bars = intraday(day, values[i], prices[i], span)
            if before:
                bars = [b for b in bars if b[0] < before]
            rows.extend(reversed(bars))
            if len(rows) >= limit + WARM:
                return rows[::-1], False
    return rows[::-1], True


def averages(values, carry, windows):
    """Apply trailing sums at inception, before the first complete visible window."""
    out = {}
    cumulative = np.empty(len(values) + 1)
    cumulative[0] = 0.0
    np.cumsum(values, out=cumulative[1:])
    for k in windows:
        sums = cumulative[1:].copy()
        sums[k:] -= cumulative[1:-k]
        n = min(k - 1, len(sums))
        sums[:n] += carry[k - 2 :: -1][:n]
        out[k] = sums / k
    return out


def indicators(rows, seed, factor, limit):
    if not rows:
        return []
    mas = averages([r[4] for r in rows], seed[:29], (5, 10, 20, 30))
    vmas = averages([r[5] for r in rows], seed[29:38], (5, 10))
    fast, slow, dea = map(float, seed[-3:])
    prev = float(seed[0])
    output = []
    for i, (t, op, hi, lo, cl, vol, turn, partial) in enumerate(rows):
        if not math.isfinite(fast):
            fast = slow = cl
            dea = 0.0
        fast += (cl - fast) * (2 / 13)
        slow += (cl - slow) * (2 / 27)
        diff = fast - slow
        dea += (diff - dea) * 0.2
        if i >= len(rows) - limit:
            bar = {
                "time": t,
                "open": round(op / factor, 6),
                "previous": round(prev / factor, 6) if prev > 0 else None,
                "high": round(hi / factor, 6),
                "low": round(lo / factor, 6),
                "close": round(cl / factor, 6),
                "change": round((cl / prev - 1) * 100, 5) if prev > 0 else None,
                "volume": vol,
                "diff": round(diff / factor, 8),
                "dea": round(dea / factor, 8),
                "macd": round(2 * (diff - dea) / factor, 8),
            }
            if turn is not None:
                bar["turnover"] = round(turn, 6)
            if partial:
                bar["partial"] = True
            for key, values in mas.items():
                if math.isfinite(values[i]):
                    bar[f"ma{key}"] = round(float(values[i]) / factor, 6)
            for key, values in vmas.items():
                if math.isfinite(values[i]):
                    bar[f"vma{key}"] = round(float(values[i]), 3)
            output.append(bar)
        prev = cl
    return output


def history(directory, data, symbol, interval, before, limit):
    market, venue = find_market(data, symbol)
    quote = venue["quotes_by_symbol"][symbol]
    pos = venue["positions"][symbol]
    state = store.read_seed(directory, venue, pos, interval).copy()
    more = False
    if interval in MINUTES:
        rows, at_start = minute_bars(
            directory, venue, pos, MINUTES[interval], before, limit
        )
        if not at_start:
            state[:] = np.nan
        floor = MINUTE_START
    else:
        # Calculate the recent segment using its saved checkpoint. The
        # first week of trading in 2026 starts on Monday 5 January, so no
        # weekly or monthly candle straddles this boundary.
        floor = DAILY_START
        rows = []
        if not before or before > MINUTE_START:
            rows = daily_bars(directory, venue, pos, interval, data["asof"])
            if before:
                rows = [r for r in rows if r[0] < before]
        if venue.get("archive") and math.isfinite(state[0]):
            if rows:
                more = True
            else:
                rows = daily_bars(
                    directory, venue, pos, interval, data["asof"], archive=True
                )
                if before:
                    rows = [r for r in rows if r[0] < before]
                state[:] = np.nan
    candles = indicators(rows, state, quote["factor"], limit)
    if more and interval in ("1w", "1M") and len(candles) < limit:
        # Fill a long-period page across the checkpoint in one response.
        # Keep the exact same EMA/MA history on each side as on separate
        # pages, including when the caller asks for just one extra candle.
        older = daily_bars(directory, venue, pos, interval, data["asof"], archive=True)
        missing = limit - len(candles)
        candles = (
            indicators(older, np.full_like(state, np.nan), quote["factor"], missing)
            + candles
        )
        more = len(older) > missing
    if candles and (
        candles[0]["time"][:10] < floor or candles[-1]["time"][:10] > data["asof"]
    ):
        raise ChartError("Chart publication out of range")
    return {
        "market": market,
        "interval": interval,
        "asof": data["asof"],
        "revision": data["revision"],
        "quote": public_quote(data["asof"], quote, securities.lookup(market)),
        "bars": candles,
        "before": candles[0]["time"] if more or len(rows) > limit else None,
    }
