# -*- coding: utf-8 -*-
"""
驗證 backtest_engine.py 新增的 enable_scored_entry（入場評分機制：完全獨立於策略
本身訊號，每一根K棒都重新計算8個評分項目的總分，達到門檻就進場）：

1. 預設關閉時，跟舊版行為完全一致（回歸測試）——確認新增的5個「not enable_scored_entry」
   guard沒有意外影響到原本任何一條進場路徑
2. 用合成資料驗證核心評分行為：
   a. 只開①MA5/MA20黃金交叉一項、權重1、門檻1：只有真的黃金交叉那一根才會進場，
      等同原本策略訊號的定義，但不需要通過任何濾網
   b. 多個項目同時成立時分數會加總：構造一根「MA5/MA20黃金交叉」+「收盤價高於MA5及
      MA20」+「收盤價高於長期均線」同時成立的K棒，門檻設在3，驗證確實進場且entry_reason
      列出3個符合項目
   c. 分數不夠門檻時不會進場：同一根資料，門檻設在4（比實際能拿到的3分還高），驗證
      不會進場
   d. 個別項目關掉（enable_score_*=False）後，即使條件成立也不會加分
3. 用真實BTC資料驗證能正常跑完、entry_reason格式正確
"""
import numpy as np
import pandas as pd

from backtest_engine import run_backtest
from strategy_engine import MovingAverageCrossStrategy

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
# 1. 回歸測試（用真實資料，確認關閉時完全不受影響）
# ---------------------------------------------------------------
daily = pd.read_csv("btc_daily_2017_2026.csv", index_col=0, parse_dates=True)

result_off_explicit = run_backtest(daily, strategy, **COMMON_KWARGS, enable_scored_entry=False)
result_off_default = run_backtest(daily, strategy, **COMMON_KWARGS)

assert len(result_off_explicit.trades) == len(result_off_default.trades)
for t1, t2 in zip(result_off_explicit.trades, result_off_default.trades):
    assert t1.entry_time == t2.entry_time
    assert abs(t1.entry_price - t2.entry_price) < 1e-6
    assert t1.entry_reason == t2.entry_reason
print(f"[OK] 1. 關閉時行為完全一致，共{len(result_off_default.trades)}筆交易")
assert all(
    "評分機制" not in t.entry_reason for t in result_off_default.trades
), "關閉時不應該出現評分機制的entry_reason"
print("[OK] 1b. 關閉時，新的entry_reason不會出現")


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


# ---------------------------------------------------------------
# 2a. 只開MA5/MA20黃金交叉一項，等同策略訊號本身的定義
# ---------------------------------------------------------------
# 前60根打底在100（微幅下降讓MA5<MA20，之後才黃金交叉），第60根後開始上漲觸發交叉
base_down = [100.0 - i * 0.05 for i in range(60)]  # 緩降到97，MA5<MA20
rally = [base_down[-1] * (1.02 ** i) for i in range(1, 41)]
closes_2a = base_down + rally
df_2a = make_df(closes_2a)

ma5_2a = df_2a["close"].rolling(5).mean()
ma20_2a = df_2a["close"].rolling(20).mean()
cross_idx = None
for j in range(1, len(df_2a)):
    if (
        pd.notna(ma5_2a.iloc[j - 1])
        and pd.notna(ma20_2a.iloc[j - 1])
        and pd.notna(ma5_2a.iloc[j])
        and pd.notna(ma20_2a.iloc[j])
        and ma5_2a.iloc[j - 1] <= ma20_2a.iloc[j - 1]
        and ma5_2a.iloc[j] > ma20_2a.iloc[j]
    ):
        cross_idx = j
        break
assert cross_idx is not None, "測試資料前提錯誤：應該要有一次MA5/MA20黃金交叉"

result_2a = run_backtest(
    df_2a,
    strategy,
    initial_capital=10000.0,
    leverage=1.0,
    lookback_bars=200,
    long_ma_period=50,
    enable_scored_entry=True,
    score_threshold=1.0,
    enable_score_ma_cross=True,
    score_weight_ma_cross=1.0,
    enable_score_close_above_ma5_ma20=False,
    enable_score_close_above_long_ma=False,
    enable_score_long_ma_rising=False,
    enable_score_bullish_alignment=False,
    enable_score_kd_golden_cross=False,
    enable_score_ma5_ma20_k_above_d=False,
    enable_score_squeeze_red_to_maroon=False,
)
assert len(result_2a.trades) == 1, f"應該恰好進場一次，實際{len(result_2a.trades)}筆"
trade_2a = result_2a.trades[0]
assert trade_2a.entry_time == df_2a.index[cross_idx], (
    f"只開MA5/MA20黃金交叉一項時，進場時間應該等於交叉那一根"
    f"({df_2a.index[cross_idx].date()})，實際{trade_2a.entry_time.date()}"
)
assert "MA5/MA20黃金交叉" in trade_2a.entry_reason
print(
    f"[OK] 2a. 只開①MA5/MA20黃金交叉、門檻1時，恰好在交叉那一根"
    f"（{trade_2a.entry_time.date()}）進場，entry_reason={trade_2a.entry_reason}"
)

