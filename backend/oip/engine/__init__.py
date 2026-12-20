# Run the installed source unchanged and export the engine's own tables.
import math

import akquant as aq

from oip.config import tolerance
from oip.metrics import summarize


def run(
    source,
    params,
    frames,
    benchmark,
    context,
    options,
    oos_start,
    folder,
    pool,
    daily=False,
):
    context["params"] = params
    result = aq.run_backtest(
        data=frames, strategy_source=str(source), context=context, **options
    )
    result.metrics_df.to_csv(folder / "metrics_df.csv")
    cash = options["initial_cash"]
    lot = options["lot_size"]

    def code(key):
        return pool[0] if key == "target_symbol" else key

    nav = {
        t.date().isoformat(): float(value) / cash
        for t, value in result.equity_curve.items()
    }
    curve = []
    high = 1.0
    for day, base in benchmark.items():
        if day not in nav:
            continue
        value = nav[day]
        high = max(high, value)
        curve.append(
            {
                "date": day,
                "nav": value,
                "benchmark": base,
                "excess": value - base,
                "drawdown": value / high - 1,
            }
        )
    if not curve or (len(curve) < 2 and not daily):
        raise ValueError("Insufficient instrument history in requested period")
    trades = []
    for t in result.executions_df.itertuples():
        trades.append(
            {
                "date": t.timestamp.date().isoformat(),
                "symbol": code(t.symbol),
                "side": t.side,
                "quantity": t.quantity,
                "lots": t.quantity / lot,
                "price": t.price,
                "fee": t.commission,
                "raw_price": t.raw_price,
                "slippage": (t.price - t.raw_price)
                * t.quantity
                * (1 if t.side == "buy" else -1),
            }
        )
    positions = {day: [] for day in benchmark}
    for p in result.positions_df.itertuples():
        day = p.date.date().isoformat()
        if p.long_shares:
            positions[day].append(
                {
                    "symbol": code(p.symbol),
                    "quantity": p.long_shares,
                    "close": p.close,
                    "weight": p.long_shares * p.close / (nav[day] * cash),
                }
            )
    for items in positions.values():
        items.sort(key=lambda item: item["symbol"])
    balances = settle(curve, positions, trades, cash, nav)
    final = float(result.equity_curve.iloc[-1])
    if not math.isclose(curve[-1]["nav"] * cash, final, rel_tol=0, abs_tol=tolerance()):
        raise ValueError(
            "Settled terminal equity differs from AKQuant beyond OIP_EQUITY_TOLERANCE"
        )
    fees = {k: options[k] for k in ("commission_rate", "stamp_tax_rate")}
    metrics = summarize(
        curve, trades, cash, fees, options["slippage"]["value"] * 10000, oos_start
    )
    return {
        **(
            {
                "ledger": close_ledger(
                    result, frames, positions, nav, cash, code, balances
                )
            }
            if daily
            else {}
        ),
        "metrics": metrics,
        "curve": curve,
        "trades": trades,
        "positions": positions,
    }


def settle(curve, positions, trades, initial, nav):
    """Settle all fills before marking positions. A multi-symbol AKQuant
    cash_curve sample can precede later executions with the same timestamp.
    """
    from collections import defaultdict
    from math import fsum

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


def close_ledger(result, frames, positions, nav, initial, code, cash):
    """Reconstruct the close from T orders, never T+1 fills or prices."""
    from collections import defaultdict

    changes = defaultdict(lambda: defaultdict(float))
    for order in result.orders_df.itertuples():
        day = order.created_at.date().isoformat()
        if day not in positions:
            continue
        # orders_df is a final-state table. Ignore later updates when replaying T.
        quantity = order.quantity
        if order.updated_at.date().isoformat() == day:
            if order.status.lower() in {
                "rejected",
                "cancelled",
                "canceled",
                "expired",
                "filled",
            }:
                continue
            quantity -= order.filled_quantity
        changes[day][code(order.symbol)] += (
            quantity if order.side == "buy" else -quantity
        )

    prices = {}
    for alias, frame in frames.items():
        prices[code(alias)] = frame.set_index("date")["close"]
    ledger = {}
    for day, held in positions.items():
        if day not in nav:
            continue
        equity = nav[day] * initial
        current = {p["symbol"]: p for p in held}
        rows = []
        for symbol in sorted(current.keys() | changes[day].keys()):
            delta = changes[day].get(symbol, 0)
            item = current.get(symbol, {})
            price = item.get("close")
            if price is None:
                price = float(prices[symbol].asof(day))
            change = delta * price / equity
            weight = item.get("weight", 0)
            rows.append(
                {
                    "symbol": symbol,
                    "side": "buy" if delta > 0 else "sell" if delta < 0 else "hold",
                    "quantity_change": delta,
                    "current_weight": weight,
                    "target_weight": weight + change,
                    "weight_change": change,
                    "close": price,
                }
            )
        ledger[day] = {
            "cash": cash[day],
            "signal": {
                "asof": day,
                "rebalance": any(r["quantity_change"] for r in rows),
                "items": rows,
            },
        }
    return ledger
