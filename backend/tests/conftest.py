"""Use a disposable database and a separate synthetic fixture tree."""

import os
import secrets
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

temp = TemporaryDirectory()
root = Path(temp.name)
os.environ.update(
    DATABASE_URL=os.getenv(
        "OIP_TEST_DATABASE_URL", f"sqlite+aiosqlite:///{root.as_posix()}/test.db"
    ),
    OIP_SECRET_KEY=secrets.token_hex(32),
    OIP_COOKIE_SECURE="0",
    OIP_DATA_DIR=str(root / "synthetic"),
    OIP_STRATEGY_DIR=str(root / "projects"),
    OIP_COLUMNS="{}",
    OIP_SLIPPAGE_BPS="5",
    OIP_BENCHMARK="000852",
)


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
    subprocess.run([sys.executable, "scripts/seed_official.py"], cwd=ROOT, check=True)
    yield
    temp.cleanup()


@pytest.fixture(autouse=True)
async def dispose():
    from oip.db import engine

    yield
    await engine.dispose()
