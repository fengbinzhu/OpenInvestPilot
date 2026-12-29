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


def database_settings(source=None):
    """Use the same connection policy for Alembic, services and offline tools."""
    import ssl

    from sqlalchemy.engine import URL, make_url
    from sqlalchemy.exc import ArgumentError

    try:
        if source is None and os.getenv("OIP_DB_HOST"):
            url = URL.create(
                "mysql+asyncmy",
                host=os.environ["OIP_DB_HOST"],
                port=int(os.getenv("OIP_DB_PORT", "3306")),
                username=os.environ["OIP_DB_USER"],
                password=os.environ["OIP_DB_PASSWORD"],
                database=os.environ["OIP_DB_NAME"],
            )
            if not url.username or not url.password or not 1 <= url.port <= 65535:
                raise ValueError
        else:
            url = make_url(source if source is not None else os.environ["DATABASE_URL"])
        if (
            url.drivername not in {"sqlite+aiosqlite", "mysql+asyncmy"}
            or not url.database
        ):
            raise ValueError
    except (ArgumentError, KeyError, TypeError, ValueError):
        raise ValueError("Invalid DATABASE_URL or MySQL settings") from None
    if url.drivername == "sqlite+aiosqlite":
        return url, {}
    external = os.getenv("OIP_DB_EXTERNAL") == "1" or url.host != "mysql"
    prefix = "OIP_SOURCE_DB_" if source is not None else "OIP_DB_"
    mode = os.getenv(prefix + "TLS", "disabled")
    if mode == "verify_identity":
        context = ssl.create_default_context(cafile=os.getenv(prefix + "CA") or None)
        return url, {"ssl": context}
    if mode == "bundled" and not external and source is None:
        # MySQL generates its own per-volume CA and a leaf without a Docker DNS SAN.
        # Trust only that CA mounted by Compose. Never use this for remote hosts.
        ca = os.getenv("OIP_DB_CA")
        if not ca:
            raise ValueError("Missing bundled MySQL CA")
        context = ssl.create_default_context(cafile=ca)
        context.check_hostname = False
        return url, {"ssl": context}
    if mode != "disabled" or (external and os.getenv("OIP_ENV") == "production"):
        raise ValueError(
            f"External MySQL requires {prefix}TLS=verify_identity in production"
        )
    return url, {}
