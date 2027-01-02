import json
import re
import time
from urllib.parse import parse_qs, parse_qsl, urlsplit

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from oip.api import social
from oip.db import Identity, Session, User
from sqlalchemy import select
from test_api import client, register


@pytest.fixture
def world(monkeypatch):
    """All four providers, answering for whoever `who` names."""
    key = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    monkeypatch.setenv("OIP_PUBLIC_URL", "http://localhost")
    for name in ("GOOGLE", "MICROSOFT", "GITHUB"):
        monkeypatch.setenv(f"OIP_{name}_ID", name.lower() + "-id")
        monkeypatch.setenv(f"OIP_{name}_SECRET", "s")
    monkeypatch.setenv("OIP_APPLE_ID", "apple-id")
    monkeypatch.setenv("OIP_APPLE_TEAM", "TEAM")
    monkeypatch.setenv("OIP_APPLE_KEY_ID", "KEY")
    monkeypatch.setenv("OIP_APPLE_KEY", key.decode().replace("\n", "\\n"))
    state = {"who": "1", "login": "some-dev", "claims": {}, "sent": [], "nonce": None}
    issuers = {
        "oauth2.googleapis.com": "https://accounts.google.com",
        "login.microsoftonline.com": "https://login.microsoftonline.com/t1/v2.0",
        "appleid.apple.com": "https://appleid.apple.com",
    }

    def answer(request):
        host = request.url.host
        state.setdefault("routes", []).append((request.method, host, request.url.path))
        if host == "api.github.com":
            assert request.headers["authorization"] == "Bearer secret-token"
            login = {"id": int(state["who"]), "login": state["login"]}
            return httpx.Response(200, json=login)
        body = dict(parse_qsl(request.content.decode()))
        state["sent"].append(body)
        if body["code"] == "bad":
            return httpx.Response(400, json={"error": "invalid_grant"})
        if host == "github.com":
            return httpx.Response(200, json={"access_token": "secret-token"})
        token = {
            "iss": issuers[host],
            "tid": "t1",
            "aud": body["client_id"],
            "exp": time.time() + 60,
            "nonce": state["nonce"],
            "sub": state["who"],
            **state["claims"],
        }
        text = "h." + social.pack(json.dumps(token).encode()) + ".s"
        return httpx.Response(200, json={"id_token": text})

    monkeypatch.setattr(
        social,
        "client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer)),
    )
    return state


async def visit(c, world, provider, code="ok", path=None, **change):
    r = await c.post(path or f"/api/auth/{provider}/start")
    assert r.status_code == 200, r.text
    query = parse_qs(urlsplit(r.json()["url"]).query)
    world["nonce"] = query.get("nonce", [None])[0]
    back = {"code": code, "state": query["state"][0], "extra": "x", **change}
    r = await c.get(f"/api/auth/{provider}/callback", params=back)
    assert r.status_code == 303 and "oip_flow=" in r.headers["set-cookie"]
    return r.headers["location"].split("=")[1]


async def test_google_disclosure_matches_scope_and_stored_identity(world, monkeypatch):
    """Even unsolicited profile claims must not populate the local account."""
    monkeypatch.setenv("OIP_MAIL_HOST", "127.0.0.1")
    world["claims"] = {
        "name": "Unrequested profile",
        "email": "unused@example.invalid",
        "email_verified": True,
        "hd": "example.invalid",
        "picture": "https://example.invalid/unused",
    }
    world["who"] = "synthetic-google-subject"
    async with client() as c:
        start = await c.post("/api/auth/google/start")
        assert start.status_code == 200
        target = urlsplit(start.json()["url"])
        assert target.hostname == "accounts.google.com"
        query = parse_qs(target.query)
        assert query["scope"] == ["openid email"]
        assert query.get("include_granted_scopes") != ["true"]
        world["nonce"] = query["nonce"][0]
        finish = await c.get(
            "/api/auth/google/callback",
            params={"state": query["state"][0], "code": "ok"},
        )
        assert finish.headers["location"].endswith("login=new")
        assert world["routes"] == [("POST", "oauth2.googleapis.com", "/token")]
        me = (await c.get("/api/me")).json()
        assert not me.get("email") and me["name"] != "Unrequested profile"
        async with Session() as db:
            identity = await db.get(Identity, ("google", world["who"]))
            assert identity is not None
            assert set(Identity.__table__.columns.keys()) == {
                "provider",
                "subject",
                "created",
                "user_id",
            }
            local = await db.get(User, identity.user_id)
            assert local.email == "unused@example.invalid" and local.email_verified
            assert local.nickname != "Unrequested profile"
            assert "unused" not in local.username


