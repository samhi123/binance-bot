# -*- coding: utf-8 -*-
"""
驗證 exchange_adapter.py 新增的 BinanceFuturesAdapter（合約交易所介接層）：
1. get_klines() 回傳格式跟現貨 BinanceAdapter.get_klines() 一致（同一種Kline
   dataclass），確保 DataLayer 可以原封不動沿用
2. get_symbol_price() 正確解析
3. get_balances() 正確把 futures_account_balance() 的原始格式換算成
   free=availableBalance／locked=balance-availableBalance
4. place_market_order() 正確解析下單結果，且avgPrice缺漏時會退而求其次查詢
   最新價格
5. set_margin_type() 遇到「已經是這個模式」(-4046) 的錯誤時正確吞掉，其他
   錯誤正常往上拋
6. set_leverage() 正確呼叫 client.futures_change_leverage()
7. get_position_risk() 正確解析

不會真的連線幣安API或需要真實金鑰——直接繞過 __init__（不呼叫
config.get_futures_settings()／不建立真的 python-binance Client），改用
一個FakeClient手動塞進adapter.client，只測試「BinanceFuturesAdapter拿到
python-binance回應之後怎麼處理」這一段邏輯。
"""
from binance.exceptions import BinanceAPIException

from exchange_adapter import BinanceFuturesAdapter, Kline, Balance, OrderResult, PositionRisk


def make_adapter(fake_client) -> BinanceFuturesAdapter:
    adapter = BinanceFuturesAdapter.__new__(BinanceFuturesAdapter)
    adapter.testnet = True
    adapter.client = fake_client
    return adapter


class FakeClient:
    KLINE_INTERVAL_1HOUR = "1h"
    ORDER_TYPE_MARKET = "MARKET"

    def __init__(self):
        self.margin_type_calls = []
        self.leverage_calls = []
        self.last_order_kwargs = None

    def futures_klines(self, symbol, interval, limit):
        # 幣安K線原始格式：[open_time, open, high, low, close, volume, close_time, ...]
        return [
            [1000, "100.0", "110.0", "90.0", "105.0", "12.5", 1999, "x", 0, "y", "z", "w"],
            [2000, "105.0", "115.0", "95.0", "110.0", "8.2", 2999, "x", 0, "y", "z", "w"],
        ]

    def futures_historical_klines(self, symbol, interval, start_str, end_str):
        return self.futures_klines(symbol, interval, 500)

    def futures_symbol_ticker(self, symbol):
        return {"symbol": symbol, "price": "123.45"}

    def futures_account_balance(self):
        return [
            {"asset": "USDT", "balance": "10000.0", "availableBalance": "8000.0"},
            {"asset": "BUSD", "balance": "0.0", "availableBalance": "0.0"},
        ]

    def futures_change_margin_type(self, symbol, marginType):
        self.margin_type_calls.append((symbol, marginType))

    def futures_change_leverage(self, symbol, leverage):
        self.leverage_calls.append((symbol, leverage))

    def futures_position_information(self, symbol):
        return [
            {
                "symbol": symbol,
                "positionAmt": "0.5",
                "entryPrice": "100.0",
                "markPrice": "102.0",
                "liquidationPrice": "80.0",
                "leverage": "5",
                "unRealizedProfit": "1.0",
            }
        ]

    def futures_create_order(self, symbol, side, type, quantity):
        self.last_order_kwargs = dict(symbol=symbol, side=side, type=type, quantity=quantity)
        return {
            "orderId": 999888,
            "symbol": symbol,
            "side": side,
            "type": type,
            "status": "FILLED",
            "avgPrice": "101.5",
            "executedQty": str(quantity),
            "cumQuote": str(101.5 * quantity),
            "updateTime": 1234567,
        }


class FakeClientNoAvgPrice(FakeClient):
    """模擬avgPrice還沒回填的極少數情況，驗證退而求其次查詢當下最新價格。"""

    def futures_create_order(self, symbol, side, type, quantity):
        return {
            "orderId": 111,
            "symbol": symbol,
            "side": side,
            "type": type,
            "status": "NEW",
            "avgPrice": "0.00000",
            "executedQty": "0",
            "cumQuote": "0",
            "updateTime": 1234567,
        }


class FakeClientMarginTypeAlreadySet(FakeClient):
    def futures_change_margin_type(self, symbol, marginType):
        raise BinanceAPIException(
            type("Resp", (), {"text": '{"code":-4046,"msg":"No need to change margin type."}'})(),
            400,
            '{"code":-4046,"msg":"No need to change margin type."}',
        )


class FakeClientMarginTypeOtherError(FakeClient):
    def futures_change_margin_type(self, symbol, marginType):
        raise BinanceAPIException(
            type("Resp", (), {"text": '{"code":-1000,"msg":"Some other error."}'})(),
            400,
            '{"code":-1000,"msg":"Some other error."}',
        )


