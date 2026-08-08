"""
策略獲利試算（回測損益試算，子頁面）

從首頁 (dashboard.py) 搬過來的區塊，畫圖/抓資料共用邏輯都在 dashboard_common.py，
不會各自長出兩份幾乎一樣的邏輯。

輸入本金/槓桿/策略/時間區間，試算損益，並把「該區間K線圖」畫出來、把策略模擬出的
進出場點標在圖上（跟真實交易紀錄的買賣點分開，避免混淆）。

原本這個頁面跟「歷史K線查詢」放在同一個子頁面上下排列，後來拆成兩個獨立的子頁面
（各自一個側邊欄分頁），避免兩個功能擠在同一頁、要一直往下滑才看得到獲利試算的內容。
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

st.set_page_config(page_title="策略獲利試算", layout="wide")

db = TradeLogDB()

st.title("策略獲利試算")

with st.sidebar:
    st.header("圖表顯示設定")
    show_squeeze = st.checkbox("顯示 Squeeze Momentum 指標", value=True, key="bt_show_squeeze")
    show_kd = st.checkbox("顯示 KD 指標", value=True, key="bt_show_kd")
    show_ma100 = st.checkbox("顯示 MA100（純參考線）", value=False, key="bt_show_ma100")
    show_ma200 = st.checkbox("顯示 MA200（純參考線）", value=False, key="bt_show_ma200")
    st.caption("這裡的顯示設定跟首頁、其他子頁面是分開的，各頁互不影響")

st.caption("輸入投入資金、槓桿倍數、要試算的策略跟時間區間，用歷史K線重播該策略當時會出的訊號，估算損益")
st.warning(
    "⚠️ 這是根據歷史資料的模擬結果，不代表未來績效；槓桿交易風險極高，可能損失全部本金。"
    "以下計算只做多單、每次都用當下本金 × 槓桿倍數當部位金額（滾動複利），並模擬幣安現貨手續費，"
    "純粹是策略觀察／研究用的參考工具，不構成投資建議，機器人實際下單完全不受這裡的設定影響（仍是"
    "Testnet 現貨 dry-run）。"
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
    # 註：「長期均線趨勢（MA50上升就進場）」已從這個下拉選單移除（使用者要求取消）。
    # strategy_engine.LongMATrendStrategy 這個類別本身沒有刪除，之後要重新開放的話，
    # 把 `from strategy_engine import LongMATrendStrategy` 加回最上面的 import，
    # 再把下面這個鍵值對加回來即可：
    #   "長期均線趨勢（MA50上升就進場）": (
    #       "long_ma_trend",
    #       lambda: LongMATrendStrategy(ma_period=cfg.LONG_MA_TREND_PERIOD),
    #   ),
}


def _build_backtest_export_csv(result, settings_snapshot: dict, range_label: str) -> bytes:
    """把這次試算的「策略條件」＋「績效摘要」＋「交易明細」組成一份CSV（三個區塊用空行
    跟===標題分隔，Excel/Numbers打開仍是同一份檔案，只是欄位數不同段落不一樣）。用
    utf-8-sig編碼（帶BOM），讓中文欄位在Excel裡不會變亂碼。"""
    buf = io.StringIO()
    buf.write("策略獲利試算（回測損益試算）匯出檔\n")
    buf.write(f"試算區間,{range_label}\n")
    buf.write(f"匯出時間 ({cfg.DISPLAY_TIMEZONE}),{to_display_tz(pd.DatetimeIndex([pd.Timestamp.utcnow()]))[0].strftime('%Y-%m-%d %H:%M:%S')}\n")
    buf.write("\n")

    buf.write("=== 策略條件 ===\n")
    settings_df = pd.DataFrame(
        [{"項目": k, "設定值": v} for k, v in settings_snapshot.items()]
    )
    buf.write(settings_df.to_csv(index=False))
    buf.write(
        "備註,此表只列出畫面上目前可勾選的選項；backtest_engine.run_backtest() 另外還有"
        "八個已從畫面移除但引擎仍支援的選項（KD黃金交叉進場／收盤價高於MA5及MA20且K>D進場／"
        "MA20下降趨勢不進場／MA20下降斜率不進場／盤中最低價跌破MA5及MA20提早出場／"
        "KD死叉提早出場／MA5MA20長期均線多頭排列進場濾網／分批進場與分批獲利了結），"
        "本次試算固定關閉，沒有使用到，詳見架構文件7.8節\n"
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
        # 有開啟「分批入場」時，「本次前本金」／「本次後本金」代表的是全部本金（含閒置
        # 資金），另外多帶出「本次進場資金」欄位（＝invested_capital）才看得出這筆交易
        # 實際投入了多少；沒開啟時這欄跟「本次前本金」相等，不列出來避免CSV多餘欄位
        show_invested_capital_col = settings_snapshot.get("資金控管-啟用分批入場") == "是"
        detail_rows = []
        for t in result.trades:
            row = {
                "進場時間": t.entry_time,
                "進場價": round(t.entry_price, 2),
                "進場原因": t.entry_reason,
                "出場時間": t.exit_time,
                "出場價": round(t.exit_price, 2),
                "出場原因": t.exit_reason,
                "本次前本金": round(t.capital_before, 2),
            }
            if show_invested_capital_col:
                row["本次進場資金"] = round(t.invested_capital, 2)
            row.update(
                {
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
            detail_rows.append(row)
        detail_df = pd.DataFrame(detail_rows)
        # CSV是給人事後匯出分析用的，保留完整日期＋時間（不像畫面上的表格只顯示到日），
        # 資訊比畫面上更完整
        detail_df["進場時間"] = to_display_tz(detail_df["進場時間"]).dt.strftime("%Y-%m-%d %H:%M:%S")
        detail_df["出場時間"] = to_display_tz(detail_df["出場時間"]).dt.strftime("%Y-%m-%d %H:%M:%S")
        detail_df["最大回撤時間"] = to_display_tz(detail_df["最大回撤時間"]).dt.strftime("%Y-%m-%d %H:%M:%S")
        buf.write(detail_df.to_csv(index=False))
    else:
        buf.write("這段區間策略沒有出現任何進出場訊號，沒有交易紀錄\n")

    return buf.getvalue().encode("utf-8-sig")


with st.form("backtest_form"):
    bt_symbol_label = st.selectbox(
        "交易對", list(SUPPORTED_SYMBOLS.keys()), index=0, key="bt_symbol_select",
        help="只影響這個回測工具試算用哪個幣種的歷史K線，機器人實際下單的交易對固定"
        "是bot_config.SYMBOL（BTCUSDT），不受這裡影響。",
    )
    bt_symbol = SUPPORTED_SYMBOLS[bt_symbol_label]

    bt_col1, bt_col2, bt_col3 = st.columns(3)
    bt_capital = bt_col1.number_input(
        "投入資金 (USDT)", min_value=10.0, value=200000.0, step=100.0
    )
    bt_leverage = bt_col2.number_input(
        "槓桿倍數", min_value=1.0, max_value=125.0, value=10.0, step=1.0,
        help="機器人實際只用現貨、沒有真的開槓桿，這裡只是「假設用這個倍數交易」的試算",
    )
    bt_strategy_label = bt_col3.selectbox("策略", list(BACKTEST_STRATEGY_OPTIONS.keys()))

    bt_col4, bt_col5, bt_col6 = st.columns(3)
    bt_start = bt_col4.date_input(
        "開始日期", value=_dt.date(2018, 6, 1), key="bt_start_date"
    )
    bt_end = bt_col5.date_input("結束日期", value=_dt.date.today(), key="bt_end_date")
    bt_interval_label = bt_col6.selectbox(
        "K線週期", list(KLINE_INTERVAL_OPTIONS.keys()), index=4, key="bt_interval_select"
    )

    bt_col7, bt_col8 = st.columns(2)
    bt_apply_fee = bt_col7.checkbox("計入手續費（約0.1%/次，模擬幣安現貨費率）", value=True)
    bt_simulate_liq = bt_col8.checkbox("模擬爆倉（反向波動超過本金時強制平倉、本金歸零）", value=True)

    # 註：「倉位設定（分批進場／分批出場）」整個區塊（啟用分批進場／啟用分批獲利了結，
    # 及各自的比例／漲幅門檻輸入框）已從畫面拿掉（使用者要求先關掉）。
    # backtest_engine.run_backtest() 的 enable_scaled_entry / scaled_entry_pct_1 /
    # scaled_entry_rise_pct_2 / scaled_entry_pct_2 / scaled_entry_rise_pct_3 /
    # enable_scaled_exit / scaled_exit_rise_pct_1 / scaled_exit_pct_1 /
    # scaled_exit_rise_pct_2 / scaled_exit_pct_2 / scaled_exit_rise_pct_3 這些參數跟
    # 完整邏輯都還在、沒有刪除，下面呼叫 run_backtest() 時固定傳 False／預設值不啟用。
    # 交易明細表/CSV的「進場批數」「出場批數」欄位也還在，關閉時就是固定顯示1（跟舊版
    # 單筆全額進出場行為一致）。未來要重新開放，把上面這個區塊的UI程式碼加回來即可
    # （寫法可參考本檔案的Git歷史或架構文件），不用重新設計或重新實作算法／驗證邏輯。
    # 完整說明見 幣安自動交易系統_架構設計.md 7.8節「已從畫面移除但引擎仍支援的選項」。

    # 註：「依波動度動態調整槓桿」的checkbox已從畫面拿掉（使用者要求取消）。
    # backtest_engine.run_backtest() 的 enable_volatility_based_leverage（以及
    # volatility_leverage_atr_period / volatility_leverage_low_vol_pct /
    # volatility_leverage_high_vol_pct / volatility_leverage_min_leverage）參數跟
    # 邏輯都還在，下面呼叫 run_backtest() 時固定傳 False／預設值不啟用。完整說明見
    # 幣安自動交易系統_架構設計.md 7.8節「已從畫面移除但引擎仍支援的選項」。

    st.markdown("##### 資金控管")
    bt_capital_col1, bt_capital_col2 = st.columns([2, 1])
    bt_enable_partial_capital = bt_capital_col1.checkbox(
        "啟用分批入場：每次進場只動用本金的固定比例（平倉/爆倉後自動重新平衡）",
        value=False,
        help=(
            "開啟後，每次進場不再拿「目前全部本金」當這筆交易的規劃金額基礎，改成"
            "只拿目前全部本金的右側比例出來投入，其餘閒置著不動用。這筆交易完全平倉"
            "時（不管是正常出場、固定停損、還是爆倉），把「這筆交易實際投入部分的"
            "結算結果」（獲利、虧損、或爆倉時只有投入的那部分歸零）＋「一直閒置沒動用"
            "的資金」加總，變成新的「全部本金」；下一次訊號出現時，再重新拿新的全部"
            "本金的這個比例投入——例如預計啟動資金20萬、比例設20%，第一筆只投入4萬"
            "（16萬閒置），如果這筆爆倉，帳戶剩下16萬（不是歸零），下次訊號出現時"
            "再投入16萬的20%＝3.2萬；如果這筆是獲利平倉，下次訊號出現時，本金會重新"
            "平衡成「16萬閒置＋這筆的結算金額（含獲利）」，再依比例投入。用意：現有"
            "引擎預設每次都是全額投入，一旦某一筆爆倉，整個帳戶就直接歸零、之後都只是"
            "「訊號本來還會怎麼進出場」的參考記錄，不是真的有資金在交易；開啟這個選項"
            "後，爆倉只會讓「這一筆投入的部分」歸零，其餘閒置資金會保留下來繼續交易，"
            "是更貼近真實資金控管（部位大小控制）的做法，代價是複利成長速度會變慢"
            "（因為每次都只有部分本金在滾動複利）。**注意**：這跟已經從畫面移除但引擎"
            "仍支援的「分批進場」（`enable_scaled_entry`，同一筆交易內依價格上漲分批"
            "加碼）是完全不同的機制、可以同時開啟——「分批進場」決定這筆交易投入的"
            "金額要不要再拆成多批買，這個選項決定「這筆交易一開始要投入全部本金的"
            "多少比例」，管的是不同層次的資金分配，不會互相衝突。交易明細表跟CSV的"
            "「本次前本金」「本次後本金」欄位，開啟這個選項後代表的是「全部本金」"
            "（含閒置資金），不是只有投入的那一部分；「損益」「損益%」欄位則仍然是"
            "「這筆交易實際投入部分」的損益，不會被閒置資金稀釋。"
        ),
    )
    bt_entry_capital_pct = bt_capital_col2.number_input(
        "動用本金比例 (%)",
        min_value=0.1,
        max_value=100.0,
        value=20.0,
        step=5.0,
        help="每次進場動用「目前全部本金」的這個比例，只在左側checkbox開啟時生效，預設20。",
    )

    # 註：這裡原本有一組「訊號過濾」的checkbox+number_input（啟用第N次訊號才進場，
    # enable_signal_count_entry_filter/signal_count_entry_threshold），使用者2026-08-06
    # 提出、實作完成後又決定「取消」，故從畫面拿掉。跟本頁其他soft removal的做法一樣，
    # backtest_engine.run_backtest() 裡對應的功能完整保留（enable_signal_count_entry_filter
    # 預設False，不影響任何既有行為），只是移除UI入口；如果之後要恢復，把上面這組
    # checkbox+number_input（連同下面run_backtest()呼叫跟CSV設定快照裡對應的兩行）
    # 加回來即可，不需要重新設計，詳見架構文件變更記錄。

    st.markdown("##### 進場選項")

    # 註：這個表單原本還有「KD黃金交叉進場」「收盤價高於MA5及MA20並且K>D就進場」
    # 「MA20呈現下降趨勢就不進場」「MA20下降斜率超過設定角度就不進場」「盤中最低價跌破
    # MA5及MA20就提早出場」「KD指標皆在80以上發生死叉訊號即平倉出場」「長期均線本身也要
    # 是上升趨勢」七個選項，使用者要求只留下實際有勾選在用的選項、其餘從畫面拿掉（避免
    # 表單太長）。這些選項在 backtest_engine.run_backtest() 裡的參數跟邏輯都還在、沒有
    # 刪除，只是這裡固定傳 False／預設值不啟用，未來如果要重新開放，直接把對應的
    # checkbox/number_input 加回來、改傳對應的變數即可，不用重新設計或重新實作算法。
    # 完整名單跟原因見 幣安自動交易系統_架構設計.md 7.8節「已從畫面移除但引擎仍支援的選項」。

    bt_require_ma_confirm = st.checkbox(
        "進場時收盤價必須高於MA5及MA20（多一層趨勢確認）",
        value=True,
        help=(
            "策略本身發出進場訊號時，額外要求「收盤價同時高於MA5與MA20」才真的進場，"
            "沒站上兩條均線就先不進場，等下一次訊號再確認。只影響策略訊號進場。"
        ),
    )

    bt_entry_squeeze_col1, bt_entry_squeeze_col2 = st.columns([2, 1])
    bt_enter_ma5_red_to_maroon_kd = bt_entry_squeeze_col1.checkbox(
        "收盤價高於MA5＋Squeeze亮紅轉黑＋K>D 就進場（提早進場測試用）",
        value=True,
        help=(
            "空手時只要「收盤價高於MA5」「Squeeze Momentum動能柱由亮紅（red，空頭動能"
            "持續加速）轉成黑紅（maroon，空頭動能還是負的，但開始減弱）且轉換那一根的"
            "動能值夠負（右側動能門檻，原始尺度，預設-10000，代表跌深反彈）」「K值大於D值」四個"
            "條件同時成立，就直接以收盤價進場，不用等策略本身的進場訊號。跟策略本身的"
            "進場訊號、其他進場規則都是互相獨立的路徑，哪個先觸發用哪個；**但如果左邊"
            "「進場時收盤價必須高於長期均線」有勾選，這個規則也會一併受它限制**（跟其他"
            "額外進場規則不共用這個濾網不一樣，是特別要求的）。用意是比原生均線交叉訊號"
            "更早進場：均線交叉通常要等漲勢確立一段才觸發，這個規則改看「下跌動能剛開始"
            "減弱」，試圖在底部反轉的更早期就進場；代價是比較敏感，容易在下跌途中的短暫"
            "反彈被雜訊誤觸發（動能減弱不代表真的止跌，可能只是跌勢中的暫歇），實際效果"
            "建議先用歷史區間試算比較看看。"
        ),
    )
    bt_enter_squeeze_max_val = bt_entry_squeeze_col2.number_input(
        "動能門檻",
        min_value=-100000000.0,
        max_value=0.0,
        value=-10000.0,
        step=1000.0,
        key="bt_enter_squeeze_max_val",
        help=(
            "亮紅轉黑紅那一根的動能值（原始尺度，直接對照K線圖卡跟Squeeze面板上"
            "「動能(val)」顯示的數字）要小於等於這個門檻（也就是至少要負到這個程度）"
            "才會觸發進場，避免淺跌的小拉回也誤觸發，預設-10000（代表跌深反彈）。"
            "調得更負（例如-20000）＝只在跌更深時才進場（訊號變少但更確定是深跌反彈）；"
            "調得比較不負（甚至0）＝訊號變多但可能被淺跌誤觸發。注意動能數值的量級"
            "跟幣價高低有關，可以先參考圖卡上「動能(val)」實際數值範圍再決定門檻。"
        ),
    )

    bt_long_ma_col1, bt_long_ma_col2 = st.columns([2, 1])
    bt_require_long_ma = bt_long_ma_col1.checkbox(
        "進場時收盤價必須高於長期均線（過濾熊市反彈假突破）",
        value=True,
        help=(
            "策略本身發出進場訊號時，還要額外確認「收盤價高於右側設定週期的長期均線」"
            "才會真的進場，否則這根先不進場。用意：MA5/MA20黃金交叉發生那一根，MA20"
            "常常剛好已經走平或轉向上翻（上面兩個MA20濾網因此攔不到），但大盤可能還在"
            "更長期的空頭趨勢裡，這種反彈進場容易被後續下跌打到，多看一條長期均線可以"
            "過濾掉這種情況。只影響策略訊號進場，可以跟其他進場過濾條件同時開啟"
            "（全部條件都要滿足才會進場）。"
        ),
    )
    bt_long_ma_period = bt_long_ma_col2.number_input(
        "長期均線週期", min_value=2, max_value=500, value=50, step=10,
        help="長期均線用幾根K棒的收盤價算平均，預設50，只在左側checkbox開啟時生效。",
    )

    bt_enable_long_ma_watch = st.checkbox(
        "訊號被「收盤價須高於長期均線」擋下時，先觀察，等站上長期均線再補進場",
        value=False,
        help=(
            "只在上面「進場時收盤價必須高於長期均線」有勾選時才有意義。開啟後，策略"
            "發出BUY訊號、但當下收盤價還沒站上長期均線、是唯一擋下這次進場的原因時"
            "（其他有開啟的進場過濾條件都已經通過，只差這一個），不會直接放棄這次"
            "訊號，而是先發出觀察訊號、進入「觀察中」狀態，之後每一根K棒持續追蹤，"
            "等到某一根收盤價真的站上長期均線那一刻，才用那一根的收盤價補進場——"
            "進場價會因此比訊號發出當下的價格高。範圍刻意只限定在「收盤價須高於"
            "長期均線」這一個濾網：如果同一次訊號同時被其他濾網（例如「收盤價須高於"
            "MA5及MA20」）擋下，不會進入觀察狀態，直接放棄這次訊號、行為維持原樣。"
            "觀察期間若策略又發出SELL訊號，取消這次觀察，要等下一次策略重新發出BUY"
            "才會重新開始觀察；觀察沒有時間上限。用意：策略本身的進場是「事件觸發」"
            "（均線交叉），如果剛好大盤還在長期均線之下被擋下，之後即使價格站回"
            "長期均線，也不會再有新的交叉事件觸發進場，等於整段後續行情都錯過；這個"
            "選項讓「濾網擋下」不等於「整段行情都沒機會進場」。**注意**：跟下面"
            "「策略買進訊號先觀察，等多頭排列＋三均線都轉為上升趨勢才真正進場」是"
            "互相獨立的選項，若下面那個有開啟，會完全取代這裡描述的效果，這個選項"
            "不會生效，不建議兩個同時開啟。"
        ),
    )

    # 註：「進場時MA5、MA20、長期均線必須呈多頭排列（MA5>MA20>長期均線）」checkbox已從
    # 畫面拿掉（使用者要求先關掉）。backtest_engine.run_backtest() 的
    # require_ma_bullish_alignment_to_enter 參數跟邏輯都還在，下面呼叫 run_backtest()
    # 時固定傳 False 不啟用。完整說明見 幣安自動交易系統_架構設計.md 7.8節
    # 「已從畫面移除但引擎仍支援的選項」。

    bt_pending_col1, bt_pending_col2, bt_pending_col3 = st.columns([2, 1, 1])
    bt_enable_pending_confirmation = bt_pending_col1.checkbox(
        "策略買進訊號先觀察，等多頭排列＋三均線都轉為上升趨勢才真正進場",
        value=False,
        help=(
            "開啟後，策略發出BUY訊號時不會馬上進場，而是先進入「觀察中」狀態，之後"
            "每一根K棒持續追蹤（不限定只看發出訊號那一根），只要「MA5 > MA20 > 長期"
            "均線（多頭排列）且三條均線各自都確認轉為上升趨勢」成立，就用那一根的"
            "收盤價進場——可能是訊號發出後很多根之後才觸發，進場價也會因此比訊號"
            "發出當下的價格高不少，是刻意的取捨：用「進場價較差、但趨勢更確定」換"
            "「進場價較好、但可能只是假突破」。觀察期間若策略又發出SELL訊號，視為"
            "原本那次BUY訊號已經失效，取消這次觀察，要等下一次策略重新發出BUY才會"
            "重新開始觀察；觀察沒有時間上限，會一直等到條件成立或被取消為止。"
            "**注意**：開啟這個選項時，會完全取代上面「收盤價須高於MA5及MA20」"
            "「收盤價須高於長期均線」這兩個濾網對「策略訊號」這條路徑的效果（勾了"
            "也不會生效，因為判斷方式完全不同——那兩個是訊號發出當下的即時判斷，這個"
            "是訊號發出後持續追蹤），只影響策略本身的進場訊號，額外進場規則（Squeeze"
            "亮紅轉黑紅那條）不受影響。"
        ),
    )
    bt_pending_lookback = bt_pending_col2.number_input(
        "均線回看根數",
        min_value=1,
        max_value=200,
        value=5,
        step=1,
        key="bt_pending_lookback",
        help="判斷三條均線是否都轉為上升趨勢時，跟幾根之前的均線值比較，預設5。",
    )
    bt_pending_min_rise_pct = bt_pending_col3.number_input(
        "最小漲幅(%)",
        min_value=0.0,
        max_value=100.0,
        value=1.5,
        step=0.5,
        key="bt_pending_min_rise_pct",
        help=(
            "三條均線現在的值都要比左邊回看根數之前至少高這個百分比，才算「真的轉為"
            "上升」，預設1.5。"
        ),
    )

    st.markdown("##### 出場選項")

    bt_stop_loss_col1, bt_stop_loss_col2 = st.columns([2, 1])
    bt_exit_fixed_stop_loss = bt_stop_loss_col1.checkbox(
        "虧損達到設定百分比就無條件停損出場",
        value=True,
        help=(
            "持倉中只要「這根K棒的最低價換算成槓桿後的本金虧損幅度」達到右側設定的"
            "百分比，不管任何出場訊號有沒有出現、也不用等真的爆倉，就直接停損出場，"
            "鎖住這筆交易的最大虧損上限。用最低價判斷（比收盤更保守、更早反應），"
            "優先權是所有出場規則裡最高的——比其他所有出場規則、甚至模擬爆倉檢查都"
            "更早檢查（只要百分比設得比槓桿對應的爆倉跌幅小，一定會先停損、不會真的"
            "爆到本金歸零）。跟其他出場規則是互相獨立的路徑，可以同時開啟，不影響"
            "進不進場的判斷。**注意**：門檻設太低（例如10%以內）容易被正常的價格"
            "波動誤觸發、反而拖累績效——建議先參考下方交易明細表的「持倉最大回撤」"
            "欄位，看看歷史上實際的回撤幅度分布，再決定門檻要設多少，不要照抄固定"
            "數字。"
        ),
    )
    bt_stop_loss_pct = bt_stop_loss_col2.number_input(
        "停損百分比 (%)",
        min_value=0.1,
        max_value=99.9,
        value=30.0,
        step=1.0,
        help=(
            "是「本金虧損的百分比」（已經把槓桿算進去了，不是價格本身的跌幅），預設30。"
            "換算成價格跌幅是「停損百分比 ÷ 100 ÷ 槓桿倍數」（例如10倍槓桿、停損30%，"
            "代表價格只要跌3%就會觸發）。"
        ),
    )

    bt_sqz_stop_loss_col1, bt_sqz_stop_loss_col2 = st.columns([2, 1])
    bt_enable_squeeze_entry_wider_stop_loss = bt_sqz_stop_loss_col1.checkbox(
        "「收盤價高於MA5＋Squeeze亮紅轉黑＋K>D」進場的部位，改用右側獨立的停損百分比",
        value=False,
        help=(
            "開啟後（只在左上「虧損達到設定百分比就無條件停損出場」也勾選時才有意義），"
            "只有這筆交易是被上面「收盤價高於MA5＋Squeeze亮紅轉黑＋K>D 就進場」這條額外"
            "進場規則觸發的，停損才改用右側這個獨立的百分比，不受左邊「停損百分比」"
            "影響；其他所有進場路徑（策略本身訊號、長期均線觀察補進場、停損/爆倉後歸隊"
            "補進場…）觸發的部位完全不受影響，繼續用左邊的停損百分比。用意：這條進場"
            "規則本來就是設計成「動能剛開始減弱就提早進場」，比較敏感、容易在下跌途中的"
            "短暫反彈被雜訊誤觸發（見這條規則自己的說明），如果跟其他進場路徑共用同一個"
            "（通常比較緊的）停損百分比，容易出現「進場-馬上被停損-再進場-再被停損」的"
            "連續洗損，尤其容易發生在真正的大波段行情啟動前的震盪整理階段，本金會因為"
            "反覆小額停損快速流失；開啟這個選項、右側設一個比較寬鬆的百分比，可以只讓這條"
            "路徑多一點空間度過短暫雜訊，不影響其他進場路徑原本的停損保護。"
        ),
    )
    bt_squeeze_entry_stop_loss_pct = bt_sqz_stop_loss_col2.number_input(
        "Squeeze早進場停損百分比 (%)",
        min_value=0.1,
        max_value=99.9,
        value=50.0,
        step=1.0,
        help=(
            "定義跟左邊「停損百分比」完全一樣（本金虧損的百分比，已經把槓桿算進去），"
            "只在左側checkbox開啟時、且這筆交易是被Squeeze早進場規則觸發時才生效，"
            "預設50（比一般停損寬鬆，給這條敏感訊號多一點緩衝空間）。"
        ),
    )

    bt_sqz_exit_col1, bt_sqz_exit_col2 = st.columns([2, 1])
    bt_exit_squeeze_lime_to_green = bt_sqz_exit_col1.checkbox(
        "Squeeze Momentum動能柱由亮綠轉黑綠就提早出場（逃頂用）",
        value=True,
        help=(
            "持倉中只要Squeeze Momentum動能柱顏色從亮綠（lime，動能正且持續加速）轉成"
            "黑綠（green，動能還是正的，但開始減弱），且轉換那根的動能值大於等於右側門檻，"
            "不用等動能真的翻負、也不用等策略本身的出場訊號，就直接以收盤價提早平倉。用意"
            "是逃頂：等動能真的翻負（例如KD死叉、收盤價跌破均線）通常已經跌了一段，這個"
            "規則改成「漲的力道剛開始變弱」就先出場，反應比其他收盤價類的出場規則都早，"
            "優先權僅次於「盤中最低價跌破MA5及MA20」；代價是可能提早出場、少賺後面動能又"
            "重新加速的部分。跟其他出場規則是獨立路徑，可以同時開啟，哪個先觸發用哪個。"
            "Squeeze Momentum算法跟儀表板Squeeze面板一致。"
        ),
    )
    bt_sqz_exit_min_val = bt_sqz_exit_col2.number_input(
        "動能門檻",
        min_value=0.0,
        value=15000.0,
        step=1000.0,
        key="bt_sqz_exit_min_val",
        help=(
            "亮綠轉黑綠那一根的動能值（原始尺度，直接對照K線圖卡跟Squeeze面板上"
            "「動能(val)」顯示的數字）要大於等於這個門檻才會觸發出場，避免動能在零附近"
            "小幅震盪（lime/green來回跳動）時太敏感、一直誤觸發。注意：動能數值的量級"
            "跟幣價高低有關（例如BTC這種數萬美元的幣，動能常態就在幾千到幾萬之間），"
            "可以先參考圖卡上「動能(val)」實際數值範圍再決定門檻，不要照抄別的幣種或"
            "K線週期的門檻。調高＝訊號變少但比較不敏感；調低（甚至設0）＝訊號變多但"
            "可能被雜訊誤觸發。預設15000。"
        ),
    )

    bt_exit_below_ma = st.checkbox(
        "收盤價跌破MA5及MA20就提早平倉",
        value=True,
        help=(
            "持倉中只要收盤價同時跌破MA5與MA20，不用等策略本身的出場訊號，"
            "就直接以收盤價提早平倉。跟策略本身的出場訊號是獨立路徑，哪個先觸發用哪個。"
        ),
    )

    bt_reentry_col1, bt_reentry_col2, bt_reentry_col3 = st.columns([2, 1, 1])
    bt_enable_stoploss_reentry = bt_reentry_col1.checkbox(
        "停損出場後，站回停損價且長期均線轉為上升才補進場（防呆用）",
        value=True,
        help=(
            "空手時，只有在「上一筆交易明確是被上面『虧損達到設定百分比就無條件停損"
            "出場』這條規則出場的」（其他任何出場原因，包括策略本身訊號、Squeeze逃頂、"
            "跌破MA5/MA20，都不會啟用這條規則），且「收盤價已經漲回當初那次停損的出場"
            "價之上」，且「長期均線本身也確認轉為上升趨勢」三個條件同時成立，才會補"
            "進場。用意：策略本身的進場路徑都是事件觸發（均線交叉、動能轉換），一旦被"
            "停損甩出去後，如果後續行情延續原方向但沒有再觸發同一種事件，就會一路空手"
            "錯過整段後續漲幅；這條規則只在「明確被停損出場」這個情境補一個安全網，"
            "範圍刻意縮得很窄，不影響其他任何進出場判斷。**注意**：實測顯示如果把「長期"
            "均線需上升」這個條件套用到所有進場（而不是只用在這個窄範圍的補進場情境），"
            "反而會系統性擋掉每一段大行情最早、報酬率最高的那一段，所以刻意只用在這個"
            "特定情境，不是全域套用。"
        ),
    )
    bt_stoploss_reentry_lookback = bt_reentry_col2.number_input(
        "均線回看根數",
        min_value=1,
        max_value=200,
        value=5,
        step=1,
        help="判斷長期均線是否轉為上升趨勢時，跟幾根之前的均線值比較，預設5。",
    )
    bt_stoploss_reentry_min_rise_pct = bt_reentry_col3.number_input(
        "最小漲幅(%)",
        min_value=0.0,
        max_value=100.0,
        value=1.5,
        step=0.5,
        help=(
            "長期均線現在的值要比左邊回看根數之前至少高這個百分比，才算「真的轉為"
            "上升」，預設1.5。"
        ),
    )

    bt_liq_reentry_col1, bt_liq_reentry_col2, bt_liq_reentry_col3 = st.columns([2, 1, 1])
    bt_enable_liquidation_reentry = bt_liq_reentry_col1.checkbox(
        "爆倉後，站回爆倉價且長期均線轉為上升才補進場（防呆用）",
        value=False,
        help=(
            "空手時，只有在「上一筆交易明確是被爆倉出場的」（其他任何出場原因，包括"
            "策略本身訊號、固定停損、Squeeze逃頂、跌破MA5/MA20，都不會啟用這條規則，"
            "跟上面「停損後歸隊補進場」是互相獨立的兩個開關，各自只認自己對應的出場"
            "原因），且「收盤價已經漲回當初那次爆倉的出場價之上」，且「長期均線本身"
            "也確認轉為上升趨勢」三個條件同時成立，才會補進場。用意：爆倉後如果後續"
            "行情延續原方向但沒有再觸發同一種進場事件，就會一路空手錯過整段後續漲幅"
            "（例如先前爆倉後緊接著出現大波段行情卻沒有再進場）。**提醒**：如果沒有"
            "同時勾選下面「資金控管」的「啟用分批入場」，爆倉會讓整個帳戶本金歸零，"
            "這條規則觸發的補進場就只會是「僅供參考」（沒有真的資金）；要讓補進場是"
            "真實交易，建議搭配「啟用分批入場」一起使用。"
        ),
    )
    bt_liquidation_reentry_lookback = bt_liq_reentry_col2.number_input(
        "均線回看根數",
        min_value=1,
        max_value=200,
        value=5,
        step=1,
        help="判斷長期均線是否轉為上升趨勢時，跟幾根之前的均線值比較，預設5。",
        key="bt_liquidation_reentry_lookback",
    )
    bt_liquidation_reentry_min_rise_pct = bt_liq_reentry_col3.number_input(
        "最小漲幅(%)",
        min_value=0.0,
        max_value=100.0,
        value=1.5,
        step=0.5,
        help=(
            "長期均線現在的值要比左邊回看根數之前至少高這個百分比，才算「真的轉為"
            "上升」，預設1.5。"
        ),
        key="bt_liquidation_reentry_min_rise_pct",
    )

    bt_submitted = st.form_submit_button("試算獲利")

if bt_submitted:
    if bt_start > bt_end:
        st.error("開始日期不能晚於結束日期")
    else:
        bt_interval = KLINE_INTERVAL_OPTIONS[bt_interval_label]
        bt_start_str = bt_start.isoformat()
        bt_end_str = (bt_end + _dt.timedelta(days=1)).isoformat()
        with st.spinner(f"用 {bt_start_str} ~ {bt_end.isoformat()} 的K線資料試算中..."):
            try:
                bt_df = fetch_historical_df(bt_symbol, bt_interval, bt_start_str, bt_end_str)
                if bt_df.empty:
                    st.warning("這段期間查不到任何K線資料，請確認日期範圍或K線週期")
                else:
                    _, strategy_factory = BACKTEST_STRATEGY_OPTIONS[bt_strategy_label]
                    bt_result = run_backtest(
                        bt_df,
                        strategy_factory(),
                        initial_capital=bt_capital,
                        leverage=bt_leverage,
                        apply_fee=bt_apply_fee,
                        simulate_liquidation=bt_simulate_liq,
                        # 以下選項已從畫面拿掉（使用者只保留有在用的選項），固定傳
                        # False／預設值＝不啟用；引擎邏輯都還在，未來要重新開放的話把
                        # 對應的 checkbox/number_input 加回表單、改傳對應變數即可。
                        enable_volatility_based_leverage=False,
                        enter_on_kd_golden_cross=False,
                        kd_golden_cross_threshold=20.0,
                        enter_on_close_above_ma5_ma20_and_k_above_d=False,
                        enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d=bt_enter_ma5_red_to_maroon_kd,
                        squeeze_red_to_maroon_max_val=bt_enter_squeeze_max_val,
                        require_close_above_ma5_ma20_to_enter=bt_require_ma_confirm,
                        block_entry_when_ma20_downtrend=False,
                        block_entry_when_ma20_slope_below_deg=False,
                        ma20_slope_threshold_deg=5.0,
                        require_close_above_long_ma_to_enter=bt_require_long_ma,
                        long_ma_period=bt_long_ma_period,
                        enable_long_ma_watch_entry=bt_enable_long_ma_watch,
                        require_long_ma_rising_to_enter=False,
                        require_ma_bullish_alignment_to_enter=False,
                        exit_on_fixed_stop_loss_pct=bt_exit_fixed_stop_loss,
                        stop_loss_pct=bt_stop_loss_pct,
                        enable_squeeze_entry_wider_stop_loss=bt_enable_squeeze_entry_wider_stop_loss,
                        squeeze_entry_stop_loss_pct=bt_squeeze_entry_stop_loss_pct,
                        exit_on_intrabar_low_below_ma5_ma20=False,
                        exit_on_squeeze_lime_to_green=bt_exit_squeeze_lime_to_green,
                        squeeze_lime_to_green_min_val=bt_sqz_exit_min_val,
                        exit_on_close_below_ma5_ma20=bt_exit_below_ma,
                        exit_on_kd_death_cross_above_80=False,
                        enable_scaled_entry=False,
                        enable_scaled_exit=False,
                        enable_stoploss_reentry=bt_enable_stoploss_reentry,
                        stoploss_reentry_ma_lookback_bars=bt_stoploss_reentry_lookback,
                        stoploss_reentry_ma_min_rise_pct=bt_stoploss_reentry_min_rise_pct,
                        enable_liquidation_reentry=bt_enable_liquidation_reentry,
                        liquidation_reentry_ma_lookback_bars=bt_liquidation_reentry_lookback,
                        liquidation_reentry_ma_min_rise_pct=bt_liquidation_reentry_min_rise_pct,
                        enable_pending_confirmation_entry=bt_enable_pending_confirmation,
                        pending_confirmation_ma_lookback_bars=bt_pending_lookback,
                        pending_confirmation_ma_min_rise_pct=bt_pending_min_rise_pct,
                        enable_partial_capital_entry=bt_enable_partial_capital,
                        entry_capital_pct=bt_entry_capital_pct,
                    )
                    st.session_state["bt_result"] = bt_result
                    st.session_state["bt_kline_df"] = bt_df
                    # 記錄這次試算用的交易對，圖表區塊要用來決定畫買賣點/圖例的symbol名稱，
                    # 以及是不是要畫比特幣減半標記（非BTC交易對不畫，見下方render_kline_chart呼叫）
                    st.session_state["bt_symbol"] = bt_symbol
                    st.session_state["bt_range_label"] = (
                        f"{bt_start_str} ~ {bt_end.isoformat()}"
                        f"（{bt_symbol_label}，{bt_interval_label}，策略：{bt_strategy_label}，"
                        f"共 {len(bt_df)} 根K線）"
                    )
                    # 記錄長期均線設定，圖表區塊要用來決定要不要疊加這條線（供對照濾網用）。
                    # 「MA5/MA20/長期均線多頭排列」濾網已從畫面拿掉（見上方註解），現在只剩
                    # 「收盤價須高於長期均線」這個濾網會用到這條長期均線
                    st.session_state["bt_long_ma_period"] = (
                        bt_long_ma_period if bt_require_long_ma else None
                    )
                    # 給下面爆倉警語判斷文字要不要調整用：有沒有開啟分批入場，開啟時
                    # 爆倉只影響投入的那一部分，不是整個帳戶歸零，警語措辭要跟著調整
                    st.session_state["bt_enable_partial_capital"] = bt_enable_partial_capital
                    # 這次試算實際用的所有條件，存起來給下面的「下載CSV」按鈕用，讓匯出的
                    # 檔案裡看得到「這次績效是在什麼條件下跑出來的」，不只是單純的交易明細。
                    # 只記錄畫面上真的有的選項；已經從畫面拿掉、固定傳False的選項不列
                    # 進來（避免使用者誤以為那些也是有效設定），CSV裡另外會註明這件事。
                    st.session_state["bt_settings_snapshot"] = {
                        "交易對": bt_symbol_label,
                        "投入資金 (USDT)": bt_capital,
                        "槓桿倍數": bt_leverage,
                        "策略": bt_strategy_label,
                        "開始日期": bt_start.isoformat(),
                        "結束日期": bt_end.isoformat(),
                        "K線週期": bt_interval_label,
                        "計入手續費": "是" if bt_apply_fee else "否",
                        "模擬爆倉": "是" if bt_simulate_liq else "否",
                        "資金控管-啟用分批入場": "是" if bt_enable_partial_capital else "否",
                        "資金控管-動用本金比例": (
                            f"{bt_entry_capital_pct:.1f}%" if bt_enable_partial_capital else ""
                        ),
                        "進場-收盤價須高於MA5及MA20": "是" if bt_require_ma_confirm else "否",
                        "進場-收盤價高於MA5＋Squeeze亮紅轉黑＋K>D": (
                            "是" if bt_enter_ma5_red_to_maroon_kd else "否"
                        ),
                        "進場-該規則動能門檻": (
                            f"{bt_enter_squeeze_max_val:.0f}"
                            if bt_enter_ma5_red_to_maroon_kd
                            else ""
                        ),
                        "進場-收盤價須高於長期均線": "是" if bt_require_long_ma else "否",
                        "進場-長期均線週期": (
                            bt_long_ma_period if bt_require_long_ma else ""
                        ),
                        "進場-長期均線濾網擋下先觀察補進場": (
                            "是" if bt_enable_long_ma_watch else "否"
                        ),
                        "出場-虧損達到百分比就停損": "是" if bt_exit_fixed_stop_loss else "否",
                        "出場-停損百分比": (
                            f"{bt_stop_loss_pct:.1f}%" if bt_exit_fixed_stop_loss else ""
                        ),
                        "出場-Squeeze早進場改用獨立停損": (
                            "是" if bt_enable_squeeze_entry_wider_stop_loss else "否"
                        ),
                        "出場-Squeeze早進場停損百分比": (
                            f"{bt_squeeze_entry_stop_loss_pct:.1f}%"
                            if bt_enable_squeeze_entry_wider_stop_loss
                            else ""
                        ),
                        "出場-Squeeze動能亮綠翻黑提早出場": "是" if bt_exit_squeeze_lime_to_green else "否",
                        "出場-動能門檻": (
                            f"{bt_sqz_exit_min_val:.0f}"
                            if bt_exit_squeeze_lime_to_green
                            else ""
                        ),
                        "出場-收盤價跌破MA5及MA20提早平倉": "是" if bt_exit_below_ma else "否",
                        "補進場-停損後歸隊補進場": (
                            "是" if bt_enable_stoploss_reentry else "否"
                        ),
                        "補進場-均線回看根數": (
                            bt_stoploss_reentry_lookback if bt_enable_stoploss_reentry else ""
                        ),
                        "補進場-最小漲幅%": (
                            f"{bt_stoploss_reentry_min_rise_pct:.1f}%"
                            if bt_enable_stoploss_reentry
                            else ""
                        ),
                        "補進場-爆倉後歸隊補進場": (
                            "是" if bt_enable_liquidation_reentry else "否"
                        ),
                        "補進場-爆倉後均線回看根數": (
                            bt_liquidation_reentry_lookback
                            if bt_enable_liquidation_reentry
                            else ""
                        ),
                        "補進場-爆倉後最小漲幅%": (
                            f"{bt_liquidation_reentry_min_rise_pct:.1f}%"
                            if bt_enable_liquidation_reentry
                            else ""
                        ),
                        "進場-延遲確認（多頭排列+三均線上升）": (
                            "是" if bt_enable_pending_confirmation else "否"
                        ),
                        "進場-延遲確認均線回看根數": (
                            bt_pending_lookback if bt_enable_pending_confirmation else ""
                        ),
                        "進場-延遲確認最小漲幅%": (
                            f"{bt_pending_min_rise_pct:.1f}%"
                            if bt_enable_pending_confirmation
                            else ""
                        ),
                    }
            except ValueError as e:
                st.error(f"輸入有誤：{e}")
            except Exception as e:
                st.error(f"試算失敗：{e}")

bt_result = st.session_state.get("bt_result")
if bt_result is not None:
    st.caption(f"試算區間：{st.session_state.get('bt_range_label', '')}")

    if bt_result.liquidated:
        if st.session_state.get("bt_enable_partial_capital"):
            st.error(
                "💥 模擬過程中至少發生過一次爆倉（反向波動超過投入部分承受範圍）。"
                "因為有開啟「分批入場」，爆倉只會讓那一筆投入的部分歸零，其餘閒置資金"
                "會保留下來繼續試算，不代表整個帳戶本金已經歸零，詳情可以在下方交易"
                "明細表對照哪幾筆是「爆倉」出場、當時的「本次前本金」跟「本次後本金」"
            )
        else:
            st.error("💥 模擬過程中曾經爆倉（反向波動超過本金承受範圍），該次本金已歸零後才繼續試算")

    def _format_compact_money(v: float) -> str:
        """本金數字在高槓桿/長區間下可能滾到很大（例如百萬等級），5欄擠在一起會被截斷，
        這裡簡化成 K/M 單位顯示，精確數字放在 help 提示裡（滑鼠移過去看）。"""
        abs_v = abs(v)
        if abs_v >= 1_000_000:
            return f"{v / 1_000_000:,.2f}M"
        if abs_v >= 1_000:
            return f"{v / 1_000:,.2f}K"
        return f"{v:,.2f}"

    # 分成 3+2 兩排，欄位比較寬，數字才不會被截斷成「2,125,9...」
    trade_count = len(bt_result.trades)
    win_rate = (bt_result.win_count / trade_count) if trade_count else None

    m1, m2, m3 = st.columns(3)
    m1.metric(
        "最終本金",
        f"{_format_compact_money(bt_result.final_capital)} USDT",
        help=f"精確金額：{bt_result.final_capital:,.2f} USDT",
    )
    m2.metric(
        "總報酬率",
        f"{'+' if bt_result.total_return_pct >= 0 else ''}{bt_result.total_return_pct:.2f}%",
    )
    m3.metric("交易次數", trade_count)

    m4, m5 = st.columns(2)
    m4.metric("勝率", f"{win_rate:.1%}" if win_rate is not None else "尚無平倉紀錄")
    m5.metric("最大回撤", f"{bt_result.max_drawdown_pct:.2f}%")

    bt_csv_bytes = _build_backtest_export_csv(
        bt_result,
        st.session_state.get("bt_settings_snapshot", {}),
        st.session_state.get("bt_range_label", ""),
    )
    st.download_button(
        "⬇️ 下載CSV（策略條件＋績效摘要＋交易明細）",
        data=bt_csv_bytes,
        file_name=f"backtest_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
        mime="text/csv",
        help=(
            "把這次試算當時的策略條件（本金/槓桿/策略/時間區間/所有進出場濾網的設定）、"
            "績效摘要（最終本金/報酬率/勝率/最大回撤等）、完整交易明細，一次匯出成一份"
            "CSV檔，方便事後留存或用Excel/Numbers自行整理分析。"
        ),
    )

    if not bt_result.equity_curve.empty:
        equity_display = bt_result.equity_curve.copy()
        equity_display.index = to_display_tz(equity_display.index)
        # 原本用 st.line_chart（Streamlit原生圖表），但它的日期座標軸在月/年層級
        # 會用英文縮寫（例如"Jan 2020"），改用 Plotly 圖表才能自訂成純數字格式，
        # 並且才能在圖上疊加減半時間標記（跟K線圖共用同一套格式/標記邏輯）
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

    # 該區間K線圖，把試算出來的模擬進出場點標在圖上（跟真實 trade_log 買賣點分開，
    # 用 extra_note 特別註明，避免被誤會成機器人真的下過這些單）
    st.markdown("#### 該區間K線圖（含模擬進出場點）")
    bt_kline_df = st.session_state.get("bt_kline_df")
    if bt_kline_df is not None and not bt_kline_df.empty:
        # 不管這次試算中間有沒有發生爆倉，都要把整段期間「每一筆」策略模擬進出場點
        # 完整標出來（bt_result.trades 本來就含爆倉前後所有已完成的交易，這裡不篩選、
        # 全部畫上去）；爆倉出場單獨標成 LIQUIDATE，用不同顏色跟一般賣出區分，
        # 其餘出場（策略訊號出場、MA/KD規則提早出場、資料區間結束強制平倉）都算一般賣出
        # 圖表標記的Y座標用「實際成交價」（first_entry_fill_price／final_exit_fill_price），
        # 不是表格/CSV顯示的「金額加權平均進場/出場價」（entry_price／exit_price）。分批
        # 進場時後面幾批通常在更高的價位加碼，平均價會比第一批本身的價格高；如果箭頭直接
        # 拿平均價當Y座標畫在entry_time（第一批）那個X座標，箭頭會浮到那根K棒實際成交價
        # 之上，跟K棒本身對不起來。分批出場同理，用最後一次平倉事件的實際成交價才對得上
        # exit_time那根K棒。沒開啟分批進場/出場時，這兩個新欄位跟原本的entry_price/
        # exit_price完全一樣，圖表顯示不受影響。
        trade_markers = []
        for t in bt_result.trades:
            if t.reference_only:
                # 本金已經爆倉歸零後，這筆只是「訊號本來還會怎麼進出場」的參考記錄，
                # 不是真的有資金交易，用灰色空心三角形跟真正的交易區分開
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
        bt_long_ma_period_for_chart = st.session_state.get("bt_long_ma_period")
        bt_symbol_for_chart = st.session_state.get("bt_symbol", CHART_SYMBOL)
        render_kline_chart(
            bt_kline_df,
            bt_symbol_for_chart,
            show_squeeze,
            show_kd,
            db,
            env_label="正式環境（真實行情）",
            extra_note=(
                "🟢🔺=模擬進場　🔴🔻=模擬出場　🟠◆=爆倉出場　⚪🔺/⚪🔻=爆倉後僅供參考的訊號"
                "（試算用，不是機器人真實下單紀錄；即使中途爆倉，這段期間所有進出場點仍會完整標出，"
                "爆倉後本金已歸零，後續訊號只標示「本來還會怎麼進出場」，不代表真的有資金在交易）"
                + (
                    f"　紫色虛線＝MA{bt_long_ma_period_for_chart}（「進場時收盤價必須高於"
                    "長期均線」／「MA5、MA20、長期均線必須呈多頭排列」這兩個濾網共用的"
                    "長期均線，方便對照有沒有被觸發）"
                    if bt_long_ma_period_for_chart
                    else ""
                )
            ),
            trade_markers=trade_markers,
            extra_ma_period=bt_long_ma_period_for_chart,
            # 比特幣減半是BTC專屬的事件，只有交易對是BTC時才畫這個標記，
            # 換成ETH/XRP/BNB時畫上去沒有意義，容易讓人誤會
            mark_halvings=(bt_symbol_for_chart == "BTCUSDT"),
            ma100_period=100 if show_ma100 else None,
            ma200_period=200 if show_ma200 else None,
        )
    else:
        st.info("沒有K線資料可畫圖")

    if bt_result.trades:
        if any(t.reference_only for t in bt_result.trades):
            st.caption(
                "「僅供參考」欄位為「是」的交易，是本金已經爆倉歸零後才發生的——本次前/後本金"
                "跟損益固定是0，只是記錄「訊號本來還會怎麼進出場」，不代表真的有資金交易。"
            )
        # 有開啟「分批入場」時，「本次前本金」／「本次後本金」代表的是全部本金（含閒置
        # 資金），不是這筆交易實際投入了多少——另外多帶出「本次進場資金」欄位（＝全部
        # 本金×動用本金比例%，也就是invested_capital），才看得出這筆交易真正動用了多少
        show_invested_capital_col = bool(st.session_state.get("bt_enable_partial_capital"))
        trades_rows = []
        for t in bt_result.trades:
            row = {
                "進場時間": t.entry_time,
                "進場價": t.entry_price,
                "進場原因": t.entry_reason,
                "出場時間": t.exit_time,
                "出場價": t.exit_price,
                "出場原因": t.exit_reason,
                "本次前本金": t.capital_before,
            }
            if show_invested_capital_col:
                row["本次進場資金"] = t.invested_capital
            row.update(
                {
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
            trades_rows.append(row)
        bt_trades_df = pd.DataFrame(trades_rows)
        # 進出場時間只顯示到年月日（不需要時分），金額類欄位（價格/本金/損益）四捨五入到
        # 個位數、不留小數，數字太多小數位反而不好讀，損益% 是百分比不算「金額」，維持2位小數
        bt_trades_df["進場時間"] = to_display_tz(bt_trades_df["進場時間"]).dt.strftime("%Y-%m-%d")
        bt_trades_df["出場時間"] = to_display_tz(bt_trades_df["出場時間"]).dt.strftime("%Y-%m-%d")
        bt_trades_df["最大回撤時間"] = to_display_tz(bt_trades_df["最大回撤時間"]).dt.strftime("%Y-%m-%d")
        st.dataframe(
            bt_trades_df,
            use_container_width=True,
            height=300,
            hide_index=True,
            column_config={
                "進場價": st.column_config.NumberColumn(format="%,.0f"),
                "出場價": st.column_config.NumberColumn(format="%,.0f"),
                "本次前本金": st.column_config.NumberColumn(format="%,.0f"),
                "本次進場資金": st.column_config.NumberColumn(
                    format="%,.0f",
                    help=(
                        "這筆交易實際投入的本金（＝本次前本金×動用本金比例%），跟「本次"
                        "前本金」不同——後者是含閒置資金在內的「全部本金」，這欄才是這筆"
                        "交易真正拿去算槓桿名目金額、手續費、損益基礎的部分。"
                    ),
                ),
                "本次後本金": st.column_config.NumberColumn(format="%,.0f"),
                "損益": st.column_config.NumberColumn(format="%+,.0f"),
                "損益%": st.column_config.NumberColumn(format="%+.2f%%"),
                "持倉最大回撤%": st.column_config.NumberColumn(
                    format="%.2f%%",
                    help=(
                        "這筆交易持倉期間內，換算槓桿後的本金最大回撤百分比（用每根K棒"
                        "最低價估算最壞情況，不是只看收盤價）。即使這筆交易最後是獲利"
                        "出場，這裡仍會如實顯示過程中最深曾經回撤到多少，方便看出「表面"
                        "上賺錢，但過程中其實很驚險」的交易。"
                    ),
                ),
            },
        )
        st.caption(
            "「持倉最大回撤%」是這筆交易存續期間內曾經出現過的最深虧損幅度（換算槓桿），"
            "「最大回撤時間」是發生在哪一天；即使最後獲利了結，回撤數字仍會如實保留，"
            "不會被後續的價格回升覆蓋掉。「進場批數」「出場批數」是這筆交易實際用了幾批"
            "進場／出場（沒開分批進出場時固定是1）。"
        )
    else:
        st.info("這段區間策略沒有出現任何進出場訊號，所以沒有交易紀錄")
else:
    st.info("設定投入資金、槓桿倍數、策略跟時間區間後按「試算獲利」")
