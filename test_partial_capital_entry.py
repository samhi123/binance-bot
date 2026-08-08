# -*- coding: utf-8 -*-
"""
驗證 backtest_engine.py 新增的 enable_partial_capital_entry（分批入場：每次進場只
動用目前全部本金的 entry_capital_pct %，其餘閒置資金先不動用；平倉後不管正常出場、
停損、還是爆倉，都把「投入部分的結算結果」＋「閒置資金」加總回全部本金，下次訊號
再依比例重新投入）：

1. 預設關閉時，跟舊版行為完全一致（回歸測試）
2. 用合成資料驗證核心行為：
   a. 第一筆交易只投入全部本金的X%，其餘閒置
   b. 第一筆交易爆倉：只有投入的那一部分歸零，閒置資金保留，帳戶沒有變成0，
      trading能繼續（不會變成reference_only）
   c. 第二筆交易（爆倉後）：進場金額 = 爆倉後剩餘的閒置資金 × entry_capital_pct%，
      不是拿爆倉前的本金去算
   d. 第三筆交易正常獲利平倉：下一筆的「全部本金」＝閒置資金＋這筆結算金額（含獲利），
      驗證「資金重新平衡」正確
3. 參數驗證：entry_capital_pct 超出(0,100]範圍要拋出ValueError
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

result_off_explicit = run_backtest(daily, strategy, **COMMON_KWARGS, enable_partial_capital_entry=False)
result_off_default = run_backtest(daily, strategy, **COMMON_KWARGS)

assert len(result_off_explicit.trades) == len(result_off_default.trades)
for t1, t2 in zip(result_off_explicit.trades, result_off_default.trades):
    assert t1.entry_time == t2.entry_time
    assert abs(t1.entry_price - t2.entry_price) < 1e-6
    assert abs(t1.capital_before - t2.capital_before) < 1e-6
    assert abs(t1.capital_after - t2.capital_after) < 1e-6
    assert t1.entry_reason == t2.entry_reason
    # 關閉分批入場時，invested_capital（這筆交易實際投入的本金）應該跟capital_before
    # （全部本金）完全相等——全部本金就是實際投入的部分，沒有閒置資金
    assert abs(t1.invested_capital - t1.capital_before) < 1e-6
print(f"[OK] 1. 關閉時行為完全一致，共{len(result_off_default.trades)}筆交易；invested_capital跟capital_before相等")

# entry_capital_pct=100（明確開啟但比例設100）也應該跟關閉時完全一樣
result_pct100 = run_backtest(
    daily, strategy, **COMMON_KWARGS,
    enable_partial_capital_entry=True, entry_capital_pct=100.0,
)
assert len(result_pct100.trades) == len(result_off_default.trades)
for t1, t2 in zip(result_pct100.trades, result_off_default.trades):
    assert abs(t1.capital_before - t2.capital_before) < 1e-6
    assert abs(t1.capital_after - t2.capital_after) < 1e-6
print("[OK] 1b. entry_capital_pct=100時（開啟但比例100%）跟關閉時數字完全一致")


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
# 2. 合成資料：交易1在index5進場、index6爆倉；交易2在index10進場、index16正常獲利出場
# ---------------------------------------------------------------
n = 20
opens = [100.0] * n
highs = [100.0] * n
lows = [100.0] * n
closes = [100.0] * n

# index6：這根最低價相對交易1進場價(100)跌30%，leverage=5時爆倉門檻是1/5=20%跌幅，
# 30%>20%一定會觸發爆倉
opens[6], highs[6], lows[6], closes[6] = 100.0, 100.0, 70.0, 75.0

# index7~15：緩步回升到120，做為交易2的進場後續走勢
for j, i in enumerate(range(7, 16)):
    v = 100.0 + (j + 1) * 2.5  # 102.5, 105.0, ... 到index15=137.5
    opens[i] = v
    highs[i] = v
    lows[i] = v
    closes[i] = v

# index16：交易2在這裡以SELL訊號正常平倉，用當根收盤價137.5+一點漲幅
opens[16], highs[16], lows[16], closes[16] = 140.0, 140.0, 140.0, 140.0

df = make_df(opens, highs, lows, closes)
scripted = ScriptedStrategy({5: "BUY", 10: "BUY", 16: "SELL"})

result = run_backtest(
    df,
    scripted,
    initial_capital=200000.0,
    leverage=5.0,
    lookback_bars=200,
    apply_fee=False,
    simulate_liquidation=True,
    enable_partial_capital_entry=True,
    entry_capital_pct=20.0,
)

assert len(result.trades) == 2, f"應該恰好2筆交易，實際{len(result.trades)}筆: {[(t.entry_time.date(), t.exit_reason) for t in result.trades]}"
trade1, trade2 = result.trades

# 2a：交易1只投入全部本金的20%
assert abs(trade1.capital_before - 200000.0) < 1e-6, f"交易1進場前的全部本金應該是200000，實際{trade1.capital_before}"
print(f"[OK] 2a. 交易1進場前的全部本金＝{trade1.capital_before:.0f}（200000的20%＝40000才是實際投入部分，不影響capital_before/capital_after代表全部本金的定義）")

# 2a2：invested_capital欄位要正確反映「這筆交易實際投入的本金」，不是全部本金
assert abs(trade1.invested_capital - 40000.0) < 1e-6, (
    f"交易1的invested_capital應該是200000的20%＝40000，實際{trade1.invested_capital}"
)
print(f"[OK] 2a2. 交易1的invested_capital＝{trade1.invested_capital:.0f}（正確等於全部本金的20%，不是全部本金本身）")

# 2b：交易1爆倉，只有投入的20%歸零，剩下80%閒置資金保留，帳戶沒有變成0
assert trade1.exit_reason == "爆倉", f"交易1應該是爆倉出場，實際{trade1.exit_reason}"
expected_after_liq = 200000.0 * 0.8  # 閒置的80%保留下來，投入的20%歸零
assert abs(trade1.capital_after - expected_after_liq) < 1e-6, (
    f"交易1爆倉後，全部本金應該只剩下閒置的80%＝{expected_after_liq:.0f}，實際{trade1.capital_after:.0f}"
)
assert not trade1.reference_only, "交易1爆倉後帳戶還有閒置資金，不應該被標記成reference_only"
print(
    f"[OK] 2b. 交易1爆倉後，全部本金＝{trade1.capital_after:.0f}"
    f"（=200000×80%閒置，投入的20%歸零），不是變成0，trading可以繼續"
)

# 2c：交易2進場前的全部本金＝交易1結束後的160000，不是爆倉前的200000
assert abs(trade2.capital_before - expected_after_liq) < 1e-6, (
    f"交易2進場前的全部本金應該等於交易1爆倉後剩餘的{expected_after_liq:.0f}，實際{trade2.capital_before:.0f}"
)
assert not trade2.reference_only, "交易2應該是用真的閒置資金進場，不是reference_only"
print(f"[OK] 2c. 交易2進場前的全部本金＝{trade2.capital_before:.0f}，正確承接交易1爆倉後剩餘的閒置資金")

expected_invested_trade2 = trade2.capital_before * 0.2
assert abs(trade2.invested_capital - expected_invested_trade2) < 1e-6, (
    f"交易2的invested_capital應該是全部本金的20%＝{expected_invested_trade2:.0f}，實際{trade2.invested_capital:.0f}"
)
print(f"[OK] 2c2. 交易2的invested_capital＝{trade2.invested_capital:.0f}，正確等於這次全部本金的20%")

# 2d：交易2正常獲利平倉，驗證「資金重新平衡」：新的全部本金＝閒置資金＋這筆結算金額（含獲利）
assert trade2.exit_reason == "策略訊號出場", f"交易2應該是策略訊號正常出場，實際{trade2.exit_reason}"
assert trade2.pnl > 0, f"交易2應該是獲利平倉，實際pnl={trade2.pnl}"
sideline_before_trade2 = trade2.capital_before * 0.8  # 交易2進場時，80%閒置、20%投入
invested_before_trade2 = trade2.capital_before * 0.2
settled_trade2 = invested_before_trade2 + trade2.pnl  # 投入部分的結算結果（含獲利）
expected_after_trade2 = sideline_before_trade2 + settled_trade2
assert abs(trade2.capital_after - expected_after_trade2) < 1e-6, (
    f"交易2平倉後的全部本金應該＝閒置資金{sideline_before_trade2:.0f}＋投入部分結算"
    f"{settled_trade2:.0f}＝{expected_after_trade2:.0f}，實際{trade2.capital_after:.0f}"
)
print(
    f"[OK] 2d. 交易2獲利平倉後，全部本金＝{trade2.capital_after:.0f}"
    f"（=閒置資金{sideline_before_trade2:.0f}＋投入部分結算{settled_trade2:.0f}），資金重新平衡正確"
)

# pnl/pnl_pct應該是「投入部分」的損益，不是全部本金的損益（不應該被閒置資金稀釋）
expected_pnl_pct = (trade2.pnl / invested_before_trade2) * 100
assert abs(trade2.pnl_pct - expected_pnl_pct) < 1e-6, (
    f"交易2的pnl_pct應該用投入部分當基礎，預期{expected_pnl_pct:.2f}%，實際{trade2.pnl_pct:.2f}%"
)
print(f"[OK] 2e. 交易2的pnl_pct（{trade2.pnl_pct:.2f}%）正確用「投入部分」當基礎，沒有被閒置資金稀釋")

# ---------------------------------------------------------------
# 3. 參數驗證
# ---------------------------------------------------------------
for bad_pct in [0.0, -10.0, 150.0]:
    try:
        run_backtest(
            daily, strategy, **COMMON_KWARGS,
            enable_partial_capital_entry=True, entry_capital_pct=bad_pct,
        )
        raise AssertionError(f"entry_capital_pct={bad_pct} 應該要拋出ValueError")
    except ValueError as e:
        print(f"[OK] 3. entry_capital_pct={bad_pct} 正確拋出ValueError: {e}")

print("\n全部驗證通過")
