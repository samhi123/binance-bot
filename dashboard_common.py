"""
儀表板共用工具 (Dashboard Common)

首頁 (dashboard.py) 跟各子頁面（pages/ 底下的「歷史K線查詢」「策略獲利試算」
「均線交叉策略比較」）都會用到的共用邏輯抽在這裡，避免每份程式碼各自維護一份
幾乎一樣的畫圖/抓資料邏輯。

Streamlit 多頁應用（multipage app）裡，所有頁面共用同一個 Python process 跟
st.session_state，所以這裡定義的 @st.cache_resource / @st.cache_data 函式
在頁面之間可以正常共用快取，不會各自重複建立連線或重複打API。
"""
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from strategy_engine import compute_squeeze_momentum, compute_kd
import bot_config as cfg

DISPLAY_TZ = ZoneInfo(cfg.DISPLAY_TIMEZONE)
CHART_SYMBOL = cfg.SYMBOL

# 看盤／回測工具可選擇的交易對（2026-08-03新增）：機器人實際下單仍然固定只用
# bot_config.SYMBOL（BTCUSDT），這裡只影響「策略獲利試算」回測工具跟首頁「即時K線
# 走勢」這兩個純看盤/研究用途的地方，不影響機器人真實下單的交易對。key是畫面上
# 顯示的簡稱，value是幣安API實際要用的symbol代碼。預設仍是BTC（見兩處呼叫端的
# selectbox index=0）。
SUPPORTED_SYMBOLS = {
    "BTC": "BTCUSDT",
    "ETH": "ETHUSDT",
    "XRP": "XRPUSDT",
    "BNB": "BNBUSDT",
}

# Plotly 日期座標軸預設在「月」層級的刻度會用英文縮寫（例如 "Jan 2020"），
# 這裡改成全部用數字表示，依縮放層級自動切換精細度（時:分 → 月-日 時:分 →
# 年-月-日 → 年-月 → 年），畫面上任何縮放程度都不會出現英文月份縮寫。
# 所有用到日期座標軸的圖（K線圖、回測權益曲線）都共用這份設定，避免格式不一致。
NUMERIC_DATE_TICKFORMATSTOPS = [
    dict(dtickrange=[None, 1000], value="%H:%M:%S"),
    dict(dtickrange=[1000, 60000], value="%H:%M:%S"),
    dict(dtickrange=[60000, 3600000], value="%H:%M"),
    dict(dtickrange=[3600000, 86400000], value="%m-%d %H:%M"),
    dict(dtickrange=[86400000, 604800000], value="%Y-%m-%d"),
    dict(dtickrange=[604800000, "M1"], value="%Y-%m-%d"),
    dict(dtickrange=["M1", "M12"], value="%Y-%m"),
    dict(dtickrange=["M12", None], value="%Y"),
]
# 圖卡（滑鼠移上去的提示卡）只要年月日，不要顯示時分（例如08:00），維持簡潔
NUMERIC_DATE_HOVERFORMAT = "%Y-%m-%d"

# K線週期下拉選單顯示的標籤 -> 幣安 API 實際要用的 interval 代碼
KLINE_INTERVAL_OPTIONS = {
    "5m": "5m",
    "30m": "30m",
    "1h": "1h",
    "1D": "1d",
    "1週": "1w",
    "1月": "1M",
}


