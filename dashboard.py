"""
可視化儀表板 (Streamlit) — 首頁

讀取 trade_log_db.py 建立的 trading.db，顯示：
- BTC 即時K線圖（含 MA5/MA20 疊加、Squeeze/KD 指標、買賣點標記），支援自動定時整頁刷新
- 策略即時狀態（機器人下一次排程觸發時真正會算出來的訊號預覽）
- 關鍵績效指標（總損益、勝率、交易次數、平均滑點/延遲）
- 權益曲線（依 balance_after 隨時間變化）
- 策略績效比較表
- 交易紀錄表（可篩選策略/幣種/日期）
- 訊號紀錄（含被風控擋下的），並顯示 PASSED/BLOCKED 比例

「歷史K線查詢」「策略獲利試算」已搬到各自獨立的子頁面（左側導覽列的「歷史K線查詢」、
「策略獲利試算」），共用邏輯（畫圖/抓資料）都放在 dashboard_common.py，各頁維護同一份程式碼。

執行方式：
    pip install -r requirements.txt
    streamlit run dashboard.py

這支只負責「讀」資料庫/行情來顯示，不會對幣安下單，跟交易機器人本體完全分離，
機器人（run_bot_scheduled.py）持續在背景寫入資料時，儀表板重新整理就能看到最新資料。
"""
import pandas as pd
import streamlit as st

from trade_log_db import TradeLogDB
from strategy_engine import get_active_strategy
from live_signal_rules import get_open_position, determine_final_signal
import bot_config as cfg
from dashboard_common import (
    to_display_tz,
    render_kline_chart,
    KLINE_INTERVAL_OPTIONS,
    CHART_SYMBOL,
    SUPPORTED_SYMBOLS,
    get_market_data_layer,
    fetch_kline_df,
)

st.set_page_config(page_title="交易機器人儀表板", layout="wide")

db = TradeLogDB()

st.title("幣安自動交易機器人 — 監控儀表板")

# ---------- 自動刷新設定 ----------
with st.sidebar:
    st.header("即時追蹤")
    auto_refresh_sec = st.number_input(
        "自動整頁刷新秒數（0 = 關閉）", min_value=0, max_value=1800, value=300, step=30
    )
    st.caption("開啟後整頁會定時重新整理，K線與資料庫內容都會跟著更新")

if auto_refresh_sec > 0:
    # 用 <meta http-equiv="refresh"> 有個問題：它是瀏覽器層級的重新整理指令，一旦被讀到就會排進
    # 瀏覽器的計時器，即使之後切換到子頁面（例如歷史K線查詢、策略獲利試算）、這個元素已經不在畫面上了，
    # 瀏覽器還是會在時間到的時候重新整理目前所在的頁面，導致「切到別的頁面也被自動刷新」。
    # 改用 st.iframe 包一個獨立 iframe 裡的 JS 計時器：這個 iframe 只在首頁的程式碼有執行到
    # 這一段時才會存在，切到子頁面時 Streamlit 會把這個元素從畫面上移除、iframe 被銷毀，
    # 裡面的計時器也會跟著清掉，就不會再有「切到別頁還被刷新」的狀況。
    st.iframe(
        f"<script>setTimeout(function() {{ window.parent.location.reload(); }}, "
        f"{int(auto_refresh_sec) * 1000});</script>",
        height=1,
    )

