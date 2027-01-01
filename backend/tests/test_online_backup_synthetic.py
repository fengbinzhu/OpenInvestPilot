"""Encrypted live backups and offline CLI restores using disposable databases only."""

import asyncio
import os
import secrets
import subprocess
import sys
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
import test_transfer_synthetic as offline
from filelock import FileLock
from oip import db
from oip.backup_status import SHANGHAI, backup_health
from oip.config import ROOT
from sqlalchemy.ext.asyncio import create_async_engine
from test_api import client

from scripts import online_backup as online
from scripts import transfer

schema = offline.schema
sample = offline.sample
START = datetime(2027, 1, 2, 3, tzinfo=SHANGHAI)


def configure(root, monkeypatch, at=START):
    monkeypatch.setenv("OIP_BACKUP_STATUS", str(root / "health.json"))
    monkeypatch.setattr(online, "clock", lambda: at)
    return root / "scheduled"


def restore_cli(path, key, url, folder):
    child = subprocess.run(
        [sys.executable, "scripts/restore.py", str(path), "--key-file", str(key)],
        check=False,
        cwd=ROOT,
        capture_output=True,
        env={
            **os.environ,
            "OIP_DB_HOST": "",
            "DATABASE_URL": url,
            "OIP_STRATEGY_DIR": str(folder),
        },
        timeout=45,
    )
    assert child.returncode == 0
    assert (
        b"Restored and verified" in child.stdout and b"Exact NAV checks" in child.stdout
    )


async def test_restore_encrypted_online_snapshot_with_live_writes(sample, monkeypatch):
    root, key, _ = sample
    directory = configure(root, monkeypatch)
    mysql = db.engine.dialect.name == "mysql"
    if mysql:
        # Feed the same sample into the disposable, otherwise just seeded database.
        async with db.engine.begin() as conn:
            assert await conn.scalar(sa.select(sa.func.count(db.User.id))) == 0
            await conn.execute(sa.delete(db.Version))
            await conn.execute(sa.delete(db.Project))
        initial = await transfer.backup(
            root / "initial",
            key,
            snapshot=online.Snapshot(root / "initial", START.date()),
        )
        await asyncio.to_thread(
            restore_cli,
            initial,
            key,
            os.environ["OIP_TEST_DATABASE_URL"],
            root / "mysql-files",
        )
        monkeypatch.setattr(transfer, "engine", db.engine)
        monkeypatch.setenv("OIP_STRATEGY_DIR", str(root / "mysql-files"))
    source = transfer.strategy_dir()
    expected = transfer.inventory(source)
    engine = transfer.engine
    async with engine.connect() as conn:
        before = await transfer.export(conn)
    original = transfer.export

    async def race(conn, archive=None):
        if archive:
            async with engine.begin() as other:
                await other.execute(
                    sa.update(db.User).values(nickname="After the snapshot")
                )
            (source / "media" / "not-committed.part").write_bytes(
                secrets.token_bytes(50)
            )
            (source / "media" / "not-committed").write_bytes(secrets.token_bytes(80))
        return await original(conn, archive)

    monkeypatch.setattr(transfer, "export", race)
    assert await asyncio.wait_for(online.cycle(directory, key), 30)
    assert backup_health(START) == {"status": "ready", "last": "2027-01-02"}
    files = online.archives(directory)
    assert len(files) == 1
    path = files[START.date()]
    assert path.read_bytes().startswith(b"age-encryption.org/v1")
    assert not list(directory.glob("*.partial"))
    async with engine.connect() as conn:
        assert (await original(conn))["users"] != before["users"]
    await asyncio.to_thread(
        restore_cli, path, key, offline.sqlite(root / "target.db"), root / "restored"
    )
    restored = create_async_engine(offline.sqlite(root / "target.db"))
    try:
        async with restored.connect() as conn:
            assert await original(conn) == before
            await transfer.verify_refs(conn, root / "restored")
    finally:
        await restored.dispose()
    assert transfer.inventory(root / "restored") == expected
    assert (root / "restored/media/picture").read_bytes() == (
        source / "media/picture"
    ).read_bytes()


