# -*- coding: utf-8 -*-
"""
驗證 trading_engine.TradingEngine 新增的合約(Futures)支援
（market_type / leverage_provider / margin_type）：

1. dry_run模式：不會呼叫adapter.set_margin_type()/set_leverage()（沒有真的
   要下單，不需要先設定交易所端槓桿），trade_log/signal_log正確記錄
   market_type="FUTURES"
2. 非dry_run模式：開新倉(BUY)前會先呼叫set_margin_type()跟set_leverage()，
   且用的槓桿倍數來自leverage_provider()目前的回傳值；平倉(SELL)不會呼叫
   這兩個方法（幣安規定對已有部位設定槓桿不會改變其現有槓桿，沒有意義）
3. leverage_provider每次run_once()都重新呼叫（不是只在建構時讀一次），
   模擬使用者透過「合約實盤設定」頁面即時調整槓桿的情境
4. 風控層下單數量正確套用leverage_provider回傳的槓桿倍數
5. **關鍵隔離測試**：SPOT引擎跟FUTURES引擎共用同一個TradeLogDB、同一個
   symbol字串（都是"BTCUSDT"）時，彼此的持倉判斷完全不會互相干擾——這是
   使用者明確要求的「現貨、合約各自獨立跑」，也是這次新增market_type欄位
   最核心的目的
"""
import tempfile
from pathlib import Path

import pandas as pd

from risk_manager import RiskManager, RiskConfig
from strategy_engine import Signal
from trade_log_db import TradeLogDB
from trading_engine import TradingEngine


class FakeFuturesAdapter:
    def __init__(self):
        self.margin_type_calls = []
        self.leverage_calls = []
        self.order_calls = []

    def get_balances(self):
        from exchange_adapter import Balance
        return [Balance(asset="USDT", free=10000.0, locked=0.0)]

    def set_margin_type(self, symbol, margin_type):
        self.margin_type_calls.append((symbol, margin_type))

    def set_leverage(self, symbol, leverage):
        self.leverage_calls.append((symbol, leverage))

    def place_market_order(self, symbol, side, quantity):
        from exchange_adapter import OrderResult
        self.order_calls.append((symbol, side, quantity))
        return OrderResult(
            order_id="fake-order-1", symbol=symbol, side=side, order_type="MARKET",
            status="FILLED", price=100.0, quantity=quantity, quote_qty=quantity * 100.0,
            fee=0.0, fee_asset="", transact_time=0,
        )


class StubDataLayer:
    def __init__(self):
        self.next_df = None

    def get_historical_df(self, symbol, interval=None, limit=None):
        return self.next_df


class ScriptedStrategy:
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
        {"open": close, "high": close + 0.5, "low": close - 0.5, "close": close, "volume": 100.0},
        index=dates,
    )


BUY = Signal(signal_type="BUY", strategy_name="ma_cross", confidence=0.9, reason="MA5上穿MA20", indicators={})
HOLD = Signal(signal_type="HOLD", strategy_name="ma_cross", confidence=0.0, reason="無交叉", indicators={})
SELL = Signal(signal_type="SELL", strategy_name="ma_cross", confidence=0.9, reason="MA5下穿MA20", indicators={})

import types

FAKE_CFG_RULES_OFF = types.SimpleNamespace(ENABLE_LIVE_ENTRY_EXIT_RULES=False)

