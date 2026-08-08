"""
入場評分回測（策略獲利試算的變體，子頁面）

複製自「策略獲利試算」（pages/2_策略獲利試算.py），畫圖/抓資料/出場規則/其他設定都
完全相同，唯一的差異是「怎麼決定進場」：這個頁面不用策略本身的BUY訊號＋一串濾網
（AND邏輯，全部條件都要符合才進場），改用「入場評分機制」——8個可以個別勾選、個別
填分數比重的評分項目，每一根K棒都重新計算一次總分，成立的項目就加分、不成立就不加分，
總分達到使用者設定的門檻就以收盤價進場。完全獨立於策略本身有沒有發出黃金交叉訊號。

詳細機制說明見 backtest_engine.run_backtest() 的 enable_scored_entry 參數docstring，
以及 幣安自動交易系統_架構設計.md 的對應變更記錄。
"""
import datetime as _dt
import io

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from trade_log_db import TradeLogDB
from strategy_engine import (
    MovingAverageCrossStrategy,
    SqueezeMomentumStrategy,
    SqueezeMomentumColorStrategy,
)
from backtest_engine import run_backtest
import bot_config as cfg
from dashboard_common import (
    to_display_tz,
    render_kline_chart,
    add_halving_markers,
    NUMERIC_DATE_TICKFORMATSTOPS,
    NUMERIC_DATE_HOVERFORMAT,
    KLINE_INTERVAL_OPTIONS,
    CHART_SYMBOL,
    SUPPORTED_SYMBOLS,
    fetch_historical_df,
)

st.set_page_config(page_title="入場評分回測", layout="wide")

db = TradeLogDB()

st.title("入場評分回測")

with st.sidebar:
    st.header("圖表顯示設定")
    show_squeeze = st.checkbox("顯示 Squeeze Momentum 指標", value=True, key="sc_show_squeeze")
    show_kd = st.checkbox("顯示 KD 指標", value=True, key="sc_show_kd")
    show_ma100 = st.checkbox("顯示 MA100（純參考線）", value=False, key="sc_show_ma100")
    show_ma200 = st.checkbox("顯示 MA200（純參考線）", value=False, key="sc_show_ma200")
    st.caption("這裡的顯示設定跟首頁、其他子頁面是分開的，各頁互不影響")

st.caption(
    "跟「策略獲利試算」用的是同一套回測引擎、同一組出場規則，唯一差異是進場邏輯："
    "這裡不用「策略訊號＋濾網」的AND邏輯，改用下方可自訂分數比重的「入場評分機制」"
)
st.warning(
    "⚠️ 這是根據歷史資料的模擬結果，不代表未來績效；槓桿交易風險極高，可能損失全部本金。"
    "以下計算只做多單、每次都用當下本金 × 槓桿倍數當部位金額（滾動複利），並模擬幣安現貨手續費，"
    "純粹是策略觀察／研究用的參考工具，不構成投資建議，機器人實際下單完全不受這裡的設定影響（仍是"
    "Testnet 現貨 dry-run）。"
)
st.info(
    "**入場評分機制怎麼運作**：下方8個評分項目各自獨立，每一根K棒都重新計算——只要"
    "有勾選「啟用」的項目，這一根的條件真的成立，就把該項目的分數比重加進這一根的"
    "總分（不成立就不加分，不會扣負分）；這一根的總分只要達到「總分門檻」，就直接以"
    "收盤價進場，完全不需要等策略本身出現MA5/MA20黃金交叉。分數比重可以自己調整每個"
    "條件的重要性，門檻可以自己調整要多確定才進場——門檻設得越高，代表要越多、越高"
    "權重的條件同時成立才會進場（更嚴格、訊號更少但更有信心）；設得越低則相反。"
)

BACKTEST_STRATEGY_OPTIONS = {
    "均線交叉 (MA Cross)": (
        "ma_cross",
        lambda: MovingAverageCrossStrategy(
            fast_window=cfg.STRATEGY_FAST_WINDOW, slow_window=cfg.STRATEGY_SLOW_WINDOW
        ),
    ),
    "Squeeze Momentum": (
        "squeeze_momentum",
        lambda: SqueezeMomentumStrategy(
            bb_length=cfg.SQZ_BB_LENGTH,
            bb_mult=cfg.SQZ_BB_MULT,
            kc_length=cfg.SQZ_KC_LENGTH,
            kc_mult=cfg.SQZ_KC_MULT,
            use_true_range=cfg.SQZ_USE_TRUE_RANGE,
        ),
    ),
    "Squeeze Momentum（動能顏色轉換版）": (
        "squeeze_momentum_color",
        lambda: SqueezeMomentumColorStrategy(
            bb_length=cfg.SQZ_BB_LENGTH,
            bb_mult=cfg.SQZ_BB_MULT,
            kc_length=cfg.SQZ_KC_LENGTH,
            kc_mult=cfg.SQZ_KC_MULT,
            use_true_range=cfg.SQZ_USE_TRUE_RANGE,
        ),
    ),
}


