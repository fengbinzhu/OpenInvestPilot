"""Linux per-run file allowlist. This is an additional layer, not a container."""

import ctypes
import os
import platform
import sys
from pathlib import Path


def restrict(source, output, synthetic, *, audit_root=None):
    if sys.platform != "linux":
        raise RuntimeError("aqtrader workers require Linux file isolation")
    from oip.data.feeds import cache, calendar_path, root
    from oip.data.securities import basic_path
    from oip.engine.bundle import MARKETS, load, selected
    from oip.engine.syscalls import filter_process

    if platform.machine() != "x86_64":
        raise RuntimeError("Use the tested x86_64 worker")
    libc = ctypes.CDLL(None, use_errno=True)
    create, add, enforce = 444, 445, 446
    abi = libc.syscall(create, 0, 0, 1)
    if abi < 3:
        raise RuntimeError("Landlock ABI 3 or newer required")
    # Landlock filesystem bits through TRUNCATE. TCP bind and connect on ABI 4+.
    all_fs = (1 << 15) - 1
    read_file, read_dir = 1 << 2, 1 << 3
    read = read_file | read_dir
    write = read | (1 << 1) | (1 << 4) | (1 << 5) | (1 << 7) | (1 << 8) | (1 << 14)
    masks = (ctypes.c_uint64 * 2)(all_fs, 3 if abi >= 4 else 0)
    fd = libc.syscall(create, ctypes.byref(masks), 16 if abi >= 4 else 8, 0)
    if fd < 0:
        raise RuntimeError("Cannot set up file isolation")

    class Rule(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]

    def allow(path, access=read):
        path = Path(path).resolve()
        if not path.exists():
            return
        handle = os.open(path, os.O_PATH | os.O_CLOEXEC)
        try:
            rule = Rule(access if path.is_dir() else access & ~read_dir, handle)
            if libc.syscall(add, fd, 1, ctypes.byref(rule), 0):
                raise RuntimeError("Cannot add file isolation rule")
        finally:
            os.close(handle)

    try:
        for path in (
            Path(sys.prefix) / "lib",
            Path(sys.base_prefix) / "lib",
            Path(__file__).resolve().parents[1],
            selected(),
            "/usr/lib",
            "/usr/share/zoneinfo",
            "/etc/ld.so.cache",
            "/etc/localtime",
            "/sys/devices/system/cpu",
            "/proc/meminfo",
            "/proc/cpuinfo",
            "/dev/urandom",
            "/dev/null",
        ):
            allow(path)
        for file in ("strategy.py", "version.json", "params.json", "profile.json"):
            item = source / file
            if item.is_symlink():
                raise ValueError("Strategy version changed")
            allow(item)
        if synthetic:
            allow(root())
            cache_folder = Path(os.environ["OIP_CACHE_DIR"]).resolve()
            cache_folder.mkdir(exist_ok=True, parents=True)
            allow(cache_folder, write)
        else:
            for name in MARKETS:
                allow(cache(name))
                allow(calendar_path(name))
                allow(basic_path(name))
                # A reference audit may project only the append-only symbol axis.
                # Do not grant the temporary directory or its siblings access.
                if audit_root is not None:
                    for file in ("symbol.csv", "manifest.json"):
                        item = audit_root / name / "data/cache/meta" / file
                        if not item.is_file() or item.is_symlink():
                            raise ValueError("Invalid reference metadata")
                        allow(item, read_file)
        if output is not None:
            allow(output, write)
        if libc.prctl(38, 1, 0, 0, 0) or libc.syscall(enforce, fd, 0):
            raise RuntimeError("Cannot enforce file isolation")
    finally:
        os.close(fd)
    # Only trusted code has executed to this point. No strategy import (including
    # module-level statements) is allowed until both restrictions have succeeded.
    load()
    filter_process()
