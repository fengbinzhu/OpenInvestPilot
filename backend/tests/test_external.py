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


@pytest.mark.parametrize("kind", ["time", "cross"])
async def test_external_paper_daily(kind, external_market, tmp_path, monkeypatch):
    """Use independent, fixed-seed processes for a replay and a one-shot account."""
    import json
    import shutil
    from datetime import date

    from oip.daily import Batch
    from oip.db import Version
    from oip.market import Market
    from oip.series import read
    from oip.strategy import fingerprint

    market, official, _ = external_market
    if (
        not market
        or not official
        or not (Path(market) / "CN_index/sh.000300.csv").is_file()
    ):
        pytest.skip("No external market configured")
    assert not tmp_path.resolve().is_relative_to(ROOT)
    (source,) = [
        p
        for p in Path(official).parent.glob("strategy_*.py")
        if validate_strategy(p)[1]["kind"] == kind
    ]
    path = tmp_path / "account"
    path.mkdir()
    shutil.copyfile(source, path / "strategy.py")
    monkeypatch.setenv("OIP_DATA_DIR", market)
    monkeypatch.setenv("OIP_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("OIP_STRATEGY_DIR", str(tmp_path))
    v = Version(id=kind, digest=fingerprint(path), code_ref=path.name, params={})
    start, end = "2025-07-01", "2025-12-31"
    days, gaps = Market().inspect(start, end)
    assert days and not gaps
    batch = Batch(end, Market().identity())
    plan = (v, start, 1000000.0, "test")
    results = []
    for day in days:
        closes = {}
        await batch.project([plan], date.fromisoformat(day), closes, [])
        results.append(next(iter(closes.values())))
    ref = results[-1].series_ref

    def direct(until):
        args = {
            "path": str(path),
            "start": start,
            "end": until,
            "daily": True,
            "job_id": "check-" + until,
        }
        subprocess.run(
            [sys.executable, "-m", "oip.worker", "--child"],
            input=json.dumps(args).encode(),
            check=True,
            env={**os.environ, "PYTHONHASHSEED": "0"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=900,
        )
        return "account/runs/check-" + until

    other = direct(end)
    for name in ("trades", "curve", "positions", "ledger"):
        if read(other, name) != read(ref, name):
            pytest.fail(f"External {name} differed", pytrace=False)
    if read(other, "metrics") != results[-1].metrics:
        pytest.fail("External portfolio metrics differed", pytrace=False)
    # Stop independently before future bars to check causal order reconstruction.
    mid = days[len(days) // 2]
    shorter = direct(mid)
    if read(shorter, "metrics") != results[len(days) // 2].metrics:
        pytest.fail("External daily metrics differed at cutoff", pytrace=False)
    if read(shorter, "ledger")[mid] != read(ref, "ledger")[mid]:
        pytest.fail("External signal differed at the cutoff", pytrace=False)
