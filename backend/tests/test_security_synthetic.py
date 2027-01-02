"""Synthetic inputs only, except explicitly enabled static template validation."""

import pytest
from oip.db import Job, Session
from oip.editing import check_code
from oip.strategy import validate_strategy
from oip.worker import once
from test_api import client, inputs, register
from test_studio_synthetic import admin


@pytest.mark.parametrize(
    "text",
    [
        "np.genfromtxt('synthetic')",
        "np.fromregex('synthetic')",
        "np.ctypeslib.load_library('synthetic')",
        "aq.pd.read_csv('synthetic')",
        "pd.read_csv('synthetic')",
        "np.linalg.norm(x)",
        "np.lib",
        "alias = np",
        "getattr(np,'mean')",
        "np.mean.extra",
        "other.genfromtxt('synthetic')",
    ],
)
def test_modules(text):
    code = (
        "import numpy as np\nimport numpy as other\nimport pandas as pd\n"
        "import aqtrader as aq\nclass A(aq.Strategy):\n  def on_bar(self, bar):\n"
        "    x = np.mean(np.arange(4))\n"
    )
    assert check_code(code) == ("time", 6)
    with pytest.raises(ValueError, match="Line 7"):
        check_code(code.replace("x = np.mean(np.arange(4))", text))


@pytest.mark.parametrize(
    "line, text",
    [
        (1, "import os"),
        (1, "import numpy.lib as np"),
        (1, "from numpy import genfromtxt"),
        (1, "from typing import sys as t"),
        (1, "from . import x"),
        (2, "import numpy as m\nfrom math import sqrt as m"),
        (1, "print('synthetic')"),
        (1, "for i in range(3): pass"),
        (1, "class B: pass"),
        (1, "x = open('synthetic')"),
        (1, "def helper(): return ().__class__"),
        (2, "def helper():\n  import os"),
        (2, "def helper():\n  class C: pass"),
        (1, "def __getattr__(name): pass"),
        (1, "x = __builtins__"),
    ],
)
def test_whole_file(line, text):
    """Lines outside the old EDIT markers follow the same rules."""
    code = "\nimport aqtrader as aq\nclass A(aq.Strategy):\n  def on_bar(self, bar): pass\n"
    check_code(code)
    with pytest.raises(ValueError, match=f"^Line {line}: |^Line {line + 2}: Only"):
        check_code(text + code)


def test_allowed_layout():
    code = """\ufeff'Notes'
from typing import Any
from math import sqrt
import numpy as np
from aqtrader import Strategy
SIZE: int = 100
def spread(x: np.ndarray) -> float:
    return sqrt(np.var(x))
class A(Strategy):
    def __init__(self) -> None:
        super().__init__()
        self._last: Any = None
    def _pick(self):
        return self._last
    def on_cross_section(self, trading_date, timestamp):
        return self._pick()
"""
    assert check_code(code) == ("cross", 15)
    for bad in ("self._engine", "self.__dict__", "super().__class__"):
        with pytest.raises(ValueError, match="Line 16: Forbidden attribute"):
            check_code(code.replace("self._pick()", bad))
    with pytest.raises(ValueError, match="Line 9: One class"):
        check_code(code.replace("A(Strategy)", "A(Strategy, metaclass=type)"))


def test_external_templates(external_market, tmp_path):
    from oip.library import stage_library

    entries = stage_library(tmp_path)
    assert len(entries) == 28
    assert {meta["market"] for _, meta in entries} == {"AShare", "AShareETF"}
    for path, meta in entries:
        assert validate_strategy(path)[1] == meta


async def test_worker_redaction(tmp_path, monkeypatch):
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    async with client() as a:
        await admin(a, await register(a))
        path = "/api/strategies/trend"
        await a.patch(path + "/profile", json={"code_public": True})
        clone = (await a.post(path + "/copy")).json()
        await a.patch(path + "/profile", json={"code_public": False})
        url = "/api/versions/" + clone["version_id"]
        code = (await a.get(url + "/code")).json()["code"]
        marker = "synthetic_private_marker"
        code = code.replace(
            "prices = self.history",
            f"raise ValueError('{marker}')\n        prices = self.history",
        )
        saved = (
            await a.post(
                url + "/edit", json={"code": code, "note": "Synthetic failure"}
            )
        ).json()
        result = (await a.post("/api/backtests", json=inputs(saved))).json()
        assert await once()
        url = "/api/backtests/" + result["id"]
        status = await a.get(url)
        assert status.json()["status"] == "failed"
        assert (
            marker not in status.text
            and marker not in (await a.get(url + "/result")).text
        )
        async with Session() as db:
            message = (await db.get(Job, result["id"])).error
            assert (
                marker not in message
                and message.startswith("Line ")
                and "Error" in message
            )
        assert not list(tmp_path.glob("oip-job-*"))
