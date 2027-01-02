"""Small immutable artifacts for completed rounds. Never put chart data in polling JSON."""

import json
from pathlib import Path

from oip.config import strategy_dir
from oip.metrics import period


def folder(job, n):
    return strategy_dir() / "evolve" / job / str(n)


def sample(curve, count=160):
    size = min(count, len(curve))
    points = []
    for i in range(size):
        p = curve[i * (len(curve) - 1) // max(1, size - 1)]
        points.append([p["date"], round(p["nav"], 8)])
    return points


def write_curve(path: Path, curve):
    target = path / "train.json"
    tmp = target.with_suffix(".part")
    tmp.write_text(json.dumps(sample(curve), allow_nan=False), "utf8")
    tmp.replace(target)


def read_curve(job, n):
    try:
        return json.loads((folder(job, n) / "train.json").read_text("utf8"))
    except FileNotFoundError:
        return None


def holdout(curve, trades):
    stats = period(curve) or {}
    keys = ("annualized", "cumulative", "max_drawdown", "sharpe", "excess")
    return {k: stats.get(k) for k in keys} | {"trades": len(trades)}


def recommendation(items):
    return max(
        (i for i in items if not i.get("error") and i.get("score") is not None),
        key=lambda i: (i["score"], -i["n"]),
        default={"n": 0},
    )["n"]


def saves(job):
    state = job.snapshot
    saved = dict(job.inputs.get("saved", {}))
    legacy = {k: state[k] for k in ("adopted", "copied") if state.get(k)}
    if legacy and state.get("best"):
        saved[str(state["best"])] = legacy
    return saved


def automatic(state, n):
    key = "base" if n == 0 else "best" if n == state.get("best") else None
    return (state.get("test_result") or {}).get(key)
