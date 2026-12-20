"""Public example: rank names by distance from a trailing average."""

import akquant as aq


class Rotation(aq.Strategy):
    def on_start(self):
        for code in self.all_symbols:
            self.subscribe(code)

    def on_cross_section(self, trading_date, timestamp):
        # Target one lot of each selected name. Ties break by stock code.
        ### EDIT START
        ranks = []
        for code in sorted(self.date2symbols[trading_date]):
            prices = self.get_history(symbol=code, field="close", count=4)
            if len(prices) >= 3:
                ranks.append((prices[-1] / prices.mean(), code))
        chosen = {
            code for _, code in sorted(ranks, reverse=True)[: self.params["count"]]
        }
        for code in self.all_symbols:
            delta = (100 if code in chosen else 0) - self.get_position(code)
            if delta:
                order = self.buy if delta > 0 else self.sell
                order(symbol=code, quantity=abs(delta))
        ### EDIT END
