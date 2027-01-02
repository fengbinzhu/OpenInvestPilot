"""One simulated account per user. It funds every paper investment and adds them up.

The account is kept in US dollars, in whole cents. Strategies trade Chinese shares, so
an investment is converted once at the fixed rate stored with the account.
"""

import asyncio
import os
from bisect import bisect_right
from collections import OrderedDict, defaultdict
from decimal import ROUND_HALF_UP, Decimal
from math import fsum

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from oip import participation
from oip.api.handlers import missing
from oip.data.securities import snapshot_names
from oip.db import (
    Close,
    DailyState,
    Paper,
    Project,
    Session,
    SoldInvestment,
    Version,
    Wallet,
    now,
)
from oip.market import publication_status
from oip.series import read

START = 1_000_000_00
MINIMUM = 1_000_00


def rate():
    return Decimal(os.getenv("OIP_USD_CNY", "7"))


def local(cents, fx):
    """Cents of a dollar to yuan, rounded to fen."""
    return (Decimal(cents) * fx / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)


async def adopt(db, wallet):
    """Accounts from before this one existed move in, as far as the money reaches."""
    old = select(Paper).where(Paper.owner == wallet.owner, Paper.amount.is_(None))
    for p in await db.scalars(old.order_by(Paper.start, Paper.id)):
        cents = int((p.initial_cash * 100 / wallet.rate).to_integral_value())
        if 0 < cents <= wallet.cash:
            p.amount = cents
            wallet.cash -= cents


async def opened(user):
    """Every user has an account. The first visit creates it."""
    async with Session() as db:
        found = await db.get(Wallet, user)
    if found:
        return found
    try:
        async with Session.begin() as db:
            wallet = Wallet(owner=user, initial=START, cash=START, rate=rate())
            db.add(wallet)
            await db.flush()
            await adopt(db, wallet)
    except IntegrityError:  # Another request was faster
        pass
    async with Session() as db:
        return await db.get(Wallet, user)


async def pay(db, user, cents):
    """The condition is part of the write, so two orders cannot spend the same cash."""
    done = await db.execute(
        update(Wallet)
        .where(Wallet.owner == user, Wallet.cash >= cents)
        .values(cash=Wallet.cash - cents)
    )
    return bool(done.rowcount)


def worth(paper, close):
    """Value in dollars. An investment that has not started is still its cash."""
    if paper.proceeds is not None:
        return paper.proceeds / 100
    return paper.amount / 100 * (close.metrics["nav"] if close else 1)


def sale_rates(close):
    """Slippage and fees, as shares of what is sold at the last close."""
    engine = close.snapshot["engine"]
    return (
        engine["slippage"]["value"],
        engine["commission_rate"] + engine["stamp_tax_rate"],
    )


def returns(paper, close, fx):
    """Cents that come back when everything is sold now."""
    if paper.proceeds is not None:
        return paper.proceeds
    if not close:
        return paper.amount
    if participation.proportional(close):
        # Convert the net NAV once. Minimum commission is charged on the
        # standard position, not again on each user's small allocation.
        left = close.metrics["final_value"] - participation.liquidation(close)
        back = (
            Decimal(paper.amount)
            / 100
            * Decimal(str(left))
            / Decimal(str(close.metrics["initial_cash"]))
        )
    else:
        cost = (close.metrics["final_value"] - close.cash) * sum(sale_rates(close))
        back = Decimal(worth(paper, close)) - Decimal(cost) / fx
    return max(0, int((back * 100).to_integral_value(ROUND_HALF_UP)))


