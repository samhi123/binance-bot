# -*- coding: utf-8 -*-
"""
驗證修正：分批進場／分批出場時，圖表買賣點標記要用「實際成交價」
（first_entry_fill_price／final_exit_fill_price），不能用表格/CSV顯示的
「金額加權平均進場/出場價」（entry_price／exit_price）。

背景bug：entry_time 對應第一批進場那根K棒，但舊版直接拿 entry_price（全部批次
成交完的加權平均，通常比第一批本身的價格高）當Y座標，導致買進箭頭浮到那根K棒
實際成交價之上。exit_time 對應最後一次平倉事件那根K棒，同理若拿分批獲利了結的
加權平均 exit_price 當Y座標，也會對不上那根K棒自己的實際成交價。
"""
import pandas as pd

from backtest_engine import run_backtest
from strategy_engine import Strategy, Signal


class BuyOnceHoldForever(Strategy):
    name = "buy_once_hold_forever"

    def generate_signal(self, df: pd.DataFrame) -> Signal:
        return Signal(
            signal_type="BUY", strategy_name=self.name, confidence=1.0,
            reason="test", indicators={},
        )


def make_df(closes, start="2024-01-01"):
    n = len(closes)
    dates = pd.date_range(start, periods=n, freq="1D", tz="UTC")
    close = pd.Series(closes, index=dates)
    return pd.DataFrame(
        {
            "open": close,
            "high": close + 0.01,
            "low": close - 0.01,
            "close": close,
            "volume": 100.0,
        },
        index=dates,
    )


strategy = BuyOnceHoldForever()

# ---------------------------------------------------------------
# 情境1：分批進場三批都成交，驗證 first_entry_fill_price 等於第一批的實際
# 成交價（100），而不是三批的加權平均（明顯較高）
# ---------------------------------------------------------------
closes_1 = [100.0] * 3 + [111.0] * 3 + [121.0] * 3 + [125.0]
df_1 = make_df(closes_1)
result_1 = run_backtest(
    df_1, strategy, initial_capital=1000.0, leverage=1.0,
    apply_fee=False, simulate_liquidation=False,
    enable_scaled_entry=True,
)
assert len(result_1.trades) == 1
trade_1 = result_1.trades[0]
print("情境1：entry_price(加權均價)=", trade_1.entry_price,
      " first_entry_fill_price(第一批實際成交價)=", trade_1.first_entry_fill_price)

assert trade_1.entry_tranche_count == 3, "應該用滿3批進場"
# 加權平均進場價必須明顯高於第一批實際成交價（因為後面兩批在更高價位加碼）
assert trade_1.entry_price > trade_1.first_entry_fill_price + 1.0, (
    f"加權均價({trade_1.entry_price})應該明顯高於第一批實際成交價({trade_1.first_entry_fill_price})，"
    "否則這個測試情境本身沒有驗證到問題"
)
# 修正重點：first_entry_fill_price 必須精確等於第一批的實際成交價100，不是加權平均
assert abs(trade_1.first_entry_fill_price - 100.0) < 1e-6, (
    f"first_entry_fill_price應該是第一批實際成交價100，實際{trade_1.first_entry_fill_price}"
    "——這就是買進箭頭會浮到K棒上方的bug"
)
print("[OK] 情境1：first_entry_fill_price正確對應第一批實際成交價，不受後續加碼影響")

# ---------------------------------------------------------------
# 情境2：分批出場三批都獲利了結，驗證 final_exit_fill_price 等於最後一批的
# 實際成交價（151），而不是三批的加權平均（明顯較低，因為前兩批在較低價位了結）
# ---------------------------------------------------------------
closes_2 = [100.0] * 3 + [116.0] * 3 + [131.0] * 3 + [151.0]
df_2 = make_df(closes_2)
result_2 = run_backtest(
    df_2, strategy, initial_capital=1000.0, leverage=1.0,
    apply_fee=False, simulate_liquidation=False,
    enable_scaled_exit=True,
)
assert len(result_2.trades) == 1
trade_2 = result_2.trades[0]
print("情境2：exit_price(加權均價)=", trade_2.exit_price,
      " final_exit_fill_price(最後一批實際成交價)=", trade_2.final_exit_fill_price)

assert trade_2.exit_tranche_count == 3, "應該分3批出場"
assert trade_2.exit_price < trade_2.final_exit_fill_price - 1.0, (
    f"加權均價({trade_2.exit_price})應該明顯低於最後一批實際成交價({trade_2.final_exit_fill_price})，"
    "否則這個測試情境本身沒有驗證到問題"
)
assert abs(trade_2.final_exit_fill_price - 151.0) < 1e-6, (
    f"final_exit_fill_price應該是最後一批實際成交價151，實際{trade_2.final_exit_fill_price}"
)
print("[OK] 情境2：final_exit_fill_price正確對應最後一批實際成交價，不受之前分批獲利了結拉低")

# ---------------------------------------------------------------
# 情境3（迴歸）：兩個分批開關都關閉時，first_entry_fill_price/final_exit_fill_price
# 應該完全等於entry_price/exit_price（單筆全額進出場，只有一批）
# ---------------------------------------------------------------
closes_3 = [100.0] * 5 + [130.0] * 5
df_3 = make_df(closes_3)
result_3 = run_backtest(
    df_3, strategy, initial_capital=1000.0, leverage=1.0,
    apply_fee=False, simulate_liquidation=False,
)
assert len(result_3.trades) == 1
trade_3 = result_3.trades[0]
assert trade_3.first_entry_fill_price == trade_3.entry_price
assert trade_3.final_exit_fill_price == trade_3.exit_price
print("[OK] 情境3：關閉分批功能時，新欄位與原本entry_price/exit_price完全一致（迴歸無誤）")

print("\n全部驗證通過")
