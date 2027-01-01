"""Credit and platform-day invariants, exercised using real database transactions."""

import asyncio
import secrets

import pytest
from oip.ai import credits, settings
from oip.ai.settings import Denied
from oip.db import (
    CreditEntry,
    ModelAccount,
    PlatformDay,
    PlatformUse,
    Session,
    User,
    uid,
)
from oip.isolation import environment
from sqlalchemy import func, select


def test_settings_and_child_boundary(monkeypatch):
    previous = {
        "OIP_AI_URL": "https://model.test/v1",
        "OIP_AI_MODEL": "glm-5.3-flash",
        "OIP_AI_KEY": secrets.token_urlsafe(),
    }
    settings.validate(previous)
    assert not settings.vault_key(previous)
    assert settings.models(previous) == ("glm-5.3-flash",)
    monkeypatch.setenv("OIP_AI_KEY", previous["OIP_AI_KEY"])
    master = secrets.token_urlsafe(32)
    options = dict(
        previous, OIP_AI_MODELS="glm-5.3-flash, qwen4:35b", OIP_AI_VAULT_KEY=master
    )
    settings.validate(options)
    assert len(settings.vault_key(options)) == 32
    assert settings.models(options) == ("glm-5.3-flash", "qwen4:35b")
    for bad in [
        {"OIP_AI_MODEL": "unknown"},
        {"OIP_AI_MODELS": "glm-5.3-flash,"},
        {"OIP_AI_SITE_DAILY": "-1"},
        {"OIP_AI_CREDITS_ENABLED": "true"},
        {"OIP_AI_TOKENS_PER_CREDIT": "0"},
        {"OIP_AI_INITIAL_CREDITS": "99999999999"},
        {"OIP_AI_VAULT_KEY": "bad"},
        {"OIP_SECRET_KEY": master},
        {"OIP_AI_KEY": master},
    ]:
        with pytest.raises(ValueError):
            settings.validate({**options, **bad})
    monkeypatch.setenv("OIP_AI_VAULT_KEY", master)
    assert not any(k.startswith("OIP_AI_") for k in environment())


async def create_user(*, guest=False, admin=False):
    owner = ("guest-" if guest else "") + uid()
    async with Session.begin() as db:
        db.add(User(username=uid(), id=owner, password_hash="", is_admin=admin))
    return owner


MESSAGES = [{"role": "user", "content": "How are results calculated?"}]


async def balance(user):
    async with Session() as db:
        return await db.scalar(
            select(ModelAccount.tokens).where(ModelAccount.owner == user)
        )


async def test_one_grant_and_adjustments(monkeypatch):
    owner = await create_user()
    guest = await create_user(guest=True)
    admin = await create_user(admin=True)
    await credits.backfill()
    assert await balance(owner) is None
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    await asyncio.gather(credits.backfill(), credits.backfill())
    assert await balance(guest) is None
    assert await balance(owner) == 20_000
    async with Session() as db:
        number = str((await db.get(User, owner)).public_id)
    with pytest.raises(Denied, match="forbidden"):
        await credits.admin(owner, number, 50)
    with pytest.raises(Denied, match="unknown"):
        await credits.admin(admin, owner, 50)
    with pytest.raises(Denied, match="unknown"):
        await credits.admin(admin, guest, 50)
    with pytest.raises(Denied, match="balance"):
        await credits.admin(admin, number, -2001)
    summary = await credits.admin(admin, number, -2000)
    assert summary["balance"] == 0 and summary["tokens_per_credit"] == 10
    await credits.backfill()
    assert await balance(owner) == 0
    assert (await credits.admin(admin, number, 90))["balance"] == 900
    async with Session() as db:
        reasons = list(
            await db.scalars(
                select(CreditEntry.reason)
                .where(CreditEntry.owner == owner)
                .order_by(CreditEntry.id)
            )
        )
        assert reasons == ["grant", "admin", "admin"]