# ---------- 即時K線 ----------
with st.sidebar:
    st.header("K線設定")
    # 交易對選擇（2026-08-03新增）：只影響這裡的看盤圖表，機器人實際下單仍固定用
    # bot_config.SYMBOL（BTCUSDT），兩者互相獨立，不會因為這裡切換幣種就影響下單
    kline_symbol_label = st.selectbox(
        "交易對", list(SUPPORTED_SYMBOLS.keys()), index=0,
        help="只影響這裡的看盤K線圖，機器人實際下單的交易對固定是bot_config.SYMBOL，不受這裡影響。",
    )
    kline_symbol = SUPPORTED_SYMBOLS[kline_symbol_label]
    kline_interval_label = st.selectbox(
        "K線週期", list(KLINE_INTERVAL_OPTIONS.keys()), index=4
    )
    kline_interval = KLINE_INTERVAL_OPTIONS[kline_interval_label]
    kline_limit = st.slider("顯示根數", min_value=50, max_value=300, value=100, step=10)
    show_squeeze = st.checkbox("顯示 Squeeze Momentum 指標", value=True)
    show_kd = st.checkbox("顯示 KD 指標", value=True)
    show_ma100 = st.checkbox("顯示 MA100（純參考線）", value=False)
    show_ma200 = st.checkbox("顯示 MA200（純參考線）", value=False)
    st.caption(f"目前機器人實際使用的策略：`{cfg.ACTIVE_STRATEGY}`（改 bot_config.py 切換）")

st.subheader(f"{kline_symbol_label} 即時K線走勢")
st.caption(f"以下所有時間顯示均為 {cfg.DISPLAY_TIMEZONE}（本機資料庫內部仍是 UTC，只是顯示轉換）")


@st.cache_resource
def get_trading_data_layer():
    """
    跟機器人（run_bot_scheduled.py）用同一組 .env 設定（含 testnet），
    專門用來算「策略即時狀態」，確保這裡顯示的訊號預覽，
    跟機器人下一次排程觸發時實際算出來的結果一致。
    跟看盤用的 get_market_data_layer()（見 dashboard_common.py）是分開的兩個連線，互不影響。
    """
    from exchange_adapter import BinanceAdapter
    from data_layer import DataLayer

    return DataLayer(BinanceAdapter())


@st.cache_data(ttl=20)
def fetch_strategy_kline_df(interval: str, limit: int):
    data_layer = get_trading_data_layer()
    return data_layer.get_historical_df(cfg.SYMBOL, interval=interval, limit=limit)


try:
    kline_df = fetch_kline_df(kline_symbol, kline_interval, kline_limit)
except Exception as e:
    kline_df = pd.DataFrame()
    st.warning(
        f"無法從幣安取得即時K線資料（請確認 .env 金鑰是否有效、網路是否正常）。錯誤訊息：{e}"
    )

_live_env_label = (
    "Testnet（沙盒假資料）" if get_market_data_layer().adapter.testnet else "正式環境（真實行情）"
)
_kline_extra_note = "（機器人實際下單仍走 Testnet，兩者互不影響）"
if kline_symbol != cfg.SYMBOL:
    _kline_extra_note += f"　⚠️機器人實際下單交易對固定是 {cfg.SYMBOL}，這裡只是切換看盤幣種，不影響下單"
render_kline_chart(
    kline_df,
    kline_symbol,
    show_squeeze,
    show_kd,
    db,
    env_label=_live_env_label,
    extra_note=_kline_extra_note,
    ma100_period=100 if show_ma100 else None,
    ma200_period=200 if show_ma200 else None,
)

st.info("📊 想查歷史區間的K線？請到左側導覽列的「歷史K線查詢」頁面。想試算某策略在某本金/槓桿下的獲利？請到「策略獲利試算」頁面。")

st.divider()

# ---------- 策略即時狀態 ----------
st.subheader("策略即時狀態")

live_strategy = get_active_strategy()

try:
    strategy_kline_df = fetch_strategy_kline_df(cfg.SCHEDULE_INTERVAL, 100)
except Exception as e:
    strategy_kline_df = pd.DataFrame()
    st.warning(f"無法取得機器人使用的行情資料（{'Testnet' if get_trading_data_layer().adapter.testnet else '正式環境'}）：{e}")

