"""Install a closed, versioned public catalogue from two read-only libraries."""

import asyncio
import json
import os
import shutil
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from filelock import FileLock

from oip.catalog import CATALOG
from oip.config import ROOT, strategy_dir
from oip.engine.bundle import MARKETS
from oip.strategy import validate_strategy

OFFICIAL_OOS = date(2026, 1, 1)


def libraries():
    if not os.getenv("OIP_LIBRARY_ROOT"):
        raise ValueError("Set OIP_LIBRARY_ROOT to the read-only market parent")
    root = Path(os.environ["OIP_LIBRARY_ROOT"]).resolve()
    return {m: root / m / "strategy/library" for m in MARKETS}


def discover():
    found = {}
    for market, library in libraries().items():
        if not library.is_dir() or library.resolve().is_relative_to(ROOT):
            raise ValueError(f"{market} library unavailable")
        for path in sorted(library.glob("*/strategy.py")):
            key = path.parent.name
            if (
                key not in CATALOG
                or key in found
                or CATALOG[key].market != market
                or path.is_symlink()
                or path.parent.is_symlink()
                or not path.resolve().is_relative_to(library.resolve())
            ):
                raise ValueError(f"Unexpected strategy in {market} library")
            found[key] = path
    if found.keys() != CATALOG.keys():
        raise ValueError(
            "Missing catalogue entries: "
            + ", ".join(sorted(CATALOG.keys() - found.keys()))
        )
    return found


def stage_library(temp, sources=None):
    staged = []
    files = discover() if sources is None else sources
    for key, item in files.items():
        listing = CATALOG[key]
        directory = temp / key
        directory.mkdir()
        shutil.copyfile(item, directory / "strategy.py")
        (directory / "version.json").write_text(
            json.dumps(
                {
                    "name": listing.name,
                    "market": listing.market,
                    "params": {},
                    "limits": {},
                }
            ),
            "utf-8",
        )
        (directory / "profile.json").write_text(
            json.dumps(
                {
                    "standard_start": "2021-01-01",
                    "profile_draft": True,
                    "oos_start": OFFICIAL_OOS.isoformat(),
                    "summary": listing.summary,
                    "tags": listing.tags,
                }
            ),
            "utf-8",
        )
        try:
            _, meta, _ = validate_strategy(directory)
        except (ValueError, OSError):
            raise ValueError(f"Invalid library entry: {key}") from None
        staged.append((directory, meta))
    return staged


def inspect_library():
    with TemporaryDirectory(prefix="oip-check-") as tmp:
        return [directory.name for directory, _ in stage_library(Path(tmp))]


def refresh_listing(version, listing):
    # The installed profile records the defaults at import. Preserve edits to
    # either field independently and never replace a completed profile.
    if not version.profile_draft:
        return
    original = strategy_dir() / version.code_ref / "profile.json"
    if original.is_file():
        defaults = json.loads(original.read_text("utf-8"))
        if version.summary == defaults.get("summary"):
            version.summary = listing.summary
        if version.tags == defaults.get("tags"):
            version.tags = listing.tags


def update_metadata(version, source):
    listing = CATALOG[version.strategy_id]
    refresh_listing(version, listing)
    version.signal_type = listing.signal_type
    # Never store the temporary install directory, filename, or a supplied profile value.
    version.library_path = str(source.parent.resolve())


async def apply_boundary(db, version):
    from oip.series import republish_boundary

    version.oos_start = OFFICIAL_OOS
    return await republish_boundary(db, version)


async def refresh_boundaries():
    """Update only the current official editions, without importing any source."""
    from oip.api.handlers import visible
    from oip.db import Project, Session

    sources = await asyncio.to_thread(discover)
    async with Session.begin() as db:
        rows = (
            await db.execute(
                visible(None).where(
                    Project.official, Project.id.in_(CATALOG), Project.owner.is_(None)
                )
            )
        ).all()
        if len(rows) != len(CATALOG) or not all(v.locked for _, v in rows):
            raise ValueError("Expected the complete, installed official catalogue")
        changes = 0
        for _, version in rows:
            update_metadata(version, sources[version.strategy_id])
            changes += await apply_boundary(db, version)
        return changes


async def seed_library():
    from sqlalchemy import select, update

    from oip.db import Paper, Project, Session, Version
    from oip.projects import create

    destination = strategy_dir()
    if destination.is_relative_to(ROOT) or any(
        destination.is_relative_to(p.resolve())
        or p.resolve().is_relative_to(destination)
        for p in libraries().values()
    ):
        raise ValueError("Install strategies outside the checkout and input libraries")
    destination.mkdir(exist_ok=True, parents=True)
    lock = FileLock(str(destination / ".library.lock"), thread_local=False)
    await asyncio.to_thread(lock.acquire, timeout=120)
    try:
        with TemporaryDirectory(prefix="oip-import-") as tmp:
            sources = await asyncio.to_thread(discover)
            staged = await asyncio.to_thread(stage_library, Path(tmp), sources)
            async with Session.begin() as db:
                # Historical versions, jobs, shared closes and investments remain intact.
                await db.execute(
                    update(Project)
                    .where(Project.official, Project.id.not_in(CATALOG.keys()))
                    .values(withdrawn=True, hidden=True, code_public=False)
                )
                await db.execute(
                    update(Paper)
                    .where(
                        Paper.version_id.in_(
                            select(Version.id).where(Version.engine != "aqtrader")
                        )
                    )
                    .values(frozen=True)
                )
                for directory, meta in staged:
                    old = await db.get(Project, directory.name)
                    if old and (not old.official or old.owner):
                        raise ValueError("Catalogue id already used")
                    project, version = await create(
                        db, directory, meta["name"], meta["pool"], {}, {}
                    )
                    update_metadata(version, sources[directory.name])
                    project.code_public = False
                    project.withdrawn = False
                    version.locked = True
                    version.restricted = True
                    await apply_boundary(db, version)
            return len(staged)
    finally:
        lock.release()
