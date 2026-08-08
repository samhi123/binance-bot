# -*- coding: utf-8 -*-
"""
輕量驗證 dashboard.py「策略即時狀態」區塊新增的持倉標籤格式化邏輯，不依賴
真實網路連線（dashboard.py 本身「策略即時狀態」那段會呼叫真實 BinanceAdapter
拉即時K線，在這個沙盒環境不一定能連上，所以這裡直接把同一段格式化邏輯的
三種情境抽出來單獨驗證：持倉中有進場價／持倉中進場價是None（理論上不該發生
但要防禦）／空手，確保不會像修正前那樣在entry_price是None時對None做
:.2f格式化拋出TypeError）。
"""


def format_position_label(in_position: bool, entry_price):
    if in_position and entry_price is not None:
        return f"🟢 是（進場價 {entry_price:.2f}）"
    elif in_position:
        return "🟢 是（進場價未知）"
    else:
        return "⚪ 空手"


assert format_position_label(True, 100.0) == "🟢 是（進場價 100.00）"
print("[OK] 1. 持倉中且有進場價，正確格式化")

assert format_position_label(True, None) == "🟢 是（進場價未知）"
print("[OK] 2. 持倉中但進場價是None（防禦情境），不會拋出TypeError")

assert format_position_label(False, None) == "⚪ 空手"
print("[OK] 3. 空手狀態正確顯示")

print("\n全部驗證通過")