# ---------------------------------------------------------------
# 1. dry_run模式：不呼叫set_margin_type/set_leverage，market_type正確記錄
# ---------------------------------------------------------------
with tempfile.TemporaryDirectory() as tmpdir:
    db = TradeLogDB(db_path=Path(tmpdir) / "t1.db")
    adapter = FakeFuturesAdapter()
    data_layer = StubDataLayer()
    risk_manager = RiskManager(RiskConfig(max_position_pct=0.1, daily_loss_limit_pct=0.5, min_confidence=0.5))

    leverage_calls_log = []

    def leverage_provider():
        leverage_calls_log.append(1)
        return 5.0

    engine = TradingEngine(
        adapter=adapter, data_layer=data_layer, strategy=ScriptedStrategy([BUY]),
        risk_manager=risk_manager, db=db, symbol="BTCUSDT", quote_asset="USDT",
        dry_run=True, live_rules_cfg=FAKE_CFG_RULES_OFF,
        market_type="FUTURES", leverage_provider=leverage_provider, margin_type="ISOLATED",
    )
    data_layer.next_df = make_df([100.0] * 30)
    engine.run_once(interval="1d", limit=30)

    assert adapter.margin_type_calls == [], "dry_run模式不應該呼叫set_margin_type"
    assert adapter.leverage_calls == [], "dry_run模式不應該呼叫set_leverage"
    assert len(leverage_calls_log) == 1, "leverage_provider應該被呼叫一次（風控算數量用）"

    trades = db.get_trades(symbol="BTCUSDT", market_type="FUTURES")
    assert len(trades) == 1
    assert trades[0]["market_type"] == "FUTURES"
    # 保證金=10000*0.1=1000，名目=1000*5倍槓桿=5000，數量=5000/100=50.0
    assert abs(trades[0]["quantity"] - 50.0) < 1e-6, f"預期用5倍槓桿算出50.0，實際{trades[0]['quantity']}"
    print("[OK] 1. dry_run模式：不呼叫交易所設定方法，trade_log正確記錄market_type=FUTURES，數量正確套用槓桿")

# ---------------------------------------------------------------
# 2/3. 非dry_run模式：開新倉前呼叫set_margin_type/set_leverage，槓桿即時讀取
# ---------------------------------------------------------------
with tempfile.TemporaryDirectory() as tmpdir:
    db = TradeLogDB(db_path=Path(tmpdir) / "t2.db")
    adapter = FakeFuturesAdapter()
    data_layer = StubDataLayer()
    risk_manager = RiskManager(RiskConfig(max_position_pct=0.1, daily_loss_limit_pct=0.5, min_confidence=0.5))

    current_leverage = [3.0]  # 用list模擬「可變」的外部設定值，讓leverage_provider每次讀到最新值

    engine = TradingEngine(
        adapter=adapter, data_layer=data_layer, strategy=ScriptedStrategy([BUY, SELL, BUY]),
        risk_manager=risk_manager, db=db, symbol="BTCUSDT", quote_asset="USDT",
        dry_run=False, live_rules_cfg=FAKE_CFG_RULES_OFF,
        market_type="FUTURES", leverage_provider=lambda: current_leverage[0], margin_type="ISOLATED",
    )

    # 第一次：BUY開新倉，應該呼叫set_margin_type/set_leverage(3)
    data_layer.next_df = make_df([100.0] * 30)
    engine.run_once(interval="1d", limit=30)
    assert adapter.margin_type_calls == [("BTCUSDT", "ISOLATED")], adapter.margin_type_calls
    assert adapter.leverage_calls == [("BTCUSDT", 3)], adapter.leverage_calls
    print("[OK] 2. 非dry_run開新倉前，正確呼叫set_margin_type('ISOLATED')跟set_leverage(3)")

    # 使用者這時候透過「合約實盤設定」頁面把槓桿改成10倍
    current_leverage[0] = 10.0

    # 第二次：SELL平倉，不應該再呼叫set_margin_type/set_leverage
    data_layer.next_df = make_df([100.0] * 30)
    engine.run_once(interval="1d", limit=30)
    assert adapter.margin_type_calls == [("BTCUSDT", "ISOLATED")], "平倉不應該再呼叫set_margin_type"
    assert adapter.leverage_calls == [("BTCUSDT", 3)], "平倉不應該再呼叫set_leverage"
    print("[OK] 3a. 平倉(SELL)不會呼叫set_margin_type/set_leverage")

    # 第三次：再次BUY開新倉，這次應該用剛剛改成的10倍槓桿
    data_layer.next_df = make_df([100.0] * 30)
    engine.run_once(interval="1d", limit=30)
    assert adapter.leverage_calls == [("BTCUSDT", 3), ("BTCUSDT", 10)], adapter.leverage_calls
    trades = db.get_trades(symbol="BTCUSDT", market_type="FUTURES")
    last_buy = [t for t in trades if t["side"] == "BUY"][-1]
    # 保證金=10000*0.1=1000，名目=1000*10=10000，數量=10000/100=100.0
    assert abs(last_buy["quantity"] - 100.0) < 1e-6, f"預期用10倍槓桿算出100.0，實際{last_buy['quantity']}"
    print("[OK] 3b. leverage_provider即時讀取新值，下一次開新倉正確用新的10倍槓桿（不用重啟）")

