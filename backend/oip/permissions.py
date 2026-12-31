"""Source policy. The caller must have already checked project visibility."""

import ast
import asyncio
import re
from contextvars import ContextVar
from functools import lru_cache

from sqlalchemy import select

from oip.config import strategy_dir
from oip.db import Version

# Guest identities can use the portfolio and compute queue only. An unknown route
# is denied, including endpoints outside OpenAPI which authenticate manually.
guest_scope = ContextVar("guest_scope", default=False)
GUEST_ROUTE = re.compile(
    r"GET /api/(me|daily|strategies(/[a-zA-Z0-9_-]+(/shared)?)?|versions/[a-zA-Z0-9_-]+/code"
    r"|backtests(/[0-9a-f]+(/result)?)?|tasks|alerts|papers(/[0-9a-f]+)?|portfolio(/history)?|result-rows|comparison(/overlap)?)"
    r"|POST /api/(auth/logout|auth/guest|backtests|papers(/[0-9a-f]+/redeem)?|tasks/[0-9a-f]+/cancel"
    r"|strategies/[a-zA-Z0-9_-]+/follow|alerts/read|comparison(/overlap)?|result-rows)"
    r"|PATCH /api/backtests/[0-9a-f]+"
)


def readable(project, version, viewer=None):
    if version.locked:
        return bool(viewer and viewer.is_admin)
    return not version.restricted and (
        project.code_public or not (project.official or project.community)
    )


def ai_allowed(project, version):
    # Never inherit an administrator's inspection rights here.
    return (
        version.engine == "aqtrader"
        and not version.locked
        and readable(project, version)
    )


def ai_versions():
    return select(Version.id).where(
        ~Version.locked, ~Version.restricted, Version.engine == "aqtrader"
    )


def compact(value):
    return "".join(value.split()).replace("'", '"')


@lru_cache(maxsize=128)
def markers(path, digest):
    # Secondary guard against pasting a file or factor into a different chat,
    # draft or public description. Version checks remain the primary boundary.
    text = path.read_text("utf-8-sig")
    lines = [compact(line) for line in text.splitlines() if line.strip()]
    parts = {line for line in lines if len(line) >= 72}
    for i in range(len(lines) - 2):
        block = "".join(lines[i : i + 3])
        if len(block) >= 110:
            parts.add(block)
    parts.add(compact(text))
    for node in ast.walk(ast.parse(text)):
        if (
            isinstance(node, ast.keyword)
            and node.arg == "expr"
            and isinstance(node.value, ast.Constant)
        ):
            expr = compact(str(node.value.value))
            if len(expr) > 8 and not expr.isidentifier():
                parts.add(expr)
    return tuple(parts)


def contains_locked(refs, values):
    text = compact("\n".join(values))
    if not text:
        return False
    for ref, digest in refs:
        try:
            signatures = markers(strategy_dir() / ref / "strategy.py", digest)
        except (OSError, ValueError, SyntaxError):
            return True  # A missing protected source cannot be checked.
        if any(block and block in text for block in signatures):
            return True
    return False


async def protected(db, *values):
    refs = (
        await db.execute(select(Version.code_ref, Version.digest).where(Version.locked))
    ).all()
    return bool(refs) and await asyncio.to_thread(
        contains_locked, refs, [v for v in values if v]
    )