def _build_backtest_export_csv(result, settings_snapshot: dict, range_label: str) -> bytes:
    """把這次試算的「策略條件」＋「績效摘要」＋「交易明細」組成一份CSV，用法跟
    pages/2_策略獲利試算.py 的同名函式完全一樣，只是標題文字改成「入場評分回測」。"""
    buf = io.StringIO()
    buf.write("入場評分回測（回測損益試算）匯出檔\n")
    buf.write(f"試算區間,{range_label}\n")
    buf.write(f"匯出時間 ({cfg.DISPLAY_TIMEZONE}),{to_display_tz(pd.DatetimeIndex([pd.Timestamp.utcnow()]))[0].strftime('%Y-%m-%d %H:%M:%S')}\n")
    buf.write("\n")

    buf.write("=== 策略條件 ===\n")
    settings_df = pd.DataFrame(
        [{"項目": k, "設定值": v} for k, v in settings_snapshot.items()]
    )
    buf.write(settings_df.to_csv(index=False))
    buf.write(
        "備註,這個頁面的進場邏輯是「入場評分機制」（enable_scored_entry），跟"
        "「策略獲利試算」頁面的策略訊號＋濾網邏輯不同，兩邊互不影響、可以各自獨立比較\n"
    )
    buf.write("\n")

    buf.write("=== 績效摘要 ===\n")
    trade_count = len(result.trades)
    win_rate_pct = (result.win_count / trade_count * 100) if trade_count else None
    summary_rows = [
        {"項目": "最終本金 (USDT)", "數值": f"{result.final_capital:.2f}"},
        {"項目": "總報酬率 (%)", "數值": f"{result.total_return_pct:.2f}"},
        {"項目": "交易次數", "數值": trade_count},
        {"項目": "勝率 (%)", "數值": f"{win_rate_pct:.2f}" if win_rate_pct is not None else "尚無平倉紀錄"},
        {"項目": "最大回撤 (%)", "數值": f"{result.max_drawdown_pct:.2f}"},
        {"項目": "試算過程中是否曾經爆倉", "數值": "是" if result.liquidated else "否"},
    ]
    buf.write(pd.DataFrame(summary_rows).to_csv(index=False))
    buf.write("\n")

    buf.write("=== 交易明細 ===\n")
    if result.trades:
        detail_rows = []
        for t in result.trades:
            detail_rows.append(
                {
                    "進場時間": t.entry_time,
                    "進場價": round(t.entry_price, 2),
                    "進場原因": t.entry_reason,
                    "出場時間": t.exit_time,
                    "出場價": round(t.exit_price, 2),
                    "出場原因": t.exit_reason,
                    "本次前本金": round(t.capital_before, 2),
                    "本次後本金": round(t.capital_after, 2),
                    "損益": round(t.pnl, 2),
                    "損益%": round(t.pnl_pct, 2),
                    "持倉最大回撤%": round(t.max_drawdown_pct, 2),
                    "最大回撤時間": t.max_drawdown_time,
                    "進場批數": t.entry_tranche_count,
                    "出場批數": t.exit_tranche_count,
                    "僅供參考（本金已爆倉歸零後的訊號）": "是" if t.reference_only else "否",
                }
            )
        detail_df = pd.DataFrame(detail_rows)
        detail_df["進場時間"] = to_display_tz(detail_df["進場時間"]).dt.strftime("%Y-%m-%d %H:%M:%S")
        detail_df["出場時間"] = to_display_tz(detail_df["出場時間"]).dt.strftime("%Y-%m-%d %H:%M:%S")
        detail_df["最大回撤時間"] = to_display_tz(detail_df["最大回撤時間"]).dt.strftime("%Y-%m-%d %H:%M:%S")
        buf.write(detail_df.to_csv(index=False))
    else:
        buf.write("這段區間策略沒有出現任何進出場訊號，沒有交易紀錄\n")

    return buf.getvalue().encode("utf-8-sig")


