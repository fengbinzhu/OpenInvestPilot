"""The exchange calendar and the wall clock have independent jobs."""

import os
import re
from bisect import bisect_right
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Asia/Shanghai")


def local_now():
    return datetime.now(ZONE)


def publish_time():
    value = os.getenv("OIP_PUBLISH_TIME", "19:30")
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError("Invalid OIP_PUBLISH_TIME, expected HH:MM")
    return time.fromisoformat(value)


def poll_delay():
    interval = float(os.getenv("OIP_WATCH_SECONDS", "180"))
    now = local_now()
    opening = datetime.combine(now.date(), publish_time(), ZONE)
    wait = (opening - now).total_seconds()
    return min(wait, interval) if wait > 0 else interval


def due(market):
    """A delayed data feed must not decide what day the publisher *expects*."""
    now = local_now()
    cutoff = now.date()
    if now.time() < publish_time():
        cutoff -= timedelta(days=1)
    limit = min(cutoff.isoformat(), market.cap or cutoff.isoformat())
    # Market.calendar is sorted and includes future and still-missing sessions.
    index = bisect_right(market.calendar, limit)
    return market.calendar[index - 1] if index else None


def next_investment(market, published):
    # In a synthetic replay the published day is the simulated wall clock.
    anchor = published if market.synthetic else max(published, local_now().date())
    sessions = (
        market.calendar
        if market.synthetic
        else sorted(set.intersection(*market.calendars.values()))
    )
    day = next((d for d in sessions if d > anchor.isoformat()), None)
    if day:
        return day, False
    return (anchor + timedelta(days=1)).isoformat(), True
