"""Synthetic per-instrument fixtures. No market data in the test tree."""

import json
import shutil

import pytest
from oip.cli import backtest
from oip.config import ROOT
from oip.data import load
from oip.data.synthetic import generate
from oip.strategy import validate_strategy

EXAMPLES = ROOT / "backend" / "examples"
INDEX = "sh.000300"


@pytest.mark.parametrize("example", ["trend", "rotation"])
def test_repeatable(example):
    def run():
        folder, result = backtest(EXAMPLES / example, "2025-03-03", "2025-03-28")
        assert (folder / "metrics_df.csv").stat().st_size > 0
        return result

    result = run()
    assert result == run()
    assert result["metrics"]["trades"] > 0 and len(result["curve"]) == 20
    assert result["snapshot"]["engine"]["fill_policy"] == "next_open"
    assert result["snapshot"]["engine"]["price_mode"] == "adjusted"
    assert result["snapshot"]["engine"]["name"] == "aqtrader"
    assert result["snapshot"]["engine"]["t_plus_one"]


def test_invalid_strategy(tmp_path):
    code = tmp_path / "strategy.py"
    code.write_text("class Pilot: pass")
    with pytest.raises(ValueError, match="inherit"):
        validate_strategy(tmp_path)
    prefix = "from aqtrader import Strategy\nclass Pilot(Strategy):\n"
    code.write_text(prefix + " def on_start(self): pass")
    with pytest.raises(ValueError, match="on_bar"):
        validate_strategy(tmp_path)
    code.write_text(prefix + " def on_bar(self,bar): pass")
    assert validate_strategy(tmp_path)[1]["kind"] == "time"
    code.write_text(prefix + " def on_bar(self,x,y): pass")
    with pytest.raises(ValueError, match="signature"):
        validate_strategy(tmp_path)
    shutil.copytree(EXAMPLES / "trend", tmp_path, dirs_exist_ok=True)
    path = tmp_path / "version.json"
    meta = json.loads(path.read_text())
    meta["params"]["window"] = 0
    path.write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="window"):
        validate_strategy(tmp_path)


def test_calendar():
    frames, base, context, snap = load([], "2025-03-03", "2025-03-28", True, INDEX)
    assert len(base) == 20
    dates = context["date2symbols"]
    assert not dates["2025-02-27"]
    assert dates["2025-03-16"] == set(frames)
    assert dates[20250317] == dates["2025-03-18"] == {"sz.000001", "sh.600000"}
    assert snap["missing_symbols"] == ["sz.000099"]
    assert "sz.000099" not in context["all_symbols"]
    assert snap["names"]["sz.000001"] == "Synthetic 01"
    assert len(frames["sz.300001"]) < len(base)
    assert frames["sh.600000"].amount.isna().all()
    assert list(frames["sh.600000"].query("volume == 0").date.dt.day) == [13, 14]


def test_range_columns_and_cache(tmp_path, monkeypatch):
    generate(tmp_path)
    monkeypatch.setenv("OIP_DATA_DIR", str(tmp_path))
    for path in [*tmp_path.glob("CN/*.csv"), *tmp_path.glob("CN_index/*.csv")]:
        path.write_text(path.read_text().replace("date", "trading_date"))
    monkeypatch.setenv("OIP_COLUMNS", '{"date":"trading_date"}')
    args = (["sz.000001"], "2025-03-03", "2025-03-07", True, INDEX)
    (tmp_path / "CN/sh.600000.synthetic.csv").write_text("unused")
    path = tmp_path / "CN/sz.000001.synthetic.csv"
    rows = path.read_text().splitlines()
    rows.append("2025-04-01,invalid")
    path.write_text("\n".join(rows))
    frames, _, _, _ = load(*args)
    assert len(frames["sz.000001"]) == 5
    rows[2] = rows[2].split(",")[0] + ",bad"
    path.write_text("\n".join(rows))
    with pytest.raises(ValueError, match=r"sz.000001.synthetic.csv:3 invalid OHLC"):
        load(*args)


@pytest.mark.parametrize("halt", ["volume", "turn", "zero"])
def test_halted_order_does_not_fill(tmp_path, monkeypatch, halt):
    generate(tmp_path)
    monkeypatch.setenv("OIP_DATA_DIR", str(tmp_path))
    path = tmp_path / "CN/sz.000001.synthetic.csv"
    rows = path.read_text().splitlines()
    fields = rows[5].split(",")
    assert fields[0] == "2025-03-07"
    fields[7 if halt == "turn" else 5] = "0" if halt == "zero" else ""
    rows[5] = ",".join(fields)
    path.write_text("\n".join(rows))
    trades = backtest(EXAMPLES / "trend", "2025-03-03", "2025-03-28")[1]["trades"]
    assert trades and not any(t["date"] == fields[0] for t in trades)


def test_synthetic_source_staging(tmp_path, monkeypatch):
    from oip.projects import stage

    directory = tmp_path / "input" / "strategy"
    source = directory / "time" / "synthetic.py"
    source.parent.mkdir(parents=True)
    shutil.copyfile(EXAMPLES / "trend" / "strategy.py", source)
    monkeypatch.setenv("OIP_OFFICIAL_DIR", str(directory))
    temp = tmp_path / "staged"
    temp.mkdir()
    (installed,) = stage(directory, temp)
    code, meta, params = validate_strategy(installed)
    assert code.read_bytes() == source.read_bytes()
    assert meta["kind"] == "time"
    assert not params and not meta["limits"]
    assert list(source.parent.iterdir()) == [source]
    with pytest.raises(ValueError, match="trusted directory"):
        list(stage(tmp_path, temp))


@pytest.mark.parametrize("example", ["trend", "rotation"])
def test_weighted_examples(example, example_investable):
    params = {"count": 3} if example == "rotation" else None
    result = backtest(
        EXAMPLES / example, "2025-03-03", "2025-03-28", params, daily=True
    )[1]
    signals = [day["signal"]["items"] for day in result["ledger"].values()]
    first = next(
        [r for r in items if r["target_weight"] > 0]
        for items in signals
        if any(r["target_weight"] > 0 for r in items)
    )
    if example == "rotation":
        assert len(first) == 3
    else:
        assert len(first) == 1
        assert any(
            any(
                r["side"] == "sell" and r["target_weight"] == pytest.approx(0)
                for r in items
            )
            for items in signals
        )
    for row in first:
        expected = example_investable * (0.95 / len(first)) / row["close"]
        assert row["quantity_change"] == expected
        assert row["target_weight"] == pytest.approx(
            expected * row["close"] / 10_000_000
        )
    assert sum(r["target_weight"] for r in first) == pytest.approx(
        0.95 * example_investable / 10_000_000, rel=1e-12
    )
