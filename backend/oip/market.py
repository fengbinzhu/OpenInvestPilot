"""Check the daily feed before publishing any portfolio."""

import csv
import hashlib
import json
import math
import os
from datetime import date
from pathlib import Path

from oip.config import benchmark_code
from oip.data import Constituents, constituents, symbol

_cached = (None, None)


def current_market():
    """Reuse the parsed calendar until a feed file or setting changes. Read-only."""
    global _cached
    root = Path(os.environ["OIP_DATA_DIR"]).resolve()
    suffix = ".synthetic.csv" if (root / "SYNTHETIC").exists() else ".csv"
    code = symbol(benchmark_code())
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


class Market:
    def __init__(self):
        self.root = Path(os.environ["OIP_DATA_DIR"]).resolve()
        self.synthetic = (self.root / "SYNTHETIC").exists()
        self.suffix = ".synthetic.csv" if self.synthetic else ".csv"
        self.columns = json.loads(os.getenv("OIP_COLUMNS") or "{}")
        self.index = self.root / "CN_index" / (symbol(benchmark_code()) + self.suffix)
        periods, _ = constituents(self.root, self.suffix)
        self.members = Constituents(periods)
        self.pool = set().union(*periods.values())
        self.dates = self.read_dates(self.index)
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
