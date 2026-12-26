import asyncio
import hmac
import json
import os
import secrets
import unicodedata
from datetime import date, timedelta
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased
from starlette.responses import JSONResponse, Response

from oip.config import benchmark_code, defaults, secret, slippage, strategy_dir
from oip.db import (
    Close,
    DeviceSession,
    Follow,
    Job,
    Project,
    Result,
    Session,
    Shared,
    User,
    Version,
    now,
)
from oip.metrics import present, range_metrics
from oip.projects import create
from oip.strategy import check_params

hasher = PasswordHasher()
lifetime = 86400


def digest(token):
    return hmac.digest(secret(), token.encode(), "sha256").hex()


async def authenticate(apikey, required_scopes=None):
    async with Session() as session:
        uid = await session.scalar(
            select(DeviceSession.user_id).where(
                DeviceSession.token_hash == digest(apikey),
                DeviceSession.expires > now(),
            )
        )
        if uid:
            return {"sub": uid, "session": digest(apikey)}


def profile(account):
    return {"username": account.username, "name": account.nickname}


async def grant(session, account, response):
    """Sign this browser in and attach the cookie to the response."""
    token = secrets.token_urlsafe(32)
    await session.flush()
    await session.execute(delete(DeviceSession).where(DeviceSession.expires <= now()))
    session.add(
        DeviceSession(
            user_id=account.id,
            token_hash=digest(token),
            expires=now() + timedelta(seconds=lifetime),
        )
    )
    response.set_cookie(
        "oip",
        token,
        httponly=True,
        samesite="strict",
        secure=os.getenv("OIP_COOKIE_SECURE") == "1",
        max_age=lifetime,
    )
    return response


async def issue(session, account, status):
    response = JSONResponse(profile(account), status_code=status)
    return await grant(session, account, response)


async def register(body, **kwargs):
    hashed = await asyncio.to_thread(hasher.hash, body["password"])
    account = User(username=body["username"].lower(), password_hash=hashed)
    try:
        async with Session.begin() as session:
            session.add(account)
            return await issue(session, account, 201)
    except IntegrityError:
        return {"detail": "Username already taken"}, 409


async def login(body, **kwargs):
    async with Session.begin() as session:
        account = await session.scalar(
            select(User).where(User.username == body["username"].lower())
        )
        if account and account.password_hash:
            try:
                await asyncio.to_thread(
                    hasher.verify, account.password_hash, body["password"]
                )
                return await issue(session, account, 200)
            except VerifyMismatchError:
                pass
    return {"detail": "Invalid username or password"}, 401


async def logout(user, token_info, **kwargs):
    async with Session.begin() as session:
        await session.execute(
            delete(DeviceSession).where(
                DeviceSession.user_id == user,
                DeviceSession.token_hash == token_info["session"],
            )
        )
    response = Response(status_code=204)
    response.delete_cookie("oip")
    return response


async def me(user):
    async with Session() as session:
        return profile(await session.get(User, user))


async def rename(user, body, **kwargs):
    """Set the nickname shown in the forum. An empty one falls back to the username."""
    name = " ".join(body["name"].split())
    # Control and invisible characters could disguise a nickname. Emoji need the joiner.
    if any(unicodedata.category(c)[0] == "C" and c != "\u200d" for c in name) or (
        name and not any(unicodedata.category(c)[0] in "LNPS" for c in name)
    ):
        return {"detail": "Nickname contains unsupported characters"}, 400
    async with Session.begin() as session:
        account = await session.get(User, user)
        account.nickname = name or None
        return profile(account)


def access(user):
    public = or_(Project.official, Project.community)
    live = ~Project.withdrawn & Project.deleted.is_(None)
    return live & (or_(public, Project.owner == user) if user else public)


def versions(user):
    return (
        select(Project, Version)
        .join(Version, Version.strategy_id == Project.id)
        .where(access(user))
    )


def readable(project, version):
    return not version.restricted and (
        project.code_public or not (project.official or project.community)
    )


