# -*- coding: utf-8 -*-
"""
用 AppTest 驗證：
1. 重新開放的「虧損達到設定百分比就無條件停損出場」checkbox 在表單上找得到，
   勾選＋調整百分比後送出表單不會出錯
2. 交易明細表（畫面上）有出現「持倉最大回撤%」欄位
"""
import datetime as dt

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest


class StubDataLayer:
    def get_historical_df(self, symbol, interval=None, limit=None, start_str=None, end_str=None):
        start = pd.Timestamp(start_str, tz="UTC") if start_str else pd.Timestamp("2023-01-01", tz="UTC")
        end = pd.Timestamp(end_str, tz="UTC") if end_str else pd.Timestamp("2023-06-30", tz="UTC")
        dates = pd.date_range(start, end, freq="1D", tz="UTC")
        rng = np.random.default_rng(11)
        close = 40000 + np.cumsum(rng.normal(0, 400, size=len(dates)))
        return pd.DataFrame(
            {
                "open": close + rng.normal(0, 30, size=len(dates)),
                "high": close + abs(rng.normal(80, 40, size=len(dates))),
                "low": close - abs(rng.normal(80, 40, size=len(dates))),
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

target_label = "虧損達到設定百分比就無條件停損出場"
found = False
for cb in at.checkbox:
    if cb.label == target_label:
        found = True
        cb.set_value(True).run()
        break
assert found, "表單上找不到重新開放的固定停損checkbox"
print("[OK] 表單上找得到「虧損達到設定百分比就無條件停損出場」checkbox")

target_num_label = "停損百分比 (%)"
found_num = False
for ni in at.number_input:
    if ni.label == target_num_label:
        found_num = True
        ni.set_value(10.0).run()
        break
assert found_num, "表單上找不到「停損百分比 (%)」number_input"
print("[OK] 表單上找得到「停損百分比 (%)」number_input，設定成10%")

at.date_input(key="bt_start_date").set_value(dt.date(2023, 1, 1)).run()
at.date_input(key="bt_end_date").set_value(dt.date(2023, 6, 30)).run()

at.button(key="FormSubmitter:backtest_form-試算獲利").click().run()
assert not at.exception, f"勾選固定停損後送出表單出錯：{at.exception}"
print("[OK] 勾選固定停損10%送出表單後整頁無例外")

# 檢查畫面上的交易明細表（dataframe）有沒有「持倉最大回撤%」欄位
found_dd_col = False
for df_widget in at.dataframe:
    try:
        cols = list(df_widget.value.columns)
    except Exception:
        continue
    if "持倉最大回撤%" in cols:
        found_dd_col = True
        break
assert found_dd_col, "畫面上的交易明細表沒有找到「持倉最大回撤%」欄位"
print("[OK] 交易明細表有「持倉最大回撤%」欄位")

print("\n全部驗證通過")