with st.form("scored_backtest_form"):
    sc_symbol_label = st.selectbox(
        "交易對", list(SUPPORTED_SYMBOLS.keys()), index=0, key="sc_symbol_select",
        help="只影響這個回測工具試算用哪個幣種的歷史K線，機器人實際下單的交易對固定"
        "是bot_config.SYMBOL（BTCUSDT），不受這裡影響。",
    )
    sc_symbol = SUPPORTED_SYMBOLS[sc_symbol_label]

    sc_col1, sc_col2, sc_col3 = st.columns(3)
    sc_capital = sc_col1.number_input(
        "投入資金 (USDT)", min_value=10.0, value=200000.0, step=100.0
    )
    sc_leverage = sc_col2.number_input(
        "槓桿倍數", min_value=1.0, max_value=125.0, value=5.0, step=1.0,
        help="機器人實際只用現貨、沒有真的開槓桿，這裡只是「假設用這個倍數交易」的試算",
    )
    sc_strategy_label = sc_col3.selectbox(
        "策略", list(BACKTEST_STRATEGY_OPTIONS.keys()),
        help="只影響「策略本身的出場訊號」這條出場路徑；進場完全由下方評分機制決定，"
        "不受這裡影響（評分項目①的MA5/MA20黃金交叉是直接算價格，不透過這裡選的策略）。",
    )

    sc_col4, sc_col5, sc_col6 = st.columns(3)
    sc_start = sc_col4.date_input(
        "開始日期", value=_dt.date(2021, 6, 1), key="sc_start_date"
    )
    sc_end = sc_col5.date_input("結束日期", value=_dt.date.today(), key="sc_end_date")
    sc_interval_label = sc_col6.selectbox(
        "K線週期", list(KLINE_INTERVAL_OPTIONS.keys()), index=4, key="sc_interval_select"
    )

    sc_col7, sc_col8 = st.columns(2)
    sc_apply_fee = sc_col7.checkbox("計入手續費（約0.1%/次，模擬幣安現貨費率）", value=True)
    sc_simulate_liq = sc_col8.checkbox("模擬爆倉（反向波動超過本金時強制平倉、本金歸零）", value=True)

    st.markdown("##### 入場評分設定")
    sc_threshold_col1, sc_threshold_col2 = st.columns([2, 1])
    sc_threshold_col1.caption(
        "以下8個項目各自獨立勾選「啟用」＋填「分數比重」，成立就加分、不成立不加分；"
        "這一根的總分達到右側「總分門檻」就進場。"
    )
    sc_score_threshold = sc_threshold_col2.number_input(
        "總分門檻", min_value=0.0, value=5.0, step=0.5, key="sc_score_threshold",
        help="這一根8個項目加權後的總分要達到（>=）這個數字才會進場，預設5.0。",
    )

    sc_row1c1, sc_row1c2 = st.columns([2, 1])
    sc_enable_ma_cross = sc_row1c1.checkbox(
        "①MA5/MA20黃金交叉", value=True, key="sc_enable_ma_cross",
        help="這一根MA5由下往上穿越MA20（等同策略本身「策略訊號」的定義，但這裡直接"
        "算MA5/MA20，不受上面「策略」下拉選單影響）。",
    )
    sc_weight_ma_cross = sc_row1c2.number_input(
        "分數比重", min_value=0.0, value=1.0, step=0.5, key="sc_weight_ma_cross",
    )

    sc_row2c1, sc_row2c2 = st.columns([2, 1])
    sc_enable_close_above_ma5_ma20 = sc_row2c1.checkbox(
        "②收盤價高於MA5及MA20", value=True, key="sc_enable_close_above_ma5_ma20",
        help="這一根收盤價同時高於MA5與MA20。",
    )
    sc_weight_close_above_ma5_ma20 = sc_row2c2.number_input(
        "分數比重", min_value=0.0, value=1.0, step=0.5, key="sc_weight_close_above_ma5_ma20",
    )

    sc_row3c1, sc_row3c2, sc_row3c3 = st.columns([2, 1, 1])
    sc_enable_close_above_long_ma = sc_row3c1.checkbox(
        "③收盤價高於長期均線", value=True, key="sc_enable_close_above_long_ma",
        help="這一根收盤價高於右側週期設定的長期均線（過濾熊市反彈假突破）。",
    )
    sc_weight_close_above_long_ma = sc_row3c2.number_input(
        "分數比重", min_value=0.0, value=1.0, step=0.5, key="sc_weight_close_above_long_ma",
    )
    sc_long_ma_period = sc_row3c3.number_input(
        "長期均線週期", min_value=2, max_value=500, value=50, step=10, key="sc_long_ma_period",
        help="第③④⑤項共用的長期均線週期，預設50。",
    )

    sc_row4c1, sc_row4c2 = st.columns([2, 1])
    sc_enable_long_ma_rising = sc_row4c1.checkbox(
        "④長期均線本身是上升趨勢", value=True, key="sc_enable_long_ma_rising",
        help="長期均線（週期同上）跟前一根比，斜率是上升的。",
    )
    sc_weight_long_ma_rising = sc_row4c2.number_input(
        "分數比重", min_value=0.0, value=1.0, step=0.5, key="sc_weight_long_ma_rising",
    )

    sc_row5c1, sc_row5c2 = st.columns([2, 1])
    sc_enable_bullish_alignment = sc_row5c1.checkbox(
        "⑤MA5>MA20>長期均線多頭排列", value=True, key="sc_enable_bullish_alignment",
        help="三條均線由短到長、由高到低依序排列（週期同上）。",
    )
    sc_weight_bullish_alignment = sc_row5c2.number_input(
        "分數比重", min_value=0.0, value=1.0, step=0.5, key="sc_weight_bullish_alignment",
    )

    sc_row6c1, sc_row6c2, sc_row6c3 = st.columns([2, 1, 1])
    sc_enable_kd_golden_cross = sc_row6c1.checkbox(
        "⑥KD黃金交叉", value=True, key="sc_enable_kd_golden_cross",
        help="K值與D值皆在右側閾值以下，且發生黃金交叉（K由下往上穿越D），視為超賣區反轉訊號。",
    )
    sc_weight_kd_golden_cross = sc_row6c2.number_input(
        "分數比重", min_value=0.0, value=1.0, step=0.5, key="sc_weight_kd_golden_cross",
    )
    sc_kd_golden_cross_threshold = sc_row6c3.number_input(
        "KD閾值", min_value=0.0, max_value=100.0, value=20.0, step=5.0,
        key="sc_kd_golden_cross_threshold",
        help="K值與D值都要在這個閾值以下才算超賣區，預設20。",
    )

    sc_row7c1, sc_row7c2 = st.columns([2, 1])
    sc_enable_ma5_ma20_k_above_d = sc_row7c1.checkbox(
        "⑦收盤價高於MA5及MA20且K>D", value=True, key="sc_enable_ma5_ma20_k_above_d",
        help="收盤價同時高於MA5與MA20，且K值大於D值（多頭排列＋動能偏多）。",
    )
    sc_weight_ma5_ma20_k_above_d = sc_row7c2.number_input(
        "分數比重", min_value=0.0, value=1.0, step=0.5, key="sc_weight_ma5_ma20_k_above_d",
    )

    sc_row8c1, sc_row8c2, sc_row8c3 = st.columns([2, 1, 1])
    sc_enable_squeeze_red_to_maroon = sc_row8c1.checkbox(
        "⑧收盤價高於MA5＋Squeeze亮紅轉黑＋K>D", value=True, key="sc_enable_squeeze_red_to_maroon",
        help="收盤價高於MA5、Squeeze Momentum動能柱由亮紅轉黑紅、轉換那一根動能值夠負"
        "（右側動能門檻，原始尺度）、且K>D，四個條件同時成立。跟第③項不同，這裡不會"
        "額外共用長期均線濾網（長期均線在評分機制裡已經是獨立的第③項）。",
    )
    sc_weight_squeeze_red_to_maroon = sc_row8c2.number_input(
        "分數比重", min_value=0.0, value=1.0, step=0.5, key="sc_weight_squeeze_red_to_maroon",
    )
    sc_squeeze_red_to_maroon_max_val = sc_row8c3.number_input(
        "動能門檻", min_value=-100000000.0, max_value=0.0, value=-10000.0, step=1000.0,
        key="sc_squeeze_red_to_maroon_max_val",
        help="動能值（原始尺度）要小於等於這個門檻才算成立，預設-10000。",
    )

    st.caption(
        "**注意**：這個頁面的進場完全由上面的評分機制決定，「策略獲利試算」頁面的"
        "「策略訊號延遲確認」「長期均線濾網觀察補進場」「停損後歸隊補進場」這幾個進場"
        "相關選項在這裡不適用（評分機制已經取代它們），所以這個頁面沒有放這些選項。"
    )

    st.markdown("##### 出場選項")

    sc_stop_loss_col1, sc_stop_loss_col2 = st.columns([2, 1])
    sc_exit_fixed_stop_loss = sc_stop_loss_col1.checkbox(
        "虧損達到設定百分比就無條件停損出場",
        value=True,
        help=(
            "持倉中只要「這根K棒的最低價換算成槓桿後的本金虧損幅度」達到右側設定的"
            "百分比，不管任何出場訊號有沒有出現、也不用等真的爆倉，就直接停損出場，"
            "鎖住這筆交易的最大虧損上限。優先權是所有出場規則裡最高的。"
        ),
    )
    sc_stop_loss_pct = sc_stop_loss_col2.number_input(
        "停損百分比 (%)",
        min_value=0.1,
        max_value=99.9,
        value=60.0,
        step=1.0,
        help="是「本金虧損的百分比」（已經把槓桿算進去了，不是價格本身的跌幅），預設60。",
    )

    sc_sqz_exit_col1, sc_sqz_exit_col2 = st.columns([2, 1])
    sc_exit_squeeze_lime_to_green = sc_sqz_exit_col1.checkbox(
        "Squeeze Momentum動能柱由亮綠轉黑綠就提早出場（逃頂用）",
        value=True,
        help=(
            "持倉中只要Squeeze Momentum動能柱顏色從亮綠轉成黑綠，且轉換那根的動能值"
            "大於等於右側門檻，就直接以收盤價提早平倉，用意是逃頂。"
        ),
    )
    sc_sqz_exit_min_val = sc_sqz_exit_col2.number_input(
        "動能門檻",
        min_value=0.0,
        value=15000.0,
        step=1000.0,
        key="sc_sqz_exit_min_val",
        help="亮綠轉黑綠那一根的動能值（原始尺度）要大於等於這個門檻才會觸發出場，預設15000。",
    )

    sc_exit_below_ma = st.checkbox(
        "收盤價跌破MA5及MA20就提早平倉",
        value=True,
        help=(
            "持倉中只要收盤價同時跌破MA5與MA20，不用等策略本身的出場訊號，"
            "就直接以收盤價提早平倉。"
        ),
    )

    sc_submitted = st.form_submit_button("試算獲利")

