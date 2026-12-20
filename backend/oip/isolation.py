"""Local guardrails only. An untrusted process still needs a separate OS boundary."""

import os


def environment():
    keys = {
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
        "TMPDIR",
        "HOME",
        "USERPROFILE",
        "LANG",
        "LOCALAPPDATA",
        "VIRTUAL_ENV",
        "PYTHONPATH",
        "OIP_STRATEGY_DIR",
        "OIP_CACHE_DIR",
        "OIP_DATA_DIR",
        "OIP_BENCHMARK",
        "OIP_OFFLINE",
        "OIP_COLUMNS",
        "OIP_SLIPPAGE_BPS",
        "OIP_EQUITY_TOLERANCE",
        "OIP_CHILD_MEMORY_MB",
    }
    return {
        **{k: v for k, v in os.environ.items() if k.upper() in keys},
        **{
            k: os.path.abspath(os.environ[k])
            for k in ("OIP_DATA_DIR", "OIP_CACHE_DIR", "OIP_STRATEGY_DIR")
            if os.getenv(k)
        },
        "PYTHONUTF8": "1",
        "OIP_CHILD": "1",
        "PYTHONHASHSEED": "0",
        "DATABASE_URL": "sqlite+aiosqlite:///:memory:",
    }


def constrain():
    if os.name != "nt":
        return
    import ctypes as c
    from ctypes import wintypes as w

    class Basic(c.Structure):
        _fields_ = [
            ("process_time", c.c_longlong),
            ("job_time", c.c_longlong),
            ("flags", w.DWORD),
            ("min", c.c_size_t),
            ("max", c.c_size_t),
            ("active", w.DWORD),
            ("affinity", c.c_size_t),
            ("priority", w.DWORD),
            ("schedule", w.DWORD),
        ]

    class Extended(c.Structure):
        _fields_ = [
            ("basic", Basic),
            ("io", c.c_uint64 * 6),
            ("memory", c.c_size_t),
            ("others", c.c_size_t * 3),
        ]

    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = w.HANDLE
    kernel.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
    kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    job = kernel.CreateJobObjectW(None, None)
    limits = Extended()
    limits.basic.flags = 0x8 | 0x100 | 0x2000  # active processes, memory, kill on close
    limits.basic.active = 1
    limits.memory = int(os.getenv("OIP_CHILD_MEMORY_MB", "4096")) * 1024 * 1024
    # The handle deliberately survives until interpreter shutdown.
    if (
        not job
        or not kernel.SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits))
        or not kernel.AssignProcessToJobObject(job, w.HANDLE(-1))
    ):
        raise c.WinError(c.get_last_error())
