"""Reconcile two immutable publication links under the existing transaction."""

import json
from datetime import date, datetime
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
    market.markers = feeds.read_feeds()
    assert not await run()
    assert await run() == 1
    new = await ids()
    assert all(new[i] != original[i] for i in (0, 1)) and new[2] == original[2]
    c._candidate = None
    assert not await run() and not await run()
    assert attempts == [2, 2, 2]
