"""Account mail and the durable digest sender. No network I/O in the daily run."""

import argparse
import asyncio
import hmac
import logging
import os
import smtplib
import ssl
from contextlib import closing, suppress
from datetime import datetime, timedelta
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from html import escape
from urllib.parse import urlsplit

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError

from oip import shutdown
from oip.config import email_address, mail_enabled, secret, simulated_email
from oip.db import (
    MailCode,
    MailQuota,
    RebalanceMail,
    Session,
    TurnstileToken,
    User,
    engine,
    now,
    uid,
)
from oip.people import display_identity
from oip.runtime import beat, setup

log = logging.getLogger(__name__)
TIMEOUT = 10
LEASE = timedelta(minutes=3)
RETRIES = (60, 300, 1800, 7200)


async def quota(db):
    """Take the shared lock before reading counters, including on SQLite."""
    today = now().date()
    values = {"id": 1, "day": today, "used": 0}
    if db.bind.dialect.name == "mysql":
        stmt = mysql_insert(MailQuota).values(**values).on_duplicate_key_update(id=1)
    else:
        stmt = sqlite_insert(MailQuota).values(**values).on_conflict_do_nothing()
    await db.execute(stmt)
    row = await db.get(MailQuota, 1)
    if row.day != today:
        row.day, row.used, row.rebalance_used = today, 0, 0
    return row


def reserve(row, *, rebalance=False):
    """The same locked counter covers every delivery, including retries."""
    total = int(os.getenv("OIP_MAIL_DAILY", "400"))
    if row.used >= total:
        return False
    if rebalance:
        if row.rebalance_used >= total * 7 // 10:
            return False
        row.rebalance_used += 1
    row.used += 1
    return True


async def cleanup(db):
    # Keep spent codes only through the rolling rate-limit window.
    await db.execute(
        delete(MailCode).where(MailCode.created <= now() - timedelta(hours=1))
    )
    await db.execute(delete(TurnstileToken).where(TurnstileToken.expires <= now()))


def message(to, subject, text, html, language, message_id=None):
    sender = email_address(os.environ["OIP_MAIL_FROM"])
    msg = EmailMessage()
    msg["From"] = f"OpenInvestPilot <{sender}>"
    msg["To"] = email_address(to)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False, usegmt=True)
    msg["Message-ID"] = message_id or make_msgid(domain=sender.split("@")[1])
    msg.set_content(text)
    msg.add_alternative(
        f'<!doctype html><html lang="{language}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light dark"></head><body>'
        '<main style="box-sizing:border-box;max-width:480px;margin:24px auto;padding:0 16px;'
        'font:16px/1.6 system-ui,sans-serif;overflow-wrap:anywhere">'
        f"<strong>OpenInvestPilot</strong><h2>{escape(subject)}</h2>{html}"
        "</main></body></html>",
        subtype="html",
    )
    return msg


def account_message(to, kind, language, code=None):
    en = language == "en"
    titles = {
        "register": ("Verify your email to register", "注册验证码"),
        "reset": ("Reset your password", "重置密码验证码"),
        "bind": ("Verify your new email", "绑定邮箱验证码"),
        "exists": ("You already have an account", "你已经有账号"),
        "google_linked": ("Google sign-in added", "已新增 Google 登录方式"),
        "password": ("Password changed", "密码已修改"),
        "changed": ("Email changed", "邮箱已更换"),
        "removed": ("Email removed", "邮箱已移除"),
        "test": ("Test email", "测试邮件"),
    }
    title = titles["exists" if kind == "exists_google" else kind][0 if en else 1]
    if code:
        note = (
            "This code expires in 10 minutes. Do not share it. If you didn't request it, ignore this email."
            if en
            else "验证码 10 分钟内有效，请勿告诉他人。如非本人操作，请忽略这封邮件。"
        )
        text = f"{title}\n\n{code}\n\n{note}"
        html = f'<p style="font-size:32px;letter-spacing:4px"><b>{code}</b></p><p>{note}</p>'
    else:
        if kind == "google_linked":
            note = (
                "Google sign-in was added to your OpenInvestPilot account. If you did not do this, contact the site administrator immediately."
                if en
                else "你的 OpenInvestPilot 账号已新增 Google 登录方式。如非本人操作，请立即联系网站管理员。"
            )
        elif kind == "exists_google":
            note = (
                "Sign in with Google, or use Forgot password to set a password. If this wasn't you, ignore this email."
                if en
                else "你可以使用 Google 登录，或通过找回密码设置密码。如非本人操作，请忽略这封邮件。"
            )
        elif kind == "exists":
            note = (
                "Sign in or reset your password. If this wasn't you, ignore this email."
                if en
                else "可直接登录或找回密码。如非本人操作，请忽略这封邮件。"
            )
        elif kind == "test":
            note = "Mail delivery is working." if en else "邮件已送达。"
        else:
            note = (
                "If you didn't make this change, contact the site administrator immediately."
                if en
                else "如非本人操作，请立即联系网站管理员。"
            )
        text, html = f"{title}\n\n{note}", f"<p>{note}</p>"
    return message(to, title, text, html, language)


