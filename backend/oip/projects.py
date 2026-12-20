import json
from datetime import date
import shutil

from oip.config import ROOT, strategy_dir
from oip.db import Project, Session, Version, uid
from oip.strategy import fingerprint, validate_strategy


def install(source, project_id, source_id=None, expected=None):
    """Copy only immutable strategy inputs. Never copy runs or import code via HTTP."""
    target = strategy_dir() / project_id
    target.mkdir(parents=True, exist_ok=True)
    for name in ("strategy.py", "params.json", "version.json"):
        dst = target / name
        if not dst.exists():
            shutil.copyfile(source / name, dst)
    if fingerprint(target) != (expected or fingerprint(source)):
        raise ValueError("Version mismatch. Install as a new version.")
    if (source / "profile.json").is_file() and not (target / "profile.json").exists():
        shutil.copyfile(source / "profile.json", target / "profile.json")
    (target / "origin.json").write_text(
        json.dumps({"source_id": source_id}), encoding="utf-8"
    )
    return target


async def create(session, source, name, pool, params, limits, owner=None, origin=None):
    import asyncio

    project_id = uid() if owner else source.name
    target = await asyncio.to_thread(
        install,
        source,
        project_id,
        origin.id if origin else None,
        origin.digest if origin else None,
    )
    project = Project(id=project_id, owner=owner, name=name, official=owner is None)
    session.add(project)
    await session.flush()
    if origin:
        fields = {
            key: getattr(origin, key)
            for key in (
                "tags",
                "summary",
                "how_it_works",
                "highlights",
                "oos_start",
                "rebalance_frequency",
                "rebalance_threshold",
            )
        }
    else:
        fields = json.loads((source / "profile.json").read_text("utf-8"))
        fields["oos_start"] = date.fromisoformat(fields["oos_start"])
    version = Version(
        **fields,
        strategy_id=project.id,
        source_id=origin.id if origin else None,
        code_ref=project_id,
        digest=await asyncio.to_thread(fingerprint, target),
        pool=pool,
        params=params,
        limits=limits,
    )
    session.add(version)
    await session.flush()
    return project, version


async def seed():
    async with Session.begin() as session:
        for name in ("trend", "rotation"):
            source = ROOT / "backend" / "examples" / name
            _, meta, params = validate_strategy(source)
            if await session.get(Project, name):
                install(source, name)
                continue
            await create(
                session, source, meta["name"], meta["pool"], params, meta["limits"]
            )