async def test_concurrent_reservations_and_refund(monkeypatch):
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    monkeypatch.setenv("OIP_AI_INITIAL_CREDITS", "60")
    monkeypatch.setenv("OIP_AI_TOKENS_PER_CREDIT", "7")
    owner = await create_user()

    def reserve():
        return credits.reserve(owner, "glm-5.3-flash", MESSAGES, "chat")

    attempts = await asyncio.gather(
        *[reserve() for _ in range(5)], return_exceptions=True
    )
    assert sum(isinstance(x, Denied) and x.reason == "credits" for x in attempts) == 4
    ticket = next(x for x in attempts if isinstance(x, credits.Ticket))
    assert await balance(owner) == 0 and ticket.inputs + ticket.output_limit == 420
    await asyncio.gather(
        credits.settle(ticket, {}, False), credits.settle(ticket, {}, False)
    )
    assert await balance(owner) == 420
    ticket = await reserve()
    await credits.settle(ticket, {"input": 30, "output": 8, "bytes": 18}, True)
    assert await balance(owner) == 382
    estimate = await reserve()
    await credits.settle(estimate, {"bytes": 16}, False)
    assert await balance(owner) == 382 - estimate.inputs - 8
    async with Session() as db:
        row = await db.get(PlatformUse, estimate.id)
        assert row.estimated and row.status == "interrupted"
        assert row.input_tokens == estimate.inputs and row.output_tokens == 8
        assert await db.scalar(
            select(func.sum(CreditEntry.delta)).where(CreditEntry.owner == owner)
        ) == await balance(owner)


async def test_site_limit_with_different_users_and_credits_off(monkeypatch):
    owners = [await create_user() for _ in range(12)]
    monkeypatch.setenv("OIP_AI_SITE_DAILY", "2")
    attempts = await asyncio.gather(
        *(credits.reserve(user, "qwen4:35b", MESSAGES, "evolve") for user in owners),
        return_exceptions=True,
    )
    for outcome in attempts:
        if isinstance(outcome, Exception) and not isinstance(outcome, Denied):
            raise outcome
    assert (
        sum(isinstance(r, Denied) and r.reason == "site_limit" for r in attempts)
        == len(owners) - 2
    )
    for r in attempts:
        if isinstance(r, credits.Ticket):
            assert r.output_limit is None
            await credits.settle(r, {"bytes": 2}, True)
            assert await balance(r.owner) is None
    async with Session() as db:
        assert await db.scalar(select(PlatformDay.used)) == 2


async def test_parallel_lazy_grants_for_an_old_account_with_a_saved_choice(monkeypatch):
    from oip.ai import accounts

    owner = await create_user()
    async with Session.begin() as db:
        profile = await credits.profile(db, owner)
        profile.model = "prior-selection"
        profile.provider = "platform"
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    rows = await asyncio.gather(*(accounts.settings(owner) for _ in range(8)))
    assert all(item["credits"]["balance"] == 20_000 for item in rows)
    async with Session() as db:
        assert (
            await db.scalar(
                select(func.count()).where(
                    CreditEntry.owner == owner, CreditEntry.reason == "grant"
                )
            )
            == 1
        )


def test_prompt_estimate_rounds_each_message_and_counts_roles():
    messages = [
        {"role": "system", "content": "A"},
        {"role": "user", "content": "好"},
        {"role": "assistant", "content": "1234"},
    ]
    assert credits.prompt_bound(messages) == 48 + 3 * 24 + 1 + 2 + 2


@pytest.mark.parametrize("excess", [100, 30_000])
async def test_extra_charge_preserves_another_hold(monkeypatch, excess):
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    owner = await create_user()
    one = await credits.reserve(owner, "test", MESSAGES, "chat")
    two = await credits.reserve(owner, "test", MESSAGES, "evolve")
    hold = one.inputs + one.output_limit
    remaining = await balance(owner)
    assert remaining == 20_000 - 2 * hold
    actual = hold + excess
    await credits.settle(one, {"input": actual - 5, "output": 5}, True)
    assert await balance(owner) == max(0, remaining - excess)
    async with Session() as db:
        used = await db.get(PlatformUse, one.id)
        assert used.charged == min(actual, hold + remaining)
        assert used.status == ("capped" if remaining < excess else "done")
        other = await db.get(PlatformUse, two.id)
        assert other.status == "running" and other.reserved == hold
    await credits.settle(two, {}, False)
    assert await balance(owner) == 20_000 - used.charged


async def test_usage_fallback_only_estimates_missing_counts(monkeypatch):
    monkeypatch.setenv("OIP_AI_CREDITS_ENABLED", "1")
    owner = await create_user()
    a = await credits.reserve(owner, "test", MESSAGES, "chat")
    await credits.settle(a, {"output": 7, "bytes": 50}, True)
    b = await credits.reserve(owner, "test", MESSAGES, "repair")
    await credits.settle(b, {"input": 13, "bytes": 8, "hidden_bytes": 5}, True)
    async with Session() as db:
        first = await db.get(PlatformUse, a.id)
        second = await db.get(PlatformUse, b.id)
        assert first.estimated and first.charged == a.inputs + 7
        assert second.estimated and second.charged == 13 + 7
        assert await balance(owner) == 20_000 - first.charged - second.charged
