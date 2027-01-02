"""Account projections of immutable standard-fund results. Quotes and rates stay put."""

from math import fsum

MONEY = ("initial_cash", "final_value", "total_cost", "total_fees", "total_slippage")


def proportional(close):
    return close.metrics.get("accounting_version") == "aqtrader-v1"


def fraction(paper, close):
    if not close or not proportional(close):
        return 1.0  # A historical account already contains its actual capital.
    return float(paper.initial_cash) / close.metrics["initial_cash"]


def scaled(row, keys, factor):
    return {
        **row,
        **{k: row[k] * factor for k in keys if k in row and row[k] is not None},
    }


def metrics(values, factor):
    return {
        **scaled(values, MONEY, factor),
        "fees": scaled(values["fees"], ("min_commission",), factor),
    }


def signal(values, factor):
    return {
        **values,
        "items": [scaled(x, ("quantity_change",), factor) for x in values["items"]],
    }


def trades(rows, factor):
    return [
        scaled(row, ("quantity", "lots", "fee", "slippage"), factor) for row in rows
    ]


def positions(rows, factor):
    return [scaled(row, ("quantity", "cost", "sale_fee"), factor) for row in rows]


def project(result, paper, close):
    """Scale one API document, never the common close or its cached results."""
    if not proportional(close) or not result:
        return result
    factor = fraction(paper, close)
    out = scaled(result, ("cash",), factor)
    if "metrics" in result:
        out["metrics"] = metrics(result["metrics"], factor)
        out["signal"] = signal(result["signal"], factor)
        snap = result["snapshot"]
        out["snapshot"] = {
            **snap,
            "engine": scaled(
                snap["engine"], ("initial_cash", "min_commission"), factor
            ),
            "standard_cash": close.metrics["initial_cash"],
            "participation": factor,
        }
    if "positions" in result:
        out["positions"] = positions(result["positions"], factor)
        out["trades"] = trades(result["trades"], factor)
    return out


def book(series, paper, close):
    factor = fraction(paper, close)
    if factor == 1:
        return series
    return {
        **series,
        "positions": positions(series["positions"], factor),
        "trades": trades(series["trades"], factor),
        "realized": {k: value * factor for k, value in series["realized"].items()},
    }


def sale_fee(value, engine):
    """Sell one standard position after slippage, then apportion its commission."""
    notional = value * (1 - engine["slippage"]["value"])
    return max(
        engine["min_commission"], notional * engine["commission_rate"]
    ) + notional * (engine["stamp_tax_rate"] + engine["transfer_fee_rate"])


def liquidation(close):
    """The close signal includes every held instrument even on a no-order day."""
    equity = close.metrics["final_value"]
    engine = close.snapshot["engine"]
    return fsum(
        value * engine["slippage"]["value"] + sale_fee(value, engine)
        for item in close.signal["items"]
        if (value := item["current_weight"] * equity) > 0
    )
