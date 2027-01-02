"""Start, watch and adopt evolutions. The work happens in `oip.evolve`."""

import asyncio
from datetime import timedelta

from sqlalchemy import func, select, update

from oip import backtests, evolve
from oip.ai import accounts, credits, settings
from oip.api.chat import configured
from oip.api.handlers import describe, missing, visible
from oip.api.studio import lookup
from oip.api.tasks import ACTIVE, place
from oip.config import strategy_dir
from oip.db import Job, Project, Session, Version, now
from oip.evolve import budget, checkpoints
from oip.market import current_market
from oip.permissions import ai_allowed, ai_versions, protected
from oip.projects import create, revision


async def progress(db, job):
    hidden = {
        "memory",
        "floor",
        "starts",
        "pending_round",
        "admitted_evaluation",
        "remaining_tests",
        "test_result",
    }
    checks = {}
    links = job.inputs.get("checks", {})
    if links:
        children = await db.scalars(
            select(Job).where(
                Job.owner == job.owner,
                Job.version_id == job.version_id,
                Job.id.in_(links.values()),
            )
        )
        for child in children:
            checks[str(child.inputs["round"])] = check_status(child)
    tested = {
        k: {name: value for name, value in v.items() if name != "curve"}
        for k, v in (job.snapshot.get("test_result") or {}).items()
    }
    return {
        "id": job.id,
        "saved": checkpoints.saves(job),
        "test_result": tested,
        "checks": checks,
        "best": checkpoints.recommendation(job.snapshot["items"]),
        "version_id": job.version_id,
        "status": job.status,
        "position": await place(db, job),
        "error": job.error,
        "goal": job.inputs["goal"],
        "model": job.inputs.get("model"),
        "created": job.created.isoformat() + "Z",
        **{k: v for k, v in job.snapshot.items() if k not in hidden},
    }


def owned(user):
    return select(Job).where(
        Job.kind == "evolve",
        Job.owner == user,
        Job.version_id.in_(ai_versions()),
        Job.inputs["check_for"].as_string().is_(None),
        Job.version_id.in_(
            select(Version.id)
            .join(Project, Version.strategy_id == Project.id)
            .where(Project.owner == user, Project.deleted.is_(None))
        ),
    )


async def items(user, strategy=None):
    market = await asyncio.to_thread(current_market)
    train, test = await asyncio.to_thread(evolve.ranges, market)
    jobs = []
    async with Session() as db:
        estimate = await budget.estimates(db, user, strategy)
        _, estimate["remaining_tests"] = await backtests.available(db, user)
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
        "estimate": estimate,
    }


async def start(id, user, body, **kwargs):
    rounds = body.get("rounds", evolve.ROUNDS)
    if type(rounds) is not int or not 1 <= rounds <= 20:
        return {"detail": "Invalid round count"}, 400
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
        await credits.lock(db, user)
        pair = await lookup(db, user, id)
        if (
            not pair
            or not ai_allowed(*pair)
            or pair[0].owner != user
            or pair[0].community
        ):
            return missing
        if await protected(db, body.get("goal")):
            return {"detail": "Restricted content"}, 403
        mine = select(func.count()).where(backtests.searches(), Job.owner == user)
        if await db.scalar(mine.where(Job.status.in_(ACTIVE))):
            return {"detail": "Another evolution is still running"}, 409
        recent = mine.where(
            Job.created > now() - timedelta(days=1),
            Job.status != "failed",
        )
        if not settings.credits_enabled() and await db.scalar(recent) >= evolve.daily():
            return {"detail": "Daily limit"}, 429
        try:
            choice = (await accounts.resolve(db, user)).choice
            choice.expect(user, body.get("selection"))
            if error := await budget.insufficient(
                db, user, pair[1], choice, rounds, body.get("goal", "")
            ):
                return {"detail": error}, 429
            maximum, left = await backtests.available(db, user)
            if left < rounds + 3:
                detail, status = backtests.limit("daily", maximum)
                return dict(detail, required=rounds + 3, remaining=left), status
        except settings.Denied as exc:
            return {"detail": exc.reason}, exc.status
        job = Job(
            owner=user,
            kind="evolve",
            version_id=id,
            inputs={
                "goal": body.get("goal", "").strip(),
                "lang": body.get("lang"),
                "model": choice.payload(),
            },
            snapshot={
                "rounds": rounds,
                "remaining_tests": rounds + 3,
                "train": body["train"],
                "test": body["test"],
                "step": None,
                "items": [],
            },
        )
        if error := await backtests.admit(db, job):
            return error
        return await progress(db, job), 202


