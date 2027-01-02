"""OpenRouter PKCE is a model connection, never an account sign-in."""

import base64
import hashlib
import hmac
import os
import re
import secrets
from datetime import timedelta
from urllib.parse import urlencode, urlsplit

from sqlalchemy import delete, select
from starlette.responses import JSONResponse, RedirectResponse

from oip.db import DeviceSession, ModelAuthorization, Session, User, now

from . import accounts, credits, transport
from .settings import Denied, vault_key

CALLBACK = "/api/ai/openrouter/callback"
COOKIE = "oip_model_flow"
TTL = 300
SERVICE = "openrouter"


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def origin(request):
    address = (os.environ.get("OIP_PUBLIC_URL") or "").rstrip("/")
    parsed = urlsplit(address)
    loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if (
        not parsed.netloc
        or parsed.path
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
        or parsed.netloc.lower() != request.headers.get("host", "").lower()
        or parsed.scheme != "https"
        and not (
            parsed.scheme == "http"
            and loopback
            and os.getenv("OIP_ENV") != "production"
        )
    ):
        return None
    return address


async def start(request, identity, previous):
    site = origin(request)
    if not site or not vault_key():
        raise Denied("oauth_unavailable", 409)
    state = secrets.token_urlsafe(32)
    browser = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    owner = identity["sub"]
    async with Session.begin() as db:
        await credits.lock(db, owner)
        existing = await accounts.connection_for(db, owner, SERVICE)
        if previous != (existing.id if existing else None):
            raise Denied("changed", 409)
        await db.execute(
            delete(ModelAuthorization).where(
                (ModelAuthorization.owner == owner)
                | (ModelAuthorization.expires <= now())
            )
        )
        db.add(
            ModelAuthorization(
                owner=owner,
                state_hash=digest(state),
                browser_hash=digest(browser),
                session_hash=identity["session"],
                previous=previous,
                expires=now() + timedelta(seconds=TTL),
                verifier=accounts.seal(
                    verifier, "pkce", owner, SERVICE, digest(state), identity["session"]
                ),
            )
        )
    query = urlencode(
        {
            "callback_url": site + CALLBACK,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    response = JSONResponse({"url": "https://openrouter.ai/auth?" + query})
    # The login cookie stays Strict. This short-lived Lax cookie is only
    # sent to the GET callback and cannot authenticate any site request.
    response.set_cookie(
        COOKIE,
        browser,
        path=CALLBACK,
        max_age=TTL,
        httponly=True,
        samesite="lax",
        secure=site.startswith("https://"),
    )
    return response


async def take(request):
    from oip.api.handlers import digest as session_digest

    query = request.query_params
    browser = request.cookies.get(COOKIE, "")
    state = query.get("state", "")
    if (
        not origin(request)
        or not vault_key()
        or not browser
        or len(query.getlist("state")) != 1
        or not re.fullmatch(r"[A-Za-z0-9_-]{43}", state)
    ):
        raise Denied("expired")
    async with Session.begin() as db:
        flow = await db.scalar(
            select(ModelAuthorization)
            .join(
                DeviceSession,
                (DeviceSession.token_hash == ModelAuthorization.session_hash)
                & (DeviceSession.user_id == ModelAuthorization.owner),
            )
            .join(User, User.id == DeviceSession.user_id)
            .where(
                DeviceSession.admin_at_login == User.is_admin,
                ModelAuthorization.state_hash == digest(state),
                ModelAuthorization.browser_hash == digest(browser),
                ModelAuthorization.expires > now(),
                DeviceSession.expires > now(),
            )
        )
        token = request.cookies.get("oip")
        if not flow or (
            token and not hmac.compare_digest(session_digest(token), flow.session_hash)
        ):
            raise Denied("expired")
        row = await db.execute(
            delete(ModelAuthorization)
            .where(
                ModelAuthorization.owner == flow.owner,
                ModelAuthorization.state_hash == flow.state_hash,
                ModelAuthorization.expires > now(),
            )
            .execution_options(synchronize_session=False)
        )
        if row.rowcount != 1:
            raise Denied("expired")
    # Commit consumption before talking to the provider, including failures.
    code = query.get("code", "")
    if len(query.getlist("code")) != 1 or not re.fullmatch(
        r"[A-Za-z0-9._~-]{1,2048}", code
    ):
        raise Denied("cancelled")
    verifier = accounts.unlock(
        flow.verifier, "pkce", flow.owner, SERVICE, flow.state_hash, flow.session_hash
    )
    key = await transport.exchange(code, verifier)
    await accounts.store(flow.owner, SERVICE, key, previous=flow.previous, oauth=True)


async def callback(request):
    try:
        await take(request)
        status = "connected"
    except Denied as error:
        status = error.reason if error.reason in {"expired", "cancelled"} else "failed"
    except Exception:  # noqa: BLE001 - provider error details stay private
        # Even exotic provider errors must not expose codes or request content.
        status = "failed"
    response = RedirectResponse(
        "/?model_connect=" + status,
        303,
        headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"},
    )
    response.delete_cookie(COOKIE, path=CALLBACK)
    return response
