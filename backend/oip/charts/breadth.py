"""Daily breadth and ranks. Only the projection writer reads market arrays."""

import csv
import logging
import math
from collections import defaultdict, deque
from datetime import date

import numpy as np

from . import ChartError

BENCHMARKS = ("SSE", "SZCOMP", "CSI300", "CSI500", "CSI1000", "CHINEXT", "CSI_ALL")
RANKS = ("up", "down", "amount", "turnover", "volume_ratio", "amplitude")


def benchmarks(folder, day):
    result = {}
    for name in BENCHMARKS:
        history = deque(maxlen=60)
        try:
            with (folder / f"{name}.csv").open(encoding="utf-8-sig", newline="") as f:
                rows = csv.DictReader(f, strict=True)
                if not {"date", "close"}.issubset(rows.fieldnames or ()):
                    raise ValueError
                last = ""
                for row in rows:
                    stamp = row["date"]
                    if (
                        not stamp
                        or stamp <= last
                        or date.fromisoformat(stamp).isoformat() != stamp
                    ):
                        raise ValueError
                    last = stamp
                    if row["date"] > day:
                        break
                    price = float(row["close"])
                    if not math.isfinite(price) or price <= 0:
                        raise ValueError
                    history.append(price)
                    if row["date"] == day:
                        if len(history) >= 2:
                            result[name] = {
                                "points": list(history),
                                "change": round((price / history[-2] - 1) * 100, 6),
                            }
                        break
                if not last:
                    raise ValueError
        except FileNotFoundError:
            continue
        except (OSError, ValueError, TypeError, KeyError, csv.Error):
            result.pop(name, None)
            logging.getLogger(__name__).warning("Skipping unavailable index %s", name)
    return result


def labels(root, stock):
    path = "industry/SW_code.csv" if stock else "category/category_code.csv"
    with (root / path).open(encoding="utf-8-sig", newline="") as f:
        return {
            int(r["code"]): r["name" if stock else "value"].strip()
            for r in csv.DictReader(f)
            if (r["level"] == "L1" if stock else r["field"] == "sub_category")
        }


def distribution(changes, upper, lower):
    # Endpoints ±3, ±5, ±7 belong to the band further from zero.
    slots = np.sign(changes).astype(int)
    magnitude = np.searchsorted([3, 5, 7], np.abs(changes).round(10), side="right")
    bins = 4 + slots * (1 + magnitude)
    if upper is not None:
        bins += 1
        bins[upper] = 10
        bins[lower] = 0
    return np.bincount(bins, minlength=11 if upper is not None else 9).tolist()


def rank(rows):
    ranks = {}
    for key in RANKS:
        metric = "change" if key in ("up", "down") else key
        direction = 1 if key == "down" else -1
        ordered = sorted(
            (s for s, d in rows.items() if d[metric] is not None),
            key=lambda s: (direction * rows[s][metric], s),
        )
        ranks[key] = ordered[:50]
    return ranks


