"""Official results and owner-scoped paper accounts have separate access paths."""

import asyncio
from datetime import date
from decimal import Decimal

from sqlalchemy import delete, select

from oip.api.handlers import describe, missing, visible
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
from oip.market import Market
from oip.series import Series, payload


def iso(value):
    return value.isoformat() if value else None


async def daily_status(user=None):
    async with Session() as db:
        state = await db.get(DailyState, 1) or DailyState()
        admin = bool(user and (await db.get(User, user)).is_admin)
    market = await asyncio.to_thread(Market)
    return {
        "asof": iso(state.asof),
        "pending": iso(state.pending),
        "first": market.first,
        "available": market.last,
        "admin": admin,
        "synthetic": market.synthetic,
    }


async def result(close, day):
    if not close:
        return missing
    try:
        return (await asyncio.to_thread(payload, close, day)) or missing
    except OSError:
        return {"detail": "Portfolio files unavailable"}, 503


async def shared(id, day=None, **kwargs):
    async with Session() as db:
        pair = (await db.execute(visible(None).where(Project.id == id))).first()
        if not pair:
            return missing
        close = await db.scalar(
            select(Close)
            .join(Shared, Shared.close_id == Close.id)
            .where(Shared.version_id == pair[1].id)
        )
    return await result(close, day)


async def follow(id, user, body, **kwargs):
    async with Session.begin() as db:
        project = await db.get(Project, id)
        if not project or not project.official:
            return missing
        if body["following"]:
            await db.merge(Follow(user_id=user, strategy_id=id))
        else:
            await db.execute(
                delete(Follow).where(Follow.user_id == user, Follow.strategy_id == id)
            )
        return body


async def profile(id, user, body, **kwargs):
    async with Session.begin() as db:
        if not (await db.get(User, user)).is_admin:
            return {"detail": "Administrator required"}, 403
        pair = (await db.execute(visible(None).where(Project.id == id))).first()
        if not pair:
            return missing
        project, version = pair
        previous = version.oos_start
        if "name" in body and not body["name"].strip():
            return {"detail": "Name required"}, 400
        for field, value in body.items():
            if field == "name":
                project.name = value.strip()
            elif field == "oos_start":
                version.oos_start = date.fromisoformat(value) if value else None
            else:
                setattr(version, field, value)
        if previous != version.oos_start:
            pointer = await db.get(Shared, version.id)
            if pointer:
                current = await db.get(Close, pointer.close_id)

                def refresh():
                    return Series(current.series_ref).close(version, current.day)

                updated = await asyncio.to_thread(refresh)
                await db.merge(updated)
                await db.flush()
                pointer.close_id = updated.id
        return await describe(db, user, project, version)


def summary(p, project, version, close):
    item = {
        "id": p.id,
        "name": project.name,
        "version_id": p.version_id,
        "revision": version.revision,
        "start": iso(p.start),
        "initial_cash": float(p.initial_cash),
        "error": p.error,
        "strategy_id": project.id,
        "asof": None,
    }
    if close:
        item.update(
            asof=iso(close.day),
            cash=close.cash,
            metrics=close.metrics,
            signal=close.signal,
        )
    return item


async def accounts(user):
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
        return [summary(*row) for row in (await db.execute(query)).all()]


async def create_account(user, body, **kwargs):
    amount = Decimal(str(body["initial_cash"]))
    if amount != amount.quantize(Decimal("0.01")):
        return {"detail": "Initial cash supports at most two decimal places"}, 400
    async with Session.begin() as db:
        pair = (
            await db.execute(visible(user).where(Version.id == body["version_id"]))
        ).first()
        if not pair:
            return missing
        state = await db.get(DailyState, 1)
        market = await asyncio.to_thread(Market)
        if (
            not market.first
            or not market.last
            or not market.first <= body["start"] <= market.last
        ):
            return {"detail": "Start outside available data"}, 400
        if state and state.asof and body["start"] > state.asof.isoformat():
            return {"detail": "Start exceeds latest published date"}, 400
        account = Paper(
            owner=user,
            version_id=pair[1].id,
            start=date.fromisoformat(body["start"]),
            initial_cash=amount,
        )
        db.add(account)
        await db.flush()
        return summary(account, *pair, None), 201


async def account(id, user, day=None):
    async with Session() as db:
        p = await db.scalar(select(Paper).where(Paper.id == id, Paper.owner == user))
        if not p:
            return missing
        if not p.close_id:
            return {"detail": p.error or "queued"}, 409
        close = await db.get(Close, p.close_id)
    return await result(close, day)
