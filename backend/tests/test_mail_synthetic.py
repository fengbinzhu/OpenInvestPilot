"""Rebalance mail is opt-in, durable, idempotent per day and independent of the inbox."""

import asyncio
from datetime import date, timedelta
from urllib.parse import urlsplit

import pytest
import test_account_synthetic as inbox
from oip import mail
from oip.alerts import rebalanced
from oip.db import (
    Alert,
    Close,
    Follow,
    MailQuota,
    Paper,
    RebalanceMail,
    Session,
    User,
    Version,
    now,
    uid,
)
from sqlalchemy import delete, select, update
from test_account_synthetic import body, messages
from test_alerts_synthetic import item
from test_api import client

from scripts.account_preview import Loopback

DAY = date(2025, 3, 27)
fake = inbox.fake


@pytest.fixture
async def box(tmp_path, monkeypatch):
    with Loopback(tmp_path / "mail") as local:
        for name, value in local.settings("http://localhost").items():
            monkeypatch.setenv(name, value)
        async with Session.begin() as db:
            await db.execute(delete(RebalanceMail))
            await db.execute(delete(MailQuota))
            user = User(
                username=uid(),
                email=uid() + "@example.test",
                password_hash="",
                alerts=False,
                email_verified=now(),
                mail_language="zh",
                mail_subscription=uid(),
            )
            db.add(user)
        local.owner = user.id
        yield local


async def queue(box):
    row = RebalanceMail(
        owner=box.owner,
        day=DAY,
        items=[{"id": "trend", "name": "<script> & 测试", "buys": 1, "sells": 2}],
    )
    async with Session.begin() as db:
        db.add(row)
    return row.id


async def get(row_id):
    async with Session() as db:
        return await db.get(RebalanceMail, row_id)


async def due():
    async with Session.begin() as db:
        await db.execute(update(RebalanceMail).values(due=now()))


async def test_instrument_labels_in_both_mail_formats(box):
    row_id = await queue(box)
    async with Session.begin() as db:
        saved = await db.get(RebalanceMail, row_id)
        saved.items = [
            dict(
                saved.items[0],
                instruments={"buy": ["测试 <甲>"], "sell": ["sh.123456"]},
            )
        ]
    assert await mail.send_one()
    (delivered,) = messages(box)
    assert "测试 <甲>" in body(delivered) and "sh.123456" in body(delivered)
    html = delivered.get_body(("html",)).get_content()
    assert "测试 &lt;甲&gt;" in html and "sh.123456" in html and "<甲>" not in html


async def test_digests(box):
    def close(day, *items):
        return Close(day=day, signal={"asof": str(day), "items": items})

    async with Session.begin() as db:
        trend, rotation = [
            await db.scalar(select(Version.id).where(Version.strategy_id == project))
            for project in ("trend", "rotation")
        ]
        paper = Paper(owner=box.owner, version_id=trend, start=DAY, initial_cash=10000)
        db.add(paper)
        for project in ("trend", "rotation"):
            db.add(Follow(strategy_id=project, user_id=box.owner))
        await db.flush()
        general = [(None, trend, "public"), (None, rotation, "rotation")]
        own = [(paper.id, trend, "own")]
        test = close(DAY, item("no order", 0.4, 0.4))
        sell = close(DAY, item("private symbol", 0.2, 0))
        buy = close(DAY, item("another symbol", 0, 0.2))
        paper.frozen = True
        await rebalanced(db, DAY, {"own": sell}, own)
        paper.frozen = False
        await rebalanced(db, DAY, {"own": test}, own)
        await rebalanced(db, DAY, {"own": sell}, own, replay=True)
        assert not await db.scalar(select(RebalanceMail.id))
        for _ in range(2):
            await rebalanced(
                db, DAY, {"own": sell, "public": buy, "rotation": buy}, general + own
            )
        assert not await db.scalar(select(Alert.id).where(Alert.owner == box.owner))
        row = (await db.scalars(select(RebalanceMail))).one()
        assert {i["id"]: (i["buys"], i["sells"]) for i in row.items} == {
            "trend": (0, 1),
            "rotation": (1, 0),
        }
        assert all(set(i) == {"id", "name", "buys", "sells"} for i in row.items)
        assert not messages(box)
        user = await db.get(User, box.owner)
        user.email = "updated@example.test"
        user.mail_language = "en"
    assert await mail.send_one()
    assert not await mail.send_one()
    (delivered,) = messages(box)
    text = body(delivered)
    assert delivered["To"] == "updated@example.test"
    assert str(DAY) in text and "Buys: 0 · Sells: 1" in text
    assert "not investment advice" in text
    assert "symbol" not in text and "10000" not in text and "@" not in text
    assert (await get(row.id)).status == "sent"