def calculate(root, market, codes, count, quotes, stats):
    from .overview import array

    stock = market == "AShare"

    def field(name):
        return array(root, name, count, len(codes))[-2:]

    def daily(name):
        return field("dailyK_adjusted/" + name)

    if count < 2:
        raise ChartError("Missing preceding session")
    close = daily("close")
    volume = daily("volume")
    traded = (
        (field("status/is_tradable") == 1)
        & (volume > 0)
        & np.isfinite(close)
        & (close > 0)
    )
    prior, last = close
    today = traded[1] & np.array(
        [s in quotes and not quotes[s]["delisted"] for s in codes], dtype=bool
    )
    valid = today & traded[0]
    change = np.full(len(codes), np.nan)
    change[valid] = (last[valid] / prior[valid] - 1) * 100
    pct = change[valid]
    amount = daily("amount")
    current = amount[1]
    if not np.isfinite(current[today]).all() or (current[today] < 0).any():
        raise ChartError("Invalid traded amount")
    limits = None
    upper = lower = None
    if stock:
        factors = np.array(
            [quotes[s]["factor"] if s in quotes else np.nan for s in codes]
        )

        def at_limit(name):
            price = daily(name)[1]
            return (
                today
                & np.isfinite(price)
                & (price > 0)
                & (np.abs(price - last) < 0.005 * factors)
            )

        high_hit = at_limit("limit_up")
        low_hit = at_limit("limit_down")
        limits = [int(low_hit.sum()), int(high_hit.sum())]
        upper, lower = high_hit[valid], low_hit[valid]

    names = labels(root, stock)
    ids = field("industry/SW_L1" if stock else "category/sub_category")[1]
    high, low = daily("high")[1], daily("low")[1]
    groups = defaultdict(list)
    rows = {}
    for i in np.flatnonzero(today):
        symbol = codes[i]
        label = names.get(int(ids[i]))
        if label:
            stats[symbol]["group"] = int(ids[i])
            groups[int(ids[i])].append(i)
        amplitude = None
        if valid[i] and math.isfinite(high[i] - low[i]) and high[i] >= low[i] > 0:
            amplitude = float((high[i] - low[i]) / prior[i] * 100)
        rows[symbol] = {
            "price": round(float(last[i]) / quotes[symbol]["factor"], 6),
            "change": float(change[i]) if valid[i] else None,
            "amount": round(float(current[i]), 2),
            "turnover": stats[symbol].get("turnover"),
            "volume_ratio": stats[symbol].get("volume_ratio"),
            "amplitude": amplitude,
            "sector": stats[symbol].get("industry", {}).get("name") if stock else label,
        }
    tiles = []
    for key, members in groups.items():
        values = [change[i] for i in members if valid[i]]
        total = math.fsum(current[members])
        if total > 0:
            tiles.append(
                {
                    "id": key,
                    "name": names[key],
                    "amount": round(total, 2),
                    "count": len(members),
                    "change": round(math.fsum(values) / len(values), 6)
                    if values
                    else None,
                }
            )
    ranks = rank(rows)
    selected = set().union(*ranks.values())
    return {
        "up": int((pct > 0).sum()),
        "flat": int((pct == 0).sum()),
        "down": int((pct < 0).sum()),
        "limits": limits,
        "bins": distribution(pct, upper, lower),
        "amount": round(math.fsum(current[today]), 2),
        "previous": round(math.fsum(amount[0][traded[0]]), 2),
        "groups": sorted(tiles, key=lambda x: (-x["amount"], x["id"])),
        "ranks": ranks,
        "items": {k: rows[k] for k in sorted(selected)},
    }


def public_holders(records, allowed, quotes):
    ranked = []
    for symbol, versions in records.items():
        if symbol not in quotes or quotes[symbol]["delisted"]:
            continue
        owners = {}
        for key, values in versions.items():
            if key in allowed and values["weight"] > 0:
                owners[allowed[key]] = values["weight"]
        if len(owners) >= 2:
            ranked.append((-len(owners), -math.fsum(owners.values()), symbol))
    return [{"symbol": s, "count": -count} for count, _, s in sorted(ranked)[:8]]


def current(directory, asof):
    from . import projections, store

    data = store.current(directory, asof)
    revision, doc = projections.find(directory / "overview", data)
    if data["asof"] != asof or not doc or not doc.get("breadth"):
        raise ChartError("Market overview unavailable")
    _, index = projections.find(directory / "related", data)
    return data, revision, doc, index["symbols"] if index else {}


def page(snapshot, market, publications):
    from oip.data import securities

    data, revision, doc, records = snapshot
    day = data["asof"]
    quotes = data["markets"][market]["quotes_by_symbol"]
    allowed = {row.key: row.id for row in publications if row.day.isoformat() == day}
    holders = public_holders(records, allowed, quotes)
    summary = doc["breadth"][market]
    names = securities.lookup(market)

    def name(s):
        return securities.label(names, s, quotes[s]["name"])

    for entry in holders:
        entry["name"] = name(entry["symbol"])
    items = {s: dict(row, name=name(s)) for s, row in summary["items"].items()}
    return dict(
        summary,
        market=market,
        asof=day,
        revision=revision,
        indices=doc["benchmarks"],
        holders=holders,
        items=items,
    )
