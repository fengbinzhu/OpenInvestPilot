"""Assemble the trusted Python/CPython 3.13 distribution outside the checkout."""

import argparse
import hashlib
import json
import os
import runpy
import shutil
import sys
import tempfile
import types
from dataclasses import asdict
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def profile(root, market, aliases, inputs):
    # Only assembly imports the two trusted config modules. Deployments need no
    # strategy repository, factor library or data collection code.
    config = root / market / "strategy" / "config.py"
    inputs[f"{market}/strategy/config.py"] = sha(config)
    if market == "AShare":
        module = types.ModuleType("factor.config")
        module.FIELD_ALIASES = {}
        if aliases:
            inputs["FIELD_ALIASES"] = sha(aliases)
            module.FIELD_ALIASES = runpy.run_path(str(aliases))["FIELD_ALIASES"]
        sys.modules["factor"] = types.ModuleType("factor")
        sys.modules["factor.config"] = module
    values = runpy.run_path(str(config))
    cfg = values["build_market_config"](price_mode="adjusted")
    if cfg.name != market or cfg.profile.instrument_factory is not None:
        raise ValueError("Unsupported market configuration")
    if not cfg.profile.execution.fill_policy.startswith("next_"):
        raise ValueError("Expected next-session execution")
    return {
        "profile": asdict(cfg.profile),
        "default_universe": cfg.default_universe,
        "default_benchmark": cfg.default_benchmark,
        "universe_benchmarks": cfg.universe_benchmarks,
        "field_aliases": dict(cfg.field_aliases),
        "price_group": cfg.price_group,
        "tradable_key": cfg.tradable_key,
    }


def assemble(source, dest, aliases=None):
    if sys.version_info[:2] != (3, 13):
        raise RuntimeError("Use CPython 3.13")
    dest = dest.resolve()
    if dest.is_relative_to(ROOT) or any(
        dest.is_relative_to((source / name).resolve())
        for name in ("aqtrader", "aqfactor", "AShare", "AShareETF")
    ):
        raise ValueError("Choose a separate engine directory outside the repository")
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        tree = Path(tmp) / "bundle"
        tree.mkdir()
        inputs = {}
        for package in ("aqtrader", "aqfactor"):
            directory = source / package
            files = {
                f"{package}/{p.relative_to(directory / 'python')}": p
                for p in sorted((directory / "python").rglob("*.py"))
                if "__pycache__" not in p.parts
            }
            lib = f"{package}_rs.so"
            files[lib] = directory / "rust/target/release" / ("lib" + lib)
            for name, path in files.items():
                target = tree / name
                target.parent.mkdir(exist_ok=True, parents=True)
                if path.is_symlink() or not path.resolve().is_relative_to(
                    directory.resolve()
                ):
                    raise ValueError("Unexpected engine source link")
                shutil.copyfile(path, target)
                inputs[path.relative_to(source).as_posix()] = sha(target)
        sys.path.insert(0, str(tree))
        try:
            for package in ("aqtrader", "aqfactor", "aqtrader_rs", "aqfactor_rs"):
                __import__(package)
            markets = {
                name: profile(source, name, aliases, inputs)
                for name in ("AShare", "AShareETF")
            }
        finally:
            sys.path.remove(str(tree))
        (tree / "markets.json").write_bytes(encode(markets))
        manifest = {
            "format": 1,
            "abi": "cp313",
            "sources": inputs,
            "files": {
                p.relative_to(tree).as_posix(): sha(p)
                for p in tree.rglob("*")
                if p.is_file()
            },
        }
        content = encode(manifest)
        digest = hashlib.sha256(content).hexdigest()
        (tree / "bundle.json").write_bytes(content)
        version = dest / digest
        try:
            tree.rename(version)
        except OSError:
            if (
                not version.is_dir()
                or (version / "bundle.json").read_bytes() != content
            ):
                raise
            if any(sha(version / name) != h for name, h in manifest["files"].items()):
                raise ValueError("Existing engine is damaged")
        return version


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("/pan1"))
    parser.add_argument("--dest", type=Path, default=Path("/pan1/web/engine"))
    parser.add_argument(
        "--aliases", type=Path, default=os.getenv("OIP_FIELD_ALIASES") or None
    )
    args = parser.parse_args()
    print(assemble(args.source.resolve(), args.dest, args.aliases))
