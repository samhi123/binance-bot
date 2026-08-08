# -*- coding: utf-8 -*-
"""
驗證 backtest_engine.py 新增的 enable_squeeze_entry_wider_stop_loss（「收盤價高於
MA5＋Squeeze亮紅轉黑＋K>D」這條進場規則觸發的部位，改用獨立的
squeeze_entry_stop_loss_pct，不受全局stop_loss_pct影響）：

1. 預設關閉（enable_squeeze_entry_wider_stop_loss=False）時，跟舊版行為完全一致
   （回歸測試，逐筆交易的進出場時間/價格/原因都要跟關閉這個參數之前的版本一樣）
2. 核心行為（用真實BTC日線資料驗證，不依賴精確重現Squeeze指標觸發時機）：
   把全局stop_loss_pct設得極緊（1%，槓桿6倍時換算價格跌幅只要0.083%就觸發，
   實測下「非Squeeze早進場」的交易100%都會被這個極緊門檻停損出場），開啟這個
   選項、squeeze_entry_stop_loss_pct設得極寬（90%）後：
   a. 「Squeeze早進場」的交易不再100%被固定停損出場（部分改用其他出場規則
      正常出場），證明它們確實改用了寬鬆的門檻，逃過了緊門檻
   b. 「非Squeeze早進場」的交易完全不受影響，還是100%被緊門檻停損出場
   c. 反過來，關閉這個選項時（同樣極緊的stop_loss_pct=1%），「Squeeze早進場」
      的交易也會100%被緊門檻停損出場，證明沒開啟時兩種進場路徑共用同一個
      （緊的）全局停損，這個選項確實是造成上面a點差異的原因
3. 參數驗證：squeeze_entry_stop_loss_pct 超出(0,100)範圍要拋出ValueError
   （只在enable_squeeze_entry_wider_stop_loss開啟時才驗證）
"""
import pandas as pd

from backtest_engine import run_backtest
from strategy_engine import MovingAverageCrossStrategy

daily = pd.read_csv("btc_daily_2017_2026.csv", index_col=0, parse_dates=True)
strategy = MovingAverageCrossStrategy(fast_window=5, slow_window=20)

SQ_ENTRY_REASON = "收盤價高於MA5且Squeeze亮紅轉黑且K>D進場"

COMMON_KWARGS = dict(
    initial_capital=10000.0,
    leverage=6.0,
    lookback_bars=100,
    enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d=True,
    exit_on_fixed_stop_loss_pct=True,
    stop_loss_pct=60.0,
)

# ---------------------------------------------------------------
# 1. 回歸測試：關閉時（明確傳False／預設值）行為要跟沒有這個參數之前完全一樣
# ---------------------------------------------------------------
result_off_explicit = run_backtest(
    daily, strategy, **COMMON_KWARGS, enable_squeeze_entry_wider_stop_loss=False
)
result_off_default = run_backtest(daily, strategy, **COMMON_KWARGS)

assert len(result_off_explicit.trades) == len(result_off_default.trades)
for t1, t2 in zip(result_off_explicit.trades, result_off_default.trades):
    assert t1.entry_time == t2.entry_time
    assert t1.exit_time == t2.exit_time
    assert abs(t1.entry_price - t2.entry_price) < 1e-6
    assert abs(t1.exit_price - t2.exit_price) < 1e-6
    assert t1.entry_reason == t2.entry_reason
    assert t1.exit_reason == t2.exit_reason
print(f"[OK] 1. 關閉時（明確傳False／用預設值）行為完全一致，共{len(result_off_default.trades)}筆交易")

# ---------------------------------------------------------------
# 2. 核心行為：極緊全局停損(1%) + 極寬Squeeze早進場停損(90%)
# ---------------------------------------------------------------
TIGHT_KWARGS = dict(
    initial_capital=10000.0,
    leverage=6.0,
    lookback_bars=100,
    enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d=True,
    exit_on_fixed_stop_loss_pct=True,
    stop_loss_pct=1.0,
)

