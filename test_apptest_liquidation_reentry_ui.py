# -*- coding: utf-8 -*-
"""
驗證新增的「爆倉後，站回爆倉價且長期均線轉為上升才補進場（防呆用）」checkbox
（enable_liquidation_reentry）在 pages/2_策略獲利試算.py 上的UI：
1. 表單上找得到這個checkbox，且預設是未勾選狀態（staged-rollout慣例）；
   「均線回看根數」「最小漲幅(%)」兩個number_input預設分別是5、1.5
2. 勾選之後送出表單，照常運作、不會出錯（也不會被try/except吞掉變成「試算失敗」訊息）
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
        rng = np.random.default_rng(11)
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


at = AppTest.from_file("pages/2_策略獲利試算.py", default_timeout=60)
at.run()
assert not at.exception, f"頁面載入不應該有例外：{at.exception}"

import dashboard_common

dashboard_common.get_market_data_layer.clear()
dashboard_common.fetch_historical_df.clear()
dashboard_common.get_market_data_layer = lambda: StubDataLayer()

target_label = "爆倉後，站回爆倉價且長期均線轉為上升才補進場（防呆用）"
label_to_checkbox = {cb.label: cb for cb in at.checkbox}
assert target_label in label_to_checkbox, f"表單上找不到checkbox：{target_label}"
assert label_to_checkbox[target_label].value is False, "這個新功能應該預設未勾選"

lookback_widget = at.number_input(key="bt_liquidation_reentry_lookback")
min_rise_widget = at.number_input(key="bt_liquidation_reentry_min_rise_pct")
assert lookback_widget.value == 5, f"均線回看根數預設應該是5，實際{lookback_widget.value}"
assert min_rise_widget.value == 1.5, f"最小漲幅(%)預設應該是1.5，實際{min_rise_widget.value}"
print("[OK] 1. 表單上找得到新checkbox且預設未勾選，均線回看根數=5、最小漲幅=1.5")

label_to_checkbox[target_label].set_value(True).run()
assert not at.exception, f"勾選後頁面出錯：{at.exception}"

at.date_input(key="bt_start_date").set_value(dt.date(2023, 1, 1)).run()
at.date_input(key="bt_end_date").set_value(dt.date(2023, 12, 31)).run()

at.button(key="FormSubmitter:backtest_form-試算獲利").click().run()
assert not at.exception, f"送出表單出錯：{at.exception}"
failure_errors = [e.value for e in at.error if "試算失敗" in e.value]
assert not failure_errors, f"送出表單後畫面出現試算失敗錯誤：{failure_errors}"
print("[OK] 2. 勾選＋送出表單，整頁無例外、也沒有「試算失敗」錯誤訊息")

print("\n全部驗證通過")
