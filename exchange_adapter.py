"""
交易所介接層 (Exchange Adapter)

封裝 python-binance，統一對上層曝露的介面：
- 取得帳戶餘額
- 取得歷史 K 線
- 之後新增下單、撤單、查詢訂單等方法也放在這個類別裡

上層（資料層/策略層/執行層）永遠只呼叫 BinanceAdapter 的方法，
不直接碰 python-binance 的原始物件，未來要換交易所只需要換這個檔案。
"""
from dataclasses import dataclass
from typing import Optional

from binance.client import Client
from binance.exceptions import BinanceAPIException

from config import get_settings, get_futures_settings


@dataclass
class Kline:
    open_time: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    close_time: int


@dataclass
class Balance:
    asset: str
    free: float
    locked: float


@dataclass
class OrderResult:
    order_id: str
    symbol: str
    side: str
    order_type: str
    status: str
    price: float
    quantity: float
    quote_qty: float
    fee: float
    fee_asset: str
    transact_time: int


class BinanceAdapter:
    def __init__(
        self,
        testnet: Optional[bool] = None,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
    ):
        """
        testnet/api_key/api_secret 預設從 .env 讀取（settings）。
        允許呼叫端明確覆寫 testnet，這是為了讓「只看行情、不下單」的場景
        （例如儀表板的K線圖）可以固定抓正式環境的真實行情，
        跟「實際下單走 Testnet」這件事分開，兩者互不影響。
        看盤用的公開行情端點（K線、最新價）本來就不需要真正有效的簽章驗證，
        所以就算 api_key/api_secret 是 Testnet 的值，抓正式環境的公開行情一樣沒問題。
        """
        settings = get_settings()
        self.testnet = settings.testnet if testnet is None else testnet
        self.client = Client(
            api_key=api_key if api_key is not None else settings.api_key,
            api_secret=api_secret if api_secret is not None else settings.api_secret,
            testnet=self.testnet,
        )

    def ping(self) -> bool:
        """檢查連線是否正常"""
        try:
            self.client.ping()
            return True
        except Exception as e:
            print(f"[BinanceAdapter] ping 失敗: {e}")
            return False

    def get_balances(self, min_amount: float = 0.0) -> list[Balance]:
        """取得帳戶所有非零（或大於 min_amount）的資產餘額"""
        account = self.client.get_account()
        result = []
        for b in account["balances"]:
            free = float(b["free"])
            locked = float(b["locked"])
            if free + locked > min_amount:
                result.append(Balance(asset=b["asset"], free=free, locked=locked))
        return result

    def get_klines(
        self,
        symbol: str,
        interval: str = Client.KLINE_INTERVAL_1HOUR,
        limit: int = 500,
        start_str: Optional[str] = None,
        end_str: Optional[str] = None,
    ) -> list[Kline]:
        """
        取得歷史 K 線
        interval 範例: Client.KLINE_INTERVAL_1MINUTE / _5MINUTE / _1HOUR / _1DAY
        start_str / end_str 範例: "2024-01-01" 或 "30 days ago UTC"（python-binance 用 dateparser 解析，格式很彈性）
        有給 start_str 才會用 get_historical_klines（會自動分頁抓完整個區間，不受單次500根限制）；
        end_str 只有在有給 start_str 時才有意義。
        """
        if start_str:
            raw = self.client.get_historical_klines(symbol, interval, start_str, end_str)
        else:
            raw = self.client.get_klines(symbol=symbol, interval=interval, limit=limit)

        klines = []
        for row in raw:
            klines.append(
                Kline(
                    open_time=row[0],
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=float(row[5]),
                    close_time=row[6],
                )
            )
        return klines

    def get_symbol_price(self, symbol: str) -> float:
        """取得目前最新成交價"""
        ticker = self.client.get_symbol_ticker(symbol=symbol)
        return float(ticker["price"])

    def place_market_order(self, symbol: str, side: str, quantity: float) -> OrderResult:
        """
        送出市價單
        side: "BUY" 或 "SELL"
        quantity: 下單數量（基礎資產，如 BTCUSDT 就是 BTC 的數量）
        """
        order = self.client.create_order(
            symbol=symbol,
            side=side,
            type=Client.ORDER_TYPE_MARKET,
            quantity=quantity,
        )
        return self._parse_order(order)

    def _parse_order(self, order: dict) -> OrderResult:
        fills = order.get("fills", [])
        total_qty = sum(float(f["qty"]) for f in fills) or float(order.get("executedQty", 0))
        total_quote = sum(float(f["qty"]) * float(f["price"]) for f in fills)
        avg_price = (total_quote / total_qty) if total_qty else 0.0
        total_fee = sum(float(f["commission"]) for f in fills)
        fee_asset = fills[0]["commissionAsset"] if fills else ""

        return OrderResult(
            order_id=str(order.get("orderId")),
            symbol=order.get("symbol"),
            side=order.get("side"),
            order_type=order.get("type"),
            status=order.get("status"),
            price=avg_price,
            quantity=total_qty,
            quote_qty=total_quote,
            fee=total_fee,
            fee_asset=fee_asset,
            transact_time=order.get("transactTime", 0),
        )


