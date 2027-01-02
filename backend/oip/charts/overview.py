"""Published price summaries, industry breadth and five sessions of raw turnover."""

import csv
import hashlib
import math
from bisect import bisect_right
from collections import defaultdict

import numpy as np

from oip.data import feeds, securities

from . import START, ChartError, breadth, projections, store

FIELDS = {
    "open": "open",
    "high": "high",
    "low": "low",
    "amount": "amount",
    "volume_ratio": "technical/volume_ratio_5",
}
STOCK = {
    "market_cap": "valuation/total_MV",
    "float_cap": "valuation/float_MV",
    "pe_ttm": "valuation/PE_TTM",
    "pb": "valuation/PB",
    "dividend_ttm": "valuation/dividend_yield_TTM",
    "turnover": "capital/turnover",
}
FUND = {
    "size": "fund/total_assets",
    "nav": "fund/NAV",
    "premium": "fund/discount_rate",
    "turnover": "fund/turnover",
}
SCHEMA = 2
SESSIONS = 5
WIDTH = 240 * 4


def array(root, name, rows, cols, *, minutes=False):
    matrix = np.load(root / (name + ".npy"), mmap_mode="r", allow_pickle=False)
    if (
        matrix.ndim != (3 if minutes else 2)
        or matrix.dtype.kind not in "fiu"
        or matrix.shape[0] < rows
        or matrix.shape[-1] < cols
        or (minutes and matrix.shape[1] != 240)
    ):
        raise ChartError("Incomplete overview field")
    # Never include unpublished rows or unassigned reserve columns.
    return matrix[:rows, ..., :cols]


def sectors(root, rows, codes, quotes):
    def read(name):
        return array(root, name, rows, len(codes))

    with (root / "industry/SW_code.csv").open(encoding="utf-8-sig", newline="") as f:
        mapping = {
            int(row["code"]): row["name"].strip()
            for row in csv.DictReader(f)
            if row["level"] == "L2"
        }
    if not mapping:
        raise ChartError("Empty industry directory")
    labels = read("industry/SW_L2")[-1]
    groups = defaultdict(list)
    if rows >= 2:
        close = read("dailyK_adjusted/close")
        prior, last = close[-2:]
        volume = read("dailyK_adjusted/volume")[-1]
        traded = (read("status/is_tradable")[-2:] == 1).all(axis=0)
        valid = (
            traded
            & (volume > 0)
            & np.isfinite(prior)
            & (prior > 0)
            & np.isfinite(last)
            & (last > 0)
        )
        for pos in np.flatnonzero(valid):
            if codes[pos] in quotes:
                groups[int(labels[pos])].append(
                    100 * (float(last[pos]) / float(prior[pos]) - 1)
                )
    result = {}
    for pos, symbol in enumerate(codes):
        code = int(labels[pos])
        if symbol in quotes and code in mapping:
            returns = groups[code]
            result[symbol] = {
                "id": code,
                "name": mapping[code],
                "count": len(returns),
                "change": round(math.fsum(returns) / len(returns), 6)
                if returns
                else None,
            }
    return result


def indexes():
    try:
        with securities.basic_path("AShareETF").open(
            encoding="utf-8-sig", newline=""
        ) as f:
            return {
                row["symbol"].strip().upper(): (row.get("index_name") or "").strip()
                for row in csv.DictReader(f)
            }
    except FileNotFoundError:
        return {}


def latest(market, venue, root, days, codes):
    quotes = venue["quotes_by_symbol"]
    stock = market == "AShare"
    fields = FIELDS | (STOCK if stock else FUND)
    indices = {d: i for i, d in enumerate(days)}
    listed = [code for code in codes if code in quotes and quotes[code]["day"]]
    # Suspended instruments retain their most recent trading day's numbers.
    rows = np.array([indices[quotes[c]["day"]] for c in listed], dtype=int)
    cols = np.array([venue["positions"][c] for c in listed], dtype=int)
    out = {c: {} for c in quotes}
    for field, path in fields.items():
        matrix = array(root, "dailyK_adjusted/" + path, len(days), len(codes))
        for symbol, value in zip(listed, matrix[rows, cols], strict=True):
            raw = float(value)
            if not math.isfinite(raw):
                continue
            if field in {"open", "high", "low"}:
                raw /= quotes[symbol]["factor"]
            if (
                raw <= 0
                and field in {"pe_ttm", "size", "market_cap", "float_cap", "nav"}
            ) or (field == "turnover" and (raw < 0 or (not stock and raw == 0))):
                continue
            out[symbol][field] = round(raw, 6)
    if stock:
        for symbol, sector in sectors(root, len(days), codes, quotes).items():
            out[symbol]["industry"] = sector
    else:
        for symbol, name in indexes().items():
            if name and symbol in out:
                out[symbol]["index_name"] = name
    return out


