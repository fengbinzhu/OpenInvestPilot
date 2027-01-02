"""End-to-end account flows. All SMTP and Siteverify traffic stays on loopback."""

import asyncio
import os
import re
import secrets
from datetime import timedelta
from email import policy
from email.parser import BytesParser

import httpx
import pytest
from oip import mail
from oip.api import accounts
from oip.app import app
from oip.config import email_address
from oip.db import (
    DeviceSession,
    Identity,
    MailCode,
    MailQuota,
    Session,
    TurnstileToken,
    User,
    now,
    uid,
)
from oip.runtime import validate
from sqlalchemy import delete, select, update
from test_api import client, create_legacy

from scripts.account_preview import KEY, SITE, Loopback


@pytest.fixture
async def fake(tmp_path, monkeypatch):
    async with Session.begin() as db:
        for model in (MailCode, MailQuota, TurnstileToken):
            await db.execute(delete(model))
    with Loopback(tmp_path / "mail") as local:
        for key, value in local.settings("http://localhost").items():
            monkeypatch.setenv(key, value)
        monkeypatch.setattr(accounts, "VERIFY", local.verify_url)
        yield local


def proof(action, host="localhost"):
    return {"turnstile": f"{action}:{host}:{uid()}"}


def messages(fake):
    return [
        BytesParser(policy=policy.default).parsebytes(p.read_bytes())
        for p in sorted(fake.folder.glob("*.eml"))
    ]


def body(message):
    return message.get_body(("plain",)).get_content()


async def send(c, address, purpose="register", language="zh"):
    path = "/api/auth/code"
    data = {"email": address, "language": language, **proof("send_code")}
    if purpose == "bind":
        path = "/api/me/email/code"
    else:
        data["purpose"] = purpose
    return await c.post(path, json=data)


async def get_code(c, fake, address, purpose="register", language="zh"):
    r = await send(c, address, purpose, language)
    assert r.status_code == 200
    assert set(r.json()) == {"request_id"}
    delivered = messages(fake)[-1]
    assert delivered["to"] == address.strip().lower()
    code = re.search(r"\b[0-9]{6}\b", body(delivered))[0]
    assert code in delivered.get_body(("html",)).get_content()
    return {**r.json(), "email": address, "code": code}


async def age(minutes=2):
    async with Session.begin() as db:
        await db.execute(
            update(MailCode).values(created=now() - timedelta(minutes=minutes))
        )


def credentials():
    return {"username": secrets.token_hex(6), "password": secrets.token_hex(16)}


async def signup(c, fake, email):
    auth = {"email": email, "password": credentials()["password"]}
    data = {**auth, **await get_code(c, fake, email), **proof("register")}
    result = await c.post("/api/auth/register", json=data)
    assert result.status_code == 201
    number = result.json()["public_id"]
    assert re.fullmatch("[1-9][0-9]{7}", number)
    assert result.json()["name"] == "用户" + number[-4:]
    assert result.json()["name_en"] == "User " + number[-4:]
    assert result.json()["username"].startswith("u-")
    assert email.partition("@")[0].lower() not in result.text.lower()
    return auth


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("human", [False, True])
async def test_switches(fake, monkeypatch, enabled, human):
    if not enabled:
        monkeypatch.setenv("OIP_MAIL_HOST", "")
    if not human:
        monkeypatch.setenv("OIP_TURNSTILE_SITE", "")
        monkeypatch.setenv("OIP_TURNSTILE_SECRET", "")
    validate("api")
    async with client() as c:
        options = (await c.get("/api/auth/settings")).json()
        assert (options["mail"], bool(options["site"])) == (enabled, human)
        assert options["registration"] is enabled
        auth = credentials()
        address = auth["username"] + "@example.test"
        data = auth.copy()
        if enabled:
            data.pop("username")
            auth = {"email": address, "password": auth["password"]}
            assert (
                await c.post("/api/auth/register", json={**data, **proof("register")})
            ).status_code == 400
            if human:
                assert (
                    await c.post(
                        "/api/auth/code", json={"email": address, "purpose": "register"}
                    )
                ).status_code == 400
            data.update(await get_code(c, fake, address))
        else:
            assert (await send(c, address)).status_code == 404
            assert (await c.post("/api/auth/register", json=data)).status_code == 403
            monkeypatch.setenv("OIP_TEST_USERNAME_REGISTRATION", "1")
        if human:
            assert (await c.post("/api/auth/register", json=data)).status_code == 400
            data.update(proof("register"))
        assert (await c.post("/api/auth/register", json=data)).status_code == 201
        await c.post("/api/auth/logout")
        if human:
            assert (await c.post("/api/auth/login", json=auth)).status_code == 400
            auth.update(proof("login"))
        assert (await c.post("/api/auth/login", json=auth)).status_code == 200
        assert len(messages(fake)) == int(enabled)


