# -*- coding: utf-8 -*-
"""
驗證：
1. add_halving_markers() 只在區間有涵蓋到減半日期時才畫線，數量正確
2. render_kline_chart() 在 mark_halvings=True 時，圖上確實多了對應的 vline（shape）
3. x軸的 tickformatstops / hoverformat 是純數字格式，沒有 %b/%B（英文月份縮寫）
"""
import datetime as dt

import numpy as np
import pandas as pd
import plotly.graph_objects as go

import dashboard_common as dc
import bot_config as cfg

# ---- 1. add_halving_markers 基本行為 ----
fig1 = go.Figure()
idx_min = pd.Timestamp("2023-01-01", tz="Asia/Taipei")
idx_max = pd.Timestamp("2023-12-31", tz="Asia/Taipei")
dc.add_halving_markers(fig1, idx_min, idx_max)
assert len(fig1.layout.shapes) == 0, f"2023年範圍不該有減半線，實際有{len(fig1.layout.shapes)}條"

fig2 = go.Figure()
idx_min2 = pd.Timestamp("2024-01-01", tz="Asia/Taipei")
idx_max2 = pd.Timestamp("2024-12-31", tz="Asia/Taipei")
dc.add_halving_markers(fig2, idx_min2, idx_max2)
assert len(fig2.layout.shapes) == 1, f"2024年範圍應有1條(第四次減半)，實際有{len(fig2.layout.shapes)}條"
assert len(fig2.layout.annotations) == 1

fig3 = go.Figure()
idx_min3 = pd.Timestamp("2019-01-01", tz="Asia/Taipei")
idx_max3 = pd.Timestamp("2025-12-31", tz="Asia/Taipei")
dc.add_halving_markers(fig3, idx_min3, idx_max3)
assert len(fig3.layout.shapes) == 2, f"2019~2025應涵蓋2020+2024兩次減半，實際有{len(fig3.layout.shapes)}條"

print("[OK] add_halving_markers 基本行為正確")

# ---- 2. render_kline_chart(mark_halvings=True) 端到端 ----
# 建一段涵蓋2024-04-20的合成K線資料（UTC, 1D間隔），並monkeypatch掉streamlit
# 呼叫（render_kline_chart內部靠 st.plotly_chart 等函式，在非streamlit runtime下
# 呼叫通常只是印警告不會丟例外，但為了讓test更乾淨、也方便直接檢查最後產生的
# fig物件，這裡monkeypatch st.plotly_chart把fig存到外部變數）
captured = {}


def fake_plotly_chart(fig, **kwargs):
    captured["fig"] = fig


dc.st.plotly_chart = fake_plotly_chart
dc.st.info = lambda *a, **k: None
dc.st.caption = lambda *a, **k: None

dates = pd.date_range("2024-04-01", periods=40, freq="1D", tz="UTC")
rng = np.random.default_rng(0)
close = 60000 + np.cumsum(rng.normal(0, 200, size=len(dates)))
df = pd.DataFrame(
    {
        "open": close + rng.normal(0, 50, size=len(dates)),
        "high": close + abs(rng.normal(100, 50, size=len(dates))),
        "low": close - abs(rng.normal(100, 50, size=len(dates))),
        "close": close,
        "volume": abs(rng.normal(1000, 100, size=len(dates))),
    },
    index=dates,
)

dc.render_kline_chart(
    df,
    "BTCUSDT",
    show_squeeze=False,
    show_kd=False,
    db=None,
    env_label="test",
    trade_markers=[],
    mark_halvings=True,
)

fig = captured["fig"]
# show_squeeze=show_kd=False，圖上只有 價格(row1) + 成交量(row2) 兩個子圖，
# row="all" 應該在這兩個子圖都各畫一條減半線，所以正確數量是2條
assert len(fig.layout.shapes) == 2, (
    f"mark_halvings=True 且圖涵蓋2024-04-20，應該在價格+成交量2個子圖都畫上減半線，"
    f"實際shapes數={len(fig.layout.shapes)}"
)
assert any("減半" in (ann.text or "") for ann in fig.layout.annotations), "圖上應有減半標籤文字"
print(f"[OK] render_kline_chart(mark_halvings=True) 產生 {len(fig.layout.shapes)} 條vline，含減半標籤")

# 反向確認：mark_halvings=False（預設）時不會畫減半線
captured.clear()
dc.render_kline_chart(
    df,
    "BTCUSDT",
    show_squeeze=False,
    show_kd=False,
    db=None,
    env_label="test",
    trade_markers=[],
)
fig_default = captured["fig"]
assert len(fig_default.layout.shapes) == 0, "mark_halvings預設False，不應該畫減半線"
print("[OK] mark_halvings預設False時不畫減半線（首頁/歷史K線查詢頁不受影響）")

# ---- 3. 數字日期格式檢查（沒有 %b / %B 這種會印出英文縮寫的格式碼）----
for stop in dc.NUMERIC_DATE_TICKFORMATSTOPS:
    fmt = stop["value"]
    assert "%b" not in fmt and "%B" not in fmt, f"發現英文月份格式碼：{fmt}"
assert "%b" not in dc.NUMERIC_DATE_HOVERFORMAT and "%B" not in dc.NUMERIC_DATE_HOVERFORMAT
assert dc.NUMERIC_DATE_HOVERFORMAT == "%Y-%m-%d", "圖卡（hover）不應該顯示時分，只要年月日"

xaxis_stops = fig.layout.xaxis.tickformatstops
assert xaxis_stops is not None and len(xaxis_stops) == len(dc.NUMERIC_DATE_TICKFORMATSTOPS)
assert fig.layout.xaxis.hoverformat == dc.NUMERIC_DATE_HOVERFORMAT
print("[OK] 日期座標軸tickformatstops/hoverformat皆為純數字格式，且確實套用到圖上")

print("\n全部驗證通過")
