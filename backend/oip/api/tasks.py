"""Everything a user has running or has run: backtests, evolutions and generations."""

from sqlalchemy import func, select, update

from oip.api.compare import older, open_to
from oip.api.handlers import missing, personal_metrics, summary
from oip.db import Job, Project, Result, Session, Version, now
from oip.permissions import ai_versions

ACTIVE = ("queued", "running")
PAGE = 30


async def place(db, job):
    """Position in the line. Evolutions have a line of their own."""
    if job.status != "queued":
        return None
    evolve = Job.kind == "evolve"
    return 1 + await db.scalar(
        select(func.count()).where(
            Job.status == "queued",
            evolve if job.kind == "evolve" else ~evolve,
            Job.id < job.id,
        )
    )


def running(user):
    return select(func.count()).where(Job.owner == user, Job.status.in_(ACTIVE))


def evolution(state):
    scores = {i["n"]: i["score"] for i in state["items"]}
    best = state.get("best")
    return {
        "rounds": state["rounds"],
        "round": max(0, len(state["items"]) - 1),
        "step": state["step"],
        "better": bool(best),
        "from": scores.get(0),
        "to": scores.get(best),
    }


async def items(user, state="active", before=None):
    async with Session() as db:
        active = Job.status.in_(ACTIVE)
        query = (
            select(Job, Version, Project, Result.metrics)
            .join(Version, Job.version_id == Version.id)
            .join(Project, Version.strategy_id == Project.id)
            .outerjoin(Result, Result.job_id == Job.id)
            .where((Job.kind != "evolve") | Job.version_id.in_(ai_versions()))
            .where(Job.owner == user, active if state == "active" else ~active)
        )
        if before:
            last = await db.get(Job, before)
            if not last or last.owner != user:
                return missing
            query = older(query, last)
        query = query.order_by(Job.created.desc(), Job.id.desc()).limit(PAGE + 1)
        rows = (await db.execute(query)).all()
        found = []
        targets = {(r[0].snapshot or {}).get("project_id") for r in rows} - {None}
        gone = set(
            await db.scalars(
                select(Project.id).where(
                    Project.id.in_(targets), Project.deleted.is_not(None)
                )
            )
        )
        for job, version, project, metrics in rows[:PAGE]:
            made = job.kind == "generate"  # Its version is only the template
            target = (job.snapshot or {}).get("project_id") if made else project.id
            item = {
                **summary(job),
                "snapshot": None,
                "kind": job.kind,
                "position": await place(db, job),
                "strategy_id": target
                if (target not in gone if made else open_to(user, project))
                else None,
                "version_id": None if made else version.id,
                "name": None if made else project.name,
                "revision": None if made else version.revision,
                "metrics": personal_metrics(metrics) if metrics else None,
                "evolution": evolution(job.snapshot) if job.kind == "evolve" else None,
            }
            for key in ("created", "started", "finished"):
                at = getattr(job, key)
                item[key] = at.isoformat() + "Z" if at else None
            found.append(item)
        return {
            "items": found,
            "more": len(rows) > PAGE,
            "active": await db.scalar(running(user)),
        }


async def cancel(id, user, **kwargs):
    async with Session.begin() as db:
        done = await db.execute(
            update(Job)
            .where(Job.id == id, Job.owner == user, Job.status.in_(ACTIVE))
            .values(status="cancelled", finished=now(), slot=None)
        )
        return {"status": "cancelled"} if done.rowcount else missing
