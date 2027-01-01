"""Use a disposable database and a separate synthetic fixture tree."""

import asyncio
import os
import secrets
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

_external = tuple(
    os.getenv(k) for k in ("OIP_DATA_DIR", "OIP_LIBRARY_ROOT", "OIP_ENGINE_DIR")
)


@pytest.fixture
def external_market(monkeypatch):
    if not all(_external):
        pytest.skip(
            "Set OIP_ENGINE_DIR, OIP_DATA_DIR and OIP_LIBRARY_ROOT for real feeds"
        )
    for k, v in zip(
        ("OIP_DATA_DIR", "OIP_LIBRARY_ROOT", "OIP_ENGINE_DIR"), _external, strict=True
    ):
        monkeypatch.setenv(k, v)
    return _external


temp = TemporaryDirectory()
root = Path(temp.name)
(root / "synthetic").mkdir()
os.environ.update(
    # A configured deployment host must never override this disposable database.
    OIP_DB_HOST="",
    DATABASE_URL=os.getenv(
        "OIP_TEST_DATABASE_URL", f"sqlite+aiosqlite:///{root.as_posix()}/test.db"
    ),
    OIP_SECRET_KEY=secrets.token_hex(32),
    OIP_COOKIE_SECURE="0",
    OIP_DATA_DIR=str(root / "synthetic"),
    OIP_STRATEGY_DIR=str(root / "projects"),
    OIP_COLUMNS="{}",
    OIP_SLIPPAGE_BPS="",
    OIP_USD_CNY="1",
    OIP_CACHE_DIR=str(root / "cache"),
    OIP_OFFICIAL_DIR="",
    OIP_LIBRARY_ROOT="",
    OIP_CHART_DIR="",
    OIP_AI_URL="",
    OIP_AI_MODELS="",
    OIP_AI_VAULT_KEY="",
    OIP_AI_CREDITS_ENABLED="0",
    OIP_AI_INITIAL_CREDITS="2000",
    OIP_AI_TOKENS_PER_CREDIT="10",
    OIP_AI_SITE_DAILY="0",
    OIP_AI_KEY="",
    OIP_AI_MODEL="",
    OIP_PROFILE_DIR="",
    OIP_ASOF="",
    OIP_DAILY_WORKERS="2",
    OIP_AUTH_LIMIT="300",
    OIP_ENV="test",
    OIP_TEST_USERNAME_REGISTRATION="0",
    OIP_CHILD="1",
    OIP_MAIL_HOST="",
    OIP_MAIL_DAILY="500",
    OIP_TURNSTILE_SITE="",
    OIP_TURNSTILE_SECRET="",
    OIP_LOG_DIR=str(root / "logs"),
    OIP_GENERATOR_CMD="",
    OIP_DISPATCH="local",
)


@pytest.fixture
def example_investable():
    # Adjusted-mode synthetic fills allow fractional quantities. Reserve the
    # test market's cash margin, commission and percentage slippage in advance.
    margin, commission, slippage = 0.0005, 0.0005, 0.0005
    return 10_000_000 * (1 - (margin + commission + slippage))


@pytest.fixture(scope="session", autouse=True)
def setup():
    from oip.config import ROOT
    from oip.data.synthetic import generate

    generate(root / "synthetic")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            "backend/alembic.ini",
            "upgrade",
            "head",
        ],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(
        [sys.executable, "scripts/seed_official.py", "--fixtures"], cwd=ROOT, check=True
    )
    yield
    import logging

    # Windows cannot remove an open rotating log during fixture teardown.
    logger = logging.getLogger()
    for handler in logger.handlers[:]:
        if isinstance(handler, logging.FileHandler) and Path(
            handler.baseFilename
        ).is_relative_to(root):
            logger.removeHandler(handler)
            handler.close()
    temp.cleanup()


seeded = {}


@pytest.fixture(scope="module", autouse=True)
def fresh(setup):
    """Each file starts from the seeded tables. Published days never move backwards,
    so one file would otherwise decide which days the next one can still use."""
    from oip.db import Base, engine
    from sqlalchemy import text

    async def reset():
        tables = Base.metadata.sorted_tables
        async with engine.begin() as db:
            if not seeded:
                for t in tables:
                    rows = (await db.execute(t.select())).mappings()
                    seeded[t.name] = [dict(r) for r in rows]
                return
            # Versions and comments refer to rows of their own table.
            mysql = engine.dialect.name == "mysql"
            if mysql:
                await db.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
            for t in reversed(tables):
                await db.execute(t.delete())
            for t in tables:
                if seeded[t.name]:
                    await db.execute(t.insert(), seeded[t.name])
            if mysql:
                await db.execute(text("SET FOREIGN_KEY_CHECKS = 1"))

    async def run():
        await reset()
        await engine.dispose()

    asyncio.run(run())


@pytest.fixture(autouse=True)
async def dispose():
    from oip.db import engine

    yield
    await engine.dispose()
