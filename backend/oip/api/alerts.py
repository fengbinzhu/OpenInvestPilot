from sqlalchemy import func, select, update

from oip.db import Alert, Project, Session, User

PAGE = 50


async def items(user, before=None):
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
        rows = (await db.execute(query)).all()
        unread = await db.scalar(
            select(func.count()).where(Alert.owner == user, ~Alert.seen)
        )
        return {
            "enabled": (await db.get(User, user)).alerts,
            "unread": unread,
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
                }
                for a, name, owner in rows[:PAGE]
            ],
        }


async def read(user, body, **kwargs):
    async with Session.begin() as db:
        # Only what was on screen. Later and older notices stay unread.
        await db.execute(
            update(Alert)
            .where(
                Alert.owner == user,
                Alert.id <= body["id"],
                Alert.id >= body.get("since", 0),
            )
            .values(seen=True)
        )
        return {"read": body["id"]}


async def switch(user, body, **kwargs):
    async with Session.begin() as db:
        await db.execute(
            update(User).where(User.id == user).values(alerts=body["enabled"])
        )
        return body
