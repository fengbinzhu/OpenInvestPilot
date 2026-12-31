"""Split about 95% of the portfolio equally among selected instruments."""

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
        weight = 0.95 / len(selected) if selected else 0.0
        self.rebalance_weights({code: weight for code in sorted(selected)})
