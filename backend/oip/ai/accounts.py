"""Persist choices separately from credentials. A task only stores the choice."""

import base64
import hashlib
import json
import os
import secrets
from dataclasses import dataclass, field

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select, update

from oip.db import ModelAccount, ModelConnection, Session, User, now, uid

from . import credits, transport
from .settings import (
    PLATFORM,
    SERVICES,
    Denied,
    credits_enabled,
    models,
    valid_model,
    vault_key,
)


def cipher():
    master = vault_key()
    if not master:
        raise Denied("vault_off", 403)
    return AESGCM(master)


def associated(*parts):
    return json.dumps(
        ["oip-personal-models-v1", *parts], separators=(",", ":")
    ).encode()


def seal(value, *binding):
    nonce = secrets.token_bytes(12)
    encrypted = cipher().encrypt(nonce, value.encode(), associated(*binding))
    return base64.urlsafe_b64encode(nonce + encrypted).decode()


def unlock(value, *binding):
    try:
        data = base64.b64decode(value, altchars=b"-_", validate=True)
        return cipher().decrypt(data[:12], data[12:], associated(*binding)).decode()
    except (ValueError, InvalidTag, TypeError):
        raise Denied("connection", 409) from None


@dataclass(frozen=True)
class Choice:
    provider: str
    model: str
    connection_id: str | None = None

    def payload(self):
        return {
            "provider": self.provider,
            "connection_id": self.connection_id,
            "model": self.model,
        }

    def revision(self, owner):
        # A second tab or device can switch providers while a draft is
        # open. Never route that draft to a different destination silently.
        return hashlib.sha256(
            json.dumps([owner, self.payload()], sort_keys=True).encode()
        ).hexdigest()

    def expect(self, owner, revision):
        if revision is not None and revision != self.revision(owner):
            raise Denied("changed", 409)

    @classmethod
    def load(cls, value):
        if not isinstance(value, dict):
            raise Denied("connection", 409)
        return cls(
            value.get("provider"), value.get("model"), value.get("connection_id")
        )


@dataclass(frozen=True)
class Access:
    choice: Choice
    base: str
    key: str = field(repr=False)


def selected(account):
    if account and account.provider:
        return Choice(account.provider, account.model, account.connection_id)
    return Choice(PLATFORM, os.getenv("OIP_AI_MODEL", ""))


def platform(choice):
    if not models():
        raise Denied("disabled", 503)
    if choice.connection_id is not None or choice.model not in models():
        raise Denied("model", 400)
    base = os.environ["OIP_AI_URL"].rstrip("/").removesuffix("/chat/completions")
    return Access(choice, base, os.environ["OIP_AI_KEY"])


async def personal(db, owner, choice, *, manual=False):
    if not vault_key():
        raise Denied("vault_off", 403)
    if (
        not isinstance(choice.connection_id, str)
        or len(choice.connection_id) != 32
        or not isinstance(choice.provider, str)
        or choice.provider not in SERVICES
    ):
        raise Denied("connection", 409)
    connection = await db.scalar(
        select(ModelConnection).where(
            ModelConnection.owner == owner,
            ModelConnection.provider == choice.provider,
            ModelConnection.id == choice.connection_id,
        )
    )
    if (
        not connection
        or connection.id != choice.connection_id
        or connection.provider != choice.provider
        or not connection.usable
    ):
        raise Denied("connection", 409)
    if not valid_model(choice.model) or (
        choice.model not in connection.models
        and not (manual and not connection.verified)
    ):
        raise Denied("model_missing")
    return connection


async def resolve(db, owner, choice=None):
    """Re-read ownership and usability immediately before every upstream call."""
    account = await db.get(ModelAccount, owner)
    if choice is None:
        choice = selected(account)
    if choice.provider == PLATFORM:
        return platform(choice)
    connection = await personal(db, owner, choice)
    if not account or not account.consented:
        raise Denied("consent", 409)
    base = transport.endpoint(connection.provider, connection.endpoint)
    key = unlock(
        connection.sealed, "connection", owner, choice.provider, connection.id, base
    )
    if key in choice.model:
        raise Denied("invalid_key")
    return Access(choice, base, key)


