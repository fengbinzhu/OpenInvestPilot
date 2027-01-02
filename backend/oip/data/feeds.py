"""Read only the two cache trees and their published trade calendars."""

import csv
import hashlib
import json
import os
from collections import defaultdict
from datetime import date
from pathlib import Path

from oip.engine.bundle import MARKETS, rules


def root():
    return Path(os.environ["OIP_DATA_DIR"]).resolve()


def synthetic():
    return (root() / "SYNTHETIC").is_file() and os.getenv("OIP_ENV") != "production"


def cache(market):
    if market not in MARKETS:
        raise ValueError("Unknown market")
    return root() / market / "data" / "cache"


def column(path, name):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return [(row[name] or "").strip() for row in csv.DictReader(handle)]


def calendar_path(market):
    return cache(market).parent / "raw/trade_calendar.csv"


def calendar(market):
    return sorted(
        {
            date.fromisoformat(d).isoformat()
            for d in column(calendar_path(market), "date")
        }
    )


def manifest(market):
    return cache(market) / "meta/manifest.json"


def read_feeds(*, allow_missing=False):
    """Hash both markers, including same-day corrections. Never expose source paths."""
    result = {}
    for market in MARKETS:
        try:
            path = manifest(market)
            raw = path.read_bytes()
            day = date.fromisoformat(json.loads(raw)["last_date"]).isoformat()
            seq = path.stat().st_mtime_ns
            identity = hashlib.sha256(
                raw + str(seq).encode() + calendar_path(market).read_bytes()
            )
        except (OSError, KeyError, ValueError, TypeError):
            if allow_missing:
                result[market] = {"last_date": None, "sha256": None}
                continue
            raise ValueError("Market manifest or calendar unavailable") from None
        result[market] = {"last_date": day, "sha256": identity.hexdigest()}
    return result


UNPUBLISHED = "End date includes an unpublished trading day"


def check_end(market, end, markers=None, dates=None):
    """A price file can already contain tomorrow's unfinished row."""
    last = (markers or read_feeds())[market]["last_date"]
    last = min(last, os.getenv("OIP_ASOF") or last)
    if end > last and any(last < day <= end for day in (dates or calendar(market))):
        raise ValueError(UNPUBLISHED)


def stamp(markers):
    return hashlib.sha256(json.dumps(markers, sort_keys=True).encode()).hexdigest()


def aliases(market, groups=None):
    """An ambiguous basename is never resolved by directory traversal order."""
    if groups is None:
        groups = json.loads(manifest(market).read_bytes())["groups"]
    fields = defaultdict(set)
    for group, info in groups.items():
        if group.startswith("1min") or group in {"universe", "index"}:
            continue
        prefix = "wk_" if group.startswith("weekly") else ""
        for field in info["fields"]:
            fields[prefix + field].add(f"{group}/{field}")
    resolved = {k: next(iter(v)) for k, v in fields.items() if len(v) == 1}
    explicit = {
        "net_inflow_amount": "dailyK_adjusted/"
        + ("fund" if market == "AShareETF" else "moneyflow")
        + "/net_inflow_amount",
        **{
            f"auction_{s}": f"dailyK_adjusted/auction/{s}"
            for s in ("open_amount", "close_amount", "open_volume", "close_volume")
        },
    }
    for key, path in explicit.items():
        group, field = path.rsplit("/", 1)
        if field in groups.get(group, {}).get("fields", ()):
            resolved[key] = path
    return resolved


def registry(market):
    if synthetic():
        return {
            "open",
            "high",
            "low",
            "close",
            "volume",
            "amount",
            "VWAP",
            "adj_factor",
        }
    groups = json.loads(manifest(market).read_bytes())["groups"]
    qualified = {
        f"{group}/{key}"
        for group, info in groups.items()
        if not group.startswith("1min")
        for key in info["fields"]
    }
    return set(rules(market)["field_aliases"] or aliases(market, groups)) | qualified


class Adjustments:
    """Look up one symbol on the current date only. Do not touch future rows."""

    def __init__(self, market):
        import numpy as np

        directory = cache(market)
        self.days = {
            d: i for i, d in enumerate(column(directory / "meta/date.csv", "date"))
        }
        self.symbols = {
            s: i for i, s in enumerate(column(directory / "meta/symbol.csv", "symbol"))
        }
        self.matrix = np.load(
            directory / "status/adj_factor.npy", mmap_mode="r", allow_pickle=False
        )

    def __call__(self, day, symbol):
        from math import isfinite

        value = float(self.matrix[self.days[day], self.symbols[symbol]])
        if not isfinite(value) or value <= 0:
            raise ValueError("Invalid adjustment factor")
        return value
