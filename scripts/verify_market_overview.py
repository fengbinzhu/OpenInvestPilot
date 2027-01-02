"""Read-only, scalar cross-check against published data, including optional historical dates.

Run with PYTHONPATH=backend and the chart builder's data environment. The reference
path reads the exchange axes and numerical matrices directly without calling the
projection, grouping or ranking routines. No chart generations are written.
"""

import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path

import numpy as np


def records(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        yield from csv.DictReader(file)


def reference_indices(directory, day):
    result = {}
    for name in ["SSE", "SZCOMP", "CSI300", "CSI500", "CSI1000", "CHINEXT", "CSI_ALL"]:
        path = directory / (name + ".csv")
        if not path.exists():
            continue
        prices = []
        for row in records(path):
            if row["date"] > day:
                break
            prices.append(float(row["close"]))
            if row["date"] == day and len(prices) > 1:
                result[name] = {
                    "change": round(100 * (prices[-1] / prices[-2] - 1), 6),
                    "points": prices[-60:],
                }
                break
    return result


def reference(root, market, day):
    stock = market == "AShare"
    days = []
    for r in records(root / "meta/date.csv"):
        days.append(r["date"])
        if days[-1] == day:
            break
    if days[-1] != day or len(days) < 2:
        raise ValueError("Not a trading date")
    codes = [r["symbol"].upper() for r in records(root / "meta/symbol.csv")]

    def read(name):
        return np.load(root / (name + ".npy"), mmap_mode="r")[
            len(days) - 2 : len(days), : len(codes)
        ].tolist()

    basics = {
        r["symbol"].upper(): r
        for r in records(
            root.parent / "raw" / ("stock_basic.csv" if stock else "etf_basic.csv")
        )
    }
    status = read("status/is_tradable")
    factors = read("status/adj_factor")[1]
    fields = ["close", "volume", "amount", "high", "low", "technical/volume_ratio_5"]
    if stock:
        ids = read("industry/SW_L1")[1]
        l2 = read("industry/SW_L2")[1]
        names = {
            (r["level"], int(r["code"])): r["name"].strip()
            for r in records(root / "industry/SW_code.csv")
        }
        fields += ["capital/turnover", "limit_up", "limit_down"]
    else:
        ids = read("category/sub_category")[1]
        names = {
            ("L1", int(r["code"])): r["value"].strip()
            for r in records(root / "category/category_code.csv")
            if r["field"] == "sub_category"
        }
        fields += ["fund/turnover"]
    arrays = {f.split("/")[-1]: read("dailyK_adjusted/" + f) for f in fields}
    adv = dec = flat = 0
    caps = [0, 0] if stock else None
    bins = [0] * (11 if stock else 9)
    groups = defaultdict(list)
    previous = []
    rows = {}

    def traded(d):
        return (
            status[d][i] == 1
            and arrays["volume"][d][i] > 0
            and arrays["close"][d][i] > 0
        )

    for i, code in enumerate(codes):
        if traded(0):
            previous.append(arrays["amount"][0][i])
        item = basics.get(code, {})
        if (
            not traded(1)
            or item.get("list_date", "") > day
            or (item.get("delist_date") or "9999") <= day
        ):
            continue
        cur = {k: v[1][i] for k, v in arrays.items()}
        last = cur["close"]
        factor = factors[i]
        cap = None
        if stock:
            for c, field in enumerate(("limit_down", "limit_up")):
                if cur[field] > 0 and abs(last - cur[field]) / factor < 0.005:
                    caps[c] += 1
                    cap = c
        change = amp = None
        if traded(0):
            before = arrays["close"][0][i]
            change = (last / before - 1) * 100
            if cur["high"] >= cur["low"] > 0:
                amp = (cur["high"] - cur["low"]) / before * 100
            adv += last > before
            dec += last < before
            flat += last == before
            slot = len(bins) // 2
            if cap is not None:
                slot = cap * (len(bins) - 1)
            elif change:
                size = round(abs(change), 10)
                slot += (1 if change > 0 else -1) * (
                    1 + (size >= 3) + (size >= 5) + (size >= 7)
                )
            bins[slot] += 1
        g = int(ids[i])
        if names.get(("L1", g)):
            groups[g].append(code)
        ratio = cur["volume_ratio_5"]
        turn = cur["turnover"]
        rows[code] = {
            "price": round(last / factor, 6),
            "change": change,
            "amplitude": amp,
            "volume_ratio": round(ratio, 6) if math.isfinite(ratio) else None,
            "turnover": round(turn, 6)
            if math.isfinite(turn) and turn >= 0 and (stock or turn)
            else None,
            "amount": round(cur["amount"], 2),
            "sector": names.get(("L2", int(l2[i])) if stock else ("L1", g)),
        }
    tiles = []
    for g, symbols in sorted(groups.items()):
        values = [rows[s]["change"] for s in symbols if rows[s]["change"] is not None]
        total = math.fsum(rows[s]["amount"] for s in symbols)
        if total > 0:
            tiles.append(
                {
                    "id": g,
                    "name": names["L1", g],
                    "count": len(symbols),
                    "amount": round(total, 2),
                    "change": round(math.fsum(values) / len(values), 6)
                    if values
                    else None,
                }
            )
    ranks = {}
    for key in ["up", "down", "turnover", "amount", "volume_ratio", "amplitude"]:
        col = "change" if key in ["up", "down"] else key
        symbols = sorted(s for s, v in rows.items() if v[col] is not None)
        ranks[key] = sorted(symbols, key=lambda s: rows[s][col], reverse=key != "down")[
            :50
        ]
    return {
        "up": adv,
        "down": dec,
        "flat": flat,
        "bins": bins,
        "limits": caps,
        "previous": round(math.fsum(previous), 2),
        "amount": round(math.fsum(r["amount"] for r in rows.values()), 2),
        "groups": sorted(tiles, key=lambda r: -r["amount"]),
        "ranks": ranks,
        "items": {s: rows[s] for s in set().union(*ranks.values())},
    }


def compare(a, b, key="root"):
    if isinstance(a, dict):
        if a.keys() != b.keys():
            raise AssertionError(key + " keys differ")
        for k, v in a.items():
            compare(v, b[k], key + "." + k)
    elif isinstance(a, list):
        if len(a) != len(b):
            raise AssertionError(key + " length differs")
        for i, v in enumerate(a):
            compare(v, b[i], key + f"[{i}]")
    elif a != b:
        raise AssertionError(f"{key}: {a} != {b}")


def check(directory, asof, dates):
    from oip.charts import breadth, overview
    from oip.charts.feed import Feed
    from oip.data.feeds import cache

    doc = breadth.current(directory, asof)[2]
    for day in [asof, *dates]:
        if day > asof:
            raise ValueError("Unpublished date")
        index_root = cache("AShare").parent / "raw/index"
        if not index_root.is_dir():
            raise ValueError("Missing raw/index mount")
        expected = reference_indices(index_root, day)
        actual = (
            doc["benchmarks"] if day == asof else breadth.benchmarks(index_root, day)
        )
        compare(expected, actual, "indices")
        for market in ("AShare", "AShareETF"):
            root = cache(market)
            reference_data = reference(root, market, day)
            if day == asof:
                result = doc["breadth"][market]
            else:
                feed = Feed(market, day)
                quotes = {}
                for i, code in enumerate(feed.symbols):
                    _, listed, retired = feed.basic.get(code, ("", "", ""))
                    factor = feed.factors[-1, i]
                    if listed <= day and math.isfinite(factor):
                        quotes[code] = {
                            "factor": factor,
                            "day": day,
                            "delisted": bool(retired and retired <= day),
                        }
                venue = {
                    "quotes_by_symbol": quotes,
                    "positions": {s: i for i, s in enumerate(feed.symbols)},
                }
                stats = overview.latest(market, venue, root, feed.days, feed.symbols)
                result = breadth.calculate(
                    root, market, feed.symbols, len(feed.days), quotes, stats
                )
            compare(reference_data, result, market)
            print(
                day,
                market,
                *(result[k] for k in ("up", "flat", "down", "amount")),
                len(result["groups"]),
                len(result["items"]),
                flush=True,
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("asof")
    parser.add_argument("dates", nargs="*")
    args = parser.parse_args()
    check(args.directory, args.asof, args.dates)
