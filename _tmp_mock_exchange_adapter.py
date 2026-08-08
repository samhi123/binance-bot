class BinanceAdapter:
    def __init__(self, *args, **kwargs):
        self.testnet = True

    def get_klines(self, *args, **kwargs):
        return []
