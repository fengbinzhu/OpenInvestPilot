"""Scheduled, encrypted snapshots of committed application data."""

import asyncio
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir

import sqlalchemy as sa
from filelock import FileLock, Timeout
from oip import shutdown
from oip.backup_status import SHANGHAI, START_HOUR, status_file
from oip.config import strategy_dir
from oip.db import Close, Job, Media, Result, Version
from sqlalchemy.ext.asyncio import create_async_engine

from scripts import transfer

log = logging.getLogger("oip.backup")
MIB = 1024**2
RESERVE = 512 * MIB
BUFFER = 1024 * 1024
PREFIX = "oip-auto-"


def stamp(record):
    return (
        record.st_dev,
        record.st_ino,
        record.st_size,
        record.st_mtime_ns,
        record.st_ctime_ns,
    )


def scan(root):
    """Capture file identities around the instant of the DB snapshot."""
    if not root.is_dir():
        raise ValueError("Strategy directory unavailable")
    result = {}
    for folder, dirs, files in os.walk(root, onerror=scan_error):
        for name in dirs + files:
            path = Path(folder) / name
            data = path.lstat()
            if stat.S_ISDIR(data.st_mode):
                continue
            if not stat.S_ISREG(data.st_mode):
                raise ValueError("Unsupported file")
            if (
                path.suffix in {".part", ".partial", ".lock", ".pyc"}
                or "__pycache__" in path.parts
            ):
                continue
            result[transfer.safe_name(path.relative_to(root).as_posix())] = stamp(data)
    return result


def scan_error(error):
    raise error


async def selected(conn, names):
    """Ignore staging files and uploads, versions and runs without a committed row."""
    versions = set(await conn.scalars(sa.select(Version.code_ref)))
    media = set(await conn.scalars(sa.select(Media.id)))
    runs = set(await conn.scalars(sa.select(Close.series_ref).distinct()))
    rounds = set()
    async with transfer.stream_rows(conn, sa.select(Result.files)) as rows:
        async for (files,) in rows:
            runs.update(ref.rpartition("/")[0] for ref in files.values())
    stmt = sa.select(Job.id, Job.snapshot).where(Job.kind == "evolve")
    async with transfer.stream_rows(conn, stmt) as rows:
        async for job, state in rows:
            rounds.update(f"evolve/{job}/{item['n']}" for item in state["items"])

            if pending := state.get("pending_round"):
                rounds.add(f"evolve/{job}/{pending['item']['n']}")

    def keep(name):
        parts = name.split("/")
        if parts[0] == "media":
            return len(parts) == 2 and parts[1] in media
        if parts[0] == "evolve":
            return len(parts) == 4 and "/".join(parts[:3]) in rounds
        if (
            len(parts) > 2
            and re.fullmatch(r"v[0-9]+", parts[1])
            and "/".join(parts[:2]) not in versions
        ):
            return False
        if "runs" in parts and parts[0] != "cli":
            return "/".join(parts[: parts.index("runs") + 2]) in runs
        return True

    return {name: value for name, value in names.items() if keep(name)}


@asynccontextmanager
async def database(scratch):
    async with transfer.engine.connect() as live:
        if live.dialect.name == "mysql":
            await live.execution_options(isolation_level="REPEATABLE READ")
            await live.exec_driver_sql(
                "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY"
            )
            other = await live.scalar(
                sa.text(
                    "SELECT count(*) FROM information_schema.tables WHERE table_schema=DATABASE() "
                    "AND table_type='BASE TABLE' AND engine <> 'InnoDB'"
                )
            )
            if other:
                raise ValueError("Non-transactional table")
            yield live
            return
        if live.dialect.name != "sqlite":
            raise ValueError("Unsupported database")
        # Hold no read transaction on the live file during export or compression.
        with TemporaryDirectory(dir=scratch) as folder:
            copy = Path(folder) / "snapshot.db"
            raw = await live.get_raw_connection()
            target = sqlite3.connect(copy, check_same_thread=False)
            try:
                await raw.driver_connection.backup(target, pages=256, sleep=0.05)
            finally:
                target.close()
            temp = create_async_engine(
                sa.URL.create("sqlite+aiosqlite", database=str(copy))
            )
            try:
                async with temp.connect() as conn:
                    yield conn
            finally:
                await temp.dispose()


def room(folder, required):
    if shutil.disk_usage(folder).free < required + RESERVE:
        raise OSError("Insufficient disk space")


async def preflight(directory, scratch, inventory):
    async with transfer.engine.connect() as db:
        if db.dialect.name == "sqlite":
            size = (await db.exec_driver_sql("PRAGMA page_count")).scalar_one() * (
                await db.exec_driver_sql("PRAGMA page_size")
            ).scalar_one()
        else:
            size = int(
                await db.scalar(
                    sa.text(
                        "SELECT COALESCE(SUM(data_length+index_length),0) FROM information_schema.tables WHERE table_schema=DATABASE()"
                    )
                )
            )
    # Allow for JSON escaping and ZIP directory overhead before compressing.
    total = size * 4 + sum(item[2] + 1024 for item in inventory.values()) + 16 * MIB
    same = directory.stat().st_dev == scratch.stat().st_dev
    room(scratch, total * (2 if same else 1) + size)
    if not same:
        room(directory, total)


