"""Generate a small synthetic market for native strategies."""

import argparse
import csv
import math
import os
from datetime import date, timedelta
from pathlib import Path

from oip import config  # noqa: F401


def generate(root, extended=False):
    root.mkdir(parents=True, exist_ok=True)
    marker = root / "SYNTHETIC"
    if any(root.iterdir()) and not marker.exists():
        raise ValueError("Use a separate empty directory for synthetic data")
    marker.touch()

    def write(stem, rows):
        path = root / (stem + ".synthetic.csv")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(rows)

    header = ["date", "open", "high", "low", "close", "volume", "amount", "turn"]
    stocks = ["sz.000001", "sh.600000", "sz.300001"]
    for j, code in enumerate(stocks + ["sh.000300"]):
        rows = [header]
        for i in range(760 if extended else 28):
            day = date(2025, 3, 3) + timedelta(days=i)
            if day.weekday() >= 5 or (j == 2 and i >= 18):
                continue
            price = round(15 + j + 0.4 * math.sin(i / 2 + j * 2) + i * 0.01, 2)
            volume = 0 if (j, i) == (1, 10) else 1000000
            turn = "" if (j, i) == (1, 11) else 1
            rows.append(
                [
                    day,
                    round(price - 0.03, 2),
                    price + 0.1,
                    price - 0.1,
                    price,
                    volume,
                    "",
                    turn,
                ]
            )
        write(("CN/" if j < 3 else "CN_index/") + code, rows)
    for day, members in [
        ("2025-02-28", stocks + ["sz.000099"]),
        ("2025-03-17", stocks[:2]),
    ]:
        write(
            "index_rebalance_dates/CSI300/" + day,
            [["updateDate", "code", "code_name"]]
            + [[day, c, "Synthetic " + c[-2:]] for c in members],
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--extended", action="store_true")
    generate(Path(os.environ["OIP_DATA_DIR"]), parser.parse_args().extended)
