"""Read only the published prefix of the two market data feeds."""

import csv
import json
import math
import re
from bisect import bisect_left, bisect_right
from datetime import date

import numpy as np

from oip.data import feeds, securities

from . import COLS, DAILY_FIELDS, DAILY_START, MINUTE_ENDS, MINUTE_START, ChartError

SYMBOL = re.compile(r"(?:SH|SZ)\.[0-9]{6}")


def period_key(stamp, frequency):
    if frequency == "1M":
        return stamp[:7]
    if frequency == "1w":
        return date.fromisoformat(stamp).isocalendar()[:2]
    return stamp


def metadata(market):
    result = {}
    try:
        with securities.basic_path(market).open(
            encoding="utf-8-sig", newline=""
        ) as stream:
            for row in csv.DictReader(stream):
                result[row["symbol"].strip().upper()] = (
                    securities.display_name(row["symbol"].strip(), row.get("name")),
                    (row.get("list_date") or "").strip(),
                    (row.get("delist_date") or "").strip(),
                )
    except FileNotFoundError:
        pass
    return result


def load_factors(folder, symbols, days):
    """Per-symbol changes are effective at that day's open; never backfill."""
    values = np.full((len(days), len(symbols)), np.nan, order="F")
    for col, symbol in enumerate(symbols):
        with (folder / (symbol + ".csv")).open(encoding="utf-8-sig", newline="") as f:
            last = ""
            for row in csv.DictReader(f):
                stamp = row["date"]
                if stamp > days[-1]:
                    continue
                factor = float(row["adj_factor"])
                if (
                    stamp <= last
                    or date.fromisoformat(stamp).isoformat() != stamp
                    or not (math.isfinite(factor) and factor > 0)
                ):
                    raise ChartError("Invalid factor history")
                last = stamp
                values[bisect_left(days, stamp) :, col] = factor
    return values


def valid_price(ohlcv):
    op, hi, lo, cl, vol = ohlcv
    return (
        np.isfinite(op)
        & np.isfinite(hi)
        & np.isfinite(lo)
        & np.isfinite(cl)
        & np.isfinite(vol)
        & (lo > 0)
        & (hi >= lo)
        & (vol >= 0)
        & (cl > 0)
        & (op > 0)
    )


