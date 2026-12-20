"""Validate trusted AKQuant source without executing it in the API process."""

import ast
import hashlib
import json
from pathlib import Path

from oip.data import symbol


def check_params(limits, params):
    if not isinstance(params, dict) or set(params) != set(limits):
        raise ValueError(f"Expected parameters: {', '.join(limits)}")
    for key, (lo, hi) in limits.items():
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


def validate_strategy(path):
    path = Path(path)
    code = path if path.is_file() else path / "strategy.py"
    try:
        text = code.read_text("utf-8-sig")
        tree = ast.parse(text)
        bases = set()
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.module == "akquant":
                bases.update(
                    item.asname or item.name
                    for item in node.names
                    if item.name == "Strategy"
                )
            if isinstance(node, ast.Import):
                bases.update(
                    (item.asname or item.name) + ".Strategy"
                    for item in node.names
                    if item.name == "akquant"
                )
        classes = [
            n
            for n in tree.body
            if isinstance(n, ast.ClassDef)
            and any(ast.unparse(b) in bases for b in n.bases)
        ]
        if len(classes) != 1:
            raise ValueError("One class must inherit akquant.Strategy")
        methods = {n.name: n for n in classes[0].body if isinstance(n, ast.FunctionDef)}
        cross = "on_cross_section" in methods
        callback = "on_cross_section" if cross else "on_bar"
        if callback not in methods:
            raise ValueError(
                "Implement on_bar(bar) or on_cross_section(trading_date, timestamp)"
            )
        args = methods[callback].args
        if len(args.args + args.posonlyargs) != (3 if cross else 2):
            raise ValueError(f"Invalid signature for {callback}")
        regions = []
        opening = None
        for number, line in enumerate(text.splitlines(), 1):
            if line.strip() == "### EDIT START":
                if opening is not None:
                    raise ValueError("Nested EDIT START")
                opening = number
            if line.strip() == "### EDIT END":
                if opening is None or number <= opening + 1:
                    raise ValueError("Unmatched or empty EDIT region")
                regions.append([opening + 1, number - 1])
                opening = None
        if opening or not regions:
            raise ValueError("Require paired ### EDIT START and ### EDIT END")
        meta = {}
        if path.is_dir() and (path / "version.json").exists():
            meta = json.loads((path / "version.json").read_text("utf-8"))
        kind = "cross" if cross else "time"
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
        if limits and not params and (path / "params.json").is_file():
            params = json.loads((path / "params.json").read_text("utf-8"))
        check_params(limits, params)
        meta.update(kind=kind, pool=pool, limits=limits, edit_regions=regions)
        return code, meta, params
    except (OSError, SyntaxError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid strategy: {exc}") from exc
