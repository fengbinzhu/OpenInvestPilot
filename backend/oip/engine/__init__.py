# Run the installed source unchanged and export the engine's own tables.
import akquant as aq

from oip.metrics import summarize


def run(source, params, frames, benchmark, context, options, oos_start, folder, pool):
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
    if len(curve) < 2:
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
    fees = {k: options[k] for k in ("commission_rate", "stamp_tax_rate")}
    metrics = summarize(
        curve, trades, cash, fees, options["slippage"]["value"] * 10000, oos_start
    )
    return {
        "metrics": metrics,
        "curve": curve,
        "trades": trades,
        "positions": positions,
    }
