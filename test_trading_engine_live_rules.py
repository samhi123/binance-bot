# -*- coding: utf-8 -*-
"""
整合測試：驗證 trading_engine.TradingEngine.run_once() 真的有把
live_signal_rules 的進場濾網/出場規則接進完整流程，而且 dry_run 模式下
（目前系統實際運作模式）risk_manager 不會因為「記憶體持倉追蹤沒同步」
誤擋掉本來該觸發的固定停損SELL（這是這次順便修的bug，見risk_manager.
sync_position()的說明）。

情境：
1. 第一次執行：策略發出BUY，沒有進場濾網擋著，應該成交一筆OPEN
2. 第二次執行：已經持有部位（entry_price=第一筆的成交價），這次的K線資料讓
   收盤價跌破停損門檻，策略本身回傳HOLD，期待 live_signal_rules 覆寫成SELL，
   而且風控層真的放行（不會被「沒有多單可平倉」擋下），成交一筆CLOSE
3. 第三次執行：確認平倉後trade_log顯示空手，若策略又發BUY，應該可以重新進場
   （驗證平倉後不會卡死）
"""
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from risk_manager import RiskManager, RiskConfig
from strategy_engine import Signal
from trade_log_db import TradeLogDB
from trading_engine import TradingEngine


class StubAdapter:
    def get_balances(self):
        from exchange_adapter import Balance
        return [Balance(asset="USDT", free=10000.0, locked=0.0)]

    def place_market_order(self, symbol, side, quantity):
        raise AssertionError("dry_run模式不應該呼叫真實下單API")


class StubDataLayer:
    def __init__(self):
        self.next_df = None

    def get_historical_df(self, symbol, interval=None, limit=None):
        return self.next_df


class ScriptedStrategy:
    """依序回傳測試預先安排好的訊號，不管K線內容是什麼。"""

    name = "ma_cross"

    def __init__(self, signals):
        self._signals = list(signals)
        self._i = 0

    def generate_signal(self, df):
        sig = self._signals[min(self._i, len(self._signals) - 1)]
        self._i += 1
        return sig


def make_df(closes, start="2024-01-01"):
    n = len(closes)
    dates = pd.date_range(start, periods=n, freq="1D", tz="UTC")
    close = pd.Series(closes, index=dates)
    return pd.DataFrame(
        {
            "open": close,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": 100.0,
        },
        index=dates,
    )


HOLD = Signal(signal_type="HOLD", strategy_name="ma_cross", confidence=0.0, reason="無交叉", indicators={})
BUY = Signal(signal_type="BUY", strategy_name="ma_cross", confidence=0.9, reason="MA5上穿MA20", indicators={})

with tempfile.TemporaryDirectory() as tmpdir:
    db_path = Path(tmpdir) / "test_trading.db"
    db = TradeLogDB(db_path=db_path)

    adapter = StubAdapter()
    data_layer = StubDataLayer()
    risk_manager = RiskManager(RiskConfig(max_position_pct=0.1, daily_loss_limit_pct=0.5, min_confidence=0.5))

    # 假cfg：只開固定停損規則，其餘濾網/規則關閉，避免其他規則干擾這個測試的判斷
    import types
    fake_cfg = types.SimpleNamespace(
        ENABLE_LIVE_ENTRY_EXIT_RULES=True,
        LIVE_REQUIRE_CLOSE_ABOVE_MA5_MA20=False,
        LIVE_REQUIRE_CLOSE_ABOVE_LONG_MA=False,
        LIVE_LONG_MA_PERIOD=10,
        LIVE_ENTER_ON_MA5_RED_TO_MAROON_KD=False,
        LIVE_ENTER_SQUEEZE_RED_TO_MAROON_MAX_VAL=-10000.0,
        LIVE_EXIT_ON_FIXED_STOP_LOSS=True,
        LIVE_STOP_LOSS_PCT=20.0,
        LIVE_EXIT_ON_SQUEEZE_LIME_TO_GREEN=False,
        LIVE_SQUEEZE_LIME_TO_GREEN_MIN_VAL=15000.0,
        LIVE_EXIT_ON_CLOSE_BELOW_MA5_MA20=False,
        SQZ_BB_LENGTH=20,
        SQZ_BB_MULT=2.0,
        SQZ_KC_LENGTH=20,
        SQZ_KC_MULT=1.5,
        SQZ_USE_TRUE_RANGE=True,
        KD_N=9,
        KD_M1=3,
        KD_M2=3,
    )

    strategy = ScriptedStrategy([BUY, HOLD, BUY])
    engine = TradingEngine(
        adapter=adapter,
        data_layer=data_layer,
        strategy=strategy,
        risk_manager=risk_manager,
        db=db,
        symbol="BTCUSDT",
        quote_asset="USDT",
        dry_run=True,
        live_rules_cfg=fake_cfg,
    )

    # ---------------- 第一次執行：進場 ----------------
    data_layer.next_df = make_df([100.0] * 30)
    engine.run_once(interval="1d", limit=30)

    trades = db.get_trades(symbol="BTCUSDT")
    assert len(trades) == 1, f"應該成交1筆進場交易，實際{len(trades)}筆"
    assert trades[0]["side"] == "BUY"
    entry_fill_price = trades[0]["price"]
    assert entry_fill_price == 100.0, f"進場價應該是100，實際{entry_fill_price}"
    print("[OK] 1. 第一次執行成功進場，trade_log記錄一筆BUY")

    # ---------------- 第二次執行：價格跌破停損門檻，應該觸發強制SELL ----------------
    # 停損門檻20%，收盤價跌到75（跌幅25%）應該觸發
    data_layer.next_df = make_df([100.0] * 25 + [75.0] * 5)
    engine.run_once(interval="1d", limit=30)

    trades = db.get_trades(symbol="BTCUSDT")
    assert len(trades) == 2, f"應該多一筆停損平倉交易，實際共{len(trades)}筆"
    assert trades[1]["side"] == "SELL", f"第二筆應該是SELL（停損），實際{trades[1]['side']}"
    assert "固定停損" in (trades[1]["signal_reason"] or ""), (
        f"平倉理由應該提到固定停損，實際：{trades[1]['signal_reason']}"
    )
    print("[OK] 2. 價格跌破停損門檻後，risk_manager正確放行SELL（沒有被『沒有多單可平倉』誤擋），trade_log記錄平倉")

    # signal_log也要能看到這筆是PASSED，不是BLOCKED（驗證risk_manager.sync_position()真的生效）
    signals = db.get_signals()
    sell_signals = [s for s in signals if s["signal_type"] == "SELL"]
    assert len(sell_signals) >= 1, "signal_log應該至少有一筆SELL訊號紀錄"
    assert sell_signals[-1]["risk_check_result"] == "PASSED", (
        f"停損SELL應該通過風控，實際{sell_signals[-1]['risk_check_result']}"
        f"（原因：{sell_signals[-1].get('block_reason')}）"
    )
    print("[OK] 2b. signal_log確認停損SELL訊號被風控PASSED放行，不是BLOCKED")

    # ---------------- 第三次執行：平倉後空手，策略再發BUY應該可以重新進場 ----------------
    data_layer.next_df = make_df([100.0] * 30)
    engine.run_once(interval="1d", limit=30)

    trades = db.get_trades(symbol="BTCUSDT")
    assert len(trades) == 3, f"平倉後應該可以重新進場，累計應該是3筆，實際{len(trades)}筆"
    assert trades[2]["side"] == "BUY"
    print("[OK] 3. 平倉後空手狀態正確，策略重新發出BUY可以再次進場，不會卡死")

print("\n全部驗證通過")