async def test_email_sign_in_and_recovery(fake):
    email = " First.Last+Pilot@EXAMPLE.TEST "
    async with client() as a, client() as b, client() as guest:
        auth = await signup(a, fake, email)
        assert (await a.get("/api/me/email")).json() == {
            "email": "first.last+pilot@example.test",
            "enabled": False,
            "password": True,
        }
        login = {**auth, **proof("login")}
        assert (await b.post("/api/auth/login", json=login)).status_code == 200
        other = await get_code(a, fake, "spare@example.test", "bind")
        await age()
        data = await get_code(guest, fake, email, "reset", "en")
        data.update(password=secrets.token_hex(12), language="en")
        assert (await guest.post("/api/auth/reset", json=data)).status_code == 200
        assert messages(fake)[-1]["subject"] == "Password changed"
        for c in (a, b):
            assert (await c.get("/api/me")).status_code == 401
        assert (await guest.post("/api/auth/reset", json=data)).status_code == 400
        assert (
            await a.post("/api/auth/login", json={**auth, **proof("login")})
        ).status_code == 401
        auth["password"] = data["password"]
        assert (
            await a.post("/api/auth/login", json={**auth, **proof("login")})
        ).status_code == 200
        other.update(password=data["password"])
        assert (await a.post("/api/me/email", json=other)).status_code == 400


async def test_legacy_bind_change_remove(fake, monkeypatch):
    async with client() as c:
        monkeypatch.setenv("OIP_MAIL_HOST", "")
        auth = credentials()
        r = await create_legacy(c, {**auth, **proof("register")})
        assert r.status_code == 201
        await c.post("/api/auth/logout")
        monkeypatch.setenv("OIP_MAIL_HOST", "127.0.0.1")
        assert (
            await c.post("/api/auth/login", json={**auth, **proof("login")})
        ).status_code == 200
        path = "/api/me/rebalance-mail"
        assert (await c.post(path, json={"enabled": True})).status_code == 409
        assert (
            await c.post("/api/me/email/code", json={"email": "a@example.test"})
        ).status_code == 400
        first = await get_code(c, fake, "old@example.test", "bind")
        assert (await c.post("/api/me/email", json=first)).status_code == 200
        assert (
            await c.post(path, json={"enabled": True, "language": "en"})
        ).status_code == 200
        second = await get_code(c, fake, "new@example.test", "bind")
        assert (await c.post("/api/me/email", json=second)).status_code == 400
        second["password"] = auth["password"]
        assert (await c.post("/api/me/email", json=second)).status_code == 200
        assert messages(fake)[-1]["to"] == first["email"]
        assert messages(fake)[-1]["subject"] == "邮箱已更换"
        assert (await c.get("/api/me/email")).json()["enabled"]
        remove = "/api/me/email/remove"
        assert (await c.post(remove, json={"password": "incorrect"})).status_code == 400
        assert (
            await c.post(remove, json={"password": auth["password"]})
        ).status_code == 200
        assert messages(fake)[-1]["to"] == second["email"]
        assert messages(fake)[-1]["subject"] == "邮箱已移除"
        assert (await c.get("/api/me/email")).json() == {
            "email": None,
            "password": True,
            "enabled": False,
        }


async def test_daily_limit_does_not_block_email_removal(fake, monkeypatch, caplog):
    monkeypatch.setenv("OIP_MAIL_DAILY", "1")
    async with client() as c:
        auth = await signup(c, fake, "last@example.test")
        assert (
            await c.post("/api/me/email/remove", json={"password": auth["password"]})
        ).status_code == 409
        async with Session.begin() as db:
            owner = await db.scalar(select(User.id).where(User.email == auth["email"]))
            db.add(Identity(provider="google", subject=uid(), user_id=owner))
        r = await c.post("/api/me/email/remove", json={"password": auth["password"]})
        assert r.status_code == 200
        assert not (await c.get("/api/me/email")).json()["email"]
        assert len(messages(fake)) == 1
        assert "Account notice skipped at daily limit" in caplog.text
        assert "last@example.test" not in caplog.text


