"""Official results and owner-scoped paper accounts have separate access paths."""

import asyncio
import os
from datetime import date, timedelta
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
from oip.metrics import present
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
        "can_replay": admin and os.getenv("OIP_REPLAY") == "1",
        "cost_threshold": float(os.getenv("OIP_COST_THRESHOLD", "0.05")),
        "signal_threshold": float(os.getenv("OIP_SIGNAL_THRESHOLD", "0.01")),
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
        "start": None if p.pending_start else iso(p.start),
        "replay": p.replay,
        "frozen": p.frozen,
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
            signal=present(close.signal),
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
        # A concurrent withdrawal either wins here or freezes this new account.
        project = await db.scalar(
            select(Project)
            .where(Project.id == pair[0].id, ~Project.withdrawn)
            .with_for_update()
        )
        if not project:
            return missing
        state = await db.get(DailyState, 1)
        market = await asyncio.to_thread(Market)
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
        else:
            if not state or not state.asof:
                return {"detail": "Wait for the first published close"}, 409
            start = min((d for d in market.dates if d > iso(state.asof)), default=None)
            pending = not start
            start = start or iso(state.asof + timedelta(days=1))
        account = Paper(
            owner=user,
            version_id=pair[1].id,
            start=date.fromisoformat(start),
            replay=replay,
            pending_start=pending,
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
