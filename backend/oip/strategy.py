"""Trusted, administrator-installed strategies only. No upload or remote evaluation."""

import hashlib
import inspect
import json
from pathlib import Path

from oip.data import symbol


class Strategy:
    def __init__(self, params):
        self.params = params

    def on_bar(self, day, closes):
        """Return target lots by symbol, or None to hold."""
        raise NotImplementedError


def check_params(limits, params):
    if not isinstance(params, dict) or set(params) != set(limits):
        raise ValueError(f"Expected parameters: {', '.join(limits)}")
    for key, (lo, hi) in limits.items():
        if type(params[key]) is not int or not lo <= params[key] <= hi:
            raise ValueError(f"{key} must be an integer in [{lo}, {hi}]")


def fingerprint(path):
    h = hashlib.sha256()
    for name in ("strategy.py", "params.json", "version.json"):
        h.update((Path(path) / name).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def validate_strategy(path):
    path = Path(path)
    try:
        namespace = {"__name__": "oip_local_strategy"}
        code = path / "strategy.py"
        exec(compile(code.read_bytes(), str(code), "exec"), namespace)  # noqa: S102 - trusted local files only
        cls = namespace.get("Pilot")
        if not inspect.isclass(cls) or not issubclass(cls, Strategy) or cls is Strategy:
            raise ValueError("Pilot must inherit oip.strategy.Strategy")
        if (
            cls.on_bar is Strategy.on_bar
            or not inspect.isfunction(cls.on_bar)
            or inspect.iscoroutinefunction(cls.on_bar)
        ):
            raise ValueError("Implement synchronous on_bar(self, day, closes)")
        try:
            inspect.signature(cls.on_bar).bind(None, None, None)
        except TypeError as exc:
            raise ValueError("Expected on_bar(self, day, closes)") from exc
        meta = json.loads((path / "version.json").read_text("utf-8"))
        params = json.loads((path / "params.json").read_text("utf-8"))
        pool = meta["pool"]
        if not isinstance(pool, list) or len(set(pool)) != len(pool) or not pool:
            raise ValueError("Expected a non-empty unique stock pool")
        for code in pool:
            symbol(code)
        if meta["kind"] != ("time" if len(pool) == 1 else "cross"):
            raise ValueError("time requires one symbol, cross requires multiple")
        check_params(meta["limits"], params)
        inspect.signature(cls).bind(params)
        return cls, meta, params
    except Exception as exc:
        raise ValueError(f"Invalid strategy: {exc}") from exc
