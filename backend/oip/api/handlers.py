import asyncio
import hmac
import json
import os
import secrets
from contextvars import ContextVar
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import aliased
from starlette.responses import JSONResponse, Response

from oip import backtests
from oip.api.previews import conditional, miniature, preview, published_previews
from oip.calendar_clock import next_investment, next_rebalance, periodic
from oip.catalog import CATALOG, FEATURED
from oip.config import guest_enabled, secret, slippage, strategy_dir
from oip.data import feeds
from oip.data.securities import snapshot_names
from oip.db import (
    Close,
    DailyState,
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
    uid,
)
from oip.engine.bundle import LEGACY, options
from oip.errors import clean
from oip.market import publication_status
from oip.metrics import present, range_metrics
from oip.people import ReservedNickname, automatic, nickname, public_identity
from oip.permissions import ai_allowed, guest_scope, protected, readable, released
from oip.projects import create
from oip.strategy import check_params

DAY = 86400
TRIAL_DAYS = 30
MEMBER_TTL = 30 * DAY
RENEW_EVERY = timedelta(hours=1)
# A request-local outbox also works across middleware that forks an ASGI task.
renewal = ContextVar("session_renewal", default=None)


def digest(token):
    return hmac.digest(secret(), token.encode(), "sha256").hex()


def session_cookie(response, token, ttl):
    response.set_cookie(
        "oip",
        token,
        httponly=True,
        samesite="strict",
        secure=os.getenv("OIP_COOKIE_SECURE") == "1",
        max_age=ttl,
    )


async def authenticate(apikey, required_scopes=None):
    key = digest(apikey)
    stamp = now()
    async with Session.begin() as session:
        row = (
            await session.execute(
                select(
                    DeviceSession.user_id,
                    DeviceSession.expires,
                    DeviceSession.admin_at_login,
                    User.is_admin,
                )
                .join(User, User.id == DeviceSession.user_id)
                .where(DeviceSession.token_hash == key, DeviceSession.expires > stamp)
            )
        ).one_or_none()
        if not row:
            return None
        uid, expires, admin, current = row
        if admin != current:
            # Also fail closed if an operator edited a role outside oip.admin.
            await session.execute(
                delete(DeviceSession).where(DeviceSession.token_hash == key)
            )
            return None
        guest_user = uid.startswith("guest-")
        if guest_user and not (guest_enabled() and guest_scope.get()):
            return None
        outbox = renewal.get()
        until = stamp + timedelta(seconds=MEMBER_TTL)
        if (
            not guest_user
            and not admin
            and outbox is not None
            and expires <= until - RENEW_EVERY
        ):
            # Never insert a missing session, or shorten a concurrent renewal.
            refreshed = await session.execute(
                update(DeviceSession)
                .where(
                    DeviceSession.token_hash == key,
                    DeviceSession.expires > stamp,
                    DeviceSession.expires <= until - RENEW_EVERY,
                    DeviceSession.admin_at_login.is_(False),
                )
                .values(expires=until)
            )
            if refreshed.rowcount:
                cookie = Response()
                session_cookie(cookie, apikey, MEMBER_TTL)
                outbox.append(cookie.headers["set-cookie"].encode("latin1"))
        return {"sub": uid, "session": key}


def profile(account):
    visible = public_identity(
        account.username, account.nickname, account.email, admin=account.is_admin
    )
    fields = {"username": account.username, "name": visible["name"]}
    if automatic(account.username):
        fields["automatic"] = True
    if (account.id or "").startswith("guest-"):
        fields["guest"] = True
    return fields


async def guest(user=None, **kwargs):
    if not guest_enabled():
        return missing
    async with Session.begin() as db:
        if user:
            return profile(await db.get(User, user))
        account = User(
            id="guest-" + uid(),
            username="guest-" + uid(),
            password_hash="",
            alerts=False,
        )
        db.add(account)
        return await issue(db, account, 201)


async def grant(session, account, response):
    """Sign this browser in and attach the cookie to the response."""
    from oip.ai.credits import issue as issue_credits

    token = secrets.token_urlsafe(32)
    await session.flush()
    await issue_credits(session, account.id)
    ttl = DAY if account.is_admin else MEMBER_TTL
    if account.id.startswith("guest-"):
        ttl = TRIAL_DAYS * DAY
    await session.execute(delete(DeviceSession).where(DeviceSession.expires <= now()))
    session.add(
        DeviceSession(
            user_id=account.id,
            token_hash=digest(token),
            admin_at_login=account.is_admin,
            expires=now() + timedelta(seconds=ttl),
        )
    )
    session_cookie(response, token, ttl)
    return response


