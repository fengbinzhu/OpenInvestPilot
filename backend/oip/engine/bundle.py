"""Resolve market rules from an explicitly selected immutable engine."""

import hashlib
import json
import os
import sys
from functools import lru_cache
from pathlib import Path

MARKETS = ("AShare", "AShareETF")
MISSING = "aqtrader unavailable. Assemble the engine and set OIP_ENGINE_DIR."
STANDARD_CASH = 10_000_000.0
LEGACY = "旧引擎，不能再运行"


def selected():
    path = os.getenv("OIP_ENGINE_DIR")
    if not path:
        raise ValueError(MISSING)
    return Path(path).resolve()


@lru_cache(maxsize=8)
def verify(root):
    try:
        content = (root / "bundle.json").read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        manifest = json.loads(content)
        if root.name != digest or manifest["abi"] != "cp313" or manifest["format"] != 1:
            raise ValueError
        files = manifest["files"]
        for name in (
            "aqtrader_rs.so",
            "aqfactor_rs.so",
            "markets.json",
            "aqtrader/__init__.py",
            "aqfactor/__init__.py",
        ):
            if name not in files:
                raise ValueError
        for name, key in files.items():
            path = root / name
            if (
                not path.resolve().is_relative_to(root)
                or hashlib.sha256(path.read_bytes()).hexdigest() != key
            ):
                raise ValueError
        return digest, json.loads((root / "markets.json").read_bytes())
    except (OSError, KeyError, ValueError, TypeError):
        raise ValueError(MISSING) from None


def engine_hash():
    return verify(selected())[0]


def load():
    root = selected()
    verify(root)
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    try:
        import aqfactor
        import aqfactor_rs
        import aqtrader
        import aqtrader_rs

        for module in (aqtrader, aqfactor, aqtrader_rs, aqfactor_rs):
            if not Path(module.__file__).resolve().is_relative_to(root):
                raise ValueError(MISSING)
        return aqtrader
    except (ImportError, OSError):
        raise ValueError(MISSING) from None


def rules(market):
    if market not in MARKETS:
        raise ValueError("Unknown market")
    return verify(selected())[1][market]


def configure(market, cache, aliases):
    aq = load()
    from aqtrader.config import CostConfig, ExecutionConfig, MarketProfile, RiskConfig

    settings = rules(market).copy()
    p = settings.pop("profile").copy()
    profile = MarketProfile(
        cost=CostConfig(**p.pop("cost")),
        execution=ExecutionConfig(**p.pop("execution")),
        risk=RiskConfig(**p.pop("risk")),
        **p,
    )
    settings["field_aliases"] = settings["field_aliases"] or aliases
    return aq.MarketConfig(name=market, profile=profile, cache_dir=cache, **settings)


def options(market, start, end, cash=STANDARD_CASH):
    profile = rules(market)["profile"]
    cost = profile["cost"]
    return {
        "name": "aqtrader",
        "initial_cash": float(cash),
        **{
            k: cost[k]
            for k in (
                "commission_rate",
                "stamp_tax_rate",
                "transfer_fee_rate",
                "min_commission",
            )
        },
        "slippage": {"type": cost["slippage_type"], "value": cost["slippage_value"]},
        "price_mode": "adjusted",
        "fill_policy": profile["execution"]["fill_policy"],
        "start_time": start,
        "end_time": end,
        "lot_size": 100,
        "t_plus_one": profile["sellable_after_days"] == 1,
    }
