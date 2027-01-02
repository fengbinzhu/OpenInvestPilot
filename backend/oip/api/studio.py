"""Studio only reads and validates source. The worker runs it."""

import asyncio
import difflib
import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import select, update

from oip import backtests
from oip.api.handlers import describe, missing, versions, visible
from oip.api.tasks import ACTIVE, place
from oip.config import generation_timeout, strategy_dir
from oip.db import Job, Paper, Project, Session, User, Version, now
from oip.editing import check_code
from oip.engine.bundle import LEGACY, MARKETS, rules
from oip.engine.identity import identity
from oip.generate import placeholder
from oip.market import current_market, publication_status
from oip.permissions import protected, readable
from oip.projects import create, revision
from oip.strategy import heading


def source(v):
    return (strategy_dir() / v.code_ref / "strategy.py").read_bytes().decode("utf8")


async def lookup(db, user, id):
    return (await db.execute(versions(user).where(Version.id == id))).first()


async def code(id, user=None):
    async with Session() as db:
        pair = await lookup(db, user, id)
        viewer = await db.get(User, user) if user else None
        if not pair or not readable(*pair, viewer):
            return missing
        p, v = pair
        body = await asyncio.to_thread(source, v)
        result = {
            "code": body,
            "editable": v.engine == "aqtrader" and not (p.official or p.community),
        }
        parent = await lookup(db, user, v.source_id) if v.source_id else None
        if parent and readable(*parent, viewer):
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
        viewer = await db.get(User, user) if user else None
        if not pair or not readable(*pair, viewer):
            return missing
        p, v = pair
        latest = (await db.execute(visible(user).where(Project.id == p.id))).first()
        if latest[1].id != id:
            return {"detail": "Version changed. Reload before saving."}, 409
        if v.engine != "aqtrader":
            return {"detail": LEGACY}, 409
        if await protected(db, body["note"], None if v.locked else body["code"]):
            return {"detail": "Restricted content"}, 403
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
    name_market = body.get("market", "AShare")
    try:
        kind, _ = await asyncio.to_thread(check_code, code, market=name_market)
    except ValueError as e:
        return {"detail": str(e)}, 400
    market = await asyncio.to_thread(current_market)
    if not name or (
        stock and (kind == "cross" or stock not in market.pools[name_market])
    ):
        return {"detail": "Check the name and the stock"}, 400
    meta = {
        "name": name,
        "market": name_market,
        "kind": kind,
        "pool": [stock] if stock else [],
    }
    try:
        resolved = await asyncio.to_thread(identity, code, meta)
    except ValueError:
        return {"detail": "Invalid symbols, market or schedule"}, 400
    if (
        (kind == "time" and len(resolved["pool"]) > 1)
        or len(set(resolved["pool"])) != len(resolved["pool"])
        or not set(resolved["pool"]) <= market.pools[name_market]
    ):
        return {"detail": "Unknown instrument"}, 400
    if kind == "time" and not resolved["pool"]:
        default = (
            "sh.510300"
            if name_market == "AShareETF" and not market.synthetic
            else "sz.000001"
        )
        meta["pool"] = [default]
    meta |= {"params": {}, "limits": {}}
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        (folder / "strategy.py").write_bytes(code.encode("utf8"))
        (folder / "version.json").write_text(json.dumps(meta), "utf8")
        (folder / "params.json").write_text("{}", "utf8")
        async with Session.begin() as db:
            if await protected(db, code, name):
                return {"detail": "Restricted content"}, 403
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
        if v.engine != "aqtrader":
            return {"detail": LEGACY}, 409
        if v.locked and not (await db.get(User, user)).is_admin:
            return missing
        if await protected(db, body["name"]):
            return {"detail": "Restricted content"}, 403
        if body["code_public"] and (v.locked or not readable(p, v)):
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
    market = await asyncio.to_thread(publication_status)
    async with Session() as db:
        jobs = await db.scalars(
            select(Job)
            .where(Job.kind == "generate", Job.owner == user)
            .order_by(Job.id.desc())
            .limit(10)
        )
        return {
            "pool": sorted(market.pool),
            "markets": {
                name: {
                    "pool": sorted(market.pools[name]),
                    "universes": sorted(rules(name)["universe_benchmarks"]),
                }
                for name in MARKETS
            },
            "placeholder": placeholder(),
            "jobs": [await progress(db, j) for j in jobs],
        }


async def generate(user, body, **kwargs):
    market = await asyncio.to_thread(current_market)
    name = body.get("market", "AShare")
    group = body.get("universe")
    if (
        not body["constraints"].strip()
        or not set(body["pool"]) <= market.pools[name]
        or (not group and not body["pool"])
        or (group and (group not in rules(name)["universe_benchmarks"] or body["pool"]))
        or (body["kind"] == "time" and len(body["pool"]) != 1)
    ):
        return {
            "detail": "Choose one instrument for timing, or a pool or universe for rotation"
        }, 400
    async with Session.begin() as db:
        await backtests.lock(db, user)
        if await protected(db, body["constraints"]):
            return {"detail": "Restricted content"}, 403
        job = Job(
            owner=user,
            kind="generate",
            version_id=None,
            inputs=body,
            snapshot={"placeholder": placeholder() or body.get("template_only", False)},
        )
        if error := await backtests.admit(db, job):
            return error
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
