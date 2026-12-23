"""Sign in with Google, Microsoft, GitHub or Apple.

The authorization code flow with a server-side exchange. Only the account number at the
provider is stored, never tokens, e-mail addresses or real names.
"""

import base64
import hmac
import json
import logging
import os
import secrets
import time
from hashlib import sha256
from urllib.parse import urlencode, urlsplit

import httpx
from connexion import request as current
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from starlette.responses import JSONResponse, RedirectResponse

from oip.api.handlers import grant, missing
from oip.config import secret
from oip.db import DeviceSession, Identity, Session, User, now

log = logging.getLogger(__name__)
FLOW = "oip_flow"
MINUTES = 10
MICROSOFT = "https://login.microsoftonline.com"
PROVIDERS = {
    "google": {
        "authorize": "https://accounts.google.com/o/oauth2/v2/auth",
        "token": "https://oauth2.googleapis.com/token",
        "issuer": "https://accounts.google.com",
        "scope": "openid",
        "pkce": True,
    },
    "microsoft": {
        "authorize": MICROSOFT + "/common/oauth2/v2.0/authorize",
        "token": MICROSOFT + "/common/oauth2/v2.0/token",
        "issuer": MICROSOFT + "/{tid}/v2.0",
        "scope": "openid",
        "pkce": True,
    },
    "github": {
        "authorize": "https://github.com/login/oauth/authorize",
        "token": "https://github.com/login/oauth/access_token",
        "user": "https://api.github.com/user",
        "pkce": True,
    },
    "apple": {
        "authorize": "https://appleid.apple.com/auth/authorize",
        "token": "https://appleid.apple.com/auth/token",
        "issuer": "https://appleid.apple.com",
    },
}
APPLE = ("OIP_APPLE_ID", "OIP_APPLE_TEAM", "OIP_APPLE_KEY_ID", "OIP_APPLE_KEY")


class Refused(Exception):
    """The provider did not confirm who this is."""


def names(provider):
    if provider == "apple":
        return APPLE
    return tuple(f"OIP_{provider.upper()}_{x}" for x in ("ID", "SECRET"))


def configured(provider):
    return all(os.getenv(k) for k in names(provider))


def validate():
    """Refuse to start with half a configuration."""
    for provider in PROVIDERS:
        given = [bool(os.getenv(k)) for k in names(provider)]
        if any(given) and not all(given):
            raise ValueError(f"Set {', '.join(names(provider))} together")
    if any(map(configured, PROVIDERS)):
        site = urlsplit(os.getenv("OIP_PUBLIC_URL") or "")
        host = site.hostname or ""
        local = host in ("localhost", "127.0.0.1") or host.endswith(".localhost")
        if (
            not site.netloc
            or site.path.strip("/")
            or not (site.scheme == "https" or site.scheme == "http" and local)
        ):
            raise ValueError("Sign-in providers need OIP_PUBLIC_URL, such as https://…")
    if configured("apple"):
        try:
            apple_secret()
        except (TypeError, ValueError, AttributeError):
            raise ValueError("Invalid OIP_APPLE_KEY") from None


