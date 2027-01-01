"""An immutable display number is never a credential or a private lookup key."""

import asyncio
import re
import secrets
import sys

import pytest
import test_account_synthetic as inbox
from oip import admin
from oip import db as storage
from oip.api.handlers import authenticate
from oip.db import IssuedUID, Session, User, uid
from oip.people import add_member
from sqlalchemy import func, select, update
from sqlalchemy.exc import DBAPIError
from test_api import client, register
from test_sessions_synthetic import cli

fake = inbox.fake


async def spare_numbers(count):
    async with Session() as db:
        existing = set(await db.scalars(select(User.public_id)))
    return [i for i in range(28_551_107, 95_000_000, 123_461) if i not in existing][
        :count
    ]


async def test_concurrent_email_signups_retry_colliding_uid(fake, monkeypatch):
    one, two = await spare_numbers(2)
    candidates = iter((one, one, two))
    monkeypatch.setattr(storage, "new_public_id", lambda: next(candidates))
    async with client() as a, client() as b:
        data = [
            await inbox.get_code(browser, fake, f"{uid()}@example.net")
            for browser in (a, b)
        ]

        async def finish(browser, code):
            payload = {
                **code,
                "password": secrets.token_urlsafe(16),
                **inbox.proof("register"),
            }
            reply = await browser.post("/api/auth/register", json=payload)
            assert reply.status_code == 201
            me = (await browser.get("/api/me")).json()
            assert reply.json() == me
            assert me["name"] == "用户" + me["public_id"][-4:]
            assert me["name_en"] == "User " + me["public_id"][-4:]
            assert (
                await browser.post(
                    "/api/auth/register", json={**payload, **inbox.proof("register")}
                )
            ).status_code == 400
            return int(me["public_id"])

        assert set(await asyncio.gather(finish(a, data[0]), finish(b, data[1]))) == {
            one,
            two,
        }
    async with Session() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(User)
                .where(User.public_id.in_((one, two)))
            )
            == 2
        )


async def test_savepoint_never_commits_unfinished_registration():
    login = uid()
    with pytest.raises(RuntimeError, match="incomplete"):
        async with Session.begin() as db:
            await add_member(db, User(username=login, password_hash=""))
            raise RuntimeError("incomplete")
    async with Session() as db:
        assert not await db.scalar(select(User.id).where(User.username == login))


async def test_parallel_non_mail_creations_recover_from_the_same_collision(monkeypatch):
    numbers = await spare_numbers(8)
    choices = iter([numbers[0], numbers[0], *numbers[1:]])
    monkeypatch.setattr(storage, "new_public_id", lambda: next(choices))

    async def insert_member():
        async with Session.begin() as db:
            row = User(username=uid(), password_hash="")
            await add_member(db, row)
            return row.public_id

    assert set(await asyncio.gather(*(insert_member() for _ in numbers))) == set(
        numbers
    )


async def test_non_guests_only_immutable_even_for_bulk_writes(monkeypatch):
    monkeypatch.setenv("OIP_GUEST_ENABLED", "1")
    async with client() as a, client() as g:
        await register(a)
        me = (await a.get("/api/me")).json()
        assert re.fullmatch("[1-9][0-9]{7}", me["public_id"])
        trial = await g.post("/api/auth/guest")
        assert trial.status_code == 201 and "public_id" not in trial.json()
        assert "public_id" not in (await g.get("/api/me")).json()
        replacement = (await spare_numbers(1))[0]
        for target, value in (
            (me["username"], None),
            (me["username"], replacement),
            (trial.json()["username"], replacement),
        ):
            with pytest.raises(DBAPIError):
                async with Session.begin() as db:
                    await db.execute(
                        update(User)
                        .where(User.username == target)
                        .values(public_id=value)
                    )
        for number in (1, 9999999, 100000000, int(me["public_id"])):
            with pytest.raises(DBAPIError):
                async with Session.begin() as db:
                    db.add(User(username=uid(), password_hash="", public_id=number))
        for route, body in (
            ("/api/me/name", {"name": "A", "public_id": str(replacement)}),
            (
                "/api/auth/register",
                {
                    "username": uid(),
                    "password": secrets.token_hex(10),
                    "public_id": str(replacement),
                },
            ),
        ):
            assert (await a.post(route, json=body)).status_code == 400
        assert (await a.get("/api/me")).json() == me


