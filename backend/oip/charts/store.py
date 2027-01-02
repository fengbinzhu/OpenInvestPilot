"""Immutable symbol-major blocks, published with one atomic pointer for both venues."""

import hashlib
import json
import os
import re
import struct
from functools import lru_cache
from pathlib import Path
from stat import S_ISREG
from tempfile import NamedTemporaryFile

import numpy as np
import pyarrow as pa

from . import (
    COLS,
    DAILY_FIELDS,
    DAILY_START,
    INTERVALS,
    MINUTE_START,
    SEED_SIZE,
    ChartError,
)

FORMAT = 2
HASH = re.compile(r"[0-9a-f]{64}")
INDEX = struct.Struct("<QQ")
CODEC = pa.Codec("zstd", compression_level=1)
DAY_BYTES = len(DAILY_FIELDS) * 8
MINUTE_BYTES = len(COLS) * 240 * 4
SEED_BYTES = SEED_SIZE * len(INTERVALS) * 8


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def resource(directory, digest):
    if not HASH.fullmatch(digest):
        raise ChartError("Invalid publication reference")
    return directory / (digest + ".bin")


def sync_directory(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic(directory, data, *, pointer=False):
    """Only a verified, durable file can become visible to the API."""
    digest = hashlib.sha256(data).hexdigest()
    target = directory / "CURRENT" if pointer else resource(directory, digest)
    with NamedTemporaryFile(prefix=".building-", dir=directory, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            with temp.open("rb") as check:
                if hashlib.file_digest(check, "sha256").hexdigest() != digest:
                    raise ChartError("Chart write verification failed")
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)
    if pointer:
        sync_directory(directory)
    return digest


def put_dense(directory, data):
    matrix = np.ascontiguousarray(data, dtype="<f8")
    return atomic(directory, memoryview(matrix).cast("B"))


def put_minutes(directory, data):
    """One compressed frame per symbol. The offset table also covers empty symbols."""
    count, days, fields, minutes = data.shape
    if fields != len(COLS) or minutes != 240:
        raise ChartError("Invalid bar shape")
    offsets = np.empty(count + 1, dtype="<u8")
    data_bytes = bytearray(offsets.nbytes)
    for pos, rows in enumerate(data):
        offsets[pos] = len(data_bytes)
        if not np.isfinite(rows[:, 3]).any():
            continue
        block = np.ascontiguousarray(rows, dtype="<f4")
        raw = memoryview(block).cast("B")
        compressed = CODEC.compress(raw, asbytes=True)
        if CODEC.decompress(compressed, days * MINUTE_BYTES, asbytes=True) != raw:
            raise ChartError("Minute data failed round-trip verification")
        data_bytes.extend(compressed)
    offsets[count] = len(data_bytes)
    data_bytes[: offsets.nbytes] = offsets.tobytes()
    return atomic(directory, data_bytes), len(data_bytes)


def read_exact(f, offset, size):
    f.seek(offset)
    data = f.read(size)
    if len(data) != size:
        raise ChartError("Truncated block")
    return data


def dense(directory, digest, pos, stride):
    with resource(directory, digest).open("rb", buffering=0) as f:
        return np.frombuffer(read_exact(f, pos * stride, stride), dtype="<f8")


def read_days(directory, part, pos):
    count = len(part["days"])
    if pos >= part["width"]:
        return np.full((count, len(DAILY_FIELDS)), np.nan)
    return dense(directory, part["daily"], pos, count * DAY_BYTES).reshape(count, -1)


def read_minutes(directory, part, pos):
    if pos >= part["width"]:
        return None
    with resource(directory, part["minute"]).open("rb", buffering=0) as f:
        start, end = INDEX.unpack(read_exact(f, pos * 8, INDEX.size))
        days = len(part["days"])
        expected = days * MINUTE_BYTES
        if (
            not (8 * (part["width"] + 1) <= start <= end <= part["size"])
            or end - start > expected + 1024
        ):
            raise ChartError("Invalid minute index")
        if end == start:
            return None
        blob = read_exact(f, start, end - start)
    values = CODEC.decompress(blob, expected, asbytes=True)
    if len(values) != expected:
        raise ChartError("Invalid minute block")
    return np.frombuffer(values, dtype="<f4").reshape(days, len(COLS), 240)


def read_seed(directory, venue, pos, interval):
    if pos >= venue["seed_width"]:
        return np.full(SEED_SIZE, np.nan)
    state = dense(directory, venue["seed"], pos, SEED_BYTES)
    return state.reshape(-1, SEED_SIZE)[INTERVALS.index(interval)]


def check_files(directory, venue, *, full=False, baseline=None):
    """Recheck new or changed blocks before publishing, not a year of clean data.

    Each new block has already been hashed on durable write. Re-read it here
    through the completed file index. Older immutable blocks inherit a check
    only when both the digest and their on-disk identity still match.
    """
    stamps = {}
    verified = venue.get("verified") if baseline is None else baseline

    def valid(digest, size):
        path = resource(directory, digest)
        stat = path.lstat()
        if not S_ISREG(stat.st_mode) or stat.st_size != size:
            raise ChartError("Invalid block size")
        stamp = [stat.st_ino, stat.st_ctime_ns, stat.st_mtime_ns]
        # Older catalogues do not have stamps. Verify them when they are
        # first carried into an incremental publication (baseline={}).
        if full or (verified is not None and verified.get(digest) != stamp):
            with path.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                    raise ChartError("Invalid block digest")
            if stat.st_ctime_ns != path.lstat().st_ctime_ns:
                raise ChartError("Block changed during verification")
        stamps[digest] = stamp

    valid(venue["seed"], venue["seed_width"] * SEED_BYTES)
    last = ""
    for item in venue.get("archive", []):
        for day in item["days"]:
            if not (last < day and DAILY_START <= day < MINUTE_START):
                raise ChartError("Invalid archive session")
            last = day
        valid(item["daily"], item["width"] * len(item["days"]) * DAY_BYTES)
    for item in venue["parts"]:
        valid(item["daily"], item["width"] * len(item["days"]) * DAY_BYTES)
        valid(item["minute"], item["size"])
    return stamps


def pointer(directory):
    path = directory / "CURRENT"
    if not path.exists():
        return {}
    refs = json.loads(path.read_bytes())
    if not isinstance(refs, dict) or not refs.get("active"):
        raise ChartError("No active publication")
    return refs


@lru_cache(maxsize=4)
def catalog(directory, revision):
    payload = resource(directory, revision).read_bytes()
    if hashlib.sha256(payload).hexdigest() != revision:
        raise ChartError("Corrupt chart catalog")
    data = json.loads(payload)
    if data["format"] not in (1, FORMAT):
        raise ChartError("Unsupported chart catalog")
    for venue in data["markets"].values():
        if data["format"] == FORMAT and "archive" not in venue:
            raise ChartError("Missing daily archive")
        check_files(directory, venue)
        venue["positions"] = {code: i for i, code in enumerate(venue["symbols"])}
        venue["quotes_by_symbol"] = {q["symbol"]: q for q in venue["quotes"]}
    data["revision"] = revision
    return data


def current(directory, asof, *, probe=False):
    if not directory or not asof:
        raise ChartError("No published chart data")
    refs = pointer(directory)
    for revision in [refs.get("active"), refs.get("previous")]:
        if not revision:
            continue
        try:
            data = catalog(directory, revision)
            if data["asof"] > asof:
                continue
            if probe:
                for v in data["markets"].values():
                    check_files(directory, v)
            return data
        except (ValueError, OSError, KeyError, TypeError):
            # A health probe may discover damage after the API cached a
            # manifest. Recheck the catalogue before another request uses it.
            if probe:
                catalog.cache_clear()
            continue
    raise ChartError("No usable publication")


def activate(directory, data, prior=None, *, prepare=None):
    digest = atomic(directory, encode(data))
    staged = catalog(directory, digest)
    if prepare:
        prepare(staged)
    sync_directory(directory)
    if prior != digest:
        atomic(directory, encode({"active": digest, "previous": prior}), pointer=True)
    return digest
