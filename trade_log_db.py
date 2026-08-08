"""
交易紀錄資料庫模組 (trade_log / signal_log)

對應架構文件第 7 節的設計：
- trade_log：實際成交的每一筆訂單
- signal_log：策略產生的每一個訊號（含被風控擋下、沒有真的下單的）

先用 SQLite 落地（檔案：trading.db），未來量大可以換 PostgreSQL，
只要維持 insert_trade() / insert_signal() 這組介面不變，上層不用改。
"""
import json
import sqlite3
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

DB_PATH = Path(__file__).parent / "trading.db"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS trade_log (
    trade_id        TEXT PRIMARY KEY,
    order_id        TEXT,
    timestamp       TEXT NOT NULL,
    symbol          TEXT NOT NULL,
    side            TEXT NOT NULL,
    order_type      TEXT,
    price           REAL,
    quantity        REAL,
    quote_qty       REAL,
    fee             REAL,
    fee_asset       TEXT,
    strategy_name   TEXT,
    signal_reason   TEXT,
    entry_or_exit   TEXT,
    pnl             REAL,
    pnl_pct         REAL,
    balance_after   REAL,
    slippage        REAL,
    latency_ms      REAL,
    status          TEXT
);

CREATE TABLE IF NOT EXISTS signal_log (
    signal_id           TEXT PRIMARY KEY,
    timestamp            TEXT NOT NULL,
    symbol               TEXT NOT NULL,
    strategy_name        TEXT NOT NULL,
    signal_type          TEXT NOT NULL,
    confidence           REAL,
    indicators_snapshot  TEXT,
    risk_check_result    TEXT NOT NULL,
    block_reason          TEXT,
    resulting_trade_id   TEXT,
    FOREIGN KEY (resulting_trade_id) REFERENCES trade_log (trade_id)
);