async def test_social_account_can_set_password(fake):
    async with client() as c:
        session = uid()
        async with Session.begin() as db:
            user = User(username=uid(), password_hash="")
            db.add(user)
            await db.flush()
            db.add(Identity(provider="google", subject=uid(), user_id=user.id))
            db.add(
                DeviceSession(
                    token_hash=accounts.digest(session),
                    user_id=user.id,
                    expires=now() + timedelta(hours=2),
                )
            )
        c.cookies.set("oip", session)
        email = "social@example.test"
        data = await get_code(c, fake, email, "bind")
        assert (await c.post("/api/me/email", json=data)).status_code == 200
        await age()
        reset = await get_code(c, fake, email, "reset")
        password = secrets.token_hex(12)
        assert (
            await c.post("/api/auth/reset", json={**reset, "password": password})
        ).status_code == 200
        assert (
            await c.post(
                "/api/auth/login",
                json={"username": email, "password": password, **proof("login")},
            )
        ).status_code == 200
        assert (await c.get("/api/me/logins")).json() == {
            "password": True,
            "linked": ["google"],
        }


async def test_code_is_single_use_with_automatic_username(fake):
    async with client() as a, client() as b:
        auth = await signup(a, fake, "user1@example.test")
        data = await get_code(b, fake, "user2@example.test")

        async def finish(c, username):
            r = await c.post(
                "/api/auth/register",
                json={
                    **data,
                    "password": auth["password"],
                    "username": username,
                    **proof("register"),
                },
            )
            return r.status_code

        results = await asyncio.gather(finish(a, "winner1"), finish(b, "winner2"))
        assert sorted(results) == [201, 400]
        assert await finish(b, "winner3") == 400
        async with Session() as db:
            assert (
                len(
                    (
                        await db.scalars(
                            select(User).where(User.email == data["email"])
                        )
                    ).all()
                )
                == 1
            )


async def test_mail_ignores_client_username_even_for_concurrent_registrations(fake):
    async with client() as a, client() as b:
        auth = credentials()
        first = await get_code(a, fake, "one@example.test")
        second = await get_code(b, fake, "two@example.test")

        async def finish(c, data):
            r = await c.post(
                "/api/auth/register", json={**data, **auth, **proof("register")}
            )
            return r.status_code

        result = await asyncio.gather(finish(a, first), finish(b, second))
        assert result == [201, 201]
        profiles = [(await c.get("/api/me")).json() for c in (a, b)]
        assert len({p["username"] for p in profiles}) == 2
        assert all(p["username"] != auth["username"] for p in profiles)


async def test_code_limits_and_binding_to_request(fake):
    async with client() as c:
        address = "limits@example.test"
        old = await get_code(c, fake, address)
        await age()
        fresh = await get_code(c, fake, address)

        async def finish(data):
            return await c.post(
                "/api/auth/register",
                json={**credentials(), **data, **proof("register")},
            )

        assert (await finish(old)).status_code == 400
        assert (await finish({**fresh, "request_id": uid()})).status_code == 400
        assert (
            await finish({**fresh, "email": "other@example.test"})
        ).status_code == 400
        assert (
            await c.post(
                "/api/auth/reset", json={**fresh, "password": secrets.token_hex(12)}
            )
        ).status_code == 400
        async with Session() as db:
            assert (await db.get(MailCode, fresh["request_id"])).errors == 0
        wrong = "111111" if fresh["code"] != "111111" else "222222"
        for _ in range(6):
            assert (await finish({**fresh, "code": wrong})).status_code == 400
        async with Session() as db:
            assert (await db.get(MailCode, fresh["request_id"])).errors == 5
        assert (await finish(fresh)).status_code == 400
        await age()
        last = await get_code(c, fake, address)
        async with Session.begin() as db:
            row = await db.get(MailCode, last["request_id"])
            assert timedelta(minutes=10) == row.expires - row.created
            row.expires = now()
        assert (await finish(last)).status_code == 400


