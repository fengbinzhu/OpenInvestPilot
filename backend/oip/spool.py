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

from filelock import FileLock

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


def dispatch(args, timeout):
    """Stage just one immutable version. Hold the lock until its result is consumed."""
    token = uuid4().hex
    source = Path(args["path"])
    request = IN / "request.json"
    with FileLock(str(IN / ".lock"), timeout=timeout + 30):
        request.unlink(missing_ok=True)
        # Wait until an interrupted request is no longer using the slot.
        until = time.monotonic() + timeout + 10
        while (OUT / "busy").exists():
            if time.monotonic() > until:
                raise TimeoutError
            time.sleep(0.1)
        for name in INPUTS:
            (IN / name).unlink(missing_ok=True)
            if (source / name).is_file():
                shutil.copyfile(source / name, IN / name)
        data = dict(args, path=str(IN), job_id=token)
        tmp = IN / "request.tmp"
        tmp.write_text(
            json.dumps({"args": data, "timeout": timeout, "id": args["job_id"]})
        )
        tmp.replace(request)
        try:
            while time.monotonic() <= until:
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
            raise TimeoutError
        finally:
            request.unlink(missing_ok=True)
            for name in INPUTS:
                (IN / name).unlink(missing_ok=True)


def compute(job):
    args = job["args"]
    token = args["job_id"]
    output = OUT / "runs"
    if output.exists():
        shutil.rmtree(output)
    error = None
    try:
        with TemporaryDirectory(prefix="oip-job-") as cwd:
            result = subprocess.run(
                [sys.executable, "-m", "oip.worker", "--child"],
                input=json.dumps(args).encode(),
                env=environment(),
                cwd=cwd,
                timeout=min(job["timeout"], float(os.environ["OIP_TIMEOUT"])),
                stderr=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                check=False,
            )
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
    setup("worker")
    busy = OUT / "busy"
    busy.unlink(missing_ok=True)
    previous = None
    while True:
        beat("worker")
        time.sleep(0.15)
        request = IN / "request.json"
        if not request.is_file():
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