async def select_model(owner, choice, consent):
    async with Session.begin() as db:
        account = await credits.profile(db, owner)
        if choice.provider == PLATFORM:
            platform(choice)
        else:
            connection = await personal(db, owner, choice, manual=True)
            if not connection.verified and choice.model not in connection.models:
                connection.models = [choice.model, *connection.models[:19]]
            if not account.consented:
                if consent is not True:
                    raise Denied("consent", 409)
                account.consented = now()
            await resolve(db, owner, choice)
        account.provider = choice.provider
        account.connection_id = choice.connection_id
        account.model = choice.model


async def connection_for(db, owner, provider):
    return await db.scalar(
        select(ModelConnection).where(
            ModelConnection.owner == owner, ModelConnection.provider == provider
        )
    )


async def store(
    owner, provider, key, *, address="", manual="", previous=None, oauth=False
):
    """Validate outside any account lock, then compare-and-swap a replacement."""
    if not vault_key():
        raise Denied("vault_off", 403)
    if (
        not isinstance(provider, str)
        or not isinstance(manual, str)
        or not isinstance(address, str)
    ):
        raise Denied("provider")
    base = transport.endpoint(provider, address)
    async with Session() as db:
        existing = await connection_for(db, owner, provider)
        if previous != (existing.id if existing else None):
            raise Denied("changed", 409)
    try:
        names, verified = await transport.discover(provider, base, key, manual)
    except Denied as error:
        if error.reason != "manual_required" or not (
            oauth and provider == "openrouter"
        ):
            raise
        names, verified = [], False
    ident = uid()
    connection = ModelConnection(
        id=ident,
        owner=owner,
        provider=provider,
        endpoint=base,
        sealed=seal(key, "connection", owner, provider, ident, base),
        suffix=key[-4:],
        models=names,
        verified=verified,
    )
    async with Session.begin() as db:
        account = await credits.profile(db, owner)
        existing = await connection_for(db, owner, provider)
        if previous != (existing.id if existing else None):
            raise Denied("changed", 409)
        if existing:
            await db.delete(existing)
            await db.flush()
            # Replacing the key for the same model is explicit. Running tasks
            # retain the old identifier and can never inherit the new key.
            if (
                account.connection_id == previous
                and account.provider == provider
                and account.model in names
                and existing.endpoint == base
            ):
                account.connection_id = ident
        db.add(connection)
    return ident


async def remove(owner, ident):
    async with Session.begin() as db:
        await credits.lock(db, owner)
        connection = await db.get(ModelConnection, ident)
        if not connection or connection.id != ident or connection.owner != owner:
            raise Denied("unknown", 404)
        await db.delete(connection)
        # Intentionally preserve an unavailable selection; require a user action.


async def invalidate(owner, choice):
    if not choice.connection_id:
        return
    async with Session.begin() as db:
        await db.execute(
            update(ModelConnection)
            .where(
                ModelConnection.owner == owner,
                ModelConnection.id == choice.connection_id,
            )
            .values(usable=False)
        )


def public(connection):
    return {
        "id": connection.id,
        "provider": connection.provider,
        "suffix": connection.suffix,
        "address": connection.endpoint if connection.provider == "custom" else None,
        "verified": connection.verified,
        "usable": connection.usable,
        "models": connection.models,
    }


async def settings(owner):
    enabled = credits_enabled()
    own = bool(vault_key())
    async with Session.begin() as db:
        account = await db.get(ModelAccount, owner)
        if enabled and (account is None or account.tokens is None):
            account = await credits.profile(db, owner)
        choice = selected(account)
        links = (
            list(
                await db.scalars(
                    select(ModelConnection)
                    .where(ModelConnection.owner == owner)
                    .order_by(ModelConnection.created)
                )
            )
            if own
            else []
        )
        usable = (
            choice.model in models()
            if choice.provider == PLATFORM
            else any(
                row.id == choice.connection_id
                and row.usable
                and choice.model in row.models
                for row in links
            )
        )
        snapshot = {
            "platform": list(models()),
            "default": os.getenv("OIP_AI_MODEL") if models() else None,
            "personal": own,
            "consented": bool(account and account.consented),
            "selected": choice.payload() if choice.model else None,
            "available": usable,
            "revision": choice.revision(owner),
            "connections": [public(link) for link in links],
            "credits": None,
        }
        if enabled:
            number, admin = (
                await db.execute(
                    select(User.public_id, User.is_admin).where(User.id == owner)
                )
            ).one()
            snapshot["credits"] = {
                "balance": account.tokens,
                "tokens_per_credit": credits.scale(),
                "reference": str(number),
                "admin": admin,
            }
        return snapshot
