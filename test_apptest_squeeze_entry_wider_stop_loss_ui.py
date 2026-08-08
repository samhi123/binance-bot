# -*- coding: utf-8 -*-
"""
驗證新增的「「收盤價高於MA5＋Squeeze亮紅轉黑＋K>D」進場的部位，改用右側獨立的
停損百分比」checkbox（enable_squeeze_entry_wider_stop_loss）：
1. 表單上找得到這個checkbox，且預設是未勾選狀態（維持staged-rollout慣例，新功能
   預設關閉）；「Squeeze早進場停損百分比 (%)」number_input預設是50.0
2. 勾選之後送出表單，照常運作、不會出錯
3. 送出表單後，bt_settings_snapshot（下載CSV用的設定快照）正確記錄這兩個新選項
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
        rng = np.random.default_rng(13)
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


at = AppTest.from_file("pages/2_策略獲利試算.py", default_timeout=60)
at.run()
assert not at.exception, f"頁面載入不應該有例外：{at.exception}"

import dashboard_common

dashboard_common.get_market_data_layer.clear()
dashboard_common.fetch_historical_df.clear()
dashboard_common.get_market_data_layer = lambda: StubDataLayer()

target_label = "「收盤價高於MA5＋Squeeze亮紅轉黑＋K>D」進場的部位，改用右側獨立的停損百分比"
label_to_checkbox = {cb.label: cb for cb in at.checkbox}
assert target_label in label_to_checkbox, f"表單上找不到checkbox：{target_label}"
assert label_to_checkbox[target_label].value is False, "這個新功能應該預設未勾選"
number_by_label = {ni.label: ni for ni in at.number_input}
assert number_by_label["Squeeze早進場停損百分比 (%)"].value == 50.0, (
    f"Squeeze早進場停損百分比預設應該是50.0，實際{number_by_label['Squeeze早進場停損百分比 (%)'].value}"
)
print("[OK] 1. 表單上找得到新checkbox且預設未勾選，Squeeze早進場停損百分比預設50.0")

label_to_checkbox[target_label].set_value(True).run()
assert not at.exception, f"勾選後頁面出錯：{at.exception}"

for ni in at.number_input:
    if ni.label == "Squeeze早進場停損百分比 (%)":
        ni.set_value(70.0).run()
        break
assert not at.exception, f"調整百分比後頁面出錯：{at.exception}"

at.date_input(key="bt_start_date").set_value(dt.date(2023, 1, 1)).run()
at.date_input(key="bt_end_date").set_value(dt.date(2023, 6, 30)).run()

at.button(key="FormSubmitter:backtest_form-試算獲利").click().run()
assert not at.exception, f"勾選新checkbox並送出表單出錯：{at.exception}"
failure_errors = [e.value for e in at.error if "試算失敗" in e.value]
assert not failure_errors, f"送出表單後畫面出現試算失敗錯誤：{failure_errors}"
print("[OK] 2. 勾選＋送出表單，整頁無例外、也沒有「試算失敗」錯誤訊息")

snapshot = at.session_state["bt_settings_snapshot"]
assert snapshot["出場-Squeeze早進場改用獨立停損"] == "是", (
    f"設定快照應該記錄啟用狀態為「是」，實際：{snapshot.get('出場-Squeeze早進場改用獨立停損')}"
)
assert snapshot["出場-Squeeze早進場停損百分比"] == "70.0%", (
    f"設定快照應該記錄門檻為70.0%，實際：{snapshot.get('出場-Squeeze早進場停損百分比')}"
)
print(
    f"[OK] 3. 下載CSV用的設定快照正確記錄新選項："
    f"{snapshot['出場-Squeeze早進場改用獨立停損']}、{snapshot['出場-Squeeze早進場停損百分比']}"
)

print("\n全部驗證通過")