def check_amount(folder, digest):
    with store.resource(folder, digest).open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise ChartError("Incorrect minute amount digest")


def amounts(folder, root, days, codes):
    values = array(root, "1minK_adjusted/amount", len(days), len(codes), minutes=True)
    result = {}
    for i in range(max(0, len(days) - SESSIONS), len(days)):
        if days[i] < START:
            continue
        # One day per file. Four files normally carry forward byte for byte.
        matrix = np.ascontiguousarray(values[i].T, dtype="<f4")
        if (
            not np.isfinite(matrix).any()
            or np.any(matrix < 0)
            or np.isinf(matrix).any()
        ):
            raise ChartError("Invalid minute amount")
        block = memoryview(matrix).cast("B")
        digest = hashlib.sha256(block).hexdigest()
        target = store.resource(folder, digest)
        if not target.is_file() or target.stat().st_size != len(block):
            store.atomic(folder, block)
        check_amount(folder, digest)
        result[days[i]] = digest
    return result


def prepare(directory, data, previous=None, *, force=False):
    """Also used to attach the projection to an existing multi-GiB chart archive."""
    folder = directory / "overview"
    folder.mkdir(mode=0o700, exist_ok=True)
    prior, known = projections.find(folder, previous or data)
    if (
        not force
        and known
        and known["source"] == data["revision"]
        and known.get("schema") == SCHEMA
        and ready(folder, known, data)
    ):
        return False
    markers = feeds.read_feeds()
    doc = {
        "schema": SCHEMA,
        "source": data["revision"],
        "asof": data["asof"],
        "quotes": {},
        "benchmarks": breadth.benchmarks(
            feeds.cache("AShare").parent / "raw/index", data["asof"]
        ),
        "breadth": {},
        "amounts": {},
    }
    for market, venue in data["markets"].items():
        root = feeds.cache(market)
        dates = feeds.column(root / "meta/date.csv", "date")
        days = dates[: bisect_right(dates, data["asof"])]
        codes = [s.upper() for s in feeds.column(root / "meta/symbol.csv", "symbol")]
        if (
            not days
            or days[-1] != data["asof"]
            or codes[: len(venue["symbols"])] != venue["symbols"]
            or [d for d in days if d >= START]
            != [d for p in venue["parts"] for d in p["days"]]
            or markers[market]["last_date"] < data["asof"]
        ):
            raise ChartError("Chart overview axes changed")
        codes = venue["symbols"]
        stats = latest(market, venue, root, days, codes)
        doc["breadth"][market] = breadth.calculate(
            root, market, codes, len(days), venue["quotes_by_symbol"], stats
        )
        doc["quotes"].update(stats)
        doc["amounts"][market] = amounts(folder, root, days, codes)
    if not ready(folder, doc, data) or markers != feeds.read_feeds():
        raise ChartError("Chart overview incomplete or feed changed")
    projections.publish(folder, doc, prior)
    return True


def ready(folder, doc, data):
    try:
        if doc.get("schema") != SCHEMA or not isinstance(doc.get("benchmarks"), dict):
            return False
        for market, venue in data["markets"].items():
            summary = doc["breadth"][market]
            if sum(summary["bins"]) != sum(summary[k] for k in ("up", "flat", "down")):
                return False
            sessions = doc["amounts"][market]
            days = [d for p in venue["parts"] for d in p["days"]]
            if list(sessions) != days[-SESSIONS:]:
                return False
            for digest in sessions.values():
                if (
                    store.resource(folder, digest).stat().st_size
                    != len(venue["symbols"]) * WIDTH
                ):
                    return False
        return True
    except (KeyError, OSError, TypeError, ValueError):
        return False