if not strategy_kline_df.empty:
    base_signal = live_strategy.generate_signal(strategy_kline_df)
    # 2026-08-02起：機器人實際下單前，base_signal 會先經過 live_signal_rules
    # 套用 bot_config.py 的 LIVE_* 進場濾網／出場規則，這裡的預覽也要做同一步，
    # 才會真的等於「機器人下一次排程觸發時真正會算出來的結果」（不然畫面上顯示的
    # 訊號會跟機器人實際判斷的不一致，變成誤導）。持倉狀態查 trade_log（見
    # live_signal_rules.get_open_position() 的說明：dry_run模式下風控層記憶體
    # 追蹤的部位不可靠，改查資料庫）。
    in_position, entry_price = get_open_position(db, cfg.SYMBOL)
    live_signal = determine_final_signal(
        strategy_kline_df, base_signal, in_position, entry_price, cfg
    )

    info_col, signal_col, risk_col = st.columns(3)

    with info_col:
        st.markdown("**策略設定**")
        st.write(f"名稱：`{live_strategy.name}`（機器人實際使用中）")
        if live_strategy.name == "ma_cross":
            st.write(f"快線 MA{cfg.STRATEGY_FAST_WINDOW} / 慢線 MA{cfg.STRATEGY_SLOW_WINDOW}")
        elif live_strategy.name == "squeeze_momentum":
            st.write(
                f"BB({cfg.SQZ_BB_LENGTH}, {cfg.SQZ_BB_MULT}) / "
                f"KC({cfg.SQZ_KC_LENGTH}, {cfg.SQZ_KC_MULT})"
            )
        st.write(f"交易對：{cfg.SYMBOL}　K線週期：{cfg.SCHEDULE_INTERVAL}")
        if in_position and entry_price is not None:
            position_label = f"🟢 是（進場價 {entry_price:.2f}）"
        elif in_position:
            # 理論上不該發生（trade_log的BUY紀錄price是NULL），保底避免格式化None出錯
            position_label = "🟢 是（進場價未知）"
        else:
            position_label = "⚪ 空手"
        st.write(f"目前持倉：{position_label}")

    with signal_col:
        st.markdown("**最終訊號（已套用進場濾網／出場規則）**")
        signal_color = {"BUY": "green", "SELL": "red", "HOLD": "gray"}.get(
            live_signal.signal_type, "gray"
        )
        st.markdown(
            f"### :{signal_color}[{live_signal.signal_type}]"
        )
        st.write(f"原因：{live_signal.reason}")
        st.write(f"信心度：{live_signal.confidence}")
        if live_signal.indicators:
            st.caption(
                " / ".join(f"{k}={v}" for k, v in live_signal.indicators.items())
            )
        if live_signal is not base_signal:
            st.caption(
                f"策略原始訊號是 {base_signal.signal_type}（{base_signal.reason}），"
                "被上面這條規則覆蓋了。"
            )
        if not cfg.ENABLE_LIVE_ENTRY_EXIT_RULES:
            st.caption("⚠️ `ENABLE_LIVE_ENTRY_EXIT_RULES` 目前是 False，以上等同策略原始訊號，沒有套用任何濾網/出場規則。")

    with risk_col:
        st.markdown("**風控參數**（機器人實際套用值）")
        st.write(f"單筆最大倉位：{cfg.RISK_MAX_POSITION_PCT:.0%}")
        st.write(f"單日虧損熔斷：-{cfg.RISK_DAILY_LOSS_LIMIT_PCT:.0%}")
        st.write(f"最低信心度門檻：{cfg.RISK_MIN_CONFIDENCE}")

    st.caption(
        "這裡的計算是用機器人實際交易的環境（"
        f"{'Testnet' if get_trading_data_layer().adapter.testnet else '正式環境'}"
        "）資料，跟上面看盤K線圖（固定用正式環境行情）來源不同，數字可能會有落差，"
        "這裡才是機器人下一次排程觸發時真正會算出來的結果（含進場濾網／出場規則）；"
        "不代表這個訊號已經被風控/執行層處理過。"
    )
else:
    st.info("尚無K線資料，無法計算即時策略狀態")

st.divider()

