"""Notices written by the daily run and by finished evolutions."""

from sqlalchemy import select

from oip.db import Alert, Follow, Paper, Project, User, Version
from oip.metrics import present

SHOWN = 6
RECENT = 7  # A replay of old days stays silent


async def add(db, owner, key, kind, strategy, data):
    seen = select(Alert.id).where(Alert.owner == owner, Alert.key == key)
    if await db.scalar(seen) is None:
        db.add(Alert(owner=owner, key=key, kind=kind, strategy_id=strategy, data=data))
        await db.flush()


def changes(signal):
    """Buys and sells worth a notice. Small adjustments and plain holding are not."""
    items = [
        i
        for i in present(signal)["items"]
        if i["level"] in ("entry", "exit", "major") and i["weight_change"]
    ]
    items.sort(key=lambda i: -abs(i["weight_change"]))
    keep = ("symbol", "name", "level", "current_weight", "target_weight")
    return {
        "buys": sum(i["weight_change"] > 0 for i in items),
        "sells": sum(i["weight_change"] < 0 for i in items),
        "items": [{k: i.get(k) for k in keep} for i in items[:SHOWN]],
    }


async def rebalanced(db, day, closes, links):
    """Tell followers and paper accounts about the orders for the next session."""
    # Accounts come first: their holdings are the user's own, a follow is general.
    for account, version, k in sorted(links, key=lambda x: x[0] is None):
        close = closes.get(k)
        if not close or close.day != day:
            continue
        found = changes(close.signal)
        if not found["items"]:
            continue
        project = await db.scalar(
            select(Project)
            .join(Version, Version.strategy_id == Project.id)
            .where(Version.id == version)
        )
        if account:
            paper = await db.get(Paper, account)
            if paper.frozen:
                continue
            readers = select(User.id).where(User.id == paper.owner, User.alerts)
        else:
            readers = (
                select(User.id)
                .join(Follow, Follow.user_id == User.id)
                .where(Follow.strategy_id == project.id, User.alerts)
            )
        data = {"day": day.isoformat(), "account": bool(account), **found}
        for owner in (await db.scalars(readers)).all():
            key = f"rebalance:{project.id}:{day}"
            await add(db, owner, key, "rebalance", project.id, data)


async def evolved(db, job, version, state, status):
    """Say how an evolution ended. The user started it, so the switch does not apply."""
    scores = {i["n"]: i["score"] for i in state["items"]}
    best = state.get("best")
    data = {
        "job": job.id,
        "status": status,
        "better": bool(best),
        "from": scores.get(0),
        "to": scores.get(best),
    }
    await add(db, job.owner, f"evolve:{job.id}", "evolve", version.strategy_id, data)
