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
    general, own = [], {}
    for account, version, k in links:
        close = closes.get(k)
        if not close or close.day != day:
            continue
        found = changes(close.signal)
        if not found["items"]:
            continue
        project, revision = (
            await db.execute(
                select(Project.id, Version.revision)
                .join(Version, Version.strategy_id == Project.id)
                .where(Version.id == version)
            )
        ).one()
        if not account:
            general.append((project, found))
            continue
        paper = await db.get(Paper, account)
        if not paper.frozen:
            row = {
                "id": paper.id,
                "revision": revision,
                "start": paper.start.isoformat(),
                "buys": found["buys"],
                "sells": found["sells"],
            }
            own.setdefault((paper.owner, project), []).append((row, found))

    async def send(readers, project, data):
        key = f"rebalance:{project}:{day}"
        for owner in (await db.scalars(readers.where(User.alerts))).all():
            await add(db, owner, key, "rebalance", project, data)

    # Accounts come first: their holdings are the user's own, a follow is general.
    # There is one notice per strategy and day, so it names every investment in it.
    for (owner, project), found in own.items():
        data = {
            "day": day.isoformat(),
            "account": True,
            **found[0][1],
            "count": len(found),
            "papers": [row for row, _ in found[:SHOWN]],
        }
        await send(select(User.id).where(User.id == owner), project, data)
    for project, found in general:
        followers = (
            select(User.id)
            .join(Follow, Follow.user_id == User.id)
            .where(Follow.strategy_id == project)
        )
        data = {"day": day.isoformat(), "account": False, **found}
        await send(followers, project, data)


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
