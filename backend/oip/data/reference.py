"""Optional audit view for a reference predating appended security columns."""

import json
from bisect import bisect_right

from oip.data import feeds
from oip.data.securities import basic_path


def symbol_count(cache, end, count):
    """Drop only a contiguous suffix first quoted strictly after the reference."""
    import numpy as np

    dates = feeds.column(cache / "meta/date.csv", "date")
    if not dates or dates != sorted(set(dates)) or end > dates[-1]:
        raise ValueError("Reference date unavailable")
    cut = bisect_right(dates, end)
    prices = np.load(
        cache / "dailyK_adjusted/close.npy", mmap_mode="r", allow_pickle=False
    )
    if (
        not cut
        or prices.ndim != 2
        or prices.shape[0] != len(dates)
        or prices.shape[1] < count
    ):
        raise ValueError("Invalid reference dimensions")
    keep = count
    while keep:
        column = prices[:, keep - 1]
        if np.isfinite(column[:cut]).any() or not np.isfinite(column[cut:]).any():
            break
        keep -= 1
    if not keep:
        raise ValueError("No securities on the reference date")
    return keep


def reference_view(path, end):
    """Construct metadata only. All prices, dates, calendars and names stay read-only."""
    removed = {}
    for market in feeds.MARKETS:
        source = feeds.cache(market)
        original = source / "meta"
        data = path / market / "data"
        cache = data / "cache"
        meta = cache / "meta"
        meta.mkdir(parents=True)
        (data / "raw").mkdir()
        manifest = json.loads((original / "manifest.json").read_bytes())
        symbols = (original / "symbol.csv").read_bytes().splitlines(keepends=True)
        count = manifest["n_symbol"]
        if count != len(symbols) - 1 or manifest["last_date"] < end:
            raise ValueError("Inconsistent security metadata")
        keep = symbol_count(source, end, count)
        removed[market] = count - keep
        manifest["n_symbol"] = keep
        (meta / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        (meta / "symbol.csv").write_bytes(b"".join(symbols[: keep + 1]))
        for folder in source.iterdir():
            if folder.name != "meta" and folder.is_dir() and not folder.is_symlink():
                (cache / folder.name).symlink_to(folder, target_is_directory=True)
        for name in ("date.csv", "week.csv", "minute.csv"):
            if (original / name).is_file():
                (meta / name).symlink_to(original / name)
        for table in (feeds.calendar_path(market), basic_path(market)):
            if table.is_file():
                (data / "raw" / table.name).symlink_to(table)
    return removed
