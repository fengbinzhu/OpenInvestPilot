"""Exercise the Google token exchange, account decisions and notices on loopback."""

import asyncio
import secrets
from datetime import date

import pytest
import test_account_synthetic as inbox
import test_social as oauth
from oip import mail
from oip.api import social
from oip.db import Follow, Identity, Paper, Session, User, uid
from sqlalchemy import select
from test_api import client

fake = inbox.fake
world = oauth.world


def google(world, email, *, verified=True, **claims):
    world["who"] = uid()
    world["claims"] = {"email": email, "email_verified": verified, **claims}
    return world["who"]


async def owner(address):
    async with Session() as db:
        return (await db.scalars(select(User).filter_by(email=address))).one()


async def bound(subject, provider="google"):
    async with Session() as db:
        identity = await db.get(Identity, (provider, subject))
        return await db.get(User, identity.user_id) if identity else None


@pytest.mark.parametrize("domain", ["gmail.com", "googlemail.com", "company.test"])
async def test_verified_email_first_keeps_investments_and_password(
    fake, world, domain, caplog
):
    address = f"{uid()}@{domain}"
    async with client() as email, client() as browser:
        credentials = await inbox.signup(email, fake, address)
        initial = await owner(address)
        version = (await email.get("/api/strategies/trend")).json()["version_id"]
        async with Session.begin() as db:
            (await db.get(User, initial.id)).nickname = "River"
            db.add(Follow(user_id=initial.id, strategy_id="trend"))
            paper = Paper(
                owner=initial.id,
                version_id=version,
                start=date(2026, 1, 5),
                initial_cash=100000,
            )
            db.add(paper)
            await db.flush()
            paper_id = paper.id
        extras = {"hd": domain} if domain.endswith(".test") else {}
        subject = google(world, " " + address.upper() + " ", name=address, **extras)
        assert await oauth.visit(browser, world, "google") == "ok"
        me = await browser.get("/api/me")
        assert me.json()["name"] == "River" and address.split("@")[0] not in me.text
        assert (await bound(subject)).id == initial.id == (await owner(address)).id
        assert (await owner(address)).password_hash == initial.password_hash
        async with Session() as db:
            assert await db.get(Follow, (initial.id, "trend"))
            assert (await db.get(Paper, paper_id)).owner == initial.id
        sent = inbox.messages(fake)
        assert len(sent) == 2 and sent[-1]["to"] == address
        assert "新增 Google 登录" in inbox.body(sent[-1])
        await browser.post("/api/auth/logout")
        world["claims"]["email"] = f"{uid()}@gmail.com"
        assert await oauth.visit(browser, world, "google") == "ok"
        assert (await bound(subject)).email == address
        assert len(inbox.messages(fake)) == 2
        await email.post("/api/auth/logout")
        login = await email.post(
            "/api/auth/login", json={**credentials, **inbox.proof("login")}
        )
        assert (
            login.status_code == 200
            and login.json()["username"] == me.json()["username"]
        )
        assert address not in caplog.text.lower() and address not in repr(
            social.Login(subject, address, True)
        )


