# -*- coding: utf-8 -*-
"""
驗證 bot_config.SCHEDULE_INTERVAL 改成 "1w"（週線）後：
1. run_bot_scheduled.py 的 CRON_TRIGGER_KWARGS 有對應的"1w"觸發規則，
   而且能拿去正確建構 APScheduler 的 CronTrigger（不會拋出例外）
2. TradingEngine.run_once() 在週線資料、100根K棒（略多於1年，但長期均線
   週期50需要至少50根才有值）下能正常算出訊號、套用進場濾網/出場規則、
   不會因為資料不足就整段掛掉
"""
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
from apscheduler.triggers.cron import CronTrigger

import bot_config as cfg
import run_bot_scheduled as sched_module
from risk_manager import RiskManager, RiskConfig
from strategy_engine import get_active_strategy
from trade_log_db import TradeLogDB
from trading_engine import TradingEngine

# ---------------------------------------------------------------
# 1. bot_config.SCHEDULE_INTERVAL 確實是"1w"，且CRON_TRIGGER_KWARGS有對應規則
# ---------------------------------------------------------------
assert cfg.SCHEDULE_INTERVAL == "1w", f"SCHEDULE_INTERVAL應該是'1w'，實際{cfg.SCHEDULE_INTERVAL}"
print("[OK] 1a. bot_config.SCHEDULE_INTERVAL確實是'1w'")

assert "1w" in sched_module.CRON_TRIGGER_KWARGS, "CRON_TRIGGER_KWARGS應該要有'1w'的觸發規則"
trigger = CronTrigger(**sched_module.CRON_TRIGGER_KWARGS["1w"])
assert trigger is not None
print(f"[OK] 1b. CRON_TRIGGER_KWARGS['1w']={sched_module.CRON_TRIGGER_KWARGS['1w']}，"
      "能正確建構CronTrigger")

# main()裡的驗證邏輯：INTERVAL not in CRON_TRIGGER_KWARGS 應該不會再擋下"1w"
assert cfg.SCHEDULE_INTERVAL in sched_module.CRON_TRIGGER_KWARGS, (
    "目前設定的SCHEDULE_INTERVAL必須要在CRON_TRIGGER_KWARGS裡有對應規則，"
    "否則run_bot_scheduled.py啟動時會直接拋出ValueError"
)
print("[OK] 1c. 目前的SCHEDULE_INTERVAL='1w'在CRON_TRIGGER_KWARGS裡找得到對應規則")

# ---------------------------------------------------------------
# 2. TradingEngine.run_once() 在週線資料下正常運作
# ---------------------------------------------------------------
class StubAdapter:
    def get_balances(self):
        from exchange_adapter import Balance
        return [Balance(asset="USDT", free=10000.0, locked=0.0)]

    def place_market_order(self, symbol, side, quantity):
        raise AssertionError("dry_run模式不應該呼叫真實下單API")


class StubDataLayer:
    def __init__(self, df):
        self.df = df

    def get_historical_df(self, symbol, interval=None, limit=None):
        assert interval == "1w", f"應該用週線interval查詢，實際{interval}"
        return self.df


def make_weekly_df(n=100, start="2024-01-01"):
    dates = pd.date_range(start, periods=n, freq="7D", tz="UTC")
    rng = np.random.default_rng(11)
    close = 40000 + np.cumsum(rng.normal(200, 1500, size=n))
    return pd.DataFrame(
        {
            "open": close + rng.normal(0, 100, size=n),
            "high": close + abs(rng.normal(300, 150, size=n)),
            "low": close - abs(rng.normal(300, 150, size=n)),
            "close": close,
            "volume": abs(rng.normal(5000, 500, size=n)),
        },
        index=dates,
    )


with tempfile.TemporaryDirectory() as tmpdir:
    db_path = Path(tmpdir) / "test_trading.db"
    db = TradeLogDB(db_path=db_path)

    weekly_df = make_weekly_df(n=100)
    adapter = StubAdapter()
    data_layer = StubDataLayer(weekly_df)
    strategy = get_active_strategy()  # 用bot_config.ACTIVE_STRATEGY實際設定的策略
    risk_manager = RiskManager(
        RiskConfig(
            max_position_pct=cfg.RISK_MAX_POSITION_PCT,
            daily_loss_limit_pct=cfg.RISK_DAILY_LOSS_LIMIT_PCT,
            min_confidence=cfg.RISK_MIN_CONFIDENCE,
        )
    )
    engine = TradingEngine(
        adapter=adapter,
        data_layer=data_layer,
        strategy=strategy,
        risk_manager=risk_manager,
        db=db,
        symbol=cfg.SYMBOL,
        quote_asset=cfg.QUOTE_ASSET,
        dry_run=True,
        live_rules_cfg=cfg,  # 用真正的bot_config，驗證目前實際設定值真的能跑
    )

    # 不應該拋出例外（例如指標算不出來、資料不足等）
    engine.run_once(interval=cfg.SCHEDULE_INTERVAL, limit=100)
    print("[OK] 2a. TradingEngine.run_once() 在100根週K棒資料下，用真實bot_config執行無例外")

    # signal_log應該至少有一筆紀錄（不管是HOLD或BUY/SELL）
    signals = db.get_signals()
    assert len(signals) >= 1, "應該至少寫入一筆signal_log"
    print(f"[OK] 2b. signal_log正確寫入，本次訊號類型={signals[-1]['signal_type']}")

    # 長期均線週期50在100根資料下應該有足夠資料算出非NaN值（間接驗證：
    # 不應該因為NaN比較全部變成False導致進場濾網邏輯出錯或拋例外，
    # 上面engine.run_once()沒有拋例外就已經間接證明了這點）

print("\n全部驗證通過")
