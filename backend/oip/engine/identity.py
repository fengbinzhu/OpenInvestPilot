"""Resolve immutable, declarative execution metadata without importing user code."""

import ast
import re

from oip.data.feeds import synthetic
from oip.engine.bundle import MARKETS, configure, load, rules


def declarations(source):
    tree = ast.parse(source.removeprefix("\ufeff"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef))
    values = {}
    for node in cls.body:
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        for target in targets:
            if isinstance(target, ast.Name) and target.id in {
                "symbols",
                "universe",
                "rebalance",
                "freq",
            }:
                try:
                    values[target.id] = ast.literal_eval(node.value)
                except (ValueError, TypeError):
                    raise ValueError(
                        "Use literal values for symbols, universe and schedule"
                    ) from None
    return values


def identity(source, meta):
    declared = declarations(source)
    market = meta.get("market", "AShare")
    if market not in MARKETS:
        raise ValueError("Unknown market")
    pool = meta.get("pool") or declared.get("symbols") or []
    if not isinstance(pool, (tuple, list)) or not all(
        isinstance(s, str) and re.fullmatch(r"(SH|SZ)\.\d{6}", s.upper()) for s in pool
    ):
        raise ValueError("Invalid stock pool")
    pool = [s.lower() for s in pool]
    config = rules(market)
    universe = (
        None
        if pool
        else (
            declared.get("universe")
            or meta.get("universe")
            or config["default_universe"]
        )
    )
    if universe is not None and not re.fullmatch("[a-zA-Z0-9_]{1,64}", str(universe)):
        raise ValueError("Invalid universe")
    if declared.get("freq", "1d") not in {"1d", "daily", "d"}:
        raise ValueError("Only daily bars are supported")
    cadence = str(declared.get("rebalance", "1d"))
    if not re.fullmatch(r"[0-9a-zA-Z:]{1,32}", cadence):
        raise ValueError("Invalid rebalance frequency")
    load()
    from aqtrader.strategy.schedule import RebalanceSchedule

    try:
        RebalanceSchedule.parse(cadence)
    except ValueError:
        raise ValueError("Invalid rebalance frequency") from None
    if (
        universe
        and universe not in config["universe_benchmarks"]
        and universe != config["default_universe"]
    ):
        raise ValueError("Unknown market universe")
    if synthetic():
        benchmark = "sh.000300"
    else:
        # Use the engine's resolver. The worker checks the name again against
        # the completed result in case the selected bundle has changed.
        benchmark = configure(market, None, {}).resolve_benchmark_key(universe)
    return {
        "engine": "aqtrader",
        "market": market,
        "universe": universe,
        "pool": pool,
        "benchmark": benchmark,
        "rebalance_frequency": cadence,
    }


def signal_type(pool):
    """Only an explicit investment set gives a reliable count for user code."""
    if not pool:
        return None
    return "time_series" if len(set(pool)) == 1 else "cross_sectional"


def version_fields(meta):
    fields = {
        k: meta[k]
        for k in ("engine", "market", "universe", "benchmark", "rebalance_frequency")
    }
    fields["signal_type"] = signal_type(meta.get("pool"))
    return fields
