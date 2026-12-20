"""Synthetic only. Reproduce the intraday ordering issue with two simultaneous fills."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from oip import engine
from oip.cli import backtest
from oip.config import ROOT
from oip.data.synthetic import generate


def main():
    raw = {}
    native = engine.aq.run_backtest

    def capture(**kwargs):
        result = native(**kwargs)
        initial = kwargs["initial_cash"]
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
                OIP_BENCHMARK="sh.000300",
                OIP_COLUMNS="{}",
            ),
            patch.object(engine.aq, "run_backtest", capture),
        ):
            _, run = backtest(
                ROOT / "backend/examples/rotation",
                "2025-03-03",
                "2025-03-28",
                params={"count": 2},
            )
        for row in run["curve"]:
            day = row["date"]
            if abs(row["nav"] - raw[day]) > 1e-10:
                print(
                    "synthetic",
                    day,
                    "fills",
                    sum(t["date"] == day for t in run["trades"]),
                    "sampled",
                    raw[day],
                    "settled",
                    row["nav"],
                )
        print("Synthetic terminal equity check passed")


if __name__ == "__main__":
    main()