@pytest.mark.parametrize("language", ["zh", "en"])
async def test_google_first_register_is_indistinguishable_then_password_reset(
    fake, world, language
):
    address = f"{uid()}@gmail.com"
    subject = google(world, address.upper(), name=address)
    async with client() as browser, client() as email:
        assert await oauth.visit(browser, world, "google") == "new"
        initial = await bound(subject)
        assert (
            initial.email == address
            and initial.email_verified
            and not initial.password_hash
        )
        profile = await browser.get("/api/me")
        assert address.split("@")[0] not in profile.text.lower()
        assert profile.json()["public_id"] == str(initial.public_id)
        assert 10_000_000 <= initial.public_id < 100_000_000
        assert initial.id not in profile.text
        assert not inbox.messages(fake)
        unseen = await inbox.send(email, uid() + "@example.test", language=language)
        known = await inbox.send(email, address, language=language)
        assert known.status_code == unseen.status_code == 200
        assert set(known.json()) == set(unseen.json()) == {"request_id"}
        notification = inbox.body(inbox.messages(fake)[-1])
        assert "Google" in notification
        assert ("找回密码" if language == "zh" else "Forgot password") in notification
        await inbox.age()
        reset = await inbox.get_code(email, fake, address, "reset")
        password = secrets.token_hex(12)
        assert (
            await email.post("/api/auth/reset", json={**reset, "password": password})
        ).status_code == 200
        assert (await browser.get("/api/me")).status_code == 401
        assert await oauth.visit(browser, world, "google") == "ok"
        credentials = {
            "email": address.upper(),
            "password": password,
            **inbox.proof("login"),
        }
        login = await email.post("/api/auth/login", json=credentials)
        assert login.status_code == 200
        assert (
            login.json()["username"]
            == (await browser.get("/api/me")).json()["username"]
            == initial.username
        )
        assert (await owner(address)).id == initial.id


@pytest.mark.parametrize(
    ("domain", "verified", "hd"),
    [
        ("gmail.com", False, None),
        ("gmail.com", "true", None),
        ("other.test", True, None),
        ("other.test", True, " "),
        ("other.test", False, "other.test"),
        ("notgmail.com", True, None),
    ],
)
async def test_untrusted_address_is_not_merged_or_saved(
    fake, world, domain, verified, hd
):
    address = f"{uid()}@{domain}"
    subject = google(world, address, verified=verified, hd=hd)
    async with client() as email, client() as browser:
        await inbox.signup(email, fake, address)
        async with Session() as db:
            before = set(await db.scalars(select(User.id)))
        assert await oauth.visit(browser, world, "google") == "email_login"
        assert (await browser.get("/api/me")).status_code == 401
        assert not await bound(subject)
        async with Session() as db:
            assert set(await db.scalars(select(User.id))) == before
        assert (
            await oauth.visit(email, world, "google", path="/api/me/logins/google/link")
            == "linked"
        )
        assert (await bound(subject)).id == (await owner(address)).id
        unknown = google(world, f"{uid()}@{domain}", verified=verified, hd=hd)
        assert await oauth.visit(browser, world, "google") == "verify_email"
        made = await bound(unknown)
        assert not made.email and not made.email_verified


async def test_unverified_local_owner_and_different_google_binding(fake, world):
    address = f"{uid()}@gmail.com"
    async with client() as email, client() as browser:
        await inbox.signup(email, fake, address)
        local = await owner(address)
        async with Session.begin() as db:
            (await db.get(User, local.id)).email_verified = None
        one = google(world, address)
        assert await oauth.visit(browser, world, "google") == "email_login"
        assert not await bound(one)
        assert (
            await oauth.visit(email, world, "google", path="/api/me/logins/google/link")
            == "linked"
        )
        other = google(world, address)
        assert await oauth.visit(browser, world, "google") == "google_conflict"
        assert (
            await oauth.visit(email, world, "google", path="/api/me/logins/google/link")
            == "google_conflict"
        )
        assert not await bound(other) and (await bound(one)).id == local.id
        assert (await browser.get("/api/me")).status_code == 401


@pytest.mark.parametrize("occupied", [True, False])
async def test_legacy_google_backfill_keeps_the_sub_even_on_conflict(
    fake, world, occupied
):
    address = f"{uid()}@gmail.com"
    async with client() as browser, client() as email:
        subject = google(world, address, verified=False)
        assert await oauth.visit(browser, world, "google") == "verify_email"
        initial = await bound(subject)
        await browser.post("/api/auth/logout")
        if occupied:
            await inbox.signup(email, fake, address)
        world["claims"]["email_verified"] = True
        assert await oauth.visit(browser, world, "google") == "ok"
        after = await bound(subject)
        assert after.id == initial.id
        assert after.email == (None if occupied else address)
        assert bool(after.email_verified) is not occupied
        assert ((await owner(address)).id == initial.id) is not occupied


