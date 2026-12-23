"""Process configuration, private rotating logs and service readiness."""

import json
import logging
import multiprocessing
import os
import sys
import time
from datetime import date
from logging.handlers import RotatingFileHandler
from pathlib import Path

from sqlalchemy.engine import make_url

from oip.config import generation_timeout, secret, slippage, tolerance
from oip.data import symbol


def validate(role):
    for key in ("OIP_DATA_DIR", "OIP_CACHE_DIR", "OIP_STRATEGY_DIR", "DATABASE_URL"):
        if not os.getenv(key):
            raise ValueError(f"Missing {key}")
    if not Path(os.environ["OIP_DATA_DIR"]).is_dir():
        raise ValueError("OIP_DATA_DIR is unavailable")
    try:
        url = make_url(os.environ["DATABASE_URL"])
        if (
            url.drivername not in {"sqlite+aiosqlite", "mysql+asyncmy"}
            or not url.database
        ):
            raise ValueError
    except Exception:  # noqa: BLE001 - do not echo credentials
        raise ValueError("Invalid DATABASE_URL") from None
    if role == "api":
        if not os.getenv("OIP_SECRET_KEY"):
            raise ValueError("Missing OIP_SECRET_KEY")
        secret()
        if (
            os.getenv("OIP_ENV") == "production"
            and os.getenv("OIP_COOKIE_SECURE") != "1"
        ):
            raise ValueError("Production requires OIP_COOKIE_SECURE=1")
    if os.getenv("OIP_ENV", "development") not in {"production", "development", "test"}:
        raise ValueError("Invalid OIP_ENV")
    for key in ("OIP_COOKIE_SECURE", "OIP_REPLAY"):
        if os.getenv(key, "0") not in {"0", "1"}:
            raise ValueError(f"Invalid {key}")
    for key in ("OIP_ASOF", "OIP_STANDARD_START", "OIP_TIME_START"):
        if os.getenv(key):
            try:
                date.fromisoformat(os.environ[key])
            except ValueError:
                raise ValueError(f"Invalid {key}") from None
    import math

    for key in (
        "OIP_TIMEOUT",
        "OIP_WATCH_SECONDS",
        "OIP_GENERATION_TIMEOUT",
        "OIP_DAILY_WORKERS",
        "OIP_COST_THRESHOLD",
        "OIP_SIGNAL_THRESHOLD",
        "OIP_AUTH_LIMIT",
        "OIP_MEDIA_TOTAL_MB",
        "OIP_AI_DAILY",
        "OIP_EVOLVE_DAILY",
        "OIP_CHILD_MEMORY_MB",
        "OIP_EQUITY_TOLERANCE",
        "OIP_SLIPPAGE_BPS",
        "OIP_USD_CNY",
    ):
        try:
            value = float(os.getenv(key, "1"))
            if (
                not math.isfinite(value)
                or value < 0
                or (
                    not value
                    and key
                    not in {
                        "OIP_COST_THRESHOLD",
                        "OIP_SIGNAL_THRESHOLD",
                        "OIP_EQUITY_TOLERANCE",
                        "OIP_SLIPPAGE_BPS",
                    }
                )
            ):
                raise ValueError
            if key in {
                "OIP_DAILY_WORKERS",
                "OIP_CHILD_MEMORY_MB",
                "OIP_AUTH_LIMIT",
                "OIP_MEDIA_TOTAL_MB",
                "OIP_AI_DAILY",
                "OIP_EVOLVE_DAILY",
            }:
                int(os.getenv(key, "1"))
            if key == "OIP_SIGNAL_THRESHOLD" and value > 1:
                raise ValueError
        except ValueError:
            raise ValueError(f"Invalid {key}") from None
    ai = [os.getenv(k) or "" for k in ("OIP_AI_URL", "OIP_AI_KEY", "OIP_AI_MODEL")]
    if any(ai) and not (all(ai) and ai[0].startswith(("https://", "http://"))):
        raise ValueError("Set OIP_AI_URL, OIP_AI_KEY and OIP_AI_MODEL together")
    if role == "api":
        from oip.api.social import validate as providers

        providers()
    if os.getenv("OIP_EVOLVE_EFFORT") not in {None, "", "low", "medium", "high"}:
        raise ValueError("Invalid OIP_EVOLVE_EFFORT")
    tolerance()
    slippage()
    generation_timeout()
    symbol(os.getenv("OIP_BENCHMARK", "sh.000300"))
    try:
        if not isinstance(json.loads(os.getenv("OIP_COLUMNS") or "{}"), dict):
            raise TypeError
        if os.getenv("OIP_GENERATOR_CMD"):
            args = json.loads(os.environ["OIP_GENERATOR_CMD"])
            if (
                not isinstance(args, list)
                or not args
                or not all(isinstance(x, str) and x for x in args)
            ):
                raise ValueError
    except (TypeError, ValueError):
        raise ValueError("Invalid OIP_COLUMNS or OIP_GENERATOR_CMD JSON") from None


def setup(role):
    validate(role)
    handlers = [logging.StreamHandler()]
    if os.getenv("OIP_LOG_DIR"):
        folder = Path(os.environ["OIP_LOG_DIR"])
        folder.mkdir(parents=True, exist_ok=True)
        # Each API process rotates its own file: api-1.log, api-2.log and so on.
        process = multiprocessing.current_process()
        name = role
        if multiprocessing.parent_process():
            name += "-" + process.name.rsplit("-", 1)[-1]
        handlers.append(
            RotatingFileHandler(
                folder / f"{name}.log",
                maxBytes=10 * 1024 * 1024,
                backupCount=5,
                encoding="utf8",
            )
        )
    for handler in handlers:
        handler.setFormatter(
            logging.Formatter(
                "%(asctime)s %(levelname)s %(name)s job=%(job)s %(message)s",
                defaults={"job": "-"},
            )
        )
    logging.basicConfig(handlers=handlers, level=logging.INFO, force=True)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    # Otherwise every chat message writes the address of the AI service to the log.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger(__name__).info("Starting %s", role)


def beat(role):
    if os.getenv("OIP_HEARTBEAT"):
        Path("/tmp/oip-" + role).touch()


if __name__ == "__main__":
    path = Path("/tmp/oip-" + sys.argv[1])
    sys.exit(
        int(
            not path.is_file()
            or time.time() - path.stat().st_mtime
            > max(
                60,
                float(os.getenv("OIP_WATCH_SECONDS", "60")) * 2 + 20,
                float(os.getenv("OIP_TIMEOUT", "900")) + 30,
                generation_timeout() + 30 if sys.argv[1] == "queue" else 0,
            )
        )
    )
