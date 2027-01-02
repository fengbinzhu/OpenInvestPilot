"""Single-slot, file-based transport between trusted schedulers and offline compute."""

import json
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from filelock import FileLock, Timeout

from oip import shutdown
from oip.errors import clean
from oip.isolation import environment
from oip.runtime import beat, setup

IN = Path("/inbox")
OUT = Path("/outbox")
INPUTS = ("strategy.py", "params.json", "version.json")
RESULTS = (
    "metrics.json",
    "curve.json",
    "positions.json",
    "trades.json",
    "snapshot.json",
    "inputs.json",
    "metrics_df.csv",
)
log = logging.getLogger(__name__)


def dispatch(args, timeout, cancelled=None):
    """Stage just one immutable version. Hold the lock until its result is consumed."""
    token = uuid4().hex
    source = Path(args["path"])
    request = IN / "request.json"
    until = time.monotonic() + timeout + 5

    def check():
        if shutdown.expired():
            import asyncio

            raise asyncio.CancelledError
        if (cancelled and cancelled.is_set()) or time.monotonic() > until:
            raise TimeoutError

    lock = FileLock(str(IN / ".lock"))
    while True:
        check()
        try:
            lock.acquire(timeout=0.1)
            break
        except Timeout:
            continue
    tmp = IN / "request.tmp"
    try:
        # Do not let a new job reuse the slot until the old process has exited.
        request.unlink(missing_ok=True)
        while (OUT / "busy").exists():
            check()
            time.sleep(0.1)
        check()
        for name in INPUTS:
            (IN / name).unlink(missing_ok=True)
            if (source / name).is_file():
                if (source / name).is_symlink():
                    raise ValueError("Strategy version changed")
                shutil.copyfile(source / name, IN / name)
        data = dict(args, path=str(IN), job_id=token)
        tmp.write_text(
            json.dumps({"args": data, "timeout": timeout, "id": args["job_id"]})
        )
        tmp.replace(request)
        while True:
            check()
            try:
                response = json.loads((OUT / "status").read_text())
            except FileNotFoundError:
                time.sleep(0.1)
                continue
            if response["token"] != token:
                time.sleep(0.1)
                continue
            if response["error"]:
                if response["error"] == "timeout":
                    raise TimeoutError
                raise ValueError(clean(response["error"]))
            folder = source / "runs" / args["job_id"]
            # The strategy may have been erased during the run. Leave it that way.
            try:
                folder.parent.mkdir(exist_ok=True)
            except FileNotFoundError:
                raise ValueError("Strategy removed") from None
            folder.mkdir()
            for name in (
                *RESULTS,
                *(("ledger.json",) if args.get("daily") else ()),
            ):
                path = OUT / "runs" / token / name
                if (
                    not path.resolve().is_relative_to(OUT.resolve())
                    or not path.is_file()
                    or path.is_symlink()
                ):
                    raise ValueError("EngineError")
                shutil.copyfile(path, folder / name)
            return
    finally:
        try:
            request.unlink(missing_ok=True)
            tmp.unlink(missing_ok=True)
            for name in INPUTS:
                (IN / name).unlink(missing_ok=True)
        finally:
            lock.release()


def compute(job):
    args = job["args"]
    token = args["job_id"]
    output = OUT / "runs"
    if output.exists():
        shutil.rmtree(output)
    error = None
    try:
        with TemporaryDirectory(prefix="oip-job-") as cwd:
            # The scheduler removes the request upon cancellation. The busy
            # marker prevents a different request from replacing it meanwhile.
            timeout = min(job["timeout"], float(os.environ["OIP_TIMEOUT"]))
            deadline = time.monotonic() + timeout
            with subprocess.Popen(
                [sys.executable, "-m", "oip.worker", "--child"],
                stdin=subprocess.PIPE,
                env=environment(),
                cwd=cwd,
                stderr=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
            ) as result:
                payload = json.dumps(args).encode()
                try:
                    while True:
                        if shutdown.expired():
                            # Leave the immutable pending request for a restarted worker.
                            return
                        left = deadline - time.monotonic()
                        if left <= 0 or not (IN / "request.json").is_file():
                            raise subprocess.TimeoutExpired(result.args, timeout)
                        try:
                            result.communicate(payload, timeout=min(0.2, left))
                            break
                        except subprocess.TimeoutExpired:
                            payload = None  # communicate resumes the original write
                finally:
                    if result.poll() is None:
                        result.kill()
                        result.wait()
        if result.returncode:
            log.error(
                "Calculation exited with status %d",
                result.returncode,
                extra={"job": job["id"]},
            )
            path = output / token / "error.txt"
            error = clean(path.read_text()) if path.is_file() else "EngineError"
            if result.returncode == 86:
                error = "Backtest memory limit exceeded"
    except subprocess.TimeoutExpired:
        error = "timeout"
    except Exception:
        log.exception("Calculation failed", extra={"job": job["id"]})
        error = "EngineError"
    temp = OUT / "status.tmp"
    temp.write_text(json.dumps({"token": token, "error": error}))
    temp.replace(OUT / "status")
    log.info("Calculation completed", extra={"job": job["id"]})


def serve():
    shutdown.install()
    setup("worker")
    busy = OUT / "busy"
    busy.unlink(missing_ok=True)
    previous = None
    while not shutdown.requested():
        beat("worker")
        time.sleep(0.15)
        request = IN / "request.json"
        if shutdown.requested() or not request.is_file():
            continue
        busy.touch()
        try:
            job = json.loads(request.read_text())
            if job["args"]["job_id"] != previous:
                compute(job)
                previous = job["args"]["job_id"]
        except FileNotFoundError:
            pass
        finally:
            busy.unlink(missing_ok=True)


if __name__ == "__main__":
    serve()
