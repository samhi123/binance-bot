# -*- coding: utf-8 -*-
"""
驗證 BacktestTrade 新增的 max_drawdown_pct / max_drawdown_time：
用一段「進場後先深跌、之後又漲回並小賺出場」的合成K線，確認：
1. 記錄到的最大回撤百分比＝價格跌幅 × 槓桿倍數（在100%以內）
2. 回撤時間對應到真正跌最深的那一根
3. 即使最後是獲利出場，回撤數字不會被後續價格回升蓋掉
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


n = 60
dates = pd.date_range("2024-01-01", periods=n, freq="1D", tz="UTC")
close = np.full(n, 100.0)
# 第0根進場價100；第20根跌到最低80（跌幅20%）；之後回升，最後收在110（小賺出場）
dip_idx = 20
close[1:dip_idx + 1] = np.linspace(100, 80, dip_idx)
close[dip_idx:] = np.linspace(80, 110, n - dip_idx)

low = close - 2.0  # 每根的最低價都比收盤再低一點，確保dip那一根的low真的是全期間最低
low[dip_idx] = 78.0  # 明確讓第20根的最低價是全域最低（78），比其他根都更低

df = pd.DataFrame(
    {
        "open": close,
        "high": close + 2.0,
        "low": low,
        "close": close,
        "volume": 100.0,
    },
    index=dates,
)

strategy = BuyOnceHoldForever()
leverage = 2.0
result = run_backtest(
    df, strategy, initial_capital=1000.0, leverage=leverage,
    apply_fee=False, simulate_liquidation=False,
)

assert len(result.trades) == 1, f"應該只有一筆(進場後一路持有到資料結束)，實際{len(result.trades)}筆"
trade = result.trades[0]
print("entry_price:", trade.entry_price, "exit_price:", trade.exit_price, "pnl_pct:", trade.pnl_pct)
print("max_drawdown_pct:", trade.max_drawdown_pct, "max_drawdown_time:", trade.max_drawdown_time)

entry_price = trade.entry_price
worst_low = low.min()
expected_price_dd_pct = (entry_price - worst_low) / entry_price * 100.0
expected_leveraged_dd_pct = min(100.0, expected_price_dd_pct * leverage)

assert abs(trade.max_drawdown_pct - expected_leveraged_dd_pct) < 0.5, (
    f"最大回撤百分比應接近 {expected_leveraged_dd_pct:.2f}%，實際 {trade.max_drawdown_pct:.2f}%"
)
assert trade.max_drawdown_time == dates[dip_idx], (
    f"最大回撤時間應該是跌最深那一根 {dates[dip_idx]}，實際 {trade.max_drawdown_time}"
)
assert trade.pnl_pct > 0, "這筆交易最後應該是獲利出場（收在110，高於進場價附近）"
print("[OK] 即使最後獲利出場，仍正確記錄了持倉中途的最深回撤與發生時間")

print("\n全部驗證通過")
