"""Password sign-in, verified mailboxes and notification preferences."""

import asyncio
import hmac
import logging
import os
import re
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

import httpx
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from connexion import request
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from starlette.background import BackgroundTask
from starlette.responses import HTMLResponse, JSONResponse

from oip import mail
from oip.api.handlers import digest, issue
from oip.config import (
    allow_test_username_registration,
    email_address,
    mail_enabled,
    reserved_email,
    simulated_email,
)
from oip.db import (
    DeviceSession,
    Identity,
    MailCode,
    Session,
    TurnstileToken,
    User,
    now,
    uid,
)
from oip.people import (
    ReservedNickname,
    add_member,
    automatic,
    new_username,
    nickname,
    registration_open,
)

WIDGET = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit"
VERIFY = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
TIMEOUT = 5
hasher = PasswordHasher()
dummy = hasher.hash(secrets.token_hex(32))
OFF = {"detail": "Mail is not enabled"}, 404
INVALID = {"detail": "Invalid or expired code", "field": "code"}, 400
LIMIT = {"detail": "Too many requests", "field": "email"}, 429
BAD_EMAIL = {"detail": "Invalid email", "field": "email"}, 400
BAD_PASSWORD = {"detail": "Incorrect password", "field": "password"}, 400


async def settings():
    site = os.getenv("OIP_TURNSTILE_SITE") or ""
    return {
        "mail": mail_enabled(),
        "registration": registration_open(),
        "site": site,
        "script": WIDGET if site else "",
    }


async def challenge(body, action):
    key = os.getenv("OIP_TURNSTILE_SECRET")
    if not key:
        return
    refused = {"detail": "Verification failed. Try again.", "field": "turnstile"}, 400
    token = body.get("turnstile")
    if not token:
        return refused
    # Redemptions may take time to propagate between Cloudflare locations.
    try:
        async with Session.begin() as db:
            db.add(
                TurnstileToken(
                    digest=digest("turnstile:" + token),
                    expires=now() + timedelta(minutes=6),
                )
            )
    except IntegrityError:
        return refused
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, trust_env=False) as client:
            result = await client.post(VERIFY, data={"secret": key, "response": token})
            result.raise_for_status()
            verified = result.json()
    except (httpx.HTTPError, ValueError):
        return {
            "detail": "Verification unavailable. Try again later.",
            "field": "turnstile",
        }, 503
    host = urlsplit(os.getenv("OIP_PUBLIC_URL") or str(request.url)).hostname
    if not (
        isinstance(verified, dict)
        and verified.get("success") is True
        and verified.get("action") == action
        and host
        and verified.get("hostname") == host
    ):
        return refused


async def matches(stored, password):
    try:
        await asyncio.to_thread(hasher.verify, stored or dummy, password)
    except VerifyMismatchError:
        return False
    return bool(stored)


async def login(body, **kwargs):
    if error := await challenge(body, "login"):
        return error
    name = (body.get("email") or body.get("username", "")).strip().lower()
    by = User.email if "@" in name else User.username
    async with Session() as db:
        account = await db.scalar(select(User).where(by == name))
    if await matches(account.password_hash if account else "", body["password"]):
        # A reset while Argon2 ran must not leave behind a fresh session.
        async with Session.begin() as db:
            result = await db.execute(
                update(User)
                .where(
                    User.id == account.id,
                    User.password_hash == account.password_hash,
                    by == name,
                )
                .values(username=User.username)
            )
            if result.rowcount:
                # Use the role under the lock, not the one read before hashing.
                return await issue(db, await db.get(User, account.id), 200)
    return {"detail": "Incorrect email or password", "field": "password"}, 401


def code_digest(row, code):
    return digest(f"code:{row.id}:{row.purpose}:{row.user_id}:{row.email}:{code}")


async def request_code(body, **kwargs):
    return await send_code(body)


async def bind_code(body, user, **kwargs):
    return await send_code(body, user)