# ---------------------------------------------------------------
# 2b/2c/2d：多項同時成立時分數加總、門檻不夠不進場、個別項目關掉不參與計分
# ---------------------------------------------------------------
# 構造一根同時符合「MA5/MA20黃金交叉」「收盤價高於MA5及MA20」「收盤價高於長期均線」
# 三項的K棒：前面很長一段低檔盤整（拉低長期均線），末端快速上漲穿越所有均線
base_low_2b = [50.0] * 60
rally_2b = [50.0 * (1.05 ** i) for i in range(1, 15)]  # 快速上漲穿越MA5/MA20/長期均線
closes_2b = base_low_2b + rally_2b
df_2b = make_df(closes_2b)

ma5_2b = df_2b["close"].rolling(5).mean()
ma20_2b = df_2b["close"].rolling(20).mean()
long_ma_2b = df_2b["close"].rolling(50).mean()

# 找出「MA5/MA20黃金交叉」且「收盤價同時高於MA5/MA20/長期均線」同時成立的那一根
target_idx = None
for j in range(1, len(df_2b)):
    if (
        pd.notna(ma5_2b.iloc[j - 1])
        and pd.notna(ma20_2b.iloc[j - 1])
        and pd.notna(ma5_2b.iloc[j])
        and pd.notna(ma20_2b.iloc[j])
        and pd.notna(long_ma_2b.iloc[j])
        and ma5_2b.iloc[j - 1] <= ma20_2b.iloc[j - 1]
        and ma5_2b.iloc[j] > ma20_2b.iloc[j]
        and df_2b["close"].iloc[j] > ma5_2b.iloc[j]
        and df_2b["close"].iloc[j] > ma20_2b.iloc[j]
        and df_2b["close"].iloc[j] > long_ma_2b.iloc[j]
    ):
        target_idx = j
        break
assert target_idx is not None, "測試資料前提錯誤：應該要有一根三項評分條件同時成立的K棒"

scored_kwargs = dict(
    initial_capital=10000.0,
    leverage=1.0,
    lookback_bars=200,
    long_ma_period=50,
    enable_scored_entry=True,
    enable_score_ma_cross=True,
    score_weight_ma_cross=1.0,
    enable_score_close_above_ma5_ma20=True,
    score_weight_close_above_ma5_ma20=1.0,
    enable_score_close_above_long_ma=True,
    score_weight_close_above_long_ma=1.0,
    enable_score_long_ma_rising=False,
    enable_score_bullish_alignment=False,
    enable_score_kd_golden_cross=False,
    enable_score_ma5_ma20_k_above_d=False,
    enable_score_squeeze_red_to_maroon=False,
)

# 2b：門檻設3（=剛好三項都要成立），應該在target_idx那一根進場
result_2b = run_backtest(df_2b, strategy, **scored_kwargs, score_threshold=3.0)
assert len(result_2b.trades) == 1, f"應該恰好進場一次，實際{len(result_2b.trades)}筆"
trade_2b = result_2b.trades[0]
assert trade_2b.entry_time == df_2b.index[target_idx], (
    f"門檻剛好等於3分時，應該在三項都成立那一根({df_2b.index[target_idx].date()})進場，"
    f"實際{trade_2b.entry_time.date()}"
)
for label in ["MA5/MA20黃金交叉", "收盤價高於MA5及MA20", "收盤價高於長期均線"]:
    assert label in trade_2b.entry_reason, f"entry_reason應該列出「{label}」，實際：{trade_2b.entry_reason}"
print(
    f"[OK] 2b. 三個評分項目同時成立、門檻剛好3分時，進場且entry_reason列出全部3個"
    f"符合項目：{trade_2b.entry_reason}"
)

# 2c：門檻設4（比實際能拿到的3分還高），全程都不會進場
result_2c = run_backtest(df_2b, strategy, **scored_kwargs, score_threshold=4.0)
assert len(result_2c.trades) == 0, f"門檻高於可能拿到的最高分時不應該進場，實際{len(result_2c.trades)}筆"
print("[OK] 2c. 門檻設得比實際最高分還高時，全程都不會進場")

# 2d：把「收盤價高於長期均線」這項關掉後，即使條件成立也不加分，總分只剩2分，
# 門檻3分時應該不會進場（驗證enable_score_*=False確實讓該項目不參與計分）
scored_kwargs_2d = dict(scored_kwargs)
scored_kwargs_2d["enable_score_close_above_long_ma"] = False
result_2d = run_backtest(df_2b, strategy, **scored_kwargs_2d, score_threshold=3.0)
assert len(result_2d.trades) == 0, (
    f"關掉「收盤價高於長期均線」這項後總分只剩2分，門檻3分不應該進場，"
    f"實際{len(result_2d.trades)}筆"
)
print("[OK] 2d. 關掉個別評分項目（enable_score_*=False）後，即使條件成立也不會加分")

# ---------------------------------------------------------------
# 3. 真實BTC資料：確認能正常跑完，entry_reason格式正確
# ---------------------------------------------------------------
result_real = run_backtest(
    daily,
    strategy,
    initial_capital=10000.0,
    leverage=3.0,
    lookback_bars=100,
    long_ma_period=50,
    exit_on_close_below_ma5_ma20=True,
    enable_scored_entry=True,
    score_threshold=5.0,
)
scored_trades = [t for t in result_real.trades if "評分機制" in t.entry_reason]
print(f"真實資料共{len(result_real.trades)}筆交易，其中{len(scored_trades)}筆是評分機制進場的")
for t in scored_trades:
    assert "總分" in t.entry_reason and "門檻" in t.entry_reason
print("[OK] 3. 真實資料能正常跑完，evaluated entry_reason格式正確")

print("\n全部驗證通過")
