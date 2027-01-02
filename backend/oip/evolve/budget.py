"""Admission estimates; actual retries and model usage still use the ordinary meters."""

import math
from datetime import timedelta

from sqlalchemy import select

from oip.ai import accounts, credits, settings
from oip.db import Job, ModelAccount, PlatformDay, Version, now
from oip.evolve import prompts
from oip.evolve.search import WINDOW


async def history(db, user, strategy):
    data = {}
    if not strategy:
        return data
    recent = await db.scalars(
        select(Job)
        .join(Version, Version.id == Job.version_id)
        .where(
            Job.owner == user,
            Version.strategy_id == strategy,
            Job.status == "succeeded",
            Job.started.is_not(None),
            Job.finished.is_not(None),
        )
        .order_by(Job.finished.desc())
        .limit(25)
    )
    for j in recent:
        elapsed = (j.finished - j.started).total_seconds()
        if j.kind == "backtest" and elapsed > 0:
            data.setdefault("seconds_per_test", elapsed)
        if j.kind != "evolve" or j.inputs.get("check_for"):
            continue
        completed = len(j.snapshot["items"]) - 1
        if completed <= 0:
            continue
        if elapsed > 0 and j.snapshot.get("starts", 1) == 1:
            data.setdefault("seconds_per_round", elapsed / completed)
        used = sum(v or 0 for v in (j.snapshot.get("tokens") or {}).values())
        if used:
            data.setdefault("tokens_per_round", math.ceil(used / completed))
    return data


async def estimates(db, user, strategy):
    data = await history(db, user, strategy)
    account = await db.get(ModelAccount, user)
    if (
        accounts.selected(account).provider == settings.PLATFORM
        and settings.credits_enabled()
    ):
        data["tokens_per_credit"] = credits.scale()
        data["remaining_tokens"] = (
            account.tokens
            if account and account.tokens is not None
            else settings.number("OIP_AI_INITIAL_CREDITS") * credits.scale()
        )
    else:
        data["free"] = True
    return data


async def insufficient(db, user, version, choice, rounds, goal):
    if choice.provider != settings.PLATFORM:
        return None
    cap = settings.number("OIP_AI_SITE_DAILY")
    if cap:
        day = await db.get(PlatformDay, (now() + timedelta(hours=8)).date())
        calls = rounds * 2 + ((rounds - 1) // WINDOW) * (WINDOW + 1)
        if (day.used if day else 0) + calls > cap:
            return "site_limit"
    if not settings.credits_enabled():
        return None
    history_data = await history(db, user, version.strategy_id)
    # Even with no history each round needs an analysis and an edit request.
    # Use their actual templates and strategy byte length, not invented usage.
    import json

    from oip.api.chat import limits
    from oip.config import strategy_dir

    size = (strategy_dir() / version.code_ref / "strategy.py").stat().st_size
    rules = limits(version.market) + json.dumps(version.params)
    floor = sum(
        credits.prompt_bound([{"content": role + rules}, {"content": text}])
        + credits.estimate_bytes(size)
        + 1
        for role, text in (
            (prompts.ANALYST, min(prompts.LARGE, prompts.SMALL, key=len) + goal),
            (min(prompts.EDIT, prompts.REVISE, key=len), prompts.CODE),
        )
    )
    required = rounds * max(floor, history_data.get("tokens_per_round", 0))
    balance = (await credits.profile(db, user, locked=True)).tokens
    return "credits" if balance < required else None
