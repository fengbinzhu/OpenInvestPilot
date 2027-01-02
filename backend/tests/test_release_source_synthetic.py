"""Only disposable planted sources are released during this test."""

from oip.config import strategy_dir
from oip.db import Job, Session, User, Version
from oip.permissions import protected
from sqlalchemy import select, update
from test_api import client, register, relogin
from test_locked_synthetic import CODE, NOTE, URL, install, no_model, safe


async def test_explicit_release_is_version_scoped_and_irreversible(
    tmp_path, monkeypatch
):
    key = await install(tmp_path, monkeypatch)
    release = URL + "/release-source"
    code = f"/api/versions/{key}/code"
    confirm = {"version_id": key, "confirm": True}
    async with client() as guest, client() as member, client() as admin:
        who = await register(admin)
        user = await register(member)
        async with Session.begin() as db:
            await db.execute(
                update(User)
                .where(User.username == who["username"])
                .values(is_admin=True)
            )
            owner = await db.scalar(
                select(User.id).where(User.username == user["username"])
            )
            row = await db.get(Version, key)
            folder = strategy_dir() / row.code_ref
            (folder / "private_module.py").write_text("private_helper_only = 42")
            job = Job(
                owner=owner,
                version_id=key,
                inputs={"params": {"private": NOTE}},
                status="failed",
                error=NOTE,
            )
            db.add(job)
            await db.flush()
            jid = job.id
            assert await protected(db, CODE)
        await relogin(admin, who)

        assert (await guest.post(release, json=confirm)).status_code == 401
        assert (await member.post(release, json=confirm)).status_code == 403
        assert (await admin.post(release, json={"version_id": key})).status_code == 400
        assert (
            await admin.post(release, json=dict(confirm, confirm=False))
        ).status_code == 400
        assert (
            await admin.post(release, json=dict(confirm, version_id="stale"))
        ).status_code == 409
        assert (
            await admin.patch(URL + "/profile", json={"code_public": True})
        ).status_code == 403
        assert (await member.get(code)).status_code == 404
        assert (await member.post(URL + "/copy")).status_code == 404
        await no_model(member, key)
        for route in [
            "/strategies",
            "/backtests",
            "/tasks?state=finished",
            "/backtests/" + jid,
            "/backtests/" + jid + "/result",
            "/comparison?items=b:" + jid + ",s:locked_demo",
        ]:
            safe((await member.get("/api" + route)).text)
        before = await member.get("/api/strategies")
        for _ in range(2):
            assert (await admin.post(release, json=confirm)).status_code == 200
        assert (
            await admin.patch(URL + "/profile", json={"code_public": False})
        ).status_code == 403
        after = await member.get(
            "/api/strategies", headers={"If-None-Match": before.headers["etag"]}
        )
        assert after.status_code == 200
        item = next(v for v in after.json() if v["id"] == "locked_demo")
        assert item["code_public"] and item["readable"] and item["can_copy"]
        assert not item["ai_allowed"]
        safe(after.text)
        for c in (member, guest):
            response = await c.get(code)
            assert response.status_code == 200 and response.json() == {
                "code": CODE,
                "editable": False,
            }
            assert "no-store" in response.headers["cache-control"]
            assert (await c.get(code + "/private_module.py")).status_code == 404
        await no_model(admin, key)
        clone = (await member.post(URL + "/copy")).json()
        assert clone["mine"] and not clone["locked"] and not clone["code_public"]
        path = "/api/versions/" + clone["version_id"] + "/code"
        assert (await member.get(path)).json()["editable"]
        assert (await guest.get(path)).status_code == 404
        async with Session.begin() as db:
            version = await db.get(Version, clone["version_id"])
            assert not (
                strategy_dir() / version.code_ref / "private_module.py"
            ).exists()
            assert not version.source_released
            assert not await protected(db, CODE)
            next_version = Version(
                strategy_id="locked_demo",
                revision=2,
                locked=True,
                restricted=True,
                code_ref=version.code_ref,
                digest=version.digest,
                pool=[],
                params={},
                limits={},
            )
            db.add(next_version)
            await db.flush()
            next_id = next_version.id
            assert await protected(db, CODE)
        assert not (await member.get(URL)).json()["code_public"]
        assert (await member.get(f"/api/versions/{next_id}/code")).status_code == 404
        assert (await member.get(code)).status_code == 200
        assert (await admin.post(release, json=confirm)).status_code == 409
