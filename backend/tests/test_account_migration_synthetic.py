"""Exercise both directions on the disposable database selected by conftest."""

import asyncio
import subprocess
import sys
from datetime import timedelta

from oip.config import ROOT
from oip.db import Alert, DeviceSession, Project, User, engine, now
from sqlalchemy import DateTime, column, insert, select, table


async def migrate(*args):
    await engine.dispose()
    await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", *args],
        cwd=ROOT,
        check=True,
    )


async def test_account_upgrade_downgrade_upgrade():
    previous = "e71c3b5269af"
    # Use only columns present on that historical revision, without ORM defaults.
    old_users = table(
        "users",
        column("id"),
        column("username"),
        column("password_hash"),
        column("alerts"),
    )
    old_sessions = table(
        "sessions", column("token_hash"), column("user_id"), column("expires", DateTime)
    )
    await migrate("downgrade", previous)
    try:
        async with engine.begin() as db:
            project = await db.scalar(select(Project.id).limit(1))
            await db.execute(
                insert(old_users).values(
                    id="prior", username="prior", password_hash="", alerts=False
                )
            )
            await db.execute(
                insert(old_sessions).values(
                    token_hash="original",
                    user_id="prior",
                    expires=now() + timedelta(days=1),
                )
            )
            await db.execute(
                insert(Alert).values(
                    owner="prior",
                    key="keep",
                    kind="rebalance",
                    strategy_id=project,
                    data={"day": "2025-03-27"},
                )
            )

        async def existing():
            async with engine.connect() as db:
                return [
                    (await db.execute(query)).all()
                    for query in (
                        select(
                            User.id,
                            User.username,
                            User.nickname,
                            User.password_hash,
                            User.alerts,
                        ),
                        select(old_sessions),
                        select(Alert.__table__),
                    )
                ]

        before = await existing()
        await migrate("upgrade", "head")
        assert await existing() == before
        async with engine.begin() as db:
            assert not (
                await db.execute(
                    select(DeviceSession.admin_at_login).filter_by(
                        token_hash="original"
                    )
                )
            ).scalar_one()
            fields = select(
                User.email,
                User.email_verified,
                User.mail_language,
                User.mail_subscription,
            )
            assert (await db.execute(fields.where(User.id == "prior"))).one() == (
                None,
            ) * 4
            await db.execute(
                User.__table__.update()
                .where(User.id == "prior")
                .values(email="prior@example.test", email_verified=now())
            )
        await migrate("downgrade", previous)
        assert await existing() == before
    finally:
        await migrate("upgrade", "head")
    assert await existing() == before
    await migrate("check")