# 註：「合約策略即時狀態」區塊（2026-08-06新增後、同一天又移除）已經從畫面拿掉。
# 使用者原本考慮實盤自動下單現貨+合約，後來決定「出現買賣訊號我自行下單即可，
# 反正我是用週線訊號，沒有這麼即時性」，改成只看訊號、手動下單，不需要合約API
# 金鑰（連純讀取用的無權限金鑰都要跳過，見使用者原話「合約API金鑰這件事完全
# 跳過」）。這個區塊本來就需要 BinanceFuturesAdapter（合約金鑰）才能抓K線算
# 訊號，留著只會一直顯示「無法取得合約行情資料」的提示，沒有意義，所以拿掉。
# 上面「策略即時狀態」（現貨）已經足夠——策略訊號邏輯現貨/合約本來就共用同一套
# （ACTIVE_STRATEGY／LIVE_*濾網規則），使用者可以照那個時機自行決定要在現貨
# 還是合約手動下單。
#
# 這不影響引擎本身的合約下單能力（exchange_adapter.BinanceFuturesAdapter／
# trading_engine.TradingEngine 的 market_type／run_bot_scheduled_futures.py／
# pages/5_合約實盤設定.py 都還在，完整測試通過，見架構文件3.11節），只是這個
# 畫面預覽區塊先拿掉；之後如果要恢復，把這段程式碼加回來即可（可從git歷史或
# 架構文件變更記錄找到原始寫法），不用重新設計。

st.divider()

# ---------- 篩選器 ----------
all_trades_raw = db.get_trades()
all_signals_raw = db.get_signals()

strategies = sorted(
    {t["strategy_name"] for t in all_trades_raw if t.get("strategy_name")}
    | {s["strategy_name"] for s in all_signals_raw if s.get("strategy_name")}
)
symbols = sorted({t["symbol"] for t in all_trades_raw} | {s["symbol"] for s in all_signals_raw})

MARKET_TYPE_LABELS = {"SPOT": "現貨", "FUTURES": "合約"}

with st.sidebar:
    st.header("篩選條件")
    selected_strategy = st.selectbox("策略", ["全部"] + strategies)
    selected_symbol = st.selectbox("交易對", ["全部"] + symbols)
    # 2026-08-06新增：現貨、合約可能用同一個symbol字串（例如都叫BTCUSDT），
    # 光靠交易對篩選器分不出來，這裡另外加一個市場類型篩選器
    selected_market_type_label = st.selectbox("市場類型", ["全部", "現貨", "合約"])
    st.caption("資料每次重新整理頁面時會重新讀取資料庫")
    if st.button("重新整理"):
        st.rerun()

strategy_filter = None if selected_strategy == "全部" else selected_strategy
symbol_filter = None if selected_symbol == "全部" else selected_symbol
market_type_filter = {"現貨": "SPOT", "合約": "FUTURES"}.get(selected_market_type_label)

trades = db.get_trades(
    strategy_name=strategy_filter, symbol=symbol_filter, market_type=market_type_filter
)
signals = db.get_signals(strategy_name=strategy_filter, market_type=market_type_filter)
if symbol_filter:
    signals = [s for s in signals if s["symbol"] == symbol_filter]

trades_df = pd.DataFrame(trades)
signals_df = pd.DataFrame(signals)


def format_timestamp_column(df: pd.DataFrame) -> pd.DataFrame:
    """把 ISO 格式的 timestamp（UTC、含時區、微秒）轉成顯示時區並簡化成 YYYY-MM-DD HH:MM:SS，方便閱讀。
    資料庫裡存的還是 UTC 原始值，這裡只是顯示轉換，不影響任何計算或紀錄。"""
    if not df.empty and "timestamp" in df.columns:
        df = df.copy()
        df["timestamp"] = to_display_tz(
            pd.to_datetime(df["timestamp"], utc=True)
        ).dt.strftime("%Y-%m-%d %H:%M:%S")
    return df


trades_df = format_timestamp_column(trades_df)
signals_df = format_timestamp_column(signals_df)

# ---------- 關鍵指標 ----------
st.subheader("關鍵指標")
col1, col2, col3, col4 = st.columns(4)

