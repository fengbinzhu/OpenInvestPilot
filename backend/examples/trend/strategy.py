"""Public example: a one-lot filter on a single stock."""

from akquant import Strategy


class Trend(Strategy):
    def on_start(self):
        self.subscribe("target_symbol")

    def on_bar(self, bar):
        ### EDIT START
        window = self.params["window"]
        prices = self.get_history(symbol=bar.symbol, field="close", count=window)
        if len(prices) < window:
            return
        shares = self.get_position(bar.symbol)
        if not shares and prices[-1] > prices.mean():
            self.buy(symbol=bar.symbol, quantity=100)
        elif shares and prices[-1] <= prices.mean():
            self.sell(symbol=bar.symbol, quantity=shares)
        ### EDIT END