async def issue(session, account, status):
    response = JSONResponse(profile(account), status_code=status)
    return await grant(session, account, response)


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
    async with Session.begin() as session:
        account = await session.get(User, user)
        try:
            account.nickname = nickname(
                body["name"], account.email, admin=account.is_admin
            )
        except ReservedNickname:
            return {
                "code": "reserved_nickname",
                "field": "nickname",
                "detail": "Reserved nickname",
            }, 400
        except ValueError:
            return {"detail": "Nickname contains unsupported characters"}, 400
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


def execution(version):
    runnable = version.engine == "aqtrader"
    return {
        "engine": version.engine,
        "market": version.market,
        "benchmark": version.benchmark,
        "runnable": runnable,
        "disabled_reason": None if runnable else LEGACY,
    }


def job_error(job, version):
    # Old records may predate worker-side error scrubbing.
    return clean(job.error) if job.error and version and version.locked else job.error


def summary(job, version):
    inputs = job.inputs
    if version and version.locked and job.kind == "backtest":
        inputs = dict(inputs, params={})
    return {
        "id": job.id,
        "status": job.status,
        "error": job_error(job, version),
        "inputs": inputs,
        "snapshot": job.snapshot,
        **(execution(version) if version else {}),
    }


async def describe(session, user, project, version):
    return (await describe_all(session, user, [(project, version)]))[0]


async def describe_all(session, user, pairs, *, revisions=None, signals=False):
    """Fetch current permissions and publications on every request, even for a 304."""
    compact = revisions is not None
    ids = [version.id for _, version in pairs]
    if compact:
        pointers = dict(
            (
                await session.execute(
                    select(Shared.version_id, Shared.close_id).where(
                        Shared.version_id.in_(ids)
                    )
                )
            )
            .tuples()
            .all()
        )
        revisions.extend(pointers.values())
        closes = await published_previews(session, pointers)
    else:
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
    viewer = await session.get(User, user) if user else None
    follows, jobs, results = set(), {}, {}
    curves = {}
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
        # In the directory public rows use the published curve, not a user's run.
        private = {v.id for p, v in pairs if not (p.official or p.community)}
        done = [
            job.id
            for job in jobs.values()
            if job.status == "succeeded" and (not compact or job.version_id in private)
        ]
        if done:
            rows = (
                await session.execute(
                    select(Result.job_id, Result.metrics, Result.files).where(
                        Result.job_id.in_(done)
                    )
                )
            ).all()
            results = {r.job_id: r.metrics for r in rows}
            if compact:
                curves = await asyncio.to_thread(
                    lambda: {
                        r.job_id: miniature(r.files.get("curve"), r.job_id, r.metrics)
                        for r in rows
                    }
                )
        if compact and signals and follows:
            # Only the user's follow view needs signal chips. Never mutate the cache.
            ids_followed = {
                v.id for p, v in pairs if p.id in follows and v.id in closes
            }
            if ids_followed:
                details = dict(
                    (
                        await session.execute(
                            select(Shared.version_id, Close.signal)
                            .join(Close, Shared.close_id == Close.id)
                            .where(Shared.version_id.in_(ids_followed))
                        )
                    )
                    .tuples()
                    .all()
                )
                for _, v in pairs:
                    if v.id in details:
                        closes[v.id] = dict(
                            closes[v.id], signal=present(details[v.id], v.market)
                        )
    synthetic = (Path(os.environ["OIP_DATA_DIR"]) / "SYNTHETIC").is_file()
    rules = {
        (v.market, v.rebalance_frequency)
        for _, v in pairs
        if v.engine == "aqtrader" and periodic(v.rebalance_frequency)
    }
    schedule = {}
    if (
        not compact
        and rules
        and (state := await session.get(DailyState, 1))
        and state.asof
    ):
        schedule = await asyncio.to_thread(investment_dates, rules, state.asof)
    items = []
    for project, version in pairs:
        public = latest = None
        shown = project.official or project.community
        close = closes.get(version.id) if shown else None
        if compact:
            public = close
        elif close:
            public = {
                "status": "succeeded",
                "asof": close.day.isoformat(),
                "snapshot": close.snapshot,
                "metrics": close.metrics,
                "signal": present(close.signal, version.market),
            }
        if job := jobs.get(version.id):
            latest = (
                {"id": job.id, "status": job.status}
                if compact
                else summary(job, version)
            )
            if job.id in results:
                metrics = personal_metrics(results[job.id])
                if compact and not shown:
                    latest.update(preview(metrics, job.snapshot, curves[job.id]))
                elif not compact:
                    latest["metrics"] = metrics
        following = shown and project.id in follows
        item = entry(
            user, project, version, synthetic, public, latest, following, viewer
        )
        if compact:
            item = {key: item[key] for key in DIRECTORY_FIELDS}
            if item["en"]:
                item["en"] = {k: item["en"][k] for k in ("name", "category", "tags")}
        else:
            item["next_rebalance"] = schedule.get(
                (version.market, version.rebalance_frequency)
            )
        if project.official and viewer and viewer.is_admin and version.library_path:
            item["library_path"] = version.library_path
        items.append(item)
    return items