def visible(user):
    candidate = aliased(Version)
    latest = (
        select(candidate.id)
        .where(candidate.strategy_id == Project.id)
        .order_by(candidate.revision.desc(), candidate.id.desc())
        .limit(1)
        .correlate(Project)
        .scalar_subquery()
    )
    return (
        select(Project, Version).join(Version, Version.id == latest).where(access(user))
    )


def personal_metrics(metrics):
    # Label pre-migration results on read without rewriting historical artifacts.
    return {"accounting_version": "akquant-legacy", **metrics}


def summary(job):
    return {
        "id": job.id,
        "status": job.status,
        "error": job.error,
        "inputs": job.inputs,
        "snapshot": job.snapshot,
    }


async def describe(session, user, project, version):
    return (await describe_all(session, user, [(project, version)]))[0]


async def describe_all(session, user, pairs):
    """Read everything the list needs in a fixed number of queries."""
    ids = [version.id for _, version in pairs]
    closes = dict(
        (
            await session.execute(
                select(Shared.version_id, Close)
                .join(Close, Shared.close_id == Close.id)
                .where(Shared.version_id.in_(ids))
            )
        )
        .tuples()
        .all()
    )
    follows, jobs, results = set(), {}, {}
    if user:
        follows = set(
            await session.scalars(
                select(Follow.strategy_id).where(Follow.user_id == user)
            )
        )
        rank = func.row_number().over(
            partition_by=Job.version_id, order_by=(Job.created.desc(), Job.id.desc())
        )
        ranked = (
            select(Job.id, rank.label("rank"))
            .where(Job.owner == user, Job.kind == "backtest", Job.version_id.in_(ids))
            .subquery()
        )
        latest = select(ranked.c.id).where(ranked.c.rank == 1)
        for job in await session.scalars(select(Job).where(Job.id.in_(latest))):
            jobs[job.version_id] = job
        done = [job.id for job in jobs.values() if job.status == "succeeded"]
        results = dict(
            (
                await session.execute(
                    select(Result.job_id, Result.metrics).where(Result.job_id.in_(done))
                )
            )
            .tuples()
            .all()
        )
    synthetic = (Path(os.environ["OIP_DATA_DIR"]) / "SYNTHETIC").is_file()
    items = []
    for project, version in pairs:
        public = latest = None
        shown = project.official or project.community
        close = closes.get(version.id) if shown else None
        if close:
            public = {
                "status": "succeeded",
                "asof": close.day.isoformat(),
                "snapshot": close.snapshot,
                "metrics": close.metrics,
                "signal": present(close.signal),
            }
        if job := jobs.get(version.id):
            latest = summary(job)
            if job.status == "succeeded":
                latest["metrics"] = personal_metrics(results[job.id])
        following = shown and project.id in follows
        items.append(
            entry(user, project, version, synthetic, public, latest, following)
        )
    return items


