"""Offline, lossless row transfer. Use only with quiescent, trusted sources."""

import hashlib
import json
import os
import shutil
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import sqlalchemy as sa
from oip.config import ROOT, database_settings, strategy_dir
from oip.db import Base, engine
from sqlalchemy.ext.asyncio import create_async_engine

TABLES = Base.metadata.sorted_tables
REVISION = "f7a3c91e5b20"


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


async def check(conn):
    if (
        await conn.scalar(sa.text("SELECT version_num FROM alembic_version"))
        != REVISION
    ):
        raise ValueError("Upgrade both databases to the release migration first")
    tables = await conn.run_sync(lambda c: set(sa.inspect(c).get_table_names()))
    if tables != {t.name for t in TABLES} | {"alembic_version"}:
        raise ValueError("Unexpected tables. Use a dedicated V1 database.")


async def export(conn, folder=None):
    await check(conn)
    summary = {}
    for table in TABLES:
        count = 0
        checksum = hashlib.sha256()
        output = (folder / (table.name + ".jsonl")).open("xb") if folder else None
        try:
            stmt = sa.select(table).order_by(*table.primary_key.columns)
            rows = await conn.stream(stmt)
            async for row in rows.mappings():
                line = encode(dict(row)) + b"\n"
                checksum.update(line)
                if output:
                    output.write(line)
                count += 1
        finally:
            if output:
                output.close()
        summary[table.name] = {"count": count, "sha256": checksum.hexdigest()}
    return summary


async def insert(conn, folder):
    await check(conn)
    for table in TABLES:
        if await conn.scalar(sa.select(sa.func.count()).select_from(table)):
            raise ValueError("Target must be empty. Do not run seed before restore.")
    for table in TABLES:
        refs = [fk.parent.name for fk in table.foreign_keys if fk.column.table is table]
        deferred = []
        with (folder / (table.name + ".jsonl")).open("rb") as f:
            for line in f:
                values = decode(table, line)
                for key in refs:
                    if values[key]:
                        deferred.append((values["id"], key, values[key]))
                        values[key] = None
                await conn.execute(table.insert().values(**values))
        for row, key, value in deferred:
            await conn.execute(
                table.update().where(table.c.id == row).values({key: value})
            )
    # Explicit positive primary keys advance both engines' next generated ID.
    if (
        conn.dialect.name == "sqlite"
        and (await conn.execute(sa.text("PRAGMA foreign_key_check"))).first()
    ):
        raise ValueError("Foreign key check failed")


def inventory(root):
    if not root.is_dir():
        raise ValueError("Missing source strategy directory")
    paths = {}
    for p in root.rglob("*"):
        if p.is_symlink():
            raise ValueError("Links are not supported in backup data")
        if (
            p.is_file()
            and p.suffix not in {".lock", ".pyc"}
            and "__pycache__" not in p.parts
        ):
            paths[p.relative_to(root).as_posix()] = digest(p)
    return paths


def compare(left, right, category):
    mismatch = [
        name for name in left.keys() | right.keys() if left.get(name) != right.get(name)
    ]
    if mismatch:
        raise ValueError(
            f"{category} mismatch: "
            + (",".join(mismatch) if category == "table" else str(len(mismatch)))
        )


async def verify_nav(conn, root):
    results = Base.metadata.tables["backtest_results"]
    papers = Base.metadata.tables["paper_accounts"]
    closes = Base.metadata.tables["portfolio_closes"]
    counts = [0, 0]

    def curve(ref):
        file = (root / ref).resolve()
        if not file.is_relative_to(root.resolve()):
            raise ValueError("Invalid result path")
        return json.loads(file.read_text("utf8"))

    for metrics, files in await conn.execute(
        sa.select(results.c.metrics, results.c.files)
    ):
        if metrics["nav"] != curve(files["curve"])[-1]["nav"]:
            raise ValueError("Backtest NAV does not match stored curve")
        counts[0] += 1
    statement = sa.select(
        closes.c.metrics, closes.c.series_ref, closes.c.day
    ).join_from(papers, closes, papers.c.close_id == closes.c.id)
    for metrics, ref, day in await conn.execute(statement):
        point = next(
            p for p in curve(ref + "/curve.json") if p["date"] == day.isoformat()
        )
        if metrics["nav"] != point["nav"]:
            raise ValueError("Account NAV does not match stored curve")
        counts[1] += 1
    print("Exact terminal NAV checks (backtests, accounts)", *counts)


def ensure_empty(path):
    if path.exists() and any(path.iterdir()):
        raise ValueError("Target strategy directory must be empty")
    path.mkdir(parents=True, exist_ok=True)


async def load(conn, folder, source, manifest):
    target = strategy_dir()
    ensure_empty(target)
    compare(manifest["files"], inventory(source), "file")
    await insert(conn, folder)
    compare(manifest["tables"], await export(conn), "table")
    for name in manifest["files"]:
        dst = target / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, dst)
    compare(manifest["files"], inventory(target), "file")
    await verify_nav(conn, target)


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
        with TemporaryDirectory() as tmp:
            async with other.connect() as a, engine.begin() as b:
                manifest = {
                    "tables": await export(a, Path(tmp) if migrate else None),
                    "files": inventory(source),
                }
                if migrate:
                    await load(b, Path(tmp), source, manifest)
                else:
                    compare(manifest["tables"], await export(b), "table")
                    compare(manifest["files"], inventory(strategy_dir()), "file")
                    await verify_nav(b, strategy_dir())
                for name, r in manifest["tables"].items():
                    print(name, r["count"], "OK")
                print("Verified files", len(manifest["files"]))
    finally:
        await other.dispose()
        await engine.dispose()


async def backup(directory):
    directory = directory.resolve()
    if directory.is_relative_to(ROOT) or directory.is_relative_to(strategy_dir()):
        raise ValueError("Keep backups outside the repository and strategy tree")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    when = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    dest = directory / ("oip-" + when + ".zip")
    try:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            async with engine.connect() as conn:
                summary = await export(conn, root)
                await verify_nav(conn, strategy_dir())
            files = inventory(strategy_dir())
            with ZipFile(
                dest.with_suffix(".partial"), "x", compression=ZIP_DEFLATED
            ) as archive:
                for p in root.glob("*.jsonl"):
                    archive.write(p, "db/" + p.name)
                for name in files:
                    archive.write(strategy_dir() / name, "files/" + name)
                archive.writestr(
                    "manifest.json",
                    encode(
                        {
                            "revision": REVISION,
                            "utc": when,
                            "tables": summary,
                            "files": files,
                        }
                    ),
                )
            dest.with_suffix(".partial").rename(dest)
            print(dest)
    finally:
        await engine.dispose()


async def restore(file):
    try:
        with TemporaryDirectory() as tmp, ZipFile(file) as archive:
            root = Path(tmp)
            manifest = json.loads(archive.read("manifest.json"))
            if manifest["revision"] != REVISION:
                raise ValueError("Unexpected backup version")
            (root / "files").mkdir()
            for name in archive.namelist():
                path = (root / name).resolve()
                if (
                    not path.is_relative_to(root.resolve())
                    or "\\" in name
                    or ":" in name
                ):
                    raise ValueError("Unsafe archive path")
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(name) as src, path.open("xb") as dest:
                    shutil.copyfileobj(src, dest)
            async with engine.begin() as conn:
                await load(conn, root / "db", root / "files", manifest)
            print("Restored and verified", manifest["utc"])
    finally:
        await engine.dispose()
