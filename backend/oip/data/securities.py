"""Optional security labels. Read them separately from immutable price snapshots."""

import csv
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

FILES = {"AShare": "stock_basic.csv", "AShareETF": "etf_basic.csv"}


# These source abbreviations lost a character on the ex-dividend day.
# Both the symbol and literal spelling must still match the source file.
_EX_DIVIDEND = {
    ("SH.600132", "XD重庆啤"): "重庆啤酒",
    ("SH.600519", "XD贵州茅"): "贵州茅台",
    ("SH.603508", "XD思维列"): "思维列控",
}
_ASCII = {c + 0xFEE0: c for c in range(0x21, 0x7F) if chr(c).isalnum()}
_HAN = re.compile(r"[\u3400-\u9fff]")
# Avoid cutting through English words and names such as DRAM.
_EX_MARK = re.compile(r"^(?:XD|XR|DR)(?=[\u3400-\u9fff0-9*]|ST[\u3400-\u9fff])")


def display_name(symbol, raw):
    raw = (raw or "").strip()
    if match := _EX_DIVIDEND.get((symbol.upper(), raw)):
        return match
    value = raw.translate(_ASCII)
    if _HAN.search(value):
        value = "".join(value.split())
    return _EX_MARK.sub("", value, count=1)


@lru_cache(maxsize=16384)
def search_key(text):
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def label(names, symbol, stored):
    return names.get(symbol.lower()) or display_name(symbol, stored)


def basic_path(market):
    return (
        Path(os.environ["OIP_DATA_DIR"]).resolve() / market / "data/raw" / FILES[market]
    )


@lru_cache(maxsize=8)
def _read(path, inode, mtime, size):
    names = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            symbol = (row.get("symbol") or "").strip().lower()
            name = display_name(symbol, row.get("name"))
            if symbol and name:
                names[symbol] = name
    return names


def revision(market):
    if not os.getenv("OIP_DATA_DIR") or market not in FILES:
        return None
    try:
        path = basic_path(market)
        info = path.stat()
        return path, info.st_ino, info.st_mtime_ns, info.st_size
    except OSError:
        return None


def names_stamp():
    return tuple(revision(market) for market in FILES)


def lookup(market):
    try:
        key = revision(market)
        return _read(*key) if key else {}
    except (OSError, UnicodeError, csv.Error):
        # A missing directory or an incomplete update cannot invalidate prices.
        return {}


def resolve(market, symbols, stored=None):
    """Cover legacy series with an empty names map, without rewriting the files."""
    names = {s: display_name(s, n) for s, n in (stored or {}).items()}
    tables = [lookup(market)] if market in FILES else [lookup(m) for m in FILES]
    for symbol in set(symbols) | names.keys():
        for table in tables:
            if name := table.get(symbol.lower()):
                names[symbol] = name
                break
    return names


def named_items(items, market=None, stored=None):
    if not items:
        return []
    names = resolve(market, (i["symbol"] for i in items))
    stored = stored or {}
    return [
        dict(
            i,
            name=names.get(i["symbol"])
            or display_name(i["symbol"], stored.get(i["symbol"]) or i.get("name")),
        )
        for i in items
    ]


def snapshot_names(snapshot, trades, extra=(), *, through=None):
    symbols = {t["symbol"] for t in trades}
    symbols.update(i["symbol"] for i in extra)
    names = snapshot.get("names") or {}
    if through and snapshot.get("end", through) > through:
        # A replay can reuse a longer series. Do not identify future holdings.
        names = {s: names[s] for s in symbols if s in names}
    return resolve(snapshot.get("market"), symbols, names)
