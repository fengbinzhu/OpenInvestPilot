"""Opt-in local parity audit. Only print checks, timing and memory, never results."""

import argparse
import hashlib
import json
import math
import os
import resource
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from oip.isolation import environment

CUTS = (
    "2026-02-13",
    "2026-02-24",
    "2026-06-18",
    "2026-06-30",
    "2026-09-30",
    "2026-10-08",
    "2026-10-30",
    "2026-11-02",
)
START = "2021-01-01"
END = "2026-12-25"


def sources():
    for market in ("AShare", "AShareETF"):
        library = Path(os.environ["OIP_LIBRARY_ROOT"]) / market / "strategy/library"
        for src in sorted(library.glob("*/strategy.py")):
            yield market, src


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def check_metrics(output, reference):
    """Keep the website's signed drawdown and arithmetic return spread."""
    m = output["metrics"]
    full = m["full"]
    previous = base = compounded = 1.0
    for point in output["curve"]:
        nav, benchmark = point["nav"], point["benchmark"]
        compounded *= 1 + (nav / previous - benchmark / base)
        previous, base = nav, benchmark
    scaled = reference["initial_cash"] / m["initial_cash"]
    expected = {
        "n_days": full["observations"],
        "n_trades": m["trades"],
        "total_commission": m["total_fees"] * scaled,
        "total_return": full["cumulative"],
        "annualized_return": full["annualized"],
        "max_drawdown": -full["max_drawdown"],
        "volatility": full["volatility"],
        "alpha": full["alpha"],
        "beta": full["beta"],
        "sharpe_ratio": full["sharpe"],
        "calmar_ratio": full["calmar"],
        "total_excess": compounded - 1,
    }
    return all(
        math.isclose(reference[key], value, abs_tol=1e-10, rel_tol=1e-10)
        for key, value in expected.items()
    ) and math.isclose(
        full["excess"],
        reference["total_return"] - reference["benchmark_total_return"],
        abs_tol=1e-10,
        rel_tol=1e-10,
    )


def child(market, source, end, use_reference):
    from oip.engine import run
    from oip.engine.bundle import STANDARD_CASH
    from oip.engine.guard import restrict
    from oip.engine.identity import identity
    from oip.isolation import constrain

    constrain()
    reference = json.loads((source.parent / "result/summary.json").read_bytes())
    metrics = reference["metrics"]
    initial = metrics["initial_cash"]
    data = {}

    def observe(capture, result):
        for stamp, value in result.equity_curve.items():
            day = stamp.date().isoformat()
            if day in CUTS:
                data[day] = [
                    float(value),
                    digest(capture.pending[day]),
                    digest(capture.ledger[day]["signal"]),
                ]

    view = os.environ.pop("OIP_AUDIT_VIEW", None)
    restrict(source.parent, None, False, audit_root=Path(view) if view else None)
    if view:
        os.environ["OIP_DATA_DIR"] = view
    meta = identity(source.read_text("utf-8"), {"market": market})
    result = run(
        source,
        meta,
        {},
        START,
        end,
        cash=initial if use_reference else STANDARD_CASH,
        daily=True,
        observer=observe,
        expected_benchmark=meta["benchmark"],
    )
    m = result["metrics"]
    return {
        "same_cash": initial == STANDARD_CASH,
        "equity": abs(m["final_value"] / metrics["final_equity"] - 1) < 1e-6,
        "normalized": abs(m["nav"] / (metrics["final_equity"] / initial) - 1) < 1e-6,
        "benchmark": m["benchmark"] == reference["benchmark"]
        and math.isclose(
            m["full"]["benchmark_return"],
            metrics["benchmark_total_return"],
            abs_tol=1e-10,
            rel_tol=1e-10,
        ),
        "metrics": check_metrics(result, metrics) if end == END else None,
        "points": data,
        "peak_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    }


def calculate(pair, end, reference=False, *, view=None):
    name, src = pair
    local = datetime.now(ZoneInfo("Asia/Shanghai"))
    if local.weekday() < 5 and "18:20" <= local.strftime("%H:%M") < "19:25":
        raise RuntimeError("Market refresh window")
    cmd = [
        sys.executable,
        "-B",
        __file__,
        "--child",
        name,
        str(src),
        end,
        str(int(reference)),
    ]
    # Only the audit parent receives the values needed for the comparisons.
    env = environment()
    if view:
        env["OIP_AUDIT_VIEW"] = str(view)
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        timeout=300,
        check=False,
    )
    if proc.returncode:
        raise RuntimeError(f"Audit failed for {src.parent.name} on {end}")
    return json.loads(proc.stdout)


