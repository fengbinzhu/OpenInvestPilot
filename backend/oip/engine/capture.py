"""Capture the close during the run. A final order table has already seen the future."""

from bisect import bisect_right
from collections import defaultdict
from math import fsum, isclose, isfinite

from oip.config import tolerance


def with_successor(dates, calendar):
    """Add exactly one calendar date for schedule lookup, never a market bar."""
    if not dates:
        return dates
    i = bisect_right(calendar, dates[-1])
    if i == len(calendar):
        raise ValueError("Next trading session missing from calendar")
    return [*dates, calendar[i]]


class Capture:
    def __init__(self, adjustment, daily):
        self.adjustment = adjustment
        self.daily = daily
        self.positions = {}
        self.ledger = {}
        self.pending = {}

    def observe(self, strategy, calendar):
        capture = self

        class Observed(strategy):
            def _configure_runtime(self, *, trading_dates, **kwargs):
                super()._configure_runtime(
                    trading_dates=with_successor(trading_dates, calendar), **kwargs
                )

            def on_after_trading(self, dt, timestamp):
                super().on_after_trading(dt, timestamp)
                capture.close(dt.isoformat(), self._engine)

        return Observed

    def close(self, day, engine):
        equity = float(engine.equity)
        if not isfinite(equity) or equity <= 0:
            raise ValueError("Nonpositive portfolio equity")
        held = engine.positions_dict()
        changes = defaultdict(float)
        pending = []
        if self.daily:
            for order in engine.open_orders():
                if order.created_date != day:
                    continue
                remaining = order.quantity - order.filled_quantity
                if remaining <= 0:
                    continue
                changes[order.symbol] += (
                    remaining if order.side_str == "buy" else -remaining
                )
                # Keep each open order for exact cut-off verification, without tags.
                pending.append((order.symbol, order.side_str, remaining))
            self.pending[day] = sorted(pending)
        rows = []
        positions = []
        for symbol in sorted(held.keys() | changes.keys()):
            adj = self.adjustment(day, symbol)
            price = engine.get_last_price(symbol) / adj
            if not isfinite(price) or price <= 0:
                raise ValueError("Invalid closing price")
            quantity = held.get(symbol, 0) * adj
            weight = quantity * price / equity
            if quantity:
                positions.append(
                    {
                        "symbol": symbol.lower(),
                        "quantity": quantity,
                        "close": price,
                        "weight": weight,
                        "adjustment": adj,
                    }
                )
            if self.daily:
                delta = changes.get(symbol, 0) * adj
                change = delta * price / equity
                rows.append(
                    {
                        "symbol": symbol.lower(),
                        "side": "buy" if delta > 0 else "sell" if delta < 0 else "hold",
                        "quantity_change": delta,
                        "current_weight": weight,
                        "target_weight": weight + change,
                        "weight_change": change,
                        "close": price,
                    }
                )
        self.positions[day] = positions
        cash = float(engine.cash)
        marked = fsum([cash, *(item["quantity"] * item["close"] for item in positions)])
        if not isclose(marked, equity, rel_tol=1e-11, abs_tol=tolerance()):
            raise ValueError("Position valuation differs from aqtrader equity")
        if self.daily:
            self.ledger[day] = {
                "cash": cash,
                "signal": {
                    "asof": day,
                    "rebalance": any(changes.values()),
                    "items": rows,
                },
            }

    def trades(self, result, options):
        trades = []
        slip = options["slippage"]
        if slip["type"] not in ("percent", "zero"):
            raise ValueError("Unsupported slippage model")
        for fill in result.trades_df.itertuples(index=False):
            day = fill.trading_date
            adj = self.adjustment(day, fill.symbol)
            qty = fill.quantity * adj
            price = fill.price / adj
            sign = 1 if fill.side == "buy" else -1
            raw = price / (1 + sign * slip["value"])
            trades.append(
                {
                    "date": day,
                    "symbol": fill.symbol.lower(),
                    "side": fill.side,
                    "quantity": qty,
                    "lots": qty / options["lot_size"],
                    "price": price,
                    "raw_price": raw,
                    "adjustment": adj,
                    "fee": fill.commission,
                    "slippage": sign * (price - raw) * qty,
                }
            )
        return trades


def settle(curve, positions, trades, initial, nav):
    """Independent mark-to-market check in displayed, unadjusted units."""
    flows = defaultdict(list)
    for trade in trades:
        value = trade["quantity"] * trade["price"]
        flows[trade["date"]].extend(
            [value if trade["side"] == "sell" else -value, -trade["fee"]]
        )
    balances = {}
    cash = initial
    high = 1.0
    for point in curve:
        day = point["date"]
        cash = fsum([cash, *flows[day]])
        balances[day] = cash
        held = positions[day]
        equity = fsum([cash, *(p["quantity"] * p["close"] for p in held)])
        for p in held:
            p["weight"] = p["quantity"] * p["close"] / equity
        value = nav[day] = equity / initial
        high = max(high, value)
        point.update(
            nav=value, excess=value - point["benchmark"], drawdown=value / high - 1
        )
    return balances
