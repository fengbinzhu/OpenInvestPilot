"""Run a populated, multi-batch UID migration in each supported database."""

import sqlalchemy as sa
from oip.db import DeviceSession, IssuedUID, User, engine, now
from test_account_migration_synthetic import migrate


async def test_uid_backfill_preserves_keys_roles_and_guests_across_downgrade():
    users = sa.table(
        "users",
        *(sa.column(k) for k in ("id", "username", "password_hash", "is_admin")),
    )
    rows = [
        {
            "id": f"fixture-{i:04}",
            "username": f"synthetic{i}",
            "password_hash": "",
            "is_admin": i == 0,
        }
        for i in range(1003)
    ]
    rows.append(
        {
            "id": "guest-fixture",
            "username": "visitor",
            "password_hash": "",
            "is_admin": False,
        }
    )
    await migrate("downgrade", "9a41d13ffba0")
    try:
        async with engine.begin() as db:
            await db.execute(users.insert(), rows)
            await db.execute(
                DeviceSession.__table__.insert().values(
                    user_id=rows[0]["id"],
                    token_hash="sample",
                    expires=now(),
                    admin_at_login=True,
                )
            )
        for phase in range(2):
            await migrate("upgrade", "head")
            await migrate("check")
            async with engine.connect() as db:
                people = dict(
                    (
                        await db.execute(
                            sa.select(User.id, User.public_id).order_by(User.id)
                        )
                    ).all()
                )
                assert people.pop("guest-fixture") is None
                assert list(people) == [r["id"] for r in rows[:-1]]
                ids = list(people.values())
                assert len(set(ids)) == len(ids) and all(
                    10_000_000 <= v < 100_000_000 for v in ids
                )
                assert ids != sorted(ids)
                assert set(await db.scalars(sa.select(IssuedUID.public_id))) == set(ids)
                admin = await db.execute(
                    sa.select(User.id, User.is_admin).join(DeviceSession)
                )
                assert admin.one() == (rows[0]["id"], True)
            if not phase:
                await migrate("downgrade", "9a41d13ffba0")
                async with engine.connect() as db:
                    columns = await db.run_sync(
                        lambda c: sa.inspect(c).get_columns("users")
                    )
                    assert "public_id" not in {c["name"] for c in columns}
                    assert set(await db.scalars(sa.select(users.c.id))) == {
                        r["id"] for r in rows
                    }
    finally:
        await migrate("upgrade", "head")