def verify(pair, cuts=True, *, view=None):
    full = calculate(pair, END, view=view)
    same_cash = full["same_cash"]
    matched = full if same_cash else calculate(pair, END, True, view=view)
    failures = []
    for day in CUTS if cuts else ():
        part = calculate(pair, day, view=view)
        e, *orders = full["points"][day]
        other, *pending = part["points"][day]
        if e != other or orders != pending:
            failures.append(day)
    return {
        "name": pair[1].parent.name,
        "same_cash": same_cash,
        "equity": matched["equity"],
        "standard_equity": full["equity"],
        "normalized": full["normalized"],
        "benchmark": full["benchmark"] and matched["benchmark"],
        "metrics": full["metrics"] and matched["metrics"],
        "cuts": len(CUTS) - len(failures) if cuts else None,
        "failures": failures,
        "peak_kib": full["peak_kib"],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--child", nargs=4, help=argparse.SUPPRESS)
    parser.add_argument(
        "--standard", action="store_true", help="Benchmark only the standard runs"
    )
    parser.add_argument(
        "--reference-symbols",
        action="store_true",
        help="Use the reference end-date symbol list for the whole audit, including cuts",
    )
    args = parser.parse_args()
    if args.child:
        market, source, end, flag = args.child
        print(json.dumps(child(market, Path(source), end, bool(int(flag)))))
        return
    with ExitStack() as stack:
        audit(args, stack)


def audit(args, stack):
    from oip.data import feeds

    pairs = list(sources())
    if len(pairs) != 28:
        raise SystemExit("Expected 28 strategies")
    start = time.monotonic()
    initial = feeds.read_feeds()
    view = removed = None
    if args.reference_symbols:
        from oip.data.reference import reference_view

        view = Path(stack.enter_context(TemporaryDirectory(prefix="oip-reference-")))
        removed = reference_view(view, END)
    failed = peak = standard_equity = reference_cash_differs = 0

    def check(pair):
        if not args.standard:
            return verify(pair, view=view)
        row = calculate(pair, END, view=view)
        row.pop("points")
        return dict(row, name=pair[1].parent.name)

    with ThreadPoolExecutor(max_workers=2) as pool:
        work = [pool.submit(check, p) for p in pairs]
        while work:
            rss = 0
            for path in Path("/proc/self/task").glob("*/children"):
                try:
                    for pid in path.read_text().split():
                        row = Path(f"/proc/{pid}/statm").read_text().split()
                        rss += int(row[1]) * os.sysconf("SC_PAGE_SIZE") // 1024
                except (OSError, IndexError):
                    continue
            peak = max(peak, rss)
            for task in work.copy():
                if not task.done():
                    continue
                row = task.result()
                standard_equity += int(row.get("standard_equity", row["equity"]))
                reference_cash_differs += int(not row["same_cash"])
                print(json.dumps(row), flush=True)
                failed += int(
                    not (
                        row["normalized"]
                        and row["benchmark"]
                        and row["metrics"]
                        and (row["equity"] or (args.standard and not row["same_cash"]))
                        and not row.get("failures")
                    )
                )
                work.remove(task)
            time.sleep(0.04)
    if feeds.read_feeds() != initial:
        raise SystemExit("Market data changed during audit. Retry with stable inputs.")
    print(
        json.dumps(
            {
                "excluded_after_reference": removed,
                "seconds": round(time.monotonic() - start, 2),
                "failed": failed,
                "standard_equity_matches": standard_equity,
                "standard_equity_mismatches": len(pairs) - standard_equity,
                "reference_cash_differs": reference_cash_differs,
                "peak_combined_kib": peak,
            }
        )
    )
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
