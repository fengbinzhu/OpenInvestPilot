"""Forum attachments. Uploads stream to disk so large bodies never sit in memory."""

import asyncio
import json
import os
from datetime import timedelta
from urllib.parse import unquote

from sqlalchemy import delete, func, select, update
from starlette.requests import ClientDisconnect
from starlette.responses import FileResponse, JSONResponse

from oip.api.handlers import authenticate
from oip.config import strategy_dir
from oip.db import Media, Post, Session, User, now, uid

MB = 1024 * 1024
IMAGE_LIMIT = 5 * MB
DAILY = 100 * MB  # Per user over 24 hours


def total():
    return int(os.getenv("OIP_MEDIA_TOTAL_MB", "5120")) * MB


def folder():
    # Inside the strategy tree, so backup and migration already cover it.
    return strategy_dir() / "media"


def sniff(head):
    """Check the image signature independently of the declared content type."""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def describe(raw):
    """Display details measured by the browser. Everything is optional."""
    try:
        data = json.loads(unquote(raw)) if len(raw) <= 12000 else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    meta = {}
    for key in ("width", "height"):
        value = data.get(key)
        if type(value) is int and 0 < value <= 20000:
            meta[key] = value
    if isinstance(data.get("name"), str):
        name = "".join(c for c in data["name"] if c.isprintable()).strip()[:100]
        if name:
            meta["name"] = name
    return meta


def error(text, status):
    return JSONResponse({"detail": text}, status)


async def account(request):
    found = await authenticate(request.cookies.get("oip", ""))
    return found and found["sub"]


async def allowed(db, user, size):
    day = now() - timedelta(days=1)
    used = select(func.coalesce(func.sum(Media.size), 0))
    if (
        await db.scalar(used.where(Media.owner == user, Media.created >= day)) + size
        > DAILY
    ):
        return error("Daily upload limit reached", 429)
    if await db.scalar(used) + size > total():
        return error("Media storage is full", 507)
    return None


async def sweep():
    """Drop uploads that never became part of a post."""
    old = (Media.post_id.is_(None), Media.created < now() - timedelta(days=1))
    async with Session.begin() as db:
        ids = (await db.scalars(select(Media.id).where(*old).limit(200))).all()
        if ids:
            await db.execute(delete(Media).where(Media.id.in_(ids), *old))
    discard(ids)


def discard(ids):
    for id in ids:
        (folder() / id).unlink(missing_ok=True)


async def upload(request):
    user = await account(request)
    if not user:
        return error("Log in first", 401)
    try:
        size = int(request.headers["content-length"])
    except (KeyError, ValueError):
        return error("Content-Length required", 411)
    if size <= 0:
        return error("Empty file", 400)
    if request.headers.get("content-type", "").lower().startswith(("audio/", "video/")):
        return error("Only images can be attached", 415)
    if size > IMAGE_LIMIT:
        return error("File too large", 413)
    async with Session() as db:
        refused = await allowed(db, user, size)
    if refused:
        return refused
    await sweep()
    id, seen, mime, head = uid(), 0, None, b""
    folder().mkdir(parents=True, exist_ok=True)
    part, stored = folder() / (id + ".part"), False
    try:
        with part.open("xb") as file:
            async for chunk in request.stream():
                seen += len(chunk)
                if mime is None:
                    head += chunk
                    if len(head) >= 12 or seen >= size:
                        mime = sniff(head)
                        if not mime:
                            return error("Only images can be attached", 415)
                if seen > size:
                    return error("File too large", 413)
                await asyncio.to_thread(file.write, chunk)
        if not mime or seen != size:
            return error("Incomplete upload", 400)
        meta = describe(request.headers.get("x-oip-media", ""))
        async with Session.begin() as db:
            # Serialize per user so parallel uploads cannot pass the quota together.
            await db.execute(
                update(User).where(User.id == user).values(username=User.username)
            )
            refused = await allowed(db, user, seen)
            if refused:
                return refused
            db.add(Media(id=id, owner=user, mime=mime, size=seen, meta=meta))
            part.replace(folder() / id)
            stored = True
        return JSONResponse(present(id, mime, meta), 201)
    except ClientDisconnect:
        return error("Upload cancelled", 400)
    finally:
        if not stored:
            part.unlink(missing_ok=True)


def present(id, mime, meta):
    return {"id": id, "kind": mime.split("/")[0], "mime": mime, **meta}


async def read(request):
    user = await account(request)
    if not user:
        return error("Log in first", 401)
    async with Session() as db:
        item = await db.get(Media, request.path_params["id"])
        post = item and item.post_id and await db.get(Post, item.post_id)
        root = post and post.parent_id and await db.get(Post, post.parent_id)
        if (
            not item
            or (post is None and item.owner != user)
            or (post and post.text is None)
            or (root and root.text is None)
        ):
            return error("Not found", 404)
    path = folder() / item.id
    if not path.is_file():
        return error("Not found", 404)
    # Starlette answers Range requests, so players fetch only what they play.
    return FileResponse(
        path,
        media_type=item.mime,
        headers={
            "Cache-Control": "private, max-age=86400, immutable",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )


async def attach(db, user, post_id, ids):
    """Bind only unused images owned by the author."""
    if not ids:
        return True
    rows = (
        await db.scalars(
            select(Media).where(
                Media.id.in_(ids),
                Media.owner == user,
                Media.post_id.is_(None),
                Media.mime.startswith("image/"),
            )
        )
    ).all()
    if len(rows) != len(ids):
        return False
    for m in rows:
        m.post_id, m.position = post_id, ids.index(m.id)
    return True


async def detach(db, post):
    """Delete rows of a removed post and its replies. Returns the file names."""
    posts = select(Post.id).where((Post.id == post) | (Post.parent_id == post))
    ids = (await db.scalars(select(Media.id).where(Media.post_id.in_(posts)))).all()
    if ids:
        await db.execute(delete(Media).where(Media.id.in_(ids)))
    return ids
