# -*- coding: utf-8 -*-
"""
驗證新增的分批進場（enable_scaled_entry）／分批出場（enable_scaled_exit）：
1. 分批進場：三批依序在漲幅門檻觸發，加權平均進場價、批數、最終損益都正確
2. 分批出場：獲利擴大分三批了結，批數與最終損益正確
3. 分批進場只成交一批時被固定停損全部出場：只影響「已成交」的名目金額，不是規劃全額
4. 兩者都關閉時，行為與舊版單筆全額進出場完全一致（迴歸）
"""
import numpy as np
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
# 情境A：分批進場（三批都成交），不開分批出場、不開任何其他出場規則，
# 讓部位一路持有到資料結束強制平倉
# ---------------------------------------------------------------
# 進場價100 -> 漲到111(11%，>rise2預設10%)加碼第二批 -> 漲到121(21%，>rise3預設20%)加碼
# 第三批 -> 最後收在125強制平倉
closes_a = [100.0] * 3 + [111.0] * 3 + [121.0] * 3 + [125.0]
df_a = make_df(closes_a)
result_a = run_backtest(
    df_a, strategy, initial_capital=1000.0, leverage=1.0,
    apply_fee=False, simulate_liquidation=False,
    enable_scaled_entry=True,
)
assert len(result_a.trades) == 1, f"應該只有一筆交易，實際{len(result_a.trades)}筆"
trade_a = result_a.trades[0]
print("情境A：", trade_a.entry_price, trade_a.exit_price, trade_a.entry_tranche_count, trade_a.pnl_pct)

expected_avg_entry = (0.2 * 100.0 + 0.4 * 111.0 + 0.4 * 121.0) / 1.0
assert abs(trade_a.entry_price - expected_avg_entry) < 0.01, (
    f"加權平均進場價應該是{expected_avg_entry:.4f}，實際{trade_a.entry_price:.4f}"
)
assert trade_a.entry_tranche_count == 3, f"應該用滿3批進場，實際{trade_a.entry_tranche_count}"
expected_pnl = 1000.0 * (125.0 - expected_avg_entry) / expected_avg_entry
assert abs(trade_a.pnl - expected_pnl) < 0.5, (
    f"最終損益應接近{expected_pnl:.2f}，實際{trade_a.pnl:.2f}"
)
print("[OK] 情境A：分批進場三批成交，加權平均進場價與最終損益正確")

# ---------------------------------------------------------------
# 情境B：分批出場（三批都獲利了結），不開分批進場（單筆全額進場）
# ---------------------------------------------------------------
# 進場價100 -> 漲到116(16%，>rise1預設15%)了結第一批 -> 漲到131(31%，>rise2預設30%)
# 了結第二批 -> 漲到151(51%，>rise3預設50%)了結剩下全部。用BuyOnceHoldForever這種
# 「空手就無條件BUY」的測試策略，一旦分批出場在151那根把部位完全平倉，資料如果還有
# 後續的K棒，下一根就會立刻被同一顆策略重新買回去（這是策略本身的行為，不是分批出場
# 的bug）——所以151只放最後一根，平倉後資料正好結束，不會有多餘的重新進場
closes_b = [100.0] * 3 + [116.0] * 3 + [131.0] * 3 + [151.0]
df_b = make_df(closes_b)
result_b = run_backtest(
    df_b, strategy, initial_capital=1000.0, leverage=1.0,
    apply_fee=False, simulate_liquidation=False,
    enable_scaled_exit=True,
)
assert len(result_b.trades) == 1, f"應該只有一筆交易，實際{len(result_b.trades)}筆"
trade_b = result_b.trades[0]
print("情境B：", trade_b.entry_price, trade_b.exit_price, trade_b.exit_tranche_count, trade_b.pnl_pct)

