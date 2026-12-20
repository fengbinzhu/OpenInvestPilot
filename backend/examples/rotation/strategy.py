from oip.strategy import Strategy


class Pilot(Strategy):
    """Rotate into the strongest close-to-close performers."""

    def on_bar(self, day, closes):
        def change(code):
            history = closes[code]
            return history[-1] / history[-2] if len(history) > 1 else 1

        ranked = sorted(closes, key=change, reverse=True)
        return {code: 1 for code in ranked[: self.params["count"]]}
