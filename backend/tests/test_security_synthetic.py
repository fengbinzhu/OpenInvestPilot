"""Synthetic inputs only, except explicitly enabled static template validation."""

from pathlib import Path

import pytest
from oip.db import Job, Session
from oip.editing import validate_edit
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
    code = "import numpy as np\nimport numpy as other\nimport pandas as pd\nimport akquant as aq\n### EDIT START\nx = np.mean(np.arange(4))\n### EDIT END"
    validate_edit(code, code)
    with pytest.raises(ValueError, match="Line 6"):
        validate_edit(code, code.replace("x = np.mean(np.arange(4))", text))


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
