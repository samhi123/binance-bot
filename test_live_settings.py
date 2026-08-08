# -*- coding: utf-8 -*-
"""
驗證 live_settings.py（合約槓桿即時可調設定，2026-08-06新增）：
1. 檔案不存在時，get_futures_leverage()回傳預設值
2. set_futures_leverage()寫入後，get_futures_leverage()讀到新值（模擬跨process
   溝通：這裡直接用同一個process測試讀寫API本身的正確性，真正跨process的情境
   是run_bot_scheduled_futures.py跟dashboard頁面各自是獨立process，經由同一份
   JSON檔案溝通，這裡測不到「真的兩個process」，但檔案讀寫邏輯是共用的，這裡
   驗證的是這個核心邏輯）
3. 超出範圍(1~125)拋出ValueError，檔案內容不會被錯誤值污染
4. 檔案損壞(非合法JSON)時，優雅退回預設值，不會拋出例外把呼叫端搞掛
"""
import os

import live_settings as ls

ORIGINAL_PATH = ls.SETTINGS_PATH


def _cleanup():
    if ls.SETTINGS_PATH.exists():
        os.remove(ls.SETTINGS_PATH)


_cleanup()

# ---------------------------------------------------------------
# 1. 檔案不存在時，回傳預設值
# ---------------------------------------------------------------
assert not ls.SETTINGS_PATH.exists()
assert ls.get_futures_leverage() == ls.DEFAULT_FUTURES_LEVERAGE
print(f"[OK] 1. 檔案不存在時，get_futures_leverage()正確回傳預設值{ls.DEFAULT_FUTURES_LEVERAGE}")

# ---------------------------------------------------------------
# 2. 寫入後讀到新值
# ---------------------------------------------------------------
ls.set_futures_leverage(7.0)
assert ls.SETTINGS_PATH.exists()
assert ls.get_futures_leverage() == 7.0
print("[OK] 2. set_futures_leverage(7.0) 後，get_futures_leverage()正確讀到7.0")

ls.set_futures_leverage(20.0)
assert ls.get_futures_leverage() == 20.0
print("[OK] 2b. 再次set_futures_leverage(20.0)覆寫後，正確讀到最新值20.0")

# ---------------------------------------------------------------
# 3. 超出範圍拋出ValueError，且不會污染已寫入的檔案內容
# ---------------------------------------------------------------
for bad in [0.5, 0.0, -5.0, 126.0, 1000.0]:
    try:
        ls.set_futures_leverage(bad)
        raise AssertionError(f"leverage={bad} 應該要拋出ValueError")
    except ValueError as e:
        print(f"[OK] 3. leverage={bad} 正確拋出ValueError: {e}")

assert ls.get_futures_leverage() == 20.0, "無效值嘗試寫入失敗後，原本的合法值應該維持不變"
print("[OK] 3b. 無效值寫入失敗後，檔案內容維持原本的合法值(20.0)不受污染")

# ---------------------------------------------------------------
# 4. 檔案損壞時優雅退回預設值
# ---------------------------------------------------------------
with open(ls.SETTINGS_PATH, "w", encoding="utf-8") as f:
    f.write("這不是合法的JSON{{{")

assert ls.get_futures_leverage() == ls.DEFAULT_FUTURES_LEVERAGE, (
    "檔案損壞時應該優雅退回預設值，不應該拋出例外"
)
print("[OK] 4. 檔案內容損壞（非合法JSON）時，正確優雅退回預設值，不拋出例外")

_cleanup()
print("\n全部驗證通過")
