from sqlalchemy import func, select, update

from oip.api.tasks import running
from oip.data.securities import named_items
from oip.db import Alert, Project, Session, User

PAGE = 50


async def items(user, before=None, kind=None, unread=False):
    async with Session() as db:
        query = (
            select(Alert, Project.name, Project.owner)
            .join(Project, Project.id == Alert.strategy_id)
            .where(Alert.owner == user)
            .order_by(Alert.id.desc())
            .limit(PAGE + 1)
        )
        if before:
            query = query.where(Alert.id < before)
        if kind:
            query = query.where(Alert.kind == kind)
        if unread:
            query = query.where(~Alert.seen)
        rows = (await db.execute(query)).all()
        count = await db.scalar(
            select(func.count()).where(Alert.owner == user, ~Alert.seen)
        )
        return {
            "enabled": (await db.get(User, user)).alerts,
            "unread": count,
            "active": await db.scalar(running(user)),
            "more": len(rows) > PAGE,
            "items": [
                {
                    "id": a.id,
                    "kind": a.kind,
                    "strategy_id": a.strategy_id,
                    "name": name,
                    "mine": owner == user,
                    "seen": a.seen,
                    "created": a.created.isoformat() + "Z",
                    **a.data,
                    **(
                        {"items": named_items(a.data["items"])}
                        if a.kind == "rebalance" and a.data.get("items")
                        else {}
                    ),
                }
                for a, name, owner in rows[:PAGE]
            ],
        }


async def read(user, body, **kwargs):
    """Mark the named notices, or all up to the newest one the user has seen listed."""
    if "ids" in body:
        chosen = Alert.id.in_(body["ids"])
    elif "upto" in body:
        chosen = Alert.id <= body["upto"]
    else:
        return {"detail": "Name the notices"}, 400
    async with Session.begin() as db:
        done = await db.execute(
            update(Alert)
            .where(Alert.owner == user, chosen)
            .values(seen=body.get("seen", True))
        )
        return {"changed": done.rowcount}


async def switch(user, body, **kwargs):
    async with Session.begin() as db:
        await db.execute(
            update(User).where(User.id == user).values(alerts=body["enabled"])
        )
        return body
