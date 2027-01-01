"""Project immutable public fills once per published close, never per visitor."""

import asyncio
import hashlib
import json
import math
import re
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from mmap import ACCESS_READ, mmap

from filelock import FileLock

from oip.catalog import CATALOG
from oip.config import strategy_dir
from oip.data import feeds

from . import START, ChartError, projections, store
from .feed import SYMBOL


@dataclass(frozen=True)
class Published:
    id: str
    name: str
    official: bool
    version: str
    close: str
    day: date
    ref: str | None = None

    @property
    def key(self):
        return hashlib.sha256(
            store.encode([self.version, self.close, self.day.isoformat()])
        ).hexdigest()

    def summary(self, values):
        listing = CATALOG.get(self.id) if self.official else None
        return {
            "id": self.id,
            "name": self.name,
            "name_en": listing.english
            if listing and self.name == listing.name
            else self.name,
            **values,
        }


async def released(asof, *, writer=False):
    """Use Explore's current public versions. Even an owner/admin gets no private rows."""
    from oip.api.handlers import visible
    from oip.db import Close, Project, Session, Shared, Version

    fields = [
        Project.id,
        Project.name,
        Project.official,
        Version.id,
        Close.id,
        Close.day,
    ]
    if writer:
        fields.append(Close.series_ref)
    query = (
        visible(None)
        .join(Shared, Shared.version_id == Version.id)
        .join(Close, Close.id == Shared.close_id)
        .where(
            ~Project.hidden,
            Close.version_id == Version.id,
            Close.day <= date.fromisoformat(asof),
        )
        .with_only_columns(*fields)
    )
    async with Session() as db:
        return [Published(*row) for row in await db.execute(query)]


def holdings(path, day):
    # Engine positions are a date-keyed object of flat records. Read one
    # session only. A replay's later positions can share the same file.
    with path.open("rb") as f, mmap(f.fileno(), 0, access=ACCESS_READ) as data:
        match = re.search(rb'"' + day.encode() + rb'"\s*:\s*(?=\[)', data)
        if match is None:
            raise ChartError("Missing public holdings")
        end = data.find(b"]", match.end())
        if end < 0:
            raise ChartError("Incomplete public holdings")
        return json.loads(data[match.end() : end + 1])


# Fills are ordered, flat objects. Stop at the date of the first unpublished
# session, before decoding any of its price or volume fields.
FILL_DAY = re.compile(rb'"date"\s*:\s*"(\d{4}-\d{2}-\d{2})"')


def fills(path, day):
    with path.open("rb") as f, mmap(f.fileno(), 0, access=ACCESS_READ) as data:
        through = day.encode()
        for match in FILL_DAY.finditer(data):
            if match[1] > through:
                cut = data.rfind(b"{", 0, match.start())
                if cut < 0:
                    raise ChartError("Incomplete public fill")
                return json.loads(data[:cut].rstrip().removesuffix(b",") + b"]")
        return json.loads(data[:])


def project(row, first, available):
    base = strategy_dir().resolve()
    root = (base / row.ref).resolve()
    if not root.is_relative_to(base) or any(
        (root / name).is_symlink() for name in ("positions.json", "trades.json")
    ):
        raise ChartError("Invalid result directory")
    day = row.day.isoformat()
    weights = defaultdict(float)
    for holding in holdings(root / "positions.json", day):
        code = holding["symbol"].upper()
        w = float(holding["weight"])
        if not math.isfinite(w):
            raise ChartError("Invalid published position")
        if code in available and w > 0:
            weights[code] += w
    events = defaultdict(list)
    latest = {}
    for trade in fills(root / "trades.json", day):
        stamp = trade["date"]
        if stamp > day:
            break
        symbol = trade["symbol"].upper()
        if symbol not in available or not SYMBOL.fullmatch(symbol):
            continue
        letter = {"buy": "B", "sell": "S"}.get(trade["side"])
        if not letter:
            continue
        mark = [stamp, letter]
        latest[symbol] = mark
        if stamp >= START and (not events[symbol] or events[symbol][-1] != mark):
            events[symbol].append(mark)
    return {
        code: {
            "weight": round(weights[code], 10),
            "last": latest.get(code),
            "marks": events.get(code, []),
        }
        for code in weights.keys() | latest.keys()
        if weights.get(code, 0) > 0 or latest[code][0] >= first
    }


def build(directory, data, publications):
    """Index only immutable results. Names and permissions never enter the file."""
    folder = directory / "related"
    with FileLock(str(directory / ".related.lock"), timeout=0):
        _, previous = projections.find(folder, data)
        keys = {p.key: p for p in publications if p.day.isoformat() <= data["asof"]}
        if previous and previous.get("versions") == sorted(keys):
            return {"changed": False, "read": 0}
        calendar = feeds.calendar("AShare")
        end = bisect_right(calendar, data["asof"])
        if not end or calendar[end - 1] != data["asof"]:
            raise ChartError("Missing published session")
        first = calendar[max(0, end - 20)]
        available = {
            s for venue in data["markets"].values() for s in venue["quotes_by_symbol"]
        }
        # Same-day community publication or withdrawal: retain unchanged
        # version entries without reopening their holdings or trade files.
        symbols = defaultdict(dict)
        reuse = keys.keys() & set(previous["versions"]) if previous else set()
        if reuse:
            for symbol, records in previous["symbols"].items():
                for key in records.keys() & reuse:
                    symbols[symbol][key] = records[key]
        for key in sorted(keys.keys() - reuse):
            for code, values in project(keys[key], first, available).items():
                symbols[code][key] = values
        doc = {
            "source": data["revision"],
            "asof": data["asof"],
            "versions": sorted(keys),
            "symbols": symbols,
        }
        if store.pointer(directory).get("active") != data["revision"]:
            raise ChartError("Chart publication changed")
        projections.publish(folder, doc, store.pointer(folder).get("active"))
        projections.prune(folder)
        return {
            "changed": True,
            "read": len(keys) - len(reuse),
            "symbols": len(symbols),
        }


async def refresh(directory, asof):
    data = await asyncio.to_thread(store.current, directory, asof)
    rows = await released(data["asof"], writer=True)
    return await asyncio.to_thread(build, directory, data, rows)


def lookup(directory, asof, symbol):
    from .series import find_market

    data = store.current(directory, asof)
    find_market(data, symbol)
    _, doc = projections.find(directory / "related", data)
    if doc is None:
        raise ChartError("Related strategies unavailable")
    return data["asof"], doc["symbols"].get(symbol, {})


async def page(directory, asof, symbol):
    day, records = await asyncio.to_thread(lookup, directory, asof, symbol)
    # Always join against freshly authorized public pointers, even for 304s.
    items = []
    revisions = []
    for row in await released(day):
        if values := records.get(row.key):
            items.append(row.summary(values))
            revisions.append(row.key)
    items.sort(key=lambda v: (-v["weight"], v["id"]))
    return {"asof": day, "symbol": symbol, "items": items}, revisions
