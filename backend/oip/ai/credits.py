"""Serialize account mutations in the database. No network calls hold these locks."""

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from oip.db import (
    CreditEntry,
    ModelAccount,
    PlatformDay,
    PlatformUse,
    Session,
    User,
    now,
    uid,
)

from .settings import Denied, credits_enabled, number


def scale():
    return number("OIP_AI_TOKENS_PER_CREDIT")


async def lock(db, owner):
    # UPDATE first also acquires the write lock on SQLite. On MySQL this
    # serializes only requests for this account, even with multiple workers.
    if not owner or owner.startswith("guest-"):
        raise Denied("login", 401)
    result = await db.execute(
        update(User)
        .where(User.id == owner)
        .values(username=User.username)
        .execution_options(synchronize_session=False)
    )
    if not result.rowcount:
        raise Denied("login", 401)


def entry(db, account, delta, reason, *, actor=None, use_id=None):
    remaining = (account.tokens or 0) + delta
    if not 0 <= remaining <= 2**62:
        raise Denied("balance", 409)
    account.tokens = remaining
    db.add(
        CreditEntry(
            owner=account.owner,
            actor=actor,
            use_id=use_id,
            reason=reason,
            delta=delta,
            balance=remaining,
        )
    )


async def profile(db, owner, *, locked=False):
    if not locked:
        await lock(db, owner)
    # Don't lock a missing PK range in InnoDB. Two users' first requests
    # could otherwise take compatible gap locks then deadlock on INSERT.
    # A settings request may already hold a snapshot from before it got
    # the user lock. Refresh ORM state as well as locking the actual row.
    if db.bind.dialect.name == "mysql":
        await db.execute(
            mysql_insert(ModelAccount)
            .values(owner=owner)
            .on_duplicate_key_update(owner=owner)
        )
        account = await db.get(
            ModelAccount, owner, with_for_update=True, populate_existing=True
        )
    else:
        account = await db.get(ModelAccount, owner, populate_existing=True)
        if not account:
            account = ModelAccount(owner=owner)
            db.add(account)
    if credits_enabled() and account.tokens is None:
        entry(db, account, number("OIP_AI_INITIAL_CREDITS") * scale(), "grant")
    await db.flush()
    return account


async def issue(db, owner):
    if credits_enabled() and not owner.startswith("guest-"):
        await profile(db, owner)


async def backfill():
    """The first enabled startup covers existing accounts exactly once."""
    if not credits_enabled():
        return
    while True:
        async with Session() as db:
            owners = list(
                await db.scalars(
                    select(User.id)
                    .outerjoin(ModelAccount, ModelAccount.owner == User.id)
                    .where(~User.id.startswith("guest-"), ModelAccount.tokens.is_(None))
                    .order_by(User.id)
                    .limit(200)
                )
            )
        if not owners:
            return
        async with Session.begin() as db:
            for owner in owners:
                try:
                    await issue(db, owner)
                except Denied as exc:
                    if exc.reason != "login":
                        raise


async def admin(actor, target, delta):
    if not credits_enabled():
        raise Denied("disabled", 403)
    if type(delta) is not int or abs(delta) > 1_000_000_000:
        raise Denied("amount")
    async with Session.begin() as db:
        # Authorize before looking up the target. Never expose account details.
        if not await db.scalar(select(User.is_admin).where(User.id == actor)):
            raise Denied("forbidden", 403)
        if not isinstance(target, str) or not target or len(target) > 64:
            raise Denied("unknown", 404)
        owner = await db.scalar(select(User.id).where(User.id == target))
        if not owner or owner.startswith("guest-"):
            raise Denied("unknown", 404)
        account = await profile(db, owner)
        if delta:
            entry(db, account, delta * scale(), "admin", actor=actor)
            await db.flush()
        recent = await db.scalars(
            select(CreditEntry)
            .where(CreditEntry.owner == owner)
            .order_by(CreditEntry.id.desc())
            .limit(30)
        )
        return {
            "balance": account.tokens,
            "tokens_per_credit": scale(),
            "entries": [
                {
                    "reason": r.reason,
                    "delta": r.delta,
                    "balance": r.balance,
                    "time": r.created.isoformat() + "Z",
                }
                for r in recent
            ],
        }


async def count_site(db):
    cap = number("OIP_AI_SITE_DAILY")
    if not cap:
        return
    day = (now() + timedelta(hours=8)).date()
    if db.bind.dialect.name == "mysql":
        add = (
            mysql_insert(PlatformDay)
            .values(day=day, used=0)
            .on_duplicate_key_update(day=day)
        )
    else:
        add = (
            sqlite_insert(PlatformDay).values(day=day, used=0).on_conflict_do_nothing()
        )
    await db.execute(add)
    result = await db.execute(
        update(PlatformDay)
        .where(PlatformDay.day == day, PlatformDay.used < cap)
        .values(used=PlatformDay.used + 1)
    )
    if not result.rowcount:
        raise Denied("site_limit", 429)


def prompt_bound(messages):
    # Reserve one token per UTF-8 byte plus role and formatting overhead.
    # Use the same conservative estimate when the provider omits its counts.
    return 48 + sum(len(m["content"].encode("utf8")) + 24 for m in messages)


@dataclass(frozen=True)
class Ticket:
    id: str
    owner: str
    inputs: int
    output_limit: int | None


async def reserve(owner, model, messages, purpose):
    incoming = prompt_bound(messages)
    ident = uid()
    async with Session.begin() as db:
        account = await profile(db, owner)
        limit = None
        hold = 0
        if credits_enabled():
            limit = min(8192, account.tokens - incoming)
            if limit <= 0:
                raise Denied("credits", 429)
            hold = incoming + limit
            entry(db, account, -hold, "reserve", use_id=ident)
        await count_site(db)
        db.add(
            PlatformUse(
                id=ident,
                owner=owner,
                model=model,
                purpose=purpose,
                reserved=hold,
                status="running",
            )
        )
    return Ticket(ident, owner, incoming, limit)


async def settle(ticket, usage, success):
    """Finalize at most once. Partial streams consume credit, empty failures do not."""
    async with Session.begin() as db:
        await lock(db, ticket.owner)
        use = await db.get(PlatformUse, ticket.id)
        if not use or use.owner != ticket.owner or use.status != "running":
            return
        # Some gateways send placeholder zero counts even after a full
        # answer. Neither the system prompt nor visible output is free.
        use.input_tokens = usage.get("input") or None
        use.output_tokens = usage.get("output") or None
        visible = usage.get("bytes", 0)
        refund = not success and not visible
        use.status = "failed" if refund else "done" if success else "interrupted"
        use.estimated = not refund and (
            use.input_tokens is None or use.output_tokens is None
        )
        if not refund:
            if use.input_tokens is None:
                use.input_tokens = ticket.inputs
            if use.output_tokens is None:
                use.output_tokens = visible + usage.get("hidden_bytes", 0)
        use.charged = 0
        if use.reserved:
            account = await db.get(ModelAccount, ticket.owner)
            if not refund:
                actual = use.input_tokens + use.output_tokens
                # Never take tokens held by another invocation, even if a
                # non-conforming endpoint reports more than the requested cap.
                use.charged = min(actual, use.reserved + account.tokens)
                if use.charged != actual:
                    use.status = "capped"
            entry(
                db,
                account,
                use.reserved - use.charged,
                "refund" if refund else "settle",
                use_id=ticket.id,
            )
