"""Exercise the two engine revisions with populated jobs and historical results."""

import asyncio
import subprocess
import sys

import pytest
from oip.config import ROOT
from oip.db import Job, Result, Version, engine
from sqlalchemy import column, insert, select, table, update
from sqlalchemy.exc import IntegrityError, OperationalError
from test_account_migration_synthetic import migrate


async def test_engine_upgrade_and_legacy_result_roundtrip():
    previous = "042aa81b65c9"
    await migrate("downgrade", previous)
    try:
        async with engine.begin() as db:
            version = await db.scalar(select(Version.id).limit(1))
            assert version
            await db.execute(
                insert(
                    table(
                        "users",
                        column("id"),
                        column("username"),
                        column("password_hash"),
                    )
                ).values(id="fixture", username="fixture", password_hash="")
            )
            await db.execute(
                insert(Job).values(
                    id="archived",
                    owner="fixture",
                    version_id=version,
                    status="succeeded",
                    inputs={"params": {}},
                    snapshot={"data": "fixture"},
                )
            )
            await db.execute(
                insert(Result).values(
                    job_id="archived",
                    metrics={"sample": 1.25},
                    files={"curve": "sample"},
                )
            )

        async def history():
            async with engine.connect() as db:
                return (
                    await db.execute(
                        select(
                            Job.owner,
                            Job.version_id,
                            Job.status,
                            Job.snapshot,
                            Result.metrics,
                            Result.files,
                        )
                        .join(Result, Result.job_id == Job.id)
                        .where(Job.id == "archived")
                    )
                ).one()

        before = await history()
        await migrate("upgrade", "head")
        assert await history() == before
        async with engine.begin() as db:
            flags = select(
                Version.engine,
                Version.market,
                Version.universe,
                Version.benchmark,
                Version.locked,
            )
            assert (await db.execute(flags.where(Version.id == version))).one() == (
                "akquant",
                None,
                None,
                None,
                False,
            )
            await db.execute(
                insert(Job).values(
                    id="generated",
                    owner="fixture",
                    kind="generate",
                    version_id=None,
                    inputs={},
                    snapshot={},
                )
            )
        mysql = engine.dialect.name == "mysql"
        for kind in ("backtest", "evolve"):
            with pytest.raises(OperationalError if mysql else IntegrityError) as error:
                async with engine.begin() as db:
                    await db.execute(
                        insert(Job).values(
                            owner="fixture",
                            kind=kind,
                            version_id=None,
                            inputs={},
                            snapshot={},
                        )
                    )
            assert "version_required_for_execution" in str(error.value.orig)
            if mysql:
                assert error.value.orig.args[0] == 3819  # ER_CHECK_CONSTRAINT_VIOLATED
        await engine.dispose()
        guarded = await asyncio.to_thread(
            subprocess.run,
            [
                sys.executable,
                "-m",
                "alembic",
                "-c",
                "backend/alembic.ini",
                "downgrade",
                previous,
            ],
            cwd=ROOT,
            capture_output=True,
            check=False,
            timeout=60,
        )
        assert guarded.returncode != 0
        assert b"Archive generation jobs without an output" in guarded.stderr
        assert await history() == before
        async with engine.begin() as db:
            await db.execute(
                update(Job)
                .where(Job.id == "generated")
                .values(snapshot={"version_id": version})
            )
        await migrate("downgrade", previous)
        assert await history() == before
        async with engine.connect() as db:
            assert (
                await db.scalar(select(Job.version_id).where(Job.id == "generated"))
                == version
            )
    finally:
        await migrate("upgrade", "head")
    assert await history() == before
    await migrate("check")
