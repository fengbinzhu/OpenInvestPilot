"""One engine run per immutable input tuple, shared across daily consumers."""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from filelock import FileLock

from oip.config import strategy_dir, tolerance
from oip.data.securities import named_items, snapshot_names
from oip.engine import fees
from oip.engine.bundle import LEGACY, engine_hash, options
from oip.errors import clean
from oip.isolation import environment
from oip.metrics import out_of_sample, present, range_metrics, summarize


def key(*values):
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def prepare(version, start, cash, end, stamp):
    if version.engine != "aqtrader":
        raise ValueError(LEGACY)
    settings = options(version.market, start, end, cash)
    digest = key(
        "aqtrader-v1",
        engine_hash(),
        tolerance(),
        version.id,
        version.digest,
        version.market,
        version.universe,
        version.pool,
        version.rebalance_frequency,
        settings,
        version.benchmark,
        stamp,
    )
    root = strategy_dir() / version.code_ref
    runs = root / "runs"
    runs.mkdir(exist_ok=True)
    folder = runs / digest
    timeout = float(os.getenv("OIP_TIMEOUT", "900"))
    with FileLock(str(folder) + ".lock", timeout=timeout + 30):
        if not folder.exists():
            tmp = uuid4().hex
            args = {
                "path": str(root),
                "start": start,
                "end": end,
                "daily": True,
                "job_id": tmp,
                "initial_cash": float(cash),
                "digest": version.digest,
                "params": version.params,
                "locked": version.locked,
                "benchmark": version.benchmark,
            }
            if os.getenv("OIP_DISPATCH") == "offline":
                from oip.spool import dispatch

                dispatch(args, timeout)
            else:
                with TemporaryDirectory(prefix="oip-job-") as cwd:
                    done = subprocess.run(
                        [sys.executable, "-m", "oip.worker", "--child"],
                        cwd=cwd,
                        env=environment(),
                        check=False,
                        timeout=timeout,
                        input=json.dumps(args).encode(),
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                if done.returncode == 86:
                    raise ValueError("Backtest memory limit exceeded")
                if done.returncode:
                    error = runs / tmp / "error.txt"
                    raise ValueError(
                        clean(error.read_text("utf-8"))
                        if error.is_file()
                        else "EngineError"
                    )
            # A retry inside the adapter can succeed on a newer feed. Never
            # attach that result to the old digest, even temporarily.
            snapshot = read(str((runs / tmp).relative_to(strategy_dir())), "snapshot")
            if not snapshot["synthetic"] and snapshot["market_sha256"] != stamp:
                shutil.rmtree(runs / tmp)
                raise ValueError("Market data changed during backtest. Retry later.")
            (runs / tmp).rename(folder)
    return str(folder.relative_to(strategy_dir()).as_posix())


def read(ref, name):
    return json.loads((strategy_dir() / ref / (name + ".json")).read_text("utf8"))


class Series:
    def __init__(self, ref, since=None):
        self.ref = ref
        self.file_bytes = sum(
            (strategy_dir() / ref / f"{name}.json").stat().st_size
            for name in ("curve", "trades", "snapshot", "ledger")
        )
        self.curve = read(ref, "curve")
        self.trades = read(ref, "trades")
        self.snapshot = read(ref, "snapshot")
        self.ledger = read(ref, "ledger")
        if since:
            # Curves and fills are cumulative, but only the relevant daily
            # balances and pending orders are needed to publish a missed week.
            first = min(since.isoformat(), self.curve[-1]["date"])
            self.ledger = {d: item for d, item in self.ledger.items() if d >= first}

    def close(self, version, day):
        from oip.db import Close

        boundary = version.oos_start.isoformat() if version.oos_start else None
        stamp = day.isoformat()
        curve = [x for x in self.curve if x["date"] <= stamp]
        trades = [x for x in self.trades if x["date"] <= stamp]
        ledger = self.ledger[stamp]
        engine = dict(self.snapshot["engine"], end_time=stamp)
        metrics = summarize(
            curve,
            trades,
            engine["initial_cash"],
            fees(engine),
            engine["slippage"]["value"] * 10000,
            boundary,
        )
        metrics["benchmark"] = self.snapshot["benchmark"]
        snapshot = dict(self.snapshot, end=stamp, engine=engine)
        names = snapshot.pop("names")
        signal = dict(
            ledger["signal"],
            items=named_items(ledger["signal"]["items"], snapshot.get("market"), names),
        )
        return Close(
            id=key(self.ref, stamp, boundary),
            version_id=version.id,
            day=day,
            series_ref=self.ref,
            cash=ledger["cash"],
            metrics=metrics,
            snapshot=snapshot,
            signal=signal,
        )


async def republish_boundary(db, version):
    """Publish a new pointer. Keep the original close, ledger and fills immutable."""
    from oip.db import Close, Shared

    pointer = await db.get(Shared, version.id, with_for_update=True)
    if not pointer:
        return False
    old = await db.get(Close, pointer.close_id)
    boundary = version.oos_start.isoformat() if version.oos_start else None
    if old.metrics.get("oos_start") == boundary:
        return False
    stamp = old.day.isoformat()

    def calculate():
        curve = [p for p in read(old.series_ref, "curve") if p["date"] <= stamp]
        if not curve or curve[-1]["date"] != stamp:
            raise ValueError("Published curve does not contain the closing day")
        return out_of_sample(curve, boundary)

    oos = await asyncio.to_thread(calculate)
    updated = Close(
        id=key(old.series_ref, stamp, boundary),
        version_id=version.id,
        day=old.day,
        series_ref=old.series_ref,
        cash=old.cash,
        metrics=dict(old.metrics, oos_start=boundary, oos=oos),
        snapshot=old.snapshot,
        signal=old.signal,
    )
    await db.merge(updated)
    await db.flush()
    pointer.close_id = updated.id
    return True


def payload(close, day=None, start=None):
    ref = close.series_ref
    last = close.day.isoformat()
    if start:
        curve = [point for point in read(ref, "curve") if point["date"] <= last]
        return range_metrics(curve, start)
    if day:
        if day > last:
            return None
        positions = read(ref, "positions")
        if day not in positions:
            return None
        trades = [t for t in read(ref, "trades") if t["date"] == day]
        return {
            "positions": positions[day],
            "trades": trades,
            "names": snapshot_names(close.snapshot, trades, positions[day]),
            "cash": read(ref, "ledger").get(day, {}).get("cash"),
        }
    trades = [t for t in read(ref, "trades") if t["date"] <= last]
    names = snapshot_names(
        read(ref, "snapshot"), trades, close.signal["items"], through=last
    )
    snapshot = dict(close.snapshot, names=names)
    return {
        "curve": [p for p in read(ref, "curve") if p["date"] <= last],
        "metrics": close.metrics,
        "signal": present(close.signal, snapshot.get("market")),
        "snapshot": snapshot,
        "cash": close.cash,
        "trade_days": sorted({t["date"] for t in trades}),
    }
