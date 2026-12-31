"""Synthetic boundaries. The kernel probes never pass through the editor."""

import ctypes
import errno
import json
import os
import runpy
import signal
import socket
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

import pytest
from oip.editing import check_code


def validate(line):
    check_code(
        "from aqtrader import Strategy\nclass Demo(Strategy):\n"
        "    def on_bar(self, bar):\n        " + line + "\n"
    )


@pytest.mark.parametrize(
    "attr",
    [
        "gi_frame",
        "gi_code",
        "gi_yieldfrom",
        "cr_frame",
        "cr_code",
        "cr_await",
        "ag_frame",
        "ag_code",
        "ag_await",
        "tb_frame",
        "tb_next",
        "f_back",
        "f_globals",
        "f_locals",
        "f_builtins",
        "f_code",
        "f_trace",
        "f_lasti",
        "f_lineno",
        "co_consts",
        "co_names",
        "co_code",
        "co_filename",
        "query",
    ],
)
def test_forbidden_runtime_attributes(attr):
    for snippet in (
        f"bar.{attr}",
        f"getattr(bar, '{attr}')",
        f"hasattr(bar, '{attr}')",
    ):
        with pytest.raises(ValueError):
            validate(snippet)


@pytest.mark.parametrize(
    "method", ["apply", "agg", "aggregate", "transform", "pipe", "map"]
)
def test_no_indirect_table_method(method):
    for name in ("to_csv", "to_pickle", "eval", "query", "gi_frame", "to_sql"):
        for value in (
            repr(name),
            f"func={name!r}",
            f"['mean', {name!r}]",
            f"{{'x': {name!r}}}",
        ):
            with pytest.raises(ValueError):
                validate(f"bar.{method}({value})")
    for statement in (
        f"bar.{method}('to_' + 'csv')",
        f"bar.{method}(bar.name)",
        f"sum = 'to_pickle'; bar.{method}(sum)",
        f"getattr(bar, '{method}')",
        f"dispatch = bar.{method}",
        f"bar.{method}(*bar.values)",
        f"bar.{method}(None, outcome=('price', 'to_csv'))",
        f"bar.{method}('sum', **bar.options)",
        f"bar.{method}(lambda x: x, 'to_pickle')",
        f"bar.{method}('sum', method='query')",
    ):
        with pytest.raises(ValueError):
            validate(statement)


def test_numerical_operations_remain_available():
    validate("bar.agg(['min','max'])")
    validate("bar.agg(average=('price','mean'))")
    validate("bar.map(lambda x: x + 1)")
    validate("getattr(bar, 'close', 0)")


