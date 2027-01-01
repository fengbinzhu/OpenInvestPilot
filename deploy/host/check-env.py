#!/usr/bin/python3 -IB
"""Read only the deployment dotenv. Never log values or consult the shell environment."""

import hashlib
import os
import re
import runpy
import ssl
import stat
import sys
from pathlib import Path
from urllib.parse import urlsplit

BASE = Path("/pan1/web")
FIXED = {
    "OIP_ENV": "production",
    "OIP_COOKIE_SECURE": "1",
    "OIP_GUEST_ENABLED": "0",
    "OIP_PUBLIC_URL": "https://openinvestpilot.ai",
    "OIP_PUBLISH_TIME": "19:30",
    "OIP_BIND_ADDRESS": "0.0.0.0",
    "OIP_CERT_DIR": "/pan1/web/certs",
    "OIP_DB_TLS": "verify_identity",
}
GROUPS = {
    "正式站": tuple(FIXED),
    "版本和引擎": ("OIP_SHA", "OIP_IMAGE", "OIP_ENGINE_HASH"),
    "会话密钥": ("OIP_SECRET_KEY",),
    "数据库地址和端口": ("OIP_DB_HOST", "OIP_DB_PORT"),
    "数据库名称": ("OIP_DB_NAME",),
    "业务用户": ("OIP_DB_USER", "MYSQL_PASSWORD"),
    "迁移用户": ("OIP_DB_MIGRATE_USER", "MYSQL_MIGRATE_PASSWORD"),
    "数据库 CA": ("OIP_DB_CA_FILE",),
    "邮件": (
        "OIP_MAIL_HOST",
        "OIP_MAIL_FROM",
        "OIP_MAIL_USER",
        "OIP_MAIL_PASSWORD",
        "OIP_MAIL_PORT",
        "OIP_MAIL_SECURITY",
        "OIP_MAIL_DAILY",
    ),
    "Turnstile": ("OIP_TURNSTILE_SITE", "OIP_TURNSTILE_SECRET"),
    "AI": ("OIP_AI_URL", "OIP_AI_MODEL", "OIP_AI_KEY"),
    "AI 选项": (
        "OIP_AI_MODELS",
        "OIP_AI_VAULT_KEY",
        "OIP_AI_CREDITS_ENABLED",
        "OIP_AI_INITIAL_CREDITS",
        "OIP_AI_TOKENS_PER_CREDIT",
        "OIP_AI_SITE_DAILY",
        "OIP_AI_DAILY",
        "OIP_EVOLVE_DAILY",
        "OIP_EVOLVE_EFFORT",
    ),
    "回测限量": ("OIP_BACKTEST_ACTIVE", "OIP_BACKTEST_DAILY"),
    "Google 登录": ("OIP_GOOGLE_ID", "OIP_GOOGLE_SECRET"),
}
OPTIONAL = {"邮件", "Turnstile", "AI", "AI 选项", "Google 登录", "回测限量"}
EMPTY, OK, BAD = "未填", "已填", "格式不对"


def parse(path, *, literals=None, original=None):
    """Read one restricted file, preserving original literals for safe subsets."""
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) != 0o600
            or info.st_size > 65536
        ):
            raise ValueError
        content = stream.read(65537)
        after = os.fstat(stream.fileno())
        if len(content) != info.st_size or info.st_mtime_ns != after.st_mtime_ns:
            raise ValueError
    if original is not None:
        original.extend(content)
    allowed = {key for group in GROUPS.values() for key in group}
    env = {}
    for raw in content.decode("utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or key not in allowed or key in env:
            raise ValueError
        if literals is not None:
            literals[key] = value
        # Compose single quotes keep $, # and spaces literal. No shell evaluation.
        if re.fullmatch(r"'(?:[^'\\]|\\.)*'", value):
            value = value[1:-1].replace("\\'", "'")
        elif re.search(r"""[\s$#"'\\\x00]""", value):
            raise ValueError
        if any(ord(c) < 32 for c in value):
            raise ValueError
        env[key] = value
    return env


def number(value, limit=65535):
    return value.isascii() and value.isdecimal() and 0 < int(value) <= limit


def hostname(value):
    return (
        len(value) <= 253
        and "." in value
        and all(
            re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", part)
            for part in value.split(".")
        )
    )


def ca_file(value, base):
    path = Path(value)
    if (
        not path.is_absolute()
        or not path.is_relative_to(base)
        or path.resolve(strict=True) != path
        or path.suffix.lower() not in (".pem", ".crt", ".cer")
        or not path.is_file()
        or path.stat().st_size > 8 * 1024 * 1024
        or ":" in value
    ):
        return False
    info = path.stat()
    if not (
        info.st_mode & 4
        or info.st_gid == 10001
        and info.st_mode & 0o40
        or info.st_uid == 10001
        and info.st_mode & 0o400
    ):
        return False
    if b"PRIVATE KEY" in path.read_bytes():
        return False
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=value)
    return context.cert_store_stats()["x509_ca"] > 0


