# -*- coding: utf-8 -*-
"""
驗證新增的 require_ma_bullish_alignment_to_enter 濾網：
1. 開啟時，只有在 MA5 > MA20 > 長期均線 都成立的那根才會真的進場
2. 關閉時（預設），沒有這層限制，進場時間應該更早（或至少不會更晚）
"""
import numpy as np
import pandas as pd

from backtest_engine import run_backtest
from strategy_engine import Strategy, Signal


class BuyOnceHoldForever(Strategy):
    """一買到底策略：只要空手，任何一根都發BUY，方便單純測試進場濾網本身的行為"""

    name = "buy_once_hold_forever"

    def generate_signal(self, df: pd.DataFrame) -> Signal:
        return Signal(
            signal_type="BUY",
            strategy_name=self.name,
            confidence=1.0,
            reason="test",
            indicators={},
        )


# 建構一段合成K線：前面走勢盤整/下跌（三條均線糾結、長期均線在上方），後段才真正
# 轉成多頭排列（MA5 > MA20 > 長期均線），用來驗證濾網有沒有正確延後進場時間到
# 均線排列真的成立的那一根，而不是提早在均線還沒排列好時就進場
rng = np.random.default_rng(7)
n = 220
prices = [50000.0]
for i in range(1, n):
    if i < 150:
        # 前150根：緩跌+雜訊，讓長期均線維持在價格上方、MA5/MA20糾結
        drift = -15
    else:
        # 後面：穩定上漲，讓MA5/MA20/長期均線逐漸拉開成多頭排列
        drift = 120
    prices.append(prices[-1] + drift + rng.normal(0, 40))

dates = pd.date_range("2023-01-01", periods=n, freq="1D", tz="UTC")
# 用 dates 直接當 Series 的 index 建立，避免 pd.DataFrame(..., index=dates) 對已有
# 自己（不同）index 的 Series 做 label 對齊、導致全部變成 NaN 的常見陷阱
close = pd.Series(prices, index=dates)
df = pd.DataFrame(
    {
        "open": close,
        "high": close + 30,
        "low": close - 30,
        "close": close,
        "volume": 100.0,
    },
    index=dates,
)

strategy = BuyOnceHoldForever()

result_no_filter = run_backtest(
    df, strategy, initial_capital=1000.0, leverage=1.0,
    apply_fee=False, simulate_liquidation=False,
)
result_with_filter = run_backtest(
    df, strategy, initial_capital=1000.0, leverage=1.0,
    apply_fee=False, simulate_liquidation=False,
    require_ma_bullish_alignment_to_enter=True,
    long_ma_period=50,
)

assert len(result_no_filter.trades) >= 1, "沒濾網應該一開始就進場"
assert len(result_with_filter.trades) >= 1, "有濾網應該還是要等到均線排列成立才進場，但這個合成資料理論上後段會排列成立"

entry_no_filter = result_no_filter.trades[0].entry_time
entry_with_filter = result_with_filter.trades[0].entry_time
print(f"沒開濾網進場時間：{entry_no_filter}")
print(f"開濾網後進場時間：{entry_with_filter}")

assert entry_with_filter > entry_no_filter, (
    "開啟多頭排列濾網後，進場時間應該比沒濾網時晚（濾網真的有延後進場、擋掉"
    "均線還沒排列好時的訊號）"
)

# 直接檢查：開濾網那筆交易進場當下，MA5 > MA20 > MA50 真的成立
ma5 = df["close"].rolling(5).mean()
ma20 = df["close"].rolling(20).mean()
ma50 = df["close"].rolling(50).mean()
entry_idx = df.index.get_loc(entry_with_filter)
assert ma5.iloc[entry_idx] > ma20.iloc[entry_idx] > ma50.iloc[entry_idx], (
    "開濾網後實際進場那一根，MA5>MA20>MA50 應該要成立"
)
print("[OK] 進場當下確認 MA5 > MA20 > MA50 多頭排列成立")

print("\n全部驗證通過")
