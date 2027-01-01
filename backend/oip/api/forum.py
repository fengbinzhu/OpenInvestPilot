"""Members-only short posts with one level of replies and strategy mentions."""

from datetime import timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from oip.api import media
from oip.api.handlers import missing
from oip.db import Media, Mention, Post, PostLike, Project, Session, User, now
from oip.people import display_identity, public_identity

PAGE = 20
RECENT = 500  # Posts considered for the popular order


def public():
    return (
        or_(Project.official, Project.community),
        ~Project.withdrawn,
        ~Project.hidden,
    )


REPLIES = 500


def posts(user):
    reply = aliased(Post)
    replies = select(func.count(reply.id)).where(
        reply.parent_id == Post.id, reply.text.is_not(None)
    )
    # Replying to yourself does not make a post popular.
    people = select(func.count(reply.owner.distinct())).where(
        reply.parent_id == Post.id, reply.text.is_not(None), reply.owner != Post.owner
    )
    likes = select(func.count(PostLike.user_id)).where(PostLike.post_id == Post.id)
    liked = select(func.count(PostLike.user_id)).where(
        PostLike.post_id == Post.id, PostLike.user_id == user
    )
    return (
        select(
            Post,
            User.public_id,
            User.nickname,
            User.is_admin,
            User.email,
            replies.correlate(Post).scalar_subquery().label("replies"),
            people.correlate(Post).scalar_subquery().label("people"),
            likes.correlate(Post).scalar_subquery().label("likes"),
            liked.correlate(Post).scalar_subquery().label("liked"),
        )
        .join(User, User.id == Post.owner)
        .where(Post.text.is_not(None))
    )


def heat(row, at):
    hours = max(0, (at - row.Post.created).total_seconds() / 3600)
    return (1 + row.likes + 2 * row.people) / (hours + 2) ** 1.2


async def render(db, user, rows):
    admin = (await db.get(User, user)).is_admin
    mentions = {}
    found = await db.execute(
        select(Mention, Project)
        .join(Project, Project.id == Mention.strategy_id)
        .where(Mention.post_id.in_([r.Post.id for r in rows]))
    )
    for m, p in found:
        shown = (p.official or p.community) and not p.withdrawn and not p.hidden
        mentions.setdefault(m.post_id, []).append(
            {"id": p.id if shown else None, "label": m.label}
        )
    files = {}
    attached = await db.scalars(
        select(Media)
        .where(Media.post_id.in_([r.Post.id for r in rows]))
        .order_by(Media.position)
    )
    for f in attached:
        files.setdefault(f.post_id, []).append(media.present(f.id, f.mime, f.meta))
    return [
        {
            "id": r.Post.id,
            "parent_id": r.Post.parent_id,
            "text": r.Post.text,
            "created": r.Post.created.isoformat() + "Z",
            **public_identity(r.public_id, r.nickname, r.email, admin=r.is_admin),
            "admin": r.is_admin,
            "replies": r.replies,
            "likes": r.likes,
            "liked": bool(r.liked),
            "can_delete": admin or r.Post.owner == user,
            "strategies": mentions.get(r.Post.id, []),
            "media": files.get(r.Post.id, []),
        }
        for r in rows
    ]


async def own(user, replies=False, offset=0):
    """Own posts, or own replies with the post each one answers, newest first."""
    async with Session() as db:
        query = posts(user).where(Post.owner == user)
        parent, author = aliased(Post), aliased(User)
        if replies:
            # A reply is gone once the post above it was deleted.
            query = (
                query.join(parent, parent.id == Post.parent_id)
                .join(author, author.id == parent.owner)
                .where(parent.text.is_not(None))
                .add_columns(
                    parent.id.label("above"),
                    parent.text.label("above_text"),
                    author.public_id.label("above_uid"),
                    author.nickname.label("above_name"),
                    author.email.label("above_email"),
                    author.is_admin.label("above_admin"),
                )
            )
        else:
            query = query.where(Post.parent_id.is_(None))
        query = query.order_by(Post.created.desc(), Post.id.desc())
        rows = (await db.execute(query.offset(offset).limit(PAGE + 1))).all()
        found = await render(db, user, rows[:PAGE])
        if replies:
            for item, r in zip(found, rows, strict=False):
                item["parent"] = {
                    "id": r.above,
                    "text": r.above_text[:120],
                    **public_identity(
                        r.above_uid,
                        r.above_name,
                        r.above_email,
                        admin=r.above_admin,
                    ),
                    "admin": r.above_admin,
                }
        return {"items": found, "next": offset + PAGE if len(rows) > PAGE else None}


async def items(user, sort="hot", strategy=None, offset=0, limit=PAGE):
    async with Session() as db:
        query = posts(user).where(Post.parent_id.is_(None))
        if strategy:
            query = query.where(
                Post.id.in_(
                    select(Mention.post_id).where(Mention.strategy_id == strategy)
                )
            )
        query = query.order_by(Post.created.desc(), Post.id.desc())
        if sort == "hot":
            at = now()
            rows = (await db.execute(query.limit(RECENT))).all()
            rows.sort(key=lambda r: heat(r, at), reverse=True)
            rows = rows[offset : offset + limit + 1]
        else:
            rows = (await db.execute(query.offset(offset).limit(limit + 1))).all()
        return {
            "items": await render(db, user, rows[:limit]),
            "next": offset + limit if len(rows) > limit else None,
        }


