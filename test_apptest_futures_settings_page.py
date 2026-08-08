# -*- coding: utf-8 -*-
"""
驗證新增的「合約實盤設定」頁面（pages/5_合約實盤設定.py）：
1. 頁面能正常載入、不會拋出例外（這個頁面完全不會建立真的BinanceFuturesAdapter/
   python-binance Client，不需要stub任何網路呼叫，見頁面docstring說明）
2. 槓桿倍數number_input預設值等於live_settings.get_futures_leverage()目前的值
3. 調整槓桿並按「儲存」後，live_settings.json正確寫入新值，頁面顯示的「目前設定值」
   也正確更新
4. 環境狀態區塊在沒有設定合約金鑰時，正確顯示「尚未設定」而不是拋出例外
"""
import os

import live_settings as ls
from streamlit.testing.v1 import AppTest

# 確保從乾淨狀態開始（不受其他測試殘留的live_settings.json影響）
if ls.SETTINGS_PATH.exists():
    os.remove(ls.SETTINGS_PATH)

at = AppTest.from_file("pages/5_合約實盤設定.py", default_timeout=60)
at.run()
assert not at.exception, f"頁面載入不應該有例外：{at.exception}"
print("[OK] 1. 頁面正常載入，無例外")

leverage_inputs = [ni for ni in at.number_input if ni.label == "新的槓桿倍數"]
assert leverage_inputs, "頁面上找不到「新的槓桿倍數」number_input"
assert leverage_inputs[0].value == ls.DEFAULT_FUTURES_LEVERAGE, (
    f"預設槓桿倍數應該等於live_settings的預設值{ls.DEFAULT_FUTURES_LEVERAGE}，"
    f"實際{leverage_inputs[0].value}"
)
print(f"[OK] 2. 槓桿倍數number_input預設值正確＝{leverage_inputs[0].value}")

# 環境狀態：沒有設定合約金鑰時，API環境應該顯示「尚未設定」，不應該拋出例外
env_metrics = [m for m in at.metric if m.label == "API環境"]
assert env_metrics, "頁面上找不到「API環境」metric"
assert "尚未設定" in env_metrics[0].value, f"沒有設定合約金鑰時應該顯示尚未設定，實際{env_metrics[0].value}"
print(f"[OK] 4. 環境狀態區塊正確顯示：{env_metrics[0].value}（沒有拋出例外）")

# 調整槓桿並儲存
leverage_inputs[0].set_value(15.0).run()
assert not at.exception, f"調整槓桿後頁面出錯：{at.exception}"

save_buttons = [b for b in at.button if "儲存槓桿設定" in b.label]
assert save_buttons, "頁面上找不到「儲存槓桿設定」按鈕"
save_buttons[0].click().run()
assert not at.exception, f"按下儲存後頁面出錯：{at.exception}"

assert ls.get_futures_leverage() == 15.0, (
    f"按下儲存後，live_settings.json應該正確寫入15.0，實際讀到{ls.get_futures_leverage()}"
)
print("[OK] 3. 調整槓桿並按儲存後，live_settings.json正確寫入新值15.0")

success_msgs = [s.value for s in at.success]
assert any("15" in m for m in success_msgs), f"應該顯示包含15的成功訊息，實際{success_msgs}"
print(f"[OK] 3b. 頁面正確顯示儲存成功訊息：{success_msgs}")

if ls.SETTINGS_PATH.exists():
    os.remove(ls.SETTINGS_PATH)

print("\n全部驗證通過")
