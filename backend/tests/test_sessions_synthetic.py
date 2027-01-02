"""Regression checks for the cookie and the server record on each device."""

import asyncio
import subprocess
import sys
from datetime import timedelta

import pytest
from oip.api.handlers import digest
from oip.db import DeviceSession, Session, User, now
from sqlalchemy import select, update
from test_account_synthetic import credentials
from test_api import client, create_legacy, register, relogin


async def cli(*args):
    result = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "oip.admin", *args],
        timeout=20,
        capture_output=True,
        check=False,
    )
    return result.returncode


async def expires(c, days=None):
    key = digest(c.cookies["oip"])
    async with Session.begin() as db:
        row = await db.get(DeviceSession, key)
        if days is not None:
            row.expires = now() + timedelta(days=days)
        return row.expires if row else None


def ttl(response, days):
    cookie = response.headers["set-cookie"].lower()
    assert f"max-age={days * 86400}" in cookie
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie


async def test_sliding_member_cookie_and_server_expiry_with_concurrent_refresh():
    async with client() as browser:
        ttl(await create_legacy(browser, credentials()), 30)
        assert timedelta(days=29) < await expires(browser) - now() <= timedelta(days=30)
        initial = browser.cookies["oip"]
        assert "set-cookie" not in (await browser.get("/api/me")).headers
        await expires(browser, 3)
        responses = await asyncio.gather(*(browser.get("/api/me") for _ in range(6)))
        assert all(r.status_code == 200 for r in responses)
        changed = [r for r in responses if "set-cookie" in r.headers]
        assert len(changed) == 1
        ttl(changed[0], 30)
        assert browser.cookies["oip"] == initial
        assert timedelta(days=29) < await expires(browser) - now() <= timedelta(days=30)
        await expires(browser, -1)
        unauth = await browser.get("/api/me")
        assert unauth.status_code == 401 and "set-cookie" not in unauth.headers
        assert await expires(browser) < now()


async def test_rotation_on_admin_grant_and_revocation_invalidates_every_session():
    async with client() as a, client() as b:
        creds = await register(a)
        await relogin(b, creds)
        name = creds["username"]
        assert await cli(name) == 0
        for c in (a, b):
            assert await expires(c) is None
            assert (await c.get("/api/me")).status_code == 401
            result = await c.post("/api/auth/login", json=creds)
            ttl(result, 1)
            assert timedelta(hours=23) < await expires(c) - now() <= timedelta(days=1)
        short = await expires(a, 0.05)
        assert await cli(name) == 0
        assert "set-cookie" not in (await a.get("/api/me")).headers
        assert await expires(a) == short
        assert await cli(name, "--revoke") == 0
        for c in (a, b):
            assert (await c.get("/api/me")).status_code == 401
            assert await expires(c) is None
        ttl(await a.post("/api/auth/login", json=creds), 30)


async def test_role_snapshot_rejects_direct_role_edits_on_the_first_request():
    async with client() as c:
        credentials = await register(c)
        for value in (True, False):
            async with Session.begin() as db:
                await db.execute(
                    update(User)
                    .where(User.username == credentials["username"])
                    .values(is_admin=value)
                )
            assert (await c.get("/api/me")).status_code == 401
            assert await expires(c) is None
            await relogin(c, credentials)


async def test_logout_wins_over_renewal_and_secure_cookie_stays_secure(monkeypatch):
    async with client() as c:
        creds = await register(c)
        await expires(c, 2)
        response = await c.post("/api/auth/logout")
        cookies = response.headers.get_list("set-cookie")
        assert (
            response.status_code == 204
            and len(cookies) == 1
            and "max-age=0" in cookies[0].lower()
        )
        assert "oip" not in c.cookies
        monkeypatch.setenv("OIP_COOKIE_SECURE", "1")
        login = await c.post("/api/auth/login", json=creds)
        ttl(login, 30)
        assert "secure" in login.headers["set-cookie"].lower()


async def test_guest_deadline_is_fixed(monkeypatch):
    monkeypatch.setenv("OIP_GUEST_ENABLED", "1")
    async with client() as guest:
        response = await guest.post("/api/auth/guest")
        ttl(response, 30)
        original = await expires(guest, 8)
        response = await guest.get("/api/me")
        assert response.status_code == 200 and "set-cookie" not in response.headers
        assert await expires(guest) == original
        async with Session() as db:
            assert not await db.scalar(
                select(DeviceSession.admin_at_login).where(
                    DeviceSession.token_hash == digest(guest.cookies["oip"])
                )
            )


@pytest.mark.parametrize("locale", ["zh-CN", "en"])
async def test_privacy_describes_both_lifetimes(locale):
    async with client() as c:
        doc = (await c.get("/privacy")).text
        for text in (
            ["30 天", "24 小时", "自动续期", "立即失效"]
            if locale == "zh-CN"
            else [
                "30 days",
                "24 hours",
                "renews with activity",
                "existing sign-in sessions",
            ]
        ):
            assert text in doc


async def test_admin_by_verified_mail_normalizes_and_never_creates():
    creds = credentials()
    address = creds["username"] + "@example.test"
    async with client() as c:
        assert (await create_legacy(c, creds)).status_code == 201
        async with Session.begin() as db:
            user = await db.scalar(select(User).filter_by(username=creds["username"]))
            user.email = address
            ident = user.id
        assert await cli("--email", address) != 0
        assert (await c.get("/api/me")).status_code == 200
        async with Session.begin() as db:
            saved = await db.get(User, ident)
            assert not saved.is_admin
            saved.email_verified = now()
        assert await cli("--email", " " + address.upper() + " ") == 0
        assert (await c.get("/api/me")).status_code == 401
        async with Session() as db:
            assert (await db.get(User, ident)).is_admin
            count = len(list(await db.scalars(select(User.id))))
        await relogin(c, creds)
        assert await cli("--revoke", "--email", address) == 0
        assert (await c.get("/api/me")).status_code == 401
        missing = "unknown-" + address
        for params in (
            ("--email", missing),
            ("--email", "invalid"),
            ("--create", "--email", missing),
            (creds["username"], "--email", address),
        ):
            assert await cli(*params) != 0
        async with Session() as db:
            assert not (await db.get(User, ident)).is_admin
            assert len(list(await db.scalars(select(User.id)))) == count
