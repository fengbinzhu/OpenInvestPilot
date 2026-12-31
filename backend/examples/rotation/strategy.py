"""Keep one lot of each selected index member or fund."""

from aqtrader import Strategy


class Rotation(Strategy):
    count = 1
    universe = "CSI300"
    history_depth = 10

    def on_rebalance(self, dt):
        ranks = []
        for code in self.current_universe:
            prices = self.history(code, "close", 4)
            if len(prices):
                ranks.append((prices[-1] / prices.mean(), code))
        selected = {code for _, code in sorted(ranks, reverse=True)[: self.count]}
        for code, shares in self.positions.items():
            if code not in selected:
                self.sell(code, shares)
        for code in sorted(selected):
            if not self.get_position(code):
                self.buy(code, 100)
