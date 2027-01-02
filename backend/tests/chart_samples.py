"""Tiny date-major feeds with spare capacity, official sessions and sparse quotes."""

import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from oip.charts import MINUTE_ENDS

DAY = "2026-01-06"
LATER = "2026-01-07"


def sample_feed(root, market):
    etf = market == "AShareETF"
    base = root / market / "data"
    cache = base / "cache"
    meta = cache / "meta"
    raw = base / "raw"
    factors = raw / "adjust_factor"
    factors.mkdir(parents=True)
    meta.mkdir(parents=True)
    days = [
        (date(2025, 10, 1) + timedelta(days=i)).isoformat()
        for i in range(92)
        if i % 7 < 3 or i % 7 > 4
    ] + ["2026-01-05", DAY, LATER, "2026-01-08"]
    n = len(days)
    names = (
        ["SH.510010", "SZ.159991"]
        if etf
        else ["SH.600036", "SH.603409", "SH.600519", "SZ.000001", "SH.600000"]
    )
    labels = (
        ["证券基金", "测试基金"]
        if etf
        else ["招商银行", "汇通控股", "贵州茅台", "平安银行", "浦发银行"]
    )
    instruments = len(names)
    basic = "etf_basic.csv" if etf else "stock_basic.csv"
    (raw / basic).write_text(
        "symbol,name,list_date,delist_date,index_name\n"
        + "".join(
            f"{code},{labels[i]},{DAY if i == 2 else days[0]},{'2026-01-05' if i == 3 else ''},{'沪深300' if etf else ''}\n"
            for i, code in enumerate(names)
        )
    )
    (raw / "trade_calendar.csv").write_text(
        "date\n" + "\n".join(days + ["2026-01-09", "2026-01-12"])
    )
    (meta / "date.csv").write_text("date\n" + "\n".join(days))
    (meta / "symbol.csv").write_text("symbol\n" + "\n".join(names))
    (meta / "minute.csv").write_text(
        "time\n" + "\n".join(f"{t // 60:02}:{t % 60:02}:00" for t in MINUTE_ENDS)
    )
    (meta / "manifest.json").write_text(
        json.dumps({"last_date": days[-1], "n_date": n, "n_symbol": instruments})
    )
    for code in names:
        (factors / (code + ".csv")).write_text(
            f"date,adj_factor\n{days[0]},1\n{DAY},2\n2026-01-08,4\n"
        )

    def put(key, data):
        dest = cache / (key + ".npy")
        dest.parent.mkdir(parents=True, exist_ok=True)
        np.save(dest, data, allow_pickle=False)

    columns = instruments + 2
    valid = np.ones((n, columns), dtype=np.uint8)
    if not etf:
        valid[:-3, 2] = 0
        valid[-3:, 3] = 0
        valid[-3, 4] = 0
    # These spare columns have non-null data and must still be ignored.
    put("status/is_tradable", valid)
    close = 20 + np.arange(n)[:, None] * 0.1 + np.arange(columns)[None, :]
    minute = (np.arange(240)[None, :, None] / 240 + close[:, None, :] - 1).astype("f4")
    volume = np.full_like(minute, 100)
    volume[:, 0] = 0
    # Missing tick at 09:33 and an instrument with no continuous quotes at all.
    minute[:, 2, 1] = np.nan
    if etf:
        minute[:, :, 1] = np.nan
    for k, delta in [("open", -0.1), ("close", 0.0), ("low", -2.0), ("high", 1.0)]:
        put("dailyK_adjusted/" + k, close + delta)
        put("1minK_adjusted/" + k, minute + delta)
    put("1minK_adjusted/volume", volume)
    put("1minK_adjusted/amount", minute * volume)
    put("dailyK_adjusted/technical/volume_ratio_5", np.full_like(close, 0.77))
    if etf:
        put("category/sub_category", np.zeros_like(close, dtype=np.int16))
        (cache / "category/category_code.csv").write_text(
            "field,code,value\nsub_category,0,broad\n"
        )
        for name, number in [
            ("NAV", 4.0647),
            ("discount_rate", 0.0566),
            ("total_assets", 292049457944.19),
        ]:
            put("dailyK_adjusted/fund/" + name, np.full_like(close, number))
    else:
        for name, number in [
            ("PE_TTM", 68.442),
            ("PB", 4.57),
            ("dividend_yield_TTM", 0.38),
            ("total_MV", 14903381236),
            ("float_MV", 14352431799),
        ]:
            values = np.full_like(close, number)
            if name == "PE_TTM":
                values[:, 1] = np.nan
                values[:, 2] = -1
                values[:, 4] = np.arange(n)
            put("dailyK_adjusted/valuation/" + name, values)
        industry = np.full_like(close, 71, dtype=np.int16)
        industry[:, 3] = -1
        put("industry/SW_L2", industry)
        put("industry/SW_L1", industry)
        put("dailyK_adjusted/limit_up", np.full_like(close, np.nan))
        put("dailyK_adjusted/limit_down", np.full_like(close, np.nan))
        (cache / "industry/SW_code.csv").write_text(
            "level,code,name\nL1,71,一级\nL2,71,汽车零部件\n"
        )
    put("dailyK_adjusted/volume", np.full_like(close, 25000))
    put("dailyK_adjusted/amount", close * 25000)
    folder = "fund" if etf else "capital"
    put(
        f"dailyK_adjusted/{folder}/turnover",
        np.full_like(close, np.nan if etf else 0.42),
    )
    return days, cache


def setup_data(root):
    for market in ("AShare", "AShareETF"):
        sample_feed(root, market)


if __name__ == "__main__":
    import asyncio

    from oip.charts import related
    from oip.charts.build import build

    workspace = Path(sys.argv[1])
    root = workspace / "quotes"
    setup_data(root)
    os.environ["OIP_DATA_DIR"] = str(root)
    build(workspace / "charts", LATER)
    asyncio.run(related.refresh(workspace / "charts", LATER))