def entry(user, project, version, synthetic, public, latest, following):
    return {
        "id": project.id,
        "name": project.name,
        "official": project.official,
        "mine": bool(user and project.owner == user),
        "community": project.community,
        "hidden": project.hidden,
        "code_public": project.code_public,
        "readable": readable(project, version),
        "placeholder": version.placeholder,
        "note": version.note if not project.community else None,
        "standard_start": version.standard_start.isoformat()
        if version.standard_start
        else None,
        "standard_end": version.standard_end.isoformat()
        if version.standard_end
        else None,
        "benchmark": benchmark_code(),
        "synthetic": synthetic,
        "version_id": version.id,
        "revision": version.revision,
        "kind": version.kind,
        "source_id": version.source_id,
        "pool": version.pool,
        "params": version.params,
        "limits": version.limits,
        "latest": latest,
        "shared": public,
        "following": following,
        "profile_draft": version.profile_draft,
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
        query = visible(user)
        if not user or not (await session.get(User, user)).is_admin:
            query = query.where(~Project.hidden)
        pairs = (
            await session.execute(query.order_by(Project.official.desc(), Project.name))
        ).all()
        return await describe_all(session, user, pairs)


async def detail(id, user=None):
    async with Session() as session:
        pair = (await session.execute(visible(user).where(Project.id == id))).first()
        if not pair:
            return missing
        item = await describe(session, user, *pair)
        if item["mine"] and not item["community"]:
            history = []
            for version in await session.scalars(
                select(Version)
                .where(Version.strategy_id == id)
                .order_by(Version.revision.desc())
            ):
                metrics = await session.scalar(
                    select(Result.metrics)
                    .join(Job)
                    .where(Job.owner == user, Job.version_id == version.id)
                    .order_by(Job.id.desc())
                    .limit(1)
                )
                history.append(
                    {
                        "version_id": version.id,
                        "note": version.note,
                        "revision": version.revision,
                        "source_id": version.source_id,
                        "summary": version.summary,
                        "highlights": version.highlights,
                        "how_it_works": version.how_it_works,
                        "pool": version.pool,
                        "kind": version.kind,
                        "metrics": personal_metrics(metrics) if metrics else None,
                        "readable": readable(pair[0], version),
                    }
                )
            item["history"] = history
        return item


async def edit_description(id, user, body, **kwargs):
    async with Session.begin() as session:
        pair = (
            await session.execute(
                visible(user).where(
                    Project.id == id, Project.owner == user, ~Project.community
                )
            )
        ).first()
        if not pair:
            return missing
        if "name" in body:
            name = " ".join(body["name"].split())
            if not name:
                return {"detail": "Name required"}, 400
            pair[0].name = name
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
        clone[1].restricted = not readable(project, version)
        return await describe(session, user, *clone), 201


async def submit(body, user, **kwargs):
    async with Session.begin() as session:
        pair = (
            await session.execute(
                versions(user).where(Version.id == body["version_id"])
            )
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
        if "request_id" in body:
            inputs["request_id"] = body["request_id"]
        inputs["slippage_bps"] = slippage()
        inputs["oos_start"] = (
            version.oos_start.isoformat() if version.oos_start else None
        )
        inputs["benchmark"] = benchmark_code()
        options, benchmark = defaults(
            inputs["start"], inputs["end"], inputs["benchmark"], inputs["slippage_bps"]
        )
        job = Job(
            owner=user,
            version_id=version.id,
            inputs=inputs,
            snapshot={
                "engine": options,
                "benchmark": benchmark,
                "code_digest": version.digest,
            },
        )
        session.add(job)
        await session.flush()
        return summary(job), 202


async def owned(session, id, user):
    return await session.scalar(
        select(Job).where(Job.id == id, Job.kind == "backtest", Job.owner == user)
    )


async def status(id, user):
    async with Session() as session:
        job = await owned(session, id, user)
        return summary(job) if job else missing


def read_result(result, day, snapshot, start=None):
    def read(key):
        return json.loads((strategy_dir() / result.files[key]).read_text("utf-8"))

    if start:
        return range_metrics(read("curve"), start)
    if day:
        positions = read("positions")
        if day not in positions:
            return missing
        return {
            "positions": positions[day],
            "trades": [t for t in read("trades") if t["date"] == day],
        }
    return {
        "metrics": personal_metrics(
            read("metrics") if "metrics" in result.files else result.metrics
        ),
        "curve": read("curve"),
        "snapshot": snapshot,
        "trade_days": sorted({t["date"] for t in read("trades")}),
    }


async def result(id, user, day=None, start=None):
    async with Session() as session:
        job = await owned(session, id, user)
        if not job:
            return missing
        if job.status != "succeeded":
            return {"detail": job.error or job.status}, 409
        stored = await session.get(Result, id)
    try:
        return await asyncio.to_thread(read_result, stored, day, job.snapshot, start)
    except (OSError, json.JSONDecodeError):
        return {"detail": "Result files unavailable. Check storage or run again."}, 503
