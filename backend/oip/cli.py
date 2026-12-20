import argparse
import json
import os
from pathlib import Path
from uuid import uuid4

from oip import data
from oip.config import slippage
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
):
    path = Path(path)
    if digest and fingerprint(path) != digest:
        raise ValueError("Strategy version changed")
    cls, meta, defaults = validate_strategy(path)
    if params is None:
        params = defaults
    check_params(meta["limits"], params)
    cross = meta["kind"] == "cross"
    bars, bases, dates, snapshot = data.load(
        meta["pool"],
        start,
        end,
        cross,
        benchmark or os.getenv("OIP_BENCHMARK", "000852"),
    )
    from oip.engine import run

    profile = path / "profile.json"
    if not job_id and profile.is_file():
        oos_start = json.loads(profile.read_text("utf-8")).get("oos_start")
    bps = slippage(slippage_bps)
    output = run(cls(params), meta["pool"], bars, bases, dates, cross, bps, oos_start)
    folder = path / "runs" / (job_id or uuid4().hex)
    folder.mkdir(parents=True)
    output["snapshot"] = snapshot
    output["inputs"] = {
        "start": start,
        "end": end,
        "params": params,
        "digest": fingerprint(path),
        "slippage_bps": bps,
        "oos_start": oos_start,
    }
    for name, value in output.items():
        (folder / f"{name}.json").write_text(
            json.dumps(value, allow_nan=False), encoding="utf-8"
        )
    return folder, output


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(required=True)
    bt = sub.add_parser("backtest")
    bt.add_argument("--strategy", required=True)
    bt.add_argument("--start", required=True)
    bt.add_argument("--end", required=True)
    bt.add_argument("--params", type=json.loads)
    bt.add_argument("--slippage-bps", type=float)
    args = parser.parse_args()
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
