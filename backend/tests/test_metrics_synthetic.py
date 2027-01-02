"""Hand-worked synthetic data and comparisons to aqtrader's explicit fill policy."""

import shutil
from math import sqrt

import pytest
from oip import engine
from oip.cli import backtest
from oip.config import ROOT
from oip.metrics import period, summarize


def synthetic_curve():
    # Benchmark returns 1%, -1%, 0%. Strategy returns 3%, -1%, 1%.
    prices = [(1, 1), (1.03, 1.01), (1.0197, 0.9999), (1.029897, 0.9999)]
    return [
        {"date": f"2025-03-0{i}", "nav": n, "benchmark": b}
        for i, (n, b) in enumerate(prices, 3)
    ]


def test_hand_calculation():
    fills = [{"fee": 5, "slippage": 1.5}, {"fee": 6, "slippage": 0.5}]
    m = summarize(synthetic_curve(), fills, 1000, {}, 5, "2025-03-04")
    annual = 1.029897**84 - 1
    assert m["full"]["cumulative"] == pytest.approx(0.029897)
    assert m["full"]["annualized"] == pytest.approx(annual)
    assert m["full"]["excess"] == pytest.approx(0.029997)
    assert m["full"]["max_drawdown"] == pytest.approx(-0.01)
    assert m["full"]["sharpe"] == pytest.approx(0.5 * sqrt(252))
    assert m["full"]["volatility"] == pytest.approx(0.02 * sqrt(252))
    assert m["full"]["calmar"] == pytest.approx(annual / 0.01)
    assert m["full"]["beta"] == pytest.approx(2)
    assert m["full"]["alpha"] == pytest.approx(0.01 * 252)
    assert m["full"]["r_squared"] == pytest.approx(1)
    assert m["final_value"] == pytest.approx(1029.897)
    assert (m["initial_cash"], m["total_fees"], m["total_slippage"]) == (1000, 11, 2)
    assert m["full"]["return_1m"] is None


def test_oos_boundary():
    def after(day):
        return summarize(synthetic_curve(), [], 1000, {}, 0, day)["oos"]

    assert after("2025-03-04")["observations"] == 2
    assert after("2025-03-04")["cumulative"] == pytest.approx(-0.0001)
    assert after("2025-03-05")["max_drawdown"] == 0
    assert after("2025-03-05")["sharpe"] is None
    assert after("2025-03-01") == period(synthetic_curve())
    assert after("2025-03-06") is None
    assert after(None) is None


def test_new_year_uses_last_close_only_as_base():
    base = {"date": "2025-12-31", "nav": 2, "benchmark": 1.5, "opening_nav": 1.0}
    first = {"date": "2026-01-05", "nav": 2.1, "benchmark": 1.53}
    before = summarize([base, first], [], 1000, {}, 0, None)
    after = summarize([base, first], [], 1000, {}, 0, "2026-01-01")
    assert before["full"] == after["full"]
    assert after["oos"]["observations"] == 1
    assert after["oos"]["cumulative"] == pytest.approx(0.05)
    assert after["oos"]["excess"] == pytest.approx(0.03)
    assert summarize([base], [], 1000, {}, 0, "2026-01-01")["oos"] is None


def test_calendar_returns_and_constant_benchmark():
    dates = ["2023-02-28", "2023-11-29", "2024-01-29", "2024-02-29"]
    result = period(
        [
            {"date": day, "nav": price, "benchmark": 1}
            for day, price in zip(dates, [1, 1.1, 1.2, 1.32])
        ]
    )
    assert result["return_1m"] == pytest.approx(0.10)
    assert result["return_3m"] == pytest.approx(0.20)
    assert result["return_1y"] == pytest.approx(0.32)
    assert all(result[k] is None for k in ("beta", "alpha", "r_squared", "calmar"))


@pytest.mark.parametrize("example", ["rotation", "trend"])
def test_zero_slippage_matches_native_no_slippage(example, tmp_path, monkeypatch):
    path = tmp_path / example
    shutil.copytree(
        ROOT / "backend" / "examples" / example,
        path,
        ignore=shutil.ignore_patterns("runs"),
    )

    def run(bps):
        return backtest(path, "2025-03-03", "2025-03-28", slippage_bps=bps)[1]

    zero = run(0)
    priced = run(5)
    assert zero["metrics"]["total_slippage"] == 0
    assert priced["metrics"]["nav"] < zero["metrics"]["nav"]
    for trade in priced["trades"]:
        side = 1 if trade["side"] == "buy" else -1
        assert trade["price"] == pytest.approx(trade["raw_price"] * (1 + side * 0.0005))
        assert trade["slippage"] == pytest.approx(
            trade["quantity"] * trade["raw_price"] * 0.0005
        )
    assert priced["metrics"]["total_fees"] == pytest.approx(
        sum(t["fee"] for t in priced["trades"])
    )
    assert priced["metrics"]["total_slippage"] == pytest.approx(
        sum(t["slippage"] for t in priced["trades"])
    )
    aq = engine.load()
    original = aq.backtest

    def native(*args, **kwargs):
        market = kwargs["market"]
        assert market.profile.execution.price_mode == "adjusted"
        assert market.profile.cost.slippage_value == 0
        market.profile = market.profile.with_overrides(slippage_pct=0)
        return original(*args, **kwargs)

    monkeypatch.setattr(aq, "backtest", native)
    assert zero == run(0)
