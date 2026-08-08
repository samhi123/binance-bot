"""
歷史K線查詢（子頁面）

從首頁 (dashboard.py) 搬過來的區塊，畫圖/抓資料共用邏輯都在 dashboard_common.py，
不會各自長出兩份幾乎一樣的邏輯。

輸入時間區間，看那段期間的K線圖（疊加真實 trade_log 買賣點）。

原本這個頁面跟「策略獲利試算」放在同一個子頁面上下排列，後來拆成兩個獨立的
子頁面（各自一個側邊欄分頁），避免兩個功能擠在同一頁、要一直往下滑才看得到
獲利試算的內容。
"""
import datetime as _dt

import streamlit as st

from trade_log_db import TradeLogDB
from dashboard_common import (
    render_kline_chart,
    KLINE_INTERVAL_OPTIONS,
    CHART_SYMBOL,
    fetch_historical_df,
)

st.set_page_config(page_title="歷史K線查詢", layout="wide")

db = TradeLogDB()

st.title("歷史K線查詢")

with st.sidebar:
    st.header("圖表顯示設定")
    show_squeeze = st.checkbox("顯示 Squeeze Momentum 指標", value=True, key="hist_show_squeeze")
    show_kd = st.checkbox("顯示 KD 指標", value=True, key="hist_show_kd")
    show_ma100 = st.checkbox("顯示 MA100（純參考線）", value=False, key="hist_show_ma100")
    show_ma200 = st.checkbox("顯示 MA200（純參考線）", value=False, key="hist_show_ma200")
    st.caption("這裡的顯示設定跟首頁、其他子頁面是分開的，各頁互不影響")

st.caption("輸入一段時間範圍，查詢那段期間的K線圖（疊加真實 trade_log 買賣點，不受首頁「顯示根數」限制）")

with st.form("historical_query_form"):
    hq_col1, hq_col2, hq_col3 = st.columns(3)
    hist_start = hq_col1.date_input(
        "開始日期", value=_dt.date.today() - _dt.timedelta(days=30)
    )
    hist_end = hq_col2.date_input("結束日期", value=_dt.date.today())
    hist_interval_label = hq_col3.selectbox(
        "K線週期", list(KLINE_INTERVAL_OPTIONS.keys()), index=2, key="hist_interval_select"
    )
    hist_submitted = st.form_submit_button("查詢")

if hist_submitted:
    if hist_start > hist_end:
        st.error("開始日期不能晚於結束日期")
    else:
        hist_interval = KLINE_INTERVAL_OPTIONS[hist_interval_label]
        # end_str 用「結束日期+1天」讓查詢區間包含結束當天整天的K線
        start_str = hist_start.isoformat()
        end_str = (hist_end + _dt.timedelta(days=1)).isoformat()
        with st.spinner(f"查詢 {start_str} ~ {hist_end.isoformat()} 的K線資料中..."):
            try:
                hist_df = fetch_historical_df(CHART_SYMBOL, hist_interval, start_str, end_str)
                if hist_df.empty:
                    st.warning("這段期間查不到任何K線資料，請確認日期範圍或K線週期")
                else:
                    st.session_state["hist_df"] = hist_df
                    st.session_state["hist_range_label"] = (
                        f"{start_str} ~ {hist_end.isoformat()}（{hist_interval_label}，共 {len(hist_df)} 根）"
                    )
            except Exception as e:
                st.error(f"查詢失敗：{e}")

if st.session_state.get("hist_df") is not None and not st.session_state["hist_df"].empty:
    st.caption(f"查詢區間：{st.session_state.get('hist_range_label', '')}")
    render_kline_chart(
        st.session_state["hist_df"],
        CHART_SYMBOL,
        show_squeeze,
        show_kd,
        db,
        env_label="正式環境（真實行情）",
        ma100_period=100 if show_ma100 else None,
        ma200_period=200 if show_ma200 else None,
    )
else:
    st.info("選擇日期範圍後按「查詢」，會顯示該區間的K線圖")
