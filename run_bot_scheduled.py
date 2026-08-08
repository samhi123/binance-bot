"""
定時排程版本：讓 TradingEngine 依 K 線週期自動定時執行

跟 run_bot.py 的差別：run_bot.py 只跑一次就結束，這支腳本會用 APScheduler
持續在背景依設定的週期自動觸發 run_once()，模擬真正的自動交易機器人運作方式。

執行方式：python run_bot_scheduled.py
停止方式：Ctrl+C

設計重點：
- 排程時間點刻意比K線收盤時間晚一點（OFFSET_SECONDS），確保幣安那邊該根K線
  已經完整收盤、資料層拉得到最新一根，避免抓到還沒收盤的K線導致誤判。
- 單次執行若拋出例外，會被捕捉並記錄，不會讓整個排程程式跟著掛掉
  （這對應架構文件中「訂單失敗依規則重試或放棄並告警」的精神，
  這裡先做最基本的「不中斷、印出錯誤」，之後可以接 Telegram 告警）。
"""
import traceback
from datetime import datetime, timezone

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from exchange_adapter import BinanceAdapter
from data_layer import DataLayer
from strategy_engine import get_active_strategy
from risk_manager import RiskManager, RiskConfig
from trade_log_db import TradeLogDB
from trading_engine import TradingEngine
import bot_config as cfg

SYMBOL = cfg.SYMBOL
INTERVAL = cfg.SCHEDULE_INTERVAL  # 對應 K 線週期，要跟下面的 CRON_TRIGGER_KWARGS 搭配修改
DRY_RUN = cfg.DRY_RUN  # 先確保為 True，觀察一段時間 log 沒問題再考慮改 False

# 依 INTERVAL 對應的 cron 觸發時間，都刻意晚個 1~2 分鐘讓K線確定收盤。
# "1w"（週線）：幣安週K棒是每週一 00:00 UTC 開盤、下週一 00:00 UTC 收盤，
# 所以觸發時間點設在每週一 00:01 UTC，跟"1d"同樣晚1分鐘的邏輯一致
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

    return TradingEngine(
        adapter=adapter,
        data_layer=data_layer,
        strategy=strategy,
        risk_manager=risk_manager,
        db=db,
        symbol=SYMBOL,
        quote_asset=cfg.QUOTE_ASSET,
        dry_run=DRY_RUN,
    )


def job(engine: TradingEngine):
    now = datetime.now(timezone.utc).isoformat()
    print(f"\n[{now}] === 排程觸發，開始執行一次交易迴圈 ===")
    try:
        engine.run_once(interval=INTERVAL, limit=100)
    except Exception:
        # 任何一次執行失敗都不應該讓整個排程程式停掉，先印出完整錯誤堆疊
        print(f"[{now}] !!! 本次執行發生例外，已略過，排程繼續運作 !!!")
        traceback.print_exc()


def main():
    if INTERVAL not in CRON_TRIGGER_KWARGS:
        raise ValueError(
            f"INTERVAL='{INTERVAL}' 沒有對應的排程設定，"
            f"請在 CRON_TRIGGER_KWARGS 裡新增，可用選項: {list(CRON_TRIGGER_KWARGS.keys())}"
        )

    engine = build_engine()
    scheduler = BlockingScheduler(timezone="UTC")
    trigger = CronTrigger(**CRON_TRIGGER_KWARGS[INTERVAL])
    scheduler.add_job(job, trigger=trigger, args=[engine], id="trading_loop")

    print(
        f"排程已啟動：symbol={SYMBOL}, interval={INTERVAL}, dry_run={DRY_RUN}, "
        f"strategy={cfg.ACTIVE_STRATEGY}\n"
        f"觸發規則：{CRON_TRIGGER_KWARGS[INTERVAL]}（UTC 時間）\n"
        "按 Ctrl+C 可停止"
    )

    # 啟動時先立刻跑一次，不用等到下一個排程時間點
    job(engine)

    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        print("\n收到停止訊號，排程已關閉。")


if __name__ == "__main__":
    main()
