"""Official results and owner-scoped paper accounts have separate access paths."""

import asyncio
import hashlib
import json
import os
from collections import OrderedDict
from datetime import date
from decimal import Decimal

from connexion import request
from sqlalchemy import delete, select
from starlette.responses import Response

from oip import participation
from oip.api.chat import configured
from oip.api.handlers import describe, execution, missing, visible
from oip.api.previews import conditional, miniature
from oip.api.wallet import MINIMUM, local, opened, pay, returns, worth
from oip.calendar_clock import next_investment, next_rebalance, periodic, publish_time
from oip.config import guest_enabled
from oip.data.securities import names_stamp
from oip.db import (
    Close,
    DailyState,
    Follow,
    Paper,
    Project,
    Session,
    Shared,
    User,
    Version,
)
from oip.engine.bundle import LEGACY
from oip.market import current_market, publication_status
from oip.metrics import present
from oip.permissions import protected
from oip.series import payload, republish_boundary


def iso(value):
    return value.isoformat() if value else None


async def daily_response(user=None):
    return conditional(await daily_status(user), user)


async def daily_status(user=None):
    async with Session() as db:
        state = await db.get(DailyState, 1) or DailyState()
        admin = bool(user and (await db.get(User, user)).is_admin)
    market = await asyncio.to_thread(publication_status)
    return {
        "asof": iso(state.asof),
        "pending": iso(state.pending),
        "publish_time": publish_time().strftime("%H:%M"),
        "timezone": "Asia/Shanghai",
        "data_dates": {
            name: item["last_date"]
            for name, item in getattr(market, "markers", {}).items()
        },
        "first": market.first,
        "available": market.last,
        "admin": admin,
        "guest_enabled": guest_enabled(),
        "can_replay": admin and os.getenv("OIP_REPLAY") == "1",
        "cost_threshold": float(os.getenv("OIP_COST_THRESHOLD", "0.05")),
        "signal_threshold": float(os.getenv("OIP_SIGNAL_THRESHOLD", "0.01")),
        "synthetic": market.synthetic,
        "ai": configured(),
    }


async def result(close, day, start=None, paper=None):
    if not close:
        return missing
    try:
        doc = await asyncio.to_thread(payload, close, day, start)
        if doc and paper:
            doc = participation.project(doc, paper, close)
        return doc or missing
    except OSError:
        return {"detail": "Portfolio files unavailable"}, 503


# Immutable closes can acquire new labels as basic files arrive or are corrected.
# Keep the ETag tied to the response bytes and recheck access on every request.
encoded = OrderedDict()


async def published(db, id):
    key = id, names_stamp()
    if key not in encoded:
        found = await result(await db.get(Close, id), None)
        if isinstance(found, tuple):
            return found
        body = await asyncio.to_thread(
            lambda: json.dumps(
                found, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ).encode()
        )
        encoded[key] = body, f'"{hashlib.sha256(body).hexdigest()[:32]}"'
        while len(encoded) > 64:
            encoded.popitem(last=False)
    encoded.move_to_end(key)
    body, tag = encoded[key]
    headers = {"ETag": tag, "Cache-Control": "private, no-cache"}
    # nginx marks the tag as weak when it compresses the reply.
    if tag in request.headers.get("if-none-match", ""):
        return Response(status_code=304, headers=headers)
    return Response(body, media_type="application/json", headers=headers)


async def shared(id, day=None, start=None, **kwargs):
    async with Session() as db:
        pair = (await db.execute(visible(None).where(Project.id == id))).first()
        if not pair:
            return missing
        pointer = await db.get(Shared, pair[1].id)
        if not pointer:
            return missing
        if not day and not start:
            return await published(db, pointer.close_id)
        close = await db.get(Close, pointer.close_id)
    return await result(close, day, start)


async def follow(id, user, body, **kwargs):
    async with Session.begin() as db:
        project = await db.get(Project, id)
        if (
            not project
            or project.withdrawn
            or not (project.official or project.community)
        ):
            return missing
        if body["following"]:
            await db.merge(Follow(user_id=user, strategy_id=id))
        else:
            await db.execute(
                delete(Follow).where(Follow.user_id == user, Follow.strategy_id == id)
            )
        return body


async def release_source(id, user, body, **kwargs):
    """Release only the explicitly confirmed version, never a later revision."""
    async with Session.begin() as db:
        if not (await db.get(User, user)).is_admin:
            return {"detail": "Administrator required"}, 403
        if body.get("confirm") is not True:
            return {"detail": "Confirmation required"}, 400
        pair = (
            await db.execute(
                visible(None)
                .where(Project.id == id, Project.official, Project.owner.is_(None))
                .with_for_update()
            )
        ).first()
        if not pair or not pair[1].locked:
            return missing
        _, version = pair
        if version.id != body["version_id"]:
            return {"detail": "Strategy version changed"}, 409
        version.source_released = True
        return {"version_id": version.id, "code_public": True}


async def profile(id, user, body, **kwargs):
    async with Session.begin() as db:
        if not (await db.get(User, user)).is_admin:
            return {"detail": "Administrator required"}, 403
        pair = (await db.execute(visible(None).where(Project.id == id))).first()
        if not pair:
            return missing
        project, version = pair
        if not project.official:
            return missing
        if version.locked and "code_public" in body:
            return {"detail": "Source code is restricted"}, 403
        if await protected(db, json.dumps(body, ensure_ascii=False)):
            return {"detail": "Restricted content"}, 403
        previous = version.oos_start
        old_range = version.standard_start, version.standard_end
        start = body.get("standard_start", iso(version.standard_start))
        end = body.get("standard_end", iso(version.standard_end))
        if start and end and start > end:
            return {"detail": "Invalid standard interval"}, 400
        if "name" in body and not body["name"].strip():
            return {"detail": "Name required"}, 400
        for field, value in body.items():
            if field == "name":
                project.name = value.strip()
            elif field in {"hidden", "code_public"}:
                setattr(project, field, value)
            elif field in {"oos_start", "standard_start", "standard_end"}:
                setattr(version, field, date.fromisoformat(value) if value else None)
            else:
                setattr(version, field, value)
        if old_range != (version.standard_start, version.standard_end):
            await db.execute(delete(Shared).where(Shared.version_id == version.id))
        elif previous != version.oos_start:
            await republish_boundary(db, version)
        return await describe(db, user, project, version)


