"""Optional model access. Missing configuration never grants a new capability."""

import base64
import binascii
import os
import re
from urllib.parse import urlsplit

# Hard request timeouts are shared by callers and credit recovery.
CHAT_SECONDS = 600
EVOLVE_SECONDS = 1200

PLATFORM = "platform"
SERVICES = {
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "kimi_cn": "https://api.moonshot.cn/v1",
    "kimi_global": "https://api.moonshot.ai/v1",
    "custom": "",
}
MODEL = re.compile(r"[A-Za-z0-9_][A-Za-z0-9:._/+@-]{0,159}")
# Every optional integer is bounded to keep credit amounts inside a BIGINT.
OPTIONS = {
    "OIP_AI_INITIAL_CREDITS": (2000, 0, 1_000_000_000),
    "OIP_AI_TOKENS_PER_CREDIT": (10, 1, 1_000_000),
    "OIP_AI_SITE_DAILY": (0, 0, 100_000_000),
}


class Denied(Exception):
    """A fixed error code, never upstream or form data."""

    def __init__(self, reason, status=400):
        self.reason = reason
        self.status = status
        super().__init__(reason)


def valid_model(model):
    return isinstance(model, str) and bool(MODEL.fullmatch(model)) and ".." not in model


def models(env=None):
    env = os.environ if env is None else env
    if not env.get("OIP_AI_URL"):
        return ()
    default = env.get("OIP_AI_MODEL", "")
    choices = tuple(s.strip() for s in (env.get("OIP_AI_MODELS") or default).split(","))
    if (
        default not in choices
        or len(choices) > 64
        or len(set(choices)) != len(choices)
        or not all(map(valid_model, choices))
        or any(
            len(env.get("OIP_AI_KEY", "")) >= 8 and env["OIP_AI_KEY"] in name
            for name in choices
        )
    ):
        raise ValueError("Invalid OIP_AI_MODELS or OIP_AI_MODEL")
    return choices


def vault_key(env=None):
    env = os.environ if env is None else env
    value = env.get("OIP_AI_VAULT_KEY") or ""
    if not value:
        return None

    def decode(secret):
        if re.fullmatch("[0-9a-fA-F]{64}", secret):
            return bytes.fromhex(secret)
        if re.fullmatch("[A-Za-z0-9_-]{43}=?", secret):
            try:
                return base64.urlsafe_b64decode(secret.rstrip("=") + "=")
            except (binascii.Error, ValueError):
                pass
        return b""

    raw = decode(value)
    if len(raw) != 32:
        raise ValueError("Invalid OIP_AI_VAULT_KEY")
    for name in ("OIP_SECRET_KEY", "OIP_AI_KEY"):
        other = env.get(name, "")
        if raw in {other.encode(), decode(other)}:
            raise ValueError("Use a separate OIP_AI_VAULT_KEY")
    return raw


def number(key, env=None):
    env = os.environ if env is None else env
    default, low, high = OPTIONS[key]
    value = env.get(key) or str(default)
    if not re.fullmatch("[0-9]{1,10}", value) or not low <= int(value) <= high:
        raise ValueError("Invalid " + key)
    return int(value)


def credits_enabled():
    return os.getenv("OIP_AI_CREDITS_ENABLED") == "1"


def validate(env=None):
    env = os.environ if env is None else env
    address, key, model = (
        env.get(k) or "" for k in ("OIP_AI_URL", "OIP_AI_KEY", "OIP_AI_MODEL")
    )
    if address or key or model:
        message = "Set OIP_AI_URL, OIP_AI_KEY and OIP_AI_MODEL together"
        try:
            target = urlsplit(address)
            port = target.port
        except ValueError:
            raise ValueError(message) from None
        if (
            not (key and address and model)
            or target.scheme not in {"https", "http"}
            or not target.hostname
            or target.username is not None
            or target.query
            or target.fragment
            or port == 0
            or any(c.isspace() for c in address + key)
            or not key.isascii()
        ):
            raise ValueError(message)
        models(env)
    elif env.get("OIP_AI_MODELS"):
        raise ValueError("OIP_AI_MODELS requires a default model")
    vault_key(env)
    if (env.get("OIP_AI_CREDITS_ENABLED") or "0") not in {"0", "1"}:
        raise ValueError("Invalid OIP_AI_CREDITS_ENABLED")
    for k in OPTIONS:
        number(k, env)


def configured():
    return bool(models() or vault_key())
