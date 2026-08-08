"""
合約(Futures)機器人定時排程版本，2026-08-06新增，跟 run_bot_scheduled.py（現貨）
是完全獨立的程式：獨立process、獨立排程、獨立DRY_RUN開關、獨立風控參數、獨立的
BinanceFuturesAdapter（獨立的一組API金鑰，見config.get_futures_settings()跟
.env.example的說明）。使用者明確要求現貨、合約要「各自獨立跑」——可以同時啟動
兩支腳本，也可以只啟動其中一支，互不依賴、互不影響。

跟 run_bot_scheduled.py 的關鍵差異：
1. adapter 用 BinanceFuturesAdapter，不是 BinanceAdapter
2. TradingEngine 建構時多帶 market_type="FUTURES"、leverage_provider=
   live_settings.get_futures_leverage（每次排程觸發都重新讀一次目前設定的
   槓桿倍數，讓使用者透過「合約實盤設定」頁面調整槓桿後，不用重啟這支程式，
   下一次排程觸發就會生效）、margin_type=bot_config.FUTURES_MARGIN_TYPE
3. 讀 bot_config.LIVE_FUTURES_DRY_RUN（不是現貨的DRY_RUN）、
   bot_config.FUTURES_SCHEDULE_INTERVAL（不是SCHEDULE_INTERVAL）、
   bot_config.RISK_FUTURES_*（不是RISK_*）

執行方式：python run_bot_scheduled_futures.py
停止方式：Ctrl+C

**重要提醒**：合約交易有槓桿，反向波動達門檻會爆倉（虧掉分配給那筆部位的
保證金），啟動這支程式前務必：
1. 先確認 .env 裡的 BINANCE_FUTURES_API_KEY / BINANCE_FUTURES_API_SECRET /
   BINANCE_FUTURES_TESTNET 都已經正確設定（見 .env.example 的說明）
2. 先在 BINANCE_FUTURES_TESTNET=true（合約Testnet）+
   LIVE_FUTURES_DRY_RUN=True（雙重保險：即使Testnet，先用dry_run模擬確認
   訊號/風控邏輯符合預期，觀察一段時間log沒問題）
3. 確認要切到真的會下單前，先只關掉 LIVE_FUTURES_DRY_RUN（仍在Testnet驗證
   下單路徑本身），最後才是連 BINANCE_FUTURES_TESTNET 也改成 false 進入正式
   環境——任何一步都建議先用小額驗證
"""
import traceback
from datetime import datetime, timezone

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from exchange_adapter import BinanceFuturesAdapter
from data_layer import DataLayer
from strategy_engine import get_active_strategy
from risk_manager import RiskManager, RiskConfig
from trade_log_db import TradeLogDB
from trading_engine import TradingEngine
import bot_config as cfg
import live_settings

SYMBOL = cfg.FUTURES_SYMBOL
INTERVAL = cfg.FUTURES_SCHEDULE_INTERVAL
DRY_RUN = cfg.LIVE_FUTURES_DRY_RUN  # 先確保為 True，觀察一段時間 log 沒問題再考慮改 False

# 跟 run_bot_scheduled.py 共用同一份觸發規則對照表（K線週期字串→cron觸發時間），
# 語意上刻意保持一致：兩邊如果都用"1w"，觸發時間點會是同一個時候，方便對照。
CRON_TRIGGER_KWARGS = {
    "1m": {"second": "5"},
    "5m": {"minute": "*/5", "second": "5"},
    "15m": {"minute": "*/15", "second": "5"},
    "30m": {"minute": "*/30", "second": "5"},
    "1h": {"minute": "1"},
    "4h": {"hour": "*/4", "minute": "1"},
    "1d": {"hour": "0", "minute": "1"},
    "1w": {"day_of_week": "mon", "hour": "0", "minute": "1"},
}


def build_engine() -> TradingEngine:
    adapter = BinanceFuturesAdapter()
    data_layer = DataLayer(adapter)
    strategy = get_active_strategy()
    risk_manager = RiskManager(
        RiskConfig(
            max_position_pct=cfg.RISK_FUTURES_MAX_POSITION_PCT,
            daily_loss_limit_pct=cfg.RISK_FUTURES_DAILY_LOSS_LIMIT_PCT,
            min_confidence=cfg.RISK_FUTURES_MIN_CONFIDENCE,
        )
    )
    db = TradeLogDB()  # 跟現貨機器人共用同一個trading.db檔案，靠market_type欄位區分

    return TradingEngine(
        adapter=adapter,
        data_layer=data_layer,
        strategy=strategy,
        risk_manager=risk_manager,
        db=db,
        symbol=SYMBOL,
        quote_asset=cfg.FUTURES_QUOTE_ASSET,
        dry_run=DRY_RUN,
        market_type="FUTURES",
        leverage_provider=live_settings.get_futures_leverage,
        margin_type=cfg.FUTURES_MARGIN_TYPE,
    )


def job(engine: TradingEngine):
    now = datetime.now(timezone.utc).isoformat()
    print(f"\n[{now}] === [合約] 排程觸發，開始執行一次交易迴圈 ===")
    try:
        engine.run_once(interval=INTERVAL, limit=100)
    except Exception:
        # 任何一次執行失敗都不應該讓整個排程程式停掉，先印出完整錯誤堆疊
        print(f"[{now}] !!! [合約] 本次執行發生例外，已略過，排程繼續運作 !!!")
        traceback.print_exc()


def main():
    if INTERVAL not in CRON_TRIGGER_KWARGS:
        raise ValueError(
            f"FUTURES_SCHEDULE_INTERVAL='{INTERVAL}' 沒有對應的排程設定，"
            f"請在 CRON_TRIGGER_KWARGS 裡新增，可用選項: {list(CRON_TRIGGER_KWARGS.keys())}"
        )

    engine = build_engine()
    scheduler = BlockingScheduler(timezone="UTC")
    trigger = CronTrigger(**CRON_TRIGGER_KWARGS[INTERVAL])
    scheduler.add_job(job, trigger=trigger, args=[engine], id="futures_trading_loop")

    print(
        f"[合約] 排程已啟動：symbol={SYMBOL}, interval={INTERVAL}, dry_run={DRY_RUN}, "
        f"strategy={cfg.ACTIVE_STRATEGY}, 保證金模式={cfg.FUTURES_MARGIN_TYPE}, "
        f"目前槓桿={live_settings.get_futures_leverage()}倍"
        f"（可在「合約實盤設定」頁面調整，下次排程觸發即生效）\n"
        f"觸發規則：{CRON_TRIGGER_KWARGS[INTERVAL]}（UTC 時間）\n"
        "按 Ctrl+C 可停止　　"
        "這支程式跟現貨的 run_bot_scheduled.py 完全獨立，互不影響"
    )

    # 啟動時先立刻跑一次，不用等到下一個排程時間點
    job(engine)

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        print("\n[合約] 收到停止訊號，排程已關閉。")


if __name__ == "__main__":
    main()
