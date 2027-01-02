"""Remove private projects atomically. Only committed cleanup requests touch disk."""

import asyncio
import logging
import re
import shutil

from sqlalchemy import delete, or_, select, update

from oip.api.handlers import missing
from oip.api.tasks import ACTIVE
from oip.api.wallet import extract
from oip.config import strategy_dir
from oip.db import (
    Alert,
    Close,
    Comment,
    Follow,
    Job,
    Mention,
    Paper,
    PendingRemoval,
    Project,
    Result,
    Session,
    Shared,
    SoldInvestment,
    Version,
)

log = logging.getLogger(__name__)
ID = r"[0-9a-f]{32}"
VERSION = rf"{ID}/(?:v[1-9][0-9]*|{ID})"
RUN = rf"runs/(?:{ID}|[0-9a-f]{{64}})"
# Older copies can share the folder of a template. Only their own runs may go there.
ALLOWED = re.compile(
    rf"evolve/{ID}|{VERSION}(?:/{RUN})?|[a-z0-9][a-z0-9_-]*/v[1-9][0-9]*/{RUN}"
)


def remove_files(ref):
    root = strategy_dir()
    path = root / ref
    # Check each component, including junctions and symlinks into another project.
    if (
        not ALLOWED.fullmatch(ref)
        or path.resolve() != path
        or not path.is_relative_to(root)
    ):
        raise ValueError("Unexpected cleanup path")
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        if path.exists():
            raise
    if "/runs/" in ref:
        path.with_name(path.name + ".lock").unlink(missing_ok=True)
    elif not ref.startswith("evolve/"):
        try:
            path.parent.rmdir()  # only an empty project directory
        except OSError:
            pass


async def retry():
    async with Session() as db:
        paths = list(await db.scalars(select(PendingRemoval.path)))
    done = []
    for ref in paths:
        try:
            await asyncio.to_thread(remove_files, ref)
        except (OSError, ValueError, RuntimeError):
            log.exception("Strategy cleanup pending")
        else:
            done.append(ref)
    if done:
        async with Session.begin() as db:
            await db.execute(
                delete(PendingRemoval).where(PendingRemoval.path.in_(done))
            )
    return len(paths) - len(done)


async def leftovers(job, version):
    """A run can write once more while its strategy is erased. Clean that up as well."""
    async with Session.begin() as db:
        if await db.scalar(select(Job.id).where(Job.id == job.id)):
            return
        if job.kind == "generate":
            return
        if job.kind == "evolve":
            path = f"evolve/{job.id}"
        elif await db.scalar(
            select(Version.id).where(Version.code_ref == version.code_ref).limit(1)
        ):
            path = f"{version.code_ref}/runs/{job.id}"
        else:
            path = version.code_ref
        await db.merge(PendingRemoval(path=path))


async def erase(db, projects, user):
    ids = set(projects)
    versions = {
        v.id: v
        for v in await db.scalars(select(Version).where(Version.strategy_id.in_(ids)))
    }
    vids = list(versions)
    jobs = [
        j
        for j in await db.scalars(
            select(Job).where(
                or_(
                    Job.version_id.in_(vids),
                    (Job.kind == "generate") & (Job.owner == user),
                )
            )
        )
        if j.version_id in versions or (j.snapshot or {}).get("project_id") in ids
    ]
    if any(j.status in ACTIVE for j in jobs):
        return {"detail": "Active task"}, 409
    papers = list(await db.scalars(select(Paper).where(Paper.version_id.in_(vids))))
    if any(not p.closed for p in papers):
        return {"detail": "Sell the simulated investment first"}, 409
    closes = {
        c.id: c
        for c in await db.scalars(select(Close).where(Close.version_id.in_(vids)))
    }
    receipts = []
    for p in papers:
        if p.amount is None:
            continue
        try:
            detail = (
                await asyncio.to_thread(extract, closes[p.close_id], p)
                if p.close_id
                else None
            )
        except (OSError, ValueError, KeyError):
            return {"detail": "Settlement unavailable"}, 409
        receipts.append(
            SoldInvestment(
                id=p.id,
                owner=p.owner,
                name=projects[versions[p.version_id].strategy_id].name,
                start=p.start,
                closed=p.closed,
                amount=p.amount,
                proceeds=p.proceeds,
                detail=detail,
            )
        )
    db.add_all(receipts)
    job_ids = [j.id for j in jobs]
    await db.execute(delete(Result).where(Result.job_id.in_(job_ids)))
    await db.execute(delete(Job).where(Job.id.in_(job_ids)))
    await db.execute(delete(Paper).where(Paper.version_id.in_(vids)))
    await db.execute(delete(Shared).where(Shared.version_id.in_(vids)))
    await db.execute(delete(Close).where(Close.version_id.in_(vids)))
    comments = delete(Comment).where(Comment.version_id.in_(vids))
    await db.execute(comments.where(Comment.parent_id.is_not(None)))
    await db.execute(comments)
    for model in (Alert, Follow, Mention):
        await db.execute(delete(model).where(model.strategy_id.in_(ids)))
    await db.execute(
        update(Version).where(Version.source_id.in_(vids)).values(source_id=None)
    )
    await db.execute(delete(Version).where(Version.id.in_(vids)))
    await db.execute(delete(Project).where(Project.id.in_(ids)))
    # A surviving snapshot can share the exact same code directory.
    refs = {v.code_ref for v in versions.values()}
    kept = set(
        await db.scalars(select(Version.code_ref).where(Version.code_ref.in_(refs)))
    )
    # Legacy copies can be the last reference to a now absent project's folder.
    unused = refs - kept
    live_dirs = set(
        await db.scalars(
            select(Project.id).where(Project.id.in_({r.split("/")[0] for r in unused}))
        )
    )
    paths = {ref for ref in unused if ref.split("/")[0] not in live_dirs}
    for job in jobs:
        if job.kind == "evolve":
            paths.add(f"evolve/{job.id}")
        if job.kind == "backtest":
            ref = versions[job.version_id].code_ref
            if ref not in paths:
                paths.add(f"{ref}/runs/{job.id}")
    for close in closes.values():
        ref = versions[close.version_id].code_ref
        if (
            ref not in paths
            and close.series_ref.startswith(ref + "/runs/")
            and not await db.scalar(
                select(Close.id).where(Close.series_ref == close.series_ref).limit(1)
            )
        ):
            paths.add(close.series_ref)
    db.add_all(PendingRemoval(path=path) for path in paths)
    return {"removed": len(ids), "versions": vids, "jobs": job_ids}


async def purge(user, id=None, expected=None):
    filters = [
        Project.owner == user,
        ~Project.official,
        ~Project.community,
        Project.deleted.is_not(None),
    ]
    if id is not None:
        filters.append(Project.id == id)
    async with Session.begin() as db:
        await db.execute(update(Project).where(*filters).values(name=Project.name))
        projects = {p.id: p for p in await db.scalars(select(Project).where(*filters))}
        if expected is not None and set(expected) != set(projects):
            return {"detail": "Trash changed"}, 409
        if not projects:
            return (
                missing
                if id is not None
                else {"removed": 0, "versions": [], "jobs": []}
            )
        result = await erase(db, projects, user)
    await retry()
    return result


async def one(id, user, **kwargs):
    return await purge(user, id)


async def all_deleted(user, body=None, **kwargs):
    return await purge(user, expected=(body or {}).get("expected"))


if __name__ == "__main__":
    raise SystemExit(int(bool(asyncio.run(retry()))))
