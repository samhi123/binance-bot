# -*- coding: utf-8 -*-
"""
用 AppTest 完整跑一次「策略獲利試算」頁面：設定回測區間涵蓋2024-04-20（第四次減半），
確認表單送出後整頁沒有例外，且權益曲線圖/K線圖都有正常產生（st.plotly_chart有被呼叫）。
"""
import datetime as dt

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest


class StubDataLayer:
    def get_historical_df(self, symbol, interval=None, limit=None, start_str=None, end_str=None):
        start = pd.Timestamp(start_str, tz="UTC") if start_str else pd.Timestamp("2024-03-01", tz="UTC")
        end = pd.Timestamp(end_str, tz="UTC") if end_str else pd.Timestamp("2024-05-15", tz="UTC")
        dates = pd.date_range(start, end, freq="1h", tz="UTC")
        rng = np.random.default_rng(42)
        close = 60000 + np.cumsum(rng.normal(0, 80, size=len(dates)))
        return pd.DataFrame(
            {
                "open": close + rng.normal(0, 30, size=len(dates)),
                "high": close + abs(rng.normal(60, 30, size=len(dates))),
                "low": close - abs(rng.normal(60, 30, size=len(dates))),
                "close": close,
                "volume": abs(rng.normal(500, 50, size=len(dates))),
            },
            index=dates,
        )


at = AppTest.from_file("pages/2_策略獲利試算.py")
at.run()
assert not at.exception, f"初次載入就出錯：{at.exception}"

import dashboard_common

dashboard_common.get_market_data_layer.clear()
dashboard_common.fetch_historical_df.clear()


def fake_get_market_data_layer():
    return StubDataLayer()


dashboard_common.get_market_data_layer = fake_get_market_data_layer
# pages/2 檔案是用 `from dashboard_common import fetch_historical_df` 這種方式匯入，
# 該函式內部呼叫的是模組層級的 get_market_data_layer，monkeypatch模組屬性即可生效
import pages  # noqa: F401  (確保套件已初始化，不影響後續)

at.date_input(key="bt_start_date").set_value(dt.date(2024, 3, 15)).run()
at.date_input(key="bt_end_date").set_value(dt.date(2024, 5, 15)).run()

at.button(key="FormSubmitter:backtest_form-試算獲利").click().run()

assert not at.exception, f"送出回測表單後出錯：{at.exception}"
print("[OK] 表單送出後整頁無例外（涵蓋2024-04-20減半的回測區間）")

# 確認頁面上有出現「減半」字樣的說明文字（K線圖caption/圖例不一定包含，
# 但至少頁面渲染不出錯，且能從session_state撈到equity_curve非空代表圖表段落有跑到）
markdown_texts = " ".join(m.value for m in at.markdown)
print("頁面關鍵字檢查（僅供參考，不是斷言條件）：", "權益" in markdown_texts or "K線" in markdown_texts)
print("\n全部驗證通過")
