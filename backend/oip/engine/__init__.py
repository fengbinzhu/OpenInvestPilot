"""Only this adapter imports AKQuant. All fills and account equity come from the engine."""

import akquant as aq
import pandas as pd

from oip.metrics import summarize

CASH = 100000
LOT = 100
FEES = {
    "commission_rate": 0.0003,
    "min_commission": 5,
    "transfer_fee_rate": 0.00001,
    "stamp_tax_rate": 0.0005,
}


def run(strategy, pool, bars, benchmark, changes, cross, slippage_bps, oos_start):
    history = {code: [] for code in pool}
    pending = {}

    class Adapter(aq.Strategy):
        def on_bar(self, bar):
            day = (
                pd.Timestamp(bar.timestamp, unit="ns", tz="Asia/Shanghai")
                .date()
                .isoformat()
            )
            pending[bar.symbol] = bar.close
            if len(pending) < len(pool):
                return
            for code in pool:
                history[code].append(pending[code])
            pending.clear()
            if cross and day not in changes:
                return
            targets = strategy.on_bar(day, history)
            if targets is None:
                return
            if not set(targets) <= set(pool) or any(
                type(n) is not int or n < 0 for n in targets.values()
            ):
                raise ValueError(
                    "Expected non-negative target lots from the stock pool"
                )
            for code in pool:
                delta = LOT * targets.get(code, 0) - self.get_position(code)
                if delta:
                    order = self.buy if delta > 0 else self.sell
                    order(symbol=code, quantity=abs(delta))

    data = pd.DataFrame(bars)
    data["timestamp"] = pd.to_datetime(data.pop("date") + " 15:00:00").dt.tz_localize(
        "Asia/Shanghai"
    )
    result = aq.run_backtest(
        data=data,
        strategy=Adapter,
        symbols=pool,
        initial_cash=CASH,
        timezone="Asia/Shanghai",
        lot_size=LOT,
        t_plus_one=True,
        show_progress=False,
        fill_policy=aq.NextOpen(),
        slippage={"type": "percent", "value": slippage_bps / 10000},
        **FEES,
    )
    nav = {
        t.date().isoformat(): float(v) / CASH for t, v in result.equity_curve.items()
    }
    curve = []
    high = 1.0
    for day, base in benchmark.items():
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
    trades = []
    for t in result.executions_df.itertuples():
        trades.append(
            {
                "date": t.timestamp.date().isoformat(),
                "symbol": t.symbol,
                "side": t.side,
                "quantity": t.quantity,
                "lots": t.quantity / LOT,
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
                    "symbol": p.symbol,
                    "quantity": p.long_shares,
                    "close": p.close,
                    "weight": p.long_shares * p.close / (nav[day] * CASH),
                }
            )
    for items in positions.values():
        items.sort(key=lambda item: item["symbol"])
    metrics = summarize(curve, trades, CASH, FEES, slippage_bps, oos_start)
    return {
        "metrics": metrics,
        "curve": curve,
        "trades": trades,
        "positions": positions,
    }
