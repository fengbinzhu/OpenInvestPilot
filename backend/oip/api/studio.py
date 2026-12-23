"""Studio only reads and validates source. The worker runs it."""

import asyncio
import difflib
import json
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import func, select, update

from oip.api.handlers import describe, missing, readable, versions, visible
from oip.api.tasks import ACTIVE, place
from oip.config import generation_timeout, strategy_dir
from oip.db import Comment, Job, Paper, Project, Session, User, Version, now
from oip.editing import check_code
from oip.generate import placeholder
from oip.market import current_market
from oip.projects import create, revision
from oip.strategy import heading


def source(v):
    return (strategy_dir() / v.code_ref / "strategy.py").read_bytes().decode("utf8")


async def lookup(db, user, id):
    return (await db.execute(versions(user).where(Version.id == id))).first()


async def code(id, user=None):
    async with Session() as db:
        pair = await lookup(db, user, id)
        if not pair or not readable(*pair):
            return missing
        p, v = pair
        body = await asyncio.to_thread(source, v)
        result = {
            "code": body,
            "editable": not (p.official or p.community),
        }
        parent = await lookup(db, user, v.source_id) if v.source_id else None
        if parent and readable(*parent):
            previous = await asyncio.to_thread(source, parent[1])

            def diff():
                return "\n".join(
                    difflib.unified_diff(
                        previous.splitlines(),
                        body.splitlines(),
                        "source",
                        "current",
                        lineterm="",
                    )
                )

            result.update(diff=await asyncio.to_thread(diff), base_id=v.source_id)
        return result


async def edit(id, user, body, **kwargs):
    async with Session.begin() as db:
        # Serialize edits, including on SQLite which ignores FOR UPDATE.
        lock = await db.execute(
            update(Project)
            .where(
                Project.owner == user,
                ~Project.community,
                Project.id
                == select(Version.strategy_id)
                .where(Version.id == id)
                .scalar_subquery(),
            )
            .values(name=Project.name)
        )
        if not lock.rowcount:
            return missing
        pair = await lookup(db, user, id)
        if not pair or not readable(*pair):
            return missing
        p, v = pair
        latest = (await db.execute(visible(user).where(Project.id == p.id))).first()
        if latest[1].id != id:
            return {"detail": "Version changed. Reload before saving."}, 409
        if not body["note"].strip():
            return {"detail": "Change summary required"}, 400
        try:
            saved = await asyncio.to_thread(revision, v, body["code"], body["note"])
        except ValueError as e:
            return {"detail": str(e)}, 400
        db.add(saved)
        await db.flush()
        return await describe(db, user, p, saved), 201


async def draft(user, body, **kwargs):
    """Create a private strategy from a whole file, for example one written by the AI."""
    code, name = body["code"], " ".join(body["name"].split())
    stock = body.get("symbol")
    try:
        kind, _ = await asyncio.to_thread(check_code, code)
    except ValueError as e:
        return {"detail": str(e)}, 400
    market = await asyncio.to_thread(current_market)
    if not name or (stock and (kind == "cross" or stock not in market.pool)):
        return {"detail": "Check the name and the stock"}, 400
    meta = {"name": name, "kind": kind, "pool": [stock] if stock else []}
    meta |= {"params": {}, "limits": {}}
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        (folder / "strategy.py").write_bytes(code.encode("utf8"))
        (folder / "version.json").write_text(json.dumps(meta), "utf8")
        (folder / "params.json").write_text("{}", "utf8")
        async with Session.begin() as db:
            project, version = await create(
                db, folder, name, meta["pool"], {}, {}, user
            )
            version.summary = heading(code)["summary"]
            version.oos_start = date.today()
            return await describe(db, user, project, version), 201


async def publish(id, user, body, **kwargs):
    async with Session.begin() as db:
        pair = await lookup(db, user, id)
        if not pair or pair[0].owner != user or pair[0].community:
            return missing
        p, v = pair
        if body["code_public"] and not readable(p, v):
            return {"detail": "Source code is restricted"}, 403
        if not body["name"].strip():
            return {"detail": "Name required"}, 400
        public, snapshot = await create(
            db,
            strategy_dir() / v.code_ref,
            body["name"].strip(),
            v.pool,
            v.params,
            v.limits,
            user,
            v,
        )
        public.community = True
        public.code_public = body["code_public"]
        return await describe(db, user, public, snapshot), 201


async def withdraw(id, user, **kwargs):
    async with Session.begin() as db:
        changed = await db.execute(
            update(Project)
            .where(
                Project.id == id,
                Project.community,
                Project.owner == user,
                ~Project.withdrawn,
            )
            .values(withdrawn=True)
        )
        if not changed.rowcount:
            return missing
        await db.execute(
            update(Paper)
            .where(
                Paper.owner != user,
                Paper.version_id.in_(
                    select(Version.id).where(Version.strategy_id == id)
                ),
            )
            .values(frozen=True)
        )
        return {"withdrawn": True}


async def deleted(user):
    async with Session() as db:
        rows = await db.scalars(
            select(Project)
            .where(Project.owner == user, Project.deleted.is_not(None))
            .order_by(Project.deleted.desc())
        )
        return [
            {"id": p.id, "name": p.name, "deleted": p.deleted.isoformat() + "Z"}
            for p in rows
        ]