@dataclass
class PositionRisk:
    """合約持倉風險資訊（client.futures_position_information() 的精簡版），
    只挑出風控/畫面顯示會用到的欄位，不是完整的原始回應。"""

    symbol: str
    position_amt: float  # 正數＝多單數量，負數＝空單，0＝空手（本系統只做多，理論上不會是負數）
    entry_price: float
    mark_price: float
    liquidation_price: float
    leverage: float
    unrealized_pnl: float


class BinanceFuturesAdapter:
    """
    合約（USDⓈ-M Futures）交易所介接層，2026-08-06新增。跟 BinanceAdapter（現貨）
    是兩個完全獨立的類別，不是同一個類別加參數切換——因為 python-binance 的
    futures_* 系列方法在回應格式（下單結果沒有 fills/commission，要另外查
    futures_account_trades 才有手續費明細）、帳戶概念（錢包餘額 vs 保證金
    可用餘額）、額外的槓桿/保證金模式設定（其他市場沒有的概念）都跟現貨有實質
    差異，硬要塞進同一個類別裡用 if market_type 分支會讓程式碼變得很難讀、
    也容易改壞現貨那條已經上線驗證過的路徑。改成獨立類別，維持跟 BinanceAdapter
    一樣的方法名稱/簽章/回傳型別（get_klines／get_symbol_price／get_balances／
    place_market_order 都回傳跟現貨一樣的 Kline／Balance／OrderResult
    dataclass），這樣 DataLayer、TradingEngine 等上層元件完全不用知道現在是
    跟現貨還是合約的adapter互動，天然滿足鴨子定型（duck typing），這是既有
    「交易所介接層」設計註解裡「上層永遠只呼叫 XxxAdapter 的方法」精神的延伸。

    金鑰／Testnet設定固定從 config.get_futures_settings() 讀取（獨立於現貨的
    get_settings()），見該函式與 .env.example 的說明：合約Testnet
    （testnet.binancefuture.com）是跟現貨Testnet完全獨立的沙盒平台。
    """

    def __init__(
        self,
        testnet: Optional[bool] = None,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
    ):
        settings = get_futures_settings()
        self.testnet = settings.testnet if testnet is None else testnet
        self.client = Client(
            api_key=api_key if api_key is not None else settings.api_key,
            api_secret=api_secret if api_secret is not None else settings.api_secret,
            testnet=self.testnet,
        )

    def ping(self) -> bool:
        try:
            self.client.futures_ping()
            return True
        except Exception as e:
            print(f"[BinanceFuturesAdapter] ping 失敗: {e}")
            return False

    def get_balances(self, min_amount: float = 0.0) -> list[Balance]:
        """取得合約錢包餘額。跟現貨 get_balances() 回傳同一種 Balance dataclass，
        方便上層（TradingEngine._get_quote_balance()）不用區分現貨/合約就能共用；
        但 free/locked 這兩個欄位在合約帳戶的語意是換算過的近似值，不是原始
        API欄位的直接對應：
        - free（可用餘額）＝ availableBalance（扣掉目前所有持倉佔用的保證金、
          可以拿來開新倉的部分，這是風控層算部位大小時真正該用的基準）
        - locked（已使用）＝ balance - availableBalance（目前被現有持倉／
          未實現虧損佔用的部分，包含逐倉模式下已經分配出去、可能還沒實現的
          保證金），只是給畫面上參考用，風控計算不會用到這個欄位
        （合約的「錢包餘額」還牽涉未實現損益、保證金模式等更複雜的概念，
        這裡刻意簡化成跟現貨一樣的 free/locked 兩欄位，足夠給風控層算部位
        大小跟畫面顯示用，不是完整還原合約帳戶的所有欄位）
        """
        raw = self.client.futures_account_balance()
        result = []
        for b in raw:
            balance = float(b.get("balance", 0.0))
            available = float(b.get("availableBalance", balance))
            if balance > min_amount or available > min_amount:
                result.append(
                    Balance(asset=b["asset"], free=available, locked=max(balance - available, 0.0))
                )
        return result

    def get_klines(
        self,
        symbol: str,
        interval: str = Client.KLINE_INTERVAL_1HOUR,
        limit: int = 500,
        start_str: Optional[str] = None,
        end_str: Optional[str] = None,
    ) -> list[Kline]:
        """跟現貨 BinanceAdapter.get_klines() 簽章/回傳型別完全一樣，DataLayer
        可以直接沿用不用改任何程式碼，見類別docstring說明的鴨子定型設計。"""
        if start_str:
            raw = self.client.futures_historical_klines(symbol, interval, start_str, end_str)
        else:
            raw = self.client.futures_klines(symbol=symbol, interval=interval, limit=limit)

        klines = []
        for row in raw:
            klines.append(
                Kline(
                    open_time=row[0],
                    open=float(row[1]),
                    high=float(row[2]),
                    low=float(row[3]),
                    close=float(row[4]),
                    volume=float(row[5]),
                    close_time=row[6],
                )
            )
        return klines

    def get_symbol_price(self, symbol: str) -> float:
        """取得合約標記交易對目前最新成交價（不是標記價格mark price，是最新成交價，
        跟現貨get_symbol_price()語意一致，方便上層共用）。"""
        ticker = self.client.futures_symbol_ticker(symbol=symbol)
        return float(ticker["price"])

    def set_margin_type(self, symbol: str, margin_type: str = "ISOLATED"):
        """設定保證金模式（ISOLATED逐倉／CROSSED全倉）。這個系統目前固定用逐倉
        （見 bot_config.FUTURES_MARGIN_TYPE 的說明：每個部位獨立分配保證金，
        這筆爆倉最多虧掉分配給它的保證金，不會牽連帳戶其他資金，風險比較好
        控制），沒有開放全倉選項。

        幣安API的行為：如果目前已經是要設定的那個模式，會回傳錯誤（code -4046
        "No need to change margin type."）——這不是真的錯誤，代表已經是想要的
        狀態，這裡直接吞掉這個特定錯誤碼，其他錯誤照樣往上拋讓呼叫端知道。
        """
        try:
            self.client.futures_change_margin_type(symbol=symbol, marginType=margin_type)
        except BinanceAPIException as e:
            if getattr(e, "code", None) == -4046:
                return  # 已經是這個模式，不算錯誤
            raise

    def set_leverage(self, symbol: str, leverage: int):
        """設定這個交易對之後開倉要用的槓桿倍數。幣安規定要在建立新倉位之前
        設定才會生效，同一個symbol如果已經有未平倉部位，這個呼叫不會改變
        「現有」部位的槓桿，只影響之後新開的倉——這是幣安API本身的行為，
        不是這個系統的限制，呼叫端（trading_engine.py）只會在準備開新倉
        （BUY訊號、目前空手）時呼叫這個方法，不會在持倉中呼叫。
        """
        self.client.futures_change_leverage(symbol=symbol, leverage=int(leverage))

    def get_position_risk(self, symbol: str) -> Optional[PositionRisk]:
        """查目前這個symbol的持倉風險資訊（進場均價、標記價格、預估爆倉價、
        槓桿、未實現損益）。沒有持倉（position_amt==0）時仍會回傳一筆數值
        接近0的資料（幣安API的行為，不是回傳None），呼叫端要自行判斷
        position_amt是否為0來確認有沒有真的持倉。"""
        raw = self.client.futures_position_information(symbol=symbol)
        if not raw:
            return None
        row = raw[0]
        return PositionRisk(
            symbol=row.get("symbol", symbol),
            position_amt=float(row.get("positionAmt", 0.0)),
            entry_price=float(row.get("entryPrice", 0.0)),
            mark_price=float(row.get("markPrice", 0.0)),
            liquidation_price=float(row.get("liquidationPrice", 0.0)),
            leverage=float(row.get("leverage", 0.0)),
            unrealized_pnl=float(row.get("unRealizedProfit", 0.0)),
        )

    def place_market_order(self, symbol: str, side: str, quantity: float) -> OrderResult:
        """送出合約市價單。side/quantity 語意跟現貨 place_market_order() 一樣
        （"BUY"/"SELL"、quantity是合約張數，本系統只做多不開空單，SELL固定是
        平掉現有多單，不會變成反手空單——這一點由上層 risk_manager 的部位
        追蹤保證，這裡本身不檢查方向合理性）。

        跟現貨的關鍵差異：futures_create_order() 的回應不像現貨那樣直接附
        fills（每筆成交明細＋手續費），要另外呼叫 futures_account_trades()
        查才有精確手續費，這裡先簡化成 fee=0.0（已知限制，見架構文件的
        後續待辦事項），avgPrice/executedQty 這兩個欄位可能在極少數情況下
        沒有立即回填（幣安API本身的行為），這種情況退而求其次用下單前查到
        的最新成交價當作近似值，避免整個流程因為缺一個欄位就掛掉。
        """
        order = self.client.futures_create_order(
            symbol=symbol,
            side=side,
            type=Client.ORDER_TYPE_MARKET,
            quantity=quantity,
        )
        avg_price = float(order.get("avgPrice", 0.0) or 0.0)
        executed_qty = float(order.get("executedQty", 0.0) or 0.0)
        if avg_price <= 0.0:
            # 極少數情況下市價單回應還沒回填成交均價，退而求其次用當下最新價當近似值，
            # 避免整條下單流程因為缺一個顯示用欄位就整個中斷
            avg_price = self.get_symbol_price(symbol)
        if executed_qty <= 0.0:
            executed_qty = quantity
        cum_quote = float(order.get("cumQuote", 0.0) or 0.0) or (avg_price * executed_qty)

        return OrderResult(
            order_id=str(order.get("orderId")),
            symbol=order.get("symbol", symbol),
            side=order.get("side", side),
            order_type=order.get("type", "MARKET"),
            status=order.get("status", ""),
            price=avg_price,
            quantity=executed_qty,
            quote_qty=cum_quote,
            fee=0.0,  # 已知限制：futures_create_order()回應沒有手續費明細，見上方docstring
            fee_asset="",
            transact_time=order.get("updateTime", 0),
        )
