"""Generate a small synthetic fixture, never overwrite a real data directory."""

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

    def write(name, rows):
        with (root / f"{name}.synthetic.csv").open("w", newline="") as f:
            csv.writer(f).writerows(rows)

    index = [["date", "close"]]
    changes = [["date"]]
    for i in range(760 if extended else 28):
        day = date(2025, 3, 3) + timedelta(days=i)
        if day.weekday() >= 5:
            continue
        index.append([day, 1000 + i + 5 * math.sin(i)])
        if i % 7 == 2:
            changes.append([day])
        bars = [["date", "symbol", "open", "high", "low", "close", "volume"]]
        for j, code in enumerate(("000001", "600000", "300001")):
            price = round(15 + j + 0.4 * math.sin(i / 2 + j * 2) + i * 0.01, 2)
            bars.append(
                [
                    day,
                    code,
                    round(price - 0.03, 2),
                    price + 0.1,
                    price - 0.1,
                    price,
                    1000000,
                ]
            )
        write(day, bars)
    write("000852", index)
    write("hs300", changes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--extended",
        action="store_true",
        help="Include synthetic days through March 2027",
    )
    generate(Path(os.environ["OIP_DATA_DIR"]), parser.parse_args().extended)