async def test_every_provider_signs_in(world, monkeypatch):
    monkeypatch.setenv("OIP_MAIL_HOST", "127.0.0.1")
    async with client() as c:
        assert set((await c.get("/api/auth/providers")).json().values()) == {True}
        for n, provider in enumerate(social.PROVIDERS):
            world["who"] = str(100 + n)
            expected = "verify_email" if provider == "google" else "new"
            assert await visit(c, world, provider) == expected
            name = (await c.get("/api/me")).json()["username"]
            assert re.fullmatch(r"u-[a-f0-9]{24}", name)
            assert (await c.get("/api/me")).json()["name"].startswith("用户")
            await c.post("/api/auth/logout")
            assert await visit(c, world, provider) == "ok"
            assert (await c.get("/api/me")).json()["username"] == name
            sent = world["sent"][-1]
            assert ("code_verifier" in sent) == (provider != "apple")
            assert sent["redirect_uri"].endswith(f"/api/auth/{provider}/callback")
            # Without a password nobody gets in through the password form.
            login = {"username": name, "password": "x" * 12}
            assert (await c.post("/api/auth/login", json=login)).status_code == 401


async def test_answers_that_do_not_fit(world):
    async with client() as c, client() as thief:
        world["who"] = "200"
        assert await visit(c, world, "google", state="other") == "expired"
        assert await visit(c, world, "google", code="bad") == "failed"
        assert await visit(c, world, "google", code="", error="access_denied") == (
            "cancelled"
        )
        for wrong in (
            {"aud": "someone-else"},
            {"iss": "https://example.com"},
            {"nonce": "old"},
            {"exp": 1},
        ):
            world["claims"] = wrong
            assert await visit(c, world, "google") == "failed", wrong
        world["claims"] = {}
        # A callback opened in a browser that did not start it signs nobody in.
        r = await c.post("/api/auth/google/start")
        state = parse_qs(urlsplit(r.json()["url"]).query)["state"][0]
        r = await thief.get(
            "/api/auth/google/callback", params={"code": "ok", "state": state}
        )
        assert r.headers["location"] == "/?login=expired"
        assert (await c.get("/api/me")).status_code == 401
        async with Session() as db:
            assert not await db.scalar(
                select(Identity).where(Identity.subject == "200")
            )
        r = await c.post("/api/auth/google/start", headers={"Host": "127.0.0.1"})
        assert r.status_code == 409 and r.json()["site"] == "http://localhost"


async def test_link_and_unlink(world, monkeypatch):
    async with client() as c, client() as other:
        login = await register(c)
        world["who"] = "300"
        path = "/api/me/logins/github/link"
        assert await visit(c, world, "github", path=path) == "linked"
        await c.post("/api/auth/logout")
        assert await visit(c, world, "github") == "ok"
        assert (await c.get("/api/me")).json()["username"] == login["username"]
        assert (await c.get("/api/me/logins")).json() == {
            "password": True,
            "linked": ["github"],
        }
        await register(other)
        assert await visit(other, world, "github", path=path) == "used"
        assert (await c.post("/api/me/logins/github/unlink")).status_code == 200
        assert (await c.post("/api/me/logins/github/unlink")).status_code == 404
        # The last way in stays.
        monkeypatch.setenv("OIP_MAIL_HOST", "127.0.0.1")
        world["who"] = "301"
        world["login"] = login["username"]  # Taken, so the new account gets another
        await other.post("/api/auth/logout")
        assert await visit(other, world, "github") == "new"
        name = (await other.get("/api/me")).json()["username"]
        assert login["username"] not in name and name.startswith("u-")
        assert (await other.post("/api/me/logins/github/unlink")).status_code == 409
        async with Session() as db:
            made = await db.scalar(select(User).where(User.username == name))
            assert made.password_hash == ""


async def test_configuration(world, monkeypatch):
    social.validate()
    monkeypatch.setenv("OIP_PUBLIC_URL", "http://example.com")
    with pytest.raises(ValueError, match="OIP_PUBLIC_URL"):
        social.validate()
    monkeypatch.setenv("OIP_PUBLIC_URL", "https://example.com")
    monkeypatch.setenv("OIP_APPLE_KEY", "nonsense")
    with pytest.raises(ValueError, match="OIP_APPLE_KEY"):
        social.validate()
    monkeypatch.delenv("OIP_GOOGLE_SECRET")
    with pytest.raises(ValueError, match="OIP_GOOGLE_ID"):
        social.validate()
    async with client() as c:
        assert (await c.get("/api/auth/providers")).json()["google"] is False
        assert (await c.post("/api/auth/google/start")).status_code == 503


@pytest.mark.parametrize("mode", ["development", "production", "test"])
async def test_only_existing_social_accounts_can_login_without_mail(
    world, monkeypatch, mode
):
    monkeypatch.setenv("OIP_MAIL_HOST", "127.0.0.1")
    async with client() as c:
        world["who"] = f"existing-{mode}"
        assert await visit(c, world, "google") == "verify_email"
        await c.post("/api/auth/logout")
        monkeypatch.setenv("OIP_ENV", mode)
        if mode == "test":
            monkeypatch.setenv("OIP_TEST_USERNAME_REGISTRATION", "1")
        monkeypatch.setenv("OIP_MAIL_HOST", "")
        assert await visit(c, world, "google") == "ok"
        await c.post("/api/auth/logout")
        world["who"] = f"new-{mode}"
        assert await visit(c, world, "google") == "closed"
        assert (await c.get("/api/me")).status_code == 401
