import os
import re
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit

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


def guest_enabled():
    return os.getenv("OIP_GUEST_ENABLED") == "1"


def allow_test_username_registration():
    return (
        os.getenv("OIP_ENV") == "test"
        and os.getenv("OIP_TEST_USERNAME_REGISTRATION") == "1"
    )


def mail_enabled():
    return bool(os.getenv("OIP_MAIL_HOST", "").strip())


def email_address(value):
    """A single ASCII mailbox, without display names, comments or header folding."""
    if not value.isascii() or "\r" in value or "\n" in value:
        raise ValueError("Invalid email")
    value = value.strip().lower()
    local, _, host = value.partition("@")
    atom = r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+"
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if (
        len(value) > 254
        or len(local) > 64
        or not re.fullmatch(rf"{atom}(\.{atom})*", local)
        or not re.fullmatch(rf"{label}(\.{label})+", host)
    ):
        raise ValueError("Invalid email")
    return value


def simulated_email(address):
    return bool(address) and address.strip().lower().endswith("@oip.test")


def reserved_email(address):
    return (
        simulated_email(address)
        or bool(address)
        and address.strip().lower().endswith("@openinvestpilot.ai")
    )


def local_host(host):
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return host.lower() == "localhost"


def validate_mail():
    if not mail_enabled():
        return
    required = ["OIP_MAIL_FROM", "OIP_PUBLIC_URL"]
    if os.getenv("OIP_MAIL_USER") or os.getenv("OIP_MAIL_PASSWORD"):
        required += ["OIP_MAIL_USER", "OIP_MAIL_PASSWORD"]
    if missing := [key for key in required if not os.getenv(key)]:
        raise ValueError("Missing " + ", ".join(missing))
    try:
        email_address(os.environ["OIP_MAIL_FROM"])
    except ValueError:
        raise ValueError("Invalid OIP_MAIL_FROM") from None
    for key, default, maximum in (
        ("OIP_MAIL_PORT", "587", 65535),
        ("OIP_MAIL_DAILY", "400", 2**31 - 1),
    ):
        try:
            if not 1 <= int(os.getenv(key, default)) <= maximum:
                raise ValueError
        except ValueError:
            raise ValueError(f"Invalid {key}") from None
    mode = os.getenv("OIP_MAIL_SECURITY", "starttls")
    if mode not in {"starttls", "ssl", "none"} or (
        mode == "none"
        and os.getenv("OIP_ENV") == "production"
        and not local_host(os.environ["OIP_MAIL_HOST"])
    ):
        raise ValueError("Invalid OIP_MAIL_SECURITY")
    try:
        value = os.environ["OIP_PUBLIC_URL"]
        site = urlsplit(value)
        if (
            not site.hostname
            or site.username is not None
            or site.port == 0
            or site.path.strip("/")
            or site.query
            or site.fragment
            or re.search(r"[\s\\]", value)
            or not (
                site.scheme == "https"
                or site.scheme == "http"
                and (local_host(site.hostname) or os.getenv("OIP_ENV") != "production")
            )
        ):
            raise ValueError
    except ValueError:
        raise ValueError("Invalid OIP_PUBLIC_URL") from None


def validate_turnstile():
    site = os.getenv("OIP_TURNSTILE_SITE") or ""
    key = os.getenv("OIP_TURNSTILE_SECRET") or ""
    if bool(site) != bool(key):
        raise ValueError("Set OIP_TURNSTILE_SITE and OIP_TURNSTILE_SECRET together")
    # Cloudflare documents three families of dummy keys for local tests.
    if os.getenv("OIP_ENV") == "production" and any(
        re.fullmatch(r"[123]x0{20,31}(AA|AB|BB|FF)", value) for value in (site, key)
    ):
        raise ValueError("Turnstile test keys are forbidden in production")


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
        # RDS CA certificates can omit the critical bit on basicConstraints.
        # Keep chain and hostname validation on this DB-only context.
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        return url, {"ssl": context}
    if mode == "bundled" and not external and source is None:
        # The bundled leaf has DNS:mysql. Its auto-generated CA predates strict X.509.
        # Trust only that CA mounted by Compose. Never use this for remote hosts.
        ca = os.getenv("OIP_DB_CA")
        if not ca:
            raise ValueError("Missing bundled MySQL CA")
        context = ssl.create_default_context(cafile=ca)
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
        return url, {"ssl": context}
    if mode != "disabled" or (external and os.getenv("OIP_ENV") == "production"):
        raise ValueError(
            f"External MySQL requires {prefix}TLS=verify_identity in production"
        )
    return url, {}
