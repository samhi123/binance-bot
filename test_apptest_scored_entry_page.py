# -*- coding: utf-8 -*-
"""
驗證新增的「入場評分回測」頁面（pages/4_入場評分回測.py）：
1. 頁面能正常載入，不出例外
2. 8個評分項目的checkbox都找得到，且預設都是勾選狀態；「總分門檻」number_input
   預設是5.0，各項「分數比重」預設都是1.0
3. 直接送出表單（用預設值）不會出錯，且能正常跑完試算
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
        rng = np.random.default_rng(21)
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


at = AppTest.from_file("pages/4_入場評分回測.py", default_timeout=60)
at.run()
assert not at.exception, f"頁面載入不應該有例外：{at.exception}"
print("[OK] 1. 頁面正常載入")

import dashboard_common

dashboard_common.get_market_data_layer.clear()
dashboard_common.fetch_historical_df.clear()
dashboard_common.get_market_data_layer = lambda: StubDataLayer()

expected_score_labels = [
    "①MA5/MA20黃金交叉",
    "②收盤價高於MA5及MA20",
    "③收盤價高於長期均線",
    "④長期均線本身是上升趨勢",
    "⑤MA5>MA20>長期均線多頭排列",
    "⑥KD黃金交叉",
    "⑦收盤價高於MA5及MA20且K>D",
    "⑧收盤價高於MA5＋Squeeze亮紅轉黑＋K>D",
]
label_to_checkbox = {cb.label: cb for cb in at.checkbox}
for label in expected_score_labels:
    assert label in label_to_checkbox, f"表單上找不到評分項目checkbox：{label}"
    assert label_to_checkbox[label].value is True, f"「{label}」預設應該是勾選狀態"
print(f"[OK] 2a. 全部{len(expected_score_labels)}個評分項目checkbox都找得到且預設勾選")

assert at.number_input(key="sc_score_threshold").value == 5.0, "總分門檻預設應該是5.0"
weight_keys = [
    "sc_weight_ma_cross",
    "sc_weight_close_above_ma5_ma20",
    "sc_weight_close_above_long_ma",
    "sc_weight_long_ma_rising",
    "sc_weight_bullish_alignment",
    "sc_weight_kd_golden_cross",
    "sc_weight_ma5_ma20_k_above_d",
    "sc_weight_squeeze_red_to_maroon",
]
for key in weight_keys:
    assert at.number_input(key=key).value == 1.0, f"{key} 分數比重預設應該是1.0"
print("[OK] 2b. 總分門檻預設5.0，8個分數比重都預設1.0")

at.date_input(key="sc_start_date").set_value(dt.date(2023, 1, 1)).run()
at.date_input(key="sc_end_date").set_value(dt.date(2023, 12, 31)).run()

at.button(key="FormSubmitter:scored_backtest_form-試算獲利").click().run()
assert not at.exception, f"用預設評分設定送出表單出錯：{at.exception}"
# 頁面裡 run_backtest() 外面包了 try/except Exception as e: st.error(f"試算失敗：{e}")，
# 真正的例外（例如session_state跟widget key衝突的StreamlitAPIException）會被吃掉、
# 只顯示成畫面上的紅字錯誤訊息，不會反映在at.exception上——只檢查at.exception不夠，
# 一定要額外檢查畫面上有沒有出現「試算失敗」這個錯誤訊息才能真的抓到這類bug
failure_errors = [e.value for e in at.error if "試算失敗" in e.value]
assert not failure_errors, f"送出表單後畫面出現試算失敗錯誤：{failure_errors}"
print("[OK] 3. 用預設評分設定送出表單，整頁無例外、也沒有「試算失敗」錯誤訊息，試算正常跑完")
assert len(at.metric) > 0 and at.metric[0].value, "應該要有試算結果的metric（最終本金）顯示出來"
print("[OK] 3b. 試算結果的績效指標（最終本金等）確實有顯示出來，代表真的算出結果了")

print("\n全部驗證通過")
