"""
風控層 (Risk Manager)

所有策略訊號都必須先經過這一層檢查，才能送到執行層下單。
先實作最基本、最重要的三項規則：
1. 單日最大虧損熔斷（daily_loss_limit_pct）
2. 單筆最大倉位比例（max_position_pct）
3. 是否已有同方向持倉（避免重複開倉）

回傳 RiskCheckResult(passed=True/False, reason, quantity)，
quantity 是風控層算出「這筆訊號實際應該下單的數量」，執行層直接照這個數字下單。
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from strategy_engine import Signal


@dataclass
class RiskCheckResult:
    passed: bool
    reason: str
    quantity: float = 0.0


@dataclass
class RiskConfig:
    max_position_pct: float = 0.1  # 單筆最多動用帳戶總資金的比例
    daily_loss_limit_pct: float = 0.05  # 單日虧損超過此比例就熔斷停止交易
    min_confidence: float = 0.5  # 訊號信心度低於此值直接不下單


class RiskManager:
    def __init__(self, config: Optional[RiskConfig] = None):
        self.config = config or RiskConfig()
        self._daily_start_balance: Optional[float] = None
        self._daily_date: Optional[str] = None
        self._current_position: dict[str, float] = {}  # symbol -> 持有數量（正=多單）

    def _reset_daily_tracking_if_needed(self, current_balance: float):
        today = datetime.now(timezone.utc).date().isoformat()
        if self._daily_date != today:
            self._daily_date = today
            self._daily_start_balance = current_balance

    def check_signal(
        self,
        signal: Signal,
        symbol: str,
        current_price: float,
        account_balance_quote: float,  # 帳戶內計價貨幣的可用餘額，如 USDT
        leverage: float = 1.0,  # 2026-08-06新增：合約(Futures)下單用，現貨固定傳1.0
        # （或不傳，用預設值），行為完全跟舊版一致。合約開倉時，這筆交易真正的
        # 名目金額（notional）＝分配到的保證金（account_balance_quote×
        # max_position_pct）×槓桿倍數，不是只用保證金本身去算數量——例如帳戶
        # 有10000U、max_position_pct=0.1、槓桿5倍，這筆應該用500U保證金×5倍
        # 槓桿＝2500U的名目金額去下單，而不是只用500U（那樣等於完全沒用到槓桿）。
        # 現貨沒有槓桿概念，leverage固定是1.0，數量計算公式退化成跟舊版完全一樣。
    ) -> RiskCheckResult:
        self._reset_daily_tracking_if_needed(account_balance_quote)

        if signal.signal_type == "HOLD":
            return RiskCheckResult(passed=False, reason="訊號為 HOLD，不需下單")

        if signal.confidence < self.config.min_confidence:
            return RiskCheckResult(
                passed=False,
                reason=f"信心度 {signal.confidence} 低於門檻 {self.config.min_confidence}",
            )

        # 檢查單日虧損熔斷
        if self._daily_start_balance and self._daily_start_balance > 0:
            daily_pnl_pct = (
                account_balance_quote - self._daily_start_balance
            ) / self._daily_start_balance
            if daily_pnl_pct <= -self.config.daily_loss_limit_pct:
                return RiskCheckResult(
                    passed=False,
                    reason=(
                        f"觸發單日虧損熔斷：今日損益 {daily_pnl_pct:.2%}，"
                        f"超過上限 -{self.config.daily_loss_limit_pct:.2%}"
                    ),
                )

        # 檢查同方向重複開倉
        current_qty = self._current_position.get(symbol, 0.0)
        if signal.signal_type == "BUY" and current_qty > 0:
            return RiskCheckResult(passed=False, reason="已持有多單，不重複加倉")
        if signal.signal_type == "SELL" and current_qty <= 0:
            return RiskCheckResult(passed=False, reason="沒有多單可平倉，忽略 SELL 訊號")

        # 計算下單數量：分配到的保證金（或現貨就是直接動用的資金）先乘上槓桿倍數
        # 換算成真正的名目金額，再除以價格得到數量。leverage=1.0（現貨或沒傳）時，
        # notional就等於max_quote_amount本身，公式退化成跟舊版一致
        if signal.signal_type == "BUY":
            max_quote_amount = account_balance_quote * self.config.max_position_pct
            notional = max_quote_amount * leverage
            quantity = round(notional / current_price, 6)
            if quantity <= 0:
                return RiskCheckResult(passed=False, reason="計算出的下單數量為 0，餘額可能不足")
            return RiskCheckResult(passed=True, reason="通過風控", quantity=quantity)
        else:  # SELL：全部平倉
            quantity = abs(current_qty)
            return RiskCheckResult(passed=True, reason="通過風控（平倉）", quantity=quantity)

    def update_position(self, symbol: str, side: str, quantity: float):
        """執行層下單成功後呼叫，更新風控層記錄的持倉狀態（累加/累減）。

        注意：這個方法原本只有在 trading_engine.py 的「非 dry_run」（真的呼叫
        下單API）那個分支才會被呼叫，dry_run 模式下完全不會執行，導致
        self._current_position 這個記憶體字典在目前系統實際運作模式
        （bot_config.DRY_RUN=True）下永遠停在初始值、不會反映真實持倉，也不會
        在程式重啟後恢復。2026-08-02起，trading_engine.py 改成每次 run_once()
        一開始就呼叫下面的 sync_position()，用 trade_log 資料庫（不管 dry_run
        與否都會確實寫入）當權威資料源覆寫這裡的狀態，才是真正可靠的持倉追蹤，
        這個 update_position() 方法保留供獨立使用 RiskManager 時仍可運作，
        但不再是本系統依賴的唯一路徑。
        """
        current = self._current_position.get(symbol, 0.0)
        if side == "BUY":
            self._current_position[symbol] = current + quantity
        else:
            self._current_position[symbol] = current - quantity

    def sync_position(self, symbol: str, quantity: float):
        """直接覆寫（不是累加）目前記錄的持倉數量，用來跟外部的權威資料源
        （trading_engine.py 傳進來、查 trade_log 資料庫算出的實際持倉）同步，
        避免這裡的記憶體追蹤在 dry_run 模式或程式重啟後跟真實持倉狀態脫節。
        quantity 傳 0（或負數視同0效果，但呼叫端應該只傳 >=0）代表目前空手。
        """
        self._current_position[symbol] = quantity
