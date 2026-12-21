import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from oip import data
from oip.config import ROOT, defaults, strategy_dir, tolerance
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
):
    path = Path(path)
    if digest and fingerprint(path) != digest:
        raise ValueError("Strategy version changed")
    source, meta, declared = validate_strategy(path)
    if params is None:
        params = declared
    check_params(meta["limits"], params)
    options, benchmark = defaults(start, end, benchmark, slippage_bps)
    if initial_cash is not None:
        options["initial_cash"] = initial_cash
    cross = meta["kind"] == "cross"
    frames, bases, context, snapshot = data.load(
        meta["pool"],
        start,
        end,
        cross,
        benchmark,
        options["history_depth"],
        daily=daily,
    )
    profile = path / "profile.json"
    if not job_id and profile.is_file():
        oos_start = json.loads(profile.read_text("utf-8")).get("oos_start")
    from oip.engine import run

    digest = fingerprint(path)
    parent = path if job_id else strategy_dir() / "cli" / digest
    if job_id and os.getenv("OIP_OFFLINE") == "1":
        parent = strategy_dir()
    if not snapshot["synthetic"] and parent.resolve().is_relative_to(ROOT):
        raise ValueError("Use an external OIP_STRATEGY_DIR for private results")
    if parent.resolve().is_relative_to(Path(os.environ["OIP_DATA_DIR"]).resolve()):
        raise ValueError("Keep result files separate from the market directory")
    folder = parent / "runs" / (job_id or uuid4().hex)
    folder.mkdir(parents=True)
    snapshot.update(
        accounting_version="fills-v1",
        equity_tolerance=tolerance(),
        pythonhashseed=os.getenv("PYTHONHASHSEED"),
        engine=options,
        edit_regions=meta["edit_regions"],
        code_digest=digest,
    )
    output = run(
        source,
        params,
        frames,
        bases,
        context,
        options,
        oos_start,
        folder,
        meta["pool"] or [benchmark],
        daily=daily,
    )
    output["snapshot"] = snapshot
    output["inputs"] = {
        "start": start,
        "end": end,
        "params": params,
        "digest": digest,
        "slippage_bps": options["slippage"]["value"] * 10000,
        "oos_start": oos_start,
    }
    for key, value in output.items():
        (folder / f"{key}.json").write_text(
            json.dumps(value, allow_nan=False), encoding="utf-8"
        )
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
