from datetime import timedelta

from sqlalchemy import func, select, update

from oip.db import Feedback, Session, User, now
from oip.people import public_identity


async def create(user, body, **kwargs):
    text = body["text"].strip()
    if not text:
        return {"detail": "Feedback required"}, 400
    async with Session.begin() as db:
        # Serialize per user so the rate check also holds for parallel requests.
        await db.execute(
            update(User).where(User.id == user).values(username=User.username)
        )
        recent = await db.scalar(
            select(func.count())
            .select_from(Feedback)
            .where(
                Feedback.owner == user,
                Feedback.created >= now() - timedelta(seconds=60),
            )
        )
        if recent >= 5:
            return {"detail": "At most five messages per minute"}, 429
        item = Feedback(owner=user, kind=body["kind"], text=text)
        db.add(item)
        await db.flush()
        return {"id": item.id}, 201


async def items(user):
    """Everyone sees their own messages. Administrators see all of them."""
    async with Session() as db:
        admin = (await db.get(User, user)).is_admin
        query = (
            select(Feedback, User.public_id, User.nickname, User.email, User.is_admin)
            .join(User)
            .order_by(Feedback.created.desc(), Feedback.id)
            .limit(200)
        )
        if not admin:
            query = query.where(Feedback.owner == user)
        return {
            "all": admin,
            "items": [
                {
                    "id": f.id,
                    **(
                        {
                            "public_id": str(number) if number else None,
                            **public_identity(number, name, email, admin=privileged),
                        }
                        if admin
                        else {}
                    ),
                    "kind": f.kind,
                    "text": f.text,
                    "created": f.created.isoformat() + "Z",
                }
                for f, number, name, email, privileged in await db.execute(query)
            ],
        }
