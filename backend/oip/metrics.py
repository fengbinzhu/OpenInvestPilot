"""Daily close-to-close statistics; all rates are decimals, not percentages."""

from bisect import bisect_right
from calendar import monthrange
from datetime import date
from itertools import pairwise
from math import isclose, sqrt
from statistics import mean, stdev

from oip.data.securities import named_items

YEAR = 252
MIN_OOS = 60


def classify(item):
    import os

    delta = item["weight_change"]
    if not delta:
        return "hold"
    if not item["current_weight"]:
        return "entry"
    if abs(item["target_weight"]) < 1e-10:
        return "exit"
    return (
        "minor"
        if abs(delta) < float(os.getenv("OIP_SIGNAL_THRESHOLD", "0.01"))
        else "major"
    )


def present(signal, market=None):
    items = named_items(signal["items"], market)
    return dict(signal, items=[dict(item, level=classify(item)) for item in items])


def trailing(points, months):
    end = date.fromisoformat(points[-1]["date"])
    year, month = divmod(end.year * 12 + end.month - 1 - months, 12)
    cutoff = date(
        year, month + 1, min(end.day, monthrange(year, month + 1)[1])
    ).isoformat()
    for p in reversed(points):
        if p["date"] <= cutoff:
            return points[-1]["nav"] / p["nav"] - 1
    return None


def range_offset(days, start):
    return max(0, bisect_right(days, start) - 1)


def range_metrics(curve, start):
    offset = range_offset([point["date"] for point in curve], start)
    return {"range": period(curve[offset:])}


def period(points):
    """First point is the opening valuation. Do not carry a pre-period peak."""
    if points and "opening_nav" in points[0]:
        points = [
            {
                "date": points[0]["date"],
                "nav": points[0]["opening_nav"],
                "benchmark": 1.0,
            },
            *points,
        ]
    if len(points) < 2:
        return None
    first, last = points[0], points[-1]
    peak = first["nav"]
    drawdown = 0.0
    series, market = [], []
    for prev, cur in pairwise(points):
        peak = max(peak, cur["nav"])
        drawdown = min(drawdown, cur["nav"] / peak - 1)
        series.append(cur["nav"] / prev["nav"] - 1)
        market.append(cur["benchmark"] / prev["benchmark"] - 1)
    n = len(series)
    ratio = last["nav"] / first["nav"]
    annual = ratio ** (YEAR / n) - 1
    avg, base = mean(series), mean(market)
    std = stdev(series) if n >= 2 else None
    if std is not None and isclose(std, 0, abs_tol=1e-14):
        std = 0.0
    x2 = sum((x - base) ** 2 for x in market)
    y2 = sum((y - avg) ** 2 for y in series)
    xy = sum((x - base) * (y - avg) for x, y in zip(market, series))
    beta = xy / x2 if x2 > 1e-28 else None
    return {
        "start": first["date"],
        "end": last["date"],
        "observations": n,
        "cumulative": ratio - 1,
        "benchmark_return": last["benchmark"] / first["benchmark"] - 1,
        "annualized": annual,
        "excess": ratio - last["benchmark"] / first["benchmark"],
        "max_drawdown": drawdown,
        "sharpe": avg * sqrt(YEAR) / std if std else None,
        "volatility": std * sqrt(YEAR) if std is not None else None,
        "calmar": annual / abs(drawdown) if drawdown else None,
        "return_1m": trailing(points, 1),
        "return_3m": trailing(points, 3),
        "return_1y": trailing(points, 12),
        "beta": beta,
        "alpha": (avg - beta * base) * YEAR if beta is not None else None,
        "r_squared": min(1.0, xy**2 / (x2 * y2)) if beta is not None and std else None,
    }


def out_of_sample(curve, cutoff):
    """Use the closing valuation on or before the cutoff as the denominator."""
    if not cutoff:
        return None
    index = bisect_right([p["date"] for p in curve], cutoff)
    if not index:
        return period(curve)
    # Even if the base is the first trading day, exclude its opening return.
    base = {k: v for k, v in curve[index - 1].items() if k != "opening_nav"}
    return period([base, *curve[index:]])


def summarize(curve, trades, cash, fees, slippage_bps, oos_start):
    full = period(curve)
    if len(curve) == 1 and "opening_nav" not in curve[0]:
        full = {
            "start": curve[0]["date"],
            "end": curve[0]["date"],
            "observations": 0,
            "cumulative": 0.0,
            "excess": 0.0,
            "max_drawdown": 0.0,
            "sharpe": None,
        }
    average = mean(p["nav"] for p in curve) * cash
    cost = sum(t["fee"] + t["slippage"] for t in trades)
    volume = sum(abs(t.get("quantity", 0) * t.get("price", 0)) for t in trades)
    scale = YEAR / len(curve)
    return {
        "accounting_version": "aqtrader-v1",
        "annual_turnover": volume * scale / (2 * average),
        "annual_trades": len(trades) * scale,
        "total_cost": cost,
        "cost_initial": cost / cash,
        "cost_average": cost / average,
        "nav": curve[-1]["nav"],
        "initial_cash": cash,
        "fees": fees,
        "trades": len(trades),
        "final_value": cash * curve[-1]["nav"],
        "total_fees": sum(t["fee"] for t in trades),
        "total_slippage": sum(t["slippage"] for t in trades),
        "slippage_bps": slippage_bps,
        "oos_start": oos_start,
        "min_oos_observations": MIN_OOS,
        "full": full,
        "oos": out_of_sample(curve, oos_start),
        **{k: full[k] for k in ("cumulative", "excess", "max_drawdown", "sharpe")},
    }
