"""Last step of worker isolation, after trusted imports and before strategy loading."""

import ctypes as c
import errno
import fcntl
import os

UNAVAILABLE = "Worker syscall isolation unavailable"
# libseccomp ABI. An unlisted syscall receives EPERM, including new socket,
# signal-sending, tracing, process creation, io_uring and exec interfaces.
ALLOW = 0x7FFF0000
ERROR = 0x00050000
TSYNC = 4
MASKED_EQ = 7
THREAD = 0x00010000
SYSCALLS = [
    "read",
    "readv",
    "pread64",
    "preadv",
    "write",
    "writev",
    "pwrite64",
    "pwritev",
    "lseek",
    "close",
    "fstat",
    "stat",
    "lstat",
    "newfstatat",
    "statx",
    "statfs",
    "fstatfs",
    "access",
    "faccessat",
    "faccessat2",
    "open",
    "openat",
    "readlink",
    "readlinkat",
    "getdents64",
    "getcwd",
    "flock",
    "dup",
    "dup2",
    "dup3",
    "fsync",
    "fdatasync",
    "ftruncate",
    "truncate",
    "mkdir",
    "mkdirat",
    "unlink",
    "unlinkat",
    "rmdir",
    "rename",
    "renameat",
    "renameat2",
    "mmap",
    "mprotect",
    "munmap",
    "mremap",
    "madvise",
    "brk",
    "mincore",
    "getpid",
    "getppid",
    "gettid",
    "getuid",
    "geteuid",
    "getgid",
    "getegid",
    "getgroups",
    "arch_prctl",
    "set_tid_address",
    "set_robust_list",
    "rseq",
    "futex",
    "sched_yield",
    "sched_getaffinity",
    "sched_getparam",
    "sched_getscheduler",
    "getcpu",
    "rt_sigaction",
    "rt_sigprocmask",
    "rt_sigreturn",
    "sigaltstack",
    "poll",
    "ppoll",
    "select",
    "pselect6",
    "clock_gettime",
    "clock_getres",
    "gettimeofday",
    "nanosleep",
    "clock_nanosleep",
    "times",
    "time",
    "getrusage",
    "getrlimit",
    "getrandom",
    "sysinfo",
    "uname",
    "restart_syscall",
    "exit",
    "exit_group",
]


class Comparison(c.Structure):
    _fields_ = [
        ("arg", c.c_uint),
        ("op", c.c_int),
        ("mask", c.c_uint64),
        ("value", c.c_uint64),
    ]


def _library():
    lib = c.CDLL("libseccomp.so.2")
    pointer, uint = c.c_void_p, c.c_uint32
    bindings = {
        "seccomp_init": (pointer, [uint]),
        "seccomp_release": (None, [pointer]),
        "seccomp_attr_set": (c.c_int, [pointer, c.c_int, uint]),
        "seccomp_syscall_resolve_name": (c.c_int, [c.c_char_p]),
        "seccomp_rule_add_array": (
            c.c_int,
            [pointer, uint, c.c_int, uint, c.POINTER(Comparison)],
        ),
        "seccomp_load": (c.c_int, [pointer]),
    }
    for name, (result, args) in bindings.items():
        function = getattr(lib, name)
        function.restype, function.argtypes = result, args
    return lib


def filter_process():
    """Synchronize existing native threads and the RSS watchdog or fail closed."""
    try:
        lib = _library()
        ctx = lib.seccomp_init(ERROR | errno.EPERM)
        if not ctx:
            raise ValueError(UNAVAILABLE)
        try:

            def rule(name, *checks, action=ALLOW):
                number = lib.seccomp_syscall_resolve_name(name.encode("ascii"))
                args = (Comparison * len(checks))(*checks) if checks else None
                if number < 0 or lib.seccomp_rule_add_array(
                    ctx, action, number, len(checks), args
                ):
                    raise ValueError(UNAVAILABLE)

            if lib.seccomp_attr_set(ctx, TSYNC, 1):
                raise ValueError(UNAVAILABLE)
            for name in SYSCALLS:
                rule(name)
            # File locking and descriptor flags are useful. Signal ownership,
            # file notifications and enabling asynchronous I/O signals are not.
            for command in (
                fcntl.F_DUPFD,
                fcntl.F_DUPFD_CLOEXEC,
                fcntl.F_GETFD,
                fcntl.F_SETFD,
                fcntl.F_GETFL,
                fcntl.F_GETLK,
                fcntl.F_SETLK,
                fcntl.F_SETLKW,
                fcntl.F_GETPIPE_SZ,
            ):
                rule("fcntl", Comparison(1, MASKED_EQ, 0xFFFFFFFF, command))
            rule(
                "fcntl",
                Comparison(1, MASKED_EQ, 0xFFFFFFFF, fcntl.F_SETFL),
                Comparison(2, MASKED_EQ, os.O_ASYNC, 0),
            )
            # glibc can retry pthread_create with the inspectable clone ABI.
            # Only new threads in the same thread group may be created.
            rule("clone3", action=ERROR | errno.ENOSYS)
            rule("clone", Comparison(0, MASKED_EQ, THREAD, THREAD))
            if lib.seccomp_load(ctx):
                raise ValueError(UNAVAILABLE)
        finally:
            lib.seccomp_release(ctx)
    except (AttributeError, OSError, c.ArgumentError):
        raise ValueError(UNAVAILABLE) from None
