"""Exercise the same file transport used by the networkless compute service."""

import asyncio
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from oip import spool, worker
from oip.config import ROOT
from oip.isolation import environment
from oip.strategy import fingerprint


@pytest.fixture
def offline(tmp_path, monkeypatch):
    inbox, outbox = tmp_path / "inbox", tmp_path / "outbox"
    inbox.mkdir()
    outbox.mkdir()
    monkeypatch.setattr(spool, "IN", inbox)
    monkeypatch.setattr(spool, "OUT", outbox)
    monkeypatch.setenv("OIP_DISPATCH", "offline")
    source = tmp_path / "strategy"
    shutil.copytree(ROOT / "backend/examples/trend", source)
    (source / "extra.txt").write_text("not a strategy file")
    (tmp_path / "other").mkdir()
    (tmp_path / "other/strategy.py").write_text("# another strategy")
    return {
        "path": str(source),
        "job_id": "example",
        "digest": fingerprint(source),
        "params": {"window": 3},
        "locked": True,
        "start": "2025-03-03",
        "end": "2025-03-21",
    }


@pytest.fixture
def service(offline, tmp_path):
    env = environment()
    assert not any(
        k in env for k in ("OIP_SECRET_KEY", "OIP_AI_KEY", "OIP_DB_PASSWORD")
    )
    env.update(
        OIP_STRATEGY_DIR=str(spool.OUT),
        OIP_LOG_DIR=str(tmp_path / "logs"),
        OIP_TIMEOUT="60",
        OIP_OFFLINE="1",
    )
    server = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "from pathlib import Path; from oip import spool; "
                "spool.IN=Path('inbox').resolve(); spool.OUT=Path('outbox').resolve(); "
                "spool.serve()"
            ),
        ],
        env=env,
        cwd=tmp_path,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        yield server
        assert server.poll() is None
    finally:
        server.terminate()
        server.wait(timeout=10)


async def wait_for(predicate, service):
    async with asyncio.timeout(10):
        while not predicate():
            assert service.poll() is None
            await asyncio.sleep(0.02)


async def test_one_version_at_a_time_and_redacted_files(offline, service):
    root = Path(offline["path"])
    for daily in (False, True):
        job = f"test{daily}"
        args = dict(offline, job_id=job, daily=daily)
        task = asyncio.create_task(worker.compute(args, 45, job))
        request = spool.IN / "request.json"
        await wait_for(request.exists, service)
        body = json.loads(request.read_text())
        token = body["args"]["job_id"]
        assert token != job and body["args"]["path"] == str(spool.IN)
        assert str(root) not in request.read_text()
        assert {p.name for p in spool.IN.iterdir()} == {
            *spool.INPUTS,
            "request.json",
            ".lock",
        }
        assert fingerprint(spool.IN) == offline["digest"]
        await asyncio.wait_for(task, 50)
        assert set(spool.IN.iterdir()) == {spool.IN / ".lock"}
        assert list((spool.OUT / "runs").iterdir()) == [spool.OUT / "runs" / token]
        output = root / "runs" / job
        assert {file.name for file in output.iterdir()} == set(spool.RESULTS) | (
            {"ledger.json"} if daily else set()
        )
        assert json.loads((output / "inputs.json").read_text())["params"] == {}
        assert (
            json.loads((output / "curve.json").read_text())[-1]["date"]
            == offline["end"]
        )
        if daily:
            ledger = json.loads((output / "ledger.json").read_text())
            assert ledger[offline["end"]]["signal"]["asof"] == offline["end"]


async def test_cancellation_stops_running_child_and_clears_inbox(offline, service):
    task = asyncio.create_task(worker.compute(offline, 60, "example"))
    busy = spool.OUT / "busy"
    await wait_for(busy.exists, service)
    t = time.monotonic()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await wait_for(lambda: not busy.exists(), service)
    assert time.monotonic() - t < 5
    assert json.loads((spool.OUT / "status").read_text())["error"] == "timeout"
    assert not (Path(offline["path"]) / "runs").exists()
    assert set(spool.IN.iterdir()) == {spool.IN / ".lock"}
    with pytest.raises(TimeoutError):
        await worker.compute(offline, 0.01, "example")
    assert set(spool.IN.iterdir()) == {spool.IN / ".lock"}
    assert not (Path(offline["path"]) / "runs").exists()


def test_partial_copy_cannot_leave_source_in_inbox(offline, tmp_path):
    link = Path(offline["path"]) / "version.json"
    link.unlink()
    link.symlink_to(tmp_path / "other/strategy.py")
    with pytest.raises(ValueError, match="Strategy version changed"):
        spool.dispatch(offline, 10)
    assert set(spool.IN.iterdir()) == {spool.IN / ".lock"}
