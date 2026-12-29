"""Discover private templates without installing code or touching a database."""

import hashlib
import json
import os
import shutil
import subprocess
import sys

import pytest
from oip.config import ROOT
from oip.db import Project, Session, Version
from oip.official import inspect_sources
from oip.projects import seed
from sqlalchemy import select

TREND = ROOT / "backend/examples/trend"


@pytest.fixture
def tree(tmp_path, monkeypatch):
    src = tmp_path / "foreign"
    (src / "programs/alpha").mkdir(parents=True)
    (src / "docs").mkdir()
    shutil.copyfile(TREND / "strategy.py", src / "programs/alpha/run.py")
    shutil.copyfile(TREND / "version.json", src / "docs/spec.json")
    (src / "docs/bio.json").write_text('{"summary":"Synthetic profile"}')
    (src / "notes.txt").write_text("skip")
    manifest = tmp_path / "mapping.json"
    manifest.write_text(
        json.dumps(
            [
                {
                    "id": "stable",
                    "file": "programs/alpha/run.py",
                    "profile": "docs/bio.json",
                    "version": "docs/spec.json",
                }
            ]
        )
    )
    monkeypatch.setenv("OIP_OFFICIAL_DIR", str(src))
    monkeypatch.setenv("OIP_STRATEGY_DIR", str(tmp_path / "installed"))
    return src, manifest


def preview(src, manifest):
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"DATABASE_URL", "OIP_STRATEGY_DIR"}
    }
    return subprocess.run(
        [
            sys.executable,
            "scripts/seed_official.py",
            "--source",
            str(src),
            "--manifest",
            str(manifest),
            "--check",
        ],
        capture_output=True,
        text=True,
        env=env,
        cwd=ROOT,
        check=False,
    )


async def test_manifest_read_only_and_idempotent(tree):
    src, manifest = tree

    def state():
        return {p: p.stat().st_mtime_ns for p in src.parent.rglob("*")}

    before = state()
    result = preview(src, manifest)
    assert result.returncode == 0, result.stderr
    assert "1 valid, 1 skipped, 0 invalid" in result.stdout
    assert "notes.txt: not listed" in result.stdout
    assert before == state()
    assert await seed(src, manifest) == 1
    # A renamed input with the same stable ID and metadata is the same version.
    (src / "programs/alpha/run.py").rename(src / "other.py")
    manifest.write_text(
        manifest.read_text().replace("programs/alpha/run.py", "other.py")
    )
    assert await seed(src, manifest) == 1
    id = "native-" + hashlib.sha256(b"stable").hexdigest()[:24]
    async with Session() as session:
        project = await session.get(Project, id)
        assert project and project.official
        (version,) = (
            await session.scalars(select(Version).where(Version.strategy_id == id))
        ).all()
        assert version.revision == 1 and version.params == {"window": 4}
        assert version.summary == "Synthetic profile"


async def test_report_all_failures_without_partial_install(tree):
    src, manifest = tree
    (src / "bad.py").write_text("# one\nimport os\n")
    (src / "syntax.py").write_text("# one\n# two\nif :\n")
    shutil.copyfile(TREND / "strategy.py", src / "other.py")
    (src / "bad.json").write_text('{\n"summary": invalid\n}')
    entries = json.loads(manifest.read_text())
    entries.extend(
        [
            {"id": "bad", "file": "bad.py"},
            {"id": "syntax", "file": "syntax.py"},
            {"id": "other", "file": "other.py", "profile": "bad.json"},
            {"id": "outside", "file": "../escape.py"},
            {"id": "dup", "file": "programs/alpha/run.py"},
        ]
    )
    manifest.write_text(json.dumps(entries))
    result = preview(src, manifest)
    assert result.returncode == 1
    assert "bad.py: Invalid strategy: Line 2" in result.stdout
    assert "syntax.py: Invalid strategy: Line 3" in result.stdout
    assert "bad.json: Line 2" in result.stdout
    assert "1 valid, 1 skipped, 5 invalid" in result.stdout
    with pytest.raises(ValueError, match="Duplicate"):
        await seed(src, manifest)
    assert not (src.parent / "installed").exists()


@pytest.mark.parametrize("field", ["file", "profile", "params", "version"])
def test_paths_confined_to_source(tree, field):
    src, manifest = tree
    (src.parent / "outside.py").write_text("# outside")
    for path in (
        "../outside.py",
        str(src.parent / "outside.py"),
        r"..\outside.py",
        "/abs",
    ):
        entry = {"id": "safe", "file": "programs/alpha/run.py", field: path}
        manifest.write_text(json.dumps([entry]))
        found, _, errors = inspect_sources(src, manifest)
        assert not found and len(errors) == 1


def test_report_bad_code_and_multiple_sidecars_together(tree):
    src, manifest = tree
    (src / "programs/alpha/run.py").write_text("# test\nimport os\n")
    (src / "docs/spec.json").write_text('{\n\n"pool": invalid\n}')
    (src / "docs/bio.json").write_text('{\n"oos_start": "not-a-date"\n}')
    result = preview(src, manifest)
    assert result.returncode == 1
    assert "run.py: Invalid strategy: Line 2" in result.stdout
    assert "spec.json: Line 3" in result.stdout
    assert "bio.json: Line 2" in result.stdout
    assert "0 valid, 1 skipped, 3 invalid" in result.stdout


def test_legacy_identity_and_skips(tmp_path, monkeypatch):
    src = tmp_path / "strategy"
    src.mkdir()
    shutil.copyfile(TREND / "strategy.py", src / "trend.py")
    (src / "_support.py").touch()
    (tmp_path / "strategy_sibling.py").write_bytes((TREND / "strategy.py").read_bytes())
    monkeypatch.setenv("OIP_OFFICIAL_DIR", str(src))
    sources, skipped, errors = inspect_sources(src)
    assert not errors and len(sources) == 2
    assert (
        sources[1].id
        == "native-" + hashlib.sha256(b"strategy/trend.py").hexdigest()[:24]
    )
    assert skipped == ["_support.py: private module"]