def investment_dates(rules, published):
    market = publication_status()
    start, pending = next_investment(market, published)
    if pending:
        return {}
    return {
        (venue, frequency): next_rebalance(
            market, frequency, date.fromisoformat(start), venue=venue
        )
        for venue, frequency in rules
    }


def entry(user, project, version, synthetic, public, latest, following, viewer):
    allowed = readable(project, version, viewer)
    redact = version.locked and not (viewer and viewer.is_admin)
    listing = CATALOG.get(project.id) if project.official else None
    return {
        "en": listing.localized(project.name, version.summary) if listing else None,
        "category": listing.category if listing else None,
        "featured_rank": FEATURED.index(project.id) + 1
        if listing and project.id in FEATURED
        else None,
        "id": project.id,
        "name": project.name,
        "official": project.official,
        "mine": bool(user and project.owner == user),
        "community": project.community,
        "hidden": project.hidden,
        "code_public": released(project, version)
        if version.locked
        else project.code_public,
        "locked": version.locked,
        "can_copy": bool(
            version.engine == "aqtrader"
            and (not version.locked or allowed)
            and not (user or "").startswith("guest-")
        ),
        "ai_allowed": ai_allowed(project, version)
        and not (user or "").startswith("guest-"),
        "readable": allowed,
        "placeholder": version.placeholder,
        "note": version.note if not redact and not project.community else None,
        "standard_start": version.standard_start.isoformat()
        if version.standard_start
        else None,
        "standard_end": version.standard_end.isoformat()
        if version.standard_end
        else None,
        **execution(version),
        "universe": version.universe,
        "synthetic": synthetic,
        "version_id": version.id,
        "revision": version.revision,
        "kind": version.kind,
        "signal_type": version.signal_type,
        "source_id": version.source_id,
        "pool": [] if redact else version.pool,
        "params": {} if redact else version.params,
        "limits": {} if redact else version.limits,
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
        "rebalance_threshold": None if redact else version.rebalance_threshold,
    }


missing = ({"detail": "Not found"}, 404)


DIRECTORY_FIELDS = (
    "id",
    "name",
    "en",
    "version_id",
    "revision",
    "official",
    "community",
    "mine",
    "category",
    "hidden",
    "locked",
    "code_public",
    "can_copy",
    "ai_allowed",
    "readable",
    "featured_rank",
    "synthetic",
    "placeholder",
    "market",
    "universe",
    "benchmark",
    "pool",
    "tags",
    "signal_type",
    "rebalance_frequency",
    "runnable",
    "following",
    "shared",
    "latest",
)


async def strategy_index(user=None, signals=False):
    revisions = []
    items = await strategies(user, signals, revisions)
    return conditional(items, user, revisions)


async def strategies(user=None, signals=False, revisions=None):
    async with Session() as session:
        query = visible(user)
        if not user or not (await session.get(User, user)).is_admin:
            query = query.where(~Project.hidden)
        pairs = (
            await session.execute(query.order_by(Project.official.desc(), Project.name))
        ).all()
        return await describe_all(
            session,
            user,
            pairs,
            revisions=revisions if revisions is not None else [],
            signals=signals,
        )