def to_display_tz(dt_index_or_series):
    """
    機器人/資料庫內部一律用 UTC，這裡統一轉成 bot_config.DISPLAY_TIMEZONE
    （預設台北時間）給人看，避免跟 TradingView、幣安 App 等看盤軟體的當地時間對不上。
    輸入可以是不含時區（視為UTC）或已含時區的 DatetimeIndex 或 Series。

    注意：DatetimeIndex 用 .tz 判斷時區，但 pandas Series 要用 .dt.tz（Series 本身沒有 .tz 屬性），
    兩種型別的 tz_localize/tz_convert 呼叫方式也不同（Series 要透過 .dt 存取），這裡分開處理。
    """
    is_series = isinstance(dt_index_or_series, pd.Series)
    tz = dt_index_or_series.dt.tz if is_series else dt_index_or_series.tz

    if is_series:
        localized = (
            dt_index_or_series.dt.tz_localize("UTC")
            if tz is None
            else dt_index_or_series.dt.tz_convert("UTC")
        )
        return localized.dt.tz_convert(DISPLAY_TZ)
    else:
        localized = (
            dt_index_or_series.tz_localize("UTC")
            if tz is None
            else dt_index_or_series.tz_convert("UTC")
        )
        return localized.tz_convert(DISPLAY_TZ)


def add_halving_markers(fig, index_min, index_max, **vline_kwargs):
    """
    在圖上標記比特幣歷史減半時間點（金色垂直虛線＋文字標籤），只畫出落在
    [index_min, index_max] 區間內的減半日期——例如回測區間只涵蓋2021年，
    就不會畫出2020年或2024年的減半線，避免圖上出現跟這次試算無關的標記。

    index_min / index_max 必須跟圖上x軸用同一個時區（呼叫前請先用 to_display_tz
    轉換過），減半日期本身固定視為UTC後再轉換成同一時區，確保比較基準一致。

    vline_kwargs 會原封不動傳給 fig.add_vline()，用來指定要畫在哪個/哪些子圖
    （例如 row="all", col="all" 讓K線圖的價格/成交量/指標子圖都畫上同一條線）。
    """
    halving_ts_utc = pd.DatetimeIndex(
        [pd.Timestamp(date_str, tz="UTC") for date_str, _ in cfg.BITCOIN_HALVING_DATES]
    )
    halving_ts_display = to_display_tz(halving_ts_utc)
    for (_, label), halving_ts in zip(cfg.BITCOIN_HALVING_DATES, halving_ts_display):
        if index_min <= halving_ts <= index_max:
            fig.add_vline(
                x=halving_ts,
                line=dict(color="#BF8F00", width=2, dash="dash"),
                annotation_text=f"⭐{label}",
                annotation_position="top",
                annotation=dict(font=dict(color="#BF8F00", size=11)),
                **vline_kwargs,
            )


@st.cache_resource
def get_market_data_layer():
    from exchange_adapter import BinanceAdapter
    from data_layer import DataLayer

    # 看盤K線固定抓正式環境的真實行情（見 bot_config.CHART_USE_TESTNET 的說明），
    # 跟機器人下單走 Testnet 完全分開，不影響下單安全性
    adapter = BinanceAdapter(testnet=cfg.CHART_USE_TESTNET)
    return DataLayer(adapter)


@st.cache_data(ttl=20)
def fetch_kline_df(symbol: str, interval: str, limit: int):
    data_layer = get_market_data_layer()
    return data_layer.get_historical_df(symbol, interval=interval, limit=limit)


@st.cache_data(ttl=300)
def fetch_historical_df(symbol: str, interval: str, start_str: str, end_str: str):
    data_layer = get_market_data_layer()
    return data_layer.get_historical_df(
        symbol, interval=interval, start_str=start_str, end_str=end_str
    )


