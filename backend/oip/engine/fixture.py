"""Bridge explicitly marked synthetic CSV fixtures to aqtrader's indexed dataset."""

from datetime import date, timedelta


def dataset(meta, start, end, daily, strategy, market):
    import numpy as np
    import pandas as pd
    from aqtrader_rs import BarDataset

    from oip.data import load

    frames, bases, context, snap = load(
        meta["pool"],
        start,
        end,
        meta["kind"] == "cross",
        "sh.000300",
        depth=strategy.warmup_bars,
        daily=daily,
    )
    assert snap["synthetic"]
    all_rows = []
    codes = []
    for code, frame in sorted(frames.items()):
        if code == "target_symbol":
            code = (meta["pool"] or ["sh.000300"])[0]
        for row in frame.itertuples():
            if (
                context
                and not meta["pool"]
                and code not in context["date2symbols"][row.date]
            ):
                continue
            all_rows.append(
                (
                    row.date,
                    len(codes),
                    row.open,
                    row.high,
                    row.low,
                    row.close,
                    row.volume,
                )
            )
        codes.append(code.upper())
    if not all_rows:
        raise ValueError("No instrument data in requested period")
    days, ids, *values = zip(*sorted(all_rows))
    # The indexed constructor accepts no suspension mask. The strict synthetic
    # market blocks both sides at the opening quote on a zero-turnover day.
    frozen = np.asarray(
        [
            opening if volume <= 0 else np.nan
            for opening, volume in zip(values[0], values[4], strict=True)
        ]
    )
    data = BarDataset.from_indexed_arrays(
        np.asarray([d.value for d in days], dtype=np.int64),
        np.asarray(ids, dtype=np.uint32),
        codes,
        *(np.asarray(col, dtype=np.float64) for col in values),
        trading_dates=[d.date().isoformat() for d in days],
        active_start_ts=pd.Timestamp(start).value,
        limit_ups=frozen,
        limit_downs=frozen,
    )
    benchmark = pd.Series(bases, name=snap["benchmark"])
    benchmark.index = pd.to_datetime(benchmark.index)
    next_day = date.fromisoformat(max(bases)) + timedelta(days=1)
    while next_day.weekday() >= 5:
        next_day += timedelta(days=1)
    return (
        {
            "dataset": data,
            "benchmark": benchmark.pct_change().fillna(0.0),
            "symbols": codes,
        },
        [*bases, next_day.isoformat()],
        snap,
    )