result_off_tight = run_backtest(daily, strategy, **TIGHT_KWARGS, enable_squeeze_entry_wider_stop_loss=False)
sq_off = [t for t in result_off_tight.trades if t.entry_reason == SQ_ENTRY_REASON]
other_off = [t for t in result_off_tight.trades if t.entry_reason != SQ_ENTRY_REASON]
assert sq_off, "測試前提：這組真實資料應該要有至少一筆Squeeze早進場的交易，沒有的話測試場景失效"
assert all(t.exit_reason == "固定停損提早出場" for t in sq_off), (
    "關閉這個選項時，Squeeze早進場的交易也應該100%被極緊的全局停損出場（證明沒開啟時"
    f"共用同一個緊門檻），實際出場原因：{set(t.exit_reason for t in sq_off)}"
)
assert all(t.exit_reason == "固定停損提早出場" for t in other_off), (
    "非Squeeze早進場的交易應該100%被極緊的全局停損出場，"
    f"實際出場原因：{set(t.exit_reason for t in other_off)}"
)
print(
    f"[OK] 2c. 關閉這個選項時，Squeeze早進場（{len(sq_off)}筆）跟其他進場（{len(other_off)}筆）"
    "的交易，在極緊停損下都100%被固定停損出場，證明兩者共用同一個全局門檻"
)

result_on_wide = run_backtest(
    daily, strategy, **TIGHT_KWARGS,
    enable_squeeze_entry_wider_stop_loss=True, squeeze_entry_stop_loss_pct=90.0,
)
sq_on = [t for t in result_on_wide.trades if t.entry_reason == SQ_ENTRY_REASON]
other_on = [t for t in result_on_wide.trades if t.entry_reason != SQ_ENTRY_REASON]
assert sq_on, "測試前提：開啟後應該還是要有Squeeze早進場的交易"
assert any(t.exit_reason != "固定停損提早出場" for t in sq_on), (
    "開啟這個選項、Squeeze早進場改用極寬的90%停損後，應該至少有一筆逃過極緊的1%全局停損、"
    f"改用其他出場規則正常出場，實際出場原因：{set(t.exit_reason for t in sq_on)}"
)
print(f"[OK] 2a. 開啟後，Squeeze早進場的交易（{len(sq_on)}筆）不再100%被緊門檻停損出場，"
      f"出場原因變成：{set(t.exit_reason for t in sq_on)}，證明確實改用了寬鬆門檻")

assert all(t.exit_reason == "固定停損提早出場" for t in other_on), (
    "開啟這個選項不應該影響非Squeeze早進場的交易，它們應該仍然100%被極緊的全局停損出場，"
    f"實際出場原因：{set(t.exit_reason for t in other_on)}"
)
print(f"[OK] 2b. 開啟後，非Squeeze早進場的交易（{len(other_on)}筆）完全不受影響，仍100%被全局緊門檻停損出場")

# ---------------------------------------------------------------
# 3. 參數驗證
# ---------------------------------------------------------------
for bad_pct in [0.0, -10.0, 100.0, 150.0]:
    try:
        run_backtest(
            daily, strategy, **COMMON_KWARGS,
            enable_squeeze_entry_wider_stop_loss=True, squeeze_entry_stop_loss_pct=bad_pct,
        )
        raise AssertionError(f"squeeze_entry_stop_loss_pct={bad_pct} 應該要拋出ValueError")
    except ValueError as e:
        print(f"[OK] 3. squeeze_entry_stop_loss_pct={bad_pct} 正確拋出ValueError: {e}")

# 關閉時，squeeze_entry_stop_loss_pct 就算超出範圍也不應該驗證（沒生效，不影響任何行為）
result_ignored = run_backtest(
    daily, strategy, **COMMON_KWARGS,
    enable_squeeze_entry_wider_stop_loss=False, squeeze_entry_stop_loss_pct=999.0,
)
assert len(result_ignored.trades) == len(result_off_default.trades)
print("[OK] 3b. 關閉這個選項時，squeeze_entry_stop_loss_pct就算超出範圍也不會驗證、不影響結果")

print("\n全部驗證通過")
