"""Release checks on synthetic data only."""

import re

import pytest
from oip.config import ROOT
from oip.db import AuthAttempt, Session, User
from oip.runtime import validate
from sqlalchemy import delete, update
from test_api import client, register, relogin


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
        assert page.headers["x-content-type-options"] == "nosniff"
        # Only the signed confirmation page needs this script.
        assert "/web/unsubscribe.js" not in files
        files.append("/web/unsubscribe.js")
        documents = ["/web/privacy.html", "/web/terms.html", "/web/document.js"]
        assert set(documents).isdisjoint(files)
        files.extend(documents)
        files.extend(
            "/web/" + name
            for name in (
                "apple-touch-icon.png",
                "share.png",
                "favicon.ico",
                "robots.txt",
            )
        )
        # Market code and its charting library stay off the initial page.
        markets = [
            "/web/markets.js",
            "/web/candles.js",
            "/web/market-info.js",
            "/web/market-overview.js",
            "/web/market-data.js",
            "/web/market-inspect.js",
            "/web/market-line.js",
            "/web/markets.css",
            "/web/vendor/lightweight-charts-5.4.0/lightweight-charts.standalone.production.js",
        ]
        assert set(markets).isdisjoint(files)
        files.extend(markets)
        # Account-specific model management stays out of public page loads.
        models = ["/web/models.js", "/web/models.css"]
        assert set(models).isdisjoint(files)
        files.extend(models)
        marks = sorted((ROOT / "web/institutions").iterdir())
        assert len(marks) == 12
        assert "!web/institutions/*" in (ROOT / ".dockerignore").read_text()
        files.extend(f"/web/institutions/{m.name}" for m in marks)
        assert {p.name for p in (ROOT / "web").iterdir()} == {
            f.split("/")[2] for f in files
        } | {"404.html"}
        assert "/web/favicon.svg" in files
        assert "/web/fonts/fonts.css" in files
        preloads = re.findall(r'<link rel="preload" href="([^"]+)"', page.text)
        assert len(preloads) == 1
        assert re.fullmatch(r"/web/fonts/oip-sans-[0-9a-f]{12}\.woff2", preloads[0])

        types = {
            "css": "text/css",
            "html": "text/html",
            "js": "text/javascript",
            "svg": "image/svg+xml",
            "woff2": "font/woff2",
            "ico": "image/x-icon",
            "png": "image/png",
            "jpg": "image/jpeg",
            "txt": "text/plain",
        }
        for file in files:
            reply = await c.get(file)
            assert reply.status_code == 200, file
            assert reply.headers["x-content-type-options"] == "nosniff"
            cache = (
                "public, max-age=31536000, immutable"
                if file.endswith(".woff2")
                else "no-cache"
            )
            assert reply.headers["cache-control"] == cache
            assert reply.headers["content-type"].startswith(
                types[file.rsplit(".", 1)[1]]
            )
            tag = {"If-None-Match": reply.headers["etag"]}
            fresh = await c.get(file, headers=tag)
            assert fresh.status_code == 304
            assert fresh.headers["cache-control"] == cache
        assert (await c.get("/web/..%2findex.html")).status_code == 404
        assert (await c.get("/web/none.js")).status_code == 404
        missing = await c.get("/web/fonts/missing-000000000000.woff2")
        assert missing.status_code == 404
        assert missing.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("route", ["register", "login", "code", "reset"])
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
        credentials = await register(a)
        name = credentials["username"]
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
        assert all(
            "public_id" not in item and "author" not in item for item in own["items"]
        )
        assert own["items"][0]["text"] == "<b>More charts</b>"
        assert (await b.get(path)).json()["items"] == []
        async with Session.begin() as db:
            await db.execute(
                update(User).where(User.username == name).values(is_admin=True)
            )
        await relogin(a, credentials)
        assert (await b.post(path, json=item)).status_code == 201
        seen = (await a.get(path)).json()
        assert seen["all"] and {x["public_id"] for x in seen["items"]} == {
            (await a.get("/api/me")).json()["public_id"],
            (await b.get("/api/me")).json()["public_id"],
        }
