# -*- coding: utf-8 -*-
"""
驗證 backtest_engine.py 新增的 enable_long_ma_watch_entry（策略BUY訊號被「收盤價須
高於長期均線」這一個濾網擋下時，先觀察，之後某一根收盤價站上長期均線才補進場）：

1. 預設關閉時，跟舊版行為完全一致（回歸測試）
2. 用合成資料驗證核心行為：
   a. 訊號那一根被長期均線濾網擋下時不會馬上進場，之後收盤價站上長期均線那一根才
      補進場（用那一根的收盤價，不是訊號當初那根的價格），且進場時間確實晚於訊號時間
   b. 觀察期間如果策略又發出SELL訊號，取消這次觀察；之後條件就算成立也不會進場
   c. 範圍限定測試：如果同一次訊號是被「其他」濾網（收盤價須高於MA5及MA20）擋下，
      即使收盤價本來就已經高於長期均線，也不會進入觀察狀態、不會補進場
   d. enable_pending_confirmation_entry 開啟時會完全取代這個機制，不會出現這裡的
      entry_reason
3. 用真實BTC資料驗證能正常跑完、新entry_reason出現時，當根收盤價確實高於長期均線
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
    require_close_above_long_ma_to_enter=True,
    long_ma_period=50,
    exit_on_close_below_ma5_ma20=True,
)

# ---------------------------------------------------------------
# 1. 回歸測試（用真實資料）
# ---------------------------------------------------------------
daily = pd.read_csv("btc_daily_2017_2026.csv", index_col=0, parse_dates=True)

result_off_explicit = run_backtest(
    daily, strategy, **COMMON_KWARGS, enable_long_ma_watch_entry=False
)
result_off_default = run_backtest(daily, strategy, **COMMON_KWARGS)

assert len(result_off_explicit.trades) == len(result_off_default.trades)
for t1, t2 in zip(result_off_explicit.trades, result_off_default.trades):
    assert t1.entry_time == t2.entry_time
    assert abs(t1.entry_price - t2.entry_price) < 1e-6
    assert t1.entry_reason == t2.entry_reason
print(f"[OK] 1. 關閉時行為完全一致，共{len(result_off_default.trades)}筆交易")
assert all(
    "解除觀察" not in t.entry_reason for t in result_off_default.trades
), "關閉時不應該出現長期均線觀察補進場的entry_reason"
print("[OK] 1b. 關閉時，新的entry_reason不會出現")


# ---------------------------------------------------------------
# 2. 合成資料驗證核心行為
# ---------------------------------------------------------------
class ScriptedStrategy(Strategy):
    """依索引直接指定每一根K棒要回傳的訊號，方便精準控制測試情境，不用真的算指標。"""

    name = "scripted"

    def __init__(self, signal_map: dict):
        self.signal_map = signal_map  # {index_in_full_df: "BUY"/"SELL"}

    def generate_signal(self, window: pd.DataFrame) -> Signal:
        idx = len(window) - 1
        sig = self.signal_map.get(idx, "HOLD")
        return Signal(signal_type=sig, strategy_name=self.name, confidence=0.9, reason="test", indicators={})


def make_df(closes):
    n = len(closes)
    dates = pd.date_range("2022-01-01", periods=n, freq="D")
    closes = np.array(closes, dtype=float)
    return pd.DataFrame(
        {
            "open": closes,
            "high": closes * 1.001,
            "low": closes * 0.999,
            "close": closes,
            "volume": np.full(n, 1000.0),
        },
        index=dates,
    )


# 情境2a：前50根打底在50（拉低長期均線），接著50根從50線性漲到148（讓收盤價本身
# 墊高、但長期均線MA50因為還在平均前面較低的數字，明顯落後於收盤價），訊號那一根
# （index100）刻意給一個比當時趨勢值低一截的收盤價，讓它跌破長期均線（觸發觀察），
# 之後恢復同樣的上漲速度，讓收盤價之後某一根重新站上長期均線、觸發補進場。
base_low = [50.0] * 50
rising = [50.0 + j * 2.0 for j in range(1, 50)]  # index50~98，50到148
dip_at_signal = [90.0]  # index99，長期均線此時約100，跌破
recovery = [90.0 * (1.02 ** j) for j in range(1, 40)]  # index100起持續回升
closes_2a = base_low + rising + dip_at_signal + recovery
df_2a = make_df(closes_2a)
signal_idx_2a = len(base_low) + len(rising)  # =99
scripted_2a = ScriptedStrategy({signal_idx_2a: "BUY"})

long_ma_full_2a = df_2a["close"].rolling(50).mean()
assert closes_2a[signal_idx_2a] < long_ma_full_2a.iloc[signal_idx_2a], (
    "測試資料前提錯誤：訊號那一根應該要先跌破長期均線才能觸發觀察"
)

result_2a = run_backtest(
    df_2a,
    scripted_2a,
    initial_capital=10000.0,
    leverage=1.0,
    lookback_bars=200,
    long_ma_period=50,
    require_close_above_long_ma_to_enter=True,
    enable_long_ma_watch_entry=True,
)
assert len(result_2a.trades) == 1, f"應該恰好進場一次，實際{len(result_2a.trades)}筆"
trade_2a = result_2a.trades[0]
assert trade_2a.entry_time > df_2a.index[signal_idx_2a], (
    f"進場時間應該晚於訊號發出時間(index {signal_idx_2a}={df_2a.index[signal_idx_2a].date()})，"
    f"實際進場時間={trade_2a.entry_time.date()}"
)
assert "解除觀察" in trade_2a.entry_reason
entry_idx_2a = df_2a.index.get_loc(trade_2a.entry_time)
assert closes_2a[entry_idx_2a] > long_ma_full_2a.iloc[entry_idx_2a], (
    "進場那一根收盤價應該確實高於長期均線"
)
print(
    f"[OK] 2a. BUY訊號在{df_2a.index[signal_idx_2a].date()}發出時被長期均線濾網擋下"
    f"（收盤{closes_2a[signal_idx_2a]:.2f} < 長期均線{long_ma_full_2a.iloc[signal_idx_2a]:.2f}），"
    f"延遲到{trade_2a.entry_time.date()}（收盤價站上長期均線那一根）才進場，"
    f"進場價{trade_2a.entry_price:.2f}"
)

# 情境2b：跟2a一樣先發BUY被長期均線濾網擋下，但在收盤價站回長期均線之前先插入一根
# SELL，取消這次觀察；之後即使收盤價後來站上長期均線，也不應該進場
scripted_2b = ScriptedStrategy({signal_idx_2a: "BUY", signal_idx_2a + 3: "SELL"})
result_2b = run_backtest(
    df_2a,
    scripted_2b,
    initial_capital=10000.0,
    leverage=1.0,
    lookback_bars=200,
    long_ma_period=50,
    require_close_above_long_ma_to_enter=True,
    enable_long_ma_watch_entry=True,
)
assert len(result_2b.trades) == 0, (
    f"觀察被SELL取消後不應該再進場，實際{len(result_2b.trades)}筆: "
    f"{[(t.entry_time.date(), t.entry_reason) for t in result_2b.trades]}"
)
print("[OK] 2b. 觀察期間出現SELL訊號後，即使收盤價後來站上長期均線，也不會進場（觀察已取消）")

# 情境2c（範圍限定）：訊號那一根改成被「收盤價須高於MA5及MA20」這個濾網擋下（不是
# 長期均線），即使收盤價本身已經高於長期均線，也不應該進入觀察狀態、不應該補進場——
# enable_long_ma_watch_entry 只套用在長期均線這一個濾網
base_c = [50.0] * 50
rising_c = [50.0 + j * 2.0 for j in range(1, 50)]  # index50~98，50到148（跟2a同構）
dip_ma5_only = [140.0]  # index99：低於當時MA5/MA20（約144/130.5），但仍高於MA50（約100.8）
recovery_c = [140.0 * (1.02 ** j) for j in range(1, 40)]
closes_2c = base_c + rising_c + dip_ma5_only + recovery_c
df_2c = make_df(closes_2c)
signal_idx_2c = len(base_c) + len(rising_c)  # =99

ma5_full_2c = df_2c["close"].rolling(5).mean()
ma20_full_2c = df_2c["close"].rolling(20).mean()
long_ma_full_2c = df_2c["close"].rolling(50).mean()
assert closes_2c[signal_idx_2c] < ma5_full_2c.iloc[signal_idx_2c], "測試資料前提錯誤：訊號那一根應該跌破MA5"
assert closes_2c[signal_idx_2c] > long_ma_full_2c.iloc[signal_idx_2c], "測試資料前提錯誤：訊號那一根應該仍高於長期均線"

scripted_2c = ScriptedStrategy({signal_idx_2c: "BUY"})
result_2c = run_backtest(
    df_2c,
    scripted_2c,
    initial_capital=10000.0,
    leverage=1.0,
    lookback_bars=200,
    long_ma_period=50,
    require_close_above_ma5_ma20_to_enter=True,
    require_close_above_long_ma_to_enter=True,
    enable_long_ma_watch_entry=True,
)
assert len(result_2c.trades) == 0, (
    f"訊號被其他濾網（非長期均線）擋下時不應該進入觀察狀態，實際{len(result_2c.trades)}筆: "
    f"{[(t.entry_time.date(), t.entry_reason) for t in result_2c.trades]}"
)
print(
    "[OK] 2c. 訊號被「收盤價須高於MA5及MA20」擋下（不是長期均線）時，即使收盤價本來就"
    "高於長期均線，也不會進入觀察狀態、不會補進場（範圍正確限定在長期均線濾網）"
)

# 情境2d：enable_pending_confirmation_entry 開啟時會完全取代這個機制，不會出現
# 「解除觀察」的entry_reason
result_2d = run_backtest(
    daily,
    strategy,
    initial_capital=10000.0,
    leverage=3.0,
    lookback_bars=100,
    require_close_above_long_ma_to_enter=True,
    long_ma_period=50,
    exit_on_close_below_ma5_ma20=True,
    enable_long_ma_watch_entry=True,
    enable_pending_confirmation_entry=True,
    pending_confirmation_ma_lookback_bars=5,
    pending_confirmation_ma_min_rise_pct=1.5,
)
assert all(
    "解除觀察" not in t.entry_reason for t in result_2d.trades
), "enable_pending_confirmation_entry開啟時應該完全取代長期均線觀察機制"
print("[OK] 2d. enable_pending_confirmation_entry開啟時，長期均線觀察機制不會生效")

# ---------------------------------------------------------------
# 3. 真實資料：確認新entry_reason出現時，當根收盤價確實高於長期均線
# ---------------------------------------------------------------
result_real = run_backtest(
    daily,
    strategy,
    **COMMON_KWARGS,
    enable_long_ma_watch_entry=True,
)
watch_trades = [t for t in result_real.trades if "解除觀察" in t.entry_reason]
print(f"真實資料共{len(result_real.trades)}筆交易，其中{len(watch_trades)}筆是長期均線觀察補進場的")

long_ma_full_real = daily["close"].rolling(50).mean()
for t in watch_trades:
    idx = daily.index.get_loc(t.entry_time)
    curr_long_ma = long_ma_full_real.iloc[idx]
    assert daily["close"].iloc[idx] > curr_long_ma, (
        f"{t.entry_time.date()} 進場當根收盤價應該高於長期均線，"
        f"實際收盤={daily['close'].iloc[idx]:.1f} 長期均線={curr_long_ma:.1f}"
    )
print("[OK] 3. 真實資料裡每一筆長期均線觀察補進場，當根收盤價確實高於長期均線")

print("\n全部驗證通過")
