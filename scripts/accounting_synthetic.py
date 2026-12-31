"""Check every synthetic close against the native post-fill equity curve."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from oip.cli import backtest
from oip.config import ROOT
from oip.data.synthetic import generate
from oip.engine.bundle import load


def main():
    raw = {}
    aq = load()
    native = aq.backtest

    def capture(*args, **kwargs):
        result = native(*args, **kwargs)
        initial = kwargs["cash"]
        raw.update(
            (d.date().isoformat(), v / initial) for d, v in result.equity_curve.items()
        )
        return result

    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        generate(root / "synthetic")
        with (
            patch.dict(
                os.environ,
                OIP_DATA_DIR=str(root / "synthetic"),
                OIP_CACHE_DIR=str(root / "cache"),
                OIP_STRATEGY_DIR=str(root / "output"),
                OIP_COLUMNS="{}",
            ),
            patch.object(aq, "backtest", capture),
        ):
            _, run = backtest(
                ROOT / "backend/examples/rotation",
                "2025-03-03",
                "2025-03-28",
                params={"count": 2},
            )
        assert len(raw) == len(run["curve"]) > 1
        assert any(sum(t["date"] == d for t in run["trades"]) > 1 for d in raw)
        for row in run["curve"]:
            assert abs(row["nav"] - raw[row["date"]]) < 1e-10
        print("Synthetic post-fill and terminal equity checks passed")


if __name__ == "__main__":
    main()
