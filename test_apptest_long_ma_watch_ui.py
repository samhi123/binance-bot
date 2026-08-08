# -*- coding: utf-8 -*-
"""
驗證新增的「訊號被『收盤價須高於長期均線』擋下時，先觀察，等站上長期均線再補進場」
checkbox（enable_long_ma_watch_entry）：
1. 表單上找得到這個checkbox，且預設是未勾選狀態（維持staged-rollout慣例，新功能
   預設關閉）
2. 勾選之後送出表單照常運作、不會出錯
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


at = AppTest.from_file("pages/2_策略獲利試算.py")
at.run()
assert not at.exception

import dashboard_common

dashboard_common.get_market_data_layer.clear()
dashboard_common.fetch_historical_df.clear()
dashboard_common.get_market_data_layer = lambda: StubDataLayer()

target_label = "訊號被「收盤價須高於長期均線」擋下時，先觀察，等站上長期均線再補進場"
label_to_checkbox = {cb.label: cb for cb in at.checkbox}
assert target_label in label_to_checkbox, f"表單上找不到checkbox：{target_label}"
assert label_to_checkbox[target_label].value is False, "這個新功能應該預設未勾選"
print("[OK] 1. 表單上找得到新checkbox，且預設未勾選")

label_to_checkbox[target_label].set_value(True).run()
assert not at.exception, f"勾選後頁面出錯：{at.exception}"

at.date_input(key="bt_start_date").set_value(dt.date(2023, 1, 1)).run()
at.date_input(key="bt_end_date").set_value(dt.date(2023, 12, 31)).run()

at.button(key="FormSubmitter:backtest_form-試算獲利").click().run()
assert not at.exception, f"勾選新checkbox後送出表單出錯：{at.exception}"
print("[OK] 2. 勾選後送出表單照常運作，整頁無例外")

print("\n全部驗證通過")
