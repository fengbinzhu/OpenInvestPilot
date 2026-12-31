"""Check the daily feed before publishing any portfolio."""

import csv
import hashlib
import json
import math
import os
from datetime import date
from functools import cached_property
from pathlib import Path

from oip.data import Constituents, constituents, feeds, symbol
from oip.engine.bundle import MARKETS

_cached = (None, None)


def current_market():
    """Reuse the parsed calendar until a feed file or setting changes. Read-only."""
    global _cached
    if not feeds.synthetic():
        stamps = (
            str(feeds.root()),
            os.getenv("OIP_ASOF"),
            *(
                (s.st_mtime_ns, s.st_size)
                for name in MARKETS
                for path in (
                    feeds.manifest(name),
                    feeds.calendar_path(name),
                    feeds.cache(name) / "meta/symbol.csv",
                )
                for s in (path.stat(),)
            ),
        )
        if _cached[0] != stamps:
            _cached = stamps, Market()
        return _cached[1]
    root = Path(os.environ["OIP_DATA_DIR"]).resolve()
    suffix = ".synthetic.csv" if (root / "SYNTHETIC").exists() else ".csv"
    code = "sh.000300"
    stamps = [str(root), suffix, code]
    stamps += [os.getenv("OIP_COLUMNS"), os.getenv("OIP_ASOF")]
    folder = root / "index_rebalance_dates" / "CSI300"
    for file in [root / "CN_index" / (code + suffix), *folder.glob("*" + suffix)]:
        stat = file.stat() if file.is_file() else None
        stamps.append((file.name, stat and (stat.st_size, stat.st_mtime_ns)))
    stamp, market = _cached
    if stamp != stamps:
        market = Market()
        _cached = stamps, market
    return market


def publication_status():
    """Preserve the published pointers during an incomplete market update."""
    try:
        return current_market()
    except (OSError, KeyError, ValueError, csv.Error):
        if feeds.synthetic():
            raise
        return Market(publication=True)


class FixtureMarket:
    def __init__(self):
        self.root = Path(os.environ["OIP_DATA_DIR"]).resolve()
        self.synthetic = (self.root / "SYNTHETIC").exists()
        self.suffix = ".synthetic.csv" if self.synthetic else ".csv"
        self.columns = json.loads(os.getenv("OIP_COLUMNS") or "{}")
        self.index = self.root / "CN_index" / ("sh.000300" + self.suffix)
        periods, _ = constituents(self.root, self.suffix)
        self.members = Constituents(periods)
        self.pool = set().union(*periods.values())
        self.pools = {name: self.pool for name in MARKETS}
        self.dates = self.read_dates(self.index)
        self.calendar = sorted(self.dates)
        self.first = min(self.dates, default=None)
        self.last = max(self.dates, default=None)
        self.cap = os.getenv("OIP_ASOF") or None
        if self.cap:
            date.fromisoformat(self.cap)
            self.last = max((d for d in self.dates if d <= self.cap), default=None)

    def stock(self, code):
        return self.root / "CN" / (symbol(code) + self.suffix)

    def read_dates(self, path, low="", high="9999", verify=False):
        if not path.exists():
            return set()
        with path.open(encoding="utf-8-sig", newline="") as f:
            header = next(csv.reader(f), [])
            if not header:
                return set()
            try:
                pos = header.index(self.columns.get("date", "date"))
                if verify:
                    indices = [
                        header.index(self.columns.get(k, k))
                        for k in ("open", "high", "low", "close")
                    ]
            except ValueError:
                return set()
            result = set()
            for line in f:
                values = line.split(",", pos + 1)
                if len(values) > pos:
                    day = values[pos].strip().strip('"')
                    if low <= day <= high:
                        if verify:
                            fields = next(csv.reader([line]))
                            try:
                                opening, high_price, low_price, close = (
                                    float(fields[i]) for i in indices
                                )
                            except (IndexError, ValueError):
                                continue
                            if not (
                                0
                                < low_price
                                <= min(opening, close)
                                <= max(opening, close)
                                <= high_price
                                and all(
                                    math.isfinite(p)
                                    for p in (opening, high_price, low_price, close)
                                )
                            ):
                                continue
                        result.add(day)
            return result

    def inspect(self, low, high, required=()):
        """Stock dates can reveal a gap, but never authorize a non-index session."""
        candidates = {day for day in self.dates if low <= day <= high}
        benchmark = self.read_dates(self.index, low, high, verify=True)
        first = self.members.effective_date(low) or 0
        codes = set(required)
        for key, group in self.members.periods.items():
            if first <= key <= int(high.replace("-", "")):
                codes.update(group)
        present = {}
        for code in sorted(codes):
            days = self.read_dates(self.stock(code), low, high, verify=True)
            candidates.update(days)
            present[code] = days
        failures = {}
        for day in sorted(candidates):
            if day not in benchmark:
                failures[day] = "Missing benchmark session"
                continue
            members = self.members[day]
            if not members:
                failures[day] = "Missing constituent list"
                continue
            missing = [
                s for s in members | set(required) if day not in present.get(s, ())
            ]
            # The synthetic calendar deliberately contains a never-listed identifier.
            if self.synthetic:
                missing = [s for s in missing if s != "sz.000099"]
            if missing:
                failures[day] = f"Missing {len(missing)} constituent rows"
        return sorted(candidates), failures

    def identity(self, extra=()):
        h = hashlib.sha256()
        h.update(json.dumps(self.columns, sort_keys=True).encode())
        paths = [
            self.index,
            *sorted(
                (self.root / "index_rebalance_dates" / "CSI300").glob("*" + self.suffix)
            ),
        ]
        paths.extend(self.stock(s) for s in sorted(self.pool | set(extra)))
        for p in paths:
            h.update(str(p).encode())
            if p.is_file():
                stat = p.stat()
                h.update(f"{stat.st_size}:{stat.st_mtime_ns}".encode())
        return h.hexdigest()


class Market:
    """Common publishing clock. Benchmarks are resolved per strategy, never here."""

    synthetic = False

    def __new__(cls, *, publication=False):
        if feeds.synthetic():
            return FixtureMarket()
        return super().__new__(cls)

    def __init__(self, *, publication=False):
        self.root = feeds.root()
        self.markers = feeds.read_feeds(allow_missing=publication)
        self.calendars = {}
        for name in MARKETS:
            try:
                self.calendars[name] = set(feeds.calendar(name))
            except (OSError, KeyError, ValueError, csv.Error):
                if not publication:
                    raise
                self.calendars[name] = set()
        self.calendar = sorted(set.union(*self.calendars.values()))
        self.cap = os.getenv("OIP_ASOF") or None
        cutoff = min(m["last_date"] or "" for m in self.markers.values())
        if self.cap:
            cutoff = min(cutoff, self.cap)
        self.dates = {
            d for d in set.intersection(*self.calendars.values()) if d <= cutoff
        }
        self.first = min(self.dates, default=None)
        self.last = max(self.dates, default=None)

    @cached_property
    def pools(self):
        return {
            m: {
                s.lower()
                for s in feeds.column(feeds.cache(m) / "meta/symbol.csv", "symbol")
            }
            for m in MARKETS
        }

    @property
    def pool(self):
        return self.pools["AShare"]

    def inspect(self, low, high, required=()):
        days = [d for d in self.calendar if low <= d <= high]
        failures = {
            d: "Waiting for both market feeds" for d in days if d not in self.dates
        }
        return days, failures

    def identity(self, extra=()):
        return feeds.stamp(self.markers)