async def send_code(body, user=None):
    if not mail_enabled():
        return OFF
    purpose = "bind" if user else body["purpose"]
    if error := await challenge(body, "send_code"):
        return error
    try:
        email = email_address(body["email"])
    except ValueError:
        return BAD_EMAIL
    if purpose != "reset" and reserved_email(email):
        return BAD_EMAIL
    source = digest("source:" + (request.scope.get("client") or ("local",))[0])
    code = f"{secrets.randbelow(1000000):06d}"
    async with Session.begin() as db:
        budget = await mail.quota(db)
        await mail.cleanup(db)
        stamp = now()
        count, latest = (
            await db.execute(
                select(func.count(), func.max(MailCode.created)).where(
                    MailCode.email == email
                )
            )
        ).one()
        sent = await db.scalar(select(func.count()).where(MailCode.source == source))
        # Charge the same allowance even when no mail is due. Otherwise the limits
        # themselves disclose which accounts exist.
        if (
            count >= 5
            or (latest and latest > stamp - timedelta(seconds=60))
            or sent >= 20
            or not mail.reserve(budget)
        ):
            return LIMIT
        previous = MailCode.email == email
        if user:
            previous = or_(previous, MailCode.user_id == user)
        await db.execute(
            update(MailCode)
            .where(MailCode.purpose == purpose, previous)
            .values(expires=stamp)
        )
        owner, google = (
            await db.execute(
                select(User.id, Identity.user_id)
                .outerjoin(
                    Identity,
                    (Identity.user_id == User.id) & (Identity.provider == "google"),
                )
                .where(User.email == email)
            )
        ).one_or_none() or (None, None)
        row = MailCode(
            id=uid(),
            purpose=purpose,
            email=email,
            user_id=user or owner,
            created=stamp,
            expires=stamp + timedelta(minutes=10),
            source=source,
        )
        kind = purpose
        if purpose == "reset" and (not owner or simulated_email(email)):
            kind = None
        elif purpose != "reset" and owner:
            kind = "exists_google" if google and purpose == "register" else "exists"
        row.digest = code_digest(row, code) if kind == purpose else ""
        db.add(row)
    task = None
    if kind:
        task = BackgroundTask(
            mail.notify,
            email,
            kind,
            body.get("language", "zh"),
            code if kind == purpose else None,
        )
    return JSONResponse({"request_id": row.id}, background=task)


async def consume(db, body, purpose, user=None):
    """The quota row is already locked. Rollback also undoes consumption on conflicts."""
    try:
        email = email_address(body.get("email", ""))
    except ValueError:
        return
    if simulated_email(email) or (purpose != "reset" and reserved_email(email)):
        return
    row = await db.get(MailCode, body.get("request_id") or "")
    if (
        not row
        or row.purpose != purpose
        or row.email != email
        or (user and row.user_id != user)
        or not row.digest
        or row.expires <= now()
        or row.errors >= 5
    ):
        return
    if not hmac.compare_digest(row.digest, code_digest(row, body.get("code", ""))):
        row.errors += 1
        return
    row.expires = now()
    return row


async def register(body, **kwargs):
    email_signup = registration_open()
    if not email_signup and not allow_test_username_registration():
        return {"detail": "Registration unavailable"}, 403
    if error := await challenge(body, "register"):
        return error
    if not email_signup and not body.get("username"):
        return {"detail": "Username required", "field": "username"}, 400
    try:
        name = nickname(body.get("nickname", ""), body.get("email"))
    except ReservedNickname:
        return {
            "code": "reserved_nickname",
            "field": "nickname",
            "detail": "Reserved nickname",
        }, 400
    except ValueError:
        return {"detail": "Invalid nickname", "field": "nickname"}, 400
    hashed = await asyncio.to_thread(hasher.hash, body["password"])
    account = User(
        username=new_username() if email_signup else body["username"].lower(),
        nickname=name,
        password_hash=hashed,
    )
    try:
        async with Session.begin() as db:
            if email_signup:
                await mail.quota(db)
                if not (row := await consume(db, body, "register")):
                    return INVALID
                if await db.scalar(select(User.id).where(User.email == row.email)):
                    return INVALID
                account.email, account.email_verified = row.email, now()
            await add_member(db, account)
            return await issue(db, account, 201)
    except IntegrityError:
        if email_signup:
            return INVALID
        return {"detail": "Username already taken", "field": "username"}, 409


async def invalidate(db, account):
    await db.execute(
        update(MailCode)
        .where(or_(MailCode.user_id == account.id, MailCode.email == account.email))
        .values(expires=now())
    )


def updated(budget, body, email, kind):
    task = None
    if email:
        if mail.reserve(budget):
            task = BackgroundTask(mail.notify, email, kind, body.get("language", "zh"))
        else:
            logging.getLogger(__name__).warning("Account notice skipped at daily limit")
    return JSONResponse({"ok": True}, background=task)


async def reset(body, **kwargs):
    if not mail_enabled():
        return OFF
    hashed = await asyncio.to_thread(hasher.hash, body["password"])
    async with Session.begin() as db:
        budget = await mail.quota(db)
        if not (row := await consume(db, body, "reset")):
            return INVALID
        account = await db.get(User, row.user_id, with_for_update=True)
        if not account or not account.email_verified or account.email != row.email:
            return INVALID
        account.password_hash = hashed
        await db.execute(
            delete(DeviceSession).where(DeviceSession.user_id == account.id)
        )
        await invalidate(db, account)
        response = updated(budget, body, row.email, "password")
        response.delete_cookie("oip")
        return response


