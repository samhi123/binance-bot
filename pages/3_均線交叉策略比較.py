"""
均線交叉策略比較（子頁面）

自動用不同的均線交叉組合（MA5/MA10、MA5/MA20、MA10/MA20）各跑一次回測，把結果放進
同一張比較表，方便觀察哪一組參數在這段歷史資料裡表現比較好，不用一組一組手動去試。

跟「策略獲利試算」用的是同一套 backtest_engine.run_backtest()，策略也是同一個
strategy_engine.MovingAverageCrossStrategy（本來就支援任意快/慢均線週期，這裡只是
把 fast_window/slow_window 換成不同組合各跑一次，不需要新增策略類別）。

重要提醒：這是「歷史資料回測比較」，不是「參數最佳化保證未來有效」。挑出來表現最好的
組合，有可能只是剛好適合這段特定歷史區間（過度配適），正式套用前務必用其他時間區間再
驗證一次，也可以先用 DRY_RUN 觀察一段時間。
"""
import datetime as _dt

import pandas as pd
import streamlit as st

from strategy_engine import MovingAverageCrossStrategy
from backtest_engine import run_backtest
from dashboard_common import to_display_tz, KLINE_INTERVAL_OPTIONS, fetch_historical_df, CHART_SYMBOL

st.set_page_config(page_title="均線交叉策略比較", layout="wide")

st.title("均線交叉策略比較")
st.caption("自動跑多組均線交叉參數（含新增的MA10），比較哪一組在這段歷史資料裡表現比較好")
st.warning(
    "⚠️ 這是根據歷史資料的模擬結果，不代表未來績效，也不保證同樣的參數未來會有一樣的表現"
    "（常見的「過度配適」風險：挑出來的最佳組合可能只是剛好適合這段特定歷史區間）。"
    "槓桿交易風險極高，可能損失全部本金，僅供研究／策略觀察參考，不構成投資建議，機器人"
    "實際下單不受這裡的設定影響。"
)

# 均線交叉組合：(快線週期, 慢線週期)，MovingAverageCrossStrategy 本來就吃任意週期，
# 這裡只是列出幾組常見組合讓使用者可以自動批次比較
MA_CROSS_COMBOS = {
    "MA5 / MA10": (5, 10),
    "MA5 / MA20": (5, 20),
    "MA10 / MA20": (10, 20),
}

with st.form("ma_compare_form"):
    c1, c2, c3 = st.columns(3)
    capital = c1.number_input("投入資金 (USDT)", min_value=10.0, value=1000.0, step=100.0)
    leverage = c2.number_input(
        "槓桿倍數", min_value=1.0, max_value=125.0, value=1.0, step=1.0,
        help="機器人實際只用現貨、沒有真的開槓桿，這裡只是「假設用這個倍數交易」的試算",
    )
    interval_label = c3.selectbox("K線週期", list(KLINE_INTERVAL_OPTIONS.keys()), index=2)

    c4, c5 = st.columns(2)
    start = c4.date_input("開始日期", value=_dt.date.today() - _dt.timedelta(days=90))
    end = c5.date_input("結束日期", value=_dt.date.today())

    st.caption("選擇要比較的均線交叉組合（可複選，至少選一組）")
    combo_labels = list(MA_CROSS_COMBOS.keys())
    combo_cols = st.columns(len(combo_labels))
    combo_checks = {}
    for col, label in zip(combo_cols, combo_labels):
        combo_checks[label] = col.checkbox(label, value=True)

    c6, c7 = st.columns(2)
    apply_fee = c6.checkbox("計入手續費（約0.1%/次，模擬幣安現貨費率）", value=True)
    simulate_liq = c7.checkbox("模擬爆倉（反向波動超過本金時強制平倉、本金歸零）", value=True)

    submitted = st.form_submit_button("自動比較")

