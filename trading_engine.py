"""
交易引擎 (Trading Engine / Orchestrator)

把各層串起來，完整跑一次：
拉資料 → 策略出訊號 → 套用進場濾網/出場規則 → 風控檢查 → (通過就)執行層下單 →
寫入 trade_log/signal_log

支援 dry_run 模式：dry_run=True 時只模擬下單（不會真的呼叫幣安下單 API），
方便還沒信任策略前先跑通整條流程、觀察 log 內容。

2026-08-02 新增：策略本身算出的原始訊號（base_signal），現在會先經過
live_signal_rules.determine_final_signal() 套用 bot_config.py 的 LIVE_* 進場
濾網／出場規則（見該模組docstring），才送進風控層。這一步需要先知道「目前是否
持有部位」，用 live_signal_rules.get_open_position() 查 trade_log 判斷（不是用
risk_manager 內部那個記憶體字典，因為 dry_run 模式下它不會被更新，見該函式的
說明），所以這裡改成先查詢部位狀態，再算最終訊號。
"""
import time
import uuid
from datetime import datetime, timezone
from typing import Callable, Optional

from exchange_adapter import BinanceAdapter
from data_layer import DataLayer
from strategy_engine import Strategy
from risk_manager import RiskManager
from trade_log_db import TradeLogDB, TradeRecord, SignalRecord, now_iso
from live_signal_rules import get_open_position, determine_final_signal