@pytest.mark.parametrize(
    "change", [{"email": None, "email_verified": None}, {"mail_subscription": None}]
)
async def test_skip_after_removal_or_opt_out(box, change):
    row_id = await queue(box)
    async with Session.begin() as db:
        await db.execute(update(User).where(User.id == box.owner).values(**change))
    await mail.send_one()
    assert (await get(row_id)).status == "skipped"
    assert not messages(box)


async def test_crash_resume_concurrent_workers_and_unsubscribe(box):
    row_id = await queue(box)
    row, user = await mail.claim()
    message_id = mail.digest_message(user, row)["Message-ID"]
    assert not await mail.send_one()
    await due()
    assert sorted(await asyncio.gather(mail.send_one(), mail.send_one())) == [
        False,
        True,
    ]
    (delivered,) = messages(box)
    assert delivered["Message-ID"] == message_id
    assert delivered["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    link = delivered["List-Unsubscribe"].strip("<>")
    assert link in body(delivered)
    assert user.id not in link and "token=s_" in link
    assert "用户" + str(user.public_id)[-4:] in body(delivered)
    user.mail_language = "en"
    english = mail.digest_message(user, row)
    assert "User " + str(user.public_id)[-4:] in body(english)
    raw = next(box.folder.glob("*.eml")).read_bytes()
    assert f"List-Unsubscribe: <{link}>\r\n".encode() in raw
    html = delivered.get_body(("html",)).get_content()
    assert "仅供参考，不构成投资建议" in html and "480px" in html and "<img" not in html
    assert "&lt;script&gt;" in html and "<script>" not in html
    assert (await get(row_id)).attempts == 2
    assert urlsplit(link).path == "/api/mail/unsubscribe"
    form = {"List-Unsubscribe": "One-Click"}
    async with client() as c:
        c.headers.clear()
        previous = link.replace("s_" + user.mail_subscription, user.id)
        assert (await c.get(previous)).status_code == 200
        assert (
            await c.post(
                link.replace("s_" + user.mail_subscription, str(user.public_id)),
                data=form,
            )
        ).status_code == 400
        page = await c.get(link)
        assert "<form" in page.text and 'src="/web/unsubscribe.js"' in page.text
        assert (await c.post(link + "a", data=form)).status_code == 400
        assert (await c.post(link, data={})).status_code == 400
        assert (
            await c.post("/api/me/rebalance-mail", json={"enabled": False})
        ).status_code == 403
        async with Session() as db:
            assert (await db.get(User, box.owner)).mail_subscription
        assert (
            await c.post(link, data=form, headers={"sec-fetch-site": "cross-site"})
        ).status_code == 200
        async with Session.begin() as db:
            account = await db.get(User, box.owner)
            assert (
                not account.mail_subscription and account.email and not account.alerts
            )
            account.mail_subscription = uid()
        assert (await c.post(link, data=form)).status_code == 400


@pytest.mark.parametrize(("status", "attempts"), [(451, 5), (550, 1)])
async def test_delivery_failures(box, status, attempts):
    row_id = await queue(box)
    box.responses.extend([status] * attempts)
    previous = 0
    for i in range(attempts):
        assert await mail.send_one()
        row = await get(row_id)
        assert row.attempts == i + 1
        if i + 1 < attempts:
            delay = (row.due - now()).total_seconds()
            assert delay > previous
            previous = delay
            assert not await mail.send_one()
            await due()
    assert row.due is None and row.status == "failed"
    assert not await mail.send_one() and not messages(box)


async def test_budget_defers_without_using_attempts(box, monkeypatch):
    row_id = await queue(box)
    monkeypatch.setenv("OIP_MAIL_DAILY", "1")
    async with Session.begin() as db:
        assert mail.reserve(await mail.quota(db))
    assert await mail.send_one()
    row = await get(row_id)
    assert row.attempts == 0 and row.due.date() > now().date()
    assert not messages(box)


async def test_mail_cli_requires_recipient_and_obeys_quota(box, monkeypatch):
    import sys

    monkeypatch.setattr(mail, "setup", lambda role: None)
    monkeypatch.setattr(sys, "argv", ["mail", "--test"])
    with pytest.raises(SystemExit):
        await mail.main()
    monkeypatch.setenv("OIP_MAIL_DAILY", "1")
    monkeypatch.setattr(
        sys, "argv", ["mail", "--test", "admin@example.test", "--lang", "en"]
    )
    await mail.main()
    with pytest.raises(SystemExit):
        await mail.main()
    (msg,) = messages(box)
    assert msg["Subject"] == "Test email" and msg["To"] == "admin@example.test"


@pytest.mark.parametrize("mode", ["starttls", "ssl"])
async def test_smtp_verifies_peer_and_uses_timeout(box, monkeypatch, mode):
    import ssl

    observed = []

    class Probe:
        def __init__(self, **options):
            assert 0 < options["timeout"] <= 30
            if mode == "ssl":
                self.check(options["context"])

        def check(self, context):
            assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
            observed.append("verified")

        def starttls(self, context):
            assert mode == "starttls"
            self.check(context)

        def login(self, *args):
            assert observed == ["verified"]
            observed.append("login")

        def send_message(self, msg):
            observed.append("sent")

        def quit(self):
            raise mail.smtplib.SMTPServerDisconnected("after acceptance")

        def close(self):
            observed.append("closed")

    monkeypatch.setenv("OIP_MAIL_SECURITY", mode)
    monkeypatch.setenv("OIP_MAIL_USER", "test")
    monkeypatch.setenv("OIP_MAIL_PASSWORD", uid())
    monkeypatch.setattr(mail.smtplib, "SMTP_SSL" if mode == "ssl" else "SMTP", Probe)
    assert (
        await mail.deliver(mail.account_message("user@example.test", "test", "en"))
        == "sent"
    )
    assert observed == ["verified", "login", "sent", "closed"]


@pytest.mark.parametrize(("daily", "allowed"), [(1, 0), (3, 2), (9, 6), (400, 280)])
async def test_rebalance_share_rounds_down_and_account_can_use_rest(
    box, monkeypatch, daily, allowed
):
    monkeypatch.setenv("OIP_MAIL_DAILY", str(daily))
    async with Session.begin() as db:
        row = await mail.quota(db)
        assert all(mail.reserve(row, rebalance=True) for _ in range(allowed))
        assert not mail.reserve(row, rebalance=True)
        assert row.used == row.rebalance_used == allowed
        assert all(mail.reserve(row) for _ in range(daily - allowed))
        assert not mail.reserve(row)
        assert row.used == daily and row.rebalance_used == allowed
        row.day -= timedelta(days=1)
    async with Session.begin() as db:
        row = await mail.quota(db)
        assert row.used == row.rebalance_used == 0


async def test_concurrent_digest_cap_defers_and_leaves_registration_available(
    fake, monkeypatch
):
    monkeypatch.setenv("OIP_MAIL_DAILY", "10")
    async with Session.begin() as db:
        await db.execute(delete(RebalanceMail))
        account = User(
            username=uid(),
            email=uid() + "@example.test",
            email_verified=now(),
            mail_subscription=uid(),
            password_hash="",
        )
        db.add(account)
        await db.flush()
        for i in range(10):
            db.add(
                RebalanceMail(
                    owner=account.id,
                    day=DAY + timedelta(days=i),
                    items=[{"id": "trend", "name": "Example", "buys": 1, "sells": 1}],
                )
            )
    assert all(await asyncio.gather(*(mail.send_one() for _ in range(10))))
    assert len(messages(fake)) == 7
    async with Session() as db:
        pending = (
            await db.scalars(
                select(RebalanceMail).where(RebalanceMail.status == "pending")
            )
        ).all()
        assert len(pending) == 3
        tomorrow = now().date() + timedelta(days=1)
        assert all(
            r.due.date() == tomorrow and not r.lease and r.attempts == 0
            for r in pending
        )
    async with client() as c:
        await inbox.signup(c, fake, uid() + "@example.test")
    async with Session() as db:
        row = await db.get(MailQuota, 1)
        assert (row.rebalance_used, row.used) == (7, 8)
    future = now() + timedelta(days=1)
    monkeypatch.setattr(mail, "now", lambda: future)
    assert await mail.send_one()
    assert len(messages(fake)) == 9
    async with Session() as db:
        row = await db.get(MailQuota, 1)
        assert (row.rebalance_used, row.used) == (1, 1)


async def test_retry_is_counted_again_but_deferred_retry_costs_nothing(
    box, monkeypatch
):
    monkeypatch.setenv("OIP_MAIL_DAILY", "2")
    key = await queue(box)
    box.responses.append(451)
    assert await mail.send_one()
    await due()
    assert await mail.send_one()
    saved = await get(key)
    assert saved.attempts == 1 and saved.due.date() > now().date()
    async with Session.begin() as db:
        row = await mail.quota(db)
        assert row.used == row.rebalance_used == 1 and mail.reserve(row)
