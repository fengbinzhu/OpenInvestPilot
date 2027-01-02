"""Lossless row transfer. Live backups supply an explicit snapshot reader."""

import hashlib
import json
import os
import shutil
from collections import Counter
from contextlib import asynccontextmanager, nullcontext
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryFile, gettempdir
from zipfile import ZIP_DEFLATED, ZipFile
from zipfile import Path as ZipPath

import pyrage
import sqlalchemy as sa
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from oip.config import ROOT, database_settings, strategy_dir
from oip.db import Base, Close, Job, Media, Paper, Result, Version, engine
from oip.strategy import fingerprint
from sqlalchemy.ext.asyncio import create_async_engine

TABLES = Base.metadata.sorted_tables
KEY_FILE = Path("/run/secrets/oip-backup.key")


def head():
    config = Config(str(ROOT / "backend/alembic.ini"))
    return ScriptDirectory.from_config(config).get_current_head()


def encode(obj):
    return json.dumps(
        obj, default=str, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode()


def decode(table, line):
    data = json.loads(line)
    for col in table.c:
        v = data[col.name]
        if v is None:
            continue
        if isinstance(col.type, sa.DateTime):
            data[col.name] = datetime.fromisoformat(v)
        elif isinstance(col.type, sa.Date):
            data[col.name] = date.fromisoformat(v)
        elif isinstance(col.type, sa.Numeric) and not isinstance(col.type, sa.Float):
            data[col.name] = Decimal(v)
    return data


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def schema(connection):
    inspector = sa.inspect(connection)
    tables = set(inspector.get_table_names()) - {"alembic_version"}
    compare(
        {t.name: set(t.c.keys()) for t in TABLES},
        {t: {c["name"] for c in inspector.get_columns(t)} for t in tables},
        "table",
    )


async def revision(conn):
    versions = await conn.run_sync(
        lambda c: MigrationContext.configure(c).get_current_heads()
    )
    return ",".join(versions) or "unversioned"


async def check(source, target=None):
    expected = head()
    actual = await revision(source) if not isinstance(source, str) else source
    dest = await revision(target) if target is not None else expected
    if actual != expected or dest != expected:
        raise ValueError(
            f"Alembic mismatch: source={actual}, target={dest}, head={expected}. "
            "Upgrade both databases before transferring."
        )
    if not isinstance(source, str):
        await source.run_sync(schema)
    if target is not None:
        await target.run_sync(schema)


def member(table):
    return f"db/{table.name}.jsonl"


@asynccontextmanager
async def stream_rows(conn, stmt):
    # Always close partially read cursors, including when a file check raises.
    result = await conn.stream(stmt)
    try:
        yield result
    finally:
        await result.close()


async def export(conn, archive=None):
    summary = {}
    for table in TABLES:
        count = 0
        checksum = hashlib.sha256()
        # Compare UTF-8 keys in byte order regardless of the server's collation.
        order = [
            sa.cast(col, sa.LargeBinary) if isinstance(col.type, sa.String) else col
            for col in table.primary_key.columns
        ]
        stmt = sa.select(table).order_by(*order)
        with (
            archive.open(member(table), "w", force_zip64=True)
            if archive
            else nullcontext()
        ) as output:
            async with stream_rows(conn, stmt) as rows:
                async for row in rows.mappings():
                    line = encode(dict(row)) + b"\n"
                    checksum.update(line)
                    if output:
                        output.write(line)
                    count += 1
        summary[table.name] = {"count": count, "sha256": checksum.hexdigest()}
    return summary


async def insert(conn, archive):
    for table in TABLES:
        if await conn.scalar(sa.select(sa.func.count()).select_from(table)):
            raise ValueError("Target must be empty. Do not run seed before restore.")
    for table in TABLES:
        refs = [fk.parent.name for fk in table.foreign_keys if fk.column.table is table]
        with archive.open(member(table)) as stream:
            for line in stream:
                values = decode(table, line)
                for key in refs:
                    values[key] = None
                await conn.execute(table.insert(), values)
        # A second pass avoids buffering unbounded threads and revision chains.
        if refs:
            with archive.open(member(table)) as stream:
                for line in stream:
                    row = json.loads(line)
                    links = {k: row[k] for k in refs if row[k] is not None}
                    if links:
                        await conn.execute(
                            table.update()
                            .where(table.c.id == row["id"])
                            .values(**links)
                        )
    if (
        conn.dialect.name == "sqlite"
        and (await conn.execute(sa.text("PRAGMA foreign_key_check"))).first()
    ):
        raise ValueError("Foreign key check failed")


def safe_name(name):
    if (
        "\\" in name
        or ":" in name
        or any(part in {"", ".", ".."} for part in name.split("/"))
    ):
        raise ValueError("Unsafe archive path")
    return name


def inventory(root):
    if not root.is_dir():
        raise ValueError("Missing source strategy directory")
    paths = {}
    for p in root.rglob("*"):
        if p.is_symlink() or p.resolve() != p:
            raise ValueError("Links are not supported in backup data")
        if (
            p.is_file()
            and p.suffix not in {".lock", ".pyc"}
            and "__pycache__" not in p.parts
        ):
            paths[safe_name(p.relative_to(root).as_posix())] = digest(p)
    return paths


class _Issues:
    """Keep diagnostics bounded while checking the remaining references."""

    def __init__(self):
        self.items = []
        self.more = 0

    def add(self, reason, location):
        if len(self.items) < 10:
            # Keep a path with control characters on a single diagnostic line.
            if not location.isprintable():
                location = ascii(location)
            self.items.append(f"{reason}: {location}")
        else:
            self.more += 1

    def check(self):
        if self.items:
            suffix = f" (+{self.more} more)" if self.more else ""
            raise ValueError("\n".join(self.items) + suffix)


def compare(left, right, category):
    if left == right:
        return
    issues = _Issues()
    for name in sorted(left.keys() | right.keys()):
        if name not in right or name not in left or left[name] != right[name]:
            issues.add(f"{category} mismatch", safe_name(name))
    issues.check()


async def verify_refs(conn, root, *, selected=None):
    """Check DB references too: two copies of a missing file are not a match."""

    issues = _Issues()

    def required(ref):
        item = root / safe_name(ref)
        if (selected is None or ref in selected) and item.is_file():
            return item
        issues.add("Missing referenced file", ref)
        return None

    def document(ref, extract):
        item = required(ref)
        if item is None:
            return None
        try:
            with item.open("rb") as f:
                data = json.load(f)
            if not data:
                raise ValueError
            value = extract(data)
            if value is None:
                raise ValueError
            return value
        except (ValueError, KeyError, TypeError, IndexError, RecursionError):
            issues.add("Invalid result file", ref)
            return None

    async with stream_rows(conn, sa.select(Version.code_ref, Version.digest)) as rows:
        async for ref, expected in rows:
            if required(ref + "/strategy.py") is None:
                continue
            if isinstance(root, Path) and fingerprint(root / ref) != expected:
                issues.add("Strategy fingerprint mismatch", ref)
    async with stream_rows(conn, sa.select(Media.id, Media.size)) as rows:
        async for id, size in rows:
            ref = "media/" + id
            item = required(ref)
            if item is None:
                continue
            actual = (
                item.root.getinfo(item.at).file_size
                if isinstance(item, ZipPath)
                else item.stat().st_size
            )
            if size != actual:
                issues.add("Media size mismatch", ref)

    stmt = sa.select(Job.id, Job.snapshot).where(Job.kind == "evolve")
    async with stream_rows(conn, stmt) as rows:
        async for job, state in rows:
            for item in state["items"]:
                # A failed model response may not have produced any code.
                if not item["n"] or not item.get("error"):
                    required(f"evolve/{job}/{item['n']}/strategy.py")
                if item.get("sampled"):
                    required(f"evolve/{job}/{item['n']}/train.json")
            if pending := state.get("pending_round"):
                required(f"evolve/{job}/{pending['item']['n']}/strategy.py")

    backtests = closes = 0
    stmt = sa.select(Result.job_id, Result.metrics, Result.files)
    async with stream_rows(conn, stmt) as rows:
        async for job, metrics, files in rows:
            for key, ref in files.items():
                if key not in {"curve", "metrics"}:
                    required(ref)
            if "curve" not in files:
                issues.add("Missing curve reference", f"job_id={job}")
                continue
            nav = document(files["curve"], lambda curve: curve[-1]["nav"])
            report = (
                document(files["metrics"], lambda data: data["nav"])
                if "metrics" in files
                else nav
            )
            if nav is not None and (
                metrics["nav"] != nav or (report is not None and report != nav)
            ):
                issues.add("Backtest NAV does not match stored curve", f"job_id={job}")
            backtests += 1
    stmt = sa.select(Close.id, Close.metrics, Close.series_ref, Close.day).order_by(
        Close.series_ref
    )
    previous = None
    async with stream_rows(conn, stmt) as rows:
        async for close, metrics, ref, day in rows:
            if ref != previous:
                for name in ("positions", "trades", "ledger", "snapshot"):
                    required(f"{ref}/{name}.json")
                points = document(
                    ref + "/curve.json",
                    lambda curve: {p["date"]: p["nav"] for p in curve},
                )
                previous = ref
            if points is not None and metrics["nav"] != points.get(day.isoformat()):
                issues.add("Close NAV does not match stored curve", f"close_id={close}")
            closes += 1
    issues.check()
    papers = await conn.scalar(sa.select(sa.func.count(Paper.close_id)))
    print(
        "Exact NAV checks (backtests, closes, settled accounts)",
        backtests,
        closes,
        papers,
    )


def scratch(backup_dir=None):
    """Use an anonymous disk file in Compose, never its memory-backed /tmp."""
    folder = Path(os.getenv("OIP_TRANSFER_DIR") or gettempdir()).resolve()
    if folder.is_relative_to(strategy_dir()) or (
        backup_dir and folder.is_relative_to(backup_dir)
    ):
        raise ValueError("Keep transfer scratch separate from strategies and backups")
    return TemporaryFile(dir=folder)


async def load(conn, archive, source, manifest):
    target = strategy_dir()
    if target.exists() and any(target.iterdir()):
        raise ValueError("Target strategy directory must be empty")
    await insert(conn, archive)
    compare(manifest["tables"], await export(conn), "table")
    await verify_refs(conn, source)
    target.mkdir(parents=True, exist_ok=True)
    for name in manifest["files"]:
        dst = target / safe_name(name)
        dst.parent.mkdir(parents=True, exist_ok=True)
        with (source / name).open("rb") as src, dst.open("xb") as out:
            shutil.copyfileobj(src, out, 1024 * 1024)
    compare(manifest["files"], inventory(target), "file")


async def transfer(migrate=False):
    source_url = os.environ["OIP_SOURCE_URL"]
    if migrate and (
        not source_url.startswith("sqlite+aiosqlite:") or engine.dialect.name != "mysql"
    ):
        raise ValueError("Expected SQLite source and MySQL target")
    source = Path(os.environ["OIP_SOURCE_STRATEGY_DIR"]).resolve()
    if migrate and (
        strategy_dir().is_relative_to(source) or source.is_relative_to(strategy_dir())
    ):
        raise ValueError("Keep source and target trees separate")
    url, options = database_settings(source_url)
    other = create_async_engine(url, connect_args=options)
    try:
        async with other.connect() as a, engine.begin() as b:
            await check(a, b)
            files = inventory(source)
            if migrate:
                with scratch() as tmp, ZipFile(tmp, "w") as archive:
                    tables = await export(a, archive)
                    await load(b, archive, source, {"tables": tables, "files": files})
            else:
                tables = await export(a)
                compare(tables, await export(b), "table")
                compare(files, inventory(strategy_dir()), "file")
                await verify_refs(b, strategy_dir())
            for name, result in tables.items():
                print(name, result["count"], "OK")
            print("Verified files", len(files))
    finally:
        await other.dispose()
        await engine.dispose()


def identity(key_file, directory):
    path = key_file.resolve()
    if any(path.is_relative_to(p) for p in (ROOT, strategy_dir(), directory)):
        raise ValueError("Keep the key separate from code, strategies and backups")
    if not path.is_file() or (path.stat().st_mode & 0o222 and os.access(path, os.W_OK)):
        raise ValueError("Mount the age identity as a read-only key file")
    try:
        lines = [
            s.strip()
            for s in path.read_text("ascii").splitlines()
            if s.strip() and not s.startswith("#")
        ]
        (key,) = lines
        return pyrage.x25519.Identity.from_str(key)
    except (ValueError, pyrage.IdentityError):
        raise ValueError("Invalid age identity") from None


async def backup(directory, key_file=KEY_FILE, *, no_encrypt=False, snapshot=None):
    """Use one archive format for quiescent sources and the online reader."""
    if snapshot and no_encrypt:
        raise ValueError("Scheduled backups must be encrypted")
    directory = directory.resolve()
    if directory.is_relative_to(ROOT) or directory.is_relative_to(strategy_dir()):
        raise ValueError("Keep backups outside the repository and strategy tree")
    recipient = None if no_encrypt else identity(key_file, directory).to_public()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    when = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    dest = directory / (
        snapshot.filename
        if snapshot
        else "oip-" + when + (".zip.age" if recipient else ".zip")
    )
    partial = dest.with_suffix(".partial")
    try:
        with scratch(directory) as tmp:
            with ZipFile(tmp, "w", compression=ZIP_DEFLATED) as archive:
                if snapshot:
                    summary, files = await snapshot.write(archive)
                else:
                    async with engine.connect() as conn:
                        await check(conn)
                        summary = await export(conn, archive)
                        files = inventory(strategy_dir())
                        await verify_refs(conn, strategy_dir())
                    for name in files:
                        archive.write(strategy_dir() / name, "files/" + name)
                archive.writestr(
                    "manifest.json",
                    encode(
                        {
                            "revision": head(),
                            "utc": when,
                            "tables": summary,
                            "files": files,
                        }
                    ),
                )
            if snapshot:
                snapshot.check_output(tmp.tell())
            tmp.seek(0)
            with partial.open("xb") as output:
                if recipient:
                    pyrage.encrypt_io(tmp, output, [recipient])
                else:
                    shutil.copyfileobj(tmp, output, 1024 * 1024)
                output.flush()
                os.fsync(output.fileno())
            partial.rename(dest)
            if snapshot:
                snapshot.sync()
            else:
                print(dest)
            return dest
    finally:
        partial.unlink(missing_ok=True)
        await engine.dispose()


def verify_archive(archive, manifest):
    expected = {"manifest.json"} | {member(t) for t in TABLES}
    expected.update("files/" + safe_name(n) for n in manifest["files"])
    issues = _Issues()
    names = Counter(archive.namelist())
    for name in sorted(expected - names.keys()):
        issues.add("Missing archive member", name)
    for name, count in names.items():
        if name not in expected:
            issues.add("Unexpected archive member", safe_name(name))
        elif count > 1:
            issues.add("Duplicate archive member", name)
    issues.check()
    root = ZipPath(archive, "files/")
    for name, checksum in manifest["files"].items():
        if digest(root / name) != checksum:
            issues.add("Archive file mismatch", name)
    issues.check()
    tables = {}
    for table in TABLES:
        checksum, count = hashlib.sha256(), 0
        with archive.open(member(table)) as f:
            for line in f:
                checksum.update(line)
                count += 1
        tables[table.name] = {"count": count, "sha256": checksum.hexdigest()}
    compare(manifest["tables"], tables, "table")
    return root


async def restore(file, key_file=KEY_FILE, *, allow_plaintext=False):
    file = file.resolve()
    try:
        with (
            file.open("rb") as src,
            nullcontext(src) if allow_plaintext else scratch(file.parent) as tmp,
        ):
            if not allow_plaintext:
                key = identity(key_file, file.parent)
                pyrage.decrypt_io(src, tmp, [key])
                tmp.seek(0)
            with ZipFile(tmp) as archive:
                manifest = json.loads(archive.read("manifest.json"))
                async with engine.begin() as conn:
                    # An older revision can have a different set of table members.
                    await check(manifest["revision"], conn)
                    root = verify_archive(archive, manifest)
                    await load(conn, archive, root, manifest)
                print("Restored and verified", manifest["utc"])
    finally:
        await engine.dispose()
