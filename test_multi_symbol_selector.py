# -*- coding: utf-8 -*-
"""
驗證新增的交易對選擇功能（2026-08-03新增：使用者要求在「策略獲利試算」跟首頁
「即時K線走勢」新增ETH/XRP/BNB，預設仍是BTC）：

1. dashboard_common.SUPPORTED_SYMBOLS 內容正確、BTC是第一個（預設）
2. dashboard_common.fetch_kline_df / fetch_historical_df 簽名確實改成「symbol當
   第一個參數」（用inspect檢查，不用真的連網路）
3. pages/2_策略獲利試算.py：表單裡有「交易對」selectbox，選項跟預設值正確
4. pages/1_歷史K線查詢.py／pages/3_均線交叉策略比較.py：沒有交易對選擇UI（維持
   只看BTC，這次沒有要求這兩頁也能選幣），且程式碼呼叫 fetch_historical_df 時
   確實有明確傳CHART_SYMBOL（沙盒測試不了實際抓資料，用程式碼原始碼字串檢查）
"""
import inspect

import dashboard_common
from streamlit.testing.v1 import AppTest

# ---------------------------------------------------------------
# 1. SUPPORTED_SYMBOLS 內容
# ---------------------------------------------------------------
assert list(dashboard_common.SUPPORTED_SYMBOLS.keys())[0] == "BTC", "BTC必須是第一個（預設選項）"
assert dashboard_common.SUPPORTED_SYMBOLS == {
    "BTC": "BTCUSDT",
    "ETH": "ETHUSDT",
    "XRP": "XRPUSDT",
    "BNB": "BNBUSDT",
}
print(f"[OK] 1. SUPPORTED_SYMBOLS = {dashboard_common.SUPPORTED_SYMBOLS}")

# ---------------------------------------------------------------
# 2. 函式簽名確認 symbol 是第一個參數
# ---------------------------------------------------------------
sig_kline = inspect.signature(dashboard_common.fetch_kline_df.__wrapped__)
sig_hist = inspect.signature(dashboard_common.fetch_historical_df.__wrapped__)
assert list(sig_kline.parameters.keys())[0] == "symbol"
assert list(sig_hist.parameters.keys())[0] == "symbol"
print("[OK] 2. fetch_kline_df / fetch_historical_df 的第一個參數都是symbol")

# ---------------------------------------------------------------
# 3. pages/2 表單裡的交易對selectbox
# ---------------------------------------------------------------
at = AppTest.from_file("pages/2_策略獲利試算.py", default_timeout=60)
at.run()
assert not at.exception, f"頁面載入不應該有例外：{at.exception}"

symbol_select = at.selectbox(key="bt_symbol_select")
assert list(symbol_select.options) == ["BTC", "ETH", "XRP", "BNB"], (
    f"選項應該是BTC/ETH/XRP/BNB，實際{list(symbol_select.options)}"
)
assert symbol_select.value == "BTC", f"預設值應該是BTC，實際{symbol_select.value}"
print("[OK] 3. pages/2「交易對」selectbox 選項＝BTC/ETH/XRP/BNB，預設值＝BTC")

# ---------------------------------------------------------------
# 4. pages/1、pages/3 沒有新增交易對UI，但呼叫fetch_historical_df時有明確傳CHART_SYMBOL
# ---------------------------------------------------------------
for path in ["pages/1_歷史K線查詢.py", "pages/3_均線交叉策略比較.py"]:
    src = open(path, encoding="utf-8").read()
    assert "fetch_historical_df(CHART_SYMBOL," in src, (
        f"{path} 呼叫fetch_historical_df時應該明確傳CHART_SYMBOL（維持只看BTC，這次沒有"
        f"要求這兩頁也能選幣），確保交易對參數改成必填後這兩頁不會意外壞掉"
    )
    print(f"[OK] 4. {path} 確實明確傳CHART_SYMBOL給fetch_historical_df，維持只看BTC")

print("\n全部驗證通過")
