"""
資料層 (Data Layer)

負責：
1. 把交易所介接層拉回來的歷史 K 線整理成 pandas DataFrame，供回測/策略使用
2. 建立 WebSocket 連線，持續接收即時報價/K線，並透過 callback 往上層推送

上層（策略層）只需要呼叫 get_historical_df() 或訂閱 on_price_update，
不需要知道底層是 REST 還是 WebSocket。
"""
from typing import Callable, Optional

import pandas as pd
from binance import ThreadedWebsocketManager

from exchange_adapter import BinanceAdapter
from config import get_settings


class DataLayer:
    def __init__(self, adapter: BinanceAdapter):
        self.adapter = adapter
        self._twm: Optional[ThreadedWebsocketManager] = None

    # ---------- 歷史資料 ----------
    def get_historical_df(
        self,
        symbol: str,
        interval: str = "1h",
        limit: int = 500,
        start_str: Optional[str] = None,
        end_str: Optional[str] = None,
    ) -> pd.DataFrame:
        """取得歷史 K 線並轉成 DataFrame，欄位含 open_time/open/high/low/close/volume。
        給 start_str（可選 end_str）時走區間查詢，會自動分頁抓完整個範圍，不受單次500根限制。"""
        klines = self.adapter.get_klines(
            symbol=symbol, interval=interval, limit=limit, start_str=start_str, end_str=end_str
        )
        df = pd.DataFrame([k.__dict__ for k in klines])
        if not df.empty:
            df["open_time"] = pd.to_datetime(df["open_time"], unit="ms")
            df["close_time"] = pd.to_datetime(df["close_time"], unit="ms")
            df.set_index("open_time", inplace=True)
        return df

    # ---------- 即時資料 ----------
    def start_price_stream(
        self,
        symbol: str,
        on_price_update: Callable[[dict], None],
    ):
        """
        訂閱即時成交價 (trade stream)。
        on_price_update 會在每次收到訊息時被呼叫，收到的 dict 至少包含:
        {'symbol': 'BTCUSDT', 'price': 65000.1, 'event_time': 1234567890}
        """
        settings = get_settings()
        self._twm = ThreadedWebsocketManager(
            api_key=settings.api_key,
            api_secret=settings.api_secret,
            testnet=settings.testnet,
        )
        self._twm.start()

        def _handle_message(msg):
            if msg.get("e") == "error":
                print(f"[DataLayer] WebSocket 錯誤: {msg}")
                return
            parsed = {
                "symbol": msg.get("s"),
                "price": float(msg.get("p", 0)),
                "event_time": msg.get("E"),
            }
            on_price_update(parsed)

        self._twm.start_trade_socket(callback=_handle_message, symbol=symbol)
        return self._twm

    def start_kline_stream(
        self,
        symbol: str,
        interval: str,
        on_kline_update: Callable[[dict], None],
    ):
        """訂閱即時 K 線（每根K線收盤前會持續推送更新）"""
        settings = get_settings()
        if self._twm is None:
            self._twm = ThreadedWebsocketManager(
                api_key=settings.api_key,
                api_secret=settings.api_secret,
                testnet=settings.testnet,
            )
            self._twm.start()

        def _handle_message(msg):
            k = msg.get("k", {})
            parsed = {
                "symbol": msg.get("s"),
                "is_closed": k.get("x"),  # 這根K棒是否已收盤
                "open": float(k.get("o", 0)),
                "high": float(k.get("h", 0)),
                "low": float(k.get("l", 0)),
                "close": float(k.get("c", 0)),
                "volume": float(k.get("v", 0)),
                "close_time": k.get("T"),
            }
            on_kline_update(parsed)

        self._twm.start_kline_socket(
            callback=_handle_message, symbol=symbol, interval=interval
        )
        return self._twm

    def stop(self):
        if self._twm is not None:
            self._twm.stop()
            self._twm = None
