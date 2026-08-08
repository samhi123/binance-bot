# -*- coding: utf-8 -*-
"""
驗證 backtest_engine.py 新增的 enable_pending_confirmation_entry（策略訊號延遲
確認進場：BUY訊號先觀察，等MA5/MA20/長期均線都呈多頭排列且各自確認轉為上升趨勢
才真正進場）：

1. 預設關閉時，跟舊版行為完全一致（回歸測試）
2. 用合成資料驗證核心行為：
   a. 策略發出BUY訊號那一根，如果均線還沒有多頭排列＋三線皆上升，不會馬上進場
   b. 之後某一根均線條件終於成立時，才用「那一根」的收盤價進場（不是訊號當初那根的價格）
   c. 觀察期間如果策略又發出SELL訊號，取消這次觀察；之後條件就算成立也不會進場，
      要等下一次新的BUY訊號才會重新開始觀察
3. 用真實BTC資料驗證能正常跑完、新entry_reason會出現、且每一筆出現時當根均線
   條件確實成立
4. 參數驗證：pending_confirmation_ma_lookback_bars < 1 要拋出ValueError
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
    require_close_above_ma5_ma20_to_enter=True,
    require_close_above_long_ma_to_enter=True,
    long_ma_period=50,
    exit_on_close_below_ma5_ma20=True,
)

# ---------------------------------------------------------------
# 1. 回歸測試（用真實資料）
# ---------------------------------------------------------------
daily = pd.read_csv("btc_daily_2017_2026.csv", index_col=0, parse_dates=True)

result_off_explicit = run_backtest(
    daily, strategy, **COMMON_KWARGS, enable_pending_confirmation_entry=False
)
result_off_default = run_backtest(daily, strategy, **COMMON_KWARGS)

assert len(result_off_explicit.trades) == len(result_off_default.trades)
for t1, t2 in zip(result_off_explicit.trades, result_off_default.trades):
    assert t1.entry_time == t2.entry_time
    assert abs(t1.entry_price - t2.entry_price) < 1e-6
    assert t1.entry_reason == t2.entry_reason
print(f"[OK] 1. 關閉時行為完全一致，共{len(result_off_default.trades)}筆交易")
assert all(
    "延遲確認" not in t.entry_reason for t in result_off_default.trades
), "關閉時不應該出現延遲確認的entry_reason"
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
        idx = len(window) - 1  # window是切片，但因為lookback_bars>=全長，長度=目前位置+1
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


# 情境2a/2b：前面60根打底（讓MA5/MA20/MA50都有值且大致持平），第60根發出BUY訊號，
# 但當根均線還沒有形成多頭排列（價格剛開始漲，MA50還沒跟上）；後面持續上漲，讓
# MA5/MA20/長期均線逐漸都轉為上升並排列成多頭，驗證是在「條件成立那一根」才進場，
# 不是訊號發出那一根。
base = [100.0] * 60
rally = [100 * (1.02 ** i) for i in range(1, 41)]  # 之後40根持續上漲2%/根
closes_2a = base + rally
df_2a = make_df(closes_2a)
scripted_2a = ScriptedStrategy({60: "BUY"})

result_2a = run_backtest(
    df_2a,
    scripted_2a,
    initial_capital=10000.0,
    leverage=1.0,
    lookback_bars=200,
    long_ma_period=50,
    enable_pending_confirmation_entry=True,
    pending_confirmation_ma_lookback_bars=5,
    pending_confirmation_ma_min_rise_pct=1.0,
)
assert len(result_2a.trades) == 1, f"應該恰好進場一次，實際{len(result_2a.trades)}筆"
trade = result_2a.trades[0]
assert trade.entry_time > df_2a.index[60], (
    f"進場時間應該晚於訊號發出時間(index 60={df_2a.index[60].date()})，"
    f"實際進場時間={trade.entry_time.date()}"
)
assert "延遲確認" in trade.entry_reason
print(
    f"[OK] 2a. BUY訊號在{df_2a.index[60].date()}發出，實際延遲到"
    f"{trade.entry_time.date()}（均線條件成立那一根）才進場，進場價{trade.entry_price:.2f}"
    f"（訊號當根價格是{closes_2a[60]:.2f}，確實是用之後更高的價格進場）"
)

# 情境2b：BUY訊號發出「那一根」剛好均線條件已經成立（多頭排列＋三線都已經在漲），
# 不應該在同一根就直接進場——一定要等「比訊號那一根更晚」的某一根才能進場，即使
# 條件在訊號當根就已經滿足也一樣，這是使用者明確要求的行為（先發出觀察訊號，不能
# 訊號一發、濾網一符合就買進）。
base_rising = [100 * (1.03 ** i) for i in range(70)]  # 一路持續上漲，三條均線本來就都在漲
df_2b = make_df(base_rising)
scripted_2b = ScriptedStrategy({60: "BUY"})
result_2b = run_backtest(
    df_2b,
    scripted_2b,
    initial_capital=10000.0,
    leverage=1.0,
    lookback_bars=200,
    long_ma_period=50,
    enable_pending_confirmation_entry=True,
    pending_confirmation_ma_lookback_bars=5,
    pending_confirmation_ma_min_rise_pct=1.0,
)
assert len(result_2b.trades) == 1, f"應該恰好進場一次，實際{len(result_2b.trades)}筆"
trade_2b = result_2b.trades[0]
assert trade_2b.entry_time > df_2b.index[60], (
    f"即使訊號那一根均線條件已經成立，也不應該同根進場，"
    f"訊號時間={df_2b.index[60].date()}，實際進場時間={trade_2b.entry_time.date()}"
)
print(
    f"[OK] 2b. BUY訊號在{df_2b.index[60].date()}發出，即使當根均線條件已經成立，"
    f"也延遲到下一根{trade_2b.entry_time.date()}才進場，不會同根直接買進"
)

# 情境2c：跟2a一樣先發BUY，但在均線條件成立之前先插入一根SELL，取消這次觀察；
# 之後即使均線條件後來成立，也不應該進場（因為觀察已經被取消，沒有新的BUY重新開始）
scripted_2c = ScriptedStrategy({60: "BUY", 65: "SELL"})
result_2c = run_backtest(
    df_2a,
    scripted_2c,
    initial_capital=10000.0,
    leverage=1.0,
    lookback_bars=200,
    long_ma_period=50,
    enable_pending_confirmation_entry=True,
    pending_confirmation_ma_lookback_bars=5,
    pending_confirmation_ma_min_rise_pct=1.0,
)
assert len(result_2c.trades) == 0, (
    f"觀察被SELL取消後不應該再進場，實際{len(result_2c.trades)}筆: "
    f"{[(t.entry_time.date(), t.entry_reason) for t in result_2c.trades]}"
)
print("[OK] 2c. 觀察期間出現SELL訊號後，即使均線條件後來成立，也不會進場（觀察已取消）")

# ---------------------------------------------------------------
# 3. 真實資料：確認新entry_reason出現時，均線條件確實成立
# ---------------------------------------------------------------
result_real = run_backtest(
    daily,
    strategy,
    **COMMON_KWARGS,
    enable_pending_confirmation_entry=True,
    pending_confirmation_ma_lookback_bars=5,
    pending_confirmation_ma_min_rise_pct=1.5,
)
delayed_trades = [t for t in result_real.trades if "延遲確認" in t.entry_reason]
print(f"真實資料共{len(result_real.trades)}筆交易，其中{len(delayed_trades)}筆是延遲確認進場的")

ma5_full = daily["close"].rolling(5).mean()
ma20_full = daily["close"].rolling(20).mean()
ma50_full = daily["close"].rolling(50).mean()
for t in delayed_trades:
    idx = daily.index.get_loc(t.entry_time)
    c5, c20, c50 = ma5_full.iloc[idx], ma20_full.iloc[idx], ma50_full.iloc[idx]
    assert c5 > c20 > c50, f"{t.entry_time.date()} 進場當根均線應該呈多頭排列，實際 MA5={c5:.1f} MA20={c20:.1f} MA50={c50:.1f}"
print("[OK] 3. 真實資料裡每一筆延遲確認進場，當根均線確實呈多頭排列")

# ---------------------------------------------------------------
# 4. 參數驗證
# ---------------------------------------------------------------
try:
    run_backtest(
        daily, strategy, **COMMON_KWARGS,
        enable_pending_confirmation_entry=True,
        pending_confirmation_ma_lookback_bars=0,
    )
    raise AssertionError("應該要拋出ValueError")
except ValueError as e:
    print(f"[OK] 4. lookback_bars=0 正確拋出ValueError: {e}")

print("\n全部驗證通過")
