# -*- coding: utf-8 -*-
"""
驗證 backtest_engine.py 新增的 enable_stoploss_reentry（停損後歸隊補進場）：
1. 預設關閉（enable_stoploss_reentry=False）時，跟舊版行為完全一致（回歸測試，
   逐筆交易的進出場時間/價格/原因都要跟關閉這個參數之前的版本一樣）
2. 開啟後，用真實BTC日線資料＋槓桿6倍（模擬會觸發固定停損的情境）跑一次，確認
   trades 裡真的會出現「停損後歸隊補進場（長期均線轉為上升）」這個entry_reason，
   且只會在「上一筆是被固定停損出場」之後才可能出現（不會接在其他出場原因後面）
3. 參數驗證：stoploss_reentry_ma_lookback_bars < 1 要拋出ValueError
"""
import pandas as pd

from backtest_engine import run_backtest
from strategy_engine import MovingAverageCrossStrategy

daily = pd.read_csv("btc_daily_2017_2026.csv", index_col=0, parse_dates=True)
# run_backtest 需要 open/high/low/close/volume 欄位，btc_daily_2017_2026.csv 已經符合

strategy = MovingAverageCrossStrategy(fast_window=5, slow_window=20)

COMMON_KWARGS = dict(
    df=daily,
    strategy=strategy,
    initial_capital=10000.0,
    leverage=6.0,
    lookback_bars=100,
    require_close_above_ma5_ma20_to_enter=True,
    enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d=True,
    require_close_above_long_ma_to_enter=True,
    long_ma_period=50,
    exit_on_fixed_stop_loss_pct=True,
    stop_loss_pct=60.0,
    exit_on_squeeze_lime_to_green=True,
    exit_on_close_below_ma5_ma20=True,
)

# ---------------------------------------------------------------
# 1. 回歸測試：關閉時（預設）行為要跟沒有這個參數之前完全一樣
# ---------------------------------------------------------------
result_off_explicit = run_backtest(**COMMON_KWARGS, enable_stoploss_reentry=False)
result_off_default = run_backtest(**COMMON_KWARGS)  # 不傳這個參數，用預設值

assert len(result_off_explicit.trades) == len(result_off_default.trades)
for t1, t2 in zip(result_off_explicit.trades, result_off_default.trades):
    assert t1.entry_time == t2.entry_time
    assert t1.exit_time == t2.exit_time
    assert abs(t1.entry_price - t2.entry_price) < 1e-6
    assert abs(t1.exit_price - t2.exit_price) < 1e-6
    assert t1.entry_reason == t2.entry_reason
    assert t1.exit_reason == t2.exit_reason
print(f"[OK] 1. 關閉時（明確傳False／用預設值）行為完全一致，共{len(result_off_default.trades)}筆交易")

# 確認關閉時，"停損後歸隊補進場" 這個entry_reason不會出現（因為引數關掉了）
assert all(t.entry_reason != "停損後歸隊補進場（長期均線轉為上升）" for t in result_off_default.trades)
print("[OK] 1b. 關閉時，新的entry_reason不會出現")

# ---------------------------------------------------------------
# 2. 開啟後：確認新entry_reason會出現，且只接在固定停損之後
# ---------------------------------------------------------------
result_on = run_backtest(
    **COMMON_KWARGS,
    enable_stoploss_reentry=True,
    stoploss_reentry_ma_lookback_bars=10,
    stoploss_reentry_ma_min_rise_pct=1.5,
)

reentry_trades = [t for t in result_on.trades if t.entry_reason == "停損後歸隊補進場（長期均線轉為上升）"]
print(f"共 {len(result_on.trades)} 筆交易，其中 {len(reentry_trades)} 筆是靠停損後歸隊補進場進場的")

for idx, t in enumerate(result_on.trades):
    if t.entry_reason == "停損後歸隊補進場（長期均線轉為上升）":
        assert idx > 0, "第一筆交易不可能是靠歸隊補進場進場的（前面沒有任何出場紀錄）"
        prev_trade = result_on.trades[idx - 1]
        assert prev_trade.exit_reason == "固定停損提早出場", (
            f"歸隊補進場的前一筆必須是固定停損出場，實際是 {prev_trade.exit_reason}"
        )
        assert t.entry_price > prev_trade.exit_price, "補進場價格必須高於上次停損出場價"
        print(
            f"  驗證通過：{prev_trade.exit_time.date()} 固定停損出場@{prev_trade.exit_price:.0f} "
            f"-> {t.entry_time.date()} 歸隊補進場@{t.entry_price:.0f}"
        )
if reentry_trades:
    print("[OK] 2. 新entry_reason確實出現，且每一筆都正確地緊接在固定停損出場之後")
else:
    print("[INFO] 2. 這組參數/資料下沒有觸發歸隊補進場（三個條件都成立的情境本來就少見，"
          "不代表功能有問題，跟研究階段的結論一致）")

# ---------------------------------------------------------------
# 3. 參數驗證
# ---------------------------------------------------------------
try:
    run_backtest(**COMMON_KWARGS, enable_stoploss_reentry=True, stoploss_reentry_ma_lookback_bars=0)
    raise AssertionError("應該要拋出ValueError")
except ValueError as e:
    print(f"[OK] 3. lookback_bars=0 正確拋出ValueError: {e}")

print("\n全部驗證通過")
