"""Directory payloads, per-user validators and immutable result cache."""

import json
from datetime import date, timedelta

from oip.api import previews
from oip.config import strategy_dir
from oip.db import Close, Project, Session, Shared, Version
from sqlalchemy import select
from test_api import client, register


def points():
    return [
        {
            "date": (date(2025, 1, 1) + timedelta(days=i)).isoformat(),
            "nav": i + 1,
            "benchmark": 1.0,
            "private": "omitted",
        }
        for i in range(600)
    ]


def test_bounded_sample():
    full = points()
    result = previews.sample(full, full[420]["date"], "2025-12-31")
    assert 116 <= len(result) <= 120
    assert all(set(row) == {"date", "nav", "benchmark"} for row in result)
    assert [row["nav"] for row in result] == sorted({r["nav"] for r in result})
    assert result[0]["nav"] == 1 and result[-1]["nav"] == 421
    assert {365, 366} <= {r["nav"] for r in result}
    assert not previews.sample(full, "2024-01-01", None)
    assert len(previews.sample(full[:120], None, None)) == 120


async def test_directory_revalidates_after_each_change(monkeypatch):
    url = "/api/strategies"
    full = points()
    ref = "sample-directory"
    folder = strategy_dir() / ref
    folder.mkdir(exist_ok=True)
    (folder / "curve.json").write_text(json.dumps(full))
    async with Session.begin() as db:
        project = await db.get(Project, "trend")
        project.hidden = False
        version = await db.scalar(
            select(Version).where(Version.strategy_id == project.id)
        )
        vid = version.id
        version.locked = True
        project.code_public = False
        for index in [1, 2]:
            db.add(
                Close(
                    id=f"test-close-{index}",
                    version_id=vid,
                    day=date(2026, 1, 30),
                    series_ref=ref,
                    cash=1.0,
                    metrics={"oos_start": "2025-12-31", "full": {"cumulative": 1}},
                    signal={"items": []},
                    snapshot={"start": full[0]["date"], "engine": {}},
                )
            )
        await db.flush()
        db.add(Shared(version_id=vid, close_id="test-close-1"))

    def prior(r):
        return {"If-None-Match": r.headers["etag"]}

    calls = []
    old = previews.published

    def counted(row):
        calls.append(1)
        return old(row)

    monkeypatch.setattr(previews, "published", counted)
    async with client() as a, client() as b, client() as guest:
        await register(a)
        await register(b)
        first = await guest.get(url)
        assert "private" in first.headers["cache-control"]
        assert "no-cache" in first.headers["cache-control"]
        assert "cookie" in first.headers["vary"].lower()
        row = first.json()[0]
        assert not row["readable"] and not row["following"] and not row["mine"]
        assert not {"note", "limits", "how_it_works", "params"} & row.keys()
        assert "engine" not in row["shared"]["snapshot"]
        assert not {"signal", "trades", "positions"} & row["shared"].keys()
        assert len(row["shared"]["curve"]) <= 120
        assert row["shared"]["curve"][-1]["date"] == "2026-01-30"
        repeat = await guest.get(url, headers=prior(first))
        assert repeat.status_code == 304 and not repeat.content and len(calls) == 1
        mine = await a.get(url, headers=prior(first))
        assert mine.status_code == 200
        assert (
            await a.post(url + "/trend/follow", json={"following": True})
        ).status_code == 200
        followed = await a.get(url, headers=prior(mine))
        assert followed.status_code == 200 and followed.json()[0]["following"]
        assert "signal" in (await a.get(url + "?signals=true")).json()[0]["shared"]
        other = await b.get(url + "?signals=true", headers=prior(followed))
        assert other.status_code == 200 and not other.json()[0]["following"]
        assert "signal" not in other.json()[0]["shared"]
        cloned = (await a.post(url + "/rotation/copy")).json()
        owned = await a.get(url, headers=prior(followed))
        assert any(v["id"] == cloned["id"] and v["mine"] for v in owned.json())
        assert not any(
            v["mine"] for v in (await b.get(url, headers=prior(owned))).json()
        )
        async with Session.begin() as db:
            (await db.get(Project, "trend")).name = "Renamed"
        renamed = await guest.get(url, headers=prior(first))
        assert renamed.status_code == 200 and renamed.json()[0]["name"] == "Renamed"
        async with Session.begin() as db:
            (await db.get(Version, vid)).locked = False
            (await db.get(Project, "trend")).code_public = True
        allowed = await guest.get(url, headers=prior(renamed))
        assert allowed.status_code == 200 and allowed.json()[0]["readable"]
        assert len(calls) == 1
        async with Session.begin() as db:
            (await db.get(Shared, vid)).close_id = "test-close-2"
        republished = await guest.get(url, headers=prior(allowed))
        assert republished.status_code == 200 and len(calls) == 2
        async with Session.begin() as db:
            (await db.get(Project, "trend")).hidden = True
        hidden = await guest.get(url, headers=prior(republished))
        assert hidden.status_code == 200 and not hidden.json()
        daily = await guest.get("/api/daily")
        assert (await guest.get("/api/daily", headers=prior(daily))).status_code == 304
