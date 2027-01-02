"""Compare paged chart candles to raw daily CSVs, independent of the block builder.

Supply --raw-root, --charts and an optional --previous (a read-only v1 store).
Only instrument selection uses the cache's trading mask. The reference calculation
uses the adjusted daily CSV, corporate action files and raw daily turnover inputs.
"""

import argparse
import csv
import json
import math
from datetime import date
from itertools import groupby
from pathlib import Path

import numpy as np
from oip.charts import series, store


def records(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def select_sample(folder, venue, days):
    cache = folder / "cache"
    raw = folder / "raw"
    codes = [r["symbol"] for r in records(cache / "meta/symbol.csv")]
    active = np.load(cache / "status/is_tradable.npy", mmap_mode="r")[
        : len(days), : len(codes)
    ]
    early = []
    gaps = []
    actions = []
    later = []
    for j, symbol in enumerate(codes):
        if symbol not in venue["quotes_by_symbol"]:
            continue
        valid = np.flatnonzero(active[:, j])
        if len(valid) < 50:
            continue
        if valid[0] == 0:
            early.append(symbol)
        elif "2017" <= days[valid[0]][:4] <= "2025":
            later.append(symbol)
        gaps.append((int(np.diff(valid).max()) - 1, symbol))
        actions.append(
            (
                sum(
                    r["date"] <= days[-1]
                    for r in records(raw / "adjust_factor" / (symbol + ".csv"))
                )
                - 1,
                symbol,
            )
        )
    chosen = {}
    for label, candidates in [
        ("halt", [s for _, s in sorted(gaps, reverse=True)]),
        ("actions", [s for _, s in sorted(actions, reverse=True)]),
        ("start", early),
        ("later", later),
    ]:
        remaining = [s for s in candidates if s not in chosen]
        for s in remaining[
            :: max(1, len(remaining) // 9) if label in ("start", "later") else 1
        ][:9]:
            chosen[s] = label
    assert len(chosen) >= 30
    print(
        "samples",
        json.dumps(chosen),
        "max_gap",
        max(gaps),
        "max_actions",
        max(actions),
        flush=True,
    )
    return chosen


def read_rows(path, codes):
    with path.open("rb") as stream:
        header = next(stream).decode("utf-8-sig").strip().split(",")
        assert header[0] == "symbol"
        for line in stream:
            if line.split(b",", 1)[0] in codes:
                yield dict(zip(header, line.decode().strip().split(","), strict=True))


def reference(folder, market, chosen, days):
    etf = market == "AShareETF"
    raw = folder / "raw"
    basic = {
        r["symbol"]: r
        for r in records(raw / ("etf_basic.csv" if etf else "stock_basic.csv"))
    }
    quotes = {s: [] for s in chosen}
    factors = {
        s: [
            (r["date"], float(r["adj_factor"]))
            for r in records(raw / "adjust_factor" / (s + ".csv"))
            if r["date"] <= days[-1]
        ]
        for s in chosen
    }
    codes = {s.encode() for s in chosen}
    for day in days:
        plain = {
            r["symbol"]: r for r in read_rows(raw / "dailyK" / (day + ".csv"), codes)
        }
        for r in read_rows(raw / "dailyK_adjusted" / (day + ".csv"), codes):
            s = r["symbol"]
            info = basic[s]
            if day < info["list_date"] or (
                info["delist_date"] and day > info["delist_date"]
            ):
                continue
            a = plain[s]
            if not a["volume"] or float(a["volume"]) <= 0:
                continue
            op, h, l, c = (float(r[key]) for key in ("open", "high", "low", "close"))
            f = next(v for t, v in reversed(factors[s]) if t <= day)
            v = round(float(r["volume"]) * f)
            assert v == round(float(a["volume"])), (day, s, "volume")
            if etf:
                shares = float(a["total_shares"] or 0)
                turn = v / shares * 100 if shares > 0 else None
            else:
                turn = float(a["turnover"]) if a["turnover"] else None
            quotes[s].append((day, op, h, l, c, v, turn))
    return {s: (q, factors[s][-1][1]) for s, q in quotes.items()}


def aggregate(q, interval):
    def period(r):
        day = date.fromisoformat(r[0])
        if interval == "1w":
            return day.toordinal() - day.weekday()
        return r[0][:7] if interval == "1M" else r[0]

    for _, items in groupby(q, key=period):
        group = list(items)
        rates = [a[6] for a in group]
        yield (
            group[-1][0],
            group[0][1],
            max(a[2] for a in group),
            min(a[3] for a in group),
            group[-1][4],
            sum(a[5] for a in group),
            None if None in rates else sum(rates),
        )


def check(actual, q, basis, interval):
    prices = []
    volumes = []
    fast = slow = dea = 0
    for b, (day, op, h, l, c, v, turn) in zip(
        actual, aggregate(q, interval), strict=True
    ):
        assert (b["time"], b["volume"]) == (day, v), (day, b["time"], "day/volume")
        values = {
            "open": op / basis,
            "high": h / basis,
            "low": l / basis,
            "close": c / basis,
            "turnover": turn,
            "previous": None,
            "change": None,
        }
        if prices:
            values.update(
                previous=prices[-1] / basis, change=(c / prices[-1] - 1) * 100
            )
            fast = (11 * fast + 2 * c) / 13
            slow = (25 * slow + 2 * c) / 27
        else:
            fast = slow = c
        diff = fast - slow
        dea = (4 * dea + diff) / 5
        values.update(diff=diff / basis, dea=dea / basis, macd=2 * (diff - dea) / basis)
        prices.append(c)
        volumes.append(v)
        for prefix, windows, arr, scale in (
            ("ma", (5, 10, 20, 30), prices, basis),
            ("vma", (5, 10), volumes, 1),
        ):
            for n in windows:
                values[prefix + str(n)] = (
                    math.fsum(arr[-n:]) / n / scale if len(arr) >= n else None
                )
        for key, val in values.items():
            digits = (
                8
                if key in ("diff", "dea", "macd")
                else 5
                if key == "change"
                else 3
                if key.startswith("vma")
                else 6
            )
            if val is None:
                assert b.get(key) is None, (day, key)
            else:
                assert abs(b[key] - val) <= 0.501 * 10 ** (-digits) + 1e-10, (
                    day,
                    key,
                    b.get(key),
                    val,
                )


def audit(args):
    data = store.current(args.charts, args.asof)
    assert data["asof"] == args.asof
    old = store.current(args.previous, args.asof) if args.previous else None
    for market, venue in data["markets"].items():
        folder = args.raw_root / market / "data"
        days = [
            r["date"]
            for r in records(folder / "raw/trade_calendar.csv")
            if "2016-01-04" <= r["date"] <= args.asof
        ]
        chosen = select_sample(folder, venue, days)
        source = reference(folder, market, chosen, days)
        for interval in ("1d", "1w", "1M"):
            count = recent = 0
            for s, (q, basis) in source.items():
                rows = []
                cursor = None
                while True:
                    page = series.history(args.charts, data, s, interval, cursor, 480)
                    if not cursor and old:
                        prior = series.history(
                            args.previous, old, s, interval, None, 480
                        )
                        assert (
                            prior["bars"]
                            == [b for b in page["bars"] if b["time"] >= "2026-01-01"]
                            and prior["quote"] == page["quote"]
                        )
                    rows = page["bars"] + rows
                    if not page["before"]:
                        break
                    assert not cursor or page["before"] < cursor
                    cursor = page["before"]
                try:
                    check(rows, q, basis, interval)
                except Exception:
                    print("mismatch", market, s, interval, flush=True)
                    raise
                count += len(rows)
                recent += sum(b["time"] >= "2026-01-01" for b in rows)
            print(market, len(chosen), interval, count, recent, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw-root", type=Path, required=True)
    parser.add_argument("--charts", type=Path, required=True)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--asof", required=True)
    audit(parser.parse_args())
