# -*- coding: utf-8 -*-
"""
驗證新增的「啟用分批入場：每次進場只動用本金的固定比例（平倉/爆倉後自動重新平衡）」
checkbox（enable_partial_capital_entry）：
1. 表單上找得到這個checkbox，且預設是未勾選狀態（維持staged-rollout慣例，新功能
   預設關閉）；「動用本金比例 (%)」number_input預設是20.0
2. 勾選之後、用真的會觸發爆倉的高槓桿設定送出表單，照常運作、不會出錯，且爆倉警語
   文字會換成「分批入場」版本（提及「投入部分」而不是「整個帳戶」）
"""
import datetime as dt

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest


class StubDataLayer:
    """故意做出一段會讓高槓桿部位爆倉的價格走勢（先漲一段讓策略有機會進場，
    再一次性重跌超過爆倉門檻），確保這個測試真的會走到「爆倉」分支，
    不是只測到表單送出不出錯這種比較弱的驗證。"""

    def get_historical_df(self, symbol, interval=None, limit=None, start_str=None, end_str=None):
        start = pd.Timestamp(start_str, tz="UTC") if start_str else pd.Timestamp("2023-01-01", tz="UTC")
        end = pd.Timestamp(end_str, tz="UTC") if end_str else pd.Timestamp("2023-12-31", tz="UTC")
        dates = pd.date_range(start, end, freq="1D", tz="UTC")
        n = len(dates)
        rng = np.random.default_rng(5)
        close = np.full(n, 40000.0)
        # 前段緩步上漲，讓均線交叉策略有機會進場
        for i in range(1, min(60, n)):
            close[i] = close[i - 1] * 1.01
        # 之後找幾個點位插入單日大跌，確保無論何時進場都很有機會遇到爆倉價位
        crash_indices = [70, 140, 210, 280, 340]
        for ci in crash_indices:
            if ci < n:
                close[ci] = close[ci - 1] * 0.5
            for i in range(ci + 1, min(ci + 30, n)):
                close[i] = close[i - 1] * 1.01
        low = close * 0.85
        high = close * 1.02
        return pd.DataFrame(
            {
                "open": close,
                "high": np.maximum(high, close),
                "low": np.minimum(low, close),
                "close": close,
                "volume": abs(rng.normal(500, 50, size=n)),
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

target_label = "啟用分批入場：每次進場只動用本金的固定比例（平倉/爆倉後自動重新平衡）"
label_to_checkbox = {cb.label: cb for cb in at.checkbox}
assert target_label in label_to_checkbox, f"表單上找不到checkbox：{target_label}"
assert label_to_checkbox[target_label].value is False, "這個新功能應該預設未勾選"
number_by_label = {ni.label: ni for ni in at.number_input}
assert number_by_label["動用本金比例 (%)"].value == 20.0, "動用本金比例預設應該是20.0"
print("[OK] 1. 表單上找得到新checkbox且預設未勾選，動用本金比例預設20.0")

label_to_checkbox[target_label].set_value(True).run()
assert not at.exception, f"勾選後頁面出錯：{at.exception}"

# 固定停損預設60%時，換算出來的價格跌幅（60%/槓桿）永遠比爆倉門檻（1/槓桿）小，
# 停損一定會比爆倉先觸發（這是引擎刻意的設計，見backtest_engine docstring第5點）——
# 要讓這個測試真的走到「爆倉」分支，必須先關掉固定停損這個checkbox，否則不管槓桿
# 開多高，觸發的永遠會是「固定停損提早出場」，不會是「爆倉」
stop_loss_label = "虧損達到設定百分比就無條件停損出場"
label_to_checkbox2 = {cb.label: cb for cb in at.checkbox}
assert stop_loss_label in label_to_checkbox2
label_to_checkbox2[stop_loss_label].set_value(False).run()
assert not at.exception, f"取消勾選固定停損後頁面出錯：{at.exception}"

# 也關掉「收盤價須高於長期均線」（預設50根K棒的均線，這個測試的合成資料是短區間
# 大跌後快速反彈，50根均線還來不及跟上，這個濾網開著的話會擋掉所有進場，測試就
# 走不到「爆倉」分支了——只是為了讓合成測試資料能觸發進場，不影響這裡真正要測的
# 「分批入場」機制本身）
long_ma_label = "進場時收盤價必須高於長期均線（過濾熊市反彈假突破）"
label_to_checkbox3 = {cb.label: cb for cb in at.checkbox}
assert long_ma_label in label_to_checkbox3
label_to_checkbox3[long_ma_label].set_value(False).run()
assert not at.exception, f"取消勾選長期均線濾網後頁面出錯：{at.exception}"

# 用高槓桿＋開啟模擬爆倉，確保真的會踩到爆倉分支
for ni in at.number_input:
    if ni.label == "槓桿倍數":
        ni.set_value(20.0).run()
        break

at.date_input(key="bt_start_date").set_value(dt.date(2023, 1, 1)).run()
at.date_input(key="bt_end_date").set_value(dt.date(2023, 12, 31)).run()

at.button(key="FormSubmitter:backtest_form-試算獲利").click().run()
assert not at.exception, f"勾選新checkbox後送出表單出錯：{at.exception}"
failure_errors = [e.value for e in at.error if "試算失敗" in e.value]
assert not failure_errors, f"送出表單後畫面出現試算失敗錯誤：{failure_errors}"
print("[OK] 2. 勾選＋高槓桿送出表單，整頁無例外、也沒有「試算失敗」錯誤訊息")

liq_errors = [e.value for e in at.error if "爆倉" in e.value]
assert liq_errors, "這個測試情境設計成一定會爆倉，應該要看到爆倉警語，但畫面上沒有"
assert any("分批入場" in e and "投入部分" in e for e in liq_errors), (
    f"開啟分批入場時，爆倉警語文字應該提到「分批入場」跟「投入部分」（不是整個帳戶歸零），"
    f"實際文字：{liq_errors}"
)
print(f"[OK] 3. 確實觸發爆倉，且警語文字正確換成「分批入場」版本：{liq_errors[0][:60]}...")

# 4. 開啟分批入場時，交易明細表要多出「本次進場資金」欄位（這筆交易實際投入的本金，
# 不是含閒置資金的全部本金），且數值要小於等於「本次前本金」
trades_dataframes = [df for df in at.dataframe if "本次前本金" in df.value.columns]
assert trades_dataframes, "頁面上找不到交易明細表"
trades_df = trades_dataframes[0].value
assert "本次進場資金" in trades_df.columns, "開啟分批入場時，交易明細表應該要有「本次進場資金」欄位"
assert (trades_df["本次進場資金"] <= trades_df["本次前本金"] + 1e-6).all(), (
    "本次進場資金應該小於等於本次前本金（全部本金），不應該超過"
)
print("[OK] 4. 交易明細表正確多出「本次進場資金」欄位，且數值不超過「本次前本金」")

print("\n全部驗證通過")
