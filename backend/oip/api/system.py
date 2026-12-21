import asyncio
import logging
import os
from collections import defaultdict, deque
from time import monotonic

from oip.db import DailyState, Session
from oip.market import Market

attempts = defaultdict(deque)


def limited(key):
    now = monotonic()
    if len(attempts) > 4096:
        for old in list(attempts):
            if attempts[old][-1] <= now - 60:
                del attempts[old]
        if key not in attempts and len(attempts) > 4096:
            return True
    queue = attempts[key]
    while queue and queue[0] <= now - 60:
        queue.popleft()
    if len(queue) >= int(os.getenv("OIP_AUTH_LIMIT", "30")):
        return True
    queue.append(now)
    return False


async def health():
    try:
        async with Session() as db:
            state = await db.get(DailyState, 1)
        market = await asyncio.to_thread(Market)
        asof = state.asof.isoformat() if state and state.asof else None
        ok = bool(
            market.last and (not asof or (asof in market.dates and asof <= market.last))
        )
        return {
            "status": "ok" if ok else "unavailable",
            "database": True,
            "market": bool(market.last),
            "asof": asof,
            "pending": str(state.pending) if state and state.pending else None,
        }, 200 if ok else 503
    except Exception:
        logging.getLogger(__name__).exception("Readiness probe failed")
        return {"status": "unavailable"}, 503


async def version():
    from oip import __version__

    sha = os.getenv("OIP_SHA")
    if not sha or sha == "unknown":
        import subprocess

        from oip.config import ROOT

        def local_sha():
            try:
                return subprocess.check_output(
                    ["git", "-c", "safe.directory=*", "rev-parse", "HEAD"],
                    cwd=ROOT,
                    timeout=2,
                    stderr=subprocess.DEVNULL,
                    text=True,
                ).strip()
            except (OSError, subprocess.SubprocessError):
                return "unknown"

        sha = await asyncio.to_thread(local_sha)
    return {"version": __version__, "sha": sha}
