# -*- coding: utf-8 -*-
"""
驗證 backtest_engine.py 新增的 enable_signal_count_entry_filter（第N次符合進場條件
才真的進場，用來跳過行情初期來回洗損的假訊號）：

1. 預設關閉時，跟舊版行為完全一致（回歸測試，用真實資料）
2. 用合成資料精準控制訊號次數，驗證核心行為：
   a. threshold=4時，前3次符合進場條件都被跳過、不產生交易
   b. 第4次符合進場條件時，才真的進場（且進場理由/價格等於這次訊號本身，不是
      被跳過的前幾次）
   c. 之後（第5次以後）符合進場條件都正常進場，累計次數不會歸零重新算
3. 參數驗證：signal_count_entry_threshold < 1 要拋出ValueError
"""
import numpy as np
import pandas as pd

from backtest_engine import run_backtest
from strategy_engine import MovingAverageCrossStrategy, Signal, Strategy

strategy = MovingAverageCrossStrategy(fast_window=5, slow_window=20)

COMMON_KWARGS = dict(
    initial_capital=10000.0,
    leverage=3.0,
    lookback_bars=100,
)

# ---------------------------------------------------------------
# 1. 回歸測試（用真實資料，預設關閉時行為完全一致）
# ---------------------------------------------------------------
daily = pd.read_csv("btc_daily_2017_2026.csv", index_col=0, parse_dates=True)

result_off_explicit = run_backtest(daily, strategy, **COMMON_KWARGS, enable_signal_count_entry_filter=False)
result_off_default = run_backtest(daily, strategy, **COMMON_KWARGS)

assert len(result_off_explicit.trades) == len(result_off_default.trades)
for t1, t2 in zip(result_off_explicit.trades, result_off_default.trades):
    assert t1.entry_time == t2.entry_time
    assert abs(t1.entry_price - t2.entry_price) < 1e-6
    assert t1.entry_reason == t2.entry_reason
print(f"[OK] 1. 關閉時行為完全一致，共{len(result_off_default.trades)}筆交易")


class ScriptedStrategy(Strategy):
    """依索引直接指定每一根K棒要回傳的訊號，方便精準控制測試情境，不用真的算指標。"""

    name = "scripted"

    def __init__(self, signal_map: dict):
        self.signal_map = signal_map

    def generate_signal(self, window: pd.DataFrame) -> Signal:
        idx = len(window) - 1
        sig = self.signal_map.get(idx, "HOLD")
        return Signal(signal_type=sig, strategy_name=self.name, confidence=0.9, reason="test", indicators={})


def make_df(closes):
    n = len(closes)
    dates = pd.date_range("2022-01-01", periods=n, freq="D")
    closes = np.array(closes, dtype=float)
    return pd.DataFrame(
        {"open": closes, "high": closes, "low": closes, "close": closes, "volume": np.full(n, 1000.0)},
        index=dates,
    )


# ---------------------------------------------------------------
# 2. 合成資料：BUY/SELL交替出現5次，全部平盤價格（不會觸發停損/爆倉），
#    只是單純測「第幾次符合進場條件」的計數與跳過邏輯
#    BUY在 idx 5, 8, 11, 14, 17；緊接著的SELL在 6, 9, 12, 15, 18
# ---------------------------------------------------------------
n = 25
closes = [100.0] * n
df = make_df(closes)
scripted = ScriptedStrategy(
    {5: "BUY", 6: "SELL", 8: "BUY", 9: "SELL", 11: "BUY", 12: "SELL", 14: "BUY", 15: "SELL", 17: "BUY", 18: "SELL"}
)

result = run_backtest(
    df,
    scripted,
    initial_capital=200000.0,
    leverage=1.0,
    lookback_bars=200,
    apply_fee=False,
    enable_signal_count_entry_filter=True,
    signal_count_entry_threshold=4,
)

# 5次BUY訊號裡，前3次(idx5,8,11)應該被跳過，只有第4次(idx14)、第5次(idx17)真的進場
assert len(result.trades) == 2, (
    f"threshold=4時，5次BUY訊號應該只有第4、5次真的進場（共2筆），實際{len(result.trades)}筆: "
    f"{[(t.entry_time, t.entry_reason) for t in result.trades]}"
)
print("[OK] 2a. threshold=4時，前3次符合進場條件的訊號都被正確跳過，沒有產生交易")

trade4, trade5 = result.trades
expected_entry4 = df.index[14]
expected_entry5 = df.index[17]
assert trade4.entry_time == expected_entry4, (
    f"第4次訊號應該在idx14（{expected_entry4}）進場，實際{trade4.entry_time}"
)
assert trade5.entry_time == expected_entry5, (
    f"第5次訊號應該在idx17（{expected_entry5}）進場，實際{trade5.entry_time}"
)
print(f"[OK] 2b. 第4次訊號在正確的時間點（{trade4.entry_time.date()}）進場")
print(f"[OK] 2c. 累計次數不會歸零重新算：第5次訊號（idx17）也正常進場，不用等第8次（{trade5.entry_time.date()}）")

# ---------------------------------------------------------------
# 2d. threshold=1 等同關閉這個選項（第一次符合條件就進場）
# ---------------------------------------------------------------
result_threshold1 = run_backtest(
    df,
    scripted,
    initial_capital=200000.0,
    leverage=1.0,
    lookback_bars=200,
    apply_fee=False,
    enable_signal_count_entry_filter=True,
    signal_count_entry_threshold=1,
)
result_filter_off = run_backtest(
    df,
    scripted,
    initial_capital=200000.0,
    leverage=1.0,
    lookback_bars=200,
    apply_fee=False,
    enable_signal_count_entry_filter=False,
)
assert len(result_threshold1.trades) == len(result_filter_off.trades) == 5
for t1, t2 in zip(result_threshold1.trades, result_filter_off.trades):
    assert t1.entry_time == t2.entry_time
print("[OK] 2d. threshold=1時，效果跟關閉這個選項完全一樣（5次訊號都進場）")

# ---------------------------------------------------------------
# 3. 參數驗證
# ---------------------------------------------------------------
for bad_threshold in [0, -1]:
    try:
        run_backtest(
            daily, strategy, **COMMON_KWARGS,
            enable_signal_count_entry_filter=True, signal_count_entry_threshold=bad_threshold,
        )
        raise AssertionError(f"signal_count_entry_threshold={bad_threshold} 應該要拋出ValueError")
    except ValueError as e:
        print(f"[OK] 3. signal_count_entry_threshold={bad_threshold} 正確拋出ValueError: {e}")

print("\n全部驗證通過")
