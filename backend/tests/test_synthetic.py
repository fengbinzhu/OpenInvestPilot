import shutil

import pytest
from oip.cli import backtest
from oip.config import ROOT
from oip.data import load
from oip.data.synthetic import generate
from oip.strategy import validate_strategy


@pytest.mark.parametrize("example", ["trend", "rotation"])
def test_repeatable(example, tmp_path):
    path = tmp_path / example
    shutil.copytree(
        ROOT / "backend" / "examples" / example,
        path,
        ignore=shutil.ignore_patterns("runs"),
    )

    def run():
        return backtest(path, "2025-03-03", "2025-03-28")[1]

    result = run()
    assert result == run()
    assert result["metrics"]["trades"] > 0 and len(result["curve"]) == 20


def test_invalid_strategy(tmp_path):
    code = tmp_path / "strategy.py"
    code.write_text("class Pilot: pass")
    with pytest.raises(ValueError, match="inherit"):
        validate_strategy(tmp_path)
    code.write_text("from oip.strategy import Strategy\nclass Pilot(Strategy): pass")
    with pytest.raises(ValueError, match="on_bar"):
        validate_strategy(tmp_path)
    shutil.copytree(
        ROOT / "backend" / "examples" / "trend",
        tmp_path,
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("runs"),
    )
    (tmp_path / "params.json").write_text('{"window": 0}')
    with pytest.raises(ValueError, match="window"):
        validate_strategy(tmp_path)


def test_synthetic_calendar_and_columns(tmp_path, monkeypatch):
    generate(tmp_path)
    monkeypatch.setenv("OIP_DATA_DIR", str(tmp_path))
    for path in tmp_path.glob("*.synthetic.csv"):
        path.write_text(path.read_text().replace("date", "trading_date"))
    monkeypatch.setenv("OIP_COLUMNS", '{"date":"trading_date"}')
    args = (["000001"], "2025-03-03", "2025-03-07", True, "000852")
    bars, _, _, _ = load(*args)
    assert len(bars) == 5
    calendar = tmp_path / "hs300.synthetic.csv"
    calendar.write_text("trading_date\n2025-03-08\n")
    with pytest.raises(ValueError, match="trading day"):
        load(*args)
    calendar.unlink()
    with pytest.raises(ValueError, match="Missing data"):
        load(*args)


def test_bad_synthetic_bars(tmp_path, monkeypatch):
    generate(tmp_path)
    monkeypatch.setenv("OIP_DATA_DIR", str(tmp_path))
    path = tmp_path / "2025-03-03.synthetic.csv"
    rows = path.read_text().splitlines()
    for row, reason in [
        (rows[1], "Duplicate"),
        (rows[1].replace("000001", "x"), "code"),
        (rows[1].replace("000001", ""), "missing"),
    ]:
        path.write_text("\n".join(rows + [row]))
        with pytest.raises(ValueError, match=reason):
            load(["000001"], "2025-03-03", "2025-03-07", False, "000852")
