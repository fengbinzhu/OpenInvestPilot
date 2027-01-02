"""Serialize account mutations in the database. No network calls hold these locks."""

import asyncio
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError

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
from oip.people import parse_public_id

from .settings import CHAT_SECONDS, EVOLVE_SECONDS, Denied, credits_enabled, number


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
        number = parse_public_id(target)
        if number is None:
            raise Denied("unknown", 404)
        owner = await db.scalar(select(User.id).where(User.public_id == number))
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


def estimate_bytes(size):
    # Tokenizers vary by provider. Round up even for a one-byte fragment.
    return (size + 1) // 2


def prompt_bound(messages):
    # Include the conversation envelope and role delimiters for every message.
    # Keep the result on the ticket for use if input usage is omitted.
    return 48 + sum(estimate_bytes(len(m["content"].encode())) + 24 for m in messages)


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
                use.output_tokens = estimate_bytes(
                    visible + usage.get("hidden_bytes", 0)
                )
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


# A repair runs inside the same timeout as its original chat request. Every
# evolution attempt, including a retry, has its own deadline and reservation.
GRACE_SECONDS = 120
SWEEP_SECONDS = 60
log = logging.getLogger(__name__)


def expired(at):
    chat = at - timedelta(seconds=CHAT_SECONDS + GRACE_SECONDS)
    longest = at - timedelta(seconds=EVOLVE_SECONDS + GRACE_SECONDS)
    return (
        PlatformUse.status == "running",
        PlatformUse.created < chat,
        or_(PlatformUse.purpose.in_(("chat", "repair")), PlatformUse.created < longest),
    )


async def _refund_expired(ident, owner, at):
    async with Session.begin() as db:
        # Match settle's lock order. The candidate may already have been
        # settled, refunded by another worker or deleted with its owner.
        try:
            await lock(db, owner)
        except Denied as exc:
            if exc.reason == "login":
                return False
            raise
        use = await db.scalar(
            select(PlatformUse)
            .where(PlatformUse.id == ident, PlatformUse.owner == owner, *expired(at))
            .with_for_update()
        )
        if use is None:
            return False
        use.status = "interrupted_timeout"
        use.charged = 0
        # The switch can change between the reservation and this recovery.
        # Restore exactly the recorded amount without granting new credits.
        if use.reserved:
            account = await db.get(ModelAccount, owner, with_for_update=True)
            entry(db, account, use.reserved, "timeout_refund", use_id=use.id)
        return True


async def recover():
    """Reconcile abandoned platform calls in bounded batches, one lock at a time."""
    at = now()
    count = 0
    while True:
        async with Session() as db:
            batch = (
                await db.execute(
                    select(PlatformUse.id, PlatformUse.owner)
                    .where(*expired(at))
                    .order_by(PlatformUse.created, PlatformUse.id)
                    .limit(100)
                )
            ).all()
        before = count
        for ident, owner in batch:
            count += await _refund_expired(ident, owner, at)
        if len(batch) < 100 or count == before:
            return count


@asynccontextmanager
async def recovery():
    """Run on startup and keep checking even when nobody is sending requests."""

    async def sweep():
        try:
            count = await recover()
            if count:
                log.info("Reconciled %d interrupted platform calls", count)
        except SQLAlchemyError:
            # Never log query arguments, account identifiers or credentials.
            log.warning("Platform reservation recovery will retry on the next sweep")

    async def periodic():
        while True:
            await asyncio.sleep(SWEEP_SECONDS)
            await sweep()

    await sweep()
    task = asyncio.create_task(periodic())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
