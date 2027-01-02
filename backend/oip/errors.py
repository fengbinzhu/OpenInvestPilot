"""The public error channel carries fixed messages, built-in types and line numbers only."""

import re
import traceback
from pathlib import Path

MESSAGES = {
    "Need at least two benchmark days in range",
    "No constituent lists found",
    "No instrument data in requested period",
    "Strategy version changed",
    "Insufficient instrument history in requested period",
    "Settled equity differs from aqtrader beyond OIP_EQUITY_TOLERANCE",
    "Position valuation differs from aqtrader equity",
    "Next trading session missing from calendar",
    "Market data changed during backtest. Retry later.",
    "Market manifest or calendar unavailable",
    "End date includes an unpublished trading day",
    "Strategy benchmark unavailable or changed",
    "Backtest memory limit exceeded",
    "Worker syscall isolation unavailable",
    "aqtrader unavailable. Assemble the engine and set OIP_ENGINE_DIR.",
    "旧引擎，不能再运行",
}
PUBLIC = re.compile(
    r"(?:Line [0-9]{1,7}: )?(?:Value|Runtime|Index|Key|Type|Arithmetic|Attribute|ZeroDivision|Memory|Strategy|Engine|Assertion|Name|Overflow|Syntax)Error"
)
DATA = re.compile(
    r"(?:(?:sh|sz)\.[0-9]{6}(?:\.synthetic)?\.csv:[0-9]+ (?:invalid OHLC price|missing (?:date|open|high|low|close))|Missing benchmark (?:sh|sz)\.[0-9]{6}(?:\.synthetic)?\.csv)"
)


def clean(message):
    return (
        message
        if message in MESSAGES or PUBLIC.fullmatch(message) or DATA.fullmatch(message)
        else "EngineError"
    )


def public_error(exc):
    # Never serialize arbitrary exception arguments from the execution layer.
    current = exc
    seen = set()
    engine = False
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        for frame in reversed(traceback.extract_tb(current.__traceback__)):
            if (
                Path(frame.filename).name == "strategy.py"
                and Path(frame.filename).parent.name != "oip"
            ):
                return f"Line {frame.lineno}: " + clean(type(current).__name__)
            if Path(frame.filename).parent.name == "engine":
                engine = True
        current = current.__cause__ or current.__context__
    if type(exc) is ValueError and (not engine or str(exc) in MESSAGES):
        safe = clean(str(exc))
        if safe != "EngineError":
            return safe
    return clean(type(exc).__name__)
