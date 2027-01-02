"""Kill real reserving processes and race separate DB clients on both test dialects."""

import asyncio
import os
import sys
from contextlib import asynccontextmanager
from datetime import timedelta

import pytest
from oip.ai import credits, settings
from oip.app import app
from oip.config import ROOT
from oip.db import CreditEntry, PlatformUse, Session, engine, now
from sqlalchemy import select, update
from test_models_credits import MESSAGES, balance, create_user


async def participant():
    # This process inherits the disposable fixture DB, never a URL on argv.
    action = sys.stdin.readline().strip()
    if action == "recover":
        print("ready", flush=True)
        assert sys.stdin.readline().strip() == "go"
        print(await credits.recover(), flush=True)
        await engine.dispose()
    else:
        owner = sys.stdin.readline().strip()
        await credits.reserve(owner, "test", MESSAGES, action)
        print("reserved", flush=True)
        await asyncio.Event().wait()


@asynccontextmanager
async def child(action, owner=""):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "backend"))
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        __file__,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=env,
    )
    try:
        proc.stdin.write((action + "\n" + (owner + "\n" if owner else "")).encode())
        ready = await asyncio.wait_for(proc.stdout.readline(), 20)
        assert ready.strip() == (b"reserved" if owner else b"ready")
        yield proc
    finally:
        if proc.returncode is None:
            proc.kill()
        await proc.wait()


async def use_for(owner):
    async with Session() as db:
        return (await db.scalars(select(PlatformUse).filter_by(owner=owner))).one()


async def age(ident, seconds):
    async with Session.begin() as db:
        await db.execute(
            update(PlatformUse)
            .where(PlatformUse.id == ident)
            .values(created=now() - timedelta(seconds=seconds))
        )


async def check_refund(use):
    assert await balance(use.owner) == 20_000
    row = await use_for(use.owner)
    assert row.status == "interrupted_timeout" and row.charged == 0
    async with Session() as db:
        entries = await db.scalars(
            select(CreditEntry).filter_by(use_id=use.id).order_by(CreditEntry.id)
        )
        assert [(e.reason, e.delta, e.balance) for e in entries] == [
            ("reserve", -use.reserved, 20_000 - use.reserved),
            ("timeout_refund", use.reserved, 20_000),
        ]


@pytest.mark.parametrize("purpose", ["chat", "evolve"])
async def test_crash_and_racing_sweepers(monkeypatch, purpose):
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    owner = await create_user()
    async with child(purpose, owner) as worker:
        row = await use_for(owner)
        assert row.status == "running" and row.reserved > 0
        assert await balance(owner) == 20_000 - row.reserved
    assert worker.returncode != 0
    # Restart alone does not prove the call was abandoned.
    assert await credits.recover() == 0
    await age(row.id, settings.EVOLVE_SECONDS + credits.GRACE_SECONDS + 1)
    # A different configuration must not lose the original token reservation.
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "0")
    monkeypatch.setenv("OIP_AI_TOKENS_PER_CREDIT", "7")
    async with child("recover") as a, child("recover") as b:
        for proc in (a, b):
            proc.stdin.write(b"go\n")
        counts = await asyncio.wait_for(
            asyncio.gather(a.stdout.readline(), b.stdout.readline(), credits.recover()),
            20,
        )
        assert sorted(map(int, counts)) == [0, 0, 1]
        assert await a.wait() == await b.wait() == 0
    await check_refund(row)
    late = credits.Ticket(row.id, owner, 100, 500)
    await asyncio.gather(
        credits.settle(late, {"input": 8000, "output": 2000}, True),
        credits.settle(late, {}, False),
        credits.recover(),
    )
    await check_refund(row)


async def test_api_startup_and_periodic_recovery(monkeypatch):
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    chat, run = await create_user(), await create_user()
    initial = await credits.reserve(chat, "test", MESSAGES, "repair")
    job = await credits.reserve(run, "test", MESSAGES, "evolve")
    first, second = await use_for(chat), await use_for(run)
    delay = settings.CHAT_SECONDS + credits.GRACE_SECONDS + 10
    await age(initial.id, delay)
    await age(job.id, delay)
    monkeypatch.setattr(credits, "SWEEP_SECONDS", 0.03)
    receive, send = asyncio.Queue(), asyncio.Queue()
    await receive.put({"type": "lifespan.startup"})
    task = asyncio.create_task(
        app({"type": "lifespan", "asgi": {"version": "3.0"}}, receive.get, send.put)
    )
    try:
        assert (await asyncio.wait_for(send.get(), 10))[
            "type"
        ] == "lifespan.startup.complete"
        await check_refund(first)
        assert (await use_for(run)).status == "running"
        assert await balance(run) == 20_000 - second.reserved
        await age(job.id, settings.EVOLVE_SECONDS + credits.GRACE_SECONDS + 1)
        async with asyncio.timeout(10):
            while (await use_for(run)).status == "running":
                await asyncio.sleep(0.02)
        await check_refund(second)
    finally:
        await receive.put({"type": "lifespan.shutdown"})
        await asyncio.wait_for(task, 10)
    assert (await send.get())["type"] == "lifespan.shutdown.complete"


@pytest.mark.parametrize(
    ("purpose", "limit"),
    [
        ("chat", settings.CHAT_SECONDS),
        ("repair", settings.CHAT_SECONDS),
        ("evolve", settings.EVOLVE_SECONDS),
    ],
)
async def test_not_due_and_normal_settlement_win(monkeypatch, purpose, limit):
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    owner = await create_user()
    ticket = await credits.reserve(owner, "test", MESSAGES, purpose)
    row = await use_for(owner)
    cutoff = row.created + timedelta(seconds=limit + credits.GRACE_SECONDS)
    monkeypatch.setattr(credits, "now", lambda: cutoff)
    assert await credits.recover() == 0
    assert await balance(owner) == 20_000 - row.reserved
    assert (await use_for(owner)).status == "running"
    await credits.settle(ticket, {"input": 30, "bytes": 5, "output": 5}, False)
    # A worker that selected the row before settlement must re-check under lock.
    assert not await credits._refund_expired(
        row.id, owner, cutoff + timedelta(seconds=1)
    )
    assert await balance(owner) == 19_965
    assert (await use_for(owner)).status == "interrupted"


async def test_unbilled_timeout_closes_without_creating_credit(monkeypatch):
    owner = await create_user()
    call = await credits.reserve(owner, "test", MESSAGES, "chat")
    assert call.output_limit is None
    await age(call.id, settings.CHAT_SECONDS + credits.GRACE_SECONDS + 1)
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    assert await credits.recover() == 1
    assert await balance(owner) is None
    assert (await use_for(owner)).status == "interrupted_timeout"
    async with Session() as db:
        assert not await db.scalar(select(CreditEntry.id).filter_by(owner=owner))


if __name__ == "__main__":
    asyncio.run(participant())