async def test_indistinguishable_answers_and_no_secrets(fake, caplog):
    existing = "private@example.test"
    async with client() as c:
        auth = await signup(c, fake, existing)
        first = messages(fake)[0]
        code = re.search(r"\b[0-9]{6}\b", body(first))[0]
        responses = []
        for purpose in ("register", "reset", "bind"):
            await age()
            before = len(messages(fake))
            a = await send(c, existing, purpose)
            assert len(messages(fake)) == before + 1
            if purpose != "reset":
                assert messages(fake)[-1]["subject"] == "你已经有账号"
                assert not re.search(r"\b[0-9]{6}\b", body(messages(fake)[-1]))
            b = await send(c, purpose + "@example.test", purpose)
            assert len(messages(fake)) == before + (1 if purpose == "reset" else 2)
            assert a.status_code == b.status_code == 200
            left, right = a.json(), b.json()
            assert left.pop("request_id") != right.pop("request_id")
            assert left == right == {}
            responses.extend([a, b])
        for bad in (
            {"password": code},
            {"code": code + "!"},
            {"turnstile": [auth["password"]]},
        ):
            r = await c.post("/api/auth/register", json={**auth, **bad})
            assert r.status_code == 400
            responses.append(r)
        async with Session() as db:
            records = []
            for table in (User, MailCode, DeviceSession, TurnstileToken):
                records.extend((await db.execute(table.__table__.select())).all())
        strings = [v for row in records for v in row if isinstance(v, str)]
        visible = caplog.text + repr(strings) + "".join(r.text for r in responses)
        for value in (auth["password"], KEY, os.environ["OIP_SECRET_KEY"]):
            assert value not in visible
        # A random digest can contain the same six digits as a substring.
        assert not re.search(rf"\b{code}\b", visible)
        assert all(
            row.source != "127.0.0.1" for row in records if "source" in row._mapping
        )


async def test_turnstile_fails_closed(fake, monkeypatch):
    path = "/api/auth/register"
    async with client() as c:
        auth = credentials()
        for bad in (
            {},
            {"turnstile": "bad"},
            proof("login"),
            proof("register", "different.test"),
        ):
            r = await c.post(path, json={**auth, **bad})
            assert r.status_code == 400 and r.json()["field"] == "turnstile"
        fake.http_status = 502
        r = await c.post(path, json={**auth, **proof("register")})
        assert r.status_code == 503 and "later" in r.json()["detail"]
        fake.http_status = 200
        fake.delay = 0.2
        with monkeypatch.context() as patch:
            patch.setattr(accounts, "TIMEOUT", 0.05)
            assert (
                await c.post(path, json={**auth, **proof("register")})
            ).status_code == 503
        fake.delay = 0
        code = await get_code(c, fake, "human@example.test")
        token = proof("register")
        assert (await c.post(path, json={**auth, **code, **token})).status_code == 201
        fake.used.clear()  # Simulate Siteverify not yet seeing the first redemption.
        again = await c.post(path, json={**auth, **code, **token})
        assert again.status_code == 400 and again.json()["field"] == "turnstile"
        assert not fake.used
        assert (await c.get("/api/auth/providers")).status_code == 200


async def test_per_address_and_site_quota(fake, monkeypatch):
    async with client() as c:
        address = "cap@example.test"
        responses = await asyncio.gather(
            send(c, address), send(c, address.upper(), "reset")
        )
        assert sorted(r.status_code for r in responses) == [200, 429]
        for _ in range(4):
            await age()
            assert (await send(c, address)).status_code == 200
        await age()
        assert (await send(c, address, "reset")).status_code == 429
        await age(61)
        assert (await send(c, address)).status_code == 200
        async with Session() as db:
            assert len((await db.scalars(select(MailCode))).all()) == 1
        monkeypatch.setenv("OIP_MAIL_DAILY", "6")
        assert (await send(c, "another@example.test")).status_code == 429
        async with Session.begin() as db:
            row = await db.get(MailQuota, 1)
            assert row.used == 6
            row.day -= timedelta(days=1)
        assert (await send(c, "another@example.test")).status_code == 200