def signature(account):
    data = f"unsubscribe:{account.id}:{account.mail_subscription}"
    return hmac.digest(secret(), data.encode(), "sha256").hex()


def digest_message(account, row):
    en = account.mail_language == "en"
    site = os.environ["OIP_PUBLIC_URL"].rstrip("/")
    token = f"s_{account.mail_subscription}.{signature(account)}"
    link = f"{site}/api/mail/unsubscribe?token={token}"
    subject = ("Rebalancing" if en else "换仓提醒") + f" · {row.day}"
    disclaimer = (
        "For information only. This is not investment advice."
        if en
        else "仅供参考，不构成投资建议。"
    )
    view, stop = ("View", "Unsubscribe") if en else ("查看", "退订换仓邮件")
    name = display_identity(account)["name_en" if en else "name"]
    greeting = f"Hello {name}," if en else f"{name}，你好！"
    text, html = [greeting, subject], [f"<p>{escape(greeting)}</p>"]
    for item in row.items:
        name = item["name"]
        buys, sells = item["buys"], item["sells"]
        counts = (
            f"Buys: {buys} · Sells: {sells}" if en else f"买入 {buys} · 卖出 {sells}"
        )
        labels = item.get("instruments") or {}
        for side, label in (
            ("buy", "Buy" if en else "买入"),
            ("sell", "Sell" if en else "卖出"),
        ):
            if names := labels.get(side):
                counts += f" · {label} " + (", " if en else "、").join(names)
        url = f"{site}/#A-Shares/{item['id']}"
        text.append(f"{name}\n{counts}\n{view} {url}")
        html.append(
            f'<p><b>{escape(name)}</b><br>{escape(counts)} · <a href="{escape(url)}">{view}</a></p>'
        )
    text.extend([disclaimer, f"{stop} {link}"])
    html.append(f'<p>{disclaimer}</p><a href="{escape(link)}">{stop}</a>')
    message_id = f"<rebalance.{row.id}@{urlsplit(site).hostname}>"
    msg = message(
        account.email,
        subject,
        "\n\n".join(text),
        "".join(html),
        account.mail_language,
        message_id,
    )
    # Keep the one-click URL literal, without encoded-word folds at 78 columns.
    msg.policy = msg.policy.clone(max_line_length=998)
    msg["List-Unsubscribe"] = f"<{link}>"
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    return msg


def undeliverable(msg):
    return any(
        simulated_email(address.addr_spec)
        for key in ("To", "Cc", "Bcc")
        for header in msg.get_all(key, [])
        for address in header.addresses
    )


def smtp(msg):
    if undeliverable(msg):
        raise ValueError("Reserved mailbox")
    mode = os.getenv("OIP_MAIL_SECURITY", "starttls")
    options = {
        "host": os.environ["OIP_MAIL_HOST"],
        "port": int(os.getenv("OIP_MAIL_PORT", "587")),
        "timeout": TIMEOUT,
        "local_hostname": urlsplit(os.environ["OIP_PUBLIC_URL"]).hostname,
    }
    if mode == "ssl":
        client = smtplib.SMTP_SSL(**options, context=ssl.create_default_context())
    else:
        client = smtplib.SMTP(**options)
    with closing(client):
        if mode == "starttls":
            client.starttls(context=ssl.create_default_context())
        if user := os.getenv("OIP_MAIL_USER"):
            client.login(user, os.environ["OIP_MAIL_PASSWORD"])
        client.send_message(msg)
        # DATA was accepted. A broken connection on QUIT must not cause a resend.
        with suppress(OSError):
            client.quit()


