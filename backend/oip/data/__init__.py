"""Daily bars. The benchmark file is the trading calendar for this batch."""

import csv
import hashlib
import io
import json
import math
import os
import re
from datetime import date
from pathlib import Path

from oip import config  # noqa: F401


def trading_day(value):
    day = date.fromisoformat(value)
    if day.isoformat() != value or day.weekday() >= 5:
        raise ValueError(f"Invalid trading day: {value}")
    return value


def symbol(value):
    if not re.fullmatch(r"[036]\d{5}", value, re.ASCII):
        raise ValueError(f"Invalid A-share code: {value}")
    return value


def number(value, *, allow_zero=False):
    n = float(value)
    if not math.isfinite(n) or n < 0 or (not allow_zero and n == 0):
        raise ValueError(f"Invalid price or volume: {value}")
    return n


def load(pool, start, end, cross, benchmark):
    root = Path(os.environ["OIP_DATA_DIR"])
    columns = json.loads(os.getenv("OIP_COLUMNS") or "{}")
    synthetic = (root / "SYNTHETIC").is_file()
    suffix = ".synthetic.csv" if synthetic else ".csv"
    digest = hashlib.sha256(json.dumps(columns, sort_keys=True).encode())

    market_digest = digest.copy()

    def rows(name, fields):
        path = root / (name + suffix)
        if not path.is_file():
            raise ValueError(f"Missing data: {path.name}")
        data = path.read_bytes()
        digest.update(path.name.encode())
        digest.update(data)
        if name != "hs300":
            market_digest.update(path.name.encode())
            market_digest.update(data)
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
        for i, row in enumerate(reader, 2):
            item = {}
            for key in fields.split():
                value = row.get(columns.get(key, key))
                if not value or not value.strip():
                    raise ValueError(f"{path.name}:{i} missing {key}")
                item[key] = value.strip()
            yield item

    prices = {}
    for row in rows(benchmark, "date close"):
        day = trading_day(row["date"])
        if day in prices:
            raise ValueError(f"Duplicate benchmark day {day}")
        prices[day] = number(row["close"])
    days = sorted(d for d in prices if start <= d <= end)
    if len(days) < 2:
        raise ValueError("Need at least two benchmark days in range")
    changes = set()
    if cross:
        for row in rows("hs300", "date"):
            day = trading_day(row["date"])
            if day in changes or day not in prices:
                raise ValueError(f"Duplicate or unknown rebalance day {day}")
            changes.add(day)

    bars = []
    for day in days:
        seen = set()
        for row in rows(day, "date symbol open high low close volume"):
            code = symbol(row["symbol"])
            if code in seen or row["date"] != day:
                raise ValueError(f"Duplicate or mismatched bar {day} {code}")
            seen.add(code)
            o, h, l, c = (number(row[k]) for k in ("open", "high", "low", "close"))
            volume = number(row["volume"], allow_zero=True)
            if l > min(o, c) or h < max(o, c):
                raise ValueError(f"Inconsistent OHLC {day} {code}")
            if code in pool:
                bars.append(
                    {
                        "date": day,
                        "symbol": code,
                        "open": o,
                        "high": h,
                        "low": l,
                        "close": c,
                        "volume": volume,
                    }
                )
        if missing := set(pool) - seen:
            raise ValueError(f"Missing bars {day}: {sorted(missing)}")
    snapshot = {
        "sha256": digest.hexdigest(),
        "market_sha256": market_digest.hexdigest(),
        "benchmark": benchmark,
        "synthetic": synthetic,
        "start": days[0],
        "end": days[-1],
    }
    return bars, {d: prices[d] / prices[days[0]] for d in days}, changes, snapshot
