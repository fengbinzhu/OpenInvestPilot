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
from tempfile import gettempdir

from oip.calendar_clock import publish_time
from oip.config import (
    database_settings,
    generation_timeout,
    secret,
    tolerance,
    validate_mail,
    validate_turnstile,
)
from oip.engine.bundle import engine_hash


def validate(role):
    if os.getenv("OIP_ENV", "development") not in {"production", "development", "test"}:
        raise ValueError("Invalid OIP_ENV")
    test_signup = os.getenv("OIP_TEST_USERNAME_REGISTRATION", "0")
    if test_signup not in {"0", "1"}:
        raise ValueError("Invalid OIP_TEST_USERNAME_REGISTRATION")
    if test_signup == "1" and os.getenv("OIP_ENV") != "test":
        raise ValueError("OIP_TEST_USERNAME_REGISTRATION requires OIP_ENV=test")
    if role in {"api", "mail"}:
        validate_mail()
        if not os.getenv("OIP_SECRET_KEY"):
            raise ValueError("Missing OIP_SECRET_KEY")
        secret()
    if role == "mail":
        database_settings()
        return
    for key in ("OIP_DATA_DIR", "OIP_CACHE_DIR", "OIP_STRATEGY_DIR"):
        if not os.getenv(key):
            raise ValueError(f"Missing {key}")
    if not Path(os.environ["OIP_DATA_DIR"]).is_dir():
        raise ValueError("OIP_DATA_DIR is unavailable")
    database_settings()
    if role == "api":
        validate_turnstile()
        if (
            os.getenv("OIP_ENV") == "production"
            and os.getenv("OIP_COOKIE_SECURE") != "1"
        ):
            raise ValueError("Production requires OIP_COOKIE_SECURE=1")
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
        "OIP_BACKTEST_ACTIVE",
        "OIP_BACKTEST_DAILY",
        "OIP_CHILD_MEMORY_MB",
        "OIP_EQUITY_TOLERANCE",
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
                "OIP_BACKTEST_ACTIVE",
                "OIP_BACKTEST_DAILY",
            }:
                int(os.getenv(key, "1"))
            if key == "OIP_SIGNAL_THRESHOLD" and value > 1:
                raise ValueError
        except ValueError:
            raise ValueError(f"Invalid {key}") from None
    from oip.ai.settings import validate as validate_models

    validate_models()
    if role == "api":
        from oip.api.social import validate as providers

        providers()
    if os.getenv("OIP_EVOLVE_EFFORT") not in {None, "", "low", "medium", "high"}:
        raise ValueError("Invalid OIP_EVOLVE_EFFORT")
    publish_time()
    tolerance()
    engine_hash()
    generation_timeout()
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


def access_path(record):
    # Access logs need the path, never OAuth codes or signed unsubscribe links.
    if isinstance(record.args, tuple) and len(record.args) == 5:
        client, method, path, version, status = record.args
        record.args = client, method, path.partition("?")[0], version, status
    return True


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
    logging.getLogger("uvicorn.access").addFilter(access_path)
    # Otherwise every chat message writes the address of the AI service to the log.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger(__name__).info("Starting %s", role)


def beat(role):
    if os.getenv("OIP_HEARTBEAT"):
        (Path(gettempdir()) / ("oip-" + role)).touch()


if __name__ == "__main__":
    path = Path(gettempdir()) / ("oip-" + sys.argv[1])
    sys.exit(
        int(
            not path.is_file()
            or time.time() - path.stat().st_mtime
            > max(
                60,
                float(os.getenv("OIP_WATCH_SECONDS", "180")) * 2 + 20,
                float(os.getenv("OIP_TIMEOUT", "900")) + 30
                if sys.argv[1] != "mail"
                else 0,
                generation_timeout() + 30 if sys.argv[1] == "queue" else 0,
            )
        )
    )
