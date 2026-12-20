"""Point-in-time constituents and range-scoped, per-instrument daily bars."""

import csv
import hashlib
import io
import json
import os
import re
from bisect import bisect_right
from datetime import date
from pathlib import Path
from uuid import uuid4

from oip.config import ROOT


def symbol(code):
    if not re.fullmatch(r"(sh|sz)\.[0-9]{6}", code):
        raise ValueError(f"Invalid market code: {code}")
    return code


class Constituents:
    """Membership changes take effect on the published day."""

    def __init__(self, periods):
        self.periods = periods
        self.dates = sorted(periods)

    def effective_date(self, day):
        if isinstance(day, int) and day > 99999999:
            import pandas as pd

            day = pd.Timestamp(
                day, unit="ns" if day >= 10**14 else "ms" if day >= 10**11 else "s"
            )
        key = int(str(day)[:10].replace("-", ""))
        index = bisect_right(self.dates, key)
        return self.dates[index - 1] if index else None

    def __getitem__(self, day):
        return self.periods.get(self.effective_date(day), set())

    def as_of(self, day):
        return self[day]


def constituents(root, suffix):
    periods, names = {}, {}
    for file in sorted((root / "index_rebalance_dates" / "CSI300").glob("*" + suffix)):
        with file.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                key = int(date.fromisoformat(row["updateDate"]).strftime("%Y%m%d"))
                code = symbol(row["code"].strip())
                periods.setdefault(key, set()).add(code)
                names[code] = row["code_name"]
    return periods, names


def bars(path, start, end, columns, cache, index=False, depth=0):
    import numpy as np
    import pandas as pd

    stat = path.stat()
    identity = [
        3,
        depth,
        str(path.resolve()),
        stat.st_size,
        stat.st_mtime_ns,
        start,
        end,
        columns,
        index,
    ]
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    cached = cache / (key + ".feather")
    if cached.exists():
        return pd.read_feather(cached), key
    # Inspect dates first. Malformed prices outside the requested window never enter pandas.
    with path.open("rb") as f:
        header = f.readline()
        fields = next(csv.reader([header.decode("utf-8-sig")]))
        pos = fields.index(columns.get("date", "date"))
        low, high = start.encode(), end.encode()
        selected = io.BytesIO()
        selected.write(header)
        from collections import deque

        history = deque(maxlen=depth)
        lines = []
        for n, line in enumerate(f, 2):
            values = line.split(b",", pos + 1)
            if len(values) <= pos:
                continue
            day = values[pos].strip().strip(b'"')
            if day < low:
                if day:
                    history.append((n, line))
            elif day <= high:
                lines.append((n, line))
        rows = [*history, *lines]
        lines = [n for n, _ in rows]
        selected.writelines(line for _, line in rows)
    selected.seek(0)
    frame = pd.read_csv(
        selected, encoding="utf-8-sig", parse_dates=[fields[pos]]
    ).rename(columns={v: k for k, v in columns.items()})
    prices = ["open", "high", "low", "close"]
    for k in prices:
        if k not in frame:
            raise ValueError(f"{path.name}:1 missing {k}")
        frame[k] = pd.to_numeric(frame[k], errors="coerce")
    invalid = (~np.isfinite(frame[prices]) | (frame[prices] <= 0)).any(axis=1)
    invalid |= frame.low > frame[["open", "close"]].min(axis=1)
    invalid |= frame.high < frame[["open", "close"]].max(axis=1)
    if invalid.any():
        raise ValueError(f"{path.name}:{lines[invalid.idxmax()]} invalid OHLC price")
    for field in ("volume", "amount", "turn"):
        frame[field] = pd.to_numeric(frame.get(field), errors="coerce")
    halted = frame.volume.fillna(0).le(0)
    if not index:
        halted |= frame.turn.isna()
    frame.loc[halted, "volume"] = 0
    frame = (
        frame.drop_duplicates("date", keep="last")
        .sort_values("date")
        .reset_index(drop=True)
    )
    temp = cache / (uuid4().hex + ".tmp")
    try:
        frame.to_feather(temp)
        # Another Windows worker may already be reading the identical completed file.
        try:
            temp.replace(cached)
        except PermissionError:
            if not cached.is_file():
                raise
    finally:
        temp.unlink(missing_ok=True)
    return frame, key


def load(pool, start, end, cross, benchmark, depth=0, daily=False):
    if date.fromisoformat(start) > date.fromisoformat(end) or (
        start == end and not daily
    ):
        raise ValueError("Start must precede end")
    root = Path(os.environ["OIP_DATA_DIR"]).resolve()
    cache = Path(os.environ["OIP_CACHE_DIR"]).resolve()
    if cache.is_relative_to(ROOT) or cache.is_relative_to(root):
        raise ValueError("Use a cache outside the repository and source data")
    cache.mkdir(parents=True, exist_ok=True)
    columns = json.loads(os.getenv("OIP_COLUMNS") or "{}")
    synthetic = (root / "SYNTHETIC").exists()
    suffix = ".synthetic.csv" if synthetic else ".csv"
    bench_file = root / "CN_index" / (symbol(benchmark) + suffix)
    if not bench_file.is_file():
        raise ValueError(f"Missing benchmark {bench_file.name}")
    index, market_key = bars(bench_file, start, end, columns, cache, True, depth)
    active = index[index.date >= start] if len(index) else index
    if len(active) < (1 if daily else 2):
        raise ValueError("Need at least two benchmark days in range")
    days = active.date.dt.strftime("%Y-%m-%d").tolist()
    base = dict(zip(days, (active.close / active.close.iloc[0]).tolist()))
    periods, names = constituents(root, suffix) if cross or pool else ({}, {})
    names.setdefault("sh.000300", "沪深300")
    if cross and not periods:
        raise ValueError("No constituent lists found")
    requested = (
        set(pool)
        if pool
        else (set().union(*periods.values()) if cross else {benchmark})
    )
    frames = {}
    missing = []
    empty = []
    hashes = [market_key]
    for code in sorted(requested):
        path = root / "CN" / (symbol(code) + suffix)
        if not cross and code == benchmark:
            frame = index.copy()
        elif not path.is_file():
            missing.append(code)
            continue
        else:
            frame, key = bars(path, start, end, columns, cache, depth=depth)
            hashes.append(key)
            if frame.empty:
                empty.append(code)
                continue
            frame = frame.loc[frame.date.isin(index.date)].copy()
        if frame.empty:
            empty.append(code)
            continue
        alias = code if cross else "target_symbol"
        frame["symbol"] = alias
        frames[alias] = frame
    if not frames:
        raise ValueError("No instrument data in requested period")
    context = {}
    if cross:
        # Match the reference's stable construction order for tied ranks.
        available = set(frames)
        membership = {}
        for day, codes in periods.items():
            ordered = set(sorted(codes))  # noqa: C414 - tie order depends on insertion order
            membership[day] = set(set(ordered) & available)
        context = {
            "all_symbols": sorted(frames),
            "date2symbols": Constituents(membership),
        }
        hashes.append(
            json.dumps({d: sorted(v) for d, v in membership.items()}, sort_keys=True)
        )
    snap = {
        "benchmark": benchmark,
        "start": days[0],
        "end": days[-1],
        "synthetic": synthetic,
        "history_depth": depth,
        "missing_symbols": missing,
        "empty_symbols": empty,
        "file_count": len(requested) - len(missing),
        "names": {s: names.get(s, "") for s in sorted(requested) if s not in missing},
        "market_sha256": market_key,
        "sha256": hashlib.sha256(json.dumps(hashes).encode()).hexdigest(),
    }
    return frames, base, context, snap