def copy_file(archive, root, name, expected):
    path = root / name
    checksum = hashlib.sha256()
    if path.resolve() != path:
        raise ValueError("Unexpected link")
    with (
        os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as source,
        archive.open("files/" + name, "w", force_zip64=True) as output,
    ):
        if stamp(os.fstat(source.fileno())) != expected:
            raise ValueError("File changed before copy")
        while block := source.read(BUFFER):
            if shutdown.expired():
                raise asyncio.CancelledError
            checksum.update(block)
            output.write(block)
        if (
            stamp(os.fstat(source.fileno())) != expected
            or stamp(path.lstat()) != expected
        ):
            raise ValueError("File changed during copy")
    return checksum.hexdigest()


class Snapshot:
    def __init__(self, directory, day):
        self.directory = directory
        self.filename = f"{PREFIX}{day}.zip.age"
        self.scratch = Path(os.getenv("OIP_TRANSFER_DIR") or gettempdir()).resolve()

    async def write(self, archive):
        root = strategy_dir()
        before = scan(root)
        await preflight(self.directory, self.scratch, before)
        async with database(self.scratch) as conn:
            await transfer.check(conn)
            files = await selected(conn, scan(root))
            if any(before.get(k) != v for k, v in files.items()):
                raise ValueError("Inconsistent snapshot")
            del before
            await transfer.verify_refs(conn, root, selected=files)
            summary = await transfer.export(conn, archive)
        # No transaction is held while the larger strategy files are copied.
        checksums = {}
        for name, stamp_at_read in files.items():
            room(self.scratch, stamp_at_read[2])
            checksums[name] = copy_file(archive, root, name, stamp_at_read)
        return summary, checksums

    def check_output(self, size):
        room(self.directory, size + size // 100 + MIB)

    def sync(self):
        fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def archives(directory):
    found = {}
    for path in directory.glob(f"{PREFIX}????-??-??.zip.age"):
        if path.is_symlink() or not path.is_file() or not path.stat().st_size:
            continue
        try:
            day = date.fromisoformat(path.name[len(PREFIX) : -8])
        except ValueError:
            continue
        found[day] = path
    return found


def prune(directory, today):
    """Keep seven daily snapshots and one from each of four completed weeks."""
    found = archives(directory)
    days = sorted(d for d in found if d <= today)
    keep = set(days[-7:])
    monday = today - timedelta(days=today.weekday())
    weeks = {}
    for day in days:
        if day < monday:
            weeks.setdefault(day - timedelta(days=day.weekday()), day)
    keep.update(list(weeks.values())[-4:])
    for day in set(days) - keep:
        found[day].unlink()


def report(state, last, stamp):
    path = status_file()

    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(
            {
                "status": state,
                "last": str(last) if last else None,
                "heartbeat": stamp.isoformat(),
            }
        ),
        "utf-8",
    )
    tmp.replace(path)


def clock():
    return datetime.now(SHANGHAI)


async def tick(directory, key, now):
    today = now.date()
    found = archives(directory)
    last = max((d for d in found if d <= today), default=None)
    if last == today:
        prune(directory, today)
        report("ready", last, now)
        return
    if now.hour < START_HOUR:
        report("waiting", last, now)
        return
    if (18, 20) <= (now.hour, now.minute) < (19, 25):
        report("overdue", last, now)
        return
    report("running", last, now)
    snapshot = Snapshot(directory, today)
    dest = directory / snapshot.filename
    if dest.exists() or dest.is_symlink():
        raise ValueError("Unexpected target")
    dest.with_suffix(".partial").unlink(missing_ok=True)
    await transfer.backup(directory, key, snapshot=snapshot)
    prune(directory, today)
    report("ready", today, clock())
    log.info("Encrypted daily backup completed")


async def cycle(directory, key=transfer.KEY_FILE):
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with FileLock(str(directory / ".scheduled.lock"), timeout=0):
            await tick(directory, key, clock())
        return True
    except Timeout:
        # Another instance owns both the backup and its heartbeat.
        return True
    except Exception as exc:  # noqa: BLE001 - isolate failures without disclosing data
        log.error("Online backup failed (%s)", type(exc).__name__)
        try:
            report("failed", max(archives(directory), default=None), clock())
        except OSError:
            log.error("Cannot publish backup status")
        return False


async def main():
    os.umask(0o077)
    directory = Path("/backups/automatic")
    while not shutdown.requested():
        ok = await cycle(directory)
        await shutdown.pause((60 if ok else 120) - clock().second)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    shutdown.run(main())
