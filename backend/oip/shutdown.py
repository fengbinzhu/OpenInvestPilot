"""Cooperative process shutdown for dedicated pollers, never API or job children."""

import asyncio
import signal
from time import monotonic

_requested = None
_wake = None
_idle = None


def requested():
    return _requested is not None


def expired():
    return requested() and monotonic() - _requested >= 3


def _stop(*_):
    global _requested
    if not requested():
        _requested = monotonic()
        if _wake:
            _wake()


def install():
    return signal.signal(signal.SIGTERM, _stop)


async def pause(seconds):
    """Wake an idle scheduler immediately. Ordinary calls outside a service are unchanged."""
    if _idle is None:
        await asyncio.sleep(seconds)
    elif not requested():
        try:
            await asyncio.wait_for(_idle.wait(), timeout=seconds)
        except TimeoutError:
            pass


async def supervise(main, grace):
    global _wake, _idle
    _idle = asyncio.Event()
    loop = asyncio.get_running_loop()
    task = asyncio.create_task(main)

    # SIGTERM first closes admission. Allow an in-flight transaction to finish,
    # then use normal cancellation to release SQL, process and file handles.
    def drain():
        _idle.set()
        loop.call_later(grace, task.cancel)

    def wake():
        loop.call_soon_threadsafe(drain)

    _wake = wake
    if requested():
        drain()
    try:
        await task
    except asyncio.CancelledError:
        if not requested():
            raise
    finally:
        _wake = None
        _idle = None


def run(main, *, grace=3):
    old = install()
    try:
        asyncio.run(supervise(main, grace))
    finally:
        signal.signal(signal.SIGTERM, old)