async def mailbox(user):
    if not mail_enabled():
        return OFF
    async with Session() as db:
        account = await db.get(User, user)
        return {
            "email": account.email,
            "password": bool(account.password_hash),
            "enabled": bool(account.mail_subscription),
        }


async def change_email(user, body, token_info, *, remove=False):
    if not mail_enabled():
        return OFF
    async with Session() as db:
        before = await db.get(User, user)
    if (
        before.email
        and before.password_hash
        and not await matches(before.password_hash, body.get("password", ""))
    ):
        return BAD_PASSWORD
    async with Session.begin() as db:
        budget = await mail.quota(db)
        account = await db.get(User, user, with_for_update=True)
        if (
            account.email != before.email
            or account.password_hash != before.password_hash
            or not await db.get(DeviceSession, token_info["session"])
        ):
            return {"detail": "Sign in again"}, 401
        old = account.email
        if remove:
            if not old:
                return BAD_EMAIL
            if automatic(account.username) and not await db.scalar(
                select(Identity.user_id).where(Identity.user_id == user)
            ):
                return {"detail": "This is the only way to sign in"}, 409
            await invalidate(db, account)
            account.email = account.email_verified = None
            account.mail_subscription = account.mail_language = None
        else:
            if not (row := await consume(db, body, "bind", user)):
                return INVALID
            if await db.scalar(select(User.id).where(User.email == row.email)):
                return INVALID
            await invalidate(db, account)
            account.email, account.email_verified = row.email, now()
            if account.mail_subscription:
                account.mail_subscription = uid()
        return updated(budget, body, old, "removed" if remove else "changed")


async def bind(user, body, token_info, **kwargs):
    return await change_email(user, body, token_info)


async def remove(user, body, token_info, **kwargs):
    return await change_email(user, body, token_info, remove=True)


async def subscribe(user, body, **kwargs):
    if not mail_enabled():
        return OFF
    async with Session.begin() as db:
        await mail.quota(db)
        account = await db.get(User, user)
        if body["enabled"]:
            if not (account.email and account.email_verified):
                return {"detail": "Verify your email first"}, 409
            account.mail_subscription = account.mail_subscription or uid()
            account.mail_language = body.get("language", "zh")
        else:
            account.mail_subscription = account.mail_language = None
        return {"enabled": bool(account.mail_subscription)}


async def unsubscribe(request):
    """A signed link grants only the right to end this one subscription."""
    headers = {
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": "default-src 'none'; style-src 'self'; font-src 'self'; script-src 'self'; form-action 'self'; frame-ancestors 'none'",
    }
    invalid = HTMLResponse(
        "链接无效或已退订 · Invalid link or already unsubscribed", 400, headers=headers
    )
    token = request.query_params.get("token", "")
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}\.[0-9a-f]{64}", token):
        return invalid
    owner, signed = token.split(".")
    confirm = request.method == "POST"
    if confirm:
        form = await request.form(max_files=0, max_fields=2)
        if form.get("List-Unsubscribe") != "One-Click":
            return invalid
    async with Session.begin() as db:
        if confirm:
            await mail.quota(db)
        # New signed links use an independent subscription handle. Honor
        # previously issued links, but never authorize an unsubscribe by UID.
        if owner.startswith("s_"):
            account = await db.scalar(
                select(User).where(User.mail_subscription == owner[2:])
            )
        else:
            account = await db.get(User, owner)
        if not (
            account
            and account.mail_subscription
            and hmac.compare_digest(signed, mail.signature(account))
        ):
            return invalid
        en = account.mail_language == "en"
        if confirm:
            account.mail_subscription = account.mail_language = None
            content = (
                "Unsubscribed from rebalancing emails." if en else "已退订换仓邮件。"
            )
        else:
            label = "Unsubscribe from rebalancing emails" if en else "确认退订换仓邮件"
            content = (
                '<form method="post"><button class="dark" name="List-Unsubscribe" '
                f'value="One-Click">{label}</button></form>'
            )
    return HTMLResponse(
        f'<!doctype html><html lang="{"en" if en else "zh-CN"}"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<script src="/web/unsubscribe.js"></script>'
        '<link rel="stylesheet" href="/web/fonts/fonts.css">'
        '<link rel="stylesheet" href="/web/style.css"><title>OpenInvestPilot</title>'
        '<main class="unsubscribe panel"><h2>OpenInvestPilot</h2>'
        + content
        + "</main></html>",
        headers=headers,
    )