if submitted:
    selected_combos = [label for label, checked in combo_checks.items() if checked]
    if start > end:
        st.error("開始日期不能晚於結束日期")
    elif not selected_combos:
        st.error("至少要選一組均線交叉組合")
    else:
        interval = KLINE_INTERVAL_OPTIONS[interval_label]
        start_str = start.isoformat()
        end_str = (end + _dt.timedelta(days=1)).isoformat()
        with st.spinner(f"用 {start_str} ~ {end.isoformat()} 的K線資料逐組回測中..."):
            try:
                df = fetch_historical_df(CHART_SYMBOL, interval, start_str, end_str)
                if df.empty:
                    st.warning("這段期間查不到任何K線資料，請確認日期範圍或K線週期")
                else:
                    rows = []
                    equity_curves = {}
                    for label in selected_combos:
                        fast, slow = MA_CROSS_COMBOS[label]
                        strat = MovingAverageCrossStrategy(fast_window=fast, slow_window=slow)
                        result = run_backtest(
                            df,
                            strat,
                            initial_capital=capital,
                            leverage=leverage,
                            apply_fee=apply_fee,
                            simulate_liquidation=simulate_liq,
                        )
                        trade_count = len(result.trades)
                        win_rate = (result.win_count / trade_count * 100) if trade_count else None
                        rows.append(
                            {
                                "均線組合": label,
                                "總報酬率": result.total_return_pct,
                                "最終本金": result.final_capital,
                                "交易次數": trade_count,
                                "勝率": win_rate,
                                "最大回撤": result.max_drawdown_pct,
                                "曾經爆倉": "是" if result.liquidated else "否",
                            }
                        )
                        equity_curves[label] = result.equity_curve

                    compare_df = pd.DataFrame(rows).sort_values(
                        "總報酬率", ascending=False
                    ).reset_index(drop=True)

                    # 把每組的權益曲線對齊在同一個時間軸上，方便疊圖比較
                    equity_df = pd.concat(equity_curves, axis=1)
                    equity_df.columns = list(equity_curves.keys())
                    equity_df = equity_df.sort_index().ffill()
                    equity_df.index = to_display_tz(equity_df.index)

                    st.session_state["ma_compare_df"] = compare_df
                    st.session_state["ma_compare_equity"] = equity_df
                    st.session_state["ma_compare_label"] = (
                        f"{start_str} ~ {end.isoformat()}（{interval_label}，共 {len(df)} 根K線）"
                    )
            except ValueError as e:
                st.error(f"輸入有誤：{e}")
            except Exception as e:
                st.error(f"比較失敗：{e}")

compare_df = st.session_state.get("ma_compare_df")
if compare_df is not None and not compare_df.empty:
    st.caption(f"比較區間：{st.session_state.get('ma_compare_label', '')}")

    best = compare_df.iloc[0]
    st.success(
        f"🏆 這段區間表現最好的組合：**{best['均線組合']}**"
        f"（總報酬率 {best['總報酬率']:+.2f}%，交易次數 {int(best['交易次數'])} 次，"
        f"最大回撤 {best['最大回撤']:.2f}%）"
    )

    st.dataframe(
        compare_df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "總報酬率": st.column_config.NumberColumn(format="%+.2f%%"),
            "最終本金": st.column_config.NumberColumn(format="%,.0f"),
            "勝率": st.column_config.NumberColumn(format="%.1f%%"),
            "最大回撤": st.column_config.NumberColumn(format="%.2f%%"),
        },
    )

    equity_df = st.session_state.get("ma_compare_equity")
    if equity_df is not None and not equity_df.empty:
        st.markdown("#### 各組合權益曲線比較")
        st.line_chart(equity_df, height=350)

    st.caption(
        "⚠️ 表現最好不代表這組參數最適合未來使用——歷史資料回測有「過度配適」的風險，"
        "建議換一段時間區間再驗證一次，或先用 DRY_RUN 觀察一段時間再考慮實際套用到 bot_config.py。"
    )
else:
    st.info("設定投入資金、槓桿倍數、時間區間，勾選要比較的均線組合後按「自動比較」")