def pack(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unpack(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def signature(text):
    return pack(hmac.digest(secret(), b"flow." + text.encode(), "sha256"))


def seal(flow):
    text = pack(json.dumps(flow).encode())
    return text + "." + signature(text)


def unseal(value):
    text, _, sign = (value or "").rpartition(".")
    if not text or not hmac.compare_digest(sign, signature(text)):
        return None
    flow = json.loads(unpack(text))
    return flow if flow["until"] > time.time() else None


def apple_secret():
    """Apple takes a short-lived token signed with the developer key, not a password."""
    key = serialization.load_pem_private_key(
        os.environ["OIP_APPLE_KEY"].replace("\\n", "\n").encode(), None
    )
    issued = int(time.time())
    head = {"alg": "ES256", "kid": os.environ["OIP_APPLE_KEY_ID"]}
    body = {
        "iss": os.environ["OIP_APPLE_TEAM"],
        "iat": issued,
        "exp": issued + 300,
        "aud": PROVIDERS["apple"]["issuer"],
        "sub": os.environ["OIP_APPLE_ID"],
    }
    text = ".".join(pack(json.dumps(x).encode()) for x in (head, body))
    r, s = decode_dss_signature(key.sign(text.encode(), ec.ECDSA(hashes.SHA256())))
    return text + "." + pack(r.to_bytes(32, "big") + s.to_bytes(32, "big"))


def site():
    return os.environ["OIP_PUBLIC_URL"].rstrip("/")


def callback_url(provider):
    return f"{site()}/api/auth/{provider}/callback"


def begin(provider, session=None):
    """The address to continue at, and a cookie that ties the answer to this browser."""
    if not configured(provider):
        return {"detail": "This sign-in is not set up"}, 503
    if current.headers.get("host") != urlsplit(site()).netloc:
        # The answer would return to another address, where the cookie is missing.
        return {"detail": "Wrong address", "site": site()}, 409
    p = PROVIDERS[provider]
    flow = {
        "provider": provider,
        "state": secrets.token_urlsafe(24),
        "nonce": secrets.token_urlsafe(24),
        "verifier": secrets.token_urlsafe(48),
        "session": session,
        "until": time.time() + MINUTES * 60,
    }
    query = {
        "client_id": os.environ[names(provider)[0]],
        "redirect_uri": callback_url(provider),
        "response_type": "code",
        "state": flow["state"],
    }
    if p.get("scope"):
        query["scope"] = p["scope"]
    if p.get("issuer"):
        query["nonce"] = flow["nonce"]
    if p.get("pkce"):
        challenge = pack(sha256(flow["verifier"].encode()).digest())
        query |= {"code_challenge": challenge, "code_challenge_method": "S256"}
    if provider in ("google", "microsoft"):
        query["prompt"] = "select_account"
    response = JSONResponse({"url": p["authorize"] + "?" + urlencode(query)})
    response.set_cookie(
        FLOW,
        seal(flow),
        httponly=True,
        samesite="lax",  # Has to survive the way back from the provider
        secure=os.getenv("OIP_COOKIE_SECURE") == "1",
        max_age=MINUTES * 60,
        path="/api/auth",
    )
    return response


async def providers():
    return {p: configured(p) for p in PROVIDERS}


async def start(provider, **kwargs):
    return begin(provider)


async def link(provider, token_info, **kwargs):
    """Add a provider to the account that is signed in."""
    return begin(provider, token_info["session"])


async def linked(user):
    async with Session() as db:
        found = await db.scalars(
            select(Identity.provider).where(Identity.user_id == user)
        )
        account = await db.get(User, user)
        return {"password": bool(account.password_hash), "linked": sorted(found)}


async def unlink(provider, user, **kwargs):
    async with Session.begin() as db:
        # Serialize per user so two requests cannot remove the last two ways in.
        await db.execute(
            update(User).where(User.id == user).values(username=User.username)
        )
        account = await db.get(User, user)
        others = await db.scalar(
            select(func.count()).where(
                Identity.user_id == user, Identity.provider != provider
            )
        )
        if not account.password_hash and not others:
            return {"detail": "This is the only way to sign in"}, 409
        done = await db.execute(
            delete(Identity).where(
                Identity.user_id == user, Identity.provider == provider
            )
        )
        return {"linked": False} if done.rowcount else missing


def client():
    return httpx.AsyncClient(timeout=20, headers={"Accept": "application/json"})


def claims(provider, answer, nonce):
    """Read the ID token. It came straight from the provider over TLS, so its signature
    adds nothing here (OpenID Connect Core 3.1.3.7), but its contents must fit."""
    token = json.loads(unpack(answer["id_token"].split(".")[1]))
    issuer = PROVIDERS[provider]["issuer"].replace("{tid}", str(token.get("tid")))
    audience = token["aud"] if isinstance(token["aud"], list) else [token["aud"]]
    if (
        token["iss"] not in (issuer, issuer.removeprefix("https://"))
        or os.environ[names(provider)[0]] not in audience
        or token["exp"] < time.time() - 60
        or not hmac.compare_digest(str(token.get("nonce")), nonce)
    ):
        raise Refused("ID token does not fit this request")
    return token


async def identify(provider, code, flow):
    """Trade the code for the stable account number and, on GitHub, the login name."""
    p = PROVIDERS[provider]
    body = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": callback_url(provider),
        "client_id": os.environ[names(provider)[0]],
        "client_secret": apple_secret()
        if provider == "apple"
        else os.environ[names(provider)[1]],
    }
    if p.get("pkce"):
        body["code_verifier"] = flow["verifier"]
    async with client() as http:
        r = await http.post(p["token"], data=body)
        answer = r.json()
        if r.status_code != 200 or answer.get("error"):
            # The error code says what is wrong. The rest could contain secrets.
            raise Refused(f"{r.status_code} {str(answer.get('error'))[:60]}")
        if "user" not in p:
            return claims(provider, answer, flow["nonce"])["sub"], None
        token = {"Authorization": "Bearer " + answer["access_token"]}
        r = await http.get(p["user"], headers=token)
        r.raise_for_status()
        return str(int(r.json()["id"])), r.json()["login"]


async def newcomer(db, login):
    """Usernames are public. A GitHub login already is, other names are left out."""
    login = (login or "").lower().replace("-", "_")
    name = "".join(c for c in login if c.isascii() and (c.isalnum() or c == "_"))[:24]
    taken = select(User.id).where(User.username == name)
    if len(name) < 2 or await db.scalar(taken):
        name = f"{name or 'user'}_{secrets.token_hex(3)}"
    account = User(username=name, password_hash="")  # No password, no password login
    db.add(account)
    await db.flush()
    return account


async def settle(flow, subject, login):
    """Find, link or create the account. Returns the response to send."""
    provider = flow["provider"]
    async with Session.begin() as db:
        known = await db.scalar(
            select(Identity).where(
                Identity.provider == provider, Identity.subject == subject
            )
        )
        if flow["session"]:
            user = await db.scalar(
                select(DeviceSession.user_id).where(
                    DeviceSession.token_hash == flow["session"],
                    DeviceSession.expires > now(),
                )
            )
            if not user:
                return back("expired")
            if known:
                return back("linked" if known.user_id == user else "used")
            db.add(Identity(provider=provider, subject=subject, user_id=user))
            await db.flush()
            return back("linked")
        if known:
            account = await db.get(User, known.user_id)
        else:
            account = await newcomer(db, login)
            db.add(Identity(provider=provider, subject=subject, user_id=account.id))
        return await grant(db, account, back("ok" if known else "new"))


def back(result):
    """Return to the page, which shows the outcome and clears it from the address."""
    return RedirectResponse(f"/?login={result}", 303)


async def callback(request):
    provider = request.path_params["provider"]
    flow = unseal(request.cookies.get(FLOW)) if provider in PROVIDERS else None
    query = request.query_params
    if (
        not flow
        or flow["provider"] != provider
        or not configured(provider)
        or not hmac.compare_digest(query.get("state", ""), flow["state"])
    ):
        response = back("expired")
    elif not query.get("code"):
        denied = query.get("error") in ("access_denied", "user_cancelled_authorize")
        response = back("cancelled" if denied else "failed")
    else:
        try:
            response = await settle(
                flow, *await identify(provider, query["code"], flow)
            )
        except IntegrityError:  # The same account arrived twice at the same moment
            response = back("used" if flow["session"] else "failed")
        except (Refused, httpx.HTTPError, KeyError, TypeError, ValueError) as e:
            reason = str(e) if isinstance(e, Refused) else type(e).__name__
            log.warning("Sign-in with %s failed: %s", provider, reason)
            response = back("failed")
    response.delete_cookie(FLOW, path="/api/auth")
    return response
