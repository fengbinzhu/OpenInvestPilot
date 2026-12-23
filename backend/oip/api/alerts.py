from sqlalchemy import func, select, update

from oip.db import Alert, Project, Session, User


async def items(user):
    async with Session() as db:
        rows = await db.execute(
            select(Alert, Project.name, Project.owner)
            .join(Project, Project.id == Alert.strategy_id)
            .where(Alert.owner == user)
            .order_by(Alert.id.desc())
            .limit(50)
        )
        unread = await db.scalar(
            select(func.count()).where(Alert.owner == user, ~Alert.seen)
        )
        return {
            "enabled": (await db.get(User, user)).alerts,
            "unread": unread,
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
                }
                for a, name, owner in rows
            ],
        }


async def read(user, body, **kwargs):
    async with Session.begin() as db:
        # Up to the newest one on screen, so a later arrival stays unread.
        await db.execute(
            update(Alert)
            .where(Alert.owner == user, Alert.id <= body["id"])
            .values(seen=True)
        )
        return {"read": body["id"]}


async def switch(user, body, **kwargs):
    async with Session.begin() as db:
        await db.execute(
            update(User).where(User.id == user).values(alerts=body["enabled"])
        )
        return body
