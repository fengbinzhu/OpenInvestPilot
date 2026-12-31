"""Optional site CLI and publishing checks. Keep real data out of test output."""

import json
import math
import os
import subprocess
import sys

import pandas as pd
import pytest
from oip.config import ROOT
from oip.engine.bundle import STANDARD_CASH
from oip.library import discover, stage_library
from oip.strategy import validate_strategy

# Both markets, with explicit instruments and index constituents.
EXTERNAL = ("csi300_5d", "equity_alpha_bond_defense", "single_broad_timing_510500")


@pytest.mark.parametrize("name", EXTERNAL)
def test_external_defaults(name, external_market, tmp_path):
    assert not tmp_path.resolve().is_relative_to(ROOT)
    source = discover()[name]
    staged = dict(stage_library(tmp_path))
    assert tmp_path / name in staged
    reference = json.loads((source.parent / "result/summary.json").read_bytes())
    env = {
        **os.environ,
        "OIP_STRATEGY_DIR": str(tmp_path / "output"),
        "OIP_CACHE_DIR": str(tmp_path / "cache"),
    }
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "oip.cli",
            "backtest",
            "--strategy",
            str(tmp_path / name),
            "--start",
            "2021-01-01",
            "--end",
            "2026-12-25",
        ],
        env=env,
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=900,
    )
    assert result.returncode == 0
    (output,) = (tmp_path / "output").rglob("metrics_df.csv")
    numbers = pd.read_csv(output, index_col=0)["value"]
    metrics = json.loads((output.parent / "metrics.json").read_bytes())
    expected = reference["metrics"]

    def same(a, b):
        return math.isclose(a, b, abs_tol=1e-10, rel_tol=1e-10)

    if (
        metrics["initial_cash"] != STANDARD_CASH
        or metrics["benchmark"] != reference["benchmark"]
        or not same(
            metrics["full"]["benchmark_return"], expected["benchmark_total_return"]
        )
        or not same(
            metrics["final_value"] / STANDARD_CASH,
            expected["final_equity"] / expected["initial_cash"],
        )
        or len(numbers) == 0
        or not all(
            same(value, numbers.get(k, math.nan))
            for k, value in metrics.items()
            if type(value) in (float, int)
        )
    ):
        pytest.fail("External metrics or numeric export mismatch", pytrace=False)


@pytest.mark.parametrize("name", EXTERNAL)
async def test_external_paper_daily(name, external_market, tmp_path, monkeypatch):
    """Compare all published dates with independent one-shot processes."""
    from datetime import date

    from oip.daily import Batch
    from oip.db import Version
    from oip.engine.identity import version_fields
    from oip.isolation import environment
    from oip.market import Market
    from oip.series import read
    from oip.strategy import fingerprint

    assert not tmp_path.resolve().is_relative_to(ROOT)
    stage_library(tmp_path)
    path = tmp_path / name
    _, meta, params = validate_strategy(path)
    monkeypatch.setenv("OIP_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("OIP_STRATEGY_DIR", str(tmp_path))
    v = Version(
        id=name,
        digest=fingerprint(path),
        code_ref=path.name,
        params=params,
        pool=meta["pool"],
        **version_fields(meta),
    )
    start, end = "2025-07-01", "2025-12-31"
    days, gaps = Market().inspect(start, end)
    assert days and not gaps
    batch = Batch(end, Market().identity())
    plan = (v, start, STANDARD_CASH, "test")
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
            env=environment(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=900,
        )
        return name + "/runs/check-" + until

    other = direct(end)
    for file in ("trades", "curve", "positions", "ledger"):
        if read(other, file) != read(ref, file):
            pytest.fail(f"External {file} differed", pytrace=False)
    if read(other, "metrics") != results[-1].metrics:
        pytest.fail("External portfolio metrics differed", pytrace=False)
    # Stop independently before future bars to check causal order reconstruction.
    mid = days[len(days) // 2]
    shorter = direct(mid)
    if read(shorter, "metrics") != results[len(days) // 2].metrics:
        pytest.fail("External daily metrics differed at cutoff", pytrace=False)
    if read(shorter, "ledger")[mid] != read(ref, "ledger")[mid]:
        pytest.fail("External signal differed at the cutoff", pytrace=False)
