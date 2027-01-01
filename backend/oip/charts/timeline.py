"""One and five trading sessions, with a real gap for each missing exchange minute."""

import math

import numpy as np

from . import TRENDS, ChartError, overview, store


def points(bars, amounts, factor, basis):
    """The same adjustment must apply to both price lines, including on ex-dates."""
    total = 0.0
    shares = 0
    valid_amount = True
    result = []
    for close, volume, amount in zip(bars[3], bars[4], amounts, strict=True):
        if not math.isfinite(close):
            result.append(None)
            continue
        qty = round(float(volume) * factor)
        if qty:
            if math.isfinite(amount):
                total += float(amount)
            else:
                valid_amount = False
            shares += qty
        # Price = raw amount / actual shares on that date. Restate this price
        # on the last published basis so a split doesn't detach the two lines.
        avg = total / shares * factor / basis if shares and valid_amount else None
        result.append(
            [
                round(float(close) / basis, 6),
                round(avg, 6) if avg is not None else None,
                qty,
            ]
        )
    return result


def sessions(directory, data, doc, market, symbol, interval):
    if not doc:
        raise ChartError("Intraday projection not ready")
    venue = data["markets"][market]
    pos = venue["positions"][symbol]
    basis = venue["quotes_by_symbol"][symbol]["factor"]
    amounts = doc["amounts"][market]
    start = list(amounts)[-TRENDS[interval] :][0]
    prior = float(store.read_seed(directory, venue, pos, "1d")[0])
    result = []
    for part in venue["parts"]:
        matrix = store.read_days(directory, part, pos)
        minute = None
        if part["days"][-1] >= start:
            minute = store.read_minutes(directory, part, pos)
        for i, day in enumerate(part["days"]):
            close = matrix[i, 3]
            if day >= start:
                values = [None] * 240
                if minute is not None and math.isfinite(close):
                    path = store.resource(directory / "overview", amounts[day])
                    with path.open("rb", buffering=0) as stream:
                        raw = store.read_exact(
                            stream, pos * overview.WIDTH, overview.WIDTH
                        )
                    values = points(
                        minute[i], np.frombuffer(raw, dtype="<f4"), matrix[i, 7], basis
                    )
                result.append(
                    {
                        "date": day,
                        "previous": round(prior / basis, 6) if prior > 0 else None,
                        "points": values,
                    }
                )
            if math.isfinite(close):
                prior = close
    return result