class TradingEngine:
    def __init__(
        self,
        adapter: BinanceAdapter,
        data_layer: DataLayer,
        strategy: Strategy,
        risk_manager: RiskManager,
        db: TradeLogDB,
        symbol: str,
        quote_asset: str = "USDT",
        dry_run: bool = True,
        live_rules_cfg=None,
        market_type: str = "SPOT",
        leverage_provider: Optional[Callable[[], float]] = None,
        margin_type: str = "ISOLATED",
    ):
        """
        market_type / leverage_provider / margin_type：2026-08-06新增，只有
        market_type="FUTURES"（合約）時才有意義，"SPOT"（現貨，預設值）時完全
        不影響行為，跟舊版一致。

        market_type: "SPOT" 或 "FUTURES"。除了影響下面leverage/margin_type
        這兩個參數要不要生效之外，也會原封不動存進每一筆 trade_log/signal_log
        紀錄的 market_type 欄位，並且查詢「目前是否持倉」時只查同一個
        market_type 的紀錄（見 _get_open_quantity()／live_signal_rules.
        get_open_position()）——現貨、合約即使交易同一個symbol字串（例如都是
        "BTCUSDT"），彼此的持倉狀態、排程、風控都要完全獨立，不能因為symbol
        相同就互相誤判「已經持倉」，這是使用者明確要求的「現貨、合約各自獨立
        跑」。

        leverage_provider: 一個不帶參數、回傳目前要用的槓桿倍數（float）的
        callable，每次 run_once() 執行時都會重新呼叫一次（不是建構時只讀一次），
        這樣才能讓槓桿透過 live_settings.py／合約設定頁面即時調整、不用重啟
        排程程式就在下一次排程觸發時生效。market_type="SPOT" 時這個參數不會
        被用到（風控層算數量固定用leverage=1.0）。

        margin_type: 合約保證金模式，固定"ISOLATED"（逐倉，見bot_config.
        FUTURES_MARGIN_TYPE的說明），開新倉前會呼叫adapter.set_margin_type()
        設定；market_type="SPOT"時不會用到。
        """
        self.adapter = adapter
        self.data_layer = data_layer
        self.strategy = strategy
        self.risk_manager = risk_manager
        self.db = db
        self.symbol = symbol
        self.quote_asset = quote_asset
        self.dry_run = dry_run
        self.market_type = market_type
        self.leverage_provider = leverage_provider
        self.margin_type = margin_type
        if live_rules_cfg is None:
            # 預設用真正的 bot_config.py；測試時可以傳進一個帶假 LIVE_* 屬性的
            # 物件進來，不用真的去改全域設定檔
            import bot_config as live_rules_cfg
        self.live_rules_cfg = live_rules_cfg

    def _get_quote_balance(self) -> float:
        for b in self.adapter.get_balances():
            if b.asset == self.quote_asset:
                return b.free
        return 0.0

    def _get_open_quantity(self) -> float:
        """查trade_log最後一筆紀錄，若目前持有部位回傳那筆的實際成交數量，
        空手則回傳0。專門用來把risk_manager的持倉追蹤跟trade_log這個權威
        資料源同步（見risk_manager.sync_position()跟live_signal_rules.
        get_open_position()的說明：dry_run模式下risk_manager原本的記憶體
        追蹤不會更新，必須改用trade_log查詢才準）。"""
        trades = self.db.get_trades(symbol=self.symbol, market_type=self.market_type)
        if not trades:
            return 0.0
        last = trades[-1]
        if last["side"] == "BUY":
            qty = last.get("quantity")
            return float(qty) if qty is not None else 0.0
        return 0.0

    def run_once(self, interval: str = "1h", limit: int = 100):
        """執行一次完整流程（抓資料→出訊號→套用進場濾網/出場規則→風控→下單→紀錄）"""
        t0 = time.time()

        df = self.data_layer.get_historical_df(self.symbol, interval=interval, limit=limit)
        if df.empty:
            print("[TradingEngine] 沒有取得任何K線資料，略過本次執行")
            return

        current_price = float(df["close"].iloc[-1])
        base_signal = self.strategy.generate_signal(df)

        in_position, entry_price = get_open_position(
            self.db, self.symbol, market_type=self.market_type
        )
        # 每次執行都先用 trade_log 這個權威資料源覆寫風控層的持倉追蹤，
        # 這樣不管是 dry_run 模式還是程式剛重啟，risk_manager 判斷「已持有多單
        # 不重複加倉」「沒有多單可平倉」時用的都是跟這裡的 in_position 一致的
        # 最新狀態，不會各自為政
        self.risk_manager.sync_position(self.symbol, self._get_open_quantity())
        signal = determine_final_signal(
            df, base_signal, in_position, entry_price, self.live_rules_cfg
        )
        if signal is not base_signal:
            print(
                f"[TradingEngine] 原始訊號={base_signal.signal_type}（{base_signal.reason}）"
                f" → 套用進場濾網/出場規則後最終訊號={signal.signal_type}（{signal.reason}）"
            )

        quote_balance = self._get_quote_balance()

        signal_id = f"sig-{uuid.uuid4().hex[:12]}"

        print(
            f"[TradingEngine] {self.symbol} 訊號={signal.signal_type} "
            f"原因={signal.reason} 信心度={signal.confidence}"
        )

        if signal.signal_type == "HOLD":
            self.db.insert_signal(
                SignalRecord(
                    signal_id=signal_id,
                    timestamp=now_iso(),
                    symbol=self.symbol,
                    strategy_name=signal.strategy_name,
                    signal_type=signal.signal_type,
                    risk_check_result="PASSED",  # HOLD 本來就不需要下單，不算被擋
                    confidence=signal.confidence,
                    indicators_snapshot=signal.indicators,
                    market_type=self.market_type,
                )
            )
            return

        # 合約(Futures)開新倉前，先取得目前要用的槓桿倍數（每次都重新呼叫
        # leverage_provider，讓透過live_settings.py／合約設定頁面調整的槓桿
        # 能在下一次run_once()就生效，不用重啟排程程式），現貨固定用1.0，
        # 風控層的數量計算公式在leverage=1.0時退化成跟舊版完全一樣
        leverage = 1.0
        if self.market_type == "FUTURES" and self.leverage_provider is not None:
            leverage = float(self.leverage_provider())

        risk_result = self.risk_manager.check_signal(
            signal=signal,
            symbol=self.symbol,
            current_price=current_price,
            account_balance_quote=quote_balance,
            leverage=leverage,
        )

        if not risk_result.passed:
            print(f"[TradingEngine] 風控擋下：{risk_result.reason}")
            self.db.insert_signal(
                SignalRecord(
                    signal_id=signal_id,
                    timestamp=now_iso(),
                    symbol=self.symbol,
                    strategy_name=signal.strategy_name,
                    signal_type=signal.signal_type,
                    risk_check_result="BLOCKED",
                    confidence=signal.confidence,
                    indicators_snapshot=signal.indicators,
                    block_reason=risk_result.reason,
                    market_type=self.market_type,
                )
            )
            return

        # 通過風控，準備下單
        trade_id = f"trade-{uuid.uuid4().hex[:12]}"
        latency_ms = (time.time() - t0) * 1000

        if self.dry_run:
            print(
                f"[TradingEngine][DRY-RUN] 模擬下單 {signal.signal_type} "
                f"{risk_result.quantity} {self.symbol} @ 約 {current_price}"
                + (f"（合約，槓桿{leverage}倍）" if self.market_type == "FUTURES" else "")
            )
            order_price = current_price
            order_qty = risk_result.quantity
            fee = 0.0
            fee_asset = self.quote_asset
            status = "DRY_RUN"
            balance_after = quote_balance
        else:
            if self.market_type == "FUTURES" and signal.signal_type == "BUY":
                # 只有「開新倉」（BUY，risk_manager已經保證不會在已持倉時重複
                # 放行BUY）才需要設定保證金模式/槓桿——幣安規定要在建立新倉位
                # 之前設定才會生效，對「已經有的部位」設定這兩個不會改變其槓桿，
                # 所以SELL（平倉）不需要也不應該呼叫這兩個方法
                self.adapter.set_margin_type(self.symbol, self.margin_type)
                self.adapter.set_leverage(self.symbol, int(leverage))
            order = self.adapter.place_market_order(
                symbol=self.symbol,
                side=signal.signal_type,
                quantity=risk_result.quantity,
            )
            order_price = order.price
            order_qty = order.quantity
            fee = order.fee
            fee_asset = order.fee_asset
            status = order.status
            balance_after = self._get_quote_balance()
            self.risk_manager.update_position(self.symbol, signal.signal_type, order_qty)

        self.db.insert_trade(
            TradeRecord(
                trade_id=trade_id,
                order_id=None if self.dry_run else order.order_id,
                timestamp=now_iso(),
                symbol=self.symbol,
                side=signal.signal_type,
                order_type="MARKET",
                price=order_price,
                quantity=order_qty,
                quote_qty=order_price * order_qty,
                fee=fee,
                fee_asset=fee_asset,
                strategy_name=signal.strategy_name,
                signal_reason=signal.reason,
                entry_or_exit="OPEN" if signal.signal_type == "BUY" else "CLOSE",
                balance_after=balance_after,
                slippage=0.0,  # dry-run 沒有真實滑點，實盤可用下單前價格 - 成交價計算
                latency_ms=round(latency_ms, 2),
                status=status,
                market_type=self.market_type,
            )
        )

        self.db.insert_signal(
            SignalRecord(
                signal_id=signal_id,
                timestamp=now_iso(),
                symbol=self.symbol,
                strategy_name=signal.strategy_name,
                signal_type=signal.signal_type,
                risk_check_result="PASSED",
                confidence=signal.confidence,
                indicators_snapshot=signal.indicators,
                resulting_trade_id=trade_id,
                market_type=self.market_type,
            )
        )
        print(f"[TradingEngine] 已寫入 trade_log/signal_log（trade_id={trade_id}）")
