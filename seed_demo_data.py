"""
灌測試資料到 trading.db，純粹為了讓你先看到儀表板長什麼樣子。

這不是機器人正式運作產生的資料，只是示範用。看完儀表板效果之後，
想清空重來的話直接刪除 trading.db 檔案即可（機器人跑第一次時會自動重建）。

執行方式：python seed_demo_data.py
"""
import random
import uuid
from datetime import datetime, timedelta, timezone

from trade_log_db import TradeLogDB, TradeRecord, SignalRecord

STRATEGY = "ma_cross"
SYMBOL = "BTCUSDT"

random.seed(42)


def main():
    db = TradeLogDB()

    now = datetime.now(timezone.utc)
    balance = 10000.0
    price = 66000.0

    print("開始寫入示範資料...")

    for i in range(20):
        ts = (now - timedelta(hours=(20 - i) * 3)).isoformat()
        price += random.uniform(-500, 500)
        confidence = round(random.uniform(0.4, 0.9), 2)
        signal_type = random.choice(["BUY", "SELL", "HOLD"])
        blocked = confidence < 0.5 or signal_type == "HOLD"

        signal_id = f"sig-{uuid.uuid4().hex[:10]}"
        trade_id = None

        if not blocked and signal_type in ("BUY", "SELL"):
            trade_id = f"trade-{uuid.uuid4().hex[:10]}"
            qty = round(random.uniform(0.005, 0.02), 6)
            pnl = round(random.uniform(-40, 60), 2) if signal_type == "SELL" else None
            if pnl is not None:
                balance += pnl
            fee = round(price * qty * 0.001, 4)

            db.insert_trade(
                TradeRecord(
                    trade_id=trade_id,
                    order_id=f"order-{i}",
                    timestamp=ts,
                    symbol=SYMBOL,
                    side=signal_type,
                    order_type="MARKET",
                    price=round(price, 2),
                    quantity=qty,
                    quote_qty=round(price * qty, 2),
                    fee=fee,
                    fee_asset="USDT",
                    strategy_name=STRATEGY,
                    signal_reason="MA5上穿MA20" if signal_type == "BUY" else "MA5下穿MA20",
                    entry_or_exit="OPEN" if signal_type == "BUY" else "CLOSE",
                    pnl=pnl,
                    pnl_pct=round(pnl / balance, 4) if pnl else None,
                    balance_after=round(balance, 2),
                    slippage=round(random.uniform(0, 2), 3),
                    latency_ms=round(random.uniform(50, 300), 1),
                    status="FILLED",
                )
            )

        db.insert_signal(
            SignalRecord(
                signal_id=signal_id,
                timestamp=ts,
                symbol=SYMBOL,
                strategy_name=STRATEGY,
                signal_type=signal_type,
                risk_check_result="BLOCKED" if blocked else "PASSED",
                confidence=confidence,
                indicators_snapshot={
                    "ma_fast": round(price + random.uniform(-50, 50), 2),
                    "ma_slow": round(price + random.uniform(-100, 100), 2),
                },
                block_reason=(
                    "信心度低於門檻" if confidence < 0.5 else ("訊號為HOLD，不需下單" if signal_type == "HOLD" else None)
                )
                if blocked
                else None,
                resulting_trade_id=trade_id,
            )
        )

    print("寫入完成！執行 streamlit run dashboard.py 查看效果。")
    print(f"共寫入 {len(db.get_trades())} 筆交易、{len(db.get_signals())} 筆訊號紀錄。")


if __name__ == "__main__":
    main()