if sc_submitted:
    if sc_start > sc_end:
        st.error("開始日期不能晚於結束日期")
    else:
        sc_interval = KLINE_INTERVAL_OPTIONS[sc_interval_label]
        sc_start_str = sc_start.isoformat()
        sc_end_str = (sc_end + _dt.timedelta(days=1)).isoformat()
        with st.spinner(f"用 {sc_start_str} ~ {sc_end.isoformat()} 的K線資料試算中..."):
            try:
                sc_df = fetch_historical_df(sc_symbol, sc_interval, sc_start_str, sc_end_str)
                if sc_df.empty:
                    st.warning("這段期間查不到任何K線資料，請確認日期範圍或K線週期")
                else:
                    _, strategy_factory = BACKTEST_STRATEGY_OPTIONS[sc_strategy_label]
                    sc_result = run_backtest(
                        sc_df,
                        strategy_factory(),
                        initial_capital=sc_capital,
                        leverage=sc_leverage,
                        apply_fee=sc_apply_fee,
                        simulate_liquidation=sc_simulate_liq,
                        long_ma_period=sc_long_ma_period,
                        kd_golden_cross_threshold=sc_kd_golden_cross_threshold,
                        squeeze_red_to_maroon_max_val=sc_squeeze_red_to_maroon_max_val,
                        exit_on_fixed_stop_loss_pct=sc_exit_fixed_stop_loss,
                        stop_loss_pct=sc_stop_loss_pct,
                        exit_on_squeeze_lime_to_green=sc_exit_squeeze_lime_to_green,
                        squeeze_lime_to_green_min_val=sc_sqz_exit_min_val,
                        exit_on_close_below_ma5_ma20=sc_exit_below_ma,
                        # 入場評分機制：完全取代策略本身訊號＋所有濾網／額外進場規則／
                        # 停損後歸隊補進場／策略訊號延遲確認／長期均線濾網觀察補進場，
                        # 見 backtest_engine.run_backtest() 的 enable_scored_entry 說明
                        enable_scored_entry=True,
                        score_threshold=sc_score_threshold,
                        enable_score_ma_cross=sc_enable_ma_cross,
                        score_weight_ma_cross=sc_weight_ma_cross,
                        enable_score_close_above_ma5_ma20=sc_enable_close_above_ma5_ma20,
                        score_weight_close_above_ma5_ma20=sc_weight_close_above_ma5_ma20,
                        enable_score_close_above_long_ma=sc_enable_close_above_long_ma,
                        score_weight_close_above_long_ma=sc_weight_close_above_long_ma,
                        enable_score_long_ma_rising=sc_enable_long_ma_rising,
                        score_weight_long_ma_rising=sc_weight_long_ma_rising,
                        enable_score_bullish_alignment=sc_enable_bullish_alignment,
                        score_weight_bullish_alignment=sc_weight_bullish_alignment,
                        enable_score_kd_golden_cross=sc_enable_kd_golden_cross,
                        score_weight_kd_golden_cross=sc_weight_kd_golden_cross,
                        enable_score_ma5_ma20_k_above_d=sc_enable_ma5_ma20_k_above_d,
                        score_weight_ma5_ma20_k_above_d=sc_weight_ma5_ma20_k_above_d,
                        enable_score_squeeze_red_to_maroon=sc_enable_squeeze_red_to_maroon,
                        score_weight_squeeze_red_to_maroon=sc_weight_squeeze_red_to_maroon,
                    )
                    st.session_state["sc_result"] = sc_result
                    st.session_state["sc_kline_df"] = sc_df
                    st.session_state["sc_symbol"] = sc_symbol
                    st.session_state["sc_range_label"] = (
                        f"{sc_start_str} ~ {sc_end.isoformat()}"
                        f"（{sc_symbol_label}，{sc_interval_label}，出場依據策略：{sc_strategy_label}，"
                        f"共 {len(sc_df)} 根K線）"
                    )
                    # 注意：不能直接用 st.session_state["sc_long_ma_period"] = ...，
                    # 因為上面number_input已經用key="sc_long_ma_period"，Streamlit不
                    # 允許在widget實例化之後再直接改同一個key的session_state（會拋
                    # StreamlitAPIException），所以圖表用的存放key要跟widget key分開
                    st.session_state["sc_long_ma_period_for_chart"] = sc_long_ma_period
                    st.session_state["sc_settings_snapshot"] = {
                        "交易對": sc_symbol_label,
                        "投入資金 (USDT)": sc_capital,
                        "槓桿倍數": sc_leverage,
                        "出場依據策略": sc_strategy_label,
                        "開始日期": sc_start.isoformat(),
                        "結束日期": sc_end.isoformat(),
                        "K線週期": sc_interval_label,
                        "計入手續費": "是" if sc_apply_fee else "否",
                        "模擬爆倉": "是" if sc_simulate_liq else "否",
                        "評分-總分門檻": sc_score_threshold,
                        "評分①MA5/MA20黃金交叉": (
                            f"啟用，比重{sc_weight_ma_cross:.1f}" if sc_enable_ma_cross else "未啟用"
                        ),
                        "評分②收盤價高於MA5及MA20": (
                            f"啟用，比重{sc_weight_close_above_ma5_ma20:.1f}"
                            if sc_enable_close_above_ma5_ma20 else "未啟用"
                        ),
                        "評分③收盤價高於長期均線": (
                            f"啟用，比重{sc_weight_close_above_long_ma:.1f}"
                            if sc_enable_close_above_long_ma else "未啟用"
                        ),
                        "評分-長期均線週期": sc_long_ma_period,
                        "評分④長期均線上升趨勢": (
                            f"啟用，比重{sc_weight_long_ma_rising:.1f}"
                            if sc_enable_long_ma_rising else "未啟用"
                        ),
                        "評分⑤多頭排列": (
                            f"啟用，比重{sc_weight_bullish_alignment:.1f}"
                            if sc_enable_bullish_alignment else "未啟用"
                        ),
                        "評分⑥KD黃金交叉": (
                            f"啟用，比重{sc_weight_kd_golden_cross:.1f}，閾值{sc_kd_golden_cross_threshold:.0f}"
                            if sc_enable_kd_golden_cross else "未啟用"
                        ),
                        "評分⑦收盤價高於MA5及MA20且K>D": (
                            f"啟用，比重{sc_weight_ma5_ma20_k_above_d:.1f}"
                            if sc_enable_ma5_ma20_k_above_d else "未啟用"
                        ),
                        "評分⑧收盤價高於MA5+Squeeze紅轉黑+K>D": (
                            f"啟用，比重{sc_weight_squeeze_red_to_maroon:.1f}，"
                            f"動能門檻{sc_squeeze_red_to_maroon_max_val:.0f}"
                            if sc_enable_squeeze_red_to_maroon else "未啟用"
                        ),
                        "出場-虧損達到百分比就停損": "是" if sc_exit_fixed_stop_loss else "否",
                        "出場-停損百分比": (
                            f"{sc_stop_loss_pct:.1f}%" if sc_exit_fixed_stop_loss else ""
                        ),
                        "出場-Squeeze動能亮綠翻黑提早出場": "是" if sc_exit_squeeze_lime_to_green else "否",
                        "出場-動能門檻": (
                            f"{sc_sqz_exit_min_val:.0f}" if sc_exit_squeeze_lime_to_green else ""
                        ),
                        "出場-收盤價跌破MA5及MA20提早平倉": "是" if sc_exit_below_ma else "否",
                    }
            except ValueError as e:
                st.error(f"輸入有誤：{e}")
            except Exception as e:
                st.error(f"試算失敗：{e}")