total_trades = len(trades_df)
closed_trades = (
    trades_df[trades_df["entry_or_exit"].isin(["CLOSE", "STOP_LOSS", "TAKE_PROFIT"])]
    if not trades_df.empty
    else pd.DataFrame()
)
total_pnl = closed_trades["pnl"].sum() if not closed_trades.empty and "pnl" in closed_trades else 0
win_count = (closed_trades["pnl"] > 0).sum() if not closed_trades.empty else 0
win_rate = (win_count / len(closed_trades)) if len(closed_trades) else None

col1.metric("總交易筆數", total_trades)
col2.metric("已平倉損益總和", f"{total_pnl:.2f}" if total_pnl else "0.00")
col3.metric("勝率", f"{win_rate:.1%}" if win_rate is not None else "尚無平倉紀錄")

blocked_count = (signals_df["risk_check_result"] == "BLOCKED").sum() if not signals_df.empty else 0
total_signals = len(signals_df)
col4.metric(
    "訊號被風控擋下比例",
    f"{blocked_count}/{total_signals}" if total_signals else "0/0",
)

st.divider()

# ---------- 權益曲線 ----------
st.subheader("權益曲線（帳戶餘額變化）")
if not trades_df.empty and "balance_after" in trades_df.columns:
    equity_df = trades_df.dropna(subset=["balance_after"]).copy()
    if not equity_df.empty:
        equity_df["timestamp"] = pd.to_datetime(equity_df["timestamp"])
        equity_df = equity_df.sort_values("timestamp").set_index("timestamp")
        st.line_chart(equity_df["balance_after"])
    else:
        st.info("目前交易紀錄沒有帳戶餘額資料")
else:
    st.info("尚無交易紀錄，跑一段時間 run_bot_scheduled.py 之後再回來看")

st.divider()

# ---------- 策略績效比較 ----------
st.subheader("策略績效比較")
summary = db.strategy_summary()
if summary:
    summary_df = pd.DataFrame(summary)
    st.dataframe(summary_df, use_container_width=True)
else:
    st.info("尚無已平倉交易，無法計算策略績效")

st.divider()

# ---------- 訊號 PASSED / BLOCKED 比例 ----------
st.subheader("訊號風控結果分布")
if not signals_df.empty:
    result_counts = signals_df["risk_check_result"].value_counts()
    st.bar_chart(result_counts)

    with st.expander("查看被風控擋下的原因統計"):
        blocked_df = signals_df[signals_df["risk_check_result"] == "BLOCKED"]
        if not blocked_df.empty and "block_reason" in blocked_df.columns:
            st.dataframe(
                blocked_df["block_reason"].value_counts().reset_index().rename(
                    columns={"index": "原因", "block_reason": "次數"}
                ),
                use_container_width=True,
            )
        else:
            st.write("目前沒有被擋下的訊號")
else:
    st.info("尚無訊號紀錄")

st.divider()