async def detail(id, user):
    async with Session() as db:
        job = await db.scalar(owned(user).where(Job.id == id))
        return await progress(db, job) if job else missing


def completed(job, n):
    if job and type(n) is int:
        return next((i for i in job.snapshot["items"] if i["n"] == n), None)


async def code(id, n, user):
    async with Session() as db:
        job = await db.scalar(owned(user).where(Job.id == id))
        if not completed(job, n):
            return missing
        text = await asyncio.to_thread(evolve.read, id, n)
        if text is None or await protected(db, text):
            return missing
        return {"code": text}


async def curve(id, n, user):
    async with Session() as db:
        job = await db.scalar(owned(user).where(Job.id == id))
        item = completed(job, n)
        if not item or item.get("error"):
            return missing
        return {
            "curve": await asyncio.to_thread(checkpoints.read_curve, id, n)
            if item.get("sampled")
            else None
        }


def check_status(child):
    return {
        "status": child.status,
        "result": child.snapshot.get("checked"),
        "error": child.error,
    }


async def check(id, n, user, **kwargs):
    async with Session.begin() as db:
        await credits.lock(db, user)
        job = await db.scalar(owned(user).where(Job.id == id).with_for_update())
        item = completed(job, n)
        if not item or item.get("error"):
            return missing
        if result := checkpoints.automatic(job.snapshot, n):
            return {
                "status": "failed" if result.get("error") else "succeeded",
                "result": result,
            }
        links = job.inputs.get("checks", {})
        if ref := links.get(str(n)):
            child = await db.get(Job, ref)
            return check_status(child) if child and child.owner == user else missing
        if job.status in ACTIVE and (
            n == 0
            or (
                job.snapshot.get("step") == "checking" and n == job.snapshot.get("best")
            )
        ):
            return {"detail": "Automatic test pending"}, 409
        child = Job(
            owner=user,
            kind="evolve",
            version_id=job.version_id,
            inputs={"check_for": id, "round": n, "goal": ""},
            snapshot={
                "items": [],
                "rounds": 0,
                "step": "checking",
                "train": job.snapshot["train"],
                "test": job.snapshot["test"],
            },
        )
        if error := await backtests.admit(db, child):
            return error
        job.inputs = dict(job.inputs, checks={**links, str(n): child.id})
        return check_status(child), 202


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
    """Save a completed round as a new version, or as a strategy of its own.

    It was made from the version the evolution started with. If the strategy moved on
    since then, saving replaces those edits, so the caller has to name the version.
    """
    async with Session.begin() as db:
        # Serialize edits, including on SQLite which ignores FOR UPDATE.
        await credits.lock(db, user)
        job = await db.scalar(owned(user).where(Job.id == id))
        if not job:
            return missing
        n = body.get("round", job.snapshot.get("best"))
        item = completed(job, n)
        if not n or not item or item.get("error") or item.get("score") is None:
            return missing
        base = await db.get(Version, job.version_id)
        pair = (
            await db.execute(
                visible(user).where(Version.strategy_id == base.strategy_id)
            )
        ).first()
        if not pair or pair[0].owner != user or not ai_allowed(*pair):
            return missing
        project, latest = pair
        saved_rounds = checkpoints.saves(job)
        if str(n) in saved_rounds:
            return {"detail": "Already saved as a version"}, 409
        copy = body.get("copy")
        if not copy and latest.id not in (base.id, body.get("onto")):
            newer = {"version_id": latest.id, "revision": latest.revision}
            return {"detail": "Newer version", "latest": newer}, 409
        text = await asyncio.to_thread(evolve.read, id, n)
        if not text or await protected(db, text, body["note"]):
            return missing
        tested = checkpoints.automatic(job.snapshot, n)
        if ref := job.inputs.get("checks", {}).get(str(n)):
            child = await db.get(Job, ref)
            tested = child.snapshot.get("checked") if child else None
        note = body["note"]
        if not tested or tested.get("error"):
            tag = "Untested" if job.inputs.get("lang") == "en" else "未检验"
            note = f"[{tag}] {note}"[:500]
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
            saved = await asyncio.to_thread(revision, latest, text, note)
        except ValueError as e:
            return {"detail": str(e)}, 400
        db.add(saved)
        await db.flush()
        done = {"copied": project.id} if copy else {"adopted": saved.revision}
        job.inputs = dict(job.inputs, saved={**saved_rounds, str(n): done})
        return await describe(db, user, project, saved), 201
