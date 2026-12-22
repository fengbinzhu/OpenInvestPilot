import json
from datetime import timedelta
from urllib.parse import quote

from oip.api import media
from oip.db import Media, Session, now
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
        b"RIFF0000WAVEfmt ": "audio/wav",
        b"0000ftypM4A ": "audio/mp4",
        b"\xff\xfb\x90\x00": "audio/mpeg",
        b"OggS": "audio/ogg",
        b"<svg xmlns=": None,
        b"<!doctype html>": None,
        b"MZ\x90": None,
    }.items():
        assert media.sniff(head, "") == kind
    assert media.sniff(b"\x1a\x45\xdf\xa3", "audio/webm") == "audio/webm"
    assert media.describe(quote('{"width":true,"seconds":-1,"peaks":"x"}')) == {}
    assert media.describe("%7B") == {}


async def test_media(monkeypatch):
    async with client() as a, client() as b, client() as guest:
        await register(a)
        await register(b)
        assert (await send(guest, PNG)).status_code == 401
        assert (await send(a, b"<script>alert(1)</script>")).status_code == 415
        monkeypatch.setitem(media.LIMITS, "image", 50)
        assert (await send(a, PNG)).status_code == 413
        monkeypatch.undo()

        made = await send(a, PNG, width=30, height=20, name="图\x00.png")
        assert made.status_code == 201
        image = made.json()
        assert image["kind"] == "image" and image["width"] == 30
        assert image["name"] == "图.png"
        url = "/api/media/" + image["id"]
        assert (await a.get(url)).content == PNG
        assert (await b.get(url)).status_code == 404  # Not posted yet
        video = (await send(a, MP4, "video/mp4")).json()["id"]
        for bad in ([image["id"], video], ["x"]):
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
        clip = {"text": "clip", "parent_id": id, "media": [video]}
        assert (await a.post("/api/posts", json=clip)).status_code == 201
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
