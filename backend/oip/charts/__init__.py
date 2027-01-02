"""Published, point-in-time A-share charts. The strategy engine never reads this store."""

import os
from pathlib import Path

DAILY_START = "2016-01-04"
MINUTE_START = "2026-01-01"
# Publication, public listings and strategy markers keep their original cutoff.
START = MINUTE_START
TRENDS = {"intraday": 1, "5d": 5}
MINUTES = {"1m": 1, "5m": 5, "15m": 15, "1h": 60}
INTERVALS = (*MINUTES, "1d", "1w", "1M")
# Reserved for longer sessions. It is intentionally absent from INTERVALS.
RESERVED = {"4h": 240}
SESSIONS = ((570, 690), (780, 900))
MINUTE_ENDS = tuple(t for a, b in SESSIONS for t in range(a + 1, b + 1))
COLS = ("open", "high", "low", "close", "volume")
DAILY_FIELDS = (*COLS, "amount", "turnover", "factor")
SEED_SIZE = 29 + 9 + 3


class ChartError(ValueError):
    """Unavailable, incomplete or inconsistent server data."""


def chart_dir():
    value = os.getenv("OIP_CHART_DIR")
    return Path(value).resolve() if value else None