async def redeem(id, user, **kwargs):
    """Sell one investment at the last published close and return the money."""
    async with Session.begin() as db:
        p = await db.scalar(
            select(Paper).where(Paper.id == id, Paper.owner == user).with_for_update()
        )
        if not p or p.amount is None:
            return missing
        if p.closed:
            return {"detail": "This investment is already closed"}, 409
        close = await db.get(Close, p.close_id) if p.close_id else None
        wallet = await db.get(Wallet, user)
        proceeds = returns(p, close, wallet.rate)
        state = await db.get(DailyState, 1)
        day = close.day if close else (state and state.asof) or now().date()
        # Frozen accounts are left alone by the daily run.
        done = await db.execute(
            update(Paper)
            .where(Paper.id == id, Paper.closed.is_(None))
            .values(closed=day, proceeds=proceeds, frozen=True, error=None)
        )
        if not done.rowcount:
            return {"detail": "This investment is already closed"}, 409
        await db.execute(
            update(Wallet)
            .where(Wallet.owner == user)
            .values(cash=Wallet.cash + proceeds)
        )
    return {"proceeds": proceeds / 100, "closed": day.isoformat()}


# What the account needs from a published result, by close id. It never changes.
loaded = OrderedDict()


def extract(close, paper=None):
    ref, last = close.series_ref, close.day.isoformat()
    curve = [p for p in read(ref, "curve") if p["date"] <= last]
    book = defaultdict(lambda: [0.0, 0.0, 0.0])  # Quantity, cost, realized
    trades = [t for t in read(ref, "trades") if t["date"] <= last]
    for t in trades:
        row = book[t["symbol"]]
        # Keep the book in adjusted units. Display quantities can change on a
        # split even with no trade, and must never change the cost basis.
        units = t["quantity"] / t.get("adjustment", 1.0)
        value = t["quantity"] * t["price"]
        if t["side"] == "buy":
            row[0] += units
            row[1] += value + t["fee"]
        else:
            cost = row[1] * min(1, units / row[0]) if row[0] else 0
            row[0] -= units
            row[1] -= cost
            row[2] += value - t["fee"] - cost
    result = {
        "days": [p["date"] for p in curve],
        "nav": [p["nav"] for p in curve],
        "positions": [
            {**p, "cost": book[p["symbol"]][1]}
            for p in read(ref, "positions").get(last, [])
        ],
        "rates": sale_rates(close),
        "realized": {k: v[2] for k, v in book.items()},
        "trades": trades,
        "names": snapshot_names(read(ref, "snapshot"), trades, through=last),
    }
    if participation.proportional(close):
        for position in result["positions"]:
            value = position["quantity"] * position["close"]
            position["sale_fee"] = participation.sale_fee(
                value, close.snapshot["engine"]
            )
    return participation.book(result, paper, close) if paper else result


def with_names(series, market=None):
    context = {"names": series.get("names"), "market": market}
    names = snapshot_names(context, series["trades"], series["positions"])
    return dict(series, names=names)


def load(closes):
    for close in closes:
        if close.id not in loaded:
            loaded[close.id] = extract(close)
        loaded.move_to_end(close.id)
    found = {}
    for close in closes:
        series = loaded[close.id]
        found[close.id] = with_names(series, close.snapshot.get("market"))
    while len(loaded) > 64:
        loaded.popitem(last=False)
    return found


async def investments(db, user):
    query = (
        select(Paper, Project, Version, Close)
        .select_from(Paper)
        .join(Version, Version.id == Paper.version_id)
        .join(Project, Project.id == Version.strategy_id)
        .outerjoin(Close, Close.id == Paper.close_id)
        .where(Paper.owner == user, Paper.amount.is_not(None))
        .order_by(Paper.start, Paper.id)
    )
    return (await db.execute(query)).all()


async def state(user):
    await opened(user)
    async with Session() as db:
        # Read the cash and the investments together, or an order between them shows.
        rows = await investments(db, user)
        receipts = list(
            await db.scalars(select(SoldInvestment).where(SoldInvestment.owner == user))
        )
        wallet = await db.get(Wallet, user)

    def project():
        raw = load([r[3] for r in rows if r[3]])
        return {p.id: participation.book(raw[c.id], p, c) for p, _, _, c in rows if c}

    data = await asyncio.to_thread(project)
    # Receipts carry the original investment id, name and final settlement data.
    for receipt in receipts:
        rows.append((receipt, receipt, None, receipt if receipt.detail else None))
        if receipt.detail:
            data[receipt.id] = with_names(receipt.detail)
    if receipts:
        rows.sort(key=lambda r: (r[0].start, r[0].id))
    return wallet, rows, data


