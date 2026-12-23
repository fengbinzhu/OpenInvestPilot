"""Start, watch and adopt evolutions. The work happens in `oip.evolve`."""

import asyncio
from datetime import timedelta

from sqlalchemy import func, select, update

from oip import evolve
from oip.api.chat import configured
from oip.api.handlers import describe, missing, readable, visible
from oip.api.studio import lookup
from oip.config import strategy_dir
from oip.db import Job, Session, User, Version, now
from oip.market import current_market
from oip.projects import create, revision

ACTIVE = ("queued", "running")


async def progress(db, job):
    position = None
    if job.status == "queued":
        position = 1 + await db.scalar(
            select(func.count()).where(
                Job.kind == "evolve", Job.status == "queued", Job.id < job.id
            )
        )
    hidden = {"memory", "floor", "starts"}
    return {
        "id": job.id,
        "version_id": job.version_id,
        "status": job.status,
        "position": position,
        "error": job.error,
        "goal": job.inputs["goal"],
        "created": job.created.isoformat() + "Z",
        **{k: v for k, v in job.snapshot.items() if k not in hidden},
    }


def owned(user):
    return select(Job).where(Job.kind == "evolve", Job.owner == user)


async def items(user, strategy=None):
    market = await asyncio.to_thread(current_market)
    train, test = await asyncio.to_thread(evolve.ranges, market)
    jobs = []
    async with Session() as db:
        if strategy:
            query = owned(user).join(Version, Version.id == Job.version_id)
            query = query.where(Version.strategy_id == strategy)
            query = query.order_by(Job.id.desc()).limit(1)
            jobs = [await progress(db, j) for j in await db.scalars(query)]
    return {
        "rounds": evolve.ROUNDS,
        "train": train,
        "test": test,
        "first": market.first,
        "last": market.last,
        "daily": evolve.daily(),
        "jobs": jobs,
    }


async def start(id, user, body, **kwargs):
    if not configured():
        return {"detail": "AI is not configured"}, 503
    market = await asyncio.to_thread(current_market)
    try:
        fault = await asyncio.to_thread(
            evolve.valid, market, body["train"], body["test"]
        )
    except ValueError:
        fault = "Invalid date"
    if fault:
        return {"detail": fault}, 400
    async with Session.begin() as db:
        # Serialize per user so parallel requests cannot pass the limits together.
        await db.execute(
            update(User).where(User.id == user).values(username=User.username)
        )
        pair = await lookup(db, user, id)
        if (
            not pair
            or not readable(*pair)
            or pair[0].owner != user
            or pair[0].community
        ):
            return missing
        mine = select(func.count()).where(Job.kind == "evolve", Job.owner == user)
        if await db.scalar(mine.where(Job.status.in_(ACTIVE))):
            return {"detail": "Another evolution is still running"}, 409
        recent = mine.where(
            Job.created > now() - timedelta(days=1), Job.status != "failed"
        )
        if await db.scalar(recent) >= evolve.daily():
            return {"detail": "Daily limit"}, 429
        job = Job(
            owner=user,
            kind="evolve",
            version_id=id,
            inputs={"goal": body.get("goal", "").strip(), "lang": body.get("lang")},
            snapshot={
                "rounds": evolve.ROUNDS,
                "train": body["train"],
                "test": body["test"],
                "step": None,
                "items": [],
            },
        )
        db.add(job)
        await db.flush()
        return await progress(db, job), 202


async def detail(id, user):
    async with Session() as db:
        job = await db.scalar(owned(user).where(Job.id == id))
        return await progress(db, job) if job else missing


async def code(id, n, user):
    async with Session() as db:
        job = await db.scalar(owned(user).where(Job.id == id))
    text = await asyncio.to_thread(evolve.read, id, n) if job else None
    return {"code": text} if text is not None else missing


async def cancel(id, user, **kwargs):
    async with Session.begin() as db:
        changed = await db.execute(
            update(Job)
            .where(
                Job.id == id,
                Job.kind == "evolve",
                Job.owner == user,
                Job.status.in_(ACTIVE),
            )
            .values(status="cancelled", finished=now(), slot=None)
        )
        return {"status": "cancelled"} if changed.rowcount else missing


async def adopt(id, user, body, **kwargs):
    """Save the winner as a new version, or as a strategy of its own.

    It was made from the version the evolution started with. If the strategy moved on
    since then, saving replaces those edits, so the caller has to name the version.
    """
    async with Session.begin() as db:
        # Serialize edits, including on SQLite which ignores FOR UPDATE.
        await db.execute(
            update(User).where(User.id == user).values(username=User.username)
        )
        job = await db.scalar(owned(user).where(Job.id == id))
        if not job or job.status != "succeeded" or not job.snapshot.get("best"):
            return missing
        base = await db.get(Version, job.version_id)
        pair = (
            await db.execute(
                visible(user).where(Version.strategy_id == base.strategy_id)
            )
        ).first()
        if not pair or pair[0].owner != user or not readable(*pair):
            return missing
        project, latest = pair
        if job.snapshot.get("adopted") or job.snapshot.get("copied"):
            return {"detail": "Already saved as a version"}, 409
        copy = body.get("copy")
        if not copy and latest.id not in (base.id, body.get("onto")):
            newer = {"version_id": latest.id, "revision": latest.revision}
            return {"detail": "Newer version", "latest": newer}, 409
        text = await asyncio.to_thread(evolve.read, id, job.snapshot["best"])
        if copy:
            project, latest = await create(
                db,
                strategy_dir() / base.code_ref,
                project.name[:115] + " (copy)",
                base.pool,
                base.params,
                base.limits,
                user,
                base,
            )
        try:
            saved = await asyncio.to_thread(revision, latest, text, body["note"])
        except ValueError as e:
            return {"detail": str(e)}, 400
        db.add(saved)
        await db.flush()
        done = {"copied": project.id} if copy else {"adopted": saved.revision}
        job.snapshot = {**job.snapshot, **done}
        return await describe(db, user, project, saved), 201
