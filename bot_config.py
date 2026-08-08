"""
共用設定：交易對、策略參數、風控參數

run_bot.py / run_bot_scheduled.py / dashboard.py 都從這裡讀取同一份設定，
避免三個檔案各自寫一份參數、之後改一邊忘了改另一邊導致「儀表板顯示的策略」
跟「實際在跑的策略」對不起來。

要調整策略/風控參數，只需要改這個檔案。
"""

SYMBOL = "BTCUSDT"
QUOTE_ASSET = "USDT"

# 機器人實際使用的策略：可選 "ma_cross" 或 "squeeze_momentum"
# 想切換策略，只要改這一行，run_bot.py / run_bot_scheduled.py / dashboard.py
# 都會透過 strategy_engine.get_active_strategy() 自動套用
ACTIVE_STRATEGY = "ma_cross"

# 均線交叉策略參數
STRATEGY_NAME = "ma_cross"
STRATEGY_FAST_WINDOW = 5
STRATEGY_SLOW_WINDOW = 20

# Squeeze Momentum 策略參數（LazyBear，已修正原始 Pine Script 的 BB 乘數 bug）
SQZ_BB_LENGTH = 20
SQZ_BB_MULT = 2.0
SQZ_KC_LENGTH = 20
SQZ_KC_MULT = 1.5
SQZ_USE_TRUE_RANGE = True

# 單一均線趨勢策略參數（strategy_engine.LongMATrendStrategy）：只用在「策略獲利試算」
# 頁面的獨立策略選單，是回測用的獨立策略，沒有接到 ACTIVE_STRATEGY／機器人不會用到
LONG_MA_TREND_PERIOD = 50

# KD 指標參數。原本僅供儀表板KD面板顯示用，不影響機器人下單邏輯；2026-08-02起，
# 下面 LIVE_ENTER_ON_MA5_RED_TO_MAROON_KD 這條額外進場規則會用到同一組參數，
# 所以「不影響機器人下單邏輯」這句話已經不成立了——只要那個開關是 True，這裡改了
# 參數，機器人下一次排程觸發時真的會用新參數判斷 K>D。
KD_N = 9
KD_M1 = 3
KD_M2 = 3

# ---------------------------------------------------------------------------
# 機器人「實際下單訊號」的額外進場濾網／出場規則（2026-08-02新增）
#
# 這些邏輯原本只存在「策略獲利試算」（pages/2）那個回測工具裡，機器人實際下單
# （run_bot.py / run_bot_scheduled.py）完全不會套用，只單純看 ACTIVE_STRATEGY
# 算出來的原始 BUY/SELL/HOLD。這裡把使用者在回測頁面確認過的那組濾網/出場規則
# （見畫面截圖：進場3個、出場3個，全部預設開啟）真的接進機器人的訊號判斷流程，
# 由 live_signal_rules.determine_final_signal() 實作，trading_engine.run_once()
# 跟 dashboard.py「策略即時狀態」預覽都會呼叫這個函式，確保兩邊看到的訊號一致。
#
# 跟回測引擎（backtest_engine.py）的關鍵差異：機器人是現貨、沒有槓桿，所以下面
# LIVE_STOP_LOSS_PCT 是「價格本身的跌幅百分比」，不像回測那樣還要乘上槓桿倍數。
# ---------------------------------------------------------------------------

# 總開關：關閉時完全恢復成只用 ACTIVE_STRATEGY 的原始訊號，不套用任何濾網/出場規則
ENABLE_LIVE_ENTRY_EXIT_RULES = True

# 進場濾網（策略本身發出BUY訊號時，以下開啟的條件都要通過才會真的進場；
# 只影響「策略訊號進場」這條路徑，不影響下面的額外進場規則）
LIVE_REQUIRE_CLOSE_ABOVE_MA5_MA20 = True
LIVE_REQUIRE_CLOSE_ABOVE_LONG_MA = True
LIVE_LONG_MA_PERIOD = 50

# 額外進場規則（獨立路徑，跟策略本身訊號互相獨立、哪個先觸發用哪個；只有這條規則
# 會額外受 LIVE_REQUIRE_CLOSE_ABOVE_LONG_MA 限制，是使用者特別要求的耦合，
# 跟其他一般進場濾網不共用同一套邏輯）
LIVE_ENTER_ON_MA5_RED_TO_MAROON_KD = True
# Squeeze動能值門檻，原始尺度（畫面上「動能門檻（千）」輸入框填-10，這裡要用-10000）
LIVE_ENTER_SQUEEZE_RED_TO_MAROON_MAX_VAL = -10000.0

# 出場規則（依優先權排列，持倉中任何一個觸發就以該規則的理由直接SELL全部平倉，
# 不會等策略本身的SELL訊號；都沒觸發才看策略本身訊號）
LIVE_EXIT_ON_FIXED_STOP_LOSS = True
LIVE_STOP_LOSS_PCT = 60.0  # 現貨無槓桿，直接是價格本身的跌幅百分比
LIVE_EXIT_ON_SQUEEZE_LIME_TO_GREEN = True
# 原始尺度（畫面上「動能門檻（千）」輸入框填15，這裡要用15000）
LIVE_SQUEEZE_LIME_TO_GREEN_MIN_VAL = 15000.0
LIVE_EXIT_ON_CLOSE_BELOW_MA5_MA20 = True

