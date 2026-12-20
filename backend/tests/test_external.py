"""Optional integration check. Never print or persist external results in this tree."""

import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest
from oip.config import ROOT
from oip.strategy import validate_strategy


@pytest.mark.parametrize("kind", ["time", "cross"])
def test_external_defaults(kind, external_market, tmp_path):
    market, official, reference = external_market
    if not market or not (Path(market) / "CN_index/sh.000300.csv").is_file():
        pytest.skip("No external market configured")
    if not official:
        pytest.skip("Set OIP_OFFICIAL_DIR to enable native reproduction")
    sources = [
        p
        for p in Path(official).parent.glob("strategy_*.py")
        if validate_strategy(p)[1]["kind"] == kind
    ]
    assert len(sources) == 1
    assert not tmp_path.resolve().is_relative_to(ROOT)
    start = "2020-01-01" if kind == "cross" else "2024-01-01"
    env = {
        **os.environ,
        "OIP_DATA_DIR": market,
        "OIP_STRATEGY_DIR": str(tmp_path / "output"),
        "OIP_CACHE_DIR": str(tmp_path / "cache"),
        "PYTHONHASHSEED": "0",
    }
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "oip.cli",
            "backtest",
            "--strategy",
            str(sources[0]),
            "--start",
            start,
            "--end",
            "2025-12-31",
        ],
        check=False,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=float(os.getenv("OIP_TIMEOUT", "900")),
    )
    assert result.returncode == 0
    (output,) = (tmp_path / "output").rglob("metrics_df.csv")
    metrics = pd.read_csv(output, index_col=0)
    assert not metrics.empty
    if reference:
        expected = pd.read_csv(Path(reference) / f"{kind}.csv", index_col=0)
        try:
            pd.testing.assert_frame_equal(
                metrics, expected, check_exact=False, rtol=1e-10, atol=1e-10
            )
        except AssertionError:
            pytest.fail("External metrics differ from the reference", pytrace=False)
