# -*- coding: utf-8 -*-
"""
驗證 dashboard_common.render_kline_chart() 新增的 ma100_period / ma200_period
（純視覺參考用的兩條均線疊加，跟 extra_ma_period 不同，不綁定任何進場濾網邏輯）：

1. 不給值（預設None）時，不會多畫MA100/MA200這兩條線，跟舊版行為完全一致（回歸測試）
2. 給了ma100_period時，圖上正確多一條名稱是"MA{period}"的線，且線上的值等於對應
   期間的移動平均
3. 兩個參數互相獨立：只給ma200_period不給ma100_period，只會多畫MA200那一條
"""
import numpy as np
import pandas as pd

import dashboard_common as dc

captured = {}


def fake_plotly_chart(fig, **kwargs):
    captured["fig"] = fig


dc.st.plotly_chart = fake_plotly_chart
dc.st.info = lambda *a, **k: None
dc.st.caption = lambda *a, **k: None

dates = pd.date_range("2024-01-01", periods=250, freq="1D", tz="UTC")
rng = np.random.default_rng(1)
close = 40000.0 + np.cumsum(rng.normal(0, 200, size=len(dates)))
df = pd.DataFrame(
    {
        "open": close,
        "high": close * 1.01,
        "low": close * 0.99,
        "close": close,
        "volume": abs(rng.normal(500, 50, size=len(dates))),
    },
    index=dates,
)


def _trace_names(fig):
    return [t.name for t in fig.data]


# ---------------------------------------------------------------
# 1. 預設不給值時，不會多畫MA100/MA200
# ---------------------------------------------------------------
captured.clear()
dc.render_kline_chart(
    df, "BTCUSDT", show_squeeze=False, show_kd=False, db=None, env_label="test", trade_markers=[],
)
names_default = _trace_names(captured["fig"])
assert "MA100" not in names_default and "MA200" not in names_default, (
    f"預設不給ma100_period/ma200_period時，不應該畫這兩條線，實際traces：{names_default}"
)
print("[OK] 1. 預設（不給值）時，跟舊版行為完全一致，沒有多畫MA100/MA200")

# ---------------------------------------------------------------
# 2. 給ma100_period時，正確多一條"MA100"線，且數值等於close的100期滾動平均
# ---------------------------------------------------------------
captured.clear()
dc.render_kline_chart(
    df, "BTCUSDT", show_squeeze=False, show_kd=False, db=None, env_label="test", trade_markers=[],
    ma100_period=100,
)
fig100 = captured["fig"]
names100 = _trace_names(fig100)
assert "MA100" in names100, f"給了ma100_period=100時，應該多一條名稱MA100的線，實際traces：{names100}"
ma100_trace = next(t for t in fig100.data if t.name == "MA100")
expected_ma100 = df["close"].rolling(100).mean().to_numpy()
actual_ma100 = np.array(ma100_trace.y, dtype=float)
# 用nan-aware比較（暖身期前100根是NaN）
assert np.allclose(actual_ma100, expected_ma100, equal_nan=True), "MA100線的數值應該等於close的100期滾動平均"
print("[OK] 2. ma100_period=100時，正確多畫MA100線，數值等於100期滾動平均")

# ---------------------------------------------------------------
# 3. 兩個參數互相獨立：只給ma200_period，只會多畫MA200那一條
# ---------------------------------------------------------------
captured.clear()
dc.render_kline_chart(
    df, "BTCUSDT", show_squeeze=False, show_kd=False, db=None, env_label="test", trade_markers=[],
    ma200_period=200,
)
names200_only = _trace_names(captured["fig"])
assert "MA200" in names200_only, f"應該多一條MA200線，實際traces：{names200_only}"
assert "MA100" not in names200_only, f"只給ma200_period時，不應該連帶多畫MA100，實際traces：{names200_only}"
print("[OK] 3. 兩個參數互相獨立：只給ma200_period時，只多畫MA200，不影響MA100")

print("\n全部驗證通過")
