"""Small synthetic contract checks. Integration runs use an external bundle."""

import json
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from oip.data.feeds import aliases, calendar, read_feeds
from oip.engine import bundle
from oip.engine.capture import Capture, with_successor


def test_missing_engine_is_explicit(monkeypatch):
    monkeypatch.delenv("OIP_ENGINE_DIR", raising=False)
    with pytest.raises(ValueError, match="OIP_ENGINE_DIR"):
        bundle.load()


def test_calendar_sorted_and_two_feed_stamps(tmp_path, monkeypatch):
    monkeypatch.setenv("OIP_DATA_DIR", str(tmp_path))
    for name in bundle.MARKETS:
        m = tmp_path / name / "data"
        (m / "cache/meta").mkdir(parents=True)
        (m / "raw").mkdir()
        (m / "cache/meta/manifest.json").write_text(
            json.dumps({"last_date": "2026-10-30"})
        )
        (m / "raw/trade_calendar.csv").write_text(
            "date\n2026-11-02\n2026-10-30\n2026-10-29\n2026-10-30\n"
        )
    before = read_feeds()
    days = calendar("AShare")
    assert days == ["2026-10-29", "2026-10-30", "2026-11-02"]
    assert with_successor(days[:2], days) == days
    with pytest.raises(ValueError, match="calendar"):
        with_successor(days, days)
    (tmp_path / "AShareETF/data/cache/meta/manifest.json").write_text(
        '{"last_date":"2026-11-02"}'
    )
    after = read_feeds()
    assert after["AShare"] == before["AShare"]
    assert after["AShareETF"] != before["AShareETF"]


def test_reject_unfinished_rows_and_allow_weekends(monkeypatch):
    from oip.data.feeds import UNPUBLISHED, check_end

    markers = {
        "AShare": {"last_date": "2026-10-30"},
        "AShareETF": {"last_date": "2026-11-02"},
    }
    days = ["2026-10-30", "2026-11-02", "2026-11-03"]
    monkeypatch.delenv("OIP_ASOF", raising=False)
    check_end("AShare", "2026-11-01", markers, days)
    check_end("AShareETF", "2026-11-02", markers, days)
    with pytest.raises(ValueError, match=UNPUBLISHED):
        check_end("AShare", "2026-11-02", markers, days)
    monkeypatch.setenv("OIP_ASOF", "2026-11-01")
    with pytest.raises(ValueError, match=UNPUBLISHED):
        check_end("AShareETF", "2026-11-02", markers, days)


def test_collisions_are_explicit():
    groups = {
        "dailyK_adjusted/moneyflow": {"fields": ["net_inflow_amount"]},
        "dailyK_adjusted/fund": {"fields": ["net_inflow_amount"]},
        "dailyK_adjusted/auction": {"fields": ["open_amount", "close_amount"]},
        "weeklyK_adjusted": {"fields": ["close"]},
        "dailyK_adjusted": {"fields": ["close"]},
        "universe": {"fields": ["close"]},
    }
    for market, group in (("AShare", "moneyflow"), ("AShareETF", "fund")):
        fields = aliases(market, groups)
        assert fields == aliases(market, dict(reversed(groups.items())))
        assert (
            fields["net_inflow_amount"] == f"dailyK_adjusted/{group}/net_inflow_amount"
        )
        assert fields["close"] == "dailyK_adjusted/close"
        assert fields["wk_close"] == "weeklyK_adjusted/close"
        for name in ("open_amount", "close_amount"):
            assert fields[f"auction_{name}"] == f"dailyK_adjusted/auction/{name}"


def test_capture_mark_and_pending_orders():
    stamp = "2025-03-05"
    order = {
        "symbol": "SH.600000",
        "created_date": stamp,
        "side_str": "sell",
        "quantity": 4,
        "filled_quantity": 1,
    }
    engine = SimpleNamespace(
        cash=100,
        equity=300,
        positions_dict=lambda: {"SH.600000": 10},
        get_last_price=lambda symbol: 20,
        open_orders=lambda: [
            SimpleNamespace(**order),
            SimpleNamespace(**dict(order, created_date="2025-03-04")),
        ],
    )
    data = Capture(lambda day, symbol: 2.5, True)
    data.close(stamp, engine)
    assert data.pending[stamp] == [("SH.600000", "sell", 3)]
    item = data.positions[stamp][0]
    assert item["quantity"] == 25 and item["close"] == 8
    signal = data.ledger[stamp]["signal"]["items"][0]
    assert signal["quantity_change"] == -7.5 and signal["weight_change"] == -0.2
    fill = SimpleNamespace(
        trading_date=stamp,
        symbol="SH.600000",
        quantity=3,
        side="sell",
        price=19.8,
        commission=2,
    )
    result = SimpleNamespace(
        trades_df=SimpleNamespace(itertuples=lambda **kwargs: [fill])
    )
    (trade,) = data.trades(
        result, {"slippage": {"type": "percent", "value": 0.01}, "lot_size": 100}
    )
    assert trade["price"] == pytest.approx(7.92)
    assert trade["quantity"] == 7.5 and trade["fee"] == 2
    assert trade["price"] * trade["quantity"] == pytest.approx(3 * fill.price)
    assert trade["slippage"] == pytest.approx(0.6)