def summary(p, project, version, close, fx, market=None):
    item = {
        **execution(version),
        "id": p.id,
        "name": project.name,
        "version_id": p.version_id,
        "revision": version.revision,
        "start": None if p.pending_start else iso(p.start),
        "replay": p.replay,
        "frozen": p.frozen and not p.closed,
        "initial_cash": float(p.initial_cash),
        "error": p.error,
        "strategy_id": project.id,
        "asof": None,
        "amount": None if p.amount is None else p.amount / 100,
        "value": None if p.amount is None else round(worth(p, close), 2),
        "returns": None if p.amount is None else returns(p, close, fx) / 100,
        "closed": iso(p.closed),
    }
    if close:
        factor = participation.fraction(p, close)
        item.update(
            asof=iso(close.day),
            cash=close.cash * factor,
            metrics=participation.metrics(close.metrics, factor)
            if participation.proportional(close)
            else close.metrics,
            signal=present(
                participation.signal(close.signal, factor), close.snapshot.get("market")
            ),
        )
    item["next_rebalance"] = None
    if (
        market
        and version.engine == "aqtrader"
        and not p.pending_start
        and not (p.closed or p.frozen or p.error)
        and (not close or not any(i["current_weight"] for i in close.signal["items"]))
    ):
        item["next_rebalance"] = next_rebalance(
            market,
            version.rebalance_frequency,
            p.start,
            venue=version.market,
            after=close.day if close else None,
        )
    return item


async def accounts(user):
    wallet = await opened(user)
    async with Session() as db:
        query = (
            select(Paper, Project, Version, Close)
            .select_from(Paper)
            .join(Version, Version.id == Paper.version_id)
            .join(Project, Project.id == Version.strategy_id)
            .outerjoin(Close, Close.id == Paper.close_id)
            .where(Paper.owner == user)
            .order_by(Paper.start, Paper.id)
        )
        rows = (await db.execute(query)).all()
        market = None
        if any(periodic(row[2].rebalance_frequency) for row in rows):
            market = await asyncio.to_thread(publication_status)
        items = [summary(*row, wallet.rate, market) for row in rows]

    def add_charts():
        for item, (_, _, _, close) in zip(items, rows):
            if close:
                item["curve"] = miniature(
                    f"{close.series_ref}/curve.json",
                    close.id,
                    close.metrics,
                    item["asof"],
                )
        return items

    return await asyncio.to_thread(add_charts)


async def create_account(user, body, **kwargs):
    cents = Decimal(str(body["amount"])) * 100
    if cents != cents.to_integral_value():
        return {"detail": "The amount supports at most two decimal places"}, 400
    cents = int(cents)
    if cents < MINIMUM:
        return {"detail": f"Invest at least {MINIMUM // 100} US dollars"}, 400
    wallet = await opened(user)
    async with Session.begin() as db:
        pair = (
            await db.execute(visible(user).where(Version.id == body["version_id"]))
        ).first()
        if not pair:
            return missing
        if pair[1].engine != "aqtrader":
            return {"detail": LEGACY}, 409
        # A concurrent withdrawal either wins here or freezes this new account.
        project = await db.scalar(
            select(Project)
            .where(
                Project.id == pair[0].id,
                ~Project.withdrawn,
                Project.deleted.is_(None),
            )
            .with_for_update()
        )
        if not project:
            return missing
        state = await db.get(DailyState, 1)
        market = await asyncio.to_thread(current_market)
        replay = "start" in body
        pending = False
        if replay:
            if (
                os.getenv("OIP_REPLAY") != "1"
                or not (await db.get(User, user)).is_admin
            ):
                return {"detail": "Only replay administrators may specify start"}, 403
            start = body["start"]
            if (
                not market.first
                or not market.last
                or not market.first
                <= start
                <= (iso(state.asof) if state and state.asof else market.last)
            ):
                return {"detail": "Start outside available data"}, 400
            limit = iso(state.asof) if state and state.asof else market.last
            start = min((d for d in market.dates if start <= d <= limit), default=None)
            if not start:
                return {"detail": "No trading session in requested range"}, 400
        else:
            if not state or not state.asof:
                return {"detail": "Wait for the first published close"}, 409
            start, pending = next_investment(market, state.asof)
        account = Paper(
            owner=user,
            version_id=pair[1].id,
            start=date.fromisoformat(start),
            replay=replay,
            pending_start=pending,
            initial_cash=local(cents, wallet.rate),
            amount=cents,
        )
        if not await pay(db, user, cents):
            return {"detail": "Not enough available cash"}, 409
        db.add(account)
        await db.flush()
        return summary(account, *pair, None, wallet.rate, market), 201


async def account(id, user, day=None, start=None):
    async with Session() as db:
        p = await db.scalar(select(Paper).where(Paper.id == id, Paper.owner == user))
        if not p:
            return missing
        if not p.close_id:
            return {"detail": p.error or "queued"}, 409
        close = await db.get(Close, p.close_id)
    return await result(close, day, start, p)