# ---------- 交易紀錄明細 ----------
st.subheader("交易紀錄明細")
if not trades_df.empty:
    display_trades = trades_df.sort_values("timestamp", ascending=False).copy()

    side_label = {"BUY": "🟢 買進", "SELL": "🔴 賣出"}
    entry_label = {
        "OPEN": "開倉",
        "ADD": "加倉",
        "CLOSE": "平倉",
        "STOP_LOSS": "停損",
        "TAKE_PROFIT": "停利",
    }
    display_trades["方向"] = display_trades["side"].map(side_label).fillna(display_trades["side"])
    display_trades["倉位動作"] = (
        display_trades["entry_or_exit"].map(entry_label).fillna(display_trades["entry_or_exit"])
    )
    # 2026-08-06新增：market_type欄位是trade_log_db.py的schema升級後補上的
    # （見該檔案的MIGRATION說明），舊資料庫升級後也會有值（預設'SPOT'），
    # fillna保底避免極端情況顯示NaN
    display_trades["市場"] = display_trades["market_type"].map(MARKET_TYPE_LABELS).fillna("現貨")
    display_trades["手續費"] = display_trades.apply(
        lambda r: f"{r['fee']:.4f} {r['fee_asset']}" if pd.notna(r["fee"]) else "", axis=1
    )
    display_trades["損益"] = display_trades.apply(
        lambda r: (
            f"{'+' if r['pnl'] >= 0 else ''}{r['pnl']:.2f}"
            + (f"（{'+' if r['pnl_pct'] >= 0 else ''}{r['pnl_pct']:.2%}）" if pd.notna(r.get("pnl_pct")) else "")
        )
        if pd.notna(r.get("pnl"))
        else "—",
        axis=1,
    )

    pretty_trades = display_trades.rename(
        columns={
            "timestamp": "時間",
            "symbol": "幣種",
            "price": "價格",
            "quantity": "數量",
            "quote_qty": "金額",
            "strategy_name": "策略",
            "signal_reason": "訊號原因",
            "balance_after": "成交後餘額",
            "status": "狀態",
        }
    )[
        [
            "時間",
            "市場",
            "幣種",
            "方向",
            "倉位動作",
            "價格",
            "數量",
            "金額",
            "手續費",
            "損益",
            "策略",
            "訊號原因",
            "成交後餘額",
            "狀態",
        ]
    ]

    st.dataframe(
        pretty_trades,
        use_container_width=True,
        height=350,
        hide_index=True,
        column_config={
            "價格": st.column_config.NumberColumn(format="%.2f"),
            "數量": st.column_config.NumberColumn(format="%.6f"),
            "金額": st.column_config.NumberColumn(format="%.2f"),
            "成交後餘額": st.column_config.NumberColumn(format="%.2f"),
        },
    )

    with st.expander("顯示完整原始欄位（含 trade_id、滑點、延遲等）"):
        st.dataframe(display_trades, use_container_width=True, height=300)

    csv = trades_df.to_csv(index=False).encode("utf-8-sig")
    st.download_button("下載交易紀錄 CSV（完整欄位）", csv, "trade_log.csv", "text/csv")
else:
    st.info("尚無交易紀錄")

st.divider()

# ---------- 訊號紀錄明細 ----------
st.subheader("訊號紀錄明細")
if not signals_df.empty:
    display_signals = signals_df.sort_values("timestamp", ascending=False).copy()

    signal_label = {"BUY": "🟢 BUY", "SELL": "🔴 SELL", "HOLD": "⚪ HOLD"}
    risk_label = {"PASSED": "✅ 通過", "BLOCKED": "⛔ 擋下"}
    display_signals["訊號"] = (
        display_signals["signal_type"].map(signal_label).fillna(display_signals["signal_type"])
    )
    display_signals["風控結果"] = (
        display_signals["risk_check_result"].map(risk_label).fillna(display_signals["risk_check_result"])
    )
    display_signals["信心度"] = display_signals["confidence"].apply(
        lambda v: f"{v:.0%}" if pd.notna(v) else ""
    )

    def _format_indicators(raw):
        if not raw or pd.isna(raw):
            return ""
        try:
            import json

            d = json.loads(raw)
            return " / ".join(f"{k}={v}" for k, v in d.items())
        except Exception:
            return str(raw)

    display_signals["指標快照"] = display_signals["indicators_snapshot"].apply(_format_indicators)
    display_signals["擋下原因"] = display_signals["block_reason"].fillna("")
    display_signals["市場"] = display_signals["market_type"].map(MARKET_TYPE_LABELS).fillna("現貨")

    pretty_signals = display_signals.rename(
        columns={
            "timestamp": "時間",
            "symbol": "幣種",
            "strategy_name": "策略",
        }
    )[
        [
            "時間",
            "市場",
            "幣種",
            "策略",
            "訊號",
            "信心度",
            "風控結果",
            "擋下原因",
            "指標快照",
        ]
    ]

    st.dataframe(
        pretty_signals,
        use_container_width=True,
        height=350,
        hide_index=True,
    )

    with st.expander("顯示完整原始欄位"):
        st.dataframe(display_signals, use_container_width=True, height=300)
else:
    st.info("尚無訊號紀錄")
