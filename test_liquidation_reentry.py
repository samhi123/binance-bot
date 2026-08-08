# -*- coding: utf-8 -*-
"""
驗證 backtest_engine.py 新增的 enable_liquidation_reentry（爆倉後歸隊補進場：空手時
若上一筆交易明確是被爆倉出場的、且收盤價已經站回爆倉出場價之上、且長期均線本身也
確認轉為上升趨勢，就補進場）：

1. 預設關閉時，跟舊版行為完全一致的回歸測試
2. 用合成資料驗證核心行為：
   a. 交易被爆倉出場後，之後某一根收盤價站回爆倉價之上＋長期均線轉為上升，正確補進場
   b. 跟 enable_stoploss_reentry 互相獨立：交易被「固定停損」出場時，不會觸發這條
      爆倉專用的規則（即使收盤價站回、長期均線也上升）
   c. 反過來：交易被「爆倉」出場時，也不會觸發stoploss_reentry那條規則
   d. 沒有同時開啟enable_partial_capital_entry時，爆倉後帳戶本金歸零，這條規則觸發
      的補進場只會是reference_only（沒有真的資金），驗證這個提醒是真的
   e. 搭配enable_partial_capital_entry開啟時，爆倉後帳戶還有閒置資金，補進場是真實
      交易（不是reference_only）
3. 參數驗證：liquidation_reentry_ma_lookback_bars < 1 要拋出ValueError
"""
import numpy as np
import pandas as pd

from backtest_engine import run_backtest
from strategy_engine import Signal, Strategy

COMMON_KWARGS = dict(
    initial_capital=200000.0,
    leverage=5.0,
    lookback_bars=200,
    long_ma_period=50,
    apply_fee=False,
    simulate_liquidation=True,
)


class ScriptedStrategy(Strategy):
    """依索引直接指定每一根K棒要回傳的訊號，方便精準控制測試情境，不用真的算指標。"""

    name = "scripted"

    def __init__(self, signal_map: dict):
        self.signal_map = signal_map

    def generate_signal(self, window: pd.DataFrame) -> Signal:
        idx = len(window) - 1
        sig = self.signal_map.get(idx, "HOLD")
        return Signal(signal_type=sig, strategy_name=self.name, confidence=0.9, reason="test", indicators={})


def make_df(opens, highs, lows, closes):
    n = len(closes)
    dates = pd.date_range("2022-01-01", periods=n, freq="D")
    return pd.DataFrame(
        {
            "open": np.array(opens, dtype=float),
            "high": np.array(highs, dtype=float),
            "low": np.array(lows, dtype=float),
            "close": np.array(closes, dtype=float),
            "volume": np.full(n, 1000.0),
        },
        index=dates,
    )


# ---------------------------------------------------------------
# 1. 回歸測試（用真實資料）
# ---------------------------------------------------------------
daily = pd.read_csv("btc_daily_2017_2026.csv", index_col=0, parse_dates=True)
from strategy_engine import MovingAverageCrossStrategy

strategy = MovingAverageCrossStrategy(fast_window=5, slow_window=20)
real_kwargs = dict(
    initial_capital=10000.0,
    leverage=3.0,
    lookback_bars=100,
    require_close_above_ma5_ma20_to_enter=True,
    require_close_above_long_ma_to_enter=True,
    long_ma_period=50,
    exit_on_close_below_ma5_ma20=True,
)
result_off_explicit = run_backtest(daily, strategy, **real_kwargs, enable_liquidation_reentry=False)
result_off_default = run_backtest(daily, strategy, **real_kwargs)
assert len(result_off_explicit.trades) == len(result_off_default.trades)
for t1, t2 in zip(result_off_explicit.trades, result_off_default.trades):
    assert t1.entry_time == t2.entry_time
    assert abs(t1.entry_price - t2.entry_price) < 1e-6
    assert t1.entry_reason == t2.entry_reason
print(f"[OK] 1. 關閉時行為完全一致，共{len(result_off_default.trades)}筆交易")
assert all("爆倉後歸隊" not in t.entry_reason for t in result_off_default.trades)
print("[OK] 1b. 關閉時，新的entry_reason不會出現")

# ---------------------------------------------------------------
# 2. 合成資料：交易1在index5進場、index6因大跌爆倉；之後回升到長期均線之上，
# 交易2應該在符合條件那一根補進場
# ---------------------------------------------------------------
n = 60
opens = [100.0] * n
highs = [100.0] * n
lows = [100.0] * n
closes = [100.0] * n

# 前面拉低（讓長期均線基期較低，之後比較容易確認「轉為上升」）
for i in range(0, 5):
    opens[i] = highs[i] = lows[i] = closes[i] = 60.0

# index5：BUY，價格100（先墊高一小段當進場價）
opens[5], highs[5], lows[5], closes[5] = 100.0, 100.0, 100.0, 100.0

# index6：這根最低價相對進場價(100)跌30%，leverage=5時爆倉門檻是1/5=20%跌幅，
# 30%>20%一定會觸發爆倉，爆倉價＝100*(1-0.2)=80
opens[6], highs[6], lows[6], closes[6] = 100.0, 100.0, 70.0, 75.0

# index7~19：緩步盤整／回升，讓長期均線逐漸跟上
for i in range(7, 20):
    v = 75.0 + (i - 6) * 1.0
    opens[i] = highs[i] = lows[i] = closes[i] = v

df = make_df(opens, highs, lows, closes)
scripted = ScriptedStrategy({5: "BUY"})

