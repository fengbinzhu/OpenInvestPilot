"""One instrument, one lot. Exit on a close below the recent mean."""

from aqtrader import Strategy


class Trend(Strategy):
    window = 4
    history_depth = 30

    def on_bar(self, bar):
        prices = self.history(bar.symbol, "close", self.window)
        if len(prices) < self.window:
            return
        holding = self.get_position(bar.symbol)
        if prices[-1] > prices.mean():
            if not holding:
                self.buy(bar.symbol, quantity=100)
        elif holding:
            self.sell(bar.symbol, holding)