async def test_shared_source_limit_across_processes(fake, monkeypatch):
    monkeypatch.setenv("OIP_TURNSTILE_SITE", "")
    monkeypatch.setenv("OIP_TURNSTILE_SECRET", "")
    async with client() as c:
        for i in range(19):
            assert (
                await send(c, f"source{i}@example.test", "reset")
            ).status_code == 200
    # Start a second application with its own connections to the same disposable DB.
    program = """
import asyncio, httpx
from oip.app import app
from oip.db import engine
async def check():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://localhost',
                                 headers={'X-OIP':'browser'}) as c:
        for i, expected in enumerate([200,429]):
            r = await c.post('/api/auth/code', json={'email':f'proc{i}@example.test','purpose':'reset'})
            assert r.status_code == expected
    await engine.dispose()
asyncio.run(check())
"""
    import sys

    process = await asyncio.create_subprocess_exec(sys.executable, "-c", program)
    assert await asyncio.wait_for(process.wait(), timeout=45) == 0
    async with client() as c:
        assert (await send(c, "again@example.test")).status_code == 429
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, client=("127.0.0.2", 1)),
        base_url="http://localhost",
        headers={"X-OIP": "browser"},
    ) as c:
        assert (await send(c, "another-source@example.test")).status_code == 200


@pytest.mark.parametrize(
    "value",
    [
        "a@example.test\r\nBcc: other@example.test",
        "名字@example.test",
        "a..b@example.test",
        "a@invalid",
        "a@-bad.test",
        "a@a.test,b@b.test",
        "a" * 65 + "@example.test",
        "a@" + "a." * 126 + "b",
    ],
)
def test_bad_addresses(value):
    with pytest.raises(ValueError, match="Invalid email"):
        email_address(value)


def test_config_and_header_injection(fake, monkeypatch):
    with pytest.raises(ValueError):
        mail.message("a@example.test", "ok\nBcc: x@example.test", "test", "test", "en")
    with pytest.raises(ValueError):
        mail.account_message("a@example.test\nBcc: x@example.test", "test", "zh")
    for missing in (
        "OIP_PUBLIC_URL",
        "OIP_MAIL_FROM",
        "OIP_MAIL_USER",
        "OIP_MAIL_PASSWORD",
        "OIP_TURNSTILE_SECRET",
        "OIP_TURNSTILE_SITE",
    ):
        with monkeypatch.context() as patch:
            patch.setenv("OIP_MAIL_USER", "test-user")
            patch.setenv("OIP_MAIL_PASSWORD", "test-password")
            patch.setenv(missing, "")
            with pytest.raises(ValueError, match=missing) as err:
                validate("api")
            assert "test-password" not in str(err.value)
    for key, value in (
        ("OIP_MAIL_SECURITY", "bad"),
        ("OIP_MAIL_PORT", "99999"),
        ("OIP_MAIL_DAILY", "0"),
        ("OIP_MAIL_FROM", "not-a-mailbox"),
    ):
        with monkeypatch.context() as patch:
            patch.setenv(key, value)
            with pytest.raises(ValueError, match=key):
                validate("mail")
    monkeypatch.setenv("OIP_ENV", "production")
    monkeypatch.setenv("OIP_DB_TLS", "verify_identity")
    monkeypatch.setenv("OIP_COOKIE_SECURE", "1")
    monkeypatch.setenv("OIP_MAIL_HOST", "smtp.example.test")
    with pytest.raises(ValueError, match="OIP_MAIL_SECURITY"):
        validate("mail")
    monkeypatch.setenv("OIP_MAIL_HOST", "127.0.0.1")
    validate("mail")
    for site, key in (
        (SITE, "custom"),
        ("custom", KEY),
        ("3x00000000000000000000FF", "custom"),
        ("custom", "2x0000000000000000000000000000000AA"),
    ):
        monkeypatch.setenv("OIP_TURNSTILE_SITE", site)
        monkeypatch.setenv("OIP_TURNSTILE_SECRET", key)
        with pytest.raises(ValueError, match="Turnstile"):
            validate("api")
    monkeypatch.setenv("OIP_TURNSTILE_SECRET", "custom")
    validate("api")


