import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
if not os.getenv("OIP_CHILD"):
    load_dotenv(ROOT / ".env")


def tolerance():
    from math import isfinite

    value = float(os.getenv("OIP_EQUITY_TOLERANCE", "0.01"))
    if not isfinite(value) or value < 0:
        raise ValueError("Invalid OIP_EQUITY_TOLERANCE")
    return value


def generation_timeout():
    return float(os.getenv("OIP_GENERATION_TIMEOUT", "21600"))


def strategy_dir():
    return Path(os.environ["OIP_STRATEGY_DIR"]).resolve()


def slippage(value=None):
    bps = float(os.getenv("OIP_SLIPPAGE_BPS", "5") if value is None else value)
    if not 0 <= bps < 10000:
        raise ValueError("OIP_SLIPPAGE_BPS must be in [0,10000)")
    return bps


def secret():
    key = os.environ["OIP_SECRET_KEY"]
    if len(key) < 32:
        raise ValueError(
            "Set OIP_SECRET_KEY to a random secret of at least 32 characters"
        )
    return key.encode()


def benchmark_code():
    return os.getenv("OIP_BENCHMARK", "sh.000300")


def defaults(start, end, benchmark=None, slippage_bps=None):
    return {
        "initial_cash": 1_000_000.0,
        "commission_rate": 0.0005,
        "stamp_tax_rate": 0.001,
        "slippage": {"type": "percent", "value": slippage(slippage_bps) / 10000},
        "start_time": start,
        "end_time": end,
        "history_depth": 252,
        "lot_size": 100,
        "t_plus_one": True,
    }, benchmark or benchmark_code()
