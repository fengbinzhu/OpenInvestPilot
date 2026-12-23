"""Install immutable, trusted sources. HTTP clients may only copy installed versions."""

import asyncio
import hashlib
import json
import os
import shutil
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import select

from oip.config import ROOT, strategy_dir
from oip.db import Project, Session, Version, uid
from oip.strategy import fingerprint, validate_strategy

TEMPLATE = "由内置模板生成"  # Description of strategies made without a generator


def install(source, ref, source_id, expected):
    target = strategy_dir() / ref
    target.mkdir(parents=True, exist_ok=True)
    for name in ("strategy.py", "params.json", "version.json", "profile.json"):
        dst = target / name
        if (source / name).is_file() and not dst.exists():
            shutil.copyfile(source / name, dst)
    if fingerprint(target) != expected:
        raise ValueError("Installed strategy does not match version")
    (target / "origin.json").write_text(json.dumps({"source_id": source_id}), "utf-8")


async def create(session, source, name, pool, params, limits, owner=None, origin=None):
    project_id = uid() if owner else source.name
    project = await session.get(Project, project_id)
    latest = None
    if project:
        latest = await session.scalar(
            select(Version)
            .where(Version.strategy_id == project_id)
            .order_by(Version.revision.desc(), Version.id.desc())
            .limit(1)
        )
    else:
        project = Project(
            id=project_id,
            owner=owner,
            name=name,
            official=owner is None,
            hidden=not owner and project_id in {"trend", "rotation"},
        )
        session.add(project)
        await session.flush()
    digest = origin.digest if origin else await asyncio.to_thread(fingerprint, source)
    if latest and latest.digest == digest:
        await asyncio.to_thread(
            install, source, latest.code_ref, latest.source_id, digest
        )
        return project, latest
    revision = latest.revision + 1 if latest else 1
    ref = f"{project_id}/v{revision}"
    source_id = origin.id if origin else None
    if origin:
        fields = {
            key: getattr(origin, key)
            for key in (
                "placeholder",
                "restricted",
                "standard_start",
                "standard_end",
                "tags",
                "summary",
                "how_it_works",
                "highlights",
                "oos_start",
                "rebalance_frequency",
                "rebalance_threshold",
                "kind",
            )
        }
    else:
        _, meta, _ = await asyncio.to_thread(validate_strategy, source)
        profile = source / "profile.json"
        fields = json.loads(profile.read_text("utf-8")) if profile.exists() else {}
        fields.pop("name", None)
        for key in ("oos_start", "standard_start", "standard_end"):
            if fields.get(key):
                fields[key] = date.fromisoformat(fields[key])
        fields["kind"] = meta["kind"]
    await asyncio.to_thread(install, source, ref, source_id, digest)
    version = Version(
        **fields,
        strategy_id=project.id,
        revision=revision,
        source_id=source_id,
        code_ref=ref,
        digest=digest,
        pool=pool,
        params=params,
        limits=limits,
    )
    session.add(version)
    await session.flush()
    return project, version