async def trending(user):
    """Strategies mentioned in the most posts over the last 30 days."""
    async with Session() as db:
        rows = await db.execute(
            select(Project.id, Project.name, func.count(Post.id).label("posts"))
            .join(Mention, Mention.strategy_id == Project.id)
            .join(Post, Post.id == Mention.post_id)
            .where(
                *public(),
                Post.text.is_not(None),
                Post.parent_id.is_(None),
                Post.created >= now() - timedelta(days=30),
            )
            .group_by(Project.id, Project.name)
            .order_by(func.count(Post.id).desc(), Project.name)
            .limit(5)
        )
        return [{"id": r.id, "name": r.name, "posts": r.posts} for r in rows]


def hidden_parent():
    root = aliased(Post)
    return (
        select(root.id)
        .where(root.id == Post.parent_id, root.text.is_(None))
        .correlate(Post)
        .exists()
    )


async def author(id, user):
    """The visible post is the lookup key. A UID is never a directory endpoint."""
    async with Session() as db:
        account = await db.scalar(
            select(User)
            .join(Post, Post.owner == User.id)
            .where(Post.id == id, Post.text.is_not(None), ~hidden_parent())
        )
        if not account or account.public_id is None:
            return missing
        return {
            **display_identity(account),
            "public_id": str(account.public_id),
            "admin": account.is_admin,
        }


async def mine(user):
    """Own totals for the forum profile card."""
    # A reply disappears with the post above it, so it no longer counts either.
    own = (Post.owner == user, Post.text.is_not(None), ~hidden_parent())
    async with Session() as db:
        return {
            "posts": await db.scalar(
                select(func.count())
                .select_from(Post)
                .where(*own, Post.parent_id.is_(None))
            ),
            "replies": await db.scalar(
                select(func.count())
                .select_from(Post)
                .where(*own, Post.parent_id.is_not(None))
            ),
            "likes": await db.scalar(
                select(func.count())
                .select_from(PostLike)
                .join(Post, Post.id == PostLike.post_id)
                .where(*own)
            ),
        }


async def detail(id, user, offset=0):
    async with Session() as db:
        root = (
            await db.execute(posts(user).where(Post.id == id, Post.parent_id.is_(None)))
        ).first()
        if not root:
            return missing
        replies = (
            await db.execute(
                posts(user)
                .where(Post.parent_id == id)
                .order_by(Post.created, Post.id)
                .offset(offset)
                .limit(REPLIES + 1)
            )
        ).all()
        more = len(replies) > REPLIES
        first, *rest = await render(db, user, [root, *replies[:REPLIES]])
        return {
            "post": first,
            "replies": rest,
            "next": offset + REPLIES if more else None,
        }


async def create(user, body, **kwargs):
    text = body["text"].strip()
    if not text and not body.get("media"):
        return {"detail": "Text or media required"}, 400
    async with Session.begin() as db:
        # Serialize per user so the rate check also holds for parallel requests.
        await db.execute(
            update(User).where(User.id == user).values(username=User.username)
        )
        recent = await db.scalar(
            select(func.count())
            .select_from(Post)
            .where(Post.owner == user, Post.created >= now() - timedelta(seconds=60))
        )
        if recent >= 5:
            return {"detail": "At most five posts per minute"}, 429
        parent = body.get("parent_id")
        if parent is not None:
            row = await db.get(Post, parent)
            if not row or row.parent_id or row.text is None:
                return missing
        ids = body.get("strategies", [])
        found = (
            await db.scalars(select(Project).where(Project.id.in_(ids), *public()))
        ).all()
        if len(found) != len(ids) or any("@" + p.name not in text for p in found):
            return {"detail": "Mention public strategies by their full name"}, 400
        if len({p.name for p in found}) != len(found):
            return {"detail": "Mention one strategy per name"}, 400
        item = Post(owner=user, parent_id=parent, text=text)
        db.add(item)
        await db.flush()
        if not await media.attach(db, user, item.id, body.get("media", [])):
            await db.rollback()
            return {"detail": "Attach up to four images"}, 400
        db.add_all(
            Mention(post_id=item.id, strategy_id=p.id, label=p.name) for p in found
        )
        return {"id": item.id}, 201


async def like(id, user, body, **kwargs):
    try:
        async with Session.begin() as db:
            post = await db.get(Post, id)
            parent = post and post.parent_id and await db.get(Post, post.parent_id)
            if not post or post.text is None or (parent and parent.text is None):
                return missing
            current = await db.get(PostLike, (id, user))
            if body["liked"] and not current:
                db.add(PostLike(post_id=id, user_id=user))
            elif current and not body["liked"]:
                await db.delete(current)
    except IntegrityError:
        pass  # A parallel request already stored the same like.
    async with Session() as db:
        count = await db.scalar(
            select(func.count()).select_from(PostLike).where(PostLike.post_id == id)
        )
        return {"liked": body["liked"], "likes": count}


async def remove(id, user, **kwargs):
    async with Session.begin() as db:
        post = await db.get(Post, id)
        if not post or post.text is None:
            return missing
        if post.owner != user and not (await db.get(User, user)).is_admin:
            return {"detail": "Forbidden"}, 403
        # Removing a post also hides its replies and deletes their files.
        post.text = None
        files = await media.detach(db, id)
    media.discard(files)
    return {"deleted": True}