def render_kline_chart(
    kline_df_raw,
    symbol,
    show_squeeze,
    show_kd,
    db,
    env_label,
    extra_note="",
    trade_markers=None,
    extra_ma_period=None,
    mark_halvings=False,
    ma100_period=None,
    ma200_period=None,
):
    """
    給定原始K線 DataFrame（index為UTC，欄位含open/high/low/close/volume），
    畫出完整K線圖：K棒+MA5/MA20+成交量+可選Squeeze指標+可選KD指標+買賣點疊加。

    這支被首頁「即時K線」跟子頁面「歷史K線查詢」「策略獲利試算」「入場評分回測」
    共用，確保各處功能/外觀一致，不用維護好幾份幾乎一樣的畫圖程式碼。

    extra_ma_period: 若給了值（例如50），會多疊加一條「長期均線」（紫色虛線，
    標籤 MAxx）在價格圖上，方便對照「策略獲利試算」的「收盤價必須高於長期均線」
    濾網有沒有被觸發。預設 None（不畫），避免其他頁面（首頁即時K線、歷史K線查詢）
    多一條平常用不到的線。

    ma100_period / ma200_period（2026-08-06新增）：純粹視覺參考用的兩條均線疊加，
    跟上面的 extra_ma_period 不同，不綁定任何進場濾網邏輯、每個用到這支函式的頁面
    都可以獨立開關。若給了值（各頁面預設是100、200），會分別多疊加一條「MAxx」線
    （MA100＝橘色虛線，MA200＝黑色點虛線，跟extra_ma_period的紫色虛線、KD指標的
    橘/藍配色都不同，避免混淆）；預設 None（不畫）。這兩個參數彼此獨立，只給其中
    一個也可以（例如只想看MA200，不想看MA100）。

    trade_markers: 若給了值（可以是空list），用這份清單畫買賣點，每筆是一個
    dict/可轉DataFrame的物件，至少要有 timestamp / side / price 三個欄位，
    可選第四個欄位 reason（進場或出場原因文字，滑鼠移到該點時會顯示在提示卡上）。
    side 支援五種："BUY"（綠色實心三角形，買進）、"SELL"（紅色實心三角形，一般賣出）、
    "LIQUIDATE"（爆倉出場，橘色菱形，跟一般賣出區分開，方便一眼看出哪些是被強制
    平倉、哪些是正常出場）、"BUY_REF"/"SELL_REF"（灰色空心三角形，本金已經爆倉歸零
    後，策略訊號仍會怎麼進出場的「僅供參考」記錄，不代表真的有資金交易）。不會去
    資料庫查真實 trade_log；適合「策略獲利試算」用來畫模擬的進出場點，跟機器人
    實際下單紀錄分開，避免混淆。
    若是 None（預設），維持原本行為：查 trade_log 裡這個 symbol 的真實交易紀錄
    （真實紀錄只會有 BUY/SELL，不會有 LIQUIDATE/BUY_REF/SELL_REF；原因欄位讀
    trade_log 的 signal_reason 欄位）。

    mark_halvings: True 的話，會在圖上（價格/成交量/指標子圖都會畫）用金色垂直
    虛線＋標籤標出落在這段K線時間範圍內的比特幣歷史減半日期（見
    bot_config.BITCOIN_HALVING_DATES）。預設 False，只有「策略獲利試算」頁面的
    回測結果圖表會開啟，首頁即時K線、歷史K線查詢頁面維持原本畫面不變。
    """
    if kline_df_raw.empty:
        st.info("沒有K線資料")
        return

    plot_df = kline_df_raw.copy()
    # 只轉換「顯示用」的索引時間，K線本身的數值(open/high/low/close)完全不受影響
    plot_df.index = to_display_tz(plot_df.index)
    plot_df["ma5"] = plot_df["close"].rolling(5).mean()
    plot_df["ma20"] = plot_df["close"].rolling(20).mean()
    # 漲跌額/漲跌幅：跟前一根K棒的收盤價比較（業界慣例算法，不是跟自己開盤價比）
    plot_df["change"] = plot_df["close"].diff()
    plot_df["change_pct"] = plot_df["close"].pct_change()
    # 提示卡上的數字直接在 Python 端先格式化成字串（保留2位小數），
    # 不依賴 Plotly hovertemplate 的數字格式化語法（實測對 customdata 有時不會生效）
    plot_df["change_str"] = plot_df["change"].apply(
        lambda v: f"{v:+,.2f}" if pd.notna(v) else "—"
    )
    plot_df["change_pct_str"] = plot_df["change_pct"].apply(
        lambda v: f"{v:+.2%}" if pd.notna(v) else "—"
    )

    # 動態決定要幾個子圖：價格(固定)、成交量(固定)、Squeeze(可關)、KD(可關)
    # 用清單依序記錄有開啟哪些子圖，再依序分配列號，這樣不管開了幾個都能正確對應，
    # 不用為每種「開/關組合」各寫一條硬編碼判斷式
    extra_panels = []
    if show_squeeze:
        extra_panels.append("squeeze")
    if show_kd:
        extra_panels.append("kd")
    n_rows = 2 + len(extra_panels)
    if extra_panels:
        extra_height = 0.35 / len(extra_panels)
        row_heights = [0.5, 0.15] + [extra_height] * len(extra_panels)
    else:
        row_heights = [0.75, 0.25]
    panel_row = {name: 3 + i for i, name in enumerate(extra_panels)}
    squeeze_row = panel_row.get("squeeze")
    kd_row = panel_row.get("kd")

    fig = make_subplots(
        rows=n_rows,
        cols=1,
        shared_xaxes=True,
        row_heights=row_heights,
        vertical_spacing=0.03,
    )
    fig.add_trace(
        go.Candlestick(
            x=plot_df.index,
            open=plot_df["open"],
            high=plot_df["high"],
            low=plot_df["low"],
            close=plot_df["close"],
            name=symbol,
            customdata=plot_df[["change_str", "change_pct_str"]].to_numpy(),
            hovertemplate=(
                "%{x|%Y-%m-%d}<br>"
                "開＝%{open:,.2f}<br>"
                "高＝%{high:,.2f}<br>"
                "低＝%{low:,.2f}<br>"
                "收＝%{close:,.2f}<br>"
                "漲跌額＝%{customdata[0]}<br>"
                "漲跌幅＝%{customdata[1]}"
                "<extra></extra>"
            ),
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(x=plot_df.index, y=plot_df["ma5"], mode="lines", name="MA5", line=dict(width=1)),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(x=plot_df.index, y=plot_df["ma20"], mode="lines", name="MA20", line=dict(width=1)),
        row=1,
        col=1,
    )
    if extra_ma_period:
        plot_df["ma_long"] = plot_df["close"].rolling(extra_ma_period).mean()
        fig.add_trace(
            go.Scatter(
                x=plot_df.index,
                y=plot_df["ma_long"],
                mode="lines",
                name=f"MA{extra_ma_period}",
                line=dict(width=1.5, color="purple", dash="dot"),
            ),
            row=1,
            col=1,
        )
    if ma100_period:
        plot_df["ma100_ref"] = plot_df["close"].rolling(ma100_period).mean()
        fig.add_trace(
            go.Scatter(
                x=plot_df.index,
                y=plot_df["ma100_ref"],
                mode="lines",
                name=f"MA{ma100_period}",
                line=dict(width=1.5, color="orange", dash="dash"),
            ),
            row=1,
            col=1,
        )
    if ma200_period:
        plot_df["ma200_ref"] = plot_df["close"].rolling(ma200_period).mean()
        fig.add_trace(
            go.Scatter(
                x=plot_df.index,
                y=plot_df["ma200_ref"],
                mode="lines",
                name=f"MA{ma200_period}",
                line=dict(width=1.5, color="black", dash="dashdot"),
            ),
            row=1,
            col=1,
        )

    # 成交量柱狀圖：收盤 >= 開盤 用綠色，反之用紅色，跟K線漲跌方向一致
    volume_colors = [
        "rgba(38,166,154,0.7)" if c >= o else "rgba(239,83,80,0.7)"
        for o, c in zip(plot_df["open"], plot_df["close"])
    ]
    fig.add_trace(
        go.Bar(x=plot_df.index, y=plot_df["volume"], name="成交量", marker_color=volume_colors),
        row=2,
        col=1,
    )

    # Squeeze Momentum 指標（LazyBear）：動能柱狀圖 + 擠壓狀態點
    if show_squeeze:
        sqz_ind = compute_squeeze_momentum(
            plot_df,
            bb_length=cfg.SQZ_BB_LENGTH,
            bb_mult=cfg.SQZ_BB_MULT,
            kc_length=cfg.SQZ_KC_LENGTH,
            kc_mult=cfg.SQZ_KC_MULT,
            use_true_range=cfg.SQZ_USE_TRUE_RANGE,
        )
        fig.add_trace(
            go.Bar(
                x=sqz_ind.index,
                y=sqz_ind["val"],
                name="動能 (val)",
                marker_color=sqz_ind["bcolor"].tolist(),
            ),
            row=squeeze_row,
            col=1,
        )
        # 只畫資料足夠（暖身期已過）的點，scolor 為 None 代表通道還沒有效資料，不畫X標記，
        # 避免暖身期被誤畫成藍色「無擠壓」狀態
        sqz_state_df = sqz_ind[sqz_ind["scolor"].notna()]
        fig.add_trace(
            go.Scatter(
                x=sqz_state_df.index,
                y=[0] * len(sqz_state_df),
                mode="markers",
                name="擠壓狀態",
                marker=dict(symbol="x", size=5, color=sqz_state_df["scolor"].tolist()),
                showlegend=False,
            ),
            row=squeeze_row,
            col=1,
        )

    # KD 指標（隨機指標）：K線/D線 + 20/80 超賣超買參考線
    if show_kd:
        kd_ind = compute_kd(plot_df, n=cfg.KD_N, m1=cfg.KD_M1, m2=cfg.KD_M2)
        fig.add_trace(
            go.Scatter(
                x=kd_ind.index,
                y=kd_ind["k"],
                mode="lines",
                name="K",
                line=dict(width=1.5, color="#f0a500"),
            ),
            row=kd_row,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=kd_ind.index,
                y=kd_ind["d"],
                mode="lines",
                name="D",
                line=dict(width=1.5, color="#5b8def"),
            ),
            row=kd_row,
            col=1,
        )
        for level in (20, 80):
            fig.add_hline(
                y=level,
                line=dict(color="gray", width=1, dash="dot"),
                row=kd_row,
                col=1,
            )
        fig.update_yaxes(range=[0, 100], row=kd_row, col=1)

    # 疊加買賣點：trade_markers 有給值就用它（例如策略獲利試算的模擬進出場點），
    # 否則維持原本行為，查 trade_log 裡這個 symbol 的真實交易紀錄
    if trade_markers is not None:
        chart_trades_df = pd.DataFrame(trade_markers)
    else:
        chart_trades = db.get_trades(symbol=symbol)
        chart_trades_df = pd.DataFrame(chart_trades) if chart_trades else pd.DataFrame()

    if not chart_trades_df.empty:
        # timestamp 可能是 UTC ISO 字串（真實trade_log）或 pandas Timestamp（模擬回測），
        # 兩種 pd.to_datetime(..., utc=True) 都能正確處理，統一轉成跟K線圖同樣的顯示時區，
        # 這樣買賣點才會標在正確的x軸位置上（跟K線的時間標籤對得起來）
        chart_trades_df["timestamp"] = to_display_tz(
            pd.to_datetime(chart_trades_df["timestamp"], utc=True)
        )
        # 原因欄位：模擬回測傳進來的 trade_markers 直接有 reason；真實 trade_log
        # 查出來的欄位叫 signal_reason，統一成同一個 reason 欄位方便下面共用邏輯
        if "reason" not in chart_trades_df.columns:
            if "signal_reason" in chart_trades_df.columns:
                chart_trades_df["reason"] = chart_trades_df["signal_reason"]
            else:
                chart_trades_df["reason"] = ""
        chart_trades_df["reason"] = chart_trades_df["reason"].fillna("")

        kline_index = plot_df.index
        # 只標出落在目前顯示區間內的交易，避免圖表範圍被拉得太寬
        in_range = chart_trades_df[
            (chart_trades_df["timestamp"] >= kline_index.min())
            & (chart_trades_df["timestamp"] <= kline_index.max())
        ]
        buys = in_range[in_range["side"] == "BUY"]
        sells = in_range[in_range["side"] == "SELL"]
        liquidations = in_range[in_range["side"] == "LIQUIDATE"]
        buys_ref = in_range[in_range["side"] == "BUY_REF"]
        sells_ref = in_range[in_range["side"] == "SELL_REF"]

        def _bar_aligned_arrays(marker_df: pd.DataFrame):
            """把買賣點對齊到最近的K棒位置，其餘K棒填NaN。

            這樣每個買賣點 trace 的資料點數量跟K線圖一樣多（跟MA5/MA20那種本來就是
            逐根K棒都有值、只是暖身期是NaN的線一樣），hovermode="x unified" 在
            滑鼠移到「沒有買賣點的K棒」時，這個NaN值不會被畫進提示卡，只有滑到
            「真的有買賣點的那根K棒」才會顯示這個買賣點自己的原因文字。不會再發生
            舊版那種「只有稀疏幾個資料點，Plotly硬找最近一個、结果把很遠的另一根
            K棒的買賣資料塞進不相干K棒提示卡」的誤導問題。
            """
            price_arr = pd.array([float("nan")] * len(kline_index), dtype=float)
            reason_arr = [""] * len(kline_index)
            if not marker_df.empty:
                positions = kline_index.get_indexer(marker_df["timestamp"], method="nearest")
                for pos, price, reason in zip(positions, marker_df["price"], marker_df["reason"]):
                    if pos < 0:
                        continue
                    price_arr[pos] = float(price)
                    reason_arr[pos] = reason if reason else "（無記錄）"
            return price_arr, reason_arr

        if not buys.empty:
            buy_price, buy_reason = _bar_aligned_arrays(buys)
            fig.add_trace(
                go.Scatter(
                    x=kline_index,
                    y=buy_price,
                    mode="markers",
                    name="買進",
                    marker=dict(symbol="triangle-up", size=12, color="green"),
                    text=buy_reason,
                    hovertemplate="買進原因：%{text}<extra></extra>",
                ),
                row=1,
                col=1,
            )
        if not sells.empty:
            sell_price, sell_reason = _bar_aligned_arrays(sells)
            fig.add_trace(
                go.Scatter(
                    x=kline_index,
                    y=sell_price,
                    mode="markers",
                    name="賣出",
                    marker=dict(symbol="triangle-down", size=12, color="red"),
                    text=sell_reason,
                    hovertemplate="賣出原因：%{text}<extra></extra>",
                ),
                row=1,
                col=1,
            )
        if not liquidations.empty:
            # 爆倉出場跟一般賣出是不同性質的事件（被強制平倉，不是策略主動出場），
            # 用不同顏色/形狀（橘色菱形）畫在圖上，一眼就能跟正常賣出點區分開
            liq_price, liq_reason = _bar_aligned_arrays(liquidations)
            fig.add_trace(
                go.Scatter(
                    x=kline_index,
                    y=liq_price,
                    mode="markers",
                    name="爆倉出場",
                    marker=dict(symbol="diamond", size=13, color="orange", line=dict(color="black", width=1)),
                    text=liq_reason,
                    hovertemplate="爆倉出場：%{text}<extra></extra>",
                ),
                row=1,
                col=1,
            )
        if not buys_ref.empty:
            # 爆倉、本金歸零後，策略訊號仍會怎麼進出場的參考記錄，用灰色空心三角形，
            # 明顯跟有真實資金的綠色買進區分開，避免誤會成真的有下單
            buy_ref_price, buy_ref_reason = _bar_aligned_arrays(buys_ref)
            fig.add_trace(
                go.Scatter(
                    x=kline_index,
                    y=buy_ref_price,
                    mode="markers",
                    name="買進（僅供參考）",
                    marker=dict(
                        symbol="triangle-up-open", size=11, color="gray",
                        line=dict(color="gray", width=2),
                    ),
                    text=buy_ref_reason,
                    hovertemplate="買進（僅供參考，本金已歸零）：%{text}<extra></extra>",
                ),
                row=1,
                col=1,
            )
        if not sells_ref.empty:
            sell_ref_price, sell_ref_reason = _bar_aligned_arrays(sells_ref)
            fig.add_trace(
                go.Scatter(
                    x=kline_index,
                    y=sell_ref_price,
                    mode="markers",
                    name="賣出（僅供參考）",
                    marker=dict(
                        symbol="triangle-down-open", size=11, color="gray",
                        line=dict(color="gray", width=2),
                    ),
                    text=sell_ref_reason,
                    hovertemplate="賣出（僅供參考，本金已歸零）：%{text}<extra></extra>",
                ),
                row=1,
                col=1,
            )

    # 每一列的x軸都要關掉rangeslider（xaxis / xaxis2 / xaxis3 / xaxis4...這種命名規則）
    rangeslider_kwargs = {
        f"xaxis{'' if i == 1 else i}_rangeslider_visible": False
        for i in range(1, n_rows + 1)
    }
    height_by_rows = {2: 600, 3: 650, 4: 780}

    fig.update_layout(
        **rangeslider_kwargs,
        height=height_by_rows.get(n_rows, 600),
        margin=dict(l=10, r=10, t=30, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
        bargap=0.1,
        # 預設 hovermode='closest' 只會顯示離滑鼠最近的那一條線（常常是MA線把K棒的提示卡蓋掉），
        # 改成 'x unified' 讓同一個時間點上所有線（K棒OHLC、MA5、MA20）都一起顯示在同一個提示卡
        hovermode="x unified",
    )
    # 日期座標軸一律用數字格式（不要英文月份縮寫），見 NUMERIC_DATE_TICKFORMATSTOPS 說明
    fig.update_xaxes(
        tickformatstops=NUMERIC_DATE_TICKFORMATSTOPS,
        hoverformat=NUMERIC_DATE_HOVERFORMAT,
    )
    fig.update_yaxes(title_text="價格", row=1, col=1)
    fig.update_yaxes(title_text="成交量", row=2, col=1)
    if show_squeeze:
        fig.update_yaxes(title_text="Squeeze動能", row=squeeze_row, col=1)
    if show_kd:
        fig.update_yaxes(title_text="KD", row=kd_row, col=1)
    if mark_halvings:
        add_halving_markers(fig, plot_df.index.min(), plot_df.index.max(), row="all", col="all")
    st.plotly_chart(fig, use_container_width=True)
    caption = f"資料來源：Binance {env_label} REST API，最新收盤價：{plot_df['close'].iloc[-1]:.2f}"
    if extra_note:
        caption += f"　{extra_note}"
    st.caption(caption)
    if show_squeeze:
        st.caption(
            "Squeeze Momentum：柱狀圖顏色　🟢亮綠=正且增強　🟩深綠=正且轉弱　"
            "🔴紅=負且增強（更負）　🟤棕=負且轉弱；下方 x 記號　⚫黑=擠壓中　"
            "⚪灰=已釋放　🔵藍=邊界情況"
        )
    if show_kd:
        st.caption(
            f"KD 指標（{cfg.KD_N},{cfg.KD_M1},{cfg.KD_M2}）："
            "橘色=K線　藍色=D線　虛線=20/80超賣超買參考線（僅供看盤參考，不影響機器人下單邏輯）"
        )
