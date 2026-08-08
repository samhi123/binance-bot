# -*- coding: utf-8 -*-
"""
驗證「MA5/MA20/長期均線多頭排列」checkbox已依使用者要求從畫面上拿掉（soft-removal，
backtest_engine.py 的 require_ma_bullish_alignment_to_enter 邏輯仍完整保留，
pages/2_策略獲利試算.py 呼叫 run_backtest() 時固定傳 False）：
1. 表單上不應該再找得到這個checkbox
2. 拿掉之後表單照常送出、不會出錯（迴歸）
"""
import datetime as dt

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest


class StubDataLayer:
    def get_historical_df(self, symbol, interval=None, limit=None, start_str=None, end_str=None):
        start = pd.Timestamp(start_str, tz="UTC") if start_str else pd.Timestamp("2023-01-01", tz="UTC")
        end = pd.Timestamp(end_str, tz="UTC") if end_str else pd.Timestamp("2023-12-31", tz="UTC")
        dates = pd.date_range(start, end, freq="1D", tz="UTC")
        rng = np.random.default_rng(3)
        close = 40000 + np.cumsum(rng.normal(20, 300, size=len(dates)))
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
assert not at.exception

import dashboard_common

dashboard_common.get_market_data_layer.clear()
dashboard_common.fetch_historical_df.clear()
dashboard_common.get_market_data_layer = lambda: StubDataLayer()

target_label = "進場時MA5、MA20、長期均線必須呈多頭排列（MA5>MA20>長期均線）"
found = any(cb.label == target_label for cb in at.checkbox)
assert not found, "應該已經從畫面拿掉「MA5/MA20/長期均線多頭排列」checkbox，但還找得到"
print("[OK] 表單上已經找不到「MA5/MA20/長期均線多頭排列」checkbox（soft-removal成功）")

at.date_input(key="bt_start_date").set_value(dt.date(2023, 1, 1)).run()
at.date_input(key="bt_end_date").set_value(dt.date(2023, 12, 31)).run()

at.button(key="FormSubmitter:backtest_form-試算獲利").click().run()
assert not at.exception, f"拿掉濾網checkbox後送出表單出錯：{at.exception}"
print("[OK] 拿掉checkbox後表單照常送出，整頁無例外")

print("\n全部驗證通過")
