"""Source policy. The caller must have already checked project visibility."""

import ast
import asyncio
import re
from contextvars import ContextVar
from functools import lru_cache

from sqlalchemy import select

from oip.config import strategy_dir
from oip.db import Project, Version

# Guest identities can use the portfolio and compute queue only. An unknown route
# is denied, including endpoints outside OpenAPI which authenticate manually.
guest_scope = ContextVar("guest_scope", default=False)
GUEST_ROUTE = re.compile(
    r"GET /api/(me|daily|markets(/(?:SH|SZ|sh|sz)\.[0-9]{6}/(?:bars|related))?|strategies(/[a-zA-Z0-9_-]+(/shared)?)?|versions/[a-zA-Z0-9_-]+/code"
    r"|backtests(/[0-9a-f]+(/result)?)?|tasks|alerts|papers(/[0-9a-f]+)?|portfolio(/history)?|result-rows|comparison(/overlap)?)"
    r"|POST /api/(auth/logout|auth/guest|backtests|papers(/[0-9a-f]+/redeem)?|tasks/[0-9a-f]+/cancel"
    r"|strategies/[a-zA-Z0-9_-]+/follow|alerts/read|comparison(/overlap)?|result-rows)"
    r"|PATCH /api/backtests/[0-9a-f]+"
)


def released(project, version):
    # An old project flag cannot authorize the current version, its ancestors,
    # a moderator's private copy or any future editions.
    return bool(project.official and version.locked and version.source_released)


def readable(project, version, viewer=None):
    if version.locked:
        return released(project, version) or bool(viewer and viewer.is_admin)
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
    # Version ACLs are primary. Check pasted content separately, one locked
    # source at a time. A single common expression is not proof of copying.
    text = path.read_text("utf-8-sig")
    lines = [
        compact(line)
        for line in text.splitlines()
        if line.strip()
        and not line.lstrip().startswith(("#", "from ", "import ", "class ", "def "))
    ]
    strong = {compact(text)}
    strong.update(line for line in lines if len(line) >= 72)
    fragments = {line for line in lines if 32 <= len(line) < 72}
    for i in range(len(lines) - 2):
        block = "".join(lines[i : i + 3])
        if len(block) >= 110:
            strong.add(block)
    expressions = set()
    for node in ast.walk(ast.parse(text)):
        if (
            isinstance(node, ast.keyword)
            and node.arg == "expr"
            and isinstance(node.value, ast.Constant)
        ):
            expr = compact(str(node.value.value))
            if len(expr) > 8 and not expr.isidentifier():
                if len(expr) >= 48:
                    strong.add(expr)
                else:
                    expressions.add(expr)
    return tuple(strong), tuple(expressions), tuple(fragments)


def multiple_matches(text, signatures, minimum):
    # Count distinct, disjoint evidence. Repeating the same fragment, or a
    # shorter formula nested inside another, does not make a second match.
    matches = [s for s in signatures if s in text]
    if len(matches) < 2:
        return False
    spans = []
    for part in sorted(matches, key=len, reverse=True):
        start = text.find(part)
        while start >= 0:
            end = start + len(part)
            overlap = next((b for a, b in spans if a < end and start < b), None)
            if overlap is None:
                spans.append((start, end))
                break
            start = text.find(part, overlap)
        if len(spans) >= 2 and sum(b - a for a, b in spans) >= minimum:
            return True
    return False


def contains_locked(refs, values):
    text = compact("\n".join(values))
    if not text:
        return False
    for ref, digest in refs:
        try:
            strong, expressions, fragments = markers(
                strategy_dir() / ref / "strategy.py", digest
            )
        except (OSError, ValueError, SyntaxError):
            return True  # A missing protected source cannot be checked.
        if (
            any(block and block in text for block in strong)
            or multiple_matches(text, expressions, 18)
            or multiple_matches(text, fragments, 90)
        ):
            return True
    return False


async def protected(db, *values):
    refs = (
        await db.execute(
            select(Version.code_ref, Version.digest)
            .join(Project, Version.strategy_id == Project.id)
            .where(Version.locked, ~(Project.official & Version.source_released))
        )
    ).all()
    return bool(refs) and await asyncio.to_thread(
        contains_locked, refs, [v for v in values if v]
    )
