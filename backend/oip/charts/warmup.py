"""Snapshot indicator state at the minute cutoff for fast, stable recent pages."""

import numpy as np

from . import INTERVALS, MINUTES
from .feed import period_key


class Accumulator:
    """Vectorized across instruments. Suspensions leave the state untouched."""

    def __init__(self, n):
        self.count = np.zeros(n, dtype=np.int64)
        self.close = np.full((29, n), np.nan)
        self.volume = np.full((9, n), np.nan)
        self.fast = np.zeros(n)
        self.slow = np.zeros(n)
        self.dea = np.zeros(n)

    def add(self, c, v, columns=None):
        ix = np.flatnonzero((c > 0) & np.isfinite(c) & np.isfinite(v) & (v >= 0))
        if not len(ix):
            return
        price, volume = c[ix], v[ix]
        if columns is not None:
            ix = columns[ix]
        before = self.count[ix]
        self.close[before % 29, ix] = price
        self.volume[before % 9, ix] = volume
        self.count[ix] += 1
        for values, alpha in ((self.fast, 2 / 13), (self.slow, 2 / 27)):
            previous = values[ix]
            values[ix] = np.where(before, previous + alpha * (price - previous), price)
        self.dea[ix] += 0.2 * (self.fast[ix] - self.slow[ix] - self.dea[ix])

    def snapshot(self):
        # The sums for each window length let a new listing start with fewer observations.
        def sums(history):
            indices = (
                self.count[None, :] - np.arange(1, len(history) + 1)[:, None]
            ) % len(history)
            return np.cumsum(np.take_along_axis(history, indices, axis=0), axis=0)

        ema = np.stack((self.fast, self.slow, self.dea))
        ema[:, self.count == 0] = np.nan
        return np.vstack((sums(self.close), sums(self.volume), ema)).T


def daily_seeds(feed, states):
    carry = {
        frame: (np.full(feed.n, np.nan), np.zeros(feed.n)) for frame in ("1w", "1M")
    }
    for start in range(feed.daily_start, feed.start, 32):
        end = min(start + 32, feed.start)
        closes = feed.field("dailyK_adjusted/close", start, end)
        volume = feed.field("dailyK_adjusted/volume", start, end)
        active = feed.active(start, end)
        for i, day in enumerate(feed.days[start:end]):
            actual = np.rint(volume[i] * feed.factors[start + i])
            valid = (
                active[i]
                & (closes[i] > 0)
                & np.isfinite(closes[i])
                & np.isfinite(actual)
            )
            states["1d"].add(np.where(valid, closes[i], np.nan), actual)
            for frame, (last, total) in carry.items():
                last[valid] = closes[i, valid]
                total[valid] += actual[valid]
                if period_key(day, frame) != period_key(
                    feed.days[start + i + 1], frame
                ):
                    states[frame].add(last, total)
                    last.fill(np.nan)
                    total.fill(0)


def minute_sessions(feed):
    """Each symbol gets up to 104 of its own sessions (416 hourly closes)."""
    if not feed.start:
        return
    active = feed.active(0, feed.start)
    left = np.where(feed.stop > feed.start, 104, 0)
    for day in reversed(range(feed.start)):
        mask = active[day] & (left > 0)
        if mask.any():
            yield day, np.flatnonzero(mask)
            left[mask] -= 1


def minute_seeds(feed, states):
    # Plan against cheap daily status first. Read older minute data only
    # for instruments whose history was interrupted by a trading halt.
    for day, columns in reversed(list(minute_sessions(feed))):

        def minute(name, day=day, columns=columns):
            return feed.field(
                "1minK_adjusted/" + name, day, day + 1, minute=True, columns=columns
            )[0]

        c = minute("close")
        v = minute("volume")
        valid = (c > 0) & np.isfinite(c) & np.isfinite(v) & (v >= 0)
        c[~valid] = np.nan
        actual = np.where(valid, np.rint(v * feed.factors[day, columns]), 0.0)
        for key, span in MINUTES.items():
            state = states[key]
            if span == 1:
                for price, amount in zip(c, actual, strict=True):
                    state.add(price, amount, columns)
            else:
                for i in range(0, 240, span):
                    present = valid[i : i + span]
                    last = span - 1 - np.argmax(present[::-1], axis=0)
                    price = np.take_along_axis(c[i : i + span], last[None, :], axis=0)[
                        0
                    ]
                    state.add(price, actual[i : i + span].sum(axis=0), columns)


def seed(feed):
    states = {k: Accumulator(feed.n) for k in INTERVALS}
    daily_seeds(feed, states)
    minute_seeds(feed, states)
    return np.stack([v.snapshot() for v in states.values()], axis=1)
