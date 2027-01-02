"""Small derived catalogs live beside, and are bound to, an immutable price release."""

import hashlib
import json
from functools import lru_cache
from stat import S_ISREG

from . import ChartError, store


@lru_cache(maxsize=6)
def _document(path, digest, inode, stamp):
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != digest:
        raise ChartError("Invalid derived catalog")
    document = json.loads(payload)
    if not isinstance(document, dict) or not isinstance(document.get("source"), str):
        raise ChartError("Missing chart reference")
    return document


def document(folder, digest):
    path = store.resource(folder, digest)
    info = path.lstat()
    if not S_ISREG(info.st_mode):
        raise ChartError("Unexpected catalog type")
    return _document(path, digest, info.st_ino, info.st_ctime_ns)


def find(folder, data):
    """An API may still be reading the old price pointer during a publication."""
    try:
        refs = store.pointer(folder)
    except (OSError, ValueError, TypeError):
        return None, None
    for digest in (refs.get("active"), refs.get("previous")):
        if digest:
            try:
                doc = document(folder, digest)
                if doc["source"] == data["revision"] and doc["asof"] == data["asof"]:
                    return digest, doc
            except (OSError, KeyError, ValueError, TypeError):
                continue
    return None, None


def publish(folder, doc, previous):
    """Call only with the corresponding writer lock held, after validating all blocks."""
    folder.mkdir(mode=0o700, exist_ok=True)
    digest = store.atomic(folder, store.encode(doc))
    document(folder, digest)
    store.sync_directory(folder)
    if digest != previous:
        refs = {"active": digest, "previous": previous}
        store.atomic(folder, store.encode(refs), pointer=True)
    return digest


def prune(folder):
    """Retain the current and previous manifest and their shared session files."""
    try:
        refs = store.pointer(folder)
        keep = {refs["active"], refs.get("previous")} - {None}
        for digest in list(keep):
            doc = document(folder, digest)
            for venue in doc.get("amounts", {}).values():
                keep.update(venue.values())
        for path in folder.glob("*.bin"):
            if store.HASH.fullmatch(path.stem) and path.stem not in keep:
                path.unlink(missing_ok=True)
    except (KeyError, OSError, ValueError, TypeError):
        # Housekeeping failures should never roll back a verified publication.
        return