class Feed:
    def __init__(self, market, asof):
        self.market = market
        self.asof = asof
        self.root = feeds.cache(market)
        meta = self.root / "meta"
        all_days = feeds.column(meta / "date.csv", "date")
        self.daily_start = bisect_left(all_days, DAILY_START)
        self.start = bisect_left(all_days, MINUTE_START)
        self.days = all_days[: bisect_right(all_days, asof)]
        self.symbols = [s.upper() for s in feeds.column(meta / "symbol.csv", "symbol")]
        self.n = len(self.symbols)
        info = json.loads((meta / "manifest.json").read_bytes())
        if (
            not self.n
            or not all(map(SYMBOL.fullmatch, self.symbols))
            or len(set(self.symbols)) != self.n
            or not self.days
            or self.days[-1] != asof
            or asof < MINUTE_START
            or self.days != sorted(set(self.days))
            or info["last_date"] < asof
            or info.get("n_symbol", self.n) != self.n
            or info.get("n_date", len(all_days)) != len(all_days)
        ):
            raise ChartError("Incomplete market metadata")
        times = feeds.column(meta / "minute.csv", "time")
        if times != [f"{t // 60:02}:{t % 60:02}:00" for t in MINUTE_ENDS]:
            raise ChartError("Unexpected exchange session")
        calendar = feeds.calendar(market)
        if (
            self.days[self.daily_start :]
            != calendar[
                bisect_left(calendar, DAILY_START) : bisect_right(calendar, asof)
            ]
        ):
            raise ChartError("Missing daily session")
        following = calendar[bisect_right(calendar, asof) :]
        self.next_day = following[0] if following else None
        self.basic = metadata(market)
        # A newly allocated column can contain old reserved values. Neither
        # those rows nor post-delisting stale quotes should warm the averages.
        self.first = np.zeros(self.n, dtype=int)
        self.stop = np.full(self.n, len(self.days), dtype=int)
        for i, code in enumerate(self.symbols):
            _, first, last = self.basic.get(code, ("", "", ""))
            if first:
                self.first[i] = bisect_left(self.days, first)
            if last:
                self.stop[i] = bisect_right(self.days, last)
        self.factors = load_factors(
            self.root.parent / "raw/adjust_factor", self.symbols, self.days
        )
        self.stats = {
            "bars": 0,
            "zero": 0,
            "missing": 0,
            "active_days": 0,
            "outside": 0,
        }

    def field(self, key, start, end, *, minute=False, columns=None):
        """Short-lived mmap so resident memory is bounded by the current block."""
        path = self.root / (key + ".npy")
        a = np.load(path, mmap_mode="r", allow_pickle=False)
        if (
            a.ndim != (3 if minute else 2)
            or a.shape[0] < end
            or end > len(self.days)
            or a.shape[-1] < self.n
            or (minute and a.shape[1] != 240)
            or a.dtype.kind not in "fiu"
        ):
            raise ChartError("Incomplete market array")
        visible = a[start:end, ..., : self.n]
        if columns is not None:
            visible = visible[..., columns]
        return visible.copy(order="C")

    def active(self, start, end):
        index = np.arange(start, end)[:, None]
        return (
            (self.field("status/is_tradable", start, end) == 1)
            & (index >= self.first)
            & (index < self.stop)
        )

    def daily(self, start, end):
        section = "capital" if self.market == "AShare" else "fund"
        data = np.empty((end - start, self.n, len(DAILY_FIELDS)), dtype="<f8")
        keys = (*COLS, "amount", section + "/turnover")
        for i, key in enumerate(keys):
            data[:, :, i] = self.field("dailyK_adjusted/" + key, start, end)
        data[:, :, -1] = self.factors[start:end]
        active = self.active(start, end)
        op, hi, lo, cl, vol, amount, turn, factor = data.transpose(2, 0, 1)
        complete = (
            valid_price((op, hi, lo, cl, vol))
            & (vol > 0)
            & np.isfinite(factor)
            & np.isfinite(amount)
            & (amount >= 0)
        )
        if not active.any(axis=1).all() or np.any(active & ~complete):
            raise ChartError("Missing daily prices, volume, amount or factors")
        outside = active & ((lo > op) | (hi < op))
        # A few historical ETF opens fall outside the provider's continuous
        # trading range in both raw and adjusted daily files. Preserve all
        # four reported prices. No exception for closes or current blocks.
        if self.market == "AShareETF" and end <= self.start:
            self.stats["historical_open_outside"] = self.stats.get(
                "historical_open_outside", 0
            ) + int(outside.sum())
        elif outside.any():
            raise ChartError("Invalid daily extremes")
        if np.any(active & ((lo > cl) | (hi < cl))):
            raise ChartError("Invalid daily extremes")
        turn[~np.isfinite(turn) | (turn < 0)] = np.nan
        if self.market == "AShareETF":
            # Active daily volume is positive. A zero daily rate without
            # outstanding shares is not a measured zero-percent turnover.
            turn[turn == 0] = np.nan
        data[~active, :-1] = np.nan
        self.stats["active_days"] += int(active.sum())
        return data

    def minutes(self, start, end, days):
        data = np.empty((self.n, end - start, len(COLS), 240), dtype="<f4")
        for i, name in enumerate(COLS):
            data[:, :, i, :] = self.field(
                "1minK_adjusted/" + name, start, end, minute=True
            ).transpose(2, 0, 1)
        op, hi, lo, cl, vol = data.transpose(2, 0, 1, 3)
        active = np.isfinite(days[:, :, 3].T)
        valid = valid_price((op, hi, lo, cl, vol)) & active[..., None]
        if not valid.any(axis=(0, 2)).all():
            raise ChartError("Empty minute session")
        # A zero-volume record with provider OHLC is real. Missing rows are gaps.
        self.stats["bars"] += int(valid.sum())
        self.stats["missing"] += int(active.sum() * 240 - valid.sum())
        self.stats["zero"] += int(((vol == 0) & valid).sum())
        self.stats["outside"] += int(
            (valid & ((lo > np.minimum(op, cl)) | (hi < np.maximum(op, cl)))).sum()
        )
        if self.stats["outside"]:
            raise ChartError("Invalid minute extremes")
        data.transpose(0, 1, 3, 2)[~valid] = np.nan
        return data