@pytest.mark.parametrize("mode", ["closed", "budget", "smtp_error"])
async def test_existing_admin_can_login_even_without_notification(
    fake, world, monkeypatch, mode, caplog
):
    address = f"{uid()}@gmail.com"
    async with client() as email, client() as browser:
        await inbox.signup(email, fake, address)
        local = await owner(address)
        async with Session.begin() as db:
            (await db.get(User, local.id)).is_admin = True
        if mode == "closed":
            monkeypatch.setenv("OIP_ENV", "production")
            monkeypatch.setenv("OIP_MAIL_HOST", "")
        elif mode == "budget":
            monkeypatch.setenv("OIP_MAIL_DAILY", "1")
        else:

            async def fail(*args):
                raise RuntimeError(address)

            monkeypatch.setattr(mail, "notify", fail)
        subject = google(world, address)
        assert await oauth.visit(browser, world, "google") == "ok"
        linked = await bound(subject)
        assert linked.id == local.id and linked.is_admin
        assert (await browser.get("/api/me")).status_code == 200
        assert len(inbox.messages(fake)) == 1 and address not in caplog.text


@pytest.mark.parametrize("provider", ["microsoft", "github", "apple"])
async def test_other_providers_ignore_email_claims(fake, world, provider):
    address = f"{uid()}@gmail.com"
    google(world, address, hd="gmail.com")
    world["who"] = str(secrets.randbits(62))
    async with client() as email, client() as browser:
        await inbox.signup(email, fake, address)
        assert await oauth.visit(browser, world, provider) == "new"
        account = await bound(world["who"], provider)
        assert account.id != (await owner(address)).id and account.email is None


@pytest.mark.parametrize("race", ["signup", "same_sub", "other_sub", "linked"])
async def test_concurrent_google_and_registration_share_one_account(
    fake, world, monkeypatch, race
):
    """Use independent browser cookies. Only the already-tested token exchange is mocked."""
    address = f"{uid()}@gmail.com"
    subject = google(world, address)
    another = uid() if race == "other_sub" else subject
    gate = asyncio.Barrier(2)

    async def exchange(provider, code, flow):
        await gate.wait()
        return social.Login(code, address, True)

    monkeypatch.setattr(social, "identify", exchange)
    async with client() as a, client() as b:
        if race == "linked":
            await inbox.signup(a, fake, address)
            await a.post("/api/auth/logout")
        if race == "signup":
            data = {
                **await inbox.get_code(b, fake, address),
                **inbox.proof("register"),
                "password": secrets.token_hex(12),
            }

            async def register():
                await gate.wait()
                result = await b.post("/api/auth/register", json=data)
                assert result.status_code in (201, 400)
                return result.status_code

            other = register()
        else:
            other = oauth.visit(b, world, "google", code=another)
        async with Session() as db:
            before = set(await db.scalars(select(User.id)))
        first, second = await asyncio.wait_for(
            asyncio.gather(oauth.visit(a, world, "google", code=subject), other), 12
        )
        if race == "signup":
            assert (first, second) in [("new", 400), ("ok", 201)]
        elif race == "other_sub":
            assert sorted([first, second]) == ["google_conflict", "new"]
        else:
            assert sorted([first, second]) == (
                ["ok", "ok"] if race == "linked" else ["new", "ok"]
            )
        local = await owner(address)
        async with Session() as db:
            assert set(await db.scalars(select(User.id))) == before | {local.id}
            assert (
                await db.scalars(
                    select(Identity.subject).filter_by(
                        provider="google", user_id=local.id
                    )
                )
            ).one() in {subject, another}
        if race == "linked":
            assert len(inbox.messages(fake)) == 2