async def test_schedule_uses_shanghai_clock_and_catches_up_without_duplicates(
    sample, monkeypatch
):
    root, key, _ = sample
    before = START - timedelta(seconds=1)
    directory = configure(root, monkeypatch, before)
    assert await online.cycle(directory, key)
    assert backup_health(before)["status"] == "waiting" and not online.archives(
        directory
    )
    configure(root, monkeypatch)
    with FileLock(str(directory / ".scheduled.lock")):
        assert await online.cycle(directory, key)
        assert not online.archives(directory)
    assert await online.cycle(directory, key)
    path = online.archives(directory)[START.date()]
    stamp = path.stat().st_mtime_ns
    assert await online.cycle(directory, key)
    assert path.stat().st_mtime_ns == stamp
    assert backup_health(START + timedelta(minutes=4))["status"] == "stale"
    configure(root, monkeypatch, START + timedelta(days=1, hours=15, minutes=21))
    assert await online.cycle(directory, key)
    assert len(online.archives(directory)) == 1
    configure(root, monkeypatch, START + timedelta(days=1, hours=16, minutes=27))
    assert await online.cycle(directory, key)
    assert len(online.archives(directory)) == 2


@pytest.mark.parametrize(
    "cause", ["space", "changed", "link", "missing", "encryption", "bad_key"]
)
async def test_bad_snapshot_never_replaces_good_one(sample, monkeypatch, cause, caplog):
    root, key, _ = sample
    directory = configure(root, monkeypatch)
    assert await online.cycle(directory, key)
    good = online.archives(directory)[START.date()]
    checksum = transfer.digest(good)
    after = START + timedelta(days=1)
    configure(root, monkeypatch, after)
    secret = secrets.token_hex(18)
    if cause == "space":
        monkeypatch.setattr(
            online.shutil, "disk_usage", lambda _: SimpleNamespace(free=10)
        )
    elif cause == "changed":
        original = online.copy_file

        def race(archive, folder, name, expected):
            with (folder / name).open("ab") as stream:
                stream.write(b"x")
            return original(archive, folder, name, expected)

        monkeypatch.setattr(online, "copy_file", race)
    elif cause == "link":
        (root / "source/unsafe").symlink_to(key)
    elif cause == "missing":
        (root / "source/media/picture").unlink()
    elif cause == "bad_key":
        key = root / "absent"
    else:

        def interrupt(*args):
            raise OSError(secret)

        monkeypatch.setattr(transfer.pyrage, "encrypt_io", interrupt)
    assert not await online.cycle(directory, key)
    assert transfer.digest(good) == checksum and len(online.archives(directory)) == 1
    assert not list(directory.glob("*.partial"))
    assert "Online backup failed" in caplog.text and secret not in caplog.text
    assert backup_health(after) == {"status": "failed", "last": "2027-01-02"}


def test_rotation_keeps_daily_and_weekly_without_touching_manual_backups(tmp_path):
    today = START.date()
    dates = [today - timedelta(days=i) for i in range(70)]
    for day in dates:
        (tmp_path / online.Snapshot(tmp_path, day).filename).write_bytes(b"synthetic")
    manual = tmp_path / "oip-manual.zip.age"
    manual.touch()
    online.prune(tmp_path, today)
    kept = set(online.archives(tmp_path))
    monday = today - timedelta(days=today.weekday())
    assert kept == set(dates[:7]) | {monday - timedelta(weeks=n) for n in range(1, 5)}
    assert manual.exists()


async def test_api_reports_backup_fault_without_exposing_paths_or_disabling_service(
    tmp_path, monkeypatch
):
    configure(tmp_path, monkeypatch)
    async with client() as browser:
        result = await browser.get("/api/health")
        assert (
            result.status_code == 200
            and result.json()["backup"]["status"] == "unavailable"
        )
        online.report("failed", None, datetime.now(SHANGHAI))
        result = await browser.get("/api/health")
        assert result.status_code == 200 and result.json()["backup"] == {
            "status": "failed",
            "last": None,
        }
        assert str(tmp_path) not in result.text