def ai_settings():
    # The installed standalone checker uses a vetted local copy of the
    # dependency-free runtime validator. Never import the working tree there.
    folder = Path(__file__).resolve().parent
    source = folder / "ai_settings.py"
    if folder.name == "host":
        source = folder.parents[1] / "backend" / "oip" / "ai" / "settings.py"
    return runpy.run_path(str(source))


def validate_ai(env):
    ai_settings()["validate"](env)
    if env.get("OIP_AI_URL") and urlsplit(env["OIP_AI_URL"]).scheme != "https":
        raise ValueError
    if env.get("OIP_EVOLVE_EFFORT") not in (None, "", "low", "medium", "high"):
        raise ValueError
    for key in ("OIP_AI_DAILY", "OIP_EVOLVE_DAILY"):
        if env.get(key) and not number(env[key], 2**31 - 1):
            raise ValueError


def valid(group, values, env, base):
    if group == "正式站":
        return all(env[k] == v for k, v in FIXED.items())
    if group == "版本和引擎":
        sha, image, engine_hash = values
        return (
            re.fullmatch(r"[0-9a-f]{40}", sha)
            and image == "oip-release:" + sha
            and re.fullmatch(r"[0-9a-f]{64}", engine_hash)
            and (base / "releases" / sha / "deploy" / "production.yml").is_file()
            and hashlib.sha256(
                (base / "engine" / engine_hash / "bundle.json").read_bytes()
            ).hexdigest()
            == engine_hash
        )
    if group == "会话密钥":
        return 32 <= len(values[0]) <= 512 and len(set(values[0])) >= 8
    if group == "数据库地址和端口":
        host, port = values
        return hostname(host) and not host.replace(".", "").isdigit() and number(port)
    if group == "数据库名称":
        return re.fullmatch(r"[A-Za-z0-9_-]{1,64}", values[0])
    if group in {"业务用户", "迁移用户"}:
        name, password = values
        if group == "迁移用户" and (
            name == env.get("OIP_DB_USER") or password == env.get("MYSQL_PASSWORD")
        ):
            return False
        return (
            re.fullmatch(r"[A-Za-z0-9_-]{1,32}", name)
            and name.lower() != "root"
            and password.strip()
        )
    if group == "数据库 CA":
        return ca_file(values[0], base)
    if group == "邮件":
        host, sender, user, password, port, security, daily = values
        return (
            hostname(host)
            and len(sender) <= 254
            and re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", sender)
            and sender.isascii()
            and bool(user) == bool(password)
            and number(port or "587")
            and security in {"", "starttls", "ssl"}
            and number(daily or "400", 2**31 - 1)
        )
    if group in {"AI", "AI 选项"}:
        validate_ai(env)
        return True
    if any(re.search(r"\s", token) for token in values):
        return False
    if group == "Turnstile":
        return all(
            re.fullmatch(r"[\w.-]{8,512}", token, flags=re.ASCII)
            and not re.fullmatch(r"[123]x0{20,31}(AA|AB|BB|FF)", token)
            for token in values
        )
    if group == "回测限量":
        return all(not n or number(n, 2**31 - 1) for n in values)
    if group == "Google 登录":
        return (
            re.fullmatch(r"[\w-]+\.apps\.googleusercontent\.com", values[0])
            and len(values[1]) >= 8
        )
    return False


def check(base):
    try:
        env = parse(base / "service.env")
    except FileNotFoundError:
        return {"配置文件": EMPTY}
    except (OSError, ValueError):
        return {"配置文件": BAD}
    states = {"配置文件": OK}
    for name, keys in GROUPS.items():
        values = [env.get(key, "") for key in keys]
        if not any(values):
            states[name] = EMPTY
            continue
        try:
            complete = all(values) or name in {"邮件", "AI 选项", "回测限量"}
            states[name] = OK if complete and valid(name, values, env, base) else BAD
        except (OSError, ValueError, KeyError, RuntimeError):
            states[name] = BAD
    return states


def main():
    try:
        states = check(BASE)
    except (OSError, ValueError, OverflowError, RuntimeError, KeyError):
        states = {"配置文件": BAD}
    for group, status in states.items():
        print(group, status)
    return int(
        any(v == BAD or v == EMPTY and k not in OPTIONAL for k, v in states.items())
    )


if __name__ == "__main__":
    sys.exit(main())
