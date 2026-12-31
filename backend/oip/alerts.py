"""Notices written by the daily run and by finished evolutions."""

import re

from sqlalchemy import select

from oip.config import mail_enabled
from oip.db import Alert, Follow, Paper, Project, RebalanceMail, User, Version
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


def mail_labels(changes):
    """Only instrument labels from the notice. Never include balances or sizes."""
    labels = {}
    for change in changes:
        for item in change["items"]:
            symbol = item["symbol"]
            if not re.fullmatch(r"(?:sh|sz|bj)\.[0-9]{6}", symbol, re.IGNORECASE):
                continue
            side = "buy" if item["target_weight"] > item["current_weight"] else "sell"
            name = item.get("name") or symbol
            bucket = labels.setdefault(side, [])
            if name not in bucket and len(bucket) < SHOWN:
                bucket.append(name)
    return {"instruments": labels} if labels else {}


async def rebalanced(db, day, closes, links, *, replay=False):
    """Tell followers and paper accounts about the orders for the next session."""
    general, own, names, digests = [], {}, {}, {}
    email = mail_enabled() and not replay
    for account, version, k in links:
        close = closes.get(k)
        if not close or close.day != day:
            continue
        found = changes(close.signal)
        if not found["items"]:
            continue
        project, name, revision = (
            await db.execute(
                select(Project.id, Project.name, Version.revision)
                .join(Version, Version.strategy_id == Project.id)
                .where(Version.id == version)
            )
        ).one()
        names[project] = name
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

    async def send(readers, project, data, totals):
        key = f"rebalance:{project}:{day}"
        for owner, alerts, subscription in await db.execute(readers):
            if alerts:
                await add(db, owner, key, "rebalance", project, data)
            if email and subscription:
                digests.setdefault(owner, {}).setdefault(
                    project,
                    {
                        "id": project,
                        "name": names[project],
                        "buys": totals["buys"],
                        "sells": totals["sells"],
                        **totals.get("labels", {}),
                    },
                )

    readers = select(User.id, User.alerts, User.mail_subscription)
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
        totals = {
            side: sum(row[side] for row, _ in found) for side in ("buys", "sells")
        }
        totals["labels"] = mail_labels(change for _, change in found)
        await send(readers.where(User.id == owner), project, data, totals)
    for project, found in general:
        followers = readers.join(Follow, Follow.user_id == User.id).where(
            Follow.strategy_id == project
        )
        data = {"day": day.isoformat(), "account": False, **found}
        await send(followers, project, data, dict(found, labels=mail_labels([found])))

    if digests:
        queued = set(
            await db.scalars(
                select(RebalanceMail.owner).where(RebalanceMail.day == day)
            )
        )
        for owner, items in digests.items():
            if owner not in queued:
                db.add(RebalanceMail(owner=owner, day=day, items=list(items.values())))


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
