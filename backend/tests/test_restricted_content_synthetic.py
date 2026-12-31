"""The secondary copy check must distinguish independent snippets from whole files."""

import pytest
from oip.api.chat import template
from oip.config import strategy_dir
from oip.db import Session, Version
from oip.permissions import contains_locked, protected
from sqlalchemy import select
from test_api import client, register

FIRST = "(high + low) / 2"
NESTED = f"({FIRST}) - open"
OTHER = "(high - open) * 1.01"
LONG = "(close + low + high + open) / 4 - ((high + low) / 2 + (close + open) / 2) / 2"


def planted(*expressions):
    factors = ",\n".join(f"        FactorSpec(expr={expr!r})" for expr in expressions)
    return f"""from aqtrader import Strategy, FactorSpec
class Planted(Strategy):
    factors = (
{factors},
    )

    def on_rebalance(self, dt):
        pass
"""


@pytest.fixture
def sources(tmp_path, monkeypatch):
    monkeypatch.setenv("OIP_STRATEGY_DIR", str(tmp_path / "examples"))
    for key, exprs in (
        ("one", (FIRST, NESTED, OTHER, LONG)),
        ("two", ("close / open - 1",)),
    ):
        path = strategy_dir() / key / "strategy.py"
        path.parent.mkdir(parents=True)
        path.write_text(planted(*exprs))
    return [("one", "demo1"), ("two", "demo2")]


def test_short_common_fragments_and_full_copy(sources):
    assert not contains_locked(sources, [FIRST])
    assert not contains_locked(sources, [FIRST] * 5)
    assert not contains_locked(sources, [NESTED])
    assert not contains_locked(sources, [FIRST, "close / open - 1"])
    assert not contains_locked(sources, [template("trend"), template("rotation")])
    assert contains_locked(sources, [FIRST, OTHER])
    assert contains_locked(sources, [LONG])
    full = planted(FIRST, NESTED, OTHER, LONG)
    assert contains_locked(sources, [full])
    assert contains_locked(
        sources,
        [full.replace("Planted", "NewName").replace("'", '"').replace(" ", "  ")],
    )
    assert contains_locked(sources, [planted("close / open - 1")])
    assert contains_locked([("missing", "demo")], [FIRST])


async def test_draft_and_protected_permission(sources):
    async with Session.begin() as db:
        version = await db.scalar(select(Version).where(Version.strategy_id == "trend"))
        version.locked = True
        version.code_ref = "one"
        await db.flush()
        assert not await protected(db, "Discuss", FIRST)
        assert await protected(db, FIRST, OTHER)
    async with client() as c:
        await register(c)

        async def submit(code):
            return await c.post(
                "/api/strategies", json={"name": "New synthetic draft", "code": code}
            )

        assert (
            await submit(planted(FIRST).replace("Planted", "Independent"))
        ).status_code == 201
        assert (await submit(planted(FIRST, NESTED, OTHER, LONG))).status_code == 403
        assert (
            await submit(planted(FIRST, OTHER).replace("Planted", "Other"))
        ).status_code == 403