def stage(directory, temp):
    configured = os.getenv("OIP_OFFICIAL_DIR")
    directory = Path(directory).resolve()
    if (
        not configured
        or directory != Path(configured).resolve()
        or not directory.is_dir()
    ):
        raise ValueError("Use the trusted directory configured in OIP_OFFICIAL_DIR")
    if any(
        p.is_relative_to(ROOT) for p in (directory, strategy_dir())
    ) or strategy_dir().is_relative_to(directory.parent):
        raise ValueError(
            "Keep private sources and installed copies outside the repository and separate"
        )
    files = sorted(directory.parent.glob("strategy_*.py"))
    for kind in ("time", "cross"):
        files.extend(sorted((directory / kind).glob("*.py")))
    files.extend(sorted(directory.glob("*.py")))
    files.extend(sorted(directory.glob("*/strategy.py")))
    for file in dict.fromkeys(files):
        if file.name.startswith("_") or not file.resolve().is_relative_to(
            directory.parent
        ):
            continue
        identity = file.relative_to(directory.parent).as_posix()
        target = temp / ("native-" + hashlib.sha256(identity.encode()).hexdigest()[:24])
        target.mkdir()
        shutil.copyfile(file, target / "strategy.py")
        profiles = os.getenv("OIP_PROFILE_DIR")
        if profiles:
            profile = (Path(profiles) / (file.stem + ".json")).resolve()
            if profile.is_relative_to(ROOT):
                raise ValueError("Keep external profiles outside the repository")
            if profile.is_file():
                shutil.copyfile(profile, target / "profile.json")
        if file.name == "strategy.py":
            for name in ("version.json", "params.json", "profile.json"):
                if (file.parent / name).is_file():
                    shutil.copyfile(file.parent / name, target / name)
        _, meta, params = validate_strategy(target)
        if not (target / "version.json").exists():
            meta.update(name=file.stem[:128], params=params)
            (target / "version.json").write_text(json.dumps(meta), "utf-8")
        if not (target / "params.json").exists():
            (target / "params.json").write_text(json.dumps(params), "utf-8")
        yield target


async def seed(source=None):
    with TemporaryDirectory() as temp:
        sources = (
            list(stage(source, Path(temp)))
            if source
            else [
                ROOT / "backend" / "examples" / name for name in ("trend", "rotation")
            ]
        )
        if not sources:
            raise ValueError("No native strategy sources found")
        async with Session.begin() as session:
            for path in sources:
                _, meta, params = validate_strategy(path)
                project, version = await create(
                    session,
                    path,
                    meta.get("name", path.name),
                    meta["pool"],
                    params,
                    meta["limits"],
                )
                profile = path / "profile.json"
                if (
                    source
                    and profile.is_file()
                    and project.name == meta.get("name", path.name)
                ):
                    fields = json.loads(profile.read_text("utf8"))
                    if (
                        not version.summary
                        or version.profile_draft
                        and project.name == meta.get("name")
                    ):
                        project.name = fields.get("name", project.name)
                        for field in (
                            "summary",
                            "how_it_works",
                            "highlights",
                            "tags",
                            "rebalance_frequency",
                            "rebalance_threshold",
                            "profile_draft",
                        ):
                            if field in fields:
                                setattr(version, field, fields[field])
                        if fields.get("oos_start"):
                            version.oos_start = date.fromisoformat(fields["oos_start"])
        return len(sources)


def revision(parent, code, note):
    from oip.editing import check_code, fail

    src = strategy_dir() / parent.code_ref
    kind, line = check_code(code)
    if parent.kind and kind != parent.kind:
        fail(line, "Strategy callback and kind disagree")
    ident = uid()
    ref = f"{parent.strategy_id}/{ident}"
    dst = strategy_dir() / ref
    dst.mkdir()
    for name in ("params.json", "version.json"):
        if (src / name).exists():
            shutil.copyfile(src / name, dst / name)
    (dst / "strategy.py").write_bytes(code.encode("utf8"))
    validate_strategy(dst)
    digest = fingerprint(dst)
    install(dst, ref, parent.id, digest)
    fields = {
        key: getattr(parent, key)
        for key in (
            "strategy_id",
            "pool",
            "limits",
            "params",
            "kind",
            "tags",
            "summary",
            "how_it_works",
            "highlights",
            "rebalance_frequency",
            "rebalance_threshold",
            "standard_start",
            "standard_end",
        )
    }
    # The mark says that nobody has worked on the code yet, so an edit ends it.
    placeholder = parent.placeholder and digest == parent.digest
    if parent.placeholder and not placeholder and fields["summary"] == TEMPLATE:
        fields["summary"] = None
    return Version(
        **fields,
        placeholder=placeholder,
        id=ident,
        revision=parent.revision + 1,
        source_id=parent.id,
        note=note,
        code_ref=ref,
        digest=digest,
        oos_start=date.today(),
    )