@pytest.mark.parametrize(
    "schedule,last,following",
    [
        ("weekly:last", "2026-06-18", "2026-06-22"),
        ("monthly:last", "2026-10-30", "2026-11-02"),
        ("quarterly:last", "2026-09-30", "2026-10-08"),
    ],
)
def test_calendar_only_successor(schedule, last, following):
    if not os.getenv("OIP_ENGINE_DIR"):
        pytest.skip("Set OIP_ENGINE_DIR for native schedule checks")
    aq = bundle.load()
    fired = []

    class Monthly(aq.Strategy):
        rebalance = schedule

        def on_rebalance(self, dt):
            fired.append(dt.isoformat())

    capture = Capture(lambda d, s: 1.0, True)
    strategy = capture.observe(Monthly, [last, following])()
    strategy._configure_runtime(trading_dates=[last])
    strategy._dispatch_cross_section(0, 0, last, 0)
    assert fired == [last]


def test_memory_limit_in_subprocess():
    if sys.platform != "linux":
        pytest.skip("Linux address-space guard")
    process = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from oip.isolation import constrain\nconstrain()\n"
                "try: bytearray(256 * 1024**2)\nexcept MemoryError: exit(86)"
            ),
        ],
        env={**os.environ, "OIP_CHILD_MEMORY_MB": "96"},
        capture_output=True,
        check=False,
        timeout=10,
    )
    assert process.returncode == 86


def test_resident_memory_watcher_stops_child():
    if sys.platform != "linux":
        pytest.skip("Linux resident-set monitor")
    # Avoid a separate 64 MiB glibc arena for the monitor thread. This
    # allocation must fit within RLIMIT_AS but exceed the RSS ceiling.
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import time\nfrom oip.isolation import constrain\nconstrain()\n"
                "block = bytearray(136 * 1024**2)\ntime.sleep(2)"
            ),
        ],
        env={**os.environ, "OIP_CHILD_MEMORY_MB": "128", "MALLOC_ARENA_MAX": "1"},
        capture_output=True,
        check=False,
        timeout=10,
    )
    assert proc.returncode == 86


def test_landlock_denies_sibling_sources(tmp_path):
    if not os.getenv("OIP_ENGINE_DIR") or sys.platform != "linux":
        pytest.skip("Needs a Linux worker and OIP_ENGINE_DIR")
    for name in ("current", "sibling", "output"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "strategy.py").write_text("# synthetic")
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            """
from pathlib import Path
from oip.engine.guard import restrict
from oip.engine.bundle import load
base = Path.cwd()
restrict(base / 'current', base / 'output', False)
load()
(base / 'current/strategy.py').read_bytes()
(base / 'output/file').write_text('done')
try:
    (base / 'sibling/strategy.py').read_bytes()
except PermissionError:
    exit(0)
exit(1)
""",
        ],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        timeout=30,
    )
    assert proc.returncode == 0
    assert (tmp_path / "output/file").read_text() == "done"


@pytest.mark.parametrize("change", ["once", "failure", "always"])
def test_never_publish_across_two_manifest_generations(change, tmp_path, monkeypatch):
    """Switch only the other market during the native call, including same-date fixes."""
    from datetime import date

    import pandas as pd
    from oip import engine
    from oip.data import feeds

    monkeypatch.setenv("OIP_DATA_DIR", str(tmp_path))
    for name in bundle.MARKETS:
        data = tmp_path / name / "data"
        (data / "raw").mkdir(parents=True)
        (data / "cache/meta").mkdir(parents=True)
        feeds.manifest(name).write_text('{"last_date":"2025-03-04","groups":{}}')
        feeds.calendar_path(name).write_text(
            "date\n2025-03-04\n2025-03-03\n2025-03-05\n"
        )
    source = tmp_path / "strategy.py"
    source.write_text(
        "from aqtrader import Strategy\nclass Repeat(Strategy):\n    def on_bar(self, bar): pass\n"
    )
    calls = []
    monkeypatch.setattr(feeds, "Adjustments", lambda m: lambda d, s: 1.0)

    def attempt(strategy, **kwargs):
        calls.append(kwargs["price_mode"])
        if change == "always" or len(calls) == 1:
            feeds.manifest("AShareETF").write_text(
                json.dumps(
                    {"last_date": "2025-03-04", "groups": {}, "revision": len(calls)}
                )
            )
            if change == "failure":
                raise ValueError("Temporary incomplete feed")
        cash = kwargs["cash"]
        strategy._engine = SimpleNamespace(equity=cash, cash=cash, positions_dict=dict)
        index = pd.date_range("2025-03-03", periods=2)
        for timestamp in index:
            strategy.on_after_trading(
                date.fromisoformat(timestamp.date().isoformat()), 0
            )
        return SimpleNamespace(
            benchmark_name="test",
            benchmark_returns=pd.Series([0, 0], index=index),
            trades_df=pd.DataFrame(),
            equity_curve=pd.Series([cash, cash], index=index),
            cash_curve=[cash, cash],
        )

    monkeypatch.setattr(bundle.load(), "backtest", attempt)
    args = (source, {"market": "AShare"}, {}, "2025-03-03", "2025-03-04")
    if change == "always":
        with pytest.raises(ValueError, match="Market data changed"):
            engine.run(*args)
        assert calls == ["adjusted"] * 3
    else:
        snap = engine.run(*args)["snapshot"]
        assert calls == ["adjusted"] * 2
        assert snap["data_dates"] == dict.fromkeys(bundle.MARKETS, "2025-03-04")
        assert snap["engine_hash"] == bundle.engine_hash()
