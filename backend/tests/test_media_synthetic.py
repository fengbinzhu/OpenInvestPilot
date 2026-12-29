import json
from datetime import timedelta
from urllib.parse import quote

import pytest
from oip.api import media
from oip.db import Media, Post, Session, now
from sqlalchemy import select, update
from test_api import client, register

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 100
MP4 = b"\x00\x00\x00\x18ftypisom" + b"0" * 100


async def send(c, data, kind="image/png", **meta):
    return await c.post(
        "/api/media",
        content=data,
        headers={"Content-Type": kind, "X-OIP-Media": quote(json.dumps(meta))},
    )


def test_sniff():
    for head, kind in {
        b"\xff\xd8\xff\xe0": "image/jpeg",
        b"RIFF0000WEBPVP8 ": "image/webp",
        b"GIF89a": "image/gif",
        b"RIFF0000WAVEfmt ": None,
        b"0000ftypM4A ": None,
        b"\xff\xfb\x90\x00": None,
        b"OggS": None,
        b"\x1a\x45\xdf\xa3": None,
        b"<svg xmlns=": None,
        b"<!doctype html>": None,
        b"MZ\x90": None,
    }.items():
        assert media.sniff(head) == kind
    assert media.describe(quote('{"width":true,"seconds":-1,"peaks":"x"}')) == {}
    assert media.describe("%7B") == {}


async def test_media(monkeypatch):
    async with client() as a, client() as b, client() as guest:
        await register(a)
        await register(b)
        assert (await send(guest, PNG)).status_code == 401
        assert (await send(a, b"<script>alert(1)</script>")).status_code == 415

        made = await send(a, PNG, width=30, height=20, name="图\x00.png")
        assert made.status_code == 201
        image = made.json()
        assert image["kind"] == "image" and image["width"] == 30
        assert image["name"] == "图.png"
        url = "/api/media/" + image["id"]
        assert (await a.get(url)).content == PNG
        assert (await b.get(url)).status_code == 404  # Not posted yet
        for bad in ([image["id"], image["id"]], ["x"]):
            r = await a.post("/api/posts", json={"text": "", "media": bad})
            assert r.status_code == 400
        stolen = await b.post("/api/posts", json={"text": "", "media": [image["id"]]})
        assert stolen.status_code == 400

        post = await a.post("/api/posts", json={"text": "", "media": [image["id"]]})
        assert post.status_code == 201
        id = post.json()["id"]
        again = await a.post("/api/posts", json={"text": "", "media": [image["id"]]})
        assert again.status_code == 400
        seen = await b.get(url, headers={"Range": "bytes=0-7"})
        assert seen.status_code == 206 and seen.content == PNG[:8]
        assert seen.headers["content-type"] == "image/png"
        assert seen.headers["x-content-type-options"] == "nosniff"
        assert (await guest.get(url)).status_code == 401
        shown = (await b.get(f"/api/posts/{id}")).json()["post"]
        assert [m["id"] for m in shown["media"]] == [image["id"]]
        second = (await send(a, PNG)).json()["id"]
        reply = {"text": "reply", "parent_id": id, "media": [second]}
        assert (await a.post("/api/posts", json=reply)).status_code == 201
        assert (await a.get("/api/posts/mine")).json() == {
            "posts": 1,
            "replies": 1,
            "likes": 0,
        }

        # Removing the post deletes its files and those of its replies.
        assert (await a.post(f"/api/posts/{id}/delete")).status_code == 200
        assert (await a.get(url)).status_code == 404
        assert not list(media.folder().iterdir())

        monkeypatch.setattr(media, "DAILY", 150)
        first = await send(b, PNG)
        assert first.status_code == 201
        assert (await send(b, PNG)).status_code == 429
        monkeypatch.setattr(media, "DAILY", media.MB)
        monkeypatch.setenv("OIP_MEDIA_TOTAL_MB", "0")
        assert (await send(b, PNG)).status_code == 507
        monkeypatch.delenv("OIP_MEDIA_TOTAL_MB")

        # An abandoned upload goes away with the next one.
        old = first.json()["id"]
        async with Session.begin() as db:
            await db.execute(
                update(Media)
                .where(Media.id == old)
                .values(created=now() - timedelta(days=2))
            )
        assert (await send(b, PNG)).status_code == 201
        async with Session() as db:
            left = (await db.scalars(select(Media.id))).all()
        assert old not in left
        assert [p.name for p in media.folder().iterdir()] == left


async def test_image_limits():
    async with client() as a:
        await register(a)
        full = PNG.ljust(5 * media.MB, b"0")
        assert (await send(a, full + b"x")).status_code == 413
        images = []
        for data in (full, PNG, PNG, PNG, PNG):
            result = await send(a, data)
            assert result.status_code == 201
            images.append(result.json()["id"])
        post = {"text": "", "media": images}
        assert (await a.post("/api/posts", json=post)).status_code == 400
        post["media"] = images[:4]
        assert (await a.post("/api/posts", json=post)).status_code == 201


@pytest.mark.parametrize(
    ("mime", "data"), [("video/mp4", MP4), ("audio/mpeg", b"ID3" + b"0" * 100)]
)
async def test_legacy_media(mime, data):
    async with client() as a, client() as b:
        await register(a)
        await register(b)
        assert (await send(a, data, mime)).status_code == 415
        assert (await send(a, data, "image/png")).status_code == 415

        post = (await a.post("/api/posts", json={"text": "Legacy"})).json()["id"]
        async with Session.begin() as db:
            owner = (await db.get(Post, post)).owner
            item = Media(owner=owner, mime=mime, size=len(data), meta={"seconds": 7})
            db.add(item)
            await db.flush()
            id = item.id
        media.folder().mkdir(exist_ok=True)
        path = media.folder() / id
        path.write_bytes(data)
        body = {"text": "No new attachments", "media": [id]}
        assert (await a.post("/api/posts", json=body)).status_code == 400
        body["parent_id"] = post
        assert (await a.post("/api/posts", json=body)).status_code == 400

        # Reproduce a published attachment without using the upload endpoint.
        async with Session.begin() as db:
            old = await db.get(Media, id)
            assert old.post_id is None
            old.post_id = post
        url = "/api/media/" + id
        shown = (await b.get("/api/posts/" + post)).json()["post"]["media"]
        assert shown == [
            {"id": id, "kind": mime.split("/")[0], "mime": mime, "seconds": 7}
        ]
        assert (await b.get(url)).content == data
        part = await b.get(url, headers={"Range": "bytes=0-7"})
        assert part.status_code == 206 and part.content == data[:8]
        assert part.headers["content-type"] == mime
        assert (await a.post(f"/api/posts/{post}/delete")).status_code == 200
        assert (await b.get(url)).status_code == 404
        assert not path.exists()
