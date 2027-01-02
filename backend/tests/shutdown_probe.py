"""Process-level service loop harness. No network, mail delivery or real model."""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

from oip import runtime, shutdown

role, mode = sys.argv[1:]
active = mode == "busy"
root = Path(tempfile.mkdtemp())
os.environ.update(
    DATABASE_URL="sqlite+aiosqlite:///" + str(root / "test.db"),
    OIP_DB_HOST="",
    OIP_TIMEOUT="45",
    OIP_STRATEGY_DIR=str(root),
    OIP_ENV="test",
)
runtime.setup = lambda *_: None
calls = 0


def ready():
    global calls
    calls += 1
    if calls > 1:
        raise RuntimeError("extra work")
    print("ready", flush=True)


async def step(*args, **kwargs):
    ready()
    if active:
        await asyncio.sleep(0.4 if role == "mail" else 60)
    return False


if role == "worker":
    from oip import spool

    spool.IN = root / "in"
    spool.OUT = root / "out"
    spool.IN.mkdir()
    spool.OUT.mkdir()
    if active:
        request = spool.IN / "request.json"
        request.write_text(
            json.dumps({"args": {"job_id": "dummy"}, "timeout": 45, "id": "dummy"})
        )
        spawn = spool.subprocess.Popen

        def slow(*args, **kw):
            proc = spawn([sys.executable, "-c", "import time;time.sleep(60)"], **kw)
            ready()
            return proc

        spool.subprocess.Popen = slow
        spool.environment = dict
    else:
        spool.beat = lambda role: ready() if not calls else None
    spool.serve()
    assert not (spool.OUT / "busy").exists()
    if active:
        assert request.exists() and not (spool.OUT / "status").exists()
elif role == "queue":
    from oip import worker
    from oip.api import purge

    async def noop():
        pass

    purge.retry = noop
    worker.once = step
    worker.initialize_accounts = noop
    shutdown.run(worker.poll())
elif role == "evolve":
    from oip import evolve

    evolve.once = step
    shutdown.run(evolve.poll())
elif role == "daily":
    from oip import daily

    daily.process = step
    sys.argv = ["daily", "watch"]
    shutdown.run(daily.main())
elif role == "backup":
    from scripts import online_backup

    online_backup.cycle = step
    shutdown.run(online_backup.main())
elif role == "mail":
    from oip import mail
    from oip.db import Base, engine

    async def watch():
        async with engine.begin() as db:
            await db.run_sync(Base.metadata.create_all)
        mail.mail_enabled = lambda: True
        mail.send_one = step
        await mail.watch()
        await engine.dispose()

    shutdown.run(watch(), grace=7)
else:
    raise ValueError
assert calls == 1 and shutdown.requested()
print("exited", flush=True)
