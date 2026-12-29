"""Read-only discovery and validation, shared by preview and installation."""

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path, PureWindowsPath

from oip.config import ROOT
from oip.strategy import validate_strategy


@dataclass
class Source:
    id: str
    path: Path
    files: dict
    meta: dict
    params: dict


def within(root, value):
    if not isinstance(value, str) or not value or PureWindowsPath(value).anchor:
        raise ValueError("Expected a relative file path")
    path = (root / value).resolve()
    if ".." in PureWindowsPath(value).parts or not path.is_relative_to(root):
        raise ValueError("Path escapes the source directory")
    if path.is_relative_to(ROOT) or not path.is_file():
        raise ValueError("Expected an existing file outside the repository")
    return path


def automatic(directory):
    # Keep the original identities, including sibling strategy_*.py files.
    files = sorted(directory.parent.glob("strategy_*.py"))
    for kind in ("time", "cross"):
        files.extend(sorted((directory / kind).glob("*.py")))
    files.extend(sorted(directory.glob("*.py")))
    files.extend(sorted(directory.glob("*/strategy.py")))
    for file in dict.fromkeys(files):
        identity = file.relative_to(directory.parent).as_posix()
        if file.name.startswith("_"):
            continue
        entry = {"id": identity, "file": identity}
        if file.name == "strategy.py":
            for key in ("version", "params", "profile"):
                sidecar = file.with_name(key + ".json")
                if sidecar.is_file():
                    entry[key] = sidecar.relative_to(directory.parent).as_posix()
        yield entry


def check_document(file, role):
    text = file.read_text("utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{file}: Line {exc.lineno}: {exc.msg}") from None
    if not isinstance(data, dict):
        raise TypeError(f"{file}: Line 1: Expected a JSON object")
    if role != "profile.json":
        return

    def invalid(field):
        token = re.search(
            re.escape(json.dumps(field, ensure_ascii=False)) + r"\s*:", text
        )
        line = text.count("\n", 0, token.start()) + 1 if token else 1
        raise ValueError(f"{file}: Line {line}: Invalid profile field {field}")

    dates = {}
    for key, value in data.items():
        if key in {"oos_start", "standard_start", "standard_end"}:
            if value is not None:
                try:
                    dates[key] = date.fromisoformat(value)
                except (TypeError, ValueError):
                    invalid(key)
        elif key == "name":
            if not isinstance(value, str) or not value.strip() or len(value) > 128:
                invalid(key)
        elif key in {"summary", "how_it_works", "highlights", "rebalance_frequency"}:
            if value is not None and not isinstance(value, str):
                invalid(key)
        elif key == "tags":
            if not isinstance(value, list) or not all(
                isinstance(tag, str) for tag in value
            ):
                invalid(key)
        elif key == "rebalance_threshold":
            if value is not None and (
                type(value) not in (int, float) or not 0 <= value <= 1
            ):
                invalid(key)
        elif key != "profile_draft" or type(value) is not bool:
            invalid(key)
    if dates.get("standard_start", date.min) > dates.get("standard_end", date.max):
        invalid("standard_end")


def inspect_sources(directory, manifest=None):
    configured = os.getenv("OIP_OFFICIAL_DIR")
    directory = Path(directory).resolve()
    if (
        not configured
        or directory != Path(configured).resolve()
        or not directory.is_dir()
    ):
        raise ValueError("Use the trusted directory configured in OIP_OFFICIAL_DIR")
    if directory.is_relative_to(ROOT):
        raise ValueError("Keep external sources outside the repository")
    base = directory if manifest else directory.parent
    if manifest:
        manifest = Path(manifest).resolve()
        if manifest.is_relative_to(ROOT):
            raise ValueError("Keep the manifest outside the repository")
        entries = json.loads(manifest.read_text("utf-8"))
        if not isinstance(entries, list):
            raise ValueError("Expected an array of strategies")
    else:
        entries = automatic(directory)
    sources, skipped, errors = [], [], []
    seen, used, codes = set(), set(), set()
    for i, entry in enumerate(entries, 1):
        label = f"entry {i}"
        try:
            if not isinstance(entry, dict) or set(entry) - {
                "id",
                "file",
                "version",
                "params",
                "profile",
            }:
                raise ValueError("Invalid manifest entry")
            identity, name = entry["id"], entry["file"]
            if (
                not isinstance(identity, str)
                or not identity.strip()
                or not isinstance(name, str)
            ):
                raise ValueError("Expected a nonempty id and file")
            label = name
            file = within(base, name)
            if not manifest and "/" in name and not file.is_relative_to(directory):
                raise ValueError("Path escapes the source directory")
            used.add(file)
            if file.suffix != ".py":
                raise ValueError("Expected a Python file")
            if identity in seen or file in codes:
                raise ValueError("Duplicate strategy id or file")
            codes.add(file)
            seen.add(identity)
            files = {"strategy.py": file}
            for key in ("version", "params", "profile"):
                if key in entry:
                    path = within(base, entry[key])
                    if not manifest and not path.is_relative_to(directory):
                        raise ValueError("Sidecar escapes the source directory")
                    files[key + ".json"] = path
                    used.add(path)
            profiles = os.getenv("OIP_PROFILE_DIR")
            if not manifest and profiles and "profile.json" not in files:
                folder = Path(profiles).resolve()
                profile = file.stem + ".json"
                if (folder / profile).is_file():
                    files["profile.json"] = within(folder, profile)
            invalid = False
            for key, path in files.items():
                if key != "strategy.py":
                    try:
                        check_document(path, key)
                    except (ValueError, TypeError) as exc:
                        errors.append(f"{label}: {exc}")
                        invalid = True
            if invalid:
                # Still check the code even when the supporting documents failed.
                validate_strategy(file)
                continue
            _, meta, params = validate_strategy(
                file,
                version_file=files.get("version.json"),
                params_file=files.get("params.json"),
            )
            project = "native-" + hashlib.sha256(identity.encode()).hexdigest()[:24]
            sources.append(Source(project, file, files, meta, params))
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            FileNotFoundError,
        ) as exc:
            reason = str(exc)
            if "Line " not in reason:
                reason = "Line 1: " + reason
            errors.append(f"{label}: {reason}")
    for path in sorted(directory.rglob("*")):
        if path.is_file() and path.resolve() not in used:
            reason = (
                "not listed in manifest"
                if manifest
                else "private module"
                if path.name.startswith("_")
                else "unsupported layout or type"
            )
            skipped.append(f"{path.relative_to(directory)}: {reason}")
    return sources, skipped, errors
