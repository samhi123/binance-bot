"""
示範腳本：跑通「策略→風控→執行→紀錄」全流程

預設 DRY_RUN=True（只模擬下單，不會真的呼叫幣安下單 API），
確認邏輯都正確、trade_log/signal_log 內容合理後，再考慮改成 False
在 Testnet 上真的下單測試。

執行方式：python run_bot.py
"""
from exchange_adapter import BinanceAdapter
from data_layer import DataLayer
from strategy_engine import get_active_strategy
from risk_manager import RiskManager, RiskConfig
from trade_log_db import TradeLogDB
from trading_engine import TradingEngine
import bot_config as cfg


def main():
    adapter = BinanceAdapter()
    data_layer = DataLayer(adapter)
    strategy = get_active_strategy()
    risk_manager = RiskManager(
        RiskConfig(
            max_position_pct=cfg.RISK_MAX_POSITION_PCT,
            daily_loss_limit_pct=cfg.RISK_DAILY_LOSS_LIMIT_PCT,
            min_confidence=cfg.RISK_MIN_CONFIDENCE,
        )
    )
    db = TradeLogDB()

    engine = TradingEngine(
        adapter=adapter,
        data_layer=data_layer,
        strategy=strategy,
        risk_manager=risk_manager,
        db=db,
        symbol=cfg.SYMBOL,
        quote_asset=cfg.QUOTE_ASSET,
        dry_run=cfg.DRY_RUN,
    )

    print(f"=== 執行一次交易迴圈（dry_run={cfg.DRY_RUN}） ===")
    engine.run_once(interval=cfg.SCHEDULE_INTERVAL, limit=100)

    print("\n=== 目前 trade_log 內容 ===")
    for t in db.get_trades(symbol=cfg.SYMBOL):
        print(t)

    print("\n=== 目前 signal_log 內容 ===")
    for s in db.get_signals(strategy_name=strategy.name):
        print(s)

    print("\n=== 策略績效摘要 ===")
    for row in db.strategy_summary():
        print(row)


if __name__ == "__main__":
    main()