async def remove(id, user, **kwargs):
    """Hide a private strategy. Files and results stay, so it can be restored."""
    async with Session.begin() as db:
        # Marked first, so a simulated investment made meanwhile waits for the row.
        done = await db.execute(
            update(Project)
            .where(
                Project.id == id,
                Project.owner == user,
                ~Project.community,
                Project.deleted.is_(None),
            )
            .values(deleted=now())
        )
        if not done.rowcount:
            return missing
        ids = select(Version.id).where(Version.strategy_id == id)
        if await db.scalar(
            select(Paper.id)
            .where(Paper.version_id.in_(ids), Paper.closed.is_(None))
            .limit(1)
        ):
            await db.rollback()
            return {"detail": "Sell the simulated investment first"}, 409
        await db.execute(
            update(Job)
            .where(Job.version_id.in_(ids), Job.owner == user, Job.status.in_(ACTIVE))
            .values(status="cancelled", finished=now(), slot=None)
        )
        return {"deleted": True}


async def restore(id, user, **kwargs):
    async with Session.begin() as db:
        done = await db.execute(
            update(Project)
            .where(
                Project.id == id,
                Project.owner == user,
                Project.deleted.is_not(None),
            )
            .values(deleted=None)
        )
        return {"deleted": False} if done.rowcount else missing


async def comments(id, user=None):
    async with Session() as db:
        if not await lookup(db, None, id):
            return missing
        admin = user and (await db.get(User, user)).is_admin
        rows = await db.execute(
            select(Comment, User.username)
            .join(User)
            .where(Comment.version_id == id)
            .order_by(Comment.created, Comment.id)
        )
        return [
            {
                "id": c.id,
                "author": name,
                "text": c.text,
                "parent_id": c.parent_id,
                "created": c.created.isoformat() + "Z",
                "can_delete": bool(c.text and (admin or user == c.owner)),
            }
            for c, name in rows
        ]


async def comment(id, user, body, **kwargs):
    async with Session.begin() as db:
        await db.execute(
            update(User).where(User.id == user).values(username=User.username)
        )
        if not await lookup(db, None, id):
            return missing
        count = await db.scalar(
            select(func.count())
            .select_from(Comment)
            .where(
                Comment.owner == user, Comment.created >= now() - timedelta(seconds=60)
            )
        )
        if count >= 5:
            return {"detail": "At most five comments per minute"}, 429
        parent = body.get("parent_id")
        if parent is not None:
            row = await db.get(Comment, parent)
            if not row or row.version_id != id or row.parent_id or not row.text:
                return {"detail": "Reply to a top-level comment on this version"}, 400
        if not body["text"].strip():
            return {"detail": "Comment required"}, 400
        item = Comment(
            owner=user, version_id=id, parent_id=parent, text=body["text"].strip()
        )
        db.add(item)
        await db.flush()
        return {"id": item.id}, 201


async def delete_comment(id, user, **kwargs):
    async with Session.begin() as db:
        item = await db.get(Comment, id)
        if not item or not await lookup(db, None, item.version_id):
            return missing
        if item.owner != user and not (await db.get(User, user)).is_admin:
            return {"detail": "Forbidden"}, 403
        item.text = None
        return {"deleted": True}


async def progress(db, job):
    return {
        "id": job.id,
        "status": job.status,
        "position": await place(db, job),
        "limit": generation_timeout(),
        "error": job.error,
        **job.snapshot,
    }


async def studio(user):
    market = await asyncio.to_thread(current_market)
    async with Session() as db:
        jobs = await db.scalars(
            select(Job)
            .where(Job.kind == "generate", Job.owner == user)
            .order_by(Job.id.desc())
            .limit(10)
        )
        return {
            "pool": sorted(market.pool),
            "placeholder": placeholder(),
            "jobs": [await progress(db, j) for j in jobs],
        }


async def generate(user, body, **kwargs):
    market = await asyncio.to_thread(current_market)
    if (
        not body["constraints"].strip()
        or not set(body["pool"]) <= market.pool
        or (body["kind"] == "time" and len(body["pool"]) != 1)
    ):
        return {
            "detail": "Choose historical CSI300 constituents (one for timing) and enter constraints"
        }, 400
    async with Session.begin() as db:
        template = "trend" if body["kind"] == "time" else "rotation"
        pair = (await db.execute(visible(None).where(Project.id == template))).first()
        if not pair:
            return {"detail": "Seed the built-in examples first"}, 409
        job = Job(
            owner=user,
            kind="generate",
            version_id=pair[1].id,
            inputs=body,
            snapshot={"placeholder": placeholder()},
        )
        db.add(job)
        await db.flush()
        return await progress(db, job), 202


async def generation(id, user):
    async with Session() as db:
        j = await db.scalar(
            select(Job).where(Job.id == id, Job.kind == "generate", Job.owner == user)
        )
        return await progress(db, j) if j else missing


async def cancel(id, user, **kwargs):
    async with Session.begin() as db:
        changed = await db.execute(
            update(Job)
            .where(
                Job.id == id,
                Job.kind == "generate",
                Job.owner == user,
                Job.status.in_(["queued", "running"]),
            )
            .values(status="cancelled", finished=now(), slot=None)
        )
        return {"status": "cancelled"} if changed.rowcount else missing
