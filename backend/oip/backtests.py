"""Admission and fair scheduling for user-initiated work. Daily publication is separate."""

import os
from datetime import timedelta

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.orm import aliased

from oip.db import BacktestUse, Job, User, job_id, now

ACTIVE = ("queued", "running")
EXHAUSTED = "Backtest limit reached for the last 24 hours. Try again later."


class LimitReached(Exception):
    """A multi-stage job must stop before another engine call."""


async def lock(db, owner):
    # First statement in the transaction. Also acquires SQLite's writer lock.
    await db.execute(
        update(User).where(User.id == owner).values(username=User.username)
    )


def limit(kind, count):
    if kind == "active":
        en = f"Up to {count} queued or running backtests at once. Wait for a task to finish."
        zh = f"排队和运行中的回测合计最多 {count} 个，请等待任务完成。"
    else:
        en = f"Up to {count} backtests in any 24 hours. Try again later."
        zh = f"每 24 小时最多回测 {count} 次，请稍后再试。"
    return {
        "detail": en,
        "detail_zh": zh,
        "code": "backtest_" + kind,
        "limit": count,
    }, 429


async def available(db, owner, current=None):
    # Owner write lock serializes admission with the worker. Only real calls
    # survive cancellation in the rolling meter. The first ticket is prepaid.
    cutoff = now() - timedelta(hours=24)
    used = await db.scalar(
        select(func.count()).where(
            BacktestUse.owner == owner, BacktestUse.created > cutoff
        )
    )
    rows = await db.execute(
        select(Job.id, Job.snapshot, BacktestUse.pending)
        .outerjoin(
            BacktestUse, (BacktestUse.id == Job.id) & (BacktestUse.created > cutoff)
        )
        .where(Job.owner == owner, Job.kind == "evolve", Job.status.in_(ACTIVE))
    )
    reserved = sum(
        max(0, (state or {}).get("remaining_tests", 0) - bool(pending))
        for ident, state, pending in rows
        if ident != current
    )
    maximum = int(os.getenv("OIP_BACKTEST_DAILY", "50"))
    return maximum, max(0, maximum - used - reserved)


async def spend(db, owner, *, job=None, current=None):
    """Must hold the owner lock. Discard expired attempts before counting."""
    stamp = now()
    await db.execute(
        delete(BacktestUse).where(
            BacktestUse.owner == owner,
            BacktestUse.created <= stamp - timedelta(hours=24),
        )
    )
    maximum, left = await available(db, owner, current)
    if not left:
        return limit("daily", maximum)
    db.add(
        BacktestUse(
            id=job.id if job else None,
            owner=owner,
            created=stamp,
            pending=job is not None and job.kind in {"generate", "evolve"},
        )
    )
    return None


async def admit(db, job):
    """Submit a job and its first reservation in the same transaction."""
    maximum = int(os.getenv("OIP_BACKTEST_ACTIVE", "3"))
    active = await db.scalar(
        select(func.count()).where(
            Job.owner == job.owner,
            Job.status.in_(ACTIVE),
        )
    )
    if active >= maximum:
        return limit("active", maximum)
    job.id = job_id()
    if error := await spend(db, job.owner, job=job):
        return error
    db.add(job)
    await db.flush()
    return None


async def consume(db, job):
    """A generation hands its slot to its automatic test. Evolution pays for
    each additional evaluation, including repairs, retries and holdout tests.
    The owner lock is acquired before changing the parent job.
    """
    first = await db.execute(
        update(BacktestUse)
        .where(
            BacktestUse.id == job.id,
            BacktestUse.owner == job.owner,
            BacktestUse.created > now() - timedelta(hours=24),
            BacktestUse.pending.is_(True),
        )
        .values(pending=False)
    )
    if not first.rowcount and await spend(db, job.owner, current=job.id):
        raise LimitReached(EXHAUSTED)


def searches(job=Job):
    """Keep persisted holdout jobs compatible while routing them to the ordinary slot."""
    return (job.kind == "evolve") & job.inputs["check_for"].as_string().is_(None)


def waiting(evolution=False, *, available=False, position=None):
    """Oldest head per owner first. Move a served owner behind existing waiters."""
    same_queue = searches() if evolution else ~searches()
    history = aliased(Job)
    last = (
        select(func.max(history.started))
        .where(
            history.owner == Job.owner,
            searches(history) if evolution else ~searches(history),
        )
        .correlate(Job)
        .scalar_subquery()
    )
    turn = case((last > Job.created, last), else_=Job.created)
    rank = func.row_number().over(
        partition_by=Job.owner, order_by=(Job.created, Job.id)
    )
    line = select(
        Job.id, Job.owner, rank.label("place"), turn.label("turn"), Job.created
    ).where(same_queue, Job.status == "queued")
    if available:
        busy = select(Job.owner).where(Job.slot == (2 if evolution else 1))
        line = line.where(Job.owner.not_in(busy))
    row = line.subquery().c
    order = (row.place, row.turn, row.created, row.id)
    if position is not None:
        positions = (
            select(row.id, func.row_number().over(order_by=order).label("n"))
            .subquery()
            .c
        )
        return select(positions.n).where(positions.id == position)
    return select(row.id).order_by(*order)
