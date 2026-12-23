"""Training score of TradeGrad, taken from one continuous backtest split by calendar year."""

import math
from itertools import groupby

from oip.metrics import period

SHORT = (
    60  # Years with fewer sessions join their neighbour, annualizing them says nothing
)
WORST = 0.3
FLOOR = 0.25  # Share of the original strategy's own trade rate
MINIMUM = 0.0125


def windows(curve):
    """Split a curve into yearly parts. Each starts at the last close before it."""
    years = [list(g) for _, g in groupby(curve, key=lambda p: p["date"][:4])]
    merged = []
    for part in years:
        if merged and (len(part) < SHORT or len(merged[-1]) < SHORT):
            merged[-1] = merged[-1] + part
        else:
            merged.append(part)
    return [([merged[i - 1][-1]] if i else []) + part for i, part in enumerate(merged)]


def rate(trades, days):
    """Closed trades per session."""
    return sum(t["side"] == "sell" for t in trades) / max(1, days)


def reward(annualized, drawdown, trade_rate, floor):
    """Both rates are decimals. Trading far less than the original is penalized."""
    gain = 1 / (1 + math.exp(-0.11 * (annualized * 100 - 20)))
    risk = 1 / (1 + math.exp(0.22 * (abs(drawdown) * 100 - 15)))
    gate = min(1.0, trade_rate / floor) if floor else 1.0
    return 100 * math.sqrt(gain * risk) * gate


def evaluate(curve, trades, floor=None):
    """Mean score of the worst 30% of the years, so one lucky year cannot win."""
    if floor is None:
        floor = max(MINIMUM, FLOOR * rate(trades, len(curve)))
    if not trades:
        return {"score": 0.0, "windows": [], "floor": floor, "error": "No trades"}
    parts = []
    for points in windows(curve):
        stats = period(points)
        if not stats:
            continue
        first, last = stats["start"], stats["end"]
        inside = [t for t in trades if first <= t["date"] <= last]
        pace = rate(inside, stats["observations"])
        parts.append(
            {
                "start": first,
                "end": last,
                "annualized": round(stats["annualized"], 4),
                "max_drawdown": round(stats["max_drawdown"], 4),
                "trades_per_day": round(pace, 3),
                "score": round(
                    reward(stats["annualized"], stats["max_drawdown"], pace, floor), 2
                ),
            }
        )
    scores = sorted(p["score"] for p in parts)
    worst = scores[: max(1, math.ceil(len(scores) * WORST))]
    return {
        "score": round(sum(worst) / len(worst), 2) if worst else 0.0,
        "windows": parts,
        "floor": floor,
    }