async def test_send_after_response_and_login_work(fake, monkeypatch):
    delivered = []

    async def observed(scope, receive, send_message):
        async def observe(event):
            await send_message(event)
            if event["type"] == "http.response.body" and not event.get("more_body"):
                delivered.append("response")

        await app(scope, receive, observe)

    async def notify(*args):
        delivered.append("smtp")

    monkeypatch.setattr(mail, "notify", notify)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=observed),
        base_url="http://localhost",
        headers={"X-OIP": "browser"},
    ) as c:
        assert (await send(c, "after@example.test")).status_code == 200
        assert delivered == ["response", "smtp"]
        called = []
        original = accounts.matches

        async def verify(stored, password):
            called.append(bool(stored))
            return await original(stored, password)

        monkeypatch.setattr(accounts, "matches", verify)
        login = credentials()
        assert (
            await c.post("/api/auth/login", json={**login, **proof("login")})
        ).status_code == 401
        async with Session.begin() as db:
            db.add(User(username=login["username"], password_hash=accounts.dummy))
        assert (
            await c.post("/api/auth/login", json={**login, **proof("login")})
        ).status_code == 401
        assert called == [False, True]


async def test_wrong_account_cannot_bind_or_consume_code(fake, monkeypatch):
    monkeypatch.setenv("OIP_MAIL_HOST", "")
    async with client() as owner, client() as other:
        for c in (owner, other):
            data = {**credentials(), **proof("register")}
            assert (await create_legacy(c, data)).status_code == 201
        monkeypatch.setenv("OIP_MAIL_HOST", "127.0.0.1")
        email = "owner+local@example.test"
        code = await get_code(owner, fake, email, "bind")
        assert (await other.post("/api/me/email", json=code)).status_code == 400
        assert (await owner.post("/api/me/email", json=code)).status_code == 200
        await age()
        before = await send(other, email, "bind")
        success = await send(other, "free@example.test", "bind")
        assert before.status_code == success.status_code == 200
        assert set(before.json()) == set(success.json()) == {"request_id"}
        assert messages(fake)[-2]["Subject"] == "你已经有账号"


async def test_bound_code_requires_an_authenticated_rate_limited_request(
    fake, monkeypatch
):
    from oip.db import AuthAttempt

    async with Session.begin() as db:
        await db.execute(delete(AuthAttempt))
    monkeypatch.setenv("OIP_AUTH_LIMIT", "1")
    async with client() as c:
        path = "/api/me/email/code"
        assert (await c.post(path, json={})).status_code == 401
        assert (await c.post(path, json={})).status_code == 429
    async with Session.begin() as db:
        await db.execute(delete(AuthAttempt))


async def test_mail_registration_hides_identifiers_and_masks_legacy_handles(
    fake, monkeypatch
):
    async with client() as a, client() as b:
        local = "hidden" + uid()[:10]
        email = local + "@mail.example.org"
        data = await get_code(a, fake, email)
        for nickname in (
            email,
            local.upper(),
            "@" + local,
            "bad\u202econtrol",
            "Open Ｉnvest Pilot",
            "管 理 员",
        ):
            result = await a.post(
                "/api/auth/register",
                json={
                    **data,
                    "password": credentials()["password"],
                    "nickname": nickname,
                    **proof("register"),
                },
            )
            assert result.status_code == 400
        secret = credentials()["password"]
        made = await a.post(
            "/api/auth/register",
            json={
                **data,
                "password": secret,
                "nickname": "  小 雨  ",
                **proof("register"),
            },
        )
        assert made.status_code == 201 and made.json()["name"] == "小 雨"
        assert (await a.post("/api/me/name", json={"name": local})).status_code == 400
        await signup(b, fake, uid()[:10] + "@example.net")
        post = await a.post("/api/posts", json={"text": "Hello"})
        assert post.status_code == 201
        link = "/api/posts/" + post.json()["id"]
        assert (
            await b.post(
                "/api/posts", json={"text": "Reply", "parent_id": post.json()["id"]}
            )
        ).status_code == 201
        for path in (link, "/api/posts", "/api/posts/own?replies=true"):
            result = await b.get(path)
            assert result.status_code == 200
            assert (
                local not in result.text and made.json()["username"] not in result.text
            )
        async with Session.begin() as db:
            member = await db.scalar(select(User).where(User.email == email))
            member.username = member.nickname = local
        assert local not in (await b.get(link)).text
        monkeypatch.setenv("OIP_MAIL_HOST", "")
        monkeypatch.setenv("OIP_ENV", "production")
        assert not (await b.get("/api/auth/settings")).json()["registration"]
        assert (
            await b.post("/api/auth/register", json=credentials())
        ).status_code == 403
        for identity in ({"email": email}, {"username": local}):
            response = await a.post(
                "/api/auth/login",
                json={**identity, "password": secret, **proof("login")},
            )
            assert response.status_code == 200 and response.json()["name"].startswith(
                "用户"
            )