def account_days(initial, rows, data):
    """Total assets per day: the starting money plus the profit of each investment."""
    parts = [(p, data[p.id]) for p, _, _, c in rows if c]
    for day in sorted({d for _, s in parts for d in s["days"]}):
        profit = {}
        for p, s in parts:
            if p.closed and day >= p.closed.isoformat():
                profit[p.id] = (p.proceeds - p.amount) / 100
            elif at := bisect_right(s["days"], day):
                profit[p.id] = p.amount / 100 * (s["nav"][at - 1] - 1)
        yield day, round(initial + fsum(profit.values()), 2), profit


def total_curve(initial, rows, data):
    return [
        {"date": d, "total": total} for d, total, _ in account_days(initial, rows, data)
    ]


def profit_history(initial, rows, data, day=None):
    """Differences of displayed balances, in cents. Allocate display rounding only."""
    prior, previous = initial, {}
    items = []
    for stamp, total, profits in account_days(initial, rows, data):
        delta = round(total * 100) - round(prior * 100)
        if day == stamp:
            changes = []
            for p, project, _, _ in rows:
                if p.id not in profits or (p.closed and p.closed.isoformat() < day):
                    continue
                change = (profits[p.id] - previous.get(p.id, 0)) * 100
                changes.append((p.id, project.name, change))
            cents = [round(x[2]) for x in changes]
            gap = delta - sum(cents)
            # Give residual cents to the largest remainders, stable in investment order.
            order = sorted(
                range(len(changes)),
                key=lambda i: changes[i][2] - cents[i],
                reverse=gap > 0,
            )
            for i in order[: abs(gap)]:
                cents[i] += 1 if gap > 0 else -1
            return {
                "date": day,
                "pnl": delta / 100,
                "items": [
                    {"paper": k, "strategy": name, "pnl": n / 100}
                    for (k, name, _), n in zip(changes, cents)
                ],
            }
        if not day:
            items.append(
                {
                    "date": stamp,
                    "total": total,
                    "pnl": delta / 100,
                    "rate": delta / 100 / prior if prior else None,
                }
            )
        prior, previous = total, profits
    if day:
        return missing
    return {"items": items, "sessions": sorted(publication_status().dates)}


def final_sales(paper, series):
    """The share sales behind a redemption. The strategy itself never made them."""
    slip, fees = series["rates"]
    return [
        {
            "side": "sell",
            "date": paper.closed.isoformat(),
            "symbol": x["symbol"],
            "quantity": x["quantity"],
            "price": x["close"] * (1 - slip),
            "fee": x.get("sale_fee", x["quantity"] * x["close"] * fees),
        }
        for x in series["positions"]
    ]


def holdings(rows, data, fx, total):
    """Shares held by all running investments together, and the profit per share."""
    held, gains = {}, defaultdict(float)
    names = {}
    for p, _, _, c in rows:
        if not c:
            continue
        s = data[p.id]
        names |= s["names"]
        for symbol, value in s["realized"].items():
            gains[symbol] += value / fx
        for x in s["positions"]:
            value, cost = x["quantity"] * x["close"], x["cost"]
            gains[x["symbol"]] += (value - cost) / fx
            if p.closed:
                slip, fees = s["rates"]
                gains[x["symbol"]] -= (
                    value * slip + x.get("sale_fee", value * fees)
                ) / fx
                continue
            row = held.setdefault(
                x["symbol"],
                {"quantity": 0, "value": 0, "cost": 0, "strategies": 0},
            )
            row["quantity"] += x["quantity"]
            row["value"] += value / fx
            row["cost"] += cost / fx
            row["strategies"] += 1
            row["price"] = x["close"]
    positions = [
        {
            "symbol": k,
            "name": names.get(k, ""),
            **{f: v if f == "quantity" else round(v, 4) for f, v in row.items()},
            "average": round(row["cost"] * fx / row["quantity"], 4),
            "pnl": round(row["value"] - row["cost"], 2),
            "weight": row["value"] / total if total else 0,
        }
        for k, row in held.items()
    ]
    positions.sort(key=lambda r: -r["value"])
    symbols = [
        {"symbol": k, "name": names.get(k, ""), "pnl": round(v, 2)}
        for k, v in gains.items()
    ]
    symbols.sort(key=lambda r: -r["pnl"])
    if len(symbols) > 10:
        # The rest is one row, so the list still adds up to the whole profit.
        rest = symbols[5:-5]
        pnl = round(fsum(r["pnl"] for r in rest), 2)
        middle = {"symbol": None, "count": len(rest), "pnl": pnl}
        symbols = [*symbols[:5], middle, *symbols[-5:]]
    return positions, symbols