# 手動算三批各自實現的損益（總名目金額=1000*1=1000，各批20%/40%/40%）
total_notional = 1000.0
pnl_tier1 = total_notional * 0.20 * (116.0 - 100.0) / 100.0
pnl_tier2 = total_notional * 0.40 * (131.0 - 100.0) / 100.0
pnl_tier3 = total_notional * 0.40 * (151.0 - 100.0) / 100.0
expected_pnl_b = pnl_tier1 + pnl_tier2 + pnl_tier3
assert trade_b.exit_tranche_count == 3, f"應該分3批出場，實際{trade_b.exit_tranche_count}"
assert trade_b.exit_reason == "分批獲利了結（全部出場）", f"實際exit_reason={trade_b.exit_reason}"
assert abs(trade_b.pnl - expected_pnl_b) < 0.5, (
    f"最終損益應接近{expected_pnl_b:.2f}，實際{trade_b.pnl:.2f}"
)
print("[OK] 情境B：分批出場三批獲利了結，批數與最終損益正確")

# ---------------------------------------------------------------
# 情境C：分批進場只成交第一批（價格還沒漲到第二批門檻），接著價格崩跌觸發固定停損
# ---------------------------------------------------------------
# 進場價100（只成交第一批20%）-> 之後價格直接腰斬到50（遠低於任何加碼門檻，也遠低於
# 停損價），驗證停損只針對「已成交的20%名目金額」計算損益，不是針對規劃的100%。
# 50只放最後一根：觸發停損平倉後資料正好結束，避免BuyOnceHoldForever在同一價位
# 又被重新買回去（那是測試策略本身的行為，不是分批進場/停損的bug）
closes_c = [100.0] * 5 + [50.0]
df_c = make_df(closes_c)
result_c = run_backtest(
    df_c, strategy, initial_capital=1000.0, leverage=1.0,
    apply_fee=False, simulate_liquidation=False,
    enable_scaled_entry=True,
    exit_on_fixed_stop_loss_pct=True,
    stop_loss_pct=10.0,  # 價格跌幅門檻 = 10%/1倍槓桿 = 10%，價格跌到90就會觸發
)
assert len(result_c.trades) == 1, f"應該只有一筆交易，實際{len(result_c.trades)}筆"
trade_c = result_c.trades[0]
print("情境C：", trade_c.entry_price, trade_c.exit_price, trade_c.entry_tranche_count, trade_c.pnl)

assert trade_c.entry_tranche_count == 1, f"應該只成交第一批，實際{trade_c.entry_tranche_count}"
assert trade_c.entry_price == 100.0, f"只成交第一批時，均價應該就是第一批進場價100，實際{trade_c.entry_price}"
assert trade_c.exit_reason == "固定停損提早出場"
# 只有20%的名目金額(=200)受影響。這根K棒開盤價本身就已經跳空到50（收盤=開盤=50，
# make_df的合成資料open=close），比理論停損價90還差，引擎會用「開盤價/停損價取較差
# 者」成交（模擬跳空時只能用更差的價位成交），所以實際成交價是50、不是90，
# 跌幅50% -> 虧損=200*0.50=100
expected_loss_c = -(total_notional * 0.20 * 0.50)
assert abs(trade_c.pnl - expected_loss_c) < 0.5, (
    f"只有第一批20%名目金額觸發停損，虧損應接近{expected_loss_c:.2f}，實際{trade_c.pnl:.2f}"
)
print("[OK] 情境C：分批進場只成交一批時，固定停損只影響已成交部位，不是規劃全額")

# ---------------------------------------------------------------
# 情境D（迴歸）：兩個開關都關閉時，行為應該跟舊版單筆全額進出場完全一致
# ---------------------------------------------------------------
closes_d = [100.0] * 5 + [130.0] * 5
df_d = make_df(closes_d)
result_d = run_backtest(
    df_d, strategy, initial_capital=1000.0, leverage=1.0,
    apply_fee=False, simulate_liquidation=False,
)
assert len(result_d.trades) == 1
trade_d = result_d.trades[0]
assert trade_d.entry_tranche_count == 1
assert trade_d.entry_price == 100.0
expected_pnl_d = 1000.0 * (130.0 - 100.0) / 100.0
assert abs(trade_d.pnl - expected_pnl_d) < 0.01, (
    f"關閉分批功能時應該完全等同單筆全額進出場，預期損益{expected_pnl_d:.2f}，實際{trade_d.pnl:.2f}"
)
print("[OK] 情境D：兩個分批開關都關閉時，行為與舊版單筆全額進出場完全一致")

print("\n全部驗證通過")