def protected_probe():
    """Launch the real child entry point, intercepting the very first validator."""
    import fcntl

    from oip import cli, worker
    from oip.engine import syscalls

    def unavailable():
        raise OSError

    if sys.argv[1] == "missing":
        syscalls._library = unavailable
    elif sys.argv[1] in {"tsync", "load"}:
        library = syscalls._library()

        def denied_by_kernel(*args):
            return -errno.EPERM

        if sys.argv[1] == "tsync":
            library.seccomp_attr_set = denied_by_kernel
        else:
            library.seccomp_load = denied_by_kernel
        syscalls._library = lambda: library

    # Private test endpoints, deliberately unrelated to any live application.
    file = str(Path.cwd() / "local.sock")
    unix = socket.socket(socket.AF_UNIX)
    unix.bind(file)
    unix.listen(1)
    uclient = socket.socket(socket.AF_UNIX)
    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("127.0.0.1", 0))
    remote = udp.getsockname()
    dclient = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    parent = os.getppid()
    os.kill(parent, 0)  # Existence check only. No signal is delivered.
    ready = threading.Event()
    results = {}

    def denied(label, action):
        try:
            action()
        except OSError as error:
            results[label] = error.errno == errno.EPERM
        else:
            results[label] = False

    def thread_check():
        if ready.wait(15):
            denied(threading.current_thread().name, socket.socket)

    existing = threading.Thread(target=thread_check, name="existing", daemon=True)
    existing.start()

    def probe(_path):
        assert "aqtrader" in sys.modules
        ready.set()
        existing.join(3)
        new = threading.Thread(target=thread_check, name="new")
        new.start()
        new.join(3)
        denied("unix", lambda: socket.socket(socket.AF_UNIX))
        denied("tcp", socket.socket)
        denied("udp", lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        denied("pair", socket.socketpair)
        denied("unix_connect", lambda: uclient.connect(file))
        denied("udp_connect", lambda: dclient.connect(remote))
        denied("udp_send", lambda: dclient.sendto(b"", remote))
        flags = fcntl.fcntl(udp, fcntl.F_GETFL)
        fcntl.fcntl(udp, fcntl.F_SETFL, flags | os.O_NONBLOCK)
        denied(
            "async_flag", lambda: fcntl.fcntl(udp, fcntl.F_SETFL, flags | os.O_ASYNC)
        )
        denied("async_owner", lambda: fcntl.fcntl(udp, fcntl.F_SETOWN, os.getpid()))
        denied("signal", lambda: os.kill(parent, 0))
        # SIGURG is ignored by default and the parent here is the test harness.
        denied("send_signal", lambda: os.kill(parent, signal.SIGURG))
        # Invalid pid and nonexistent executable keep a failed probe harmless.
        libc = ctypes.CDLL(None, use_errno=True)
        ctypes.set_errno(0)
        result = libc.ptrace(2, -1, 0, 0)
        results["ptrace"] = result == -1 and ctypes.get_errno() == errno.EPERM
        denied("exec", lambda: os.execve(str(Path.cwd() / "absent"), ["absent"], {}))
        print(json.dumps(results), flush=True)
        raise SystemExit(0)

    cli.validate_strategy = probe
    worker.child()


@pytest.mark.parametrize("mode", ["normal", "missing", "tsync", "load"])
def test_worker_blocks_syscalls_before_validation(tmp_path, mode):
    from oip.engine.syscalls import UNAVAILABLE
    from oip.isolation import environment

    source = tmp_path / "version"
    source.mkdir()
    (source / "strategy.py").write_text("# Unused synthetic input")
    request = {
        "path": str(source),
        "job_id": "guard",
        "start": "2025-01-01",
        "end": "2025-01-07",
    }
    env = environment()
    env.pop("OIP_RUN_CHILD")
    proc = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), mode],
        cwd=tmp_path,
        env=env,
        input=json.dumps(request).encode(),
        capture_output=True,
        check=False,
        timeout=40,
    )
    if mode != "normal":
        assert proc.returncode == 1 and not proc.stdout
        assert (source / "runs/guard/error.txt").read_text() == UNAVAILABLE
        return
    assert proc.returncode == 0
    assert json.loads(proc.stdout) == dict.fromkeys(
        (
            "existing",
            "new",
            "unix",
            "tcp",
            "udp",
            "pair",
            "unix_connect",
            "udp_connect",
            "udp_send",
            "signal",
            "send_signal",
            "async_flag",
            "async_owner",
            "ptrace",
            "exec",
        ),
        True,
    )


def test_audit_uses_worker_environment(monkeypatch, tmp_path):
    from oip.config import ROOT
    from oip.isolation import environment

    audit = runpy.run_path(str(ROOT / "scripts/verify_library.py"))

    class Morning:
        @staticmethod
        def now(zone):
            return datetime(2025, 3, 3, 9, tzinfo=zone)

    def capture(cmd, **kwargs):
        assert kwargs["env"] == environment()
        assert "OIP_PARENT_ONLY" not in kwargs["env"]
        assert kwargs["env"]["OIP_RUN_CHILD"] == "1"
        return subprocess.CompletedProcess(cmd, 0, stdout=b'{"isolated": true}')

    monkeypatch.setenv("OIP_PARENT_ONLY", "synthetic")
    calculate = audit["calculate"]
    monkeypatch.setitem(calculate.__globals__, "datetime", Morning)
    monkeypatch.setattr(subprocess, "run", capture)
    assert calculate(("AShare", tmp_path / "strategy.py"), "2025-02-28") == {
        "isolated": True
    }


if __name__ == "__main__":
    protected_probe()
