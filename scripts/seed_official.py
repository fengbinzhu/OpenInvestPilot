"""Inspect or install trusted strategies. Inspection needs no database credentials."""

import argparse
import asyncio
from pathlib import Path


def check(args):
    from oip.config import ROOT
    from oip.official import inspect_sources
    from oip.strategy import validate_strategy

    if not args.source and not args.fixtures:
        from oip.library import inspect_library

        entries = inspect_library()
        for entry in entries:
            print("OK", entry)
        print(f"Checked: {len(entries)} valid")
        return 0
    if args.source:
        sources, skipped, errors = inspect_sources(args.source, args.manifest)
        found = [f"{s.path} -> {s.id} ({s.meta['kind']})" for s in sources]
    else:
        found, skipped, errors = [], [], []
        for name in ("trend", "rotation"):
            try:
                _, meta, _ = validate_strategy(ROOT / "backend/examples" / name)
                found.append(f"{name} ({meta['kind']})")
            except ValueError as exc:
                errors.append(f"{name}: {exc}")
    for kind, items in (("OK", found), ("SKIP", skipped), ("ERROR", errors)):
        for item in items:
            print(kind, item)
    print(f"Checked: {len(found)} valid, {len(skipped)} skipped, {len(errors)} invalid")
    return 1 if errors or not found else 0


async def install(args):
    from oip.db import engine
    from oip.projects import seed

    try:
        if args.refresh_oos:
            from oip.library import refresh_boundaries

            print(f"Republished {await refresh_boundaries()} official results")
            return
        count = await seed(args.source, args.manifest, fixtures=args.fixtures)
        print(f"Registered {count} strategies")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--fixtures", action="store_true", help="Synthetic test projects only"
    )
    parser.add_argument("--source", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument(
        "--check", action="store_true", help="Inspect without installing"
    )
    parser.add_argument(
        "--refresh-oos",
        action="store_true",
        help="Refresh official metadata, library folders and results without importing code",
    )
    args = parser.parse_args()
    if args.refresh_oos and (args.source or args.fixtures or args.check):
        parser.error("Use --refresh-oos alone")
    if args.manifest and not args.source:
        parser.error("--manifest requires --source")
    try:
        if args.check:
            raise SystemExit(check(args))
        asyncio.run(install(args))
    except (ValueError, FileNotFoundError) as exc:
        parser.error(str(exc))