result_a = run_backtest(df, scripted, **COMMON_KWARGS, enable_liquidation_reentry=True,
                         liquidation_reentry_ma_lookback_bars=5, liquidation_reentry_ma_min_rise_pct=1.0)
liq_trades = [t for t in result_a.trades if t.exit_reason == "爆倉"]
reentry_trades = [t for t in result_a.trades if "爆倉後歸隊" in t.entry_reason]
assert len(liq_trades) == 1, f"應該恰好1筆爆倉，實際{len(liq_trades)}筆"
assert len(reentry_trades) == 1, f"應該恰好1筆爆倉後歸隊補進場，實際{len(reentry_trades)}筆: {[(t.entry_time.date(), t.entry_reason) for t in result_a.trades]}"
reentry = reentry_trades[0]
assert reentry.entry_price > liq_trades[0].exit_price, "補進場價應該高於當初爆倉的出場價（收盤價已站回之上才會補進場）"
print(
    f"[OK] 2a. 交易在{liq_trades[0].exit_time.date()}爆倉（出場價{liq_trades[0].exit_price:.2f}），"
    f"之後在{reentry.entry_time.date()}正確補進場（進場價{reentry.entry_price:.2f}）"
)

# ---------------------------------------------------------------
# 2b/2c：跟enable_stoploss_reentry互相獨立，各自只認自己的出場原因
# ---------------------------------------------------------------
# 用固定停損（不是爆倉）出場的情境：leverage降低、開啟固定停損且門檻夠小，
# 讓同一段大跌觸發的是「固定停損」而不是「爆倉」
result_b = run_backtest(
    df, scripted,
    initial_capital=200000.0, leverage=5.0, lookback_bars=200, long_ma_period=50,
    apply_fee=False, simulate_liquidation=True,
    exit_on_fixed_stop_loss_pct=True, stop_loss_pct=10.0,  # 換算跌幅=10%/5=2%，比爆倉的20%小很多，一定先觸發停損
    enable_liquidation_reentry=True,
    liquidation_reentry_ma_lookback_bars=5, liquidation_reentry_ma_min_rise_pct=1.0,
)
sl_trades = [t for t in result_b.trades if t.exit_reason == "固定停損提早出場"]
assert len(sl_trades) == 1, f"應該恰好1筆固定停損出場，實際{len(sl_trades)}筆: {[(t.exit_time.date(), t.exit_reason) for t in result_b.trades]}"
reentry_after_sl = [t for t in result_b.trades if "爆倉後歸隊" in t.entry_reason]
assert len(reentry_after_sl) == 0, (
    f"上一筆是被固定停損出場（不是爆倉），enable_liquidation_reentry不應該觸發，"
    f"實際{len(reentry_after_sl)}筆"
)
print("[OK] 2b. 上一筆是「固定停損」出場時，enable_liquidation_reentry（只認爆倉）正確不觸發")

result_c = run_backtest(
    df, scripted, **COMMON_KWARGS,
    enable_stoploss_reentry=True,
    stoploss_reentry_ma_lookback_bars=5, stoploss_reentry_ma_min_rise_pct=1.0,
)
reentry_stoploss_after_liq = [t for t in result_c.trades if "停損後歸隊" in t.entry_reason]
assert len(reentry_stoploss_after_liq) == 0, (
    f"上一筆是被爆倉出場（不是固定停損），enable_stoploss_reentry不應該觸發，"
    f"實際{len(reentry_stoploss_after_liq)}筆"
)
print("[OK] 2c. 上一筆是「爆倉」出場時，enable_stoploss_reentry（只認固定停損）正確不觸發")

# ---------------------------------------------------------------
# 2d/2e：沒開enable_partial_capital_entry時，爆倉後帳戶歸零，補進場只是reference_only；
# 搭配開啟後，補進場是真實交易
# ---------------------------------------------------------------
reentry_no_partial = reentry_trades[0]
assert reentry_no_partial.reference_only, (
    "沒有開啟enable_partial_capital_entry時，爆倉後帳戶本金應該已經歸零，"
    "補進場應該只是reference_only（沒有真的資金）"
)
print("[OK] 2d. 沒搭配enable_partial_capital_entry時，爆倉後帳戶歸零，補進場確實只是reference_only")

result_d = run_backtest(
    df, scripted, **COMMON_KWARGS,
    enable_liquidation_reentry=True,
    liquidation_reentry_ma_lookback_bars=5, liquidation_reentry_ma_min_rise_pct=1.0,
    enable_partial_capital_entry=True, entry_capital_pct=20.0,
)
reentry_with_partial = [t for t in result_d.trades if "爆倉後歸隊" in t.entry_reason]
assert len(reentry_with_partial) == 1
assert not reentry_with_partial[0].reference_only, (
    "搭配enable_partial_capital_entry開啟時，爆倉只影響投入的部分，帳戶還有閒置資金，"
    "補進場應該是真實交易，不是reference_only"
)
print("[OK] 2e. 搭配enable_partial_capital_entry開啟時，補進場正確是真實交易（不是reference_only）")

# ---------------------------------------------------------------
# 3. 參數驗證
# ---------------------------------------------------------------
try:
    run_backtest(
        daily, strategy, **real_kwargs,
        enable_liquidation_reentry=True,
        liquidation_reentry_ma_lookback_bars=0,
    )
    raise AssertionError("應該要拋出ValueError")
except ValueError as e:
    print(f"[OK] 3. liquidation_reentry_ma_lookback_bars=0 正確拋出ValueError: {e}")

print("\n全部驗證通過")
