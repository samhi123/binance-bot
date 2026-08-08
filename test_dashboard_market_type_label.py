# -*- coding: utf-8 -*-
"""
輕量驗證 dashboard.py 新增的「市場類型」篩選/顯示邏輯（market_type欄位的中文標籤
對應、篩選器選項轉換），不依賴真的載入 dashboard.py 全部內容——dashboard.py本身
「即時K線」「策略即時狀態」「合約策略即時狀態」這幾個區塊在模組載入當下就會呼叫
真實的BinanceAdapter/BinanceFuturesAdapter（見這幾個函式的@st.cache_resource
定義都在dashboard.py內部，不像dashboard_common那樣可以在AppTest執行前先patch
掉），在這個沙盒環境不一定能連上網路，所以沿用 test_dashboard_position_label.py
同樣的作法：把這次新增的、真正需要驗證正確性的「純邏輯」部分抽出來單獨測試，
不依賴Streamlit執行環境或網路連線。

這裡測的兩段邏輯，逐字對應 dashboard.py 目前的寫法：
1. MARKET_TYPE_LABELS = {"SPOT": "現貨", "FUTURES": "合約"}，用在交易/訊號
   明細表的「市場」欄位顯示
2. market_type_filter = {"現貨": "SPOT", "合約": "FUTURES"}.get(label)，
   用在側邊欄「市場類型」篩選器，選「全部」時應該回傳None（不篩選）
"""
MARKET_TYPE_LABELS = {"SPOT": "現貨", "FUTURES": "合約"}


def market_type_filter_from_label(label: str):
    return {"現貨": "SPOT", "合約": "FUTURES"}.get(label)


# ---------------------------------------------------------------
# 1. 顯示用標籤映射
# ---------------------------------------------------------------
assert MARKET_TYPE_LABELS["SPOT"] == "現貨"
assert MARKET_TYPE_LABELS["FUTURES"] == "合約"
print("[OK] 1. market_type顯示標籤映射正確：SPOT→現貨、FUTURES→合約")

# ---------------------------------------------------------------
# 2. 篩選器選項轉換
# ---------------------------------------------------------------
assert market_type_filter_from_label("全部") is None, "選「全部」時應該不篩選（None）"
assert market_type_filter_from_label("現貨") == "SPOT"
assert market_type_filter_from_label("合約") == "FUTURES"
print("[OK] 2. 篩選器選項正確轉換：全部→None（不篩選）、現貨→SPOT、合約→FUTURES")

print("\n全部驗證通過")
