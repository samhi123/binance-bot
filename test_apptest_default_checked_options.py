# -*- coding: utf-8 -*-
"""
驗證進場/出場選項的checkbox表單載入時預設就是勾選狀態（不用使用者手動點），
以及各number_input的預設值；並確認這個全部預設開啟的狀態下，表單照常送出不會出錯。

2026-08-06：使用者提供一組目前實際在用的表單截圖，要求「幫我改為預設值」，把畫面上
當時的設定值直接變成新的預設值，這支測試同步更新對應斷言：
- 槓桿倍數：5.0 → 10.0
- 開始日期：2021-06-01 → 2018-06-01
- 停損百分比：60.0 → 30.0
- 「停損出場後，站回停損價且長期均線轉為上升才補進場」checkbox：False → True
  （因此這個checkbox也加進expected_checked_labels，變成7個預設勾選的選項）
其餘（進場/出場動能門檻-10000/15000、長期均線週期50、投入資金200000、模擬爆倉/
計入手續費、K線週期1週）截圖裡跟原本預設值就一致，不用改。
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
        rng = np.random.default_rng(7)
        close = 40000 + np.cumsum(rng.normal(25, 350, size=len(dates)))
        return pd.DataFrame(
            {
                "open": close + rng.normal(0, 30, size=len(dates)),
                "high": close + abs(rng.normal(70, 35, size=len(dates))),
                "low": close - abs(rng.normal(70, 35, size=len(dates))),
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

expected_checked_labels = [
    "進場時收盤價必須高於MA5及MA20（多一層趨勢確認）",
    "收盤價高於MA5＋Squeeze亮紅轉黑＋K>D 就進場（提早進場測試用）",
    "進場時收盤價必須高於長期均線（過濾熊市反彈假突破）",
    "虧損達到設定百分比就無條件停損出場",
    "Squeeze Momentum動能柱由亮綠轉黑綠就提早出場（逃頂用）",
    "收盤價跌破MA5及MA20就提早平倉",
    "停損出場後，站回停損價且長期均線轉為上升才補進場（防呆用）",
]
label_to_checkbox = {cb.label: cb for cb in at.checkbox}
for label in expected_checked_labels:
    assert label in label_to_checkbox, f"表單上找不到checkbox：{label}"
    assert label_to_checkbox[label].value is True, f"「{label}」預設應該是勾選狀態，實際是{label_to_checkbox[label].value}"
print(f"[OK] 全部{len(expected_checked_labels)}個進場/出場選項checkbox預設都是勾選狀態")

# 停損百分比改成30、槓桿倍數改成10，其餘number_input維持原本預設值
number_by_label = {ni.label: ni for ni in at.number_input}
assert number_by_label["停損百分比 (%)"].value == 30.0, (
    f"停損百分比預設應該是30，實際{number_by_label['停損百分比 (%)'].value}"
)
assert number_by_label["槓桿倍數"].value == 10.0, (
    f"槓桿倍數預設應該是10，實際{number_by_label['槓桿倍數'].value}"
)
assert number_by_label["長期均線週期"].value == 50, "長期均線週期預設應該維持50"
print("[OK] 停損百分比預設值已改成30、槓桿倍數改成10，長期均線週期維持50")

# 進場/出場動能門檻2026-08-03、2026-08-04起都改成原始尺度輸入（不再是「千」為單位），
# 用key分辨兩個同名label的欄位
assert at.number_input(key="bt_enter_squeeze_max_val").value == -10000.0, "進場動能門檻應維持-10000"
assert at.number_input(key="bt_sqz_exit_min_val").value == 15000.0, "出場動能門檻應維持15000"
print("[OK] 進場/出場動能門檻維持原本預設值(-10000/15000)")

assert at.date_input(key="bt_start_date").value == dt.date(2018, 6, 1), (
    f"開始日期預設應該是2018-06-01，實際{at.date_input(key='bt_start_date').value}"
)
print("[OK] 開始日期預設值已改成2018-06-01")

at.date_input(key="bt_start_date").set_value(dt.date(2023, 1, 1)).run()
at.date_input(key="bt_end_date").set_value(dt.date(2023, 12, 31)).run()

at.button(key="FormSubmitter:backtest_form-試算獲利").click().run()
assert not at.exception, f"全部預設勾選狀態下送出表單出錯：{at.exception}"
print("[OK] 全部預設勾選狀態下表單照常送出，整頁無例外")

print("\n全部驗證通過")
