import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from oip.config import ROOT, strategy_dir, tolerance
from oip.strategy import check_params, fingerprint, validate_strategy


def backtest(
    path,
    start,
    end,
    params=None,
    job_id=None,
    digest=None,
    benchmark=None,
    slippage_bps=None,
    oos_start=None,
    daily=False,
    initial_cash=None,
    locked=False,
):
    from datetime import date

    from oip.data import feeds
    from oip.engine import run
    from oip.engine.bundle import STANDARD_CASH
    from oip.engine.guard import restrict

    if date.fromisoformat(start) > date.fromisoformat(end) or (
        start == end and not daily
    ):
        raise ValueError("Start must precede end")
    path = Path(path).resolve()
    if digest and fingerprint(path) != digest:
        raise ValueError("Strategy version changed")
    digest = fingerprint(path)
    parent = path if job_id else strategy_dir() / "cli" / digest
    if job_id and os.getenv("OIP_OFFLINE") == "1":
        parent = strategy_dir()
    fixture = feeds.synthetic()
    if not fixture and parent.resolve().is_relative_to(ROOT):
        raise ValueError("Use an external OIP_STRATEGY_DIR for private results")
    protected = (
        [feeds.root()] if fixture else [feeds.cache(m).parent for m in feeds.MARKETS]
    )
    if any(parent.resolve().is_relative_to(directory) for directory in protected):
        raise ValueError("Keep result files separate from the market directory")
    folder = parent / "runs" / (job_id or uuid4().hex)
    folder.mkdir(parents=True)
    if os.getenv("OIP_RUN_CHILD") == "1":
        restrict(path if path.is_dir() else path.parent, folder, fixture)
    source, meta, declared = validate_strategy(path)
    if params is None:
        params = declared
    check_params(meta["limits"], params)
    profile = path / "profile.json"
    if not job_id and profile.is_file():
        oos_start = json.loads(profile.read_text("utf-8")).get("oos_start")
    output = run(
        source,
        meta,
        params,
        start,
        end,
        cash=initial_cash or STANDARD_CASH,
        oos_start=oos_start,
        daily=daily,
        slippage_bps=slippage_bps,
        expected_benchmark=benchmark or meta["benchmark"],
    )
    if fingerprint(path) != digest:
        raise ValueError("Strategy version changed")
    snapshot = output["snapshot"]
    snapshot.update(
        accounting_version="aqtrader-v1",
        equity_tolerance=tolerance(),
        pythonhashseed=os.getenv("PYTHONHASHSEED"),
        code_digest=digest,
    )
    output["inputs"] = {
        "start": start,
        "end": end,
        "params": {} if locked else params,
        "digest": digest,
        "slippage_bps": output["metrics"]["slippage_bps"],
        "oos_start": oos_start,
    }
    import csv

    with (folder / "metrics_df.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["metric", "value"])
        writer.writerows(
            (k, v) for k, v in output["metrics"].items() if type(v) in (float, int)
        )
    for key, value in output.items():
        with (folder / f"{key}.json").open("w", encoding="utf-8") as handle:
            json.dump(value, handle, allow_nan=False, separators=(",", ":"))
    return folder, output


def main():
    from tempfile import TemporaryDirectory

    from oip.isolation import environment

    argv = sys.argv[1:]
    for i, part in enumerate(argv):
        if part == "--strategy" and i + 1 < len(argv):
            argv[i + 1] = str(Path(argv[i + 1]).resolve())
        elif part.startswith("--strategy="):
            argv[i] = "--strategy=" + str(Path(part.partition("=")[2]).resolve())
    with TemporaryDirectory(prefix="oip-job-") as cwd:
        raise SystemExit(
            subprocess.call(
                [sys.executable, "-m", "oip.worker", "--cli", *argv],
                cwd=cwd,
                env=environment(),
                timeout=float(os.getenv("OIP_TIMEOUT", "900")),
            )
        )


def run_cli(argv):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(required=True)
    bt = sub.add_parser("backtest")
    bt.add_argument("--strategy", required=True)
    bt.add_argument("--start", required=True)
    bt.add_argument("--end", required=True)
    bt.add_argument("--params", type=json.loads)
    bt.add_argument("--slippage-bps", type=float)
    args = parser.parse_args(argv)
    folder, result = backtest(
        args.strategy, args.start, args.end, args.params, slippage_bps=args.slippage_bps
    )
    print(
        json.dumps(
            dict(
                folder=str(folder),
                **{k: result[k] for k in ("snapshot", "metrics", "curve", "trades")},
            ),
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
