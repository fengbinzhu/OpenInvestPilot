"""The preview trial is opt-in. Public catalogue access remains anonymous."""

import pytest
from oip.db import Session, User
from sqlalchemy import func, select
from test_api import client, register


async def visitors():
    async with Session() as db:
        return await db.scalar(
            select(func.count()).select_from(User).where(User.id.like("guest-%"))
        )


@pytest.mark.parametrize("value", [None, "0", "true", "2"])
async def test_guest_disabled_by_default(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("OIP_GUEST_ENABLED", raising=False)
    else:
        monkeypatch.setenv("OIP_GUEST_ENABLED", value)
    before = await visitors()
    async with client() as c:
        assert (await c.get("/api/daily")).json()["guest_enabled"] is False
        assert (await c.get("/api/strategies")).status_code == 200
        assert (await c.get("/api/strategies/trend")).status_code == 200
        trial = await c.post("/api/auth/guest")
        assert trial.status_code == 404 and "set-cookie" not in trial.headers
        assert (await c.get("/api/me")).status_code == 401
        assert (await c.get("/api/portfolio")).status_code == 401
    assert await visitors() == before


async def test_disabling_trial_denies_existing_guest_but_keeps_regular_login(
    monkeypatch,
):
    monkeypatch.setenv("OIP_GUEST_ENABLED", "1")
    count = await visitors()
    async with client() as g, client() as c:
        await register(c)
        assert (await g.get("/api/daily")).json()["guest_enabled"] is True
        assert (await g.post("/api/auth/guest")).status_code == 201
        assert (await g.get("/api/me")).json()["guest"] is True
        assert (await g.get("/api/papers")).status_code == 200
        assert (await g.post("/api/auth/guest")).status_code == 200
        assert await visitors() == count + 1
        monkeypatch.setenv("OIP_GUEST_ENABLED", "0")
        assert (await g.get("/api/daily")).json()["guest_enabled"] is False
        assert (await g.get("/api/strategies")).status_code == 200
        assert (await g.get("/api/me")).status_code == 401
        assert (await g.get("/api/papers")).status_code == 401
        assert (await g.post("/api/auth/guest")).status_code == 404
        assert (await c.get("/api/me")).status_code == 200
        assert (await c.get("/api/papers")).status_code == 200
        assert (await c.post("/api/auth/guest")).status_code == 404
        assert await visitors() == count + 1