# ---------------------------------------------------------------
# 5. 關鍵隔離測試：SPOT引擎跟FUTURES引擎共用同一個db、同一個symbol，互不干擾
# ---------------------------------------------------------------
with tempfile.TemporaryDirectory() as tmpdir:
    db = TradeLogDB(db_path=Path(tmpdir) / "t3.db")

    spot_adapter = FakeFuturesAdapter()  # 這裡只是借用同一個假adapter類別，SPOT模式不會呼叫合約專屬方法
    futures_adapter = FakeFuturesAdapter()
    spot_data_layer = StubDataLayer()
    futures_data_layer = StubDataLayer()

    spot_risk = RiskManager(RiskConfig(max_position_pct=0.1, daily_loss_limit_pct=0.5, min_confidence=0.5))
    futures_risk = RiskManager(RiskConfig(max_position_pct=0.1, daily_loss_limit_pct=0.5, min_confidence=0.5))

    spot_engine = TradingEngine(
        adapter=spot_adapter, data_layer=spot_data_layer, strategy=ScriptedStrategy([BUY]),
        risk_manager=spot_risk, db=db, symbol="BTCUSDT", quote_asset="USDT",
        dry_run=True, live_rules_cfg=FAKE_CFG_RULES_OFF, market_type="SPOT",
    )
    futures_engine = TradingEngine(
        adapter=futures_adapter, data_layer=futures_data_layer, strategy=ScriptedStrategy([BUY]),
        risk_manager=futures_risk, db=db, symbol="BTCUSDT", quote_asset="USDT",
        dry_run=True, live_rules_cfg=FAKE_CFG_RULES_OFF, market_type="FUTURES",
        leverage_provider=lambda: 2.0,
    )

    # 先讓SPOT引擎進場（BTCUSDT現貨買進）
    spot_data_layer.next_df = make_df([100.0] * 30)
    spot_engine.run_once(interval="1d", limit=30)

    spot_trades = db.get_trades(symbol="BTCUSDT", market_type="SPOT")
    futures_trades_before = db.get_trades(symbol="BTCUSDT", market_type="FUTURES")
    assert len(spot_trades) == 1, "SPOT引擎應該成交1筆"
    assert len(futures_trades_before) == 0, (
        "FUTURES引擎還沒執行過，即使SPOT那邊已經有同symbol的持倉紀錄，"
        "也不應該看到任何FUTURES交易"
    )
    print("[OK] 5a. SPOT引擎進場後，FUTURES那邊（同一個db、同一個symbol）完全看不到這筆交易")

    # FUTURES引擎現在執行：即使SPOT已經是「持倉中」，FUTURES應該仍判斷「空手」，
    # 正確再發出一次BUY開新倉，不會被SPOT那邊的持倉紀錄誤判成「已經持倉、不重複進場」
    futures_data_layer.next_df = make_df([100.0] * 30)
    futures_engine.run_once(interval="1d", limit=30)

    futures_trades_after = db.get_trades(symbol="BTCUSDT", market_type="FUTURES")
    assert len(futures_trades_after) == 1, (
        f"FUTURES引擎應該能正常獨立進場（不受SPOT那邊同symbol持倉影響），"
        f"實際{len(futures_trades_after)}筆"
    )
    assert futures_trades_after[0]["market_type"] == "FUTURES"
    print("[OK] 5b. FUTURES引擎不受SPOT持倉狀態影響，正確獨立判斷空手並進場")

    # 交叉驗證：全部（不篩market_type）應該看到2筆，市場分類跟預期一致
    all_trades = db.get_trades(symbol="BTCUSDT")
    assert len(all_trades) == 2
    assert sorted(t["market_type"] for t in all_trades) == ["FUTURES", "SPOT"]
    print("[OK] 5c. 不篩market_type時可以看到兩個市場各自的1筆交易，總共2筆，分類正確")

print("\n全部驗證通過")
