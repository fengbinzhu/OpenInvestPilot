"""The exchange calendar and the wall clock have independent jobs."""

import os
import re
from bisect import bisect_left, bisect_right
from datetime import date, datetime, time, timedelta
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


def periodic(frequency):
    # Nd schedules use daily overlapping tranches in the engine.
    return (frequency or "").lower().partition(":")[0] in {
        "weekly",
        "monthly",
        "quarterly",
    }


def next_rebalance(market, frequency, start, *, venue=None, after=None):
    """First scheduled signal from the investment start, excluding settled days."""
    if not start or not periodic(frequency):
        return None
    from oip.engine.bundle import load

    load()
    from aqtrader.strategy.schedule import RebalanceSchedule

    try:
        rule = RebalanceSchedule.parse(frequency)
    except ValueError:
        return None  # Older display profiles can have a free-form frequency.
    if market.synthetic:
        sessions = market.calendar
    elif venue:
        sessions = sorted(market.calendars.get(venue, ()))
    else:
        sessions = sorted(set.intersection(*market.calendars.values()))
    begin = bisect_left(sessions, start.isoformat())
    i = max(begin, bisect_right(sessions, after.isoformat()) if after else 0)
    if not market.synthetic:
        i = max(i, bisect_left(sessions, local_now().date().isoformat()))
    for index in range(i, len(sessions)):
        today = date.fromisoformat(sessions[index])
        following = (
            date.fromisoformat(sessions[index + 1])
            if index + 1 < len(sessions)
            else None
        )
        if rule.anchor == "last" and not following:
            # The final row in a truncated calendar is not proof of a period end.
            return None
        previous = date.fromisoformat(sessions[index - 1]) if index > begin else None
        if rule.should_rebalance(
            today, day_index=index - begin, prev_dt=previous, next_dt=following
        ):
            return sessions[index]
    return None
