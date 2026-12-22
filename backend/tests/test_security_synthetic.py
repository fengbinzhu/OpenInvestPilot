"""Synthetic inputs only, except explicitly enabled static template validation."""

from pathlib import Path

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
        "import akquant as aq\nclass A(aq.Strategy):\n  def on_bar(self, bar):\n"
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
    code = (
        "\nimport akquant as aq\nclass A(aq.Strategy):\n  def on_bar(self, bar): pass\n"
    )
    check_code(code)
    with pytest.raises(ValueError, match=f"^Line {line}: |^Line {line + 2}: Only"):
        check_code(text + code)


def test_allowed_layout():
    code = """\ufeff'Notes'
from typing import Any
from math import sqrt
import numpy as np
from akquant import Strategy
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


def test_external_templates(external_market):
    if not external_market[1]:
        pytest.skip("Set OIP_OFFICIAL_DIR to validate external templates")
    root = Path(external_market[1])
    paths = sorted(root.parent.glob("strategy_*.py")) + sorted(root.glob("*/*.py"))
    assert len(paths) == 12
    for path in paths:
        validate_strategy(path)


async def test_worker_redaction(tmp_path, monkeypatch):
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    async with client() as a:
        await admin(await register(a))
        path = "/api/strategies/trend"
        await a.patch(path + "/profile", json={"code_public": True})
        clone = (await a.post(path + "/copy")).json()
        await a.patch(path + "/profile", json={"code_public": False})
        url = "/api/versions/" + clone["version_id"]
        code = (await a.get(url + "/code")).json()["code"]
        marker = "synthetic_private_marker"
        code = code.replace(
            "window = self.params",
            f"raise ValueError('{marker}')\n        window = self.params",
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