# ---------------------------------------------------------------
# 1. get_klines()
# ---------------------------------------------------------------
adapter = make_adapter(FakeClient())
klines = adapter.get_klines("BTCUSDT", interval="1h", limit=500)
assert len(klines) == 2
assert isinstance(klines[0], Kline)
assert klines[0].open == 100.0 and klines[0].close == 105.0 and klines[0].high == 110.0
assert klines[1].close == 110.0
print("[OK] 1. get_klines() 正確解析成Kline dataclass列表")

klines_hist = adapter.get_klines("BTCUSDT", interval="1h", start_str="2023-01-01")
assert len(klines_hist) == 2
print("[OK] 1b. 有給start_str時走futures_historical_klines()，一樣正確解析")

# ---------------------------------------------------------------
# 2. get_symbol_price()
# ---------------------------------------------------------------
price = adapter.get_symbol_price("BTCUSDT")
assert price == 123.45
print("[OK] 2. get_symbol_price() 正確解析")

# ---------------------------------------------------------------
# 3. get_balances()
# ---------------------------------------------------------------
balances = adapter.get_balances()
usdt = [b for b in balances if b.asset == "USDT"][0]
assert isinstance(usdt, Balance)
assert usdt.free == 8000.0, f"free應該等於availableBalance=8000.0，實際{usdt.free}"
assert usdt.locked == 2000.0, f"locked應該等於balance-availableBalance=2000.0，實際{usdt.locked}"
# BUSD balance=0，不應該出現在結果裡（min_amount預設0.0，>不是>=）
assert not any(b.asset == "BUSD" for b in balances)
print(f"[OK] 3. get_balances() 正確換算 free={usdt.free}／locked={usdt.locked}，餘額為0的資產正確被濾掉")

# ---------------------------------------------------------------
# 4. place_market_order()
# ---------------------------------------------------------------
fake_client_4 = FakeClient()
adapter4 = make_adapter(fake_client_4)
order = adapter4.place_market_order("BTCUSDT", "BUY", 0.01)
assert isinstance(order, OrderResult)
assert order.order_id == "999888"
assert order.price == 101.5
assert order.quantity == 0.01
assert abs(order.quote_qty - 101.5 * 0.01) < 1e-9
assert order.fee == 0.0  # 已知限制，見exchange_adapter.py docstring
assert fake_client_4.last_order_kwargs == {
    "symbol": "BTCUSDT", "side": "BUY", "type": "MARKET", "quantity": 0.01,
}
print("[OK] 4. place_market_order() 正確解析下單結果並回傳OrderResult")

# ---------------------------------------------------------------
# 4b. avgPrice缺漏時退而求其次查詢最新價格
# ---------------------------------------------------------------
adapter4b = make_adapter(FakeClientNoAvgPrice())
order_fallback = adapter4b.place_market_order("BTCUSDT", "BUY", 0.02)
assert order_fallback.price == 123.45, "avgPrice缺漏時應該退而求其次用get_symbol_price()查到的價格"
assert order_fallback.quantity == 0.02, "executedQty缺漏時應該退而求其次用下單要求的quantity"
print("[OK] 4b. avgPrice/executedQty缺漏時正確退而求其次，不會整個流程中斷")

# ---------------------------------------------------------------
# 5. set_margin_type()
# ---------------------------------------------------------------
fake_client_5 = FakeClient()
adapter5 = make_adapter(fake_client_5)
adapter5.set_margin_type("BTCUSDT", "ISOLATED")
assert fake_client_5.margin_type_calls == [("BTCUSDT", "ISOLATED")]
print("[OK] 5. set_margin_type() 正常情況下正確呼叫futures_change_margin_type()")

adapter5b = make_adapter(FakeClientMarginTypeAlreadySet())
adapter5b.set_margin_type("BTCUSDT", "ISOLATED")  # 不應該拋出例外
print("[OK] 5b. set_margin_type() 遇到-4046（已經是這個模式）正確吞掉，不拋出例外")

adapter5c = make_adapter(FakeClientMarginTypeOtherError())
try:
    adapter5c.set_margin_type("BTCUSDT", "ISOLATED")
    raise AssertionError("應該要拋出例外")
except BinanceAPIException:
    print("[OK] 5c. set_margin_type() 遇到其他錯誤（非-4046）正確往上拋，不會被吞掉")

# ---------------------------------------------------------------
# 6. set_leverage()
# ---------------------------------------------------------------
fake_client_6 = FakeClient()
adapter6 = make_adapter(fake_client_6)
adapter6.set_leverage("BTCUSDT", 5)
assert fake_client_6.leverage_calls == [("BTCUSDT", 5)]
print("[OK] 6. set_leverage() 正確呼叫futures_change_leverage()")

# ---------------------------------------------------------------
# 7. get_position_risk()
# ---------------------------------------------------------------
adapter7 = make_adapter(FakeClient())
risk = adapter7.get_position_risk("BTCUSDT")
assert isinstance(risk, PositionRisk)
assert risk.position_amt == 0.5
assert risk.entry_price == 100.0
assert risk.mark_price == 102.0
assert risk.liquidation_price == 80.0
assert risk.leverage == 5.0
assert risk.unrealized_pnl == 1.0
print("[OK] 7. get_position_risk() 正確解析")

print("\n全部驗證通過")
