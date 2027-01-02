"""Exercise real signals against each process and the durable queue contract."""

import asyncio
import sys
from pathlib import Path

import pytest
from oip import backtests, shutdown, worker
from oip.db import BacktestUse, Job, Session, User, uid
from sqlalchemy import select


@pytest.mark.parametrize(
    "role", ["worker", "queue", "daily", "mail", "backup", "evolve"]
)
@pytest.mark.parametrize("mode", ["idle", "busy"])
async def test_sigterm(tmp_path, role, mode):
    import os

    env = {**os.environ, "TMPDIR": str(tmp_path)}
    env.pop("OIP_TEST_DATABASE_URL", None)
    script = Path(__file__).with_name("shutdown_probe.py")
    env["PYTHONPATH"] = os.pathsep.join(
        (str(script.parents[1]), str(script.parents[2]))
    )
    p = await asyncio.create_subprocess_exec(
        sys.executable,
        str(script),
        role,
        mode,
        cwd=script.parents[2],
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=env,
    )
    try:
        assert await asyncio.wait_for(p.stdout.readline(), 25) == b"ready\n"
        p.terminate()
        out, _ = await asyncio.wait_for(p.communicate(), 9)
        assert p.returncode == 0 and out.strip() == b"exited"
    finally:
        if p.returncode is None:
            p.kill()
            await p.wait()


async def test_requeue_original_admission(monkeypatch):
    owner = uid()
    job = Job(owner=owner, kind="generate", inputs={})
    async with Session.begin() as db:
        db.add(User(id=owner, username=uid(), password_hash=""))
        await db.flush()
        assert not await backtests.admit(db, job)

    async def cancel(task):
        assert task.id == job.id
        raise asyncio.CancelledError

    monkeypatch.setattr(worker, "generate", cancel)
    with monkeypatch.context() as patch:
        patch.setattr(shutdown, "requested", lambda: True)

        async def claimed(timeout):
            async with Session.begin() as db:
                current = await db.get(Job, job.id)
                current.status = "running"
            return current, None

        patch.setattr(worker, "claim", claimed)
        with pytest.raises(asyncio.CancelledError):
            await worker.once()
    async with Session.begin() as db:
        retry = await db.get(Job, job.id)
        assert retry.status == "queued" and retry.slot is None
        assert list(
            await db.scalars(select(BacktestUse.id).filter_by(owner=owner))
        ) == [job.id]
        retry.status = "cancelled"


async def test_waiting_for_other_publisher_can_stop(tmp_path, monkeypatch):
    from filelock import FileLock
    from oip import daily

    monkeypatch.setattr(daily, "strategy_dir", lambda: tmp_path)

    async def stop(delay):
        monkeypatch.setattr(shutdown, "requested", lambda: True)

    monkeypatch.setattr(shutdown, "pause", stop)
    with FileLock(str(tmp_path / ".daily.lock"), timeout=0):
        assert await asyncio.wait_for(daily.process(only_accounts=True), timeout=2) == 0