@pytest.mark.parametrize("mode", [None, "development", "test", "production"])
async def test_no_mail_is_closed_by_default_and_legacy_accounts_can_login(
    monkeypatch, mode
):
    auth = credentials()
    async with client() as c:
        assert (await create_legacy(c, auth)).status_code == 201
        async with Session.begin() as db:
            row = await db.scalar(
                select(User).filter_by(username=auth["username"].lower())
            )
            row.is_admin = mode == "production"
            owner = row.id
        await c.post("/api/auth/logout")
        monkeypatch.delenv("OIP_TEST_USERNAME_REGISTRATION", raising=False)
        if mode is None:
            monkeypatch.delenv("OIP_ENV", raising=False)
        else:
            monkeypatch.setenv("OIP_ENV", mode)
        settings = (await c.get("/api/auth/settings")).json()
        assert not settings["mail"] and not settings["registration"]
        assert (
            await c.post("/api/auth/register", json=credentials())
        ).status_code == 403
        assert (
            await c.post(
                "/api/auth/register",
                json={"email": "new@example.test", "password": auth["password"]},
            )
        ).status_code == 403
        assert (await send(c, "new@example.test")).status_code == 404
        for by in ({"username": auth["username"]}, {"email": "unknown@example.test"}):
            denied = await c.post(
                "/api/auth/login", json={**by, "password": secrets.token_hex(12)}
            )
            assert (
                denied.status_code == 401
                and denied.json()["detail"] == "Incorrect email or password"
            )
        result = await c.post(
            "/api/auth/login", json={**auth, "username": auth["username"].upper()}
        )
        assert result.status_code == 200
        async with Session() as db:
            existing = await db.get(User, owner)
            assert existing.is_admin == (mode == "production")


async def test_test_only_signup_does_not_override_mail_or_reopen_public_signup(
    fake, monkeypatch
):
    monkeypatch.setenv("OIP_TEST_USERNAME_REGISTRATION", "1")
    async with client() as c:
        data = credentials()
        assert (
            await c.post("/api/auth/register", json={**data, **proof("register")})
        ).status_code == 400
        monkeypatch.setenv("OIP_MAIL_HOST", "")
        assert not (await c.get("/api/auth/settings")).json()["registration"]
        assert (
            await c.post("/api/auth/register", json={**data, **proof("register")})
        ).status_code == 201
        for mode in ("development", "production"):
            monkeypatch.setenv("OIP_ENV", mode)
            assert (
                await c.post("/api/auth/register", json=credentials())
            ).status_code == 403


def test_production_rejects_test_signup_before_serving(monkeypatch, tmp_path):
    import subprocess
    import sys

    monkeypatch.setenv("OIP_ENV", "production")
    monkeypatch.setenv("OIP_COOKIE_SECURE", "1")
    monkeypatch.setenv("OIP_TEST_USERNAME_REGISTRATION", "1")
    for role in ("api", "worker", "evolve", "daily", "mail"):
        with pytest.raises(ValueError, match="OIP_TEST_USERNAME_REGISTRATION"):
            validate(role)
    # Exercise the real import used by the ASGI server, with no database service.
    result = subprocess.run(
        [sys.executable, "-c", "import oip.app"],
        check=False,
        env={
            **os.environ,
            "DATABASE_URL": f"sqlite+aiosqlite:///{tmp_path}/closed.db",
            "OIP_DB_HOST": "",
            "OIP_CHILD": "1",
        },
        capture_output=True,
        timeout=30,
    )
    assert result.returncode != 0 and b"OIP_TEST_USERNAME_REGISTRATION" in result.stderr
    monkeypatch.setenv("OIP_TEST_USERNAME_REGISTRATION", "yes")
    with pytest.raises(ValueError, match="OIP_TEST_USERNAME_REGISTRATION"):
        validate("api")
