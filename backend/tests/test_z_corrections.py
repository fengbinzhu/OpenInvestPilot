"""Reconcile two immutable publication links under the existing transaction."""

import asyncio
import json
from collections import Counter
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from oip import corrections as c
from oip import daily
from oip.data import feeds
from oip.db import (
    Close,
    DailyState,
    Paper,
    Project,
    Session,
    Shared,
    User,
    Version,
    uid,
)

DAY = date(2026, 12, 31)
SAT = datetime(2027, 1, 2, 10)


@pytest.fixture
def sources(tmp_path, monkeypatch):
    monkeypatch.setenv("OIP_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(c.calendar_clock, "local_now", lambda: SAT)
    monkeypatch.setattr(c, "_candidate", None)

    def write(name, week="2026-12-18", built="2026-12-31T18:30:00"):
        p = feeds.manifest(name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps(
                {"last_date": DAY.isoformat(), "last_week": week, "built_at": built}
            )
        )
        cal = feeds.calendar_path(name)
        cal.parent.mkdir(exist_ok=True)
        cal.write_text("date\\n2026-12-31\\n")

    for m in c.MARKETS:
        write(m)
    return write


def test_wait_for_both_and_stability(sources, monkeypatch):
    old = c.revision(feeds.read_feeds(), DAY)[0]

    def poll():
        return c.stable(DAY, feeds.read_feeds(), old)

    assert not poll()
    sources("AShare", DAY.isoformat(), "2027-01-02T08:32:03")
    assert not poll()
    sources("AShareETF", DAY.isoformat(), "2027-01-02T09:02:38")
    assert not poll() and not poll()
    before = c._candidate
    sources("AShare", DAY.isoformat(), "2027-01-02T09:04:00")
    assert not poll() and c._candidate[0] != before[0]
    first = feeds.manifest("AShare")
    original = first.read_bytes()
    first.write_text('{"last_date":"2026-12-31"}')
    assert not poll() and c._candidate is None
    first.write_bytes(original)
    assert not poll()
    before = c._candidate
    assert not poll() and c._candidate == before
    monkeypatch.setattr(c, "monotonic", lambda: c._candidate[1] + 181)
    assert poll()[1]
    monkeypatch.setattr(
        c.calendar_clock, "local_now", lambda: SAT.replace(hour=18, minute=21)
    )
    assert c.blocked()


async def test_correction_atomic_retry_paper_and_restart(
    sources, monkeypatch, tmp_path
):
    monkeypatch.setenv("OIP_STRATEGY_DIR", str(tmp_path))
    monkeypatch.setattr(c, "STABLE_SECONDS", 0)
    old = c.revision(feeds.read_feeds(), DAY)[0]
    clock = [SAT]
    monkeypatch.setattr(c, "now", lambda: clock[0])
    pid = uid()
    owner = uid()
    links = []
    async with Session.begin() as db:
        await db.merge(DailyState(id=1, asof=DAY, pending=None))
        db.add(daily.log(DAY, old, 0))
        db.add(User(id=owner, username=uid(), password_hash=""))
        for weekly in (True, True, False):
            sid = uid()
            db.add(Project(id=sid, name=sid, official=not links))
            await db.flush()
            folder = tmp_path / sid
            folder.mkdir()
            (folder / "strategy.py").write_text("wk_example" if weekly else "close")
            v = Version(
                id=uid(),
                strategy_id=sid,
                kind="time",
                code_ref=sid,
                digest="demo",
                pool=[],
                params={},
                limits={},
            )
            db.add(v)
            await db.flush()
            close = Close(
                id=uid(),
                version_id=v.id,
                day=DAY,
                series_ref=sid,
                cash=10,
                metrics={},
                snapshot={},
                signal={},
            )
            db.add(close)
            await db.flush()
            if len(links) == 1:
                db.add(
                    Paper(
                        id=pid,
                        owner=owner,
                        version_id=v.id,
                        start=DAY,
                        initial_cash=10,
                        close_id=close.id,
                    )
                )
            else:
                db.add(Shared(version_id=v.id, close_id=close.id))
            links.append((v, close.id))
    for name in c.MARKETS:
        sources(name, DAY.isoformat(), "2027-01-02T09:04:00")
    market = SimpleNamespace(
        synthetic=False, last=DAY.isoformat(), markers=feeds.read_feeds()
    )
    plans = [
        (v, DAY.isoformat(), 10, pid if i == 1 else None)
        for i, (v, _) in enumerate(links)
    ]

    async def run():
        return await c.correct(market, DAY, plans[::2], plans[1:2])

    async def ids():
        async with Session() as db:
            assert (await db.get(DailyState, 1)).asof == DAY
            return [
                (
                    await db.get(Paper, pid) if i == 1 else await db.get(Shared, v.id)
                ).close_id
                for i, (v, _) in enumerate(links)
            ]

    attempts = []

    async def project(batch, items, day, closes, out):
        attempts.append(len(items))
        for v, _, _, paper in items:
            out.append((paper, v.id, v.id))
            closes[v.id] = Close(
                id=uid(),
                version_id=v.id,
                day=day,
                series_ref=uid(),
                cash=10,
                metrics={},
                signal={},
                snapshot={"market_sha256": batch.stamp},
            )
        if len(attempts) == 1:
            batch.failed["demo"] = "retry"
        if len(attempts) == 2:
            sources("AShare", DAY.isoformat(), "2027-01-02T09:10:00")

    monkeypatch.setattr(daily.Batch, "project", project)
    monkeypatch.setattr(
        daily, "rebalanced", lambda *a, **kw: pytest.fail("duplicate notification")
    )
    original = await ids()
    assert not await run()
    for _ in range(2):
        with pytest.raises(RuntimeError):
            await run()
        assert await ids() == original and await c.previous(DAY) == old
        clock[0] += timedelta(minutes=3)
    market.markers = feeds.read_feeds()
    assert not await run()
    assert await run() == 1
    new = await ids()
    assert all(new[i] != original[i] for i in (0, 1)) and new[2] == original[2]
    c._candidate = None
    assert not await run() and not await run()
    assert attempts == [1, 1, 1, 1]


@pytest.fixture
async def weekly_accounts(sources, monkeypatch, tmp_path):
    monkeypatch.setenv("OIP_STRATEGY_DIR", str(tmp_path))
    monkeypatch.setenv("OIP_WATCH_SECONDS", "180")
    monkeypatch.setattr(c, "STABLE_SECONDS", 0)
    clock = [SAT]
    monkeypatch.setattr(c, "now", lambda: clock[0])
    old = c.revision(feeds.read_feeds(), DAY)[0]
    owner = uid()
    plans = []
    original = []
    async with Session.begin() as db:
        await db.merge(DailyState(id=1, asof=DAY, pending=None))
        db.add(daily.log(DAY, old, 0))
        db.add(User(id=owner, username=uid(), password_hash=""))
        for i in range(5):
            sid = uid()
            db.add(Project(id=sid, name=sid, official=i < 2, community=i == 2))
            await db.flush()
            folder = tmp_path / sid
            folder.mkdir()
            (folder / "strategy.py").write_text("wk_example")
            v = Version(
                id=uid(),
                strategy_id=sid,
                kind="time",
                code_ref=sid,
                digest="demo",
                pool=[],
                params={},
                limits={},
            )
            db.add(v)
            await db.flush()
            initial = Close(
                id=uid(),
                version_id=v.id,
                day=DAY,
                series_ref=uid(),
                cash=10,
                metrics={},
                snapshot={},
                signal={},
            )
            db.add(initial)
            await db.flush()
            account = uid() if i >= 3 else None
            if account:
                db.add(
                    Paper(
                        id=account,
                        owner=owner,
                        version_id=v.id,
                        start=DAY,
                        initial_cash=10,
                        close_id=initial.id,
                    )
                )
            else:
                db.add(Shared(version_id=v.id, close_id=initial.id))
            plans.append((v, DAY.isoformat(), 10, account))
            original.append(initial.id)
    for name in c.MARKETS:
        sources(name, DAY.isoformat(), "2027-01-02T09:04:00")
    market = SimpleNamespace(
        synthetic=False, last=DAY.isoformat(), markers=feeds.read_feeds()
    )
    calls = Counter()
    failing = set()
    indices = {p[0].id: i for i, p in enumerate(plans)}

    def prepare(v, *args):
        i = indices[v.id]
        calls[i] += 1
        if i in failing:
            raise ValueError("calculation failed")
        return args[-1]

    def series(stamp, day):
        return SimpleNamespace(
            curve=[{"date": day.isoformat()}],
            close=lambda v, d: Close(
                id=uid(),
                version_id=v.id,
                day=d,
                series_ref=uid(),
                cash=10,
                metrics={},
                signal={"asof": d.isoformat()},
                snapshot={"synthetic": False, "market_sha256": stamp},
            ),
        )

    monkeypatch.setattr(daily, "prepare", prepare)
    monkeypatch.setattr(daily, "Series", series)
    monkeypatch.setattr(
        daily, "rebalanced", lambda *a, **kw: pytest.fail("unexpected notification")
    )

    # Exercise watch routing too: an errored paper must not trigger an
    # ordinary full-day replay on the next tick.
    market.cap = None
    monkeypatch.setattr(daily, "Market", lambda **kwargs: market)
    monkeypatch.setattr(daily, "due", lambda m: m.last)

    async def current_plans(only_accounts):
        async with Session() as db:
            return await db.get(DailyState, 1), plans[:3], plans[3:]

    monkeypatch.setattr(daily, "plans", current_plans)

    async def run():
        return await daily.replay(None, None, False, False, True)

    async def ids():
        async with Session() as db:
            state = await db.get(DailyState, 1)
            assert state.asof == DAY and not state.pending
            current = []
            for v, _, _, account in plans:
                if account:
                    obj = await db.get(Paper, account)
                    assert (
                        obj.error is None
                        and obj.start == DAY
                        and obj.initial_cash == 10
                    )
                else:
                    obj = await db.get(Shared, v.id)
                current.append(obj.close_id)
            return current

    def advance(seconds):
        clock[0] += timedelta(seconds=seconds)

    assert not await run()
    return SimpleNamespace(
        run=run,
        ids=ids,
        advance=advance,
        original=original,
        old=old,
        calls=calls,
        failing=failing,
        plans=plans,
        market=market,
    )


async def test_official_bundle_atomic_then_retry_only_stale_accounts(weekly_accounts):
    w = weekly_accounts
    w.failing.update([1, 3, 4])
    with pytest.raises(RuntimeError, match="Incomplete correction"):
        await w.run()
    assert await w.ids() == w.original and await c.previous(DAY) == w.old
    assert w.calls == {0: 1, 1: 1}
    w.failing.remove(1)
    w.advance(179)
    assert not await w.run() and w.calls == {0: 1, 1: 1}
    w.advance(1)
    assert await w.run() == 1
    current = await w.ids()
    assert all(current[i] != w.original[i] for i in range(3))
    assert current[3:] == w.original[3:]
    assert w.calls == {0: 2, 1: 2, 2: 1, 3: 1, 4: 1}
    assert not await daily.behind(DAY, w.plans[:3], w.plans[3:])
    marker = await c.previous(DAY)
    assert marker != w.old
    c._candidate = None
    w.failing.remove(3)
    w.advance(179)
    assert not await w.run() and w.calls[3] == 1 and w.calls[4] == 1
    w.advance(1)
    assert await w.run() == 1
    first = await w.ids()
    assert (
        first[:3] == current[:3] and first[3] != current[3] and first[4] == current[4]
    )
    for delay, attempt in [(360, 2), (720, 3), (1440, 4), (2880, 5), (3600, 6)]:
        w.advance(delay - 1)
        assert not await w.run() and w.calls[4] == attempt
        w.advance(1)
        assert not await w.run() and w.calls[4] == attempt + 1
        assert await w.ids() == first
    w.advance(3600)
    w.failing.clear()
    assert await w.run() == 1
    final = await w.ids()
    assert final[:4] == first[:4] and final[4] != first[4]
    w.advance(7200)
    assert not await w.run() and await c.previous(DAY) == marker
    assert w.calls == {0: 2, 1: 2, 2: 1, 3: 2, 4: 8}


async def test_resume_between_official_commit_and_simulation(
    weekly_accounts, monkeypatch
):
    w = weekly_accounts

    async def interrupt(*args):
        current = await w.ids()
        assert all(current[i] != w.original[i] for i in (0, 1))
        assert current[2:] == w.original[2:]
        raise asyncio.CancelledError

    with monkeypatch.context() as m:
        m.setattr(c, "publish_dependents", interrupt)
        with pytest.raises(asyncio.CancelledError):
            await w.run()
    c._candidate = None
    assert await w.run() == 1
    assert w.calls == dict.fromkeys(range(5), 1)
    assert all(a != b for a, b in zip(await w.ids(), w.original, strict=True))
    assert not await w.run()


async def test_retry_ignores_frozen_accounts_and_one_sided_feed_updates(
    weekly_accounts, sources
):
    w = weekly_accounts
    w.failing.update([2, 3])
    assert await w.run() == 1
    first = await w.ids()
    assert first[4] != w.original[4] and first[2:4] == w.original[2:4]
    async with Session.begin() as db:
        paper = await db.get(Paper, w.plans[3][3])
        paper.frozen = True
    w.advance(180)
    assert not await w.run()
    assert w.calls[3] == 1 and w.calls[2] == 2
    w.failing.clear()
    w.advance(360)
    before = w.market.markers
    sources("AShare", DAY.isoformat(), "2027-01-02T09:15:00")
    w.market.markers = feeds.read_feeds()
    assert not await w.run() and await w.ids() == first
    assert w.calls == {0: 1, 1: 1, 2: 2, 3: 1, 4: 1}
    assert await c.ready_retries(DAY, feeds.stamp(before), w.plans) == w.plans[2:4]
    assert not await c.ready_retries(DAY, feeds.stamp(w.market.markers), w.plans)


@pytest.fixture
async def weekday_accounts(weekly_accounts, sources, monkeypatch):
    w = weekly_accounts
    # Change both daily feeds but keep the previously published weekly horizon.
    for name in c.MARKETS:
        sources(name, built="2026-12-31T20:10:00")
    w.market.markers = feeds.read_feeds()
    monkeypatch.setattr(
        c.calendar_clock, "local_now", lambda: datetime(2026, 12, 31, 21)
    )
    monkeypatch.setattr(
        c, "uses_weekly", lambda _: pytest.fail("weekday filtered by weekly usage")
    )
    assert not await w.run() and not w.calls
    return w


@pytest.mark.parametrize("failed", [2, 3], ids=["community", "paper"])
async def test_weekday_publish_then_retry_one_after_restart(weekday_accounts, failed):
    w = weekday_accounts
    w.failing.add(failed)
    assert await w.run() == 1
    first = await w.ids()
    assert [i for i in range(5) if first[i] == w.original[i]] == [failed]
    marker = await c.previous(DAY)
    assert marker == c.revision(w.market.markers, DAY)[0] != w.old
    assert w.calls == dict.fromkeys(range(5), 1)
    assert not await daily.behind(DAY, w.plans[:3], w.plans[3:])
    c._candidate = None
    w.advance(179)
    assert not await w.run() and w.calls[failed] == 1
    w.advance(1)
    assert not await w.run() and await w.ids() == first
    assert w.calls[failed] == 2
    w.failing.clear()
    c._candidate = None
    w.advance(359)
    assert not await w.run()
    w.advance(1)
    assert await w.run() == 1
    current = await w.ids()
    assert [i for i in range(5) if first[i] != current[i]] == [failed]
    w.advance(7200)
    assert not await w.run() and await c.previous(DAY) == marker
    assert w.calls == {i: 3 if i == failed else 1 for i in range(5)}


async def test_weekday_official_backoff_survives_restart_and_caps(
    weekday_accounts, monkeypatch
):
    w = weekday_accounts
    monkeypatch.setenv("OIP_WATCH_SECONDS", "30")
    w.failing.add(1)
    for attempt, seconds in enumerate((180, 360, 720, 1440, 2880, 3600, 3600), 1):
        with pytest.raises(RuntimeError, match="Incomplete correction"):
            await w.run()
        assert await c.previous(DAY) == w.old and await w.ids() == w.original
        assert w.calls == {0: attempt, 1: attempt}
        # Recreate the process-local observation window. The schedule itself
        # must come from the database, including the time before this restart.
        w.advance(60)
        c._candidate = None
        assert not await w.run()
        w.advance(seconds - 61)
        assert not await w.run() and w.calls == {0: attempt, 1: attempt}
        w.advance(1)
    w.failing.clear()
    assert await w.run() == 1
    assert all(a != b for a, b in zip(await w.ids(), w.original, strict=True))
    assert await c.previous(DAY) != w.old
    w.advance(7200)
    c._candidate = None
    assert not await w.run()
    assert w.calls == {0: 8, 1: 8, 2: 1, 3: 1, 4: 1}


async def test_weekday_new_revision_starts_fresh_backoff(weekday_accounts, sources):
    w = weekday_accounts
    w.failing.add(0)
    for attempt in range(2):
        with pytest.raises(RuntimeError, match="Incomplete correction"):
            await w.run()
        if not attempt:
            w.advance(180)
    for name in c.MARKETS:
        sources(name, built="2026-12-31T20:21:00")
        w.market.markers = feeds.read_feeds()
        assert not await w.run()
    assert w.calls == {0: 2, 1: 2}
    with pytest.raises(RuntimeError, match="Incomplete correction"):
        await w.run()
    assert await w.ids() == w.original
    w.failing.clear()
    w.advance(179)
    assert not await w.run() and w.calls == {0: 3, 1: 3}
    w.advance(1)
    assert await w.run() == 1 and w.calls == {0: 4, 1: 4, 2: 1, 3: 1, 4: 1}
    assert await c.previous(DAY) == c.revision(w.market.markers, DAY)[0]


async def test_weekday_restart_between_phases(weekday_accounts, monkeypatch):
    w = weekday_accounts

    async def interrupt(*args):
        raise asyncio.CancelledError

    with monkeypatch.context() as m:
        m.setattr(c, "publish_dependents", interrupt)
        with pytest.raises(asyncio.CancelledError):
            await w.run()
    original_commit = await w.ids()
    assert original_commit[2:] == w.original[2:] and w.calls == {0: 1, 1: 1}
    c._candidate = None
    assert await w.run() == 1
    assert (await w.ids())[:2] == original_commit[:2]
    assert w.calls == dict.fromkeys(range(5), 1)
    assert not await w.run()
