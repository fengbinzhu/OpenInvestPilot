import asyncio
import logging
import os
from datetime import timedelta

from sqlalchemy import delete, func, select

from oip.api.handlers import digest
from oip.backup_status import backup_health
from oip.db import AuthAttempt, DailyState, Session, now
from oip.market import publication_status


async def limited(route, client):
    """Count recent attempts in the database, so all API processes share one limit."""
    key = digest(f"{route} {client}")  # The address itself is not stored
    since = now() - timedelta(seconds=60)
    async with Session.begin() as db:
        old = select(AuthAttempt.id).where(AuthAttempt.created <= since).limit(500)
        if ids := (await db.scalars(old)).all():
            await db.execute(delete(AuthAttempt).where(AuthAttempt.id.in_(ids)))
    async with Session.begin() as db:
        attempt = AuthAttempt(key=key)
        db.add(attempt)
    async with Session.begin() as db:
        count = await db.scalar(
            select(func.count()).where(
                AuthAttempt.key == key, AuthAttempt.created > since
            )
        )
        if count <= int(os.getenv("OIP_AUTH_LIMIT", "30")):
            return False
        # A refused attempt does not extend the wait.
        await db.execute(delete(AuthAttempt).where(AuthAttempt.id == attempt.id))
        return True


def chart_status(asof):
    try:
        from oip.charts import chart_dir, overview, projections, store

        directory = chart_dir()
        current = store.current(directory, asof, probe=True)
        day = current["asof"]
        _, doc = projections.find(directory / "overview", current)
        if day == asof and (
            not doc or not overview.ready(directory / "overview", doc, current)
        ):
            return {"status": "behind", "asof": day}
        return {"status": "ready" if day == asof else "behind", "asof": day}
    except (OSError, ValueError, KeyError, TypeError):
        return {"status": "unavailable", "asof": None}


async def health():
    try:
        async with Session() as db:
            state = await db.get(DailyState, 1)
        market = await asyncio.to_thread(publication_status)
        asof = state.asof.isoformat() if state and state.asof else None
        ok = bool(
            market.last and (not asof or (asof in market.dates and asof <= market.last))
        )
        charts = {}
        if os.getenv("OIP_BACKUP_STATUS"):
            charts["backup"] = await asyncio.to_thread(backup_health)
        if os.getenv("OIP_CHART_DIR"):
            charts["charts"] = await asyncio.to_thread(chart_status, asof)
        return {
            **charts,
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