CREATE INDEX IF NOT EXISTS idx_trade_log_strategy ON trade_log (strategy_name);
CREATE INDEX IF NOT EXISTS idx_trade_log_symbol ON trade_log (symbol);
CREATE INDEX IF NOT EXISTS idx_signal_log_strategy ON signal_log (strategy_name);
"""

# 2026-08-06新增：market_type欄位（'SPOT'／'FUTURES'），用來區分現貨機器人跟合約
# 機器人各自的交易/訊號紀錄。背景：兩個機器人（run_bot_scheduled.py／
# run_bot_scheduled_futures.py）預設都交易同一個symbol字串（例如都叫"BTCUSDT"，
# 見bot_config.SYMBOL跟FUTURES_SYMBOL），如果trade_log只靠symbol判斷「目前有沒有
# 持倉」（live_signal_rules.get_open_position()），現貨的一筆BUY會被合約那邊誤判
# 成「已經持倉」，反之亦然——兩個機器人必須完全獨立才符合使用者「現貨、合約各自
# 獨立跑」的需求，所以每一筆紀錄都要標明是哪個市場的。
#
# 用ALTER TABLE ADD COLUMN而不是直接改上面的CREATE TABLE，是因為CREATE TABLE
# IF NOT EXISTS對已經存在的舊資料庫檔案（trading.db，機器人已經跑過一陣子、
# 裡面已經有現貨交易紀錄）不會生效，只有全新建立資料庫時才看得到新欄位；
# ALTER TABLE才能讓「已經在用的舊資料庫」也正確升級。SQLite的ALTER TABLE ADD
# COLUMN如果欄位已經存在會拋出錯誤，用try/except吞掉這個特定情況（重複執行
# _init_schema()多次是安全的，例如每次啟動TradeLogDB()都會呼叫一次）。
MIGRATION_ADD_MARKET_TYPE_SQL = [
    "ALTER TABLE trade_log ADD COLUMN market_type TEXT NOT NULL DEFAULT 'SPOT'",
    "ALTER TABLE signal_log ADD COLUMN market_type TEXT NOT NULL DEFAULT 'SPOT'",
]


@dataclass
class TradeRecord:
    trade_id: str
    timestamp: str
    symbol: str
    side: str  # BUY / SELL
    order_id: Optional[str] = None
    order_type: Optional[str] = None  # MARKET / LIMIT / OCO
    price: Optional[float] = None
    quantity: Optional[float] = None
    quote_qty: Optional[float] = None
    fee: Optional[float] = None
    fee_asset: Optional[str] = None
    strategy_name: Optional[str] = None
    signal_reason: Optional[str] = None
    entry_or_exit: Optional[str] = None  # OPEN / ADD / CLOSE / STOP_LOSS / TAKE_PROFIT
    pnl: Optional[float] = None
    pnl_pct: Optional[float] = None
    balance_after: Optional[float] = None
    slippage: Optional[float] = None
    latency_ms: Optional[float] = None
    status: str = "FILLED"  # FILLED / PARTIAL / CANCELED / REJECTED
    market_type: str = "SPOT"  # SPOT / FUTURES，2026-08-06新增，見上方MIGRATION說明


@dataclass
class SignalRecord:
    signal_id: str
    timestamp: str
    symbol: str
    strategy_name: str
    signal_type: str  # BUY / SELL / HOLD
    risk_check_result: str  # PASSED / BLOCKED
    confidence: Optional[float] = None
    indicators_snapshot: Optional[dict] = None
    block_reason: Optional[str] = None
    resulting_trade_id: Optional[str] = None
    market_type: str = "SPOT"  # SPOT / FUTURES，2026-08-06新增，見上方MIGRATION說明


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class TradeLogDB:
    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = db_path
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self):
        with self._connect() as conn:
            conn.executescript(SCHEMA_SQL)
            # market_type欄位是後來（2026-08-06）才加的，用ALTER TABLE補到既有
            # 資料庫檔案上（見MIGRATION_ADD_MARKET_TYPE_SQL上方註解）。每次
            # TradeLogDB()初始化都會執行到這裡，欄位已經存在時SQLite會拋出
            # "duplicate column name"，直接吞掉這個情況，維持冪等（重複執行
            # 安全，不會累積執行多次或拋出例外中斷程式）。
            for stmt in MIGRATION_ADD_MARKET_TYPE_SQL:
                try:
                    conn.execute(stmt)
                except sqlite3.OperationalError as e:
                    if "duplicate column name" not in str(e):
                        raise

    # ---------- 寫入 ----------
    def insert_trade(self, record: TradeRecord):
        data = asdict(record)
        cols = ", ".join(data.keys())
        placeholders = ", ".join("?" for _ in data)
        with self._connect() as conn:
            conn.execute(
                f"INSERT OR REPLACE INTO trade_log ({cols}) VALUES ({placeholders})",
                list(data.values()),
            )

    def insert_signal(self, record: SignalRecord):
        data = asdict(record)
        if isinstance(data.get("indicators_snapshot"), dict):
            data["indicators_snapshot"] = json.dumps(
                data["indicators_snapshot"], ensure_ascii=False
            )
        cols = ", ".join(data.keys())
        placeholders = ", ".join("?" for _ in data)
        with self._connect() as conn:
            conn.execute(
                f"INSERT OR REPLACE INTO signal_log ({cols}) VALUES ({placeholders})",
                list(data.values()),
            )

    # ---------- 查詢（供盤後分析用） ----------
    def get_trades(
        self,
        strategy_name: Optional[str] = None,
        symbol: Optional[str] = None,
        start: Optional[str] = None,
        end: Optional[str] = None,
        market_type: Optional[str] = None,
    ) -> list[dict]:
        """market_type：'SPOT'／'FUTURES'，2026-08-06新增，不給值（None，預設）
        時維持舊行為，查全部市場的紀錄；現貨/合約兩個機器人各自查自己的持倉
        狀態時（live_signal_rules.get_open_position()）一定要帶上這個參數，
        否則同一個symbol（例如都叫BTCUSDT）現貨/合約的紀錄會互相干擾判斷。"""
        query = "SELECT * FROM trade_log WHERE 1=1"
        params: list = []
        if strategy_name:
            query += " AND strategy_name = ?"
            params.append(strategy_name)
        if symbol:
            query += " AND symbol = ?"
            params.append(symbol)
        if start:
            query += " AND timestamp >= ?"
            params.append(start)
        if end:
            query += " AND timestamp <= ?"
            params.append(end)
        if market_type:
            query += " AND market_type = ?"
            params.append(market_type)
        query += " ORDER BY timestamp ASC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def get_signals(
        self,
        strategy_name: Optional[str] = None,
        risk_check_result: Optional[str] = None,
        market_type: Optional[str] = None,
    ) -> list[dict]:
        """market_type：見get_trades()的說明，一樣是2026-08-06新增、預設None＝
        不篩選（查全部市場）。"""
        query = "SELECT * FROM signal_log WHERE 1=1"
        params: list = []
        if strategy_name:
            query += " AND strategy_name = ?"
            params.append(strategy_name)
        if risk_check_result:
            query += " AND risk_check_result = ?"
            params.append(risk_check_result)
        if market_type:
            query += " AND market_type = ?"
            params.append(market_type)
        query += " ORDER BY timestamp ASC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def strategy_summary(self) -> list[dict]:
        """依策略分組，算基本績效統計：勝率、平均盈虧、總損益、交易次數"""
        query = """
        SELECT
            strategy_name,
            COUNT(*) AS trade_count,
            SUM(CASE WHEN pnl > 0 THEN 1 ELSE 0 END) AS win_count,
            SUM(CASE WHEN pnl < 0 THEN 1 ELSE 0 END) AS loss_count,
            ROUND(SUM(pnl), 4) AS total_pnl,
            ROUND(AVG(pnl), 4) AS avg_pnl,
            ROUND(AVG(slippage), 6) AS avg_slippage,
            ROUND(AVG(latency_ms), 2) AS avg_latency_ms
        FROM trade_log
        WHERE entry_or_exit IN ('CLOSE', 'STOP_LOSS', 'TAKE_PROFIT')
        GROUP BY strategy_name
        """
        with self._connect() as conn:
            rows = conn.execute(query).fetchall()
        results = []
        for r in rows:
            d = dict(r)
            total = d["trade_count"] or 0
            d["win_rate"] = round(d["win_count"] / total, 4) if total else None
            results.append(d)
        return results

    # ---------- 匯出 ----------
    def export_trades_csv(self, out_path: str, **filters):
        import csv

        trades = self.get_trades(**filters)
        if not trades:
            print("沒有符合條件的交易紀錄可匯出")
            return
        with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=trades[0].keys())
            writer.writeheader()
            writer.writerows(trades)
        print(f"已匯出 {len(trades)} 筆交易紀錄至 {out_path}")


if __name__ == "__main__":
    # 簡單自我測試：寫入一筆訊號 + 一筆交易，再讀回來確認
    db = TradeLogDB()

    signal = SignalRecord(
        signal_id="sig-test-001",
        timestamp=now_iso(),
        symbol="BTCUSDT",
        strategy_name="ma_cross",
        signal_type="BUY",
        risk_check_result="PASSED",
        confidence=0.8,
        indicators_snapshot={"ma5": 66200.1, "ma20": 65800.5},
    )
    db.insert_signal(signal)

    trade = TradeRecord(
        trade_id="trade-test-001",
        order_id="order-001",
        timestamp=now_iso(),
        symbol="BTCUSDT",
        side="BUY",
        order_type="MARKET",
        price=66300.5,
        quantity=0.01,
        quote_qty=663.005,
        fee=0.663,
        fee_asset="USDT",
        strategy_name="ma_cross",
        signal_reason="MA5上穿MA20",
        entry_or_exit="OPEN",
        balance_after=9336.99,
        slippage=0.5,
        latency_ms=120,
        status="FILLED",
    )
    db.insert_trade(trade)

    print("trade_log:", db.get_trades())
    print("signal_log:", db.get_signals())
    print("策略績效摘要:", db.strategy_summary())
