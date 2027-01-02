"""Single aqtrader path for backtests, published series and paper portfolios."""

import gc
from hashlib import sha256
from math import isclose

from oip.config import tolerance
from oip.data import feeds
from oip.data.securities import resolve
from oip.engine.bundle import STANDARD_CASH, configure, engine_hash, load, options
from oip.engine.capture import Capture, settle
from oip.metrics import summarize

__all__ = ["run", "settle"]


def fees(options):
    return {
        k: options[k]
        for k in (
            "commission_rate",
            "stamp_tax_rate",
            "min_commission",
            "transfer_fee_rate",
        )
    }


def run(
    source,
    meta,
    params,
    start,
    end,
    *,
    cash=STANDARD_CASH,
    oos_start=None,
    daily=False,
    slippage_bps=None,
    expected_benchmark=None,
    observer=None,
):
    from oip.editing import check_code
    from oip.expressions import validate_runtime

    aq = load()
    from aqtrader.strategy.loader import load_strategy_class

    market = meta.get("market", "AShare")
    fixture = feeds.synthetic()
    if slippage_bps is not None and not fixture:
        raise ValueError("Market execution rules are fixed")
    check_code(source.read_text("utf-8"), market=market)
    for attempt in range(3):
        if attempt:
            # The process-local expression cache is keyed by end date. A
            # same-day correction must not retain matrices from the first run.
            from aqtrader.strategy.factors import _FACTOR_MATRIX_CACHE

            _FACTOR_MATRIX_CACHE.clear()
            # Release the previous native dataset and captured daily portfolios.
            result = capture = strategy = instance = kwargs = trades = None
            gc.collect()
        markers = {} if fixture else feeds.read_feeds()
        try:
            strategy = load_strategy_class(source)
            cfg = configure(
                market,
                None if fixture else feeds.cache(market),
                {} if fixture else feeds.aliases(market),
            )
            settings = options(market, start, end, cash)
            if fixture:
                from oip.engine.fixture import dataset

                kwargs, dates, snap = dataset(meta, start, end, daily, strategy, market)
                capture = Capture(lambda day, symbol: 1.0, daily)
                if slippage_bps is not None:
                    from oip.config import slippage

                    value = slippage(slippage_bps) / 10000
                    cfg.profile = cfg.profile.with_overrides(slippage_pct=value)
                    settings["slippage"]["value"] = value
            else:
                kwargs = {}
                if meta.get("pool"):
                    kwargs["symbols"] = [s.upper() for s in meta["pool"]]
                elif meta.get("universe"):
                    kwargs["universe"] = meta["universe"]
                dates = feeds.calendar(market)
                feeds.check_end(market, end, markers, dates)
                capture = Capture(feeds.Adjustments(market), daily)
                stamp = feeds.stamp(markers)
                snap = {
                    "synthetic": False,
                    "market_sha256": stamp,
                    "sha256": stamp,
                    "missing_symbols": [],
                    "empty_symbols": [],
                }
            instance = capture.observe(strategy, dates)(**params)
            validate_runtime(instance, market)
            result = aq.backtest(
                instance,
                market=cfg,
                start=start,
                end=end,
                cash=cash,
                price_mode="adjusted",
                save_html=False,
                strict_fields=True,
                **kwargs,
            )
            if result.benchmark_returns is None or (
                expected_benchmark and result.benchmark_name != expected_benchmark
            ):
                raise ValueError("Strategy benchmark unavailable or changed")
            if len(result.equity_curve) < (1 if daily else 2):
                raise ValueError("Insufficient instrument history in requested period")
            trades = capture.trades(result, settings)
        except Exception:
            if not fixture and markers != feeds.read_feeds() and attempt < 2:
                continue
            raise
        if fixture or markers == feeds.read_feeds():
            break
    else:
        raise ValueError("Market data changed during backtest. Retry later.")
    base = (
        1 + result.benchmark_returns.reindex(result.equity_curve.index).fillna(0.0)
    ).cumprod()
    curve = []
    high = 1.0
    for (ts, equity), benchmark in zip(result.equity_curve.items(), base, strict=True):
        day = ts.date().isoformat()
        nav = float(equity) / cash
        high = max(high, nav)
        curve.append(
            {
                "date": day,
                "nav": nav,
                "benchmark": float(benchmark),
                "excess": nav - benchmark,
                "drawdown": nav / high - 1,
            }
        )
    if not fixture:
        symbols = {t["symbol"] for t in trades}
        symbols.update(s.lower() for s in meta.get("pool") or ())
        symbols.update(p["symbol"] for rows in capture.positions.values() for p in rows)
        symbols.update(
            s.lower() for orders in capture.pending.values() for s, _, _ in orders
        )
        snap["names"] = resolve(market, symbols)
        # aqtrader includes the first session's benchmark return against the prior close.
        curve[0]["opening_nav"] = 1.0
    audit = [point.copy() for point in curve]
    balances = settle(audit, capture.positions, trades, cash, {})
    for point, (ts, eq), bal in zip(
        audit, result.equity_curve.items(), result.cash_curve, strict=True
    ):
        if not (
            isclose(point["nav"] * cash, eq, abs_tol=tolerance(), rel_tol=1e-11)
            and isclose(
                balances[point["date"]], bal, abs_tol=tolerance(), rel_tol=1e-11
            )
        ):
            raise ValueError(
                "Settled equity differs from aqtrader beyond OIP_EQUITY_TOLERANCE"
            )
    if observer:
        observer(capture, result)
    metrics = summarize(
        curve,
        trades,
        cash,
        fees(settings),
        settings["slippage"]["value"] * 10000,
        oos_start,
    )
    metrics["benchmark"] = result.benchmark_name
    snap.update(
        market=market,
        start=curve[0]["date"],
        end=curve[-1]["date"],
        benchmark=result.benchmark_name,
        engine_hash=engine_hash(),
        engine=settings,
        strategy_hash=sha256(source.read_bytes()).hexdigest(),
        data_dates={name: info["last_date"] for name, info in markers.items()},
    )
    return {
        "metrics": metrics,
        "curve": curve,
        "trades": trades,
        "positions": capture.positions,
        "snapshot": snap,
        **({"ledger": capture.ledger} if daily else {}),
    }
