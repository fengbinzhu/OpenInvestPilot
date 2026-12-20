import asyncio
import hmac
import json
import os
import secrets
from datetime import date, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from starlette.responses import JSONResponse, Response

from oip.config import secret, slippage, strategy_dir
from oip.db import Job, Project, Result, Session, User, Version, now
from oip.projects import create
from oip.strategy import check_params

hasher = PasswordHasher()
lifetime = 86400


def digest(token):
    return hmac.digest(secret(), token.encode(), "sha256").hex()


async def authenticate(apikey, required_scopes=None):
    async with Session() as session:
        uid = await session.scalar(
            select(User.id).where(
                User.session_hash == digest(apikey), User.expires > now()
            )
        )
        if uid:
            return {"sub": uid}


def issue(account, status):
    token = secrets.token_urlsafe(32)
    account.session_hash = digest(token)
    account.expires = now() + timedelta(seconds=lifetime)
    response = JSONResponse({"username": account.username}, status_code=status)
    response.set_cookie(
        "oip",
        token,
        httponly=True,
        samesite="strict",
        secure=os.getenv("OIP_COOKIE_SECURE") == "1",
        max_age=lifetime,
    )
    return response


async def register(body, **kwargs):
    hashed = await asyncio.to_thread(hasher.hash, body["password"])
    account = User(username=body["username"].lower(), password_hash=hashed)
    try:
        async with Session.begin() as session:
            session.add(account)
            return issue(account, 201)
    except IntegrityError:
        return {"detail": "Username already taken"}, 409


async def login(body, **kwargs):
    async with Session.begin() as session:
        account = await session.scalar(
            select(User).where(User.username == body["username"].lower())
        )
        if account:
            try:
                await asyncio.to_thread(
                    hasher.verify, account.password_hash, body["password"]
                )
                return issue(account, 200)
            except VerifyMismatchError:
                pass
    return {"detail": "Invalid username or password"}, 401


async def logout(user, **kwargs):
    async with Session.begin() as session:
        await session.execute(
            update(User).where(User.id == user).values(session_hash=None, expires=None)
        )
    response = Response(status_code=204)
    response.delete_cookie("oip")
    return response


async def me(user):
    async with Session() as session:
        return {"username": (await session.get(User, user)).username}


def visible(user):
    return (
        select(Project, Version)
        .join(Version, Version.strategy_id == Project.id)
        .where(
            or_(Project.official.is_(True), Project.owner == user)
            if user
            else Project.official.is_(True)
        )
    )


def summary(job):
    return {
        "id": job.id,
        "status": job.status,
        "error": job.error,
        "inputs": job.inputs,
        "snapshot": job.snapshot,
    }


async def describe(session, user, project, version):
    latest = None
    if user:
        job = await session.scalar(
            select(Job)
            .where(Job.owner == user, Job.version_id == version.id)
            .order_by(Job.created.desc(), Job.id.desc())
            .limit(1)
        )
        if job:
            latest = summary(job)
            if job.status == "succeeded":
                latest["metrics"] = (await session.get(Result, job.id)).metrics
    return {
        "id": project.id,
        "name": project.name,
        "official": project.official,
        "version_id": version.id,
        "source_id": version.source_id,
        "pool": version.pool,
        "params": version.params,
        "limits": version.limits,
        "latest": latest,
        "tags": version.tags or [],
        "oos_start": version.oos_start.isoformat() if version.oos_start else None,
        "summary": version.summary or "",
        "how_it_works": version.how_it_works or "",
        "highlights": version.highlights or "",
        "rebalance_frequency": version.rebalance_frequency,
        "rebalance_threshold": version.rebalance_threshold,
    }


missing = ({"detail": "Not found"}, 404)


async def strategies(user=None):
    async with Session() as session:
        pairs = (
            await session.execute(
                visible(user).order_by(Project.official.desc(), Project.name)
            )
        ).all()
        return [await describe(session, user, *pair) for pair in pairs]


async def detail(id, user=None):
    async with Session() as session:
        pair = (await session.execute(visible(user).where(Project.id == id))).first()
        return await describe(session, user, *pair) if pair else missing


async def edit_description(id, user, body, **kwargs):
    async with Session.begin() as session:
        pair = (
            await session.execute(
                visible(user).where(Project.id == id, Project.owner == user)
            )
        ).first()
        if not pair:
            return missing
        for field in ("summary", "how_it_works", "highlights"):
            if field in body:
                setattr(pair[1], field, body[field].strip())
        return await describe(session, user, *pair)


async def copy_strategy(id, user, **kwargs):
    async with Session.begin() as session:
        pair = (await session.execute(visible(user).where(Project.id == id))).first()
        if not pair:
            return missing
        project, version = pair
        clone = await create(
            session,
            strategy_dir() / version.code_ref,
            project.name[:115] + " (copy)",
            version.pool,
            version.params,
            version.limits,
            user,
            version,
        )
        return await describe(session, user, *clone), 201


async def submit(body, user, **kwargs):
    async with Session.begin() as session:
        pair = (
            await session.execute(visible(user).where(Version.id == body["version_id"]))
        ).first()
        if not pair:
            return missing
        version = pair[1]
        try:
            if date.fromisoformat(body["start"]) >= date.fromisoformat(body["end"]):
                raise ValueError("Start must precede end")
            check_params(version.limits, body["params"])
        except ValueError as exc:
            return {"detail": str(exc)}, 400
        inputs = {k: body[k] for k in ("start", "end", "params")}
        inputs["slippage_bps"] = slippage()
        inputs["oos_start"] = (
            version.oos_start.isoformat() if version.oos_start else None
        )
        inputs["benchmark"] = os.getenv("OIP_BENCHMARK", "000852")
        job = Job(owner=user, version_id=version.id, inputs=inputs)
        session.add(job)
        await session.flush()
        return summary(job), 202


async def owned(session, id, user):
    return await session.scalar(select(Job).where(Job.id == id, Job.owner == user))


async def status(id, user):
    async with Session() as session:
        job = await owned(session, id, user)
        return summary(job) if job else missing


def read_result(result, day, snapshot):
    def read(key):
        return json.loads((strategy_dir() / result.files[key]).read_text("utf-8"))

    if day:
        positions = read("positions")
        if day not in positions:
            return missing
        return {
            "positions": positions[day],
            "trades": [t for t in read("trades") if t["date"] == day],
        }
    return {"metrics": result.metrics, "curve": read("curve"), "snapshot": snapshot}


async def result(id, user, day=None):
    async with Session() as session:
        job = await owned(session, id, user)
        if not job:
            return missing
        if job.status != "succeeded":
            return {"detail": job.error or job.status}, 409
        stored = await session.get(Result, id)
    try:
        return await asyncio.to_thread(read_result, stored, day, job.snapshot)
    except (OSError, json.JSONDecodeError):
        return {"detail": "Result files unavailable. Check storage or run again."}, 503
