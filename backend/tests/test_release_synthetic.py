"""Release checks on synthetic data only."""

import re

import pytest
from oip.config import ROOT
from oip.db import AuthAttempt, Session, User
from oip.runtime import validate
from sqlalchemy import delete, update
from test_api import client, register


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("OIP_DATA_DIR", ""),
        ("OIP_SECRET_KEY", ""),
        ("OIP_ENV", "production"),
        ("DATABASE_URL", "wrong"),
        ("OIP_AUTH_LIMIT", "zero"),
        ("OIP_STANDARD_START", "bad"),
        ("OIP_TIMEOUT", "0"),
        ("OIP_EQUITY_TOLERANCE", "inf"),
        ("OIP_DAILY_WORKERS", "1.2"),
        ("OIP_GENERATOR_CMD", "{}"),
        ("OIP_COLUMNS", "[]"),
    ],
)
def test_invalid_settings(monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError):
        validate("api")


async def test_system_endpoints(monkeypatch, tmp_path):
    async with client() as c:
        monkeypatch.setenv("OIP_SHA", "a" * 40)
        assert (await c.get("/api/version")).json() == {
            "version": "1.0.0-rc1",
            "sha": "a" * 40,
        }
        assert (await c.get("/api/health")).status_code == 200
        monkeypatch.setenv("OIP_DATA_DIR", str(tmp_path))
        assert (await c.get("/api/health")).status_code == 503


async def test_page_files():
    async with client() as c:
        page = await c.get("/")
        files = re.findall(r'(?:src|href)="(/web/[^"]+)"', page.text)
        assert page.headers["cache-control"] == "no-cache"
        assert {p.name for p in (ROOT / "web").iterdir()} == {
            f.rsplit("/", 1)[1] for f in files
        }
        types = {"css": "text/css", "js": "text/javascript", "svg": "image/svg+xml"}
        assert "/web/favicon.svg" in files
        for file in files:
            reply = await c.get(file)
            assert reply.status_code == 200, file
            assert reply.headers["cache-control"] == "no-cache"
            assert reply.headers["content-type"].startswith(
                types[file.rsplit(".", 1)[1]]
            )
        tag = {"If-None-Match": reply.headers["etag"]}
        assert (await c.get(file, headers=tag)).status_code == 304
        assert (await c.get("/web/..%2findex.html")).status_code == 404
        assert (await c.get("/web/none.js")).status_code == 404


@pytest.mark.parametrize("route", ["register", "login"])
async def test_auth_rate_limit(monkeypatch, route):
    async with Session.begin() as db:
        await db.execute(delete(AuthAttempt))
    monkeypatch.setenv("OIP_AUTH_LIMIT", "1")
    try:
        async with client() as c:
            path = "/api/auth/" + route
            assert (await c.post(path, json={})).status_code == 400
            assert (await c.post(path, json={})).status_code == 429
    finally:
        async with Session.begin() as db:
            await db.execute(delete(AuthAttempt))


async def test_feedback():
    path = "/api/feedback"
    async with client() as a, client() as b, client() as guest:
        name = (await register(a))["username"]
        await register(b)
        item = {"kind": "idea", "text": " <b>More charts</b> "}
        assert (await guest.post(path, json=item)).status_code == 401
        assert (await guest.get(path)).status_code == 401
        assert (await a.post(path, json=dict(item, text="  "))).status_code == 400
        assert (await a.post(path, json=dict(item, kind="x"))).status_code == 400
        for _ in range(5):
            assert (await a.post(path, json=item)).status_code == 201
        assert (await a.post(path, json=item)).status_code == 429
        own = (await a.get(path)).json()
        assert not own["all"] and len(own["items"]) == 5
        assert own["items"][0]["text"] == "<b>More charts</b>"
        assert (await b.get(path)).json()["items"] == []
        async with Session.begin() as db:
            await db.execute(
                update(User).where(User.username == name).values(is_admin=True)
            )
        assert (await b.post(path, json=item)).status_code == 201
        seen = (await a.get(path)).json()
        assert seen["all"] and len({x["author"] for x in seen["items"]}) == 2