async def test_uid_cannot_authenticate_or_enumerate_accounts(monkeypatch):
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    async with client() as a, client() as stranger:
        credentials = await register(a)
        me = (await a.get("/api/me")).json()
        number = me["public_id"]
        missing = str((await spare_numbers(1))[0])
        assert (await a.get("/api/ai/models")).json()["credits"]["reference"] == number
        for candidate in (number, missing):
            for field in ("username", "email", "uid", "public_id"):
                attempt = await stranger.post(
                    "/api/auth/login",
                    json={field: candidate, "password": credentials["password"]},
                )
                assert (
                    attempt.status_code in (400, 401)
                    and "set-cookie" not in attempt.headers
                )
            assert (
                await stranger.post(
                    "/api/auth/code", json={"purpose": "reset", "uid": candidate}
                )
            ).status_code == 400
            assert (
                await a.get("/api/me/email", params={"uid": candidate})
            ).status_code == 400
            assert (await a.get("/api/users/" + candidate)).status_code == 404
            denied = await a.post(
                "/api/ai/credits", json={"reference": candidate, "delta": 0}
            )
            assert denied.status_code == 403
        assert (await stranger.get("/api/me")).status_code == 401


async def test_duplicate_names_are_resolved_only_on_visible_profiles(monkeypatch):
    monkeypatch.setenv("OIP_GUEST_ENABLED", "1")
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    async with client() as a, client() as b, client() as guest:
        await register(a)
        await register(b)
        names = [
            (await browser.post("/api/me/name", json={"name": "同名"})).json()
            for browser in (a, b)
        ]
        assert names[0]["public_id"] != names[1]["public_id"]
        author = (await authenticate(a.cookies["oip"]))["sub"]
        post = (await a.post("/api/posts", json={"text": "A"})).json()["id"]
        reply = (
            await b.post("/api/posts", json={"text": "B", "parent_id": post})
        ).json()["id"]
        assert (
            await a.post("/api/feedback", json={"kind": "idea", "text": "hello"})
        ).status_code == 201
        for path in (
            "me",
            "alerts",
            "posts",
            "posts/own",
            "posts/" + post,
            "feedback",
            "ai/models",
            "strategies",
            "portfolio",
            "tasks",
            "papers",
        ):
            response = await a.get("/api/" + path)
            assert response.status_code == 200, path
            assert author not in response.text
            if path.startswith(("posts", "feedback")):
                assert (
                    "public_id" not in response.text
                    and names[0]["username"] not in response.text
                )
        for i, key in enumerate((post, reply)):
            url = "/api/posts/" + key + "/author"
            profile = (await b.get(url)).json()
            assert set(profile) == {
                "public_id",
                "admin",
                "name",
                "name_en",
                "default_name",
            }
            assert (
                profile["public_id"] == names[i]["public_id"]
                and profile["name"] == "同名"
            )
            assert (await guest.get(url)).status_code == 401
        await guest.post("/api/auth/guest")
        assert (await guest.get(url)).status_code in (401, 403)
        assert (await a.post(f"/api/posts/{post}/delete")).status_code == 200
        for key in (post, reply):
            assert (await b.get(f"/api/posts/{key}/author")).status_code == 404


async def test_admin_creation_retry_and_uid_role_lookup(monkeypatch):
    async with client() as a:
        await register(a)
        number = (await a.get("/api/me")).json()["public_id"]
        next_uid, unused = await spare_numbers(2)
        candidates = iter((int(number), next_uid))
        monkeypatch.setattr(storage, "new_public_id", lambda: next(candidates))
        login = uid()
        monkeypatch.setattr(sys, "argv", ["oip.admin", "--create", login])
        monkeypatch.setattr(admin, "getpass", lambda prompt: secrets.token_urlsafe(20))
        await admin.main()
        async with Session() as db:
            made = await db.scalar(select(User).filter_by(username=login))
            assert made.is_admin and made.public_id == next_uid
        assert await cli("--uid", number) == 0
        assert (await a.get("/api/me")).status_code == 401
        assert await cli("--uid", number, "--revoke") == 0
        for args in (
            ("--uid", number, "--email", "other@example.test"),
            ("--uid", number, login),
            ("--uid", str(unused)),
            ("--uid", str(unused), "--create"),
            ("--uid", "00000000"),
            ("--uid", number + "z"),
        ):
            assert await cli(*args) != 0
        async with Session() as db:
            record = await db.scalar(select(User).filter_by(public_id=int(number)))
            assert not record.is_admin
            assert not await db.scalar(select(User.id).filter_by(public_id=unused))


async def test_issued_numbers_are_pinned_and_removed_with_owner():
    async with Session.begin() as db:
        user = User(username=uid(), password_hash="")
        await add_member(db, user)
        public_id = user.public_id
        assert (
            await db.scalar(select(IssuedUID.public_id).filter_by(public_id=public_id))
            == public_id
        )
        await db.delete(user)
    async with Session() as db:
        assert not await db.get(IssuedUID, public_id)
