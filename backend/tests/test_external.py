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
    from oip.data import securities

    snapshot = json.loads((output.parent / "snapshot.json").read_bytes())
    market = snapshot["market"]
    trades = json.loads((output.parent / "trades.json").read_bytes())
    if securities.basic_path(market).is_file():
        known = securities.resolve(market, {t["symbol"] for t in trades})
        if not known or any(snapshot["names"].get(k) != v for k, v in known.items()):
            pytest.fail("External security name mismatch", pytrace=False)
    exported = pd.read_csv(output, index_col=0)
    assert not exported.empty
    metrics = json.loads((output.parent / "metrics.json").read_bytes())
    expected = reference["metrics"]
    # Every numeric entry and its position must survive the CSV round trip.
    frame = pd.DataFrame(
        [(k, v) for k, v in metrics.items() if type(v) in (float, int)],
        columns=["metric", "value"],
    ).set_index("metric")
    try:
        pd.testing.assert_frame_equal(
            exported, frame, check_exact=False, rtol=1e-10, atol=1e-10
        )
    except AssertionError:
        pytest.fail("External numeric export mismatch", pytrace=False)
    full = metrics["full"]
    reference_fields = {
        "total_return": full["cumulative"],
        "annualized_return": full["annualized"],
        "n_days": full["observations"],
        "n_trades": metrics["trades"],
        "volatility": full["volatility"],
        "max_drawdown": -full["max_drawdown"],
        "sharpe_ratio": full["sharpe"],
        "calmar_ratio": full["calmar"],
        "alpha": full["alpha"],
        "beta": full["beta"],
        "total_commission": metrics["total_fees"]
        * expected["initial_cash"]
        / STANDARD_CASH,
    }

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
        or not all(same(value, expected[k]) for k, value in reference_fields.items())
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


@pytest.mark.parametrize("example", ["trend", "rotation", "minimal"])
def test_invested_example_weights(example, external_market, tmp_path):
    """Run the shipped templates and the actual AI prompt with the real CLI guard."""
    from statistics import median

    from oip.api.chat import LIMITS

    folder = ROOT / "backend/examples" / example
    if example == "minimal":
        folder = tmp_path / "example"
        folder.mkdir()
        meta = json.loads((ROOT / "backend/examples/trend/version.json").read_text())
        meta.update(params={}, limits={})
        (folder / "version.json").write_text(json.dumps(meta))
        (folder / "strategy.py").write_text(
            LIMITS.split("```python")[1].split("```")[0].strip() + "\n"
        )
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "oip.cli",
            "backtest",
            "--strategy",
            str(folder),
            "--start",
            "2025-01-01",
            "--end",
            "2025-12-31",
        ],
        env={
            **os.environ,
            "OIP_STRATEGY_DIR": str(tmp_path / "output"),
            "OIP_CACHE_DIR": str(tmp_path / "cache"),
        },
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=180,
        check=False,
    )
    assert result.returncode == 0
    (path,) = (tmp_path / "output").rglob("positions.json")
    positions = json.loads(path.read_bytes())
    invested = [sum(r["weight"] for r in rows) for rows in positions.values() if rows]
    if len(invested) < 20 or not 0.90 < median(invested) < 1.01:
        pytest.fail("Unexpected invested exposure in the public example", pytrace=False)


def test_library_copy_detection(external_market):
    import ast

    from oip.api.chat import template
    from oip.permissions import compact, contains_locked

    sources = discover()
    refs = [(path.parent, key) for key, path in sources.items()]
    if contains_locked(refs, [template("trend"), template("rotation")]):
        pytest.fail("Public examples matched protected content", pytrace=False)
    for path in sources.values():
        source = path.read_text("utf-8-sig")
        if not contains_locked(refs, [source]):
            pytest.fail("A full library copy was not blocked", pytrace=False)
        for node in ast.walk(ast.parse(source)):
            if (
                isinstance(node, ast.keyword)
                and node.arg == "expr"
                and isinstance(node.value, ast.Constant)
            ):
                value = str(node.value.value)
                if len(compact(value)) < 48 and contains_locked(refs, [value]):
                    pytest.fail(
                        "An isolated short expression was blocked", pytrace=False
                    )