async def detail(id, user=None):
    async with Session() as session:
        pair = (await session.execute(visible(user).where(Project.id == id))).first()
        if not pair:
            return missing
        item = await describe(session, user, *pair)
        if item["mine"] and not item["community"]:
            viewer = await session.get(User, user)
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
                allowed = readable(pair[0], version, viewer)
                redact = version.locked and not allowed
                history.append(
                    {
                        "version_id": version.id,
                        "note": None if redact else version.note,
                        "revision": version.revision,
                        "source_id": version.source_id,
                        "summary": version.summary,
                        "highlights": version.highlights,
                        "how_it_works": version.how_it_works,
                        "pool": [] if redact else version.pool,
                        "kind": version.kind,
                        "signal_type": version.signal_type,
                        "metrics": personal_metrics(metrics) if metrics else None,
                        "readable": allowed,
                        "locked": version.locked,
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
        if pair[1].locked and not (await session.get(User, user)).is_admin:
            return missing
        if await protected(session, *body.values()):
            return {"detail": "Restricted content"}, 403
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
        if version.engine != "aqtrader":
            return {"detail": LEGACY}, 409
        if version.locked and not readable(
            project, version, await session.get(User, user)
        ):
            return missing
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
        if released(project, version):
            # The new project contains the single approved file. Release consent
            # stays with the original version, never inherited by a child.
            clone[1].locked = clone[1].restricted = False
        else:
            clone[1].restricted = version.locked or not readable(project, version)
        return await describe(session, user, *clone), 201


async def submit(body, user, **kwargs):
    async with Session.begin() as session:
        await backtests.lock(session, user)
        pair = (
            await session.execute(
                versions(user).where(Version.id == body["version_id"])
            )
        ).first()
        if not pair:
            return missing
        version = pair[1]
        if version.engine != "aqtrader":
            return {"detail": LEGACY}, 409
        try:
            if date.fromisoformat(body["start"]) >= date.fromisoformat(body["end"]):
                raise ValueError("Start must precede end")
            if version.locked and body["params"]:
                return {"detail": "Locked strategy parameters cannot be changed"}, 400
            if not version.locked:
                check_params(version.limits, body["params"])
        except ValueError as exc:
            return {"detail": str(exc)}, 400
        if not feeds.synthetic():
            try:
                await asyncio.to_thread(feeds.check_end, version.market, body["end"])
            except (ValueError, OSError, KeyError) as exc:
                if isinstance(exc, ValueError) and str(exc) == feeds.UNPUBLISHED:
                    return {"detail": feeds.UNPUBLISHED}, 400
                return {"detail": "Market manifest or calendar unavailable"}, 503
        inputs = {k: body[k] for k in ("start", "end", "params")}
        if "request_id" in body:
            inputs["request_id"] = body["request_id"]
        inputs["oos_start"] = (
            version.oos_start.isoformat() if version.oos_start else None
        )
        inputs["benchmark"] = version.benchmark
        try:
            settings = options(version.market, inputs["start"], inputs["end"])
            # Synthetic fixtures can exercise different historical assumptions.
            # Real jobs always use the selected market profile.
            if feeds.synthetic() and os.getenv("OIP_SLIPPAGE_BPS"):
                inputs["slippage_bps"] = slippage()
                settings["slippage"]["value"] = inputs["slippage_bps"] / 10000
        except ValueError as exc:
            return {"detail": str(exc)}, 503
        job = Job(
            owner=user,
            version_id=version.id,
            inputs=inputs,
            snapshot={
                "engine": settings,
                "benchmark": version.benchmark,
                "market": version.market,
                "code_digest": version.digest,
            },
        )
        if error := await backtests.admit(session, job):
            return error
        return summary(job, version), 202


async def owned(session, id, user):
    return await session.scalar(
        select(Job).where(Job.id == id, Job.kind == "backtest", Job.owner == user)
    )


async def status(id, user):
    async with Session() as session:
        job = await owned(session, id, user)
        if not job:
            return missing
        return summary(job, await session.get(Version, job.version_id))


def read_result(result, day, snapshot, start=None):
    def read(key):
        return json.loads((strategy_dir() / result.files[key]).read_text("utf-8"))

    if start:
        return range_metrics(read("curve"), start)
    if day:
        positions = read("positions")
        if day not in positions:
            return missing
        trades = [t for t in read("trades") if t["date"] == day]
        return {
            "positions": positions[day],
            "trades": trades,
            "names": snapshot_names(snapshot, trades, positions[day]),
        }
    trades = read("trades")
    return {
        "metrics": personal_metrics(
            read("metrics") if "metrics" in result.files else result.metrics
        ),
        "curve": read("curve"),
        "snapshot": dict(snapshot, names=snapshot_names(snapshot, trades)),
        "trade_days": sorted({t["date"] for t in trades}),
    }


async def result(id, user, day=None, start=None):
    async with Session() as session:
        job = await owned(session, id, user)
        if not job:
            return missing
        version = await session.get(Version, job.version_id)
        if job.status != "succeeded":
            return {"detail": job_error(job, version) or job.status}, 409
        stored = await session.get(Result, id)
    try:
        result = await asyncio.to_thread(read_result, stored, day, job.snapshot, start)
        if not start and not day:
            result.update(execution(version))
        return result
    except (OSError, json.JSONDecodeError):
        return {"detail": "Result files unavailable. Check storage or run again."}, 503
