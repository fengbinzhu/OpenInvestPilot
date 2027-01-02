"""Invest about 95% while the price is above its recent average, otherwise hold cash."""

from aqtrader import Strategy


class Trend(Strategy):
    window = 4
    history_depth = 30

    def on_bar(self, bar):
        prices = self.history(bar.symbol, "close", self.window)
        if len(prices) < self.window:
            return
        if prices[-1] > prices.mean():
            self.target_weight(bar.symbol, weight=0.95)
        else:
            self.target_weight(bar.symbol, weight=0.0)