sc_result = st.session_state.get("sc_result")
if sc_result is not None:
    st.caption(f"試算區間：{st.session_state.get('sc_range_label', '')}")

    if sc_result.liquidated:
        st.error("💥 模擬過程中曾經爆倉（反向波動超過本金承受範圍），該次本金已歸零後才繼續試算")

    def _format_compact_money(v: float) -> str:
        abs_v = abs(v)
        if abs_v >= 1_000_000:
            return f"{v / 1_000_000:,.2f}M"
        if abs_v >= 1_000:
            return f"{v / 1_000:,.2f}K"
        return f"{v:,.2f}"

    trade_count = len(sc_result.trades)
    win_rate = (sc_result.win_count / trade_count) if trade_count else None

    m1, m2, m3 = st.columns(3)
    m1.metric(
        "最終本金",
        f"{_format_compact_money(sc_result.final_capital)} USDT",
        help=f"精確金額：{sc_result.final_capital:,.2f} USDT",
    )
    m2.metric(
        "總報酬率",
        f"{'+' if sc_result.total_return_pct >= 0 else ''}{sc_result.total_return_pct:.2f}%",
    )
    m3.metric("交易次數", trade_count)

    m4, m5 = st.columns(2)
    m4.metric("勝率", f"{win_rate:.1%}" if win_rate is not None else "尚無平倉紀錄")
    m5.metric("最大回撤", f"{sc_result.max_drawdown_pct:.2f}%")

    sc_csv_bytes = _build_backtest_export_csv(
        sc_result,
        st.session_state.get("sc_settings_snapshot", {}),
        st.session_state.get("sc_range_label", ""),
    )
    st.download_button(
        "⬇️ 下載CSV（策略條件＋績效摘要＋交易明細）",
        data=sc_csv_bytes,
        file_name=f"scored_backtest_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
        mime="text/csv",
    )

    if not sc_result.equity_curve.empty:
        equity_display = sc_result.equity_curve.copy()
        equity_display.index = to_display_tz(equity_display.index)
        equity_fig = go.Figure()
        equity_fig.add_trace(
            go.Scatter(
                x=equity_display.index,
                y=equity_display.values,
                mode="lines",
                name="本金",
                line=dict(color="#2E86AB", width=1.5),
                hovertemplate="%{x|%Y-%m-%d}<br>本金＝%{y:,.2f}<extra></extra>",
            )
        )
        equity_fig.update_layout(
            height=300,
            margin=dict(l=10, r=10, t=20, b=10),
            yaxis_title="本金（USDT）",
            hovermode="x unified",
            showlegend=False,
        )
        equity_fig.update_xaxes(
            tickformatstops=NUMERIC_DATE_TICKFORMATSTOPS,
            hoverformat=NUMERIC_DATE_HOVERFORMAT,
        )
        add_halving_markers(equity_fig, equity_display.index.min(), equity_display.index.max())
        st.plotly_chart(equity_fig, use_container_width=True)
    st.caption(f"顯示時區：{cfg.DISPLAY_TIMEZONE}")

    st.markdown("#### 該區間K線圖（含模擬進出場點）")
    sc_kline_df = st.session_state.get("sc_kline_df")
    if sc_kline_df is not None and not sc_kline_df.empty:
        trade_markers = []
        for t in sc_result.trades:
            if t.reference_only:
                trade_markers.append(
                    {"timestamp": t.entry_time, "side": "BUY_REF", "price": t.first_entry_fill_price, "reason": t.entry_reason}
                )
                trade_markers.append(
                    {"timestamp": t.exit_time, "side": "SELL_REF", "price": t.final_exit_fill_price, "reason": t.exit_reason}
                )
            else:
                trade_markers.append(
                    {"timestamp": t.entry_time, "side": "BUY", "price": t.first_entry_fill_price, "reason": t.entry_reason}
                )
                exit_side = "LIQUIDATE" if t.exit_reason == "爆倉" else "SELL"
                trade_markers.append(
                    {"timestamp": t.exit_time, "side": exit_side, "price": t.final_exit_fill_price, "reason": t.exit_reason}
                )
        sc_long_ma_period_for_chart = st.session_state.get("sc_long_ma_period_for_chart")
        sc_symbol_for_chart = st.session_state.get("sc_symbol", CHART_SYMBOL)
        render_kline_chart(
            sc_kline_df,
            sc_symbol_for_chart,
            show_squeeze,
            show_kd,
            db,
            env_label="正式環境（真實行情）",
            extra_note=(
                "🟢🔺=模擬進場　🔴🔻=模擬出場　🟠◆=爆倉出場　⚪🔺/⚪🔻=爆倉後僅供參考的訊號"
                "（試算用，不是機器人真實下單紀錄；進場依據是入場評分機制，把滑鼠移到"
                "進場箭頭上可以看到當時的總分跟符合的評分項目）"
                + (
                    f"　紫色虛線＝MA{sc_long_ma_period_for_chart}（評分項目③④⑤共用的長期均線）"
                    if sc_long_ma_period_for_chart
                    else ""
                )
            ),
            trade_markers=trade_markers,
            extra_ma_period=sc_long_ma_period_for_chart,
            mark_halvings=(sc_symbol_for_chart == "BTCUSDT"),
            ma100_period=100 if show_ma100 else None,
            ma200_period=200 if show_ma200 else None,
        )
    else:
        st.info("沒有K線資料可畫圖")

    if sc_result.trades:
        if any(t.reference_only for t in sc_result.trades):
            st.caption(
                "「僅供參考」欄位為「是」的交易，是本金已經爆倉歸零後才發生的——本次前/後本金"
                "跟損益固定是0，只是記錄「訊號本來還會怎麼進出場」，不代表真的有資金交易。"
            )
        trades_rows = []
        for t in sc_result.trades:
            trades_rows.append(
                {
                    "進場時間": t.entry_time,
                    "進場價": t.entry_price,
                    "進場原因": t.entry_reason,
                    "出場時間": t.exit_time,
                    "出場價": t.exit_price,
                    "出場原因": t.exit_reason,
                    "本次前本金": t.capital_before,
                    "本次後本金": t.capital_after,
                    "損益": t.pnl,
                    "損益%": t.pnl_pct,
                    "持倉最大回撤%": t.max_drawdown_pct,
                    "最大回撤時間": t.max_drawdown_time,
                    "進場批數": t.entry_tranche_count,
                    "出場批數": t.exit_tranche_count,
                    "僅供參考": "是" if t.reference_only else "否",
                }
            )
        sc_trades_df = pd.DataFrame(trades_rows)
        sc_trades_df["進場時間"] = to_display_tz(sc_trades_df["進場時間"]).dt.strftime("%Y-%m-%d")
        sc_trades_df["出場時間"] = to_display_tz(sc_trades_df["出場時間"]).dt.strftime("%Y-%m-%d")
        sc_trades_df["最大回撤時間"] = to_display_tz(sc_trades_df["最大回撤時間"]).dt.strftime("%Y-%m-%d")
        st.dataframe(
            sc_trades_df,
            use_container_width=True,
            height=300,
            hide_index=True,
            column_config={
                "進場價": st.column_config.NumberColumn(format="%,.0f"),
                "出場價": st.column_config.NumberColumn(format="%,.0f"),
                "本次前本金": st.column_config.NumberColumn(format="%,.0f"),
                "本次後本金": st.column_config.NumberColumn(format="%,.0f"),
                "損益": st.column_config.NumberColumn(format="%+,.0f"),
                "損益%": st.column_config.NumberColumn(format="%+.2f%%"),
                "持倉最大回撤%": st.column_config.NumberColumn(format="%.2f%%"),
            },
        )
        st.caption(
            "「進場原因」欄位會列出這一根實際拿到分數的評分項目跟總分／門檻，方便對照"
            "為什麼這一根觸發了進場。「持倉最大回撤%」「最大回撤時間」「進場批數」"
            "「出場批數」定義跟「策略獲利試算」頁面相同。"
        )
    else:
        st.info("這段區間評分機制沒有觸發任何進場，所以沒有交易紀錄")
else:
    st.info("設定投入資金、槓桿倍數、評分機制跟時間區間後按「試算獲利」")
