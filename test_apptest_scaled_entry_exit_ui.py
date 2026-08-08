# -*- coding: utf-8 -*-
"""
驗證「倉位設定（分批進場／分批出場）」區塊已依使用者要求從畫面上拿掉（soft-removal，
backtest_engine.py 的 enable_scaled_entry/enable_scaled_exit 及所有相關參數、邏輯仍
完整保留，pages/2_策略獲利試算.py 呼叫 run_backtest() 時固定傳 False）：
1. 表單上不應該再找得到分批進場／分批出場的啟用checkbox跟任何相關number_input
2. 拿掉之後表單照常送出、不會出錯，交易明細表仍然有「進場批數」「出場批數」欄位
   （欄位本身沒有拿掉，關閉分批功能時就是固定顯示1，跟舊版單筆全額進出場行為一致）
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
        rng = np.random.default_rng(5)
        close = 40000 + np.cumsum(rng.normal(30, 400, size=len(dates)))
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

def _widget_exists(getter, key):
    """AppTest的元素集合用key查詢時，找不到會丟KeyError（不是回傳None），
    這裡統一包裝成布林值方便判斷。"""
    try:
        getter(key=key)
        return True
    except KeyError:
        return False


for key in ("bt_enable_scaled_entry", "bt_enable_scaled_exit"):
    assert not _widget_exists(at.checkbox, key), f"應該已經從畫面拿掉，但還找得到checkbox key={key}"
print("[OK] 分批進場／分批出場的啟用checkbox都已經從畫面拿掉（soft-removal成功）")

number_keys = [
    "bt_scaled_entry_pct_1",
    "bt_scaled_entry_rise_pct_2",
    "bt_scaled_entry_pct_2",
    "bt_scaled_entry_rise_pct_3",
    "bt_scaled_exit_rise_pct_1",
    "bt_scaled_exit_pct_1",
    "bt_scaled_exit_rise_pct_2",
    "bt_scaled_exit_pct_2",
    "bt_scaled_exit_rise_pct_3",
]
for key in number_keys:
    assert not _widget_exists(at.number_input, key), f"應該已經從畫面拿掉，但還找得到number_input key={key}"
print(f"[OK] 全部{len(number_keys)}個分批進出場相關的number_input都已經從畫面拿掉")

at.date_input(key="bt_start_date").set_value(dt.date(2023, 1, 1)).run()
at.date_input(key="bt_end_date").set_value(dt.date(2023, 12, 31)).run()

at.button(key="FormSubmitter:backtest_form-試算獲利").click().run()
assert not at.exception, f"拿掉分批進出場UI後送出表單出錯：{at.exception}"
print("[OK] 拿掉分批進出場UI後表單照常送出，整頁無例外")

found_tranche_cols = False
for df_widget in at.dataframe:
    try:
        cols = list(df_widget.value.columns)
    except Exception:
        continue
    if "進場批數" in cols and "出場批數" in cols:
        found_tranche_cols = True
        vals_entry = df_widget.value["進場批數"].tolist()
        vals_exit = df_widget.value["出場批數"].tolist()
        assert all(v == 1 for v in vals_entry), f"分批進場關閉時，進場批數應該固定是1，實際{vals_entry}"
        assert all(v in (0, 1) for v in vals_exit), f"分批出場關閉時，出場批數應該是0或1，實際{vals_exit}"
        break
assert found_tranche_cols, "交易明細表沒有找到「進場批數」「出場批數」欄位（這兩個欄位本身不該被拿掉）"
print("[OK] 交易明細表仍有「進場批數」「出場批數」欄位，且關閉分批功能時數值正確固定為1")

print("\n全部驗證通過")