async def portfolio(user, **kwargs):
    try:
        wallet, rows, data = await state(user)
    except OSError:
        return {"detail": "Portfolio files unavailable"}, 503

    def build():
        initial, cash = wallet.initial / 100, wallet.cash / 100
        running = [(p, c) for p, _, _, c in rows if not p.closed]
        invested = fsum(worth(p, c) for p, c in running if c)
        waiting = fsum(worth(p, c) for p, c in running if not c)
        total = cash + invested + waiting
        curve = total_curve(initial, rows, data)
        positions, symbols = holdings(rows, data, float(wallet.rate), total)
        return {
            "currency": "USD",
            "rate": float(wallet.rate),
            "initial": initial,
            "cash": cash,
            "invested": round(invested, 2),
            "waiting": round(waiting, 2),
            "total": round(total, 2),
            "pnl": round(total - initial, 2),
            "minimum": MINIMUM / 100,
            "asof": curve[-1]["date"] if curve else None,
            "curve": curve,
            "positions": positions,
            "symbols": symbols,
            "contributions": [
                {"name": project.name, "pnl": round(worth(p, c) - p.amount / 100, 2)}
                for p, project, _, c in rows
                if c
            ],
        }

    return await asyncio.to_thread(build)


async def history(user, kind=None, offset=0, limit=50, day=None, **kwargs):
    """Money moved in and out of strategies, and the share trades they made."""
    try:
        wallet, rows, data = await state(user)
    except OSError:
        return {"detail": "Portfolio files unavailable"}, 503

    if kind == "pnl":
        return await asyncio.to_thread(
            profit_history, wallet.initial / 100, rows, data, day
        )

    def build():
        fx, items = float(wallet.rate), []
        for p, project, _, c in rows:
            base = {"paper": p.id, "strategy": project.name}
            if kind != "trade":
                begun = min(p.start, p.closed or p.start) if c or p.closed else None
                items.append(
                    {
                        **base,
                        "kind": "invest",
                        "date": begun and begun.isoformat(),
                        "value": p.amount / 100,
                    }
                )
                if p.closed:
                    items.append(
                        {
                            **base,
                            "kind": "redeem" if c else "cancel",
                            "date": p.closed.isoformat(),
                            "value": p.proceeds / 100,
                        }
                    )
            if c and kind != "cash":
                s = data[p.id]
                trades = s["trades"] + (final_sales(p, s) if p.closed else [])
                items += [
                    {
                        **base,
                        "kind": t["side"],
                        "date": t["date"],
                        "symbol": t["symbol"],
                        "name": s["names"].get(t["symbol"], ""),
                        "quantity": t["quantity"],
                        "price": t["price"],
                        "fee": t["fee"] / fx,
                        "value": t["quantity"] * t["price"] / fx,
                    }
                    for t in trades
                ]
        # Later entries of one day happened later, so reverse the whole order.
        items.sort(key=lambda i: i["date"] or "9999")
        items.reverse()
        return {"total": len(items), "items": items[offset : offset + limit]}

    return await asyncio.to_thread(build)