async def deliver(msg):
    """Never log SMTP replies, addresses, credentials or message bodies."""
    try:
        if undeliverable(msg):
            return "skipped"
        await asyncio.to_thread(smtp, msg)
        return "sent"
    except smtplib.SMTPRecipientsRefused as exc:
        code = next(iter(exc.recipients.values()))[0]
    except smtplib.SMTPResponseException as exc:
        code = exc.smtp_code
    except (smtplib.SMTPNotSupportedError, ssl.SSLCertVerificationError, ValueError):
        return "failed"
    except OSError:
        return "retry"
    return "retry" if 400 <= code < 500 else "failed"


async def notify(to, kind, language, code=None):
    """Run after the HTTP response. The caller reserved one delivery before commit."""
    try:
        if simulated_email(to):
            return
        status = await deliver(account_message(to, kind, language, code))
        if status != "sent":
            log.warning("Account mail delivery failed (%s)", status)
    except (ValueError, OSError, KeyError):
        log.error("Account mail delivery failed")


async def claim():
    """Keep the lease and budget atomic. Do not hold a connection during SMTP."""
    async with Session.begin() as db:
        budget = await quota(db)
        row = await db.scalar(
            select(RebalanceMail)
            .where(RebalanceMail.due <= now())
            .order_by(RebalanceMail.due, RebalanceMail.id)
            .limit(1)
            .with_for_update()
        )
        if not row or shutdown.requested():
            return None
        account = await db.get(User, row.owner)
        if simulated_email(account.email) or not (
            account.email and account.email_verified and account.mail_subscription
        ):
            row.due, row.lease, row.status = None, None, "skipped"
        elif row.attempts > len(RETRIES):
            row.due, row.lease, row.status = None, None, "failed"
        elif not reserve(budget, rebalance=True):
            row.due = datetime.combine(
                budget.day + timedelta(days=1), datetime.min.time()
            )
            row.lease = None
        else:
            row.attempts += 1
            row.lease, row.due = uid(), now() + LEASE
            return row, account
        return False


async def send_one():
    found = await claim()
    if not found:
        return found is not None
    row, account = found
    owned = update(RebalanceMail).where(
        RebalanceMail.id == row.id, RebalanceMail.lease == row.lease
    )
    try:
        task = asyncio.create_task(deliver(digest_message(account, row)))
        while not (await asyncio.wait([task], timeout=30))[0]:
            try:
                beat("mail")
                async with Session.begin() as db:
                    await db.execute(owned.values(due=now() + LEASE))
            except (OSError, SQLAlchemyError):
                # The SMTP thread is still running. Never schedule a second attempt here.
                log.warning("Mail lease renewal failed")
        status = task.result()
    except (ValueError, OSError, KeyError):
        log.error("Digest delivery interrupted")
        status = "retry"
    due = None
    if status == "retry":
        if row.attempts <= len(RETRIES):
            due = now() + timedelta(seconds=RETRIES[row.attempts - 1])
        else:
            status = "failed"
    async with Session.begin() as db:
        await db.execute(owned.values(status=status, due=due, lease=None))
    if status != "sent":
        log.warning("Digest delivery %s", status, extra={"job": row.id})
    return True


async def watch():
    next_cleanup = now()
    while not shutdown.requested():
        beat("mail")
        try:
            if now() >= next_cleanup:
                async with Session.begin() as db:
                    await cleanup(db)
                next_cleanup = now() + timedelta(minutes=10)
            if not shutdown.requested() and mail_enabled() and await send_one():
                continue
        except (SQLAlchemyError, OSError):
            log.error("Mail queue unavailable, will retry")
        await shutdown.pause(5)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--test", metavar="RECIPIENT", type=email_address)
    parser.add_argument("--lang", choices=("zh", "en"), default="zh")
    args = parser.parse_args()
    setup("mail")
    try:
        if args.test:
            if not mail_enabled():
                parser.error("Mail is not configured")
            async with Session.begin() as db:
                if not reserve(await quota(db)):
                    parser.error("Mail limit reached")
            if await deliver(account_message(args.test, "test", args.lang)) != "sent":
                parser.error("Test mail failed")
            print("SMTP accepted test mail")
        else:
            await watch()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    shutdown.run(main(), grace=7)
