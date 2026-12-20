from oip.strategy import Strategy


class Pilot(Strategy):
    """Hold one lot above the rolling mean, otherwise stay in cash."""

    def on_bar(self, day, closes):
        code, history = next(iter(closes.items()))
        n = self.params["window"]
        if len(history) >= n:
            return {code: int(history[-1] > sum(history[-n:]) / n)}
