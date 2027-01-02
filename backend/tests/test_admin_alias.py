"""The simulation address is a local sign-in alias, never a delivery target."""

import secrets
import sys

import pytest
import test_account_synthetic as inbox
from oip import admin, mail
from oip.api import social
from oip.db import Session, User, uid
from sqlalchemy import select
from test_api import client, register, relogin

fake = inbox.fake


async def test_local_admin_alias_and_password(monkeypatch, capsys):
    async with client() as a, client() as b:
        first = await register(a)
        second = await register(b)
        address = uid() + "@oip.test"
        password = secrets.token_urlsafe(20)
        monkeypatch.setattr(admin, "getpass", lambda prompt: password)

        async def command(*args):
            monkeypatch.setattr(sys, "argv", ["oip.admin", *args])
            await admin.main()

        who = first["username"]
        other = second["username"]
        with pytest.raises(SystemExit):
            await command(who, "--set-email", address)
        with pytest.raises(SystemExit):
            await command(other, "--reset-password")
        await command(who)
        await command(other)
        for bad in (
            "a@openinvestpilot.ai",
            "a@invalid.test",
            "a@sub.oip.test",
            "invalid",
        ):
            with pytest.raises(SystemExit):
                await command(who, "--set-email", bad)
        await command(who, "--set-email", address.upper())
        with pytest.raises(SystemExit):
            await command(other, "--set-email", address)
        await relogin(a, first)
        await relogin(b, {"email": address, "password": first["password"]})
        await command("--email", address, "--reset-password")
        assert (await a.get("/api/me")).status_code == 401
        assert (await b.get("/api/me")).status_code == 401
        assert (await a.post("/api/auth/login", json=first)).status_code == 401
        await relogin(a, {"email": address, "password": password})
        await relogin(b, {"username": who, "password": password})
        async with Session() as db:
            member = await db.scalar(select(User).where(User.email == address))
            assert member.is_admin and member.email_verified
            assert (
                await db.scalar(select(User).where(User.username == other))
            ).is_admin
        await command("--uid", str(member.public_id), "--revoke")
        async with Session() as db:
            assert not (await db.get(User, member.id)).email
        captured = capsys.readouterr()
        assert password not in captured.out + captured.err


async def test_reserved_domains_and_non_disclosing_reset(fake):
    name = uid()
    address = name + "@oip.test"
    async with Session.begin() as db:
        from oip.db import now

        db.add(
            User(
                username=name,
                email=address,
                password_hash="",
                is_admin=True,
                email_verified=now(),
            )
        )
    async with client() as a:
        for host in ("OIP.TEST", "OpenInvestPilot.AI"):
            value = uid() + "@" + host
            assert (await inbox.send(a, value)).status_code == 400
            claims = social.login_claims(
                "google",
                {"sub": uid(), "email": value, "email_verified": True, "hd": host},
            )
            assert not claims.email and not claims.authoritative
        for value in (address, uid() + "@oip.test", uid() + "@example.test"):
            r = await inbox.send(a, value, "reset")
            assert r.status_code == 200 and set(r.json()) == {"request_id"}
        await mail.notify(address, "password", "zh")
        assert (
            await mail.deliver(mail.account_message(address, "test", "en")) == "skipped"
        )
        assert not inbox.messages(fake)
        data = await inbox.get_code(a, fake, uid() + "@example.test")
        data.update(password=secrets.token_urlsafe(15), **inbox.proof("register"))
        assert (await a.post("/api/auth/register", json=data)).status_code == 201
        for host in ("oip.test", "openinvestpilot.ai"):
            assert (await inbox.send(a, name + "@" + host, "bind")).status_code == 400
