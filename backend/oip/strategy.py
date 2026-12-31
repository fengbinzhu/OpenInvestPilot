"""Validate aqtrader source without executing it in the API process."""

import ast
import hashlib
import json
import re
from pathlib import Path

from oip.data import symbol
from oip.editing import check_code
from oip.engine.identity import identity


def check_params(limits, params):
    if not isinstance(params, dict) or set(params) != set(limits):
        raise ValueError(f"Expected parameters: {', '.join(limits)}")
    for key, (lo, hi) in limits.items():
        if not re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,63}", key) or key in {
            "symbols",
            "universe",
            "required_fields",
            "factors",
            "freq",
            "rebalance",
            "get_field",
            "history_depth",
            "warmup_bars",
        }:
            raise ValueError("Invalid parameter name")
        if type(params[key]) is not int or not lo <= params[key] <= hi:
            raise ValueError(f"{key} must be an integer in [{lo}, {hi}]")


def fingerprint(path):
    path = Path(path)
    h = hashlib.sha256()
    files = (
        [path]
        if path.is_file()
        else [path / name for name in ("strategy.py", "params.json", "version.json")]
    )
    for file in files:
        if file.is_file():
            h.update(file.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def heading(code):
    """Name, description and stock from the opening docstring of a new strategy."""
    lines = (ast.get_docstring(ast.parse(code.removeprefix("\ufeff"))) or "").split(
        "\n"
    )
    lines = [" ".join(line.split()) for line in lines if line.strip()]
    market = {}
    if "market: AShareETF" in lines[1:]:
        market["market"] = "AShareETF"
        lines.remove("market: AShareETF")
    stock = None
    for line in lines[1:]:
        if found := re.fullmatch(r"symbol: ?((?:[Ss][Hh]|[Ss][Zz])\.\d{6})", line):
            stock = found[1].lower()
            lines.remove(line)
            break
    return {
        "name": lines[0].rstrip("。.")[:60] if lines else "",
        "summary": " ".join(lines[1:])[:500],
        "symbol": stock,
        **market,
    }


def validate_strategy(path, *, version_file=None, params_file=None):
    path = Path(path)
    code = path if path.is_file() else path / "strategy.py"
    try:
        text = code.read_bytes().decode("utf-8")
        meta = {}
        if path.is_dir():
            version_file = path / "version.json"
            params_file = path / "params.json"
        if version_file and version_file.is_file():
            meta = json.loads(version_file.read_text("utf-8"))
            if not isinstance(meta, dict):
                raise ValueError("Expected a version object")
        kind, _ = check_code(text, market=meta.get("market", "AShare"))
        meta.update(identity(text, meta))
        cross = kind == "cross"
        if meta.get("kind", kind) != kind:
            raise ValueError("Strategy callback and kind disagree")
        pool = meta.get("pool", [])
        if (
            not isinstance(pool, list)
            or len(set(pool)) != len(pool)
            or (not cross and len(pool) > 1)
        ):
            raise ValueError("Invalid stock pool")
        for code_id in pool:
            symbol(code_id)
        limits = meta.get("limits", {})
        params = meta.get("params", {})
        if limits and not params and params_file and params_file.is_file():
            params = json.loads(params_file.read_text("utf-8"))
        check_params(limits, params)
        meta.update(kind=kind, pool=pool, limits=limits)
        return code, meta, params
    except (OSError, SyntaxError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid strategy: {exc}") from exc