# 比特幣歷史減半日期（每約四年一次，區塊獎勵減半，日期為UTC）：用於「策略獲利試算」
# 頁面的圖表上特別標記減半時間點，方便回測時對照「減半前後」的價格走勢與策略表現。
# 只會畫出落在該次回測區間內的減半日期；下一次（第五次）預估落在2028年前後，
# 尚未發生所以不列入。
BITCOIN_HALVING_DATES = [
    ("2012-11-28", "第一次減半"),
    ("2016-07-09", "第二次減半"),
    ("2020-05-11", "第三次減半"),
    ("2024-04-20", "第四次減半"),
]

# 風控參數
RISK_MAX_POSITION_PCT = 0.1
RISK_DAILY_LOSS_LIMIT_PCT = 0.05
RISK_MIN_CONFIDENCE = 0.5

# 排程參數（僅 run_bot_scheduled.py 使用）：機器人多久拉一次K線、判斷一次訊號。
# 2026-08-02起改成"1w"（週線），原本是"1h"。要用哪個字串要對應
# run_bot_scheduled.py 的 CRON_TRIGGER_KWARGS 裡有沒有這個週期的觸發規則，
# 沒有的話 run_bot_scheduled.py 啟動時會直接拋出 ValueError 擋下來，
# 不會用一個沒設定觸發規則的週期默默跑錯。也要注意K線週期越長，
# MA/Squeeze/長期均線等指標需要的「暖身根數」跟真實時間換算起來越久
# （例如週線的長期均線週期50，代表要等50週、將近一年的歷史資料才會有第一個
# 有效值，不像日線/小時線那樣很快就有資料可用）。
SCHEDULE_INTERVAL = "1w"
DRY_RUN = True

# 儀表板K線圖看盤用的環境：固定抓「正式環境」的真實市場行情（Testnet 價格是沙盒假資料，
# 跟真實市場對不上、甚至會有不合理的異常尖峰），跟下單環境（DRY_RUN/Testnet）互相獨立，
# 看盤永遠看真實價格，不影響實際下單仍在 Testnet 測試的安全性。
CHART_USE_TESTNET = False

# 儀表板顯示用的時區：機器人內部/資料庫時間一律是 UTC（不受這裡影響），
# 但畫給人看的K線圖、交易/訊號紀錄時間，會轉換成這個時區，方便跟
# TradingView、幣安 App 等看盤軟體顯示的當地時間對照，不會覺得「時間對不上」。
DISPLAY_TIMEZONE = "Asia/Taipei"

# ---------------------------------------------------------------------------
# 合約(Futures)機器人專屬設定，2026-08-06新增
#
# 使用者明確要求現貨、合約要「各自獨立跑」：各自獨立的排程程式
# （run_bot_scheduled.py／run_bot_scheduled_futures.py）、各自獨立的部位追蹤
# （trade_log的market_type欄位區分）、各自獨立的風控參數、各自獨立的
# DRY_RUN開關（下面LIVE_FUTURES_DRY_RUN，不受上面現貨DRY_RUN影響，避免
# 「只想切換現貨去實盤，結果因為看錯變數不小心連合約也一起變成真的下單」
# 這種誤操作）。策略訊號判斷邏輯（ACTIVE_STRATEGY、LIVE_*系列進場濾網/
# 出場規則）現貨、合約兩邊共用同一套，沒有另外複製一份FUTURES_LIVE_*，
# 這是刻意的設計簡化——如果之後需要合約用不同的訊號規則，再另外拉出獨立設定。
#
# 保證金模式固定用逐倉(ISOLATED)：每個部位獨立分配保證金，這筆爆倉最多虧掉
# 分配給它的保證金，不會牽連帳戶其他資金，風險比較好控制，這系統目前不開放
# 切換成全倉(CROSSED)。
FUTURES_SYMBOL = "BTCUSDT"
FUTURES_QUOTE_ASSET = "USDT"
FUTURES_MARGIN_TYPE = "ISOLATED"

# 合約槓桿倍數「不」放在這裡——使用者要求要能像回測工具一樣即時調整，不用
# 改設定檔、重啟排程程式，見 live_settings.py（get_futures_leverage() /
# set_futures_leverage()）跟 pages/5_合約實盤設定.py。

# 合約機器人自己的dry_run開關，預設True（先在Testnet觀察），故意不共用上面
# 現貨的DRY_RUN，兩邊各自獨立切換，避免誤觸
LIVE_FUTURES_DRY_RUN = True

# 合約機器人自己的排程週期，預設跟現貨一樣是週線，可以自行改成不同週期
# （要注意run_bot_scheduled_futures.py的CRON_TRIGGER_KWARGS要有對應的觸發規則）
FUTURES_SCHEDULE_INTERVAL = "1w"

# 合約機器人自己的風控參數，故意跟現貨的RISK_*系列分開（合約有槓桿，同樣的
# max_position_pct在合約情境下風險意義不一樣，需要能各自獨立調整）
RISK_FUTURES_MAX_POSITION_PCT = 0.1
RISK_FUTURES_DAILY_LOSS_LIMIT_PCT = 0.05
RISK_FUTURES_MIN_CONFIDENCE = 0.5
