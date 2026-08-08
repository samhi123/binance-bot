"""
回測損益試算引擎 (Backtest Engine)

只用來做「歷史資料 + 策略訊號 → 假設投入某本金、用某槓桿倍數交易，事後會賺賠多少」的
試算，純粹是儀表板上的參考工具，不會影響機器人實際下單邏輯（機器人只在 Testnet 用現貨
dry-run，不會真的用槓桿）。

計算假設（務必讓使用者在畫面上看到，避免誤會成保證獲利）：
1. 只做多單，跟 SqueezeMomentumStrategy／機器人目前下單邏輯一致，沒有放空。
2. 每次進場都用「當下本金 × 這筆交易實際套用的槓桿倍數」當部位名目金額（滾動複利：賺賠
   都會滾入下一次本金）。「實際套用的槓桿倍數」預設就是使用者設定的 leverage，但如果
   開啟第3點的動態槓桿，會依進場當下的波動度調整，不是每一筆都固定用同一個數字。
3. （可選）依波動度動態調整槓桿：不是每一筆都用固定的 leverage 進場，改成依「進場當下
   的波動度（用ATR／收盤價的百分比衡量）」動態調降槓桿——波動度越高（近期振幅越大，
   代表這段行情越不穩），這筆交易實際套用的槓桿就越低，藉此縮小「進場位置剛好不好」時
   單筆交易的最大虧損金額，不影響進不進場的判斷。波動度低時用滿額槓桿，波動度高時用
   使用者設定的下限槓桿，中間線性內插；後面第5、6點提到的停損／爆倉門檻，都會跟著改用
   這筆交易當下實際套用的槓桿去換算，不是用設定的最大槓桿。
4. 進場／出場都扣一筆手續費（預設 0.1%，模擬幣安現貨費率，實際費率依帳戶等級／是否用BNB
   折抵而不同，僅供參考）。
5. （可選）固定百分比停損：持倉中只要「這根K棒的最低價換算成這筆交易實際套用的槓桿後的
   本金虧損幅度」達到使用者設定的門檻（預設15%），不管任何出場訊號有沒有出現、也不用等
   真的爆倉，就直接用停損價（若這根跳空開盤已經低於停損價，改用開盤價成交）提早平倉，
   鎖住這筆交易的最大虧損上限。優先權是所有規則裡最高的，比第6點的爆倉檢查更早，也比
   其他任何出場規則都早；只要停損百分比設得比槓桿對應的爆倉跌幅小（系統會擋掉不合理的
   設定），這筆交易永遠會先停損出場、不會真的爆到本金歸零。跟其他出場規則是互相獨立的
   路徑，可以同時開啟，也不影響進不進場的判斷。
6. 持倉期間若「這根K棒的最低價」相對進場價的跌幅 ≥ 1/這筆交易實際套用的槓桿倍數（例如
   10倍槓桿約10%反向波動），且沒有先觸發第5點的固定停損，視為爆倉：本金當次歸零、強制
   平倉。本金歸零後不會再有真的資金去交易（後面不會再有真正損益），但同一套進出場規則
   仍會逐根K棒繼續檢查下去，把「訊號本來還會怎麼進出場」記錄成「僅供參考」的交易（本次
   前後本金、損益都固定是0），畫在圖上時用灰色標記跟真正有資金的交易區分開，方便觀察
   策略之後的行為，不會因為爆倉就整段沒訊號可看。
7. 策略訊號在每一根K棒，只用「當下往前推 lookback_bars 根」的資料重新計算（跟機器人
   run_once() 實際運作時的滑動視窗一致），不會用到未來資料，避免回測偏誤。
8. （可選）額外進場規則：只要「K值與D值皆在指定閾值以下（預設20），且發生黃金交叉（K由
   下往上穿越D）」，視為超賣區反轉訊號，就以收盤價進場，跟策略本身的進場訊號是互相獨立的
   路徑，哪個先觸發用哪個。閾值可自行調整。KD計算方式跟儀表板KD面板一致（`bot_config.py`
   的 KD_N/KD_M1/KD_M2 參數）。
9. （可選）額外進場規則：只要「收盤價同時高於MA5與MA20，且K>D」，就以收盤價進場，跟策略
   本身的進場訊號是互相獨立的路徑，哪個先觸發用哪個。
10. （可選）額外進場規則：只要「收盤價高於MA5、Squeeze Momentum動能柱由亮紅（red）轉
   黑紅（maroon，空頭動能開始減弱但還沒翻正）且轉換那一根的動能值夠負（預設至少-10000，
   代表跌深反彈）、且K>D」四個條件同時成立，就以收盤價進場，跟策略本身的進場訊號、其他
   額外進場規則都是互相獨立的路徑，哪個先觸發用哪個；但若第14點「收盤價須高於長期均線」
   有開啟，這個規則也會一併受這個濾網限制。用意是比原生均線交叉訊號更早進場：均線交叉
   通常要等漲勢確立一段才觸發，這個規則改看「下跌動能剛開始減弱」（比等動能真的翻正更早，
   這個轉換跟 SqueezeMomentumColorStrategy 的②號進場路徑同一個判斷），代價是更敏感、
   容易在下跌途中的短暫反彈被雜訊誤觸發；動能門檻是為了只在跌得夠深時才放行，避免淺跌的
   小拉回也誤觸發。
11. （可選）進場過濾條件：策略訊號要進場時，額外要求「收盤價同時高於MA5與MA20」才真的
   進場，否則即使策略發出BUY訊號，這根也先不進場（多一層趨勢確認）。只影響策略訊號路徑。
12. （可選）進場過濾條件：策略訊號要進場時，若「MA20呈現下降趨勢（這根MA20比前一根MA20
   低）」就不進場，等MA20不是下降趨勢再進場。只影響策略訊號路徑，可以跟第11點同時開啟
   （兩個條件都要滿足才會進場）。
13. （可選）進場過濾條件：策略訊號要進場時，若「MA20的下降斜率角度」超過使用者設定的門檻
   （預設5度，可自行調整）就不進場，等斜率角度不超過門檻再進場。斜率角度算法：把「這根
   MA20相對前一根MA20的漲跌幅（百分比）」取反正切（atan）換算成角度，用百分比正規化、
   不是直接拿價格差算角度，這樣幣價高低不同時角度才有可比性。只影響策略訊號路徑，可以跟
   第11、12點同時開啟（全部條件都要滿足才會進場）。
14. （可選）進場過濾條件：策略訊號要進場時，額外要求「收盤價同時高於長期均線（預設MA50，
   週期可自行調整）」才真的進場，否則即使策略發出BUY訊號、MA20也沒有下降，這根也先不進場。
   用意是過濾「熊市反彈假突破」：均線交叉策略本身只看短期的MA5/MA20，黃金交叉發生那一根
   MA20常常剛好已經走平或轉向上翻（不再算下降趨勢，第12、13點的濾網因此攔不到），但大盤
   可能還是在更長期的空頭趨勢裡，這種反彈進場容易被後續下跌打到。只影響策略訊號路徑，可以
   跟第11、12、13點同時開啟（全部條件都要滿足才會進場）。
15. （可選）進場過濾條件：策略訊號要進場時，除了第14點「收盤價站上長期均線」，再額外要求
   「長期均線本身的斜率也要是上升的」才真的進場，否則這根先不進場。用意是補強第14點：
   那個規則只看「站不站得上」，沒看長期均線自己是不是真的在往上走——盤整／區間震盪時，
   價格常常會短暫站上一條已經走平的長期均線、MA5/MA20又剛好黃金交叉，這種情況很容易是
   假突破。這個規則額外要求長期均線的斜率也要是正的（角度門檻可調，預設只要求方向為正）
   才放行，能過濾掉「長期均線走平時剛好站上」的情況，真正的長期多頭趨勢（長期均線本身
   明顯上揚）不會被擋到。只影響策略訊號路徑，可以跟第11、12、13、14點同時開啟（全部
   條件都要滿足才會進場）。
16. （可選）進場過濾條件：策略訊號要進場時，額外要求「MA5 > MA20 > 長期均線」三條均線
   由短到長、由高到低依序排列（多頭排列），才真的進場。用意：第14點只檢查收盤價站不站
   得上長期均線，沒檢查三條均線彼此的相對位置——盤整或均線剛交叉纏繞時，價格可能同時
   站上三條均線，但均線還沒真正拉開呈現趨勢排列，容易只是短暫假突破；這個規則比第14點
   更嚴格，是多一層更明確的多頭趨勢確認。共用第14點同一個長期均線週期設定，只影響策略
   訊號路徑，可以跟第11、12、13、14、15點同時開啟（全部條件都要滿足才會進場）。
17. （可選）提早出場規則：持倉中若「這根K棒的最低價同時跌破MA5與MA20」，不用等這根收盤、
   也不用等策略本身的出場訊號，直接以這根最低價提早平倉。最低價本來就是這根K棒還沒收完
   就已經出現的價格，比其他要等收盤才判斷的出場規則反應更快，所以優先權僅次於第5點的
   固定停損跟第6點的爆倉檢查、放在其他出場規則最前面檢查；用意是解決「暴跌時要等這根
   K棒完全收盤才出場」的滯後問題，代價是比較敏感、容易被盤中的長下影線雜訊誤觸發。
18. （可選）Squeeze Momentum提早出場規則：持倉中若「動能柱顏色從亮綠（lime，動能正且
   持續加速）轉成黑綠（green，動能還是正的，但開始減弱），且轉換那根的動能值大於等於
   使用者設定的門檻（預設15000，畫面上以「千」為單位輸入、預設顯示15，可自行調整）」，
   不用等動能真的翻負、也不用等策略本身的出場訊號，直接以收盤價提早平倉。用意是逃頂：
   等動能真的翻負（例如KD死叉、收盤價跌破均線）通常已經跌了一段，這個規則改成「漲的力道
   剛開始變弱」就先出場，反應比其他收盤價類的出場規則都早，優先權僅次於第5、6、17點；
   代價是可能提早出場、少賺後面動能又重新加速的部分。額外的動能值門檻是為了避免動能在
   零附近小幅震盪、lime/green來回跳動時太敏感，一直誤觸發出場——動能要先真的夠強，這個
   規則抓到的「開始減弱」才有意義；注意動能值的原始尺度跟標的物價格量級高度相關（BTC這種
   數萬美元的幣，動能常態就在幾千到幾萬之間），換標的或K線週期可能要重新調整門檻。跟其他
   出場規則是互相獨立的路徑，可以同時開啟，哪個先觸發用哪個。Squeeze Momentum算法
   （BB/KC參數）跟儀表板Squeeze面板一致（`bot_config.py` 的
   SQZ_BB_LENGTH/SQZ_BB_MULT/SQZ_KC_LENGTH/SQZ_KC_MULT/SQZ_USE_TRUE_RANGE）。
19. （可選）提早出場規則：持倉中若「收盤價同時跌破MA5與MA20」，不用等策略本身的出場訊號，
   直接以收盤價提早平倉，跟策略本身的出場訊號是互相獨立的路徑，哪個先觸發用哪個。
20. （可選）KD死叉出場規則：持倉中若「K值與D值皆在80以上，且發生死叉（K由上往下穿越D）」，
   視為超買區反轉訊號，不用等策略本身的出場訊號，直接以收盤價提早平倉，跟其他出場規則是
   互相獨立的路徑，哪個先觸發用哪個。KD計算方式跟儀表板KD面板一致（`bot_config.py` 的
   KD_N/KD_M1/KD_M2 參數）。
21. 持倉最大回撤追蹤：每筆交易存續期間內，逐根K棒用「這根最低價」換算這筆交易實際套用的
   槓桿後的本金回撤幅度，只記錄整段持倉期間出現過的「最深」一次（`BacktestTrade.
   max_drawdown_pct` / `max_drawdown_time`），不會被之後價格回升覆蓋掉。即使這筆交易
   最後是獲利出場，這兩個欄位仍會如實記錄過程中最驚險曾經回撤到多少、發生在哪一天，方便
   設定第5點的固定停損百分比時有歷史依據參考，不用憑空猜測門檻該設多少。
22. 這是根據歷史資料的模擬結果，不代表未來績效；槓桿交易風險極高，可能損失全部本金，
   僅供研究／策略觀察參考，不構成投資建議。
23. （可選，預設關閉）停損後歸隊補進場：空手時，若「上一筆交易是被第5點的固定停損出場
   的」（其他任何出場原因都不會啟用這條規則），且「收盤價已經漲回當初那次停損的出場價
   之上」，且「長期均線本身也確認轉為上升趨勢（跟 stoploss_reentry_ma_lookback_bars
   根之前比，漲幅要超過 stoploss_reentry_ma_min_rise_pct%）」，就以收盤價補進場，
   當作額外的進場規則試算，跟策略本身的進場訊號、其他額外進場規則都是互相獨立的路徑。
   用意：策略本身的進場路徑都是「事件觸發」（均線交叉、動能轉換），一旦被停損甩出去後，
   如果後續行情沒有再次觸發同一種事件（例如MA5/MA20已經交叉過、後面只是延續同個方向
   噴出，不會再交叉一次），機器人會一直空手到底、錯過整段後續漲幅。這條規則只在「明確
   被停損出場」這個特定情境下補一個安全網，其他正常出場（策略訊號、Squeeze逃頂、跌破
   均線、KD死叉）都不受影響，範圍刻意縮得很窄——經過真實歷史資料回測比較，如果把「長期
   均線需上升」這個條件套用到策略本身「所有」進場（而不是只套用在這個窄範圍的補進場
   情境），反而會系統性擋掉每一段大行情最早、報酬率最高的那一段（因為長期均線本身轉向
   通常會落後價格反轉一大截），實測會讓總報酬大幅減少，所以刻意不採用那種做法。
"""
import math
from dataclasses import dataclass
from typing import List, Optional

import pandas as pd

import bot_config as cfg
from strategy_engine import Strategy, compute_kd, compute_squeeze_momentum

FEE_RATE = 0.001  # 0.1%，模擬幣安現貨手續費率


@dataclass
class BacktestTrade:
    entry_time: pd.Timestamp
    entry_price: float
    entry_reason: str  # "策略訊號進場" / "KD黃金交叉（{閾值}以下）進場" / "收盤價高於MA5及MA20且K>D進場" / "收盤價高於MA5且Squeeze亮紅轉黑且K>D進場"
    exit_time: pd.Timestamp
    exit_price: float
    exit_reason: str  # "策略訊號出場" / "固定停損提早出場" / "爆倉" / "盤中最低價跌破MA5及MA20提早出場" / "Squeeze Momentum亮綠翻黑提早出場" / "收盤價跌破MA5及MA20提早出場" / "KD死叉（80以上）提早出場" / "資料區間結束（試算強制平倉）"
    capital_before: float
    capital_after: float
    pnl: float
    pnl_pct: float
    reference_only: bool = False  # True＝爆倉後本金已歸零，這筆只是「訊號仍會怎麼進出場」的參考記錄，
    # 不代表真的有資金在交易（本次前/後本金、損益都固定是0），畫圖時用灰色標記跟真正有資金的
    # 交易區分開
    max_drawdown_pct: float = 0.0  # 持倉期間內，換算槓桿後的本金最大回撤百分比（用每根K棒的
    # 最低價估算最壞情況，不是只看收盤價）。即使這筆交易最後是獲利出場，這裡仍會如實記錄
    # 持倉期間中途最深曾經回撤過多少，方便看出「表面上賺錢，但過程中其實很驚險」的交易
    max_drawdown_time: Optional[pd.Timestamp] = None  # 上面最大回撤發生在哪一根K棒（時間點）
    entry_tranche_count: int = 1  # 這筆交易實際用了幾批進場（1~3）。沒開啟分批進場時固定是1，
    # 跟舊版行為一致
    exit_tranche_count: int = 0  # 這筆交易實際用了幾批出場（含最後把剩餘部位全部平倉的那一次）。
    # 沒開啟分批出場、只是被單一規則一次全部出場時，這裡也會是1；理論上任何一筆已平倉的
    # 交易這個值都會是1~3，不會維持預設的0
    invested_capital: float = 0.0  # 這筆交易「實際投入」的本金（不含閒置資金）。沒開啟
    # enable_partial_capital_entry時，這個值跟capital_before相等（全部本金就是實際投入
    # 的部分）；開啟後，capital_before/capital_after代表的是「全部本金」（含閒置資金），
    # 這個欄位才是這筆交易真正拿去算槓桿名目金額、手續費、pnl基礎的那一部分（＝全部本金
    # ×entry_capital_pct%），畫面上「本次進場資金」欄位就是顯示這個值
    first_entry_fill_price: float = 0.0  # 第一批「實際成交」的價格（不是加權平均）。
    # entry_price 欄位是給表格/CSV看的「金額加權平均進場價」，分批進場成交多批之後通常會
    # 比第一批本身的價格更高（因為後面幾批通常是價格漲上去才加碼），但 entry_time 這個
    # 時間點對應的其實是「第一批」那一根K棒——如果K線圖的買進箭頭直接拿 entry_price 當
    # Y座標畫在 entry_time 那個X座標，會變成箭頭浮在那根K棒實際成交價之上（因為用了
    # 之後幾批更高的價格去平均）。這個欄位專門給圖表標記用，確保箭頭Y座標對得上entry_time
    # 那根K棒自己的實際成交價，不受後面加碼影響。沒開啟分批進場時，跟entry_price完全一樣
    final_exit_fill_price: float = 0.0  # 最後一次出場事件（把剩餘部位全部平倉的那一次，
    # 不管是分批獲利了結的最後一批、還是任何一般出場規則觸發的全部平倉）「實際成交」的
    # 價格，不是加權平均。exit_price 欄位是給表格/CSV看的「金額加權平均出場價」（有分批
    # 獲利了結時，會混合前面幾批較低的了結價），但 exit_time 對應的是最後這一次事件的
    # 那一根K棒，理由跟 first_entry_fill_price 對稱，同樣是給圖表標記用


@dataclass
class BacktestResult:
    trades: List[BacktestTrade]
    equity_curve: pd.Series
    initial_capital: float
    final_capital: float
    total_return_pct: float
    win_count: int
    loss_count: int
    liquidated: bool
    max_drawdown_pct: float


def run_backtest(
    df: pd.DataFrame,
    strategy: Strategy,
    initial_capital: float,
    leverage: float,
    fee_rate: float = FEE_RATE,
    apply_fee: bool = True,
    simulate_liquidation: bool = True,
    lookback_bars: int = 100,
    enable_volatility_based_leverage: bool = False,
    volatility_leverage_atr_period: int = 14,
    volatility_leverage_low_vol_pct: float = 2.0,
    volatility_leverage_high_vol_pct: float = 6.0,
    volatility_leverage_min_leverage: float = 1.0,
    enter_on_kd_golden_cross: bool = False,
    kd_golden_cross_threshold: float = 20.0,
    enter_on_close_above_ma5_ma20_and_k_above_d: bool = False,
    enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d: bool = False,
    squeeze_red_to_maroon_max_val: float = -10000.0,
    require_close_above_ma5_ma20_to_enter: bool = False,
    block_entry_when_ma20_downtrend: bool = False,
    block_entry_when_ma20_slope_below_deg: bool = False,
    ma20_slope_threshold_deg: float = 5.0,
    require_close_above_long_ma_to_enter: bool = False,
    long_ma_period: int = 50,
    enable_long_ma_watch_entry: bool = False,
    require_long_ma_rising_to_enter: bool = False,
    long_ma_rising_min_slope_deg: float = 0.0,
    require_ma_bullish_alignment_to_enter: bool = False,
    exit_on_fixed_stop_loss_pct: bool = False,
    stop_loss_pct: float = 15.0,
    enable_squeeze_entry_wider_stop_loss: bool = False,
    squeeze_entry_stop_loss_pct: float = 50.0,
    exit_on_intrabar_low_below_ma5_ma20: bool = False,
    exit_on_squeeze_lime_to_green: bool = False,
    squeeze_lime_to_green_min_val: float = 15000.0,
    exit_on_close_below_ma5_ma20: bool = False,
    exit_on_kd_death_cross_above_80: bool = False,
    enable_scaled_entry: bool = False,
    scaled_entry_pct_1: float = 20.0,
    scaled_entry_rise_pct_2: float = 10.0,
    scaled_entry_pct_2: float = 40.0,
    scaled_entry_rise_pct_3: float = 20.0,
    enable_scaled_exit: bool = False,
    scaled_exit_rise_pct_1: float = 15.0,
    scaled_exit_pct_1: float = 20.0,
    scaled_exit_rise_pct_2: float = 30.0,
    scaled_exit_pct_2: float = 40.0,
    scaled_exit_rise_pct_3: float = 50.0,
    enable_stoploss_reentry: bool = False,
    stoploss_reentry_ma_lookback_bars: int = 5,
    stoploss_reentry_ma_min_rise_pct: float = 1.5,
    enable_liquidation_reentry: bool = False,
    liquidation_reentry_ma_lookback_bars: int = 5,
    liquidation_reentry_ma_min_rise_pct: float = 1.5,
    enable_pending_confirmation_entry: bool = False,
    pending_confirmation_ma_lookback_bars: int = 5,
    pending_confirmation_ma_min_rise_pct: float = 1.5,
    enable_scored_entry: bool = False,
    score_threshold: float = 5.0,
    enable_score_ma_cross: bool = True,
    score_weight_ma_cross: float = 1.0,
    enable_score_close_above_ma5_ma20: bool = True,
    score_weight_close_above_ma5_ma20: float = 1.0,
    enable_score_close_above_long_ma: bool = True,
    score_weight_close_above_long_ma: float = 1.0,
    enable_score_long_ma_rising: bool = True,
    score_weight_long_ma_rising: float = 1.0,
    enable_score_bullish_alignment: bool = True,
    score_weight_bullish_alignment: float = 1.0,
    enable_score_kd_golden_cross: bool = True,
    score_weight_kd_golden_cross: float = 1.0,
    enable_score_ma5_ma20_k_above_d: bool = True,
    score_weight_ma5_ma20_k_above_d: float = 1.0,
    enable_score_squeeze_red_to_maroon: bool = True,
    score_weight_squeeze_red_to_maroon: float = 1.0,
    enable_partial_capital_entry: bool = False,
    entry_capital_pct: float = 100.0,
    enable_signal_count_entry_filter: bool = False,
    signal_count_entry_threshold: int = 4,
) -> BacktestResult:
    """對輸入的歷史K線 df 逐根重播策略訊號，模擬用 initial_capital 本金、leverage 槓桿
    交易的損益過程。df 需要至少幾十根K棒（依策略需求），否則整段都不會有足夠資料出訊號。

    enable_volatility_based_leverage: 開啟後，每次進場不再固定用 leverage 這個槓桿倍數，
    改成依「進場當下的波動度（用ATR/收盤價的百分比衡量）」動態調降槓桿：波動度越高（近期
    振幅越大，代表這段行情越不穩、越容易被雜訊甩來甩去），槓桿就自動調得越低，藉此縮小
    「進場位置不好時」單筆交易的最大虧損金額，不影響進不進場的判斷、也不影響出場訊號本身。
    波動度低（<= volatility_leverage_low_vol_pct）時用滿額的 leverage；波動度高
    （>= volatility_leverage_high_vol_pct）時用 volatility_leverage_min_leverage
    這個下限槓桿；中間用線性內插。爆倉價位、固定停損價位（見 stop_loss_pct）都會跟著
    改用這筆交易實際套用的槓桿去換算，不是用設定的最大槓桿去算，才會一致。

    volatility_leverage_atr_period: 計算ATR（真實波幅平均值）用的週期，預設14根K棒，
    只用到當根與之前的資料。

    volatility_leverage_low_vol_pct: ATR佔收盤價的百分比小於等於這個門檻時，視為低波動，
    用滿額的 leverage 進場，預設2.0（%）。

    volatility_leverage_high_vol_pct: ATR佔收盤價的百分比大於等於這個門檻時，視為高波動，
    改用 volatility_leverage_min_leverage 這個下限槓桿進場，預設6.0（%）。

    volatility_leverage_min_leverage: 波動度最高時使用的下限槓桿，預設1.0（等於不加槓桿，
    現貨模式），可自行調整。

    enter_on_kd_golden_cross: 開啟後，空手時只要「前一根的K值與D值都在
    kd_golden_cross_threshold（預設20）以下，且這一根發生黃金交叉（K從低於D變成高於D）」，
    視為超賣區反轉訊號，就以收盤價進場，當作額外的進場規則試算，跟策略本身的進場訊號是
    互相獨立的路徑（哪個先觸發就用哪個），只影響這次回測結果，不會動到 strategy_engine.py
    的實際策略邏輯。KD計算方式（n/m1/m2參數）跟儀表板KD面板一致，讀 bot_config.py 的
    KD_N/KD_M1/KD_M2。

    kd_golden_cross_threshold: enter_on_kd_golden_cross 用的超賣區閾值，K值與D值都要
    小於等於這個數字才算「超賣區」，預設20，可自行調整。

    enter_on_close_above_ma5_ma20_and_k_above_d: 開啟後，空手時只要「這根收盤價同時
    高於MA5與MA20，且K值大於D值」，就以收盤價進場，當作額外的進場規則試算，跟策略本身
    的進場訊號是互相獨立的路徑（哪個先觸發就用哪個），只影響這次回測結果，不會動到
    strategy_engine.py 的實際策略邏輯。KD計算方式跟儀表板KD面板一致，讀 bot_config.py
    的 KD_N/KD_M1/KD_M2。

    enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d: 開啟後，空手時只要同時滿足
    四個條件：①「收盤價高於MA5」②「Squeeze Momentum動能柱顏色從亮紅（red，動能負且持續
    加速下跌）轉成黑紅（maroon，動能還是負的，但下跌力道開始減弱）」③這個轉換那一根的
    動能值（val）要小於等於 squeeze_red_to_maroon_max_val（預設-10000，即動能至少要
    負10000，代表跌深反彈，避免小幅拉回也誤觸發）④「K值大於D值」，就以收盤價進場，當作
    額外的進場規則試算，跟策略本身的進場訊號、其他額外進場規則都是互相獨立的路徑（哪個先
    觸發就用哪個），只影響這次回測結果，不會動到 strategy_engine.py 的實際策略邏輯。
    用意是比原生均線交叉訊號更早進場：均線交叉通常要等一段漲勢確立後才觸發，這個規則改成
    看「下跌動能剛開始減弱」（亮紅轉黑，跟 SqueezeMomentumColorStrategy 的②號進場路徑
    同一個判斷）加上「短期均線已經翻多」（收盤價站上MA5）、「短期動能偏多」（K>D）、
    「這波下跌真的夠深」（動能門檻），試圖在深跌反彈的更早期就進場；代價是訊號比等均線
    交叉確立更敏感，容易在下跌途中的短暫反彈被雜訊誤觸發（動能減弱不代表真的止跌，可能
    只是跌勢中的暫歇）。**注意**：若 require_close_above_long_ma_to_enter 有開啟，這個
    規則也會額外要求「收盤價同時高於長期均線」才會真的進場——雖然是獨立於策略本身進場
    訊號的路徑，但共用同一個長期均線濾網開關，用意是避免這個提早進場規則在熊市反彈時
    誤觸發（跟策略本身進場訊號想過濾的問題一樣）。Squeeze Momentum算法（BB/KC參數）
    跟儀表板Squeeze面板一致（`bot_config.py` 的
    SQZ_BB_LENGTH/SQZ_BB_MULT/SQZ_KC_LENGTH/SQZ_KC_MULT/SQZ_USE_TRUE_RANGE）；KD計算
    方式跟儀表板KD面板一致（`bot_config.py` 的 KD_N/KD_M1/KD_M2）。

    squeeze_red_to_maroon_max_val: enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d
    用的動能門檻，單位是 val 本身的原始尺度（負數），亮紅轉黑紅那一根的動能值（val）要
    小於等於這個數字（也就是「至少要負到這個程度」）才會觸發進場，預設-10000。調得更負
    （例如-20000）＝只在跌更深的情況下才進場（訊號變少但更確定是深跌反彈）；調得比較不負
    （例如-1000甚至0）＝訊號變多但可能被淺跌的小拉回誤觸發。注意 val 的原始尺度跟標的物
    價格量級高度相關（BTC這種數萬美元的幣，動能常態就在幾千到幾萬之間），換標的或K線週期
    可能要重新調整門檻，參考儀表板Squeeze面板上動能柱實際的數值範圍再決定。

    require_close_above_ma5_ma20_to_enter: 開啟後，策略本身發出BUY訊號時，還要額外確認
    「收盤價同時高於MA5與MA20」才會真的進場，否則這根先不進場（多一層趨勢確認的過濾條件）。
    只影響策略訊號這條路徑。

    block_entry_when_ma20_downtrend: 開啟後，策略本身發出BUY訊號時，若「MA20呈現下降
    趨勢」（這根MA20比前一根MA20低），就先不進場，等MA20不是下降趨勢再進場。只影響
    策略訊號這條路徑，可以跟 require_close_above_ma5_ma20_to_enter 同時開啟（兩個條件
    都要滿足才會進場）。

    block_entry_when_ma20_slope_below_deg: 開啟後，策略本身發出BUY訊號時，若「MA20的
    下降斜率角度」超過 ma20_slope_threshold_deg（度），就先不進場，等斜率角度不超過門檻
    再進場。斜率角度算法：取「這根MA20相對前一根MA20的漲跌幅（百分比，不是原始價格差）」
    做反正切（atan）換算成角度，跟 block_entry_when_ma20_downtrend 只看漲跌方向不同，
    這個規則額外要求下降的「幅度」要夠大才擋單，可以只擋急跌、放行緩跌。只影響策略訊號
    這條路徑，可以跟 require_close_above_ma5_ma20_to_enter／block_entry_when_ma20_downtrend
    同時開啟（全部條件都要滿足才會進場）。

    ma20_slope_threshold_deg: block_entry_when_ma20_slope_below_deg 用的角度門檻（度），
    MA20下降斜率角度的絕對值要大於這個數字才會擋單，預設5度，可自行調整。

    require_close_above_long_ma_to_enter: 開啟後，策略本身發出BUY訊號時，還要額外確認
    「收盤價高於長期均線（週期見 long_ma_period，預設50）」才會真的進場，否則這根先不
    進場。用意是過濾「熊市反彈假突破」：MA5/MA20黃金交叉發生那一根，MA20常常剛好已經
    走平或轉向上翻（block_entry_when_ma20_downtrend／block_entry_when_ma20_slope_below_deg
    因此攔不到），但大盤可能還在更長期的空頭趨勢裡，這種反彈進場容易被後續下跌打到；
    多看一條更長期的均線可以過濾掉這種情況。只影響策略訊號這條路徑，可以跟其他進場過濾
    條件同時開啟（全部條件都要滿足才會進場）。

    long_ma_period: require_close_above_long_ma_to_enter 用的長期均線週期，預設50，
    可自行調整（例如想看「半年線」可以配合K線週期自己換算根數）。

    enable_long_ma_watch_entry: 開啟後（預設關閉，需搭配 require_close_above_long_ma_to_enter
    一起開啟才有意義，否則沒有這個濾網可以擋，這個選項不會有任何效果），策略發出BUY訊號、
    但「收盤價未站上長期均線」是唯一擋下這次進場的濾網時（其他有開啟的進場過濾條件都已經
    通過，只差這一個），不會直接放棄這次訊號，而是先發出觀察訊號、進入「觀察中」狀態，
    持續追蹤到之後某一根K棒收盤價真的站上長期均線那一刻，才用那一根的收盤價補進場（進場
    價不是訊號原本那一根的價格）。範圍刻意只限定在「收盤價須高於長期均線」這一個濾網：如果
    同一次訊號同時被其他進場過濾條件（例如require_close_above_ma5_ma20_to_enter）擋下，
    不會進入觀察狀態，直接放棄這次訊號、行為維持原樣。觀察期間若策略又發出SELL訊號，觀察
    會被取消（要等下一次策略重新發出BUY訊號才會重新開始觀察）；觀察本身沒有時間上限。跟
    require_stoploss_reentry_ma_lookback_bars規則類似，一定要等「比觀察開始那一根更晚」
    的K棒才會檢查確認條件，不會訊號那一根剛好收盤價已經站上長期均線就當根直接進場（同一根
    不可能發生，因為觸發觀察的前提就是那一根收盤價還沒站上，這裡只是保留跟其他追蹤類規則
    一致的防呆寫法）。用意：策略本身的進場路徑是「事件觸發」（均線交叉），如果那一根剛好
    大盤還在長期均線之下、被這個濾網擋下，之後即使價格站回長期均線，也不會再有新的交叉
    事件觸發進場，等於整段後續行情都錯過；這個選項讓「濾網擋下」不等於「整段行情都沒機會
    進場」，改成先觀察、等長期均線真的被站上再補進場。跟 enable_pending_confirmation_entry
    是互相獨立的開關：若 enable_pending_confirmation_entry 有開啟，會完全取代這裡描述的
    六個即時濾網（含這個追蹤機制）對「策略訊號」路徑的效果，這個選項不會生效，兩個開關
    不需要、也不建議同時開啟。

    require_long_ma_rising_to_enter: 開啟後，策略本身發出BUY訊號時，還要額外確認「長期
    均線本身的斜率（跟前一根比）是上升的」才會真的進場，否則這根先不進場。用意是補強
    require_close_above_long_ma_to_enter：那個規則只檢查「收盤價站不站得上長期均線」，
    沒檢查長期均線「自己是不是真的在往上走」——盤整/區間震盪時，價格常常會短暫站上一條
    已經走平的長期均線，MA5/MA20又剛好黃金交叉，這種情況下進場很容易是假突破（等於還在
    大區間裡上沖下洗，不是真的轉成多頭趨勢）。這個規則額外要求長期均線自己的斜率也要是
    正的，才算比較有機會是真的趨勢，能過濾掉「長期均線走平時剛好站上」的情況；如果長期
    均線本身也明顯上揚，就不會被這個規則擋到。只影響策略訊號這條路徑，可以跟其他進場
    過濾條件同時開啟（全部條件都要滿足才會進場）。

    long_ma_rising_min_slope_deg: require_long_ma_rising_to_enter 用的角度門檻（度），
    長期均線的上升斜率角度要大於這個數字才算「真的在漲」，預設0度（只要求方向為正、
    不要求幅度），可自行調高門檻要求更明顯的上升趨勢。斜率角度算法跟
    block_entry_when_ma20_slope_below_deg一致：把「這根長期均線相對前一根的漲跌幅
    （百分比）」取反正切（atan）換算成角度。

    require_ma_bullish_alignment_to_enter: 開啟後，策略本身發出BUY訊號時，還要額外確認
    「MA5 > MA20 > 長期均線（週期見 long_ma_period，預設50）」三條均線呈現由短到長、
    由高到低排列的「多頭排列」，才會真的進場，否則這根先不進場。用意：
    require_close_above_long_ma_to_enter 只檢查收盤價站不站得上長期均線，
    require_long_ma_rising_to_enter 只檢查長期均線本身有沒有在漲，都沒檢查「短中長期
    均線彼此的相對位置」——盤整或均線交叉纏繞時，價格可能剛好同時站上MA5/MA20/長期均線，
    但三條均線還沒真正拉開呈現趨勢排列，這種情況進場容易只是短暫假突破。這個規則
    額外要求三條均線的相對順序也要正確（短期在最上面、長期在最下面），是比前兩個規則更
    嚴格的多頭確認條件，只影響策略訊號這條路徑，可以跟其他進場過濾條件同時開啟（全部
    條件都要滿足才會進場）。

    exit_on_fixed_stop_loss_pct: 開啟後，持倉中只要「這根K棒的最低價換算成槓桿後的本金
    虧損幅度，達到 stop_loss_pct（例如15%）」，不管任何出場訊號有沒有出現、也不用等真的
    爆倉，就直接用停損價（若這根跳空開盤已經低於停損價，改用開盤價，模擬跳空時只能用更差
    的價位成交）提早平倉，鎖住這筆交易的最大虧損上限。用最低價判斷（比收盤更保守、更早
    反應），優先權是所有規則裡最高的——比 exit_on_intrabar_low_below_ma5_ma20 還早檢查，
    也比模擬爆倉檢查更早（只要 stop_loss_pct 設得比槓桿對應的爆倉跌幅小，這筆交易一定會
    先停損出場、不會真的爆到本金歸零）。用意是不管進場位置好不好、後面訊號反應快不快，
    都先幫這筆交易的虧損設一個絕對上限，跟其他所有出場規則是互相獨立的路徑，哪個先觸發
    用哪個，可以同時開啟，不影響進不進場的判斷。

    stop_loss_pct: exit_on_fixed_stop_loss_pct 用的停損百分比，是「本金虧損的百分比」
    （已經把槓桿算進去了，不是價格本身的跌幅），預設15，可自行調整。換算成價格跌幅是
    stop_loss_pct / 100 / leverage（例如5倍槓桿、停損15%，代表價格只要跌3%就會觸發）；
    請設一個小於100的數字，否則會比模擬爆倉的門檻（價格跌1/leverage）還寬，等於這個規則
    永遠不會比爆倉先觸發。

    enable_squeeze_entry_wider_stop_loss（2026-08-06新增）：開啟後（預設關閉，只在
    exit_on_fixed_stop_loss_pct 也開啟時才有意義），凡是這筆交易的**第一次進場**是被
    `enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d`（「收盤價高於MA5＋
    Squeeze亮紅轉黑＋K>D」這條額外進場規則）觸發的，停損判斷改用
    squeeze_entry_stop_loss_pct 這個獨立的百分比，不受右邊 stop_loss_pct（全局停損）
    影響；其他所有進場路徑（策略本身訊號、KD黃金交叉、長期均線觀察補進場、停損/爆倉後
    歸隊補進場、入場評分機制…）觸發的部位，停損判斷完全不受影響，繼續用 stop_loss_pct。
    用意：這條進場規則的設計本來就是「動能剛開始減弱就提早進場」，屬於較敏感、較容易在
    下跌途中的短暫反彈被雜訊誤觸發的訊號（見這條規則自己的docstring），如果跟其他進場
    路徑共用同一個（通常比較緊的）全局停損百分比，容易出現「進場-馬上被停損-再進場-
    再被停損」的連續洗損，尤其在真正的大波段行情啟動前的震盪整理階段特別明顯，本金會
    因為反覆的小額停損快速流失；讓這條路徑單獨使用一個較寬鬆的停損百分比，可以給它
    多一點空間度過短暫的雜訊回檔，同時仍然保留停損作為虧損上限（不是完全關掉停損，
    只是門檻不同），比直接拿掉這條路徑的停損保護更穩健。判斷用的是
    `position["first_entry_reason"]`（這筆交易一開始進場時的原因，即使後續有分批加碼
    也不會變），不會因為同一筆交易中途有其他事件而改變適用的停損百分比。

    squeeze_entry_stop_loss_pct: enable_squeeze_entry_wider_stop_loss 用的獨立停損
    百分比，定義、單位、換算方式都跟 stop_loss_pct 完全一樣（本金虧損的百分比，已經
    把槓桿算進去），預設50（比stop_loss_pct的預設值寬鬆，符合「給這條敏感訊號多一點
    緩衝空間」的用意），必須介於0到100之間（不含0），否則ValueError。只在
    enable_squeeze_entry_wider_stop_loss 開啟時生效。

    exit_on_intrabar_low_below_ma5_ma20: 開啟後，持倉中只要「這根K棒的最低價同時跌破
    MA5與MA20」，不用等這根收盤、也不用等策略本身的出場訊號，就直接以這根的最低價提早
    平倉。最低價本來就是這根K棒還沒收完就已經出現的價格，邏輯上比其他要等收盤才判斷的
    出場規則（策略本身的SELL訊號、exit_on_close_below_ma5_ma20、KD死叉）更早反應，所以
    優先權僅次於 exit_on_fixed_stop_loss_pct（若有開啟）與模擬爆倉檢查、放在其他出場
    規則最前面檢查；用意是解決「暴跌時要等這根週K完全收盤才出場」的滯後問題，代價是比較
    敏感、容易被盤中的長下影線雜訊誤觸發（觸發後價格可能又拉回，等於提早出場但少賺後面
    的反彈），是「更快反應」跟「更容易被雜訊誤殺」的取捨。

    exit_on_squeeze_lime_to_green: 開啟後，持倉中只要「Squeeze Momentum動能柱顏色從
    亮綠（lime，動能正且持續加速）轉成黑綠（green，動能還是正的，但開始減弱），且轉換那根
    的動能值（val）大於等於 squeeze_lime_to_green_min_val」，不用等動能真的翻負、也不用等
    策略本身的出場訊號，就直接以收盤價提早平倉。用意是逃頂：等動能真的翻負（KD死叉、收盤價
    跌破均線）通常已經跌了一段，這個規則改成「漲的力道剛開始變弱」就先出場，反應比
    exit_on_close_below_ma5_ma20／策略本身SELL訊號／KD死叉都早，優先權僅次於
    exit_on_intrabar_low_below_ma5_ma20；代價是可能提早出場、少賺後面動能又重新加速的
    部分。額外要求動能值達到門檻才觸發，是為了避免動能在零附近小幅震盪（lime/green來回
    跳動）時太敏感、一直誤觸發出場——只有動能真的夠強（代表這波漲勢夠猛）之後才開始減弱，
    才算是有意義的逃頂訊號。跟其他出場規則是互相獨立的路徑，可以同時開啟，哪個先觸發用哪個。
    Squeeze Momentum算法（BB/KC參數）跟儀表板Squeeze面板一致，讀 bot_config.py 的
    SQZ_BB_LENGTH/SQZ_BB_MULT/SQZ_KC_LENGTH/SQZ_KC_MULT/SQZ_USE_TRUE_RANGE。

    squeeze_lime_to_green_min_val: exit_on_squeeze_lime_to_green 用的動能門檻，單位是
    val 本身的原始尺度（不是K線價格的百分比，也不是正規化過的值），亮綠轉黑綠那一根的
    動能值（val）要大於等於這個數字才會觸發出場。預設15000（即「動能15K以上」），可自行
    調整。注意：val 的原始尺度跟標的物價格量級高度相關（例如BTC這種價格在數萬美元的幣，
    val 常態就在幾千到幾萬之間；價格量級小很多的幣，val 可能只有個位數到兩位數），所以
    這個門檻不是通用常數，換一個標的、換一個K線週期，可能都要重新看一下儀表板Squeeze面板
    上動能柱實際的數值範圍，再決定門檻要設多少，不然可能設太低（幾乎每次轉換都觸發，等於
    沒有濾網）或設太高（幾乎永遠不會觸發）。調高＝只在動能很強的情況下才逃頂（訊號變少但
    比較不敏感）；調低（甚至設0）＝動能只要是正的、開始減弱就出場（訊號變多但可能被零附近
    的雜訊誤觸發）。

    exit_on_close_below_ma5_ma20: 開啟後，持倉中只要「收盤價同時跌破MA5與MA20」，不用等
    策略本身的出場訊號，就直接以收盤價提早平倉，跟策略本身的出場訊號是互相獨立的路徑
    （哪個先觸發就用哪個）。

    exit_on_kd_death_cross_above_80: 開啟後，持倉中只要「前一根的K值與D值都在80以上，
    且這一根發生死叉（K從高於D變成低於D）」，視為超買區反轉訊號，不用等策略本身的出場
    訊號，就直接以收盤價提早平倉，跟其他出場規則是互相獨立的路徑（哪個先觸發就用哪個）。
    KD計算方式（n/m1/m2參數）跟儀表板KD面板一致，讀 bot_config.py 的 KD_N/KD_M1/KD_M2。

    enable_scaled_entry: 開啟後，進場不再一次全部投入，改成分最多三批進場：第一批在
    原本的進場訊號觸發時，用「這筆交易規劃的完整名目金額（capital_before×這筆交易實際
    套用的槓桿）」的 scaled_entry_pct_1% 進場；之後只要收盤價相對「第一批進場價」上漲
    達到 scaled_entry_rise_pct_2%，就加碼第二批，金額是規劃總額的 scaled_entry_pct_2%；
    再漲到相對第一批進場價 scaled_entry_rise_pct_3%，就把剩下規劃金額（100 -
    scaled_entry_pct_1 - scaled_entry_pct_2 這個百分比對應的金額）全部進場（第三批固定
    是「剩下全進」，沒有獨立的比例參數）。進場均價會隨每一批加碼即時重新計算成「依金額
    加權的平均進場價」，停損／爆倉／持倉最大回撤等都會用這個最新的加權均價計算。同一根
    K棒如果漲幅一次跨過兩個門檻，兩批會在同一根都加碼進去。只要開始執行「分批獲利了結」
    （見 enable_scaled_exit）或任何一般出場規則已經讓部位減少過，就不會再繼續加碼（避免
    一邊減碼一邊加碼的矛盾行為）。關閉時（預設）等同於原本「一次全額進場」的行為，數字
    上完全一致。

    scaled_entry_pct_1 / scaled_entry_pct_2: 第一批／第二批進場各自佔規劃總名目金額的
    百分比，預設20／40（第三批＝100-20-40=40，是「剩下全進」，不是獨立參數）。兩者相加
    不能超過100。

    scaled_entry_rise_pct_2 / scaled_entry_rise_pct_3: 觸發第二批／第三批進場，收盤價
    相對「第一批進場價」要上漲的百分比門檻，預設10／20（都是相對同一個第一批進場價，不是
    相對前一批），第三批門檻必須大於第二批。

    enable_scaled_exit: 開啟後，持倉獲利擴大時會分批獲利了結，而不是一次全部出場：只要
    收盤價相對「目前的加權平均進場價」上漲達到 scaled_exit_rise_pct_1%，就先獲利了結
    規劃總名目金額的 scaled_exit_pct_1%；漲到 scaled_exit_rise_pct_2% 再了結
    scaled_exit_pct_2%；漲到 scaled_exit_rise_pct_3% 就把剩下還開著的部位全部獲利了結
    （第三批同樣是「剩下全出」，沒有獨立比例參數）。這條分批獲利了結的路徑，跟其他所有
    既有出場規則（策略SELL訊號、固定停損、爆倉、Squeeze逃頂、跌破均線、KD死叉、資料
    區間結束強制平倉）是互相獨立的：只要其中任何一個既有規則觸發，一律把「當下還剩下的
    部位」一次全部平倉出場，不會只出一部分——分批獲利了結只發生在「價格持續上漲」這個
    單一路徑上。同一根K棒如果漲幅一次跨過多個門檻，會依序連續了結多批。關閉時（預設）
    完全不影響原本任何出場規則的行為。

    scaled_exit_pct_1 / scaled_exit_pct_2: 第一批／第二批獲利了結各自佔規劃總名目金額的
    百分比，預設20／40（第三批＝剩下的部位全部出場，不是獨立參數）。兩者相加不能超過100。

    scaled_exit_rise_pct_1 / scaled_exit_rise_pct_2 / scaled_exit_rise_pct_3: 觸發第一批
    ／第二批／第三批獲利了結，收盤價相對「目前加權平均進場價」要上漲的百分比門檻，預設
    15／30／50，門檻必須依序遞增。

    enable_stoploss_reentry: 開啟後，空手時若同時滿足三個條件：①上一筆交易的出場原因
    剛好是 exit_on_fixed_stop_loss_pct 那條規則（其他任何出場原因，包括策略本身SELL
    訊號、Squeeze逃頂、跌破均線、KD死叉、資料區間結束強制平倉，都不會啟用這條規則）
    ②收盤價已經漲回當初那次停損的出場價之上 ③長期均線（long_ma_period）本身也確認
    轉為上升趨勢，就以收盤價補進場，當作額外的進場規則試算，跟策略本身的進場訊號、其他
    額外進場規則都是互相獨立的路徑。用意是給「被停損甩出去、但後續大趨勢其實還在」這種
    情境一個安全網——策略本身的進場路徑都是事件觸發（均線交叉、動能轉換），一旦被停損
    出場後，若後續行情延續原方向但沒有再次觸發同一種事件，會一路空手到底、錯過整段後續
    漲幅。這條規則刻意把範圍縮到只有「明確被固定停損出場」這個情境才啟用，其他正常出場
    都不受影響；因為條件②③本身就不容易頻繁成立（大部分時候不會觸發），關閉時（預設）
    完全不影響原本任何進場規則的行為。

    stoploss_reentry_ma_lookback_bars: enable_stoploss_reentry 判斷「長期均線是否
    轉為上升趨勢」用的回看根數，跟這麼多根之前的長期均線值比較，預設5。

    stoploss_reentry_ma_min_rise_pct: enable_stoploss_reentry 判斷「長期均線是否轉為
    上升趨勢」用的漲幅門檻（百分比），長期均線現在的值要比
    stoploss_reentry_ma_lookback_bars 根之前至少高這個百分比，才算「真的轉為上升」，
    預設1.5。用「跟N根之前比＋漲幅門檻」而不是單純跟前一根比，是為了避免長期均線在走平
    階段的微小雜訊誤判成「已經轉向」，也比要求連續N根都上升更不容易反應過慢。

    enable_liquidation_reentry: 開啟後，空手時若同時滿足三個條件：①上一筆交易的出場
    原因剛好是「爆倉」（simulate_liquidation 觸發的強制平倉，其他任何出場原因，包括
    策略本身SELL訊號、固定停損、Squeeze逃頂、跌破均線、KD死叉、資料區間結束強制平倉，
    都不會啟用這條規則——特別注意這條規則跟 enable_stoploss_reentry 是互相獨立的兩個
    開關，各自只認自己對應的出場原因，「固定停損」不會觸發這條、「爆倉」也不會觸發
    enable_stoploss_reentry那條，兩個可以同時開啟，各自處理不同的情境）②收盤價已經
    漲回當初那次爆倉的出場價（清算價）之上 ③長期均線（long_ma_period）本身也確認轉為
    上升趨勢，就以收盤價補進場，當作額外的進場規則試算，跟策略本身的進場訊號、其他額外
    進場規則（含enable_stoploss_reentry）都是互相獨立的路徑。用意：爆倉會讓這筆交易
    強制出場，如果後續行情延續原方向反彈回升，但沒有再次觸發策略本身的進場事件（均線
    交叉、動能轉換），會一路空手到底、錯過整段後續漲幅；這條規則刻意把範圍縮到只有
    「明確被爆倉出場」這個情境才啟用，設計方式（回看N根比較＋漲幅門檻確認長期均線
    真的轉向、且收盤價要先站回爆倉價之上）完全比照 enable_stoploss_reentry，因為兩者
    本質上是同一類問題（強制早退場後可能錯過後續行情），只是觸發的出場原因不同。
    **注意**：若沒有同時開啟 `enable_partial_capital_entry`（分批入場），爆倉會讓
    「整個帳戶本金」直接歸零（不是只有這一筆的部分），之後包括這條規則觸發的補進場
    在內，全部都只會是「reference_only」（僅供參考的訊號記錄，沒有真的資金在交易）；
    這條規則要能真的用到「真實資金」重新進場，建議搭配開啟 `enable_partial_capital_entry`，
    讓爆倉只影響投入的那一部分、帳戶還有閒置資金可以繼續交易。

    liquidation_reentry_ma_lookback_bars: enable_liquidation_reentry 判斷「長期均線
    是否轉為上升趨勢」用的回看根數，跟這麼多根之前的長期均線值比較，預設5，跟
    stoploss_reentry_ma_lookback_bars 是各自獨立的參數（可以設成不同值）。

    liquidation_reentry_ma_min_rise_pct: enable_liquidation_reentry 判斷「長期均線
    是否轉為上升趨勢」用的漲幅門檻（百分比），長期均線現在的值要比
    liquidation_reentry_ma_lookback_bars 根之前至少高這個百分比，才算「真的轉為
    上升」，預設1.5，跟 stoploss_reentry_ma_min_rise_pct 是各自獨立的參數。

    enable_pending_confirmation_entry: 開啟後，改變「策略訊號」這條進場路徑的行為：
    策略發出BUY訊號時不會馬上進場，而是先進入「觀察中」狀態，之後每一根K棒（不限定
    只看發出訊號那一根）持續檢查「MA5 > MA20 > 長期均線（多頭排列）且三條均線各自都
    確認轉為上升趨勢」是否成立，成立的那一根才真的用當根收盤價進場（可能是訊號發出
    後很多根之後才觸發，進場價也會因此比訊號發出當下的價格高不少，這是刻意的取捨：
    用「進場價更差、但趨勢更確定」換「進場價較好、但可能是假突破」）。觀察期間若策略
    又發出SELL訊號，視為原本那次BUY訊號已經失效，取消這次觀察，要等下一次策略重新
    發出BUY才會重新開始觀察；觀察沒有時間上限，會一直等到條件成立或訊號被取消為止。
    開啟這個模式時，會**完全取代**下面 require_close_above_ma5_ma20_to_enter／
    block_entry_when_ma20_downtrend／block_entry_when_ma20_slope_below_deg／
    require_close_above_long_ma_to_enter／require_long_ma_rising_to_enter／
    require_ma_bullish_alignment_to_enter 這六個既有濾網對「策略訊號」這條路徑的
    效果（這六個濾網都是「訊號發出那一根當下」的即時判斷，跟這裡「訊號發出後持續
    追蹤、不限定當根」的延遲確認邏輯是兩種不同的機制，同時套用意義不大且容易混淆，
    所以開啟這個模式時直接略過那六個濾網的判斷，即使勾選了也不會生效）；只影響
    「策略訊號」這一條路徑，額外進場規則（KD黃金交叉、MA5MA20+K>D、Squeeze紅轉黑紅
    +K>D）跟停損後歸隊補進場都不受影響，各自邏輯照舊。關閉時（預設）完全不影響原本
    「策略訊號」路徑的行為。

    pending_confirmation_ma_lookback_bars: enable_pending_confirmation_entry
    判斷「均線是否轉為上升趨勢」用的回看根數，三條均線（MA5/MA20/長期均線）都用
    同一個回看根數，跟這麼多根之前的均線值比較，預設5。

    pending_confirmation_ma_min_rise_pct: enable_pending_confirmation_entry 判斷
    「均線是否轉為上升趨勢」用的漲幅門檻（百分比），三條均線都要各自比
    pending_confirmation_ma_lookback_bars 根之前至少高這個百分比，才算「真的轉為
    上升」，預設1.5，跟 stoploss_reentry_ma_min_rise_pct 用同一套定義方式（跟N根
    之前比＋漲幅門檻），理由一致。

    enable_scored_entry: 開啟後（預設關閉），完全取代上面所有「策略訊號」以及全部
    「額外進場規則」（KD黃金交叉、收盤價高於MA5及MA20且K>D、收盤價高於MA5＋Squeeze
    亮紅轉黑＋K>D、停損後歸隊補進場、策略訊號延遲確認、長期均線濾網觀察補進場）這些
    進場路徑，改成「入場評分機制」：完全獨立於策略本身有沒有發出BUY訊號（不需要等
    MA5/MA20真的交叉），每一根K棒都重新計算一次總分——下面8個評分項目，每個都有自己
    的「是否參與評分」開關（`enable_score_*`）跟「分數比重」（`score_weight_*`，
    預設都是1.0），只要該項目有開啟參與評分、且這根K棒的條件確實成立，就把該項目的
    分數比重加進總分（不成立就不加、等於這次沒拿到分，不會有負分）；這一根的總分只要
    達到 score_threshold（預設5.0）就以收盤價進場。8個評分項目跟各自成立的條件：
    ①MA5/MA20黃金交叉（`enable_score_ma_cross`/`score_weight_ma_cross`）：這一根
    MA5由下往上穿越MA20（等同策略本身「策略訊號」的定義，但這裡是直接算MA5/MA20，
    不透過 strategy 物件，所以不受畫面上「策略」下拉選單選了哪個策略影響，一律用
    MA5/MA20交叉）；②收盤價高於MA5及MA20（`enable_score_close_above_ma5_ma20`/
    `score_weight_close_above_ma5_ma20`）；③收盤價高於長期均線（週期見
    `long_ma_period`，`enable_score_close_above_long_ma`/
    `score_weight_close_above_long_ma`）；④長期均線本身是上升趨勢（跟
    `require_long_ma_rising_to_enter` 用同一套斜率角度算法跟
    `long_ma_rising_min_slope_deg` 門檻，`enable_score_long_ma_rising`/
    `score_weight_long_ma_rising`）；⑤MA5>MA20>長期均線多頭排列
    （`enable_score_bullish_alignment`/`score_weight_bullish_alignment`）；⑥KD
    黃金交叉（跟 `enter_on_kd_golden_cross` 用同一套定義跟 `kd_golden_cross_threshold`
    門檻，`enable_score_kd_golden_cross`/`score_weight_kd_golden_cross`）；⑦收盤價
    高於MA5及MA20且K>D（跟 `enter_on_close_above_ma5_ma20_and_k_above_d` 同一套定義，
    `enable_score_ma5_ma20_k_above_d`/`score_weight_ma5_ma20_k_above_d`）；⑧收盤價
    高於MA5＋Squeeze亮紅轉黑＋轉換那根動能值夠負（跟
    `enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d` 同一套定義跟
    `squeeze_red_to_maroon_max_val` 門檻，但**不**額外共用長期均線濾網——因為長期
    均線在評分機制裡已經是獨立的第③項，不需要再疊加，`enable_score_squeeze_red_to_maroon`/
    `score_weight_squeeze_red_to_maroon`）＋K>D。用意：原本「策略訊號」是事件觸發
    （一定要等MA5/MA20真的交叉），額外進場規則則是彼此獨立、各自成立就進場的OR邏輯，
    兩者都不容易同時兼顧「多個條件都比較支持進場時更有信心進場」跟「不用每個條件都
    強制滿足」；評分機制改成「條件越多成立、分數越高，總分夠高就進場」，讓使用者自己
    決定每個條件的重要性（分數比重）跟整體要多確定才進場（總分門檻），比單純的
    AND（全部都要符合）或OR（任一個符合就進場）更有彈性。開啟這個選項時，出場規則
    （固定停損、Squeeze逃頂、跌破均線等）、槓桿／手續費／爆倉模擬、分批進出場等其他
    設定完全不受影響，只有「怎麼決定進場」這件事改變。

    score_threshold: enable_scored_entry 用的總分門檻，這一根8個評分項目加總的分數
    要達到（>=）這個數字才會進場，預設5.0；門檻設得越高，代表要越多、越高權重的條件
    同時成立才會進場（更嚴格、訊號更少但更有信心）；設得越低則相反（訊號變多但單一
    條件就可能觸發，更接近OR邏輯）。

    enable_score_ma_cross / score_weight_ma_cross、
    enable_score_close_above_ma5_ma20 / score_weight_close_above_ma5_ma20、
    enable_score_close_above_long_ma / score_weight_close_above_long_ma、
    enable_score_long_ma_rising / score_weight_long_ma_rising、
    enable_score_bullish_alignment / score_weight_bullish_alignment、
    enable_score_kd_golden_cross / score_weight_kd_golden_cross、
    enable_score_ma5_ma20_k_above_d / score_weight_ma5_ma20_k_above_d、
    enable_score_squeeze_red_to_maroon / score_weight_squeeze_red_to_maroon：
    enable_scored_entry 的8個評分項目，各自的「是否參與評分」開關與「分數比重」，
    詳細定義見上面 enable_scored_entry 的說明；`enable_score_*` 關閉的項目完全不
    參與計分（就算條件成立也不會加分），`score_weight_*` 全部預設1.0，總分門檻預設
    5.0，等於預設情況下8個項目裡至少要有5個（或加權後達到5分）同時成立才會進場。

    enable_partial_capital_entry: 開啟後（預設關閉），每次進場不再拿「目前全部本金」
    當這筆交易的規劃金額基礎，改成只拿目前本金的 entry_capital_pct % 出來投入這筆
    交易，其餘 (100 - entry_capital_pct)% 當作「閒置資金」先不動用。這筆交易完全
    平倉時（不管是正常出場、固定停損、還是爆倉），把「這筆交易實際投入部分的結算結果」
    （獲利、虧損、或爆倉時歸零，但只有投入的那一部分會歸零，不會影響閒置資金）＋
    「閒置資金」加總，變成新的「全部本金」；下一次訊號出現時，再重新拿新的全部本金的
    entry_capital_pct % 投入。用意：現有的引擎預設每次都是全額投入（100%本金×槓桿），
    一旦某一筆爆倉，整個帳戶本金就直接歸零，之後的交易都只是「訊號本來還會怎麼進出場」
    的參考記錄，不是真的有資金在交易；開啟這個選項後，爆倉只會讓「這一筆投入的部分」
    歸零，帳戶其餘的閒置資金會保留下來，下一次訊號出現時可以重新投入，不會整個帳戶
    一次歸零就結束，是更貼近真實資金控管（部位大小控制／money management）的做法，
    代價是報酬率的複利速度會變慢（因為每次都只有部分本金在滾動複利，其餘閒置資金
    沒有參與槓桿）。**注意**：`BacktestTrade.capital_before`／`capital_after`／
    交易明細表的「本次前本金」／「本次後本金」欄位，在這個選項開啟時代表的是「這筆
    交易開始前／結束後，帳戶的全部本金（含閒置資金）」，不是只有投入的那一部分；
    但 `pnl`／`pnl_pct`（損益／損益%）仍然是「這筆交易實際投入部分」的損益金額／
    百分比（用意：損益%要看這筆交易本身操作得好不好，不應該被沒投入的閒置資金稀釋），
    兩者的計算基礎不同，請留意。跟 `enable_scaled_entry`（同一筆交易內、依價格上漲
    分批加碼）是互相獨立、可以同時開啟的功能：`enable_scaled_entry` 決定「這筆交易
    投入的那部分金額」要不要再拆成多批進場，`enable_partial_capital_entry` 決定
    「這筆交易一開始要投入全部本金的多少比例」，兩者管的是不同層次的資金分配。

    entry_capital_pct: enable_partial_capital_entry 用的動用本金比例（百分比），
    預設100（等於沒有開啟這個功能時的行為，全額投入）；只在
    enable_partial_capital_entry 開啟時生效，必須大於0、小於等於100。設得越低，
    代表每次只拿一小部分本金冒險，單筆交易（甚至單筆爆倉）對整體帳戶的衝擊越小，
    但複利成長速度也會變慢；設得越高則相反，100等於跟關閉這個選項完全一樣。

    enable_signal_count_entry_filter: 開啟後（預設關閉），從回測最開始累計「符合
    進場條件的次數」（不管是策略訊號、KD黃金交叉、額外進場規則、停損/爆倉後歸隊
    補進場、延遲確認進場、長期均線觀察補進場、入場評分機制…等，任何一種進場路徑
    判定「這根應該進場」都算一次），只有累計次數達到 signal_count_entry_threshold
    時才真的進場，第1次到第(threshold-1)次都直接跳過、不下單。用意：某些行情
    在真正的大波段開始之前，會先出現好幾次來回洗損的假訊號（進場後很快就停損
    出場），若能篩掉前面幾次、只從第N次訊號開始才真的進場，可以避開這段損耗、
    只搭上後面比較確立的走勢。**注意**：這個累計次數是整個回測期間「只算一次、
    不會重置」的，不是「每次出場後歸零重新算」——也就是說一旦達到門檻次數開始
    正常進場後，之後每次符合進場條件都會進場，不會又要重新累計等下一個N次；
    這是考量使用者需求「跳過最開始那幾次來回洗損的訊號，之後不用每次都重新暖機」
    設計的。這個門檻是加在所有進場路徑「最後匯集」的地方（見程式碼裡統一的
    `if entered:` 進場檢查點），所以不管是哪一種進場機制觸發的，都會被這個
    門檻一起計算、一起篩選，不需要對每個進場路徑各自處理一次。

    signal_count_entry_threshold: enable_signal_count_entry_filter 用的門檻次數，
    預設4（第4次符合進場條件才真的進場，前3次跳過）；只在
    enable_signal_count_entry_filter 開啟時生效，必須大於等於1（設1等於第一次
    符合條件就進場，跟關閉這個選項的效果相同）。
    """
    if df is None or df.empty or len(df) < 5:
        raise ValueError("資料筆數過少，無法試算（請拉長查詢區間或縮短K線週期）")
    if initial_capital <= 0:
        raise ValueError("投入資金必須大於0")
    if leverage < 1:
        raise ValueError("槓桿倍數必須大於等於1")
    if exit_on_fixed_stop_loss_pct and not (0 < stop_loss_pct < 100):
        raise ValueError("固定停損百分比必須介於0到100之間（不含）")
    if enable_squeeze_entry_wider_stop_loss and not (0 < squeeze_entry_stop_loss_pct < 100):
        raise ValueError("Squeeze早進場停損百分比必須介於0到100之間（不含）")
    if enable_partial_capital_entry and not (0 < entry_capital_pct <= 100):
        raise ValueError("分批入場：動用本金比例必須介於0到100之間（不含0）")
    if enable_signal_count_entry_filter and signal_count_entry_threshold < 1:
        raise ValueError("第N次訊號才進場：門檻次數必須大於等於1")
    if enable_volatility_based_leverage:
        if volatility_leverage_atr_period < 1:
            raise ValueError("ATR週期必須大於等於1")
        if volatility_leverage_min_leverage < 1:
            raise ValueError("動態槓桿下限必須大於等於1")
        if volatility_leverage_min_leverage > leverage:
            raise ValueError("動態槓桿下限不能大於設定的槓桿倍數")
        if volatility_leverage_low_vol_pct >= volatility_leverage_high_vol_pct:
            raise ValueError("低波動門檻必須小於高波動門檻")
    if enable_scaled_entry:
        if not (0 < scaled_entry_pct_1 <= 100):
            raise ValueError("分批進場：第一批進場比例必須介於0到100之間")
        if not (0 <= scaled_entry_pct_2 <= 100):
            raise ValueError("分批進場：第二批進場比例必須介於0到100之間")
        if scaled_entry_pct_1 + scaled_entry_pct_2 > 100:
            raise ValueError("分批進場：第一批＋第二批進場比例不能超過100%")
        if scaled_entry_rise_pct_2 <= 0:
            raise ValueError("分批進場：第二批進場的漲幅門檻必須大於0")
        if scaled_entry_rise_pct_3 <= scaled_entry_rise_pct_2:
            raise ValueError("分批進場：第三批進場的漲幅門檻必須大於第二批")
    if enable_scaled_exit:
        if not (0 < scaled_exit_pct_1 <= 100):
            raise ValueError("分批出場：第一批獲利了結比例必須介於0到100之間")
        if not (0 <= scaled_exit_pct_2 <= 100):
            raise ValueError("分批出場：第二批獲利了結比例必須介於0到100之間")
        if scaled_exit_pct_1 + scaled_exit_pct_2 > 100:
            raise ValueError("分批出場：第一批＋第二批獲利了結比例不能超過100%")
        if scaled_exit_rise_pct_1 <= 0:
            raise ValueError("分批出場：第一批獲利了結的漲幅門檻必須大於0")
        if scaled_exit_rise_pct_2 <= scaled_exit_rise_pct_1:
            raise ValueError("分批出場：第二批獲利了結的漲幅門檻必須大於第一批")
        if scaled_exit_rise_pct_3 <= scaled_exit_rise_pct_2:
            raise ValueError("分批出場：第三批獲利了結的漲幅門檻必須大於第二批")
    if enable_stoploss_reentry:
        if stoploss_reentry_ma_lookback_bars < 1:
            raise ValueError("停損後歸隊補進場：長期均線回看根數必須大於等於1")
    if enable_liquidation_reentry:
        if liquidation_reentry_ma_lookback_bars < 1:
            raise ValueError("爆倉後歸隊補進場：長期均線回看根數必須大於等於1")
    if enable_pending_confirmation_entry:
        if pending_confirmation_ma_lookback_bars < 1:
            raise ValueError("延遲確認進場：均線回看根數必須大於等於1")

    # MA5/MA20 是「進場規則」用的輔助指標，用 rolling() 對整個 df 一次算完
    # （只用到當根與之前的資料，不會有用到未來資料的問題），比在迴圈裡每根都重算划算。
    need_ma = (
        enter_on_close_above_ma5_ma20_and_k_above_d
        or enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d
        or require_close_above_ma5_ma20_to_enter
        or block_entry_when_ma20_downtrend
        or block_entry_when_ma20_slope_below_deg
        or exit_on_intrabar_low_below_ma5_ma20
        or exit_on_close_below_ma5_ma20
        or require_ma_bullish_alignment_to_enter
        or enable_pending_confirmation_entry
        or enable_scored_entry
    )
    ma5_series = None
    ma20_series = None
    if need_ma:
        ma5_series = df["close"].rolling(5).mean()
        ma20_series = df["close"].rolling(20).mean()

    # 長期均線（週期可自訂，預設50），「熊市反彈假突破」濾網、長期均線斜率濾網、
    # 多頭排列濾網都會用到
    long_ma_series = None
    if (
        require_close_above_long_ma_to_enter
        or require_long_ma_rising_to_enter
        or require_ma_bullish_alignment_to_enter
        or enable_stoploss_reentry
        or enable_liquidation_reentry
        or enable_pending_confirmation_entry
        or enable_long_ma_watch_entry
        or enable_scored_entry
    ):
        if long_ma_period < 1:
            raise ValueError("長期均線週期必須大於等於1")
        long_ma_series = df["close"].rolling(long_ma_period).mean()

    # ATR（真實波幅平均值）佔收盤價的百分比，只有動態槓桿功能開啟時才計算，只用到
    # 當根與之前的資料。算法跟 strategy_engine.compute_squeeze_momentum() 的
    # use_true_range=True 分支一致。
    atr_pct_series = None
    if enable_volatility_based_leverage:
        prev_close = df["close"].shift(1)
        true_range = pd.concat(
            [
                df["high"] - df["low"],
                (df["high"] - prev_close).abs(),
                (df["low"] - prev_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
        atr_series = true_range.rolling(volatility_leverage_atr_period).mean()
        atr_pct_series = (atr_series / df["close"]) * 100.0

    # KD 進出場規則用的輔助指標，跟儀表板KD面板算法／參數一致，只用到當根與之前的資料
    kd_df = None
    if (
        enter_on_kd_golden_cross
        or enter_on_close_above_ma5_ma20_and_k_above_d
        or enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d
        or exit_on_kd_death_cross_above_80
        or enable_scored_entry
    ):
        kd_df = compute_kd(df, n=cfg.KD_N, m1=cfg.KD_M1, m2=cfg.KD_M2)

    # Squeeze Momentum 進／出場規則用的輔助指標，跟儀表板Squeeze面板算法／參數一致，
    # 只用到當根與之前的資料
    sqz_df = None
    if (
        exit_on_squeeze_lime_to_green
        or enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d
        or enable_scored_entry
    ):
        sqz_df = compute_squeeze_momentum(
            df,
            bb_length=cfg.SQZ_BB_LENGTH,
            bb_mult=cfg.SQZ_BB_MULT,
            kc_length=cfg.SQZ_KC_LENGTH,
            kc_mult=cfg.SQZ_KC_MULT,
            use_true_range=cfg.SQZ_USE_TRUE_RANGE,
        )

    capital = float(initial_capital)
    position: Optional[dict] = None
    trades: List[BacktestTrade] = []
    equity_points = [(df.index[0], capital)]
    ever_liquidated = False
    # 給 enable_stoploss_reentry 用：記錄「最近一次出場」的原因跟成交價，只有在空手
    # 時才有意義（進場成功那一刻會清空，避免舊資料被下一次判斷誤用）
    last_exit_reason: Optional[str] = None
    last_exit_price: Optional[float] = None
    # 給 enable_pending_confirmation_entry 用：是否處於「策略已發出BUY訊號、正在
    # 觀察多頭排列＋均線上升趨勢是否成立」的狀態，只有在空手時才有意義
    pending_watch_active: bool = False
    # 觀察狀態是哪一根K棒開始的（i的索引），確認條件只在「比這根晚」的K棒才會檢查，
    # 避免發出BUY訊號那一根剛好均線條件已經成立，就在同一根直接進場、變成沒有真的
    # 「先觀察」（使用者明確要求：觀察訊號要先發出，不能訊號一發、濾網一符合就買進）
    pending_watch_start_idx: Optional[int] = None
    # 給 enable_long_ma_watch_entry 用：是否處於「策略BUY訊號被『收盤價須高於長期均線』
    # 這一個濾網擋下、正在觀察收盤價是否站上長期均線」的狀態，只有在空手時才有意義；
    # 跟 pending_watch_active 是獨立的一組狀態（enable_pending_confirmation_entry 跟
    # enable_long_ma_watch_entry 是互相獨立的開關，語意上不會同時生效，但狀態變數還是
    # 分開比較不會互相干擾）
    long_ma_watch_active: bool = False
    long_ma_watch_start_idx: Optional[int] = None
    # 給 enable_signal_count_entry_filter 用：從回測最開始累計「符合進場條件的次數」
    # （不管是哪一條進場路徑觸發的，也不管最後有沒有真的進場），故意**不**在
    # _finalize_trade() 裡重置——使用者要的是「跳過最開始那幾次來回洗損的訊號，
    # 之後不用每次都重新暖機」，不是「每一輪都要重新等第N次」，見函式docstring
    # enable_signal_count_entry_filter 的說明
    signal_count_seen = 0

    # ============================================================
    # 分批進場／分批出場的核心記帳邏輯（4個輔助函式）
    #
    # 沒開啟 enable_scaled_entry／enable_scaled_exit 時，第一批就會用100%規劃金額
    # 進場（見下面「entered」區塊），且任何出場規則一律呼叫 _close_remaining() 把
    # 剩餘部位（=全部）一次平倉——數字上跟舊版「一次全額進場、一次全部出場」完全一致，
    # 只是內部改用 avg_entry_price／open_notional／capital_base_after_fills 這幾個
    # 可以隨批次更新的欄位取代舊版固定的 entry_price／notional／capital_after_entry_fee。
    #
    # position dict 的關鍵欄位：
    #   avg_entry_price：目前已進場部位的「金額加權平均進場價」，每加一批進場會重算，
    #                    只要開始出場（分批獲利了結或任何一般出場規則）就不再變動
    #   open_notional：目前還開著、尚未平倉的名目金額
    #   total_planned_notional：這筆交易「規劃的完整名目金額」＝第一批進場當下的
    #                    capital_before × 這筆交易實際套用的槓桿，用來換算每一批
    #                    分批進場／分批出場各自的絕對金額
    #   capital_base_after_fills：目前「已實現」的本金（已扣所有進場手續費、已計入
    #                    所有已實現的出場損益與手續費，但不含還開著的部位的未實現
    #                    損益）。部位完全平倉的那一刻，這個值就是全域 capital 的
    #                    新值（等同舊版 close_position 算出來的 new_capital）
    #   entry_locked：一旦開始出場（不管是分批獲利了結或任何一般出場規則），就鎖住
    #                    不再繼續加碼，避免一邊減碼一邊加碼的矛盾行為
    def _finalize_trade(exit_time, exit_reason: str, last_fill_price: float):
        """部位完全平倉時呼叫：把 capital_base_after_fills 寫回全域 capital，
        並且把這筆交易完整記錄成一筆 BacktestTrade（不管中間經歷了幾批進場/出場）。

        last_fill_price：觸發這次「全部平倉」事件當下的實際成交價（不是加權平均），
        專門存進 final_exit_fill_price 給圖表標記用，讓賣出箭頭的Y座標對得上
        exit_time 那根K棒自己的實際成交價，不會被之前分批獲利了結的較低價格拉低。
        """
        nonlocal capital, position, ever_liquidated, last_exit_reason, last_exit_price
        nonlocal pending_watch_active, pending_watch_start_idx
        nonlocal long_ma_watch_active, long_ma_watch_start_idx
        last_exit_reason = exit_reason
        last_exit_price = last_fill_price
        # 平倉後，之前的「觀察中」狀態（如果有）也一併清空，避免下次真的空手時
        # 誤用到更早之前那次的觀察狀態；要等下一次策略重新發出BUY才會重新開始觀察
        pending_watch_active = False
        pending_watch_start_idx = None
        long_ma_watch_active = False
        long_ma_watch_start_idx = None
        new_capital = position["capital_base_after_fills"]
        if new_capital < 0:
            new_capital = 0.0
        # pnl／pnl_pct 用「這筆交易實際投入的部分」（position["capital_before"]）當
        # 基礎，不是全部本金——即使開了 enable_partial_capital_entry，這筆交易本身
        # 操作得好不好，也不應該被沒投入的閒置資金稀釋
        pnl = new_capital - position["capital_before"]
        pnl_pct = (pnl / position["capital_before"] * 100) if position["capital_before"] else 0.0
        if position["exit_notional_total"] > 1e-9:
            avg_exit_price = position["exit_price_weighted_sum"] / position["exit_notional_total"]
        else:
            # 理論上不會發生（呼叫這裡之前一定至少平倉過一次），保底避免除以0
            avg_exit_price = position["avg_entry_price"]
        # 這筆交易結束後的「全部本金」＝投入部分的結算結果（new_capital，爆倉時已經
        # clip成0）＋一直沒動用的閒置資金（sideline_capital，關閉
        # enable_partial_capital_entry 時固定是0，這裡等於就是 new_capital，跟舊版
        # 行為完全一致）
        account_capital_after_trade = new_capital + position.get("sideline_capital", 0.0)
        trades.append(
            BacktestTrade(
                entry_time=position["first_entry_time"],
                entry_price=position["avg_entry_price"],
                entry_reason=position["first_entry_reason"],
                exit_time=exit_time,
                exit_price=avg_exit_price,
                exit_reason=exit_reason,
                # capital_before／capital_after代表「全部本金」（含閒置資金），
                # 不是只有這筆交易投入的部分，方便交易明細表/CSV看得出帳戶總本金的
                # 完整變化過程；關閉enable_partial_capital_entry時
                # account_capital_before_trade == position["capital_before"]，
                # 跟舊版行為完全一致
                capital_before=position.get(
                    "account_capital_before_trade", position["capital_before"]
                ),
                capital_after=account_capital_after_trade,
                pnl=pnl,
                pnl_pct=pnl_pct,
                invested_capital=position["capital_before"],
                reference_only=position.get("reference_only", False),
                max_drawdown_pct=position.get("max_drawdown_pct", 0.0),
                max_drawdown_time=position.get("max_drawdown_time"),
                entry_tranche_count=position.get("entry_tranche_count", 1),
                exit_tranche_count=position.get("exit_tranche_count", 0),
                first_entry_fill_price=position["first_entry_price"],
                final_exit_fill_price=last_fill_price,
            )
        )
        capital = account_capital_after_trade
        if exit_reason == "爆倉":
            ever_liquidated = True
        position = None

    def _close_remaining(exit_time, exit_price: float, reason: str):
        """既有的「一般出場規則」（策略SELL訊號、固定停損、爆倉、Squeeze逃頂、跌破均線、
        KD死叉、資料區間結束強制平倉）觸發時呼叫：不管分批獲利了結進行到第幾批，一律把
        「當下還剩下的部位」一次全部平倉出場，然後結算整筆交易。
        """
        chunk_notional = position["open_notional"]
        if chunk_notional > 1e-9:
            gross_pnl = (
                chunk_notional
                * (exit_price - position["avg_entry_price"])
                / position["avg_entry_price"]
            )
            exit_fee = chunk_notional * fee_rate if apply_fee else 0.0
            position["capital_base_after_fills"] += gross_pnl - exit_fee
            position["exit_price_weighted_sum"] += chunk_notional * exit_price
            position["exit_notional_total"] += chunk_notional
            position["open_notional"] = 0.0
            position["exit_tranche_count"] += 1
        _finalize_trade(exit_time, reason, exit_price)

    def _realize_partial_tp(exit_time, exit_price: float, target_notional: float):
        """分批獲利了結專用：只平倉 target_notional 這麼多名目金額（若比目前剩餘的
        open_notional還多，自動縮小成剩餘的全部，確保不會出超過實際持有的部位）。
        平倉後若剛好把部位完全出清，直接在這裡結算整筆交易；否則保留部位繼續持有，
        由後續的一般出場規則或下一批獲利了結繼續處理。
        """
        chunk_notional = min(target_notional, position["open_notional"])
        if chunk_notional <= 1e-9:
            return
        gross_pnl = (
            chunk_notional
            * (exit_price - position["avg_entry_price"])
            / position["avg_entry_price"]
        )
        exit_fee = chunk_notional * fee_rate if apply_fee else 0.0
        position["capital_base_after_fills"] += gross_pnl - exit_fee
        position["exit_price_weighted_sum"] += chunk_notional * exit_price
        position["exit_notional_total"] += chunk_notional
        position["open_notional"] -= chunk_notional
        position["exit_tranche_count"] += 1
        position["entry_locked"] = True
        if position["open_notional"] <= 1e-9:
            _finalize_trade(exit_time, "分批獲利了結（全部出場）", exit_price)

    def _add_entry_tranche(fill_price: float, add_pct: float):
        """分批進場專用：用「規劃總名目金額」的 add_pct% 加碼一批，重新計算金額
        加權平均進場價。add_pct 可能因為浮點數誤差略小於理論值，這裡不特別修正，
        累積誤差極小，不影響回測結果的參考價值。
        """
        add_notional = position["total_planned_notional"] * (add_pct / 100.0)
        if add_notional <= 1e-9:
            return
        add_fee = add_notional * fee_rate if apply_fee else 0.0
        new_open_notional = position["open_notional"] + add_notional
        position["avg_entry_price"] = (
            position["avg_entry_price"] * position["open_notional"]
            + fill_price * add_notional
        ) / new_open_notional
        position["open_notional"] = new_open_notional
        position["capital_base_after_fills"] -= add_fee
        position["entry_pct_filled"] += add_pct
        position["entry_tranche_count"] += 1

    for i in range(1, len(df)):
        window_start = max(0, i + 1 - lookback_bars)
        window = df.iloc[window_start : i + 1]
        bar = df.iloc[i]
        bar_time = df.index[i]

        # 持倉中：逐根K棒追蹤「換算槓桿後的本金最大回撤」，用這根的最低價估算最壞情況
        # （不是只看收盤價），不管這根最後有沒有觸發任何出場規則都要更新，所以放在所有
        # 出場判斷（可能會 continue 跳過本根其餘邏輯）之前，確保連「觸發出場的那一根」
        # 本身的最低價也不會漏算。只記錄「本次持倉以來最深的一次」，不會被之後價格回升
        # 覆蓋掉，用意是即使最後獲利出場，也能看出中途最驚險曾經回撤到多少。
        if position is not None:
            bar_low_for_dd = float(bar["low"])
            price_drawdown_pct = max(
                0.0,
                (position["avg_entry_price"] - bar_low_for_dd) / position["avg_entry_price"],
            ) * 100.0
            leveraged_drawdown_pct = min(100.0, price_drawdown_pct * position["leverage"])
            if leveraged_drawdown_pct > position["max_drawdown_pct"]:
                position["max_drawdown_pct"] = leveraged_drawdown_pct
                position["max_drawdown_time"] = bar_time

        # 持倉中：先檢查固定停損（若有開啟），優先權最高——比爆倉檢查更早，因為
        # stop_loss_pct 換算出來的價格跌幅一定比爆倉門檻（1/槓桿）小（已在參數驗證時
        # 確保 stop_loss_pct < 100），代表價格下跌時一定會先碰到停損價，才會碰到爆倉價。
        # 用最低價判斷（比收盤更保守），若這根一開盤就已經跳空跌破停損價，改用開盤價
        # 成交（模擬跳空時只能用更差的價位成交，比理論停損價更真實）。
        if position is not None and exit_on_fixed_stop_loss_pct:
            position_leverage = position["leverage"]
            # enable_squeeze_entry_wider_stop_loss（2026-08-06新增）：這筆交易若是被
            # 「收盤價高於MA5＋Squeeze亮紅轉黑＋K>D」這條進場規則觸發的（用一開始進場
            # 的原因判斷，分批加碼不會改變），改用獨立的squeeze_entry_stop_loss_pct，
            # 不受全局stop_loss_pct影響，詳細設計理由見函式docstring
            # enable_squeeze_entry_wider_stop_loss 的說明。
            effective_stop_loss_pct = stop_loss_pct
            if (
                enable_squeeze_entry_wider_stop_loss
                and position.get("first_entry_reason") == "收盤價高於MA5且Squeeze亮紅轉黑且K>D進場"
            ):
                effective_stop_loss_pct = squeeze_entry_stop_loss_pct
            stop_drop_pct = (effective_stop_loss_pct / 100.0) / position_leverage
            stop_price = position["avg_entry_price"] * (1 - stop_drop_pct)
            bar_low = float(bar["low"])
            if bar_low <= stop_price:
                bar_open = float(bar["open"])
                fill_price = min(stop_price, bar_open)
                _close_remaining(bar_time, fill_price, "固定停損提早出場")
                equity_points.append((bar_time, capital))
                continue

        # 持倉中：再檢查這根K棒有沒有觸發爆倉（用最低價，比只看收盤更保守）。若上面的
        # 固定停損已經先出場，這裡不會再執行到（迴圈已經 continue）。
        if position is not None and simulate_liquidation and position["leverage"] > 1:
            liq_drop_pct = 1.0 / position["leverage"]
            bar_low_drop = (position["avg_entry_price"] - bar["low"]) / position["avg_entry_price"]
            if bar_low_drop >= liq_drop_pct:
                liq_price = position["avg_entry_price"] * (1 - liq_drop_pct)
                _close_remaining(bar_time, liq_price, "爆倉")
                equity_points.append((bar_time, capital))
                continue

        # 分批獲利了結（可選）：持倉獲利擴大時分批出場，跟其他一般出場規則是互相獨立的
        # 路徑——這裡只處理「價格持續上漲」這條路徑；只要其他任何出場規則觸發，一律用
        # _close_remaining() 把剩下的部位一次全部平倉（見下方一般出場規則區塊），不會
        # 只出一部分。同一根K棒如果漲幅一次跨過多個門檻，會依序連續了結多批。
        if (
            position is not None
            and enable_scaled_exit
            and position["exit_tranche_count"] < 3
            and position["open_notional"] > 1e-9
        ):
            curr_close_for_tp = float(bar["close"])
            avg_entry_for_tp = position["avg_entry_price"]
            if (
                position["exit_tranche_count"] == 0
                and curr_close_for_tp >= avg_entry_for_tp * (1 + scaled_exit_rise_pct_1 / 100.0)
            ):
                _realize_partial_tp(
                    bar_time,
                    curr_close_for_tp,
                    position["total_planned_notional"] * (scaled_exit_pct_1 / 100.0),
                )
            if (
                position is not None
                and position["exit_tranche_count"] == 1
                and curr_close_for_tp >= avg_entry_for_tp * (1 + scaled_exit_rise_pct_2 / 100.0)
            ):
                _realize_partial_tp(
                    bar_time,
                    curr_close_for_tp,
                    position["total_planned_notional"] * (scaled_exit_pct_2 / 100.0),
                )
            if (
                position is not None
                and position["exit_tranche_count"] == 2
                and curr_close_for_tp >= avg_entry_for_tp * (1 + scaled_exit_rise_pct_3 / 100.0)
            ):
                # 第三批固定是「剩下全出」，直接傳 open_notional 確保清空、不留殘值
                _realize_partial_tp(bar_time, curr_close_for_tp, position["open_notional"])
            if position is None:
                equity_points.append((bar_time, capital))
                continue

        # 分批進場（可選）：只要還沒開始出場（entry_locked=False）、規劃倉位還沒填滿，
        # 就依「相對第一批進場價的漲幅」門檻繼續加碼。同一根K棒如果漲幅一次跨過兩個
        # 門檻，兩批都會在同一根加碼進去。
        if (
            position is not None
            and enable_scaled_entry
            and not position["entry_locked"]
            and position["entry_pct_filled"] < 100.0 - 1e-9
        ):
            curr_close_for_scale = float(bar["close"])
            first_price = position["first_entry_price"]
            if (
                position["entry_tranche_count"] == 1
                and curr_close_for_scale >= first_price * (1 + scaled_entry_rise_pct_2 / 100.0)
            ):
                _add_entry_tranche(curr_close_for_scale, scaled_entry_pct_2)
            if (
                position["entry_tranche_count"] == 2
                and curr_close_for_scale >= first_price * (1 + scaled_entry_rise_pct_3 / 100.0)
            ):
                # 第三批固定是「剩下全進」
                _add_entry_tranche(curr_close_for_scale, 100.0 - position["entry_pct_filled"])

        if position is None:
            # 本金歸零（曾經爆倉）後，不會再有真的資金去交易，但仍然逐根K棒檢查同一套
            # 進出場規則，把「訊號本來還會怎麼進出場」記錄下來、畫在圖上供參考（灰色標記，
            # 跟真正有資金的交易區分開）。因為 capital 固定是0，notional/手續費/損益都
            # 會自動算出0，不會讓本金變成負的或無中生有多出錢來。
            curr_close = float(bar["close"])
            entered = False
            entry_reason = None

            # enable_scored_entry（可選，預設關閉）：入場評分機制，完全取代下面所有
            # 「策略訊號」跟「額外進場規則」路徑（那些路徑最前面都已經加上
            # not enable_scored_entry 擋掉，這裡開啟時它們一律不會執行）。每一根K棒都
            # 重新計算一次總分，8個評分項目各自獨立判斷成立與否，成立就加對應分數，
            # 總分達到 score_threshold 就用收盤價進場。詳細定義見函式docstring
            # enable_scored_entry 那一段說明。
            if enable_scored_entry:
                score = 0.0
                matched_items = []

                # ①MA5/MA20黃金交叉（這一根MA5由下往上穿越MA20，直接算MA5/MA20，
                # 不透過strategy物件，不受「策略」下拉選單影響）
                if (
                    enable_score_ma_cross
                    and ma5_series is not None
                    and ma20_series is not None
                ):
                    curr_ma5 = ma5_series.iloc[i]
                    curr_ma20 = ma20_series.iloc[i]
                    prev_ma5 = ma5_series.iloc[i - 1]
                    prev_ma20 = ma20_series.iloc[i - 1]
                    if (
                        pd.notna(curr_ma5)
                        and pd.notna(curr_ma20)
                        and pd.notna(prev_ma5)
                        and pd.notna(prev_ma20)
                        and prev_ma5 <= prev_ma20
                        and curr_ma5 > curr_ma20
                    ):
                        score += score_weight_ma_cross
                        matched_items.append("MA5/MA20黃金交叉")

                # ②收盤價高於MA5及MA20
                if (
                    enable_score_close_above_ma5_ma20
                    and ma5_series is not None
                    and ma20_series is not None
                ):
                    curr_ma5 = ma5_series.iloc[i]
                    curr_ma20 = ma20_series.iloc[i]
                    if (
                        pd.notna(curr_ma5)
                        and pd.notna(curr_ma20)
                        and curr_close > curr_ma5
                        and curr_close > curr_ma20
                    ):
                        score += score_weight_close_above_ma5_ma20
                        matched_items.append("收盤價高於MA5及MA20")

                # ③收盤價高於長期均線
                if enable_score_close_above_long_ma and long_ma_series is not None:
                    curr_long_ma = long_ma_series.iloc[i]
                    if pd.notna(curr_long_ma) and curr_close > curr_long_ma:
                        score += score_weight_close_above_long_ma
                        matched_items.append("收盤價高於長期均線")

                # ④長期均線本身是上升趨勢（跟require_long_ma_rising_to_enter同一套
                # 斜率角度算法跟long_ma_rising_min_slope_deg門檻）
                if enable_score_long_ma_rising and long_ma_series is not None:
                    curr_long_ma = long_ma_series.iloc[i]
                    prev_long_ma = long_ma_series.iloc[i - 1]
                    if pd.notna(curr_long_ma) and pd.notna(prev_long_ma) and prev_long_ma:
                        long_ma_slope_pct = (curr_long_ma - prev_long_ma) / prev_long_ma
                        long_ma_slope_deg = math.degrees(math.atan(long_ma_slope_pct))
                        if long_ma_slope_deg > long_ma_rising_min_slope_deg:
                            score += score_weight_long_ma_rising
                            matched_items.append("長期均線上升趨勢")

                # ⑤MA5>MA20>長期均線多頭排列
                if (
                    enable_score_bullish_alignment
                    and ma5_series is not None
                    and ma20_series is not None
                    and long_ma_series is not None
                ):
                    curr_ma5 = ma5_series.iloc[i]
                    curr_ma20 = ma20_series.iloc[i]
                    curr_long_ma = long_ma_series.iloc[i]
                    if (
                        pd.notna(curr_ma5)
                        and pd.notna(curr_ma20)
                        and pd.notna(curr_long_ma)
                        and curr_ma5 > curr_ma20 > curr_long_ma
                    ):
                        score += score_weight_bullish_alignment
                        matched_items.append("MA5>MA20>長期均線多頭排列")

                # ⑥KD黃金交叉（跟enter_on_kd_golden_cross同一套定義跟門檻）
                if enable_score_kd_golden_cross and kd_df is not None:
                    curr_k = kd_df["k"].iloc[i]
                    curr_d = kd_df["d"].iloc[i]
                    prev_k = kd_df["k"].iloc[i - 1]
                    prev_d = kd_df["d"].iloc[i - 1]
                    if (
                        pd.notna(curr_k)
                        and pd.notna(curr_d)
                        and pd.notna(prev_k)
                        and pd.notna(prev_d)
                        and prev_k <= kd_golden_cross_threshold
                        and prev_d <= kd_golden_cross_threshold
                        and prev_k <= prev_d
                        and curr_k > curr_d
                    ):
                        score += score_weight_kd_golden_cross
                        matched_items.append(f"KD黃金交叉（{kd_golden_cross_threshold:.0f}以下）")

                # ⑦收盤價高於MA5及MA20且K>D（跟
                # enter_on_close_above_ma5_ma20_and_k_above_d同一套定義）
                if (
                    enable_score_ma5_ma20_k_above_d
                    and ma5_series is not None
                    and kd_df is not None
                ):
                    curr_ma5 = ma5_series.iloc[i]
                    curr_ma20 = ma20_series.iloc[i]
                    curr_k = kd_df["k"].iloc[i]
                    curr_d = kd_df["d"].iloc[i]
                    if (
                        pd.notna(curr_ma5)
                        and pd.notna(curr_ma20)
                        and pd.notna(curr_k)
                        and pd.notna(curr_d)
                        and curr_close > curr_ma5
                        and curr_close > curr_ma20
                        and curr_k > curr_d
                    ):
                        score += score_weight_ma5_ma20_k_above_d
                        matched_items.append("收盤價高於MA5及MA20且K>D")

                # ⑧收盤價高於MA5＋Squeeze亮紅轉黑＋動能值夠負＋K>D（跟
                # enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d同一套定義跟
                # squeeze_red_to_maroon_max_val門檻，但不額外共用長期均線濾網——長期
                # 均線在評分機制裡已經是獨立的第③項，不需要再疊加）
                if (
                    enable_score_squeeze_red_to_maroon
                    and ma5_series is not None
                    and sqz_df is not None
                    and kd_df is not None
                ):
                    curr_ma5 = ma5_series.iloc[i]
                    prev_bcolor = str(sqz_df["bcolor"].iloc[i - 1])
                    curr_bcolor = str(sqz_df["bcolor"].iloc[i])
                    curr_val = sqz_df["val"].iloc[i]
                    curr_k = kd_df["k"].iloc[i]
                    curr_d = kd_df["d"].iloc[i]
                    if (
                        pd.notna(curr_ma5)
                        and curr_close > curr_ma5
                        and prev_bcolor == "red"
                        and curr_bcolor == "maroon"
                        and pd.notna(curr_val)
                        and curr_val <= squeeze_red_to_maroon_max_val
                        and pd.notna(curr_k)
                        and pd.notna(curr_d)
                        and curr_k > curr_d
                    ):
                        score += score_weight_squeeze_red_to_maroon
                        matched_items.append("收盤價高於MA5＋Squeeze亮紅轉黑＋K>D")

                if score >= score_threshold:
                    entered = True
                    items_str = "、".join(matched_items) if matched_items else "無"
                    entry_reason = (
                        f"入場評分機制進場（總分{score:.1f}/門檻{score_threshold:.1f}，"
                        f"符合項目：{items_str}）"
                    )

            # 額外進場規則（可選）：K值與D值皆在指定閾值以下且發生黃金交叉（K由下往上穿越D），
            # 視為超賣區反轉訊號就進場；跟策略本身的進場訊號是兩條獨立的路徑，哪個先觸發就用哪個
            # （enable_scored_entry開啟時，這條路徑會整個跳過，改由評分機制那個分支處理，
            # 見下面「if enable_scored_entry:」區塊）
            if not enable_scored_entry and enter_on_kd_golden_cross and kd_df is not None:
                curr_k = kd_df["k"].iloc[i]
                curr_d = kd_df["d"].iloc[i]
                prev_k = kd_df["k"].iloc[i - 1]
                prev_d = kd_df["d"].iloc[i - 1]
                if (
                    pd.notna(curr_k)
                    and pd.notna(curr_d)
                    and pd.notna(prev_k)
                    and pd.notna(prev_d)
                    and prev_k <= kd_golden_cross_threshold
                    and prev_d <= kd_golden_cross_threshold
                    and prev_k <= prev_d
                    and curr_k > curr_d
                ):
                    entered = True
                    entry_reason = f"KD黃金交叉（{kd_golden_cross_threshold:.0f}以下）進場"

            # 額外進場規則（可選）：收盤價同時高於MA5與MA20，且K>D（多頭排列＋動能偏多），
            # 就進場；跟策略本身的進場訊號是兩條獨立的路徑，哪個先觸發就用哪個
            if (
                not entered
                and not enable_scored_entry
                and enter_on_close_above_ma5_ma20_and_k_above_d
                and ma5_series is not None
                and kd_df is not None
            ):
                curr_ma5 = ma5_series.iloc[i]
                curr_ma20 = ma20_series.iloc[i]
                curr_k = kd_df["k"].iloc[i]
                curr_d = kd_df["d"].iloc[i]
                if (
                    pd.notna(curr_ma5)
                    and pd.notna(curr_ma20)
                    and pd.notna(curr_k)
                    and pd.notna(curr_d)
                    and curr_close > curr_ma5
                    and curr_close > curr_ma20
                    and curr_k > curr_d
                ):
                    entered = True
                    entry_reason = "收盤價高於MA5及MA20且K>D進場"

            # 額外進場規則（可選）：收盤價高於MA5、Squeeze Momentum動能柱由亮紅（red）轉
            # 黑紅（maroon，空頭動能開始減弱但還沒翻正）且轉換那一根動能值夠負（跌深反彈）、
            # 且K>D，四個條件同時成立才進場；跟策略本身的進場訊號、其他額外進場規則都是
            # 互相獨立的路徑，哪個先觸發就用哪個。用意是比原生均線交叉訊號更早進場：均線
            # 交叉通常要等漲勢確立一段才觸發，這個規則改看「下跌動能剛開始減弱」（比等動能
            # 真的翻正更早），代價是更敏感、容易在下跌途中的短暫反彈被雜訊誤觸發，動能門檻
            # 是為了只在跌得夠深時才放行。若 require_close_above_long_ma_to_enter 有開啟，
            # 這條路徑也會共用同一個長期均線濾網（避免熊市反彈時誤觸發），這點跟其他額外
            # 進場規則（KD黃金交叉、MA5MA20+K>D）不共用濾網不一樣，是使用者特別要求的。
            if (
                not entered
                and not enable_scored_entry
                and enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d
                and ma5_series is not None
                and sqz_df is not None
                and kd_df is not None
            ):
                curr_ma5 = ma5_series.iloc[i]
                prev_bcolor = str(sqz_df["bcolor"].iloc[i - 1])
                curr_bcolor = str(sqz_df["bcolor"].iloc[i])
                curr_val = sqz_df["val"].iloc[i]
                curr_k = kd_df["k"].iloc[i]
                curr_d = kd_df["d"].iloc[i]
                ok_to_enter_red_to_maroon = (
                    pd.notna(curr_ma5)
                    and curr_close > curr_ma5
                    and prev_bcolor == "red"
                    and curr_bcolor == "maroon"
                    and pd.notna(curr_val)
                    and curr_val <= squeeze_red_to_maroon_max_val
                    and pd.notna(curr_k)
                    and pd.notna(curr_d)
                    and curr_k > curr_d
                )
                if (
                    ok_to_enter_red_to_maroon
                    and require_close_above_long_ma_to_enter
                    and long_ma_series is not None
                ):
                    curr_long_ma = long_ma_series.iloc[i]
                    ok_to_enter_red_to_maroon = (
                        pd.notna(curr_long_ma) and curr_close > curr_long_ma
                    )
                if ok_to_enter_red_to_maroon:
                    entered = True
                    entry_reason = "收盤價高於MA5且Squeeze亮紅轉黑且K>D進場"

            # 額外進場規則（可選，預設關閉）：停損後歸隊補進場。只有在「上一筆交易明確是
            # 被固定停損出場的」這個特定情境才會啟用，其他任何出場原因（策略訊號、Squeeze
            # 逃頂、跌破均線、KD死叉、資料區間結束強制平倉）都不會觸發這條路徑；範圍刻意
            # 縮得很窄，見函式docstring最後一點的說明。
            if (
                not entered
                and not enable_scored_entry
                and enable_stoploss_reentry
                and long_ma_series is not None
                and last_exit_reason == "固定停損提早出場"
                and last_exit_price is not None
                and curr_close > last_exit_price
            ):
                lookback_idx = i - stoploss_reentry_ma_lookback_bars
                if lookback_idx >= 0:
                    curr_long_ma = long_ma_series.iloc[i]
                    past_long_ma = long_ma_series.iloc[lookback_idx]
                    if (
                        pd.notna(curr_long_ma)
                        and pd.notna(past_long_ma)
                        and past_long_ma > 0
                        and curr_long_ma
                        > past_long_ma * (1 + stoploss_reentry_ma_min_rise_pct / 100.0)
                        and curr_close > curr_long_ma
                    ):
                        entered = True
                        entry_reason = "停損後歸隊補進場（長期均線轉為上升）"

            # 額外進場規則（可選，預設關閉）：爆倉後歸隊補進場。跟上面「停損後歸隊
            # 補進場」是互相獨立的兩個開關，各自只認自己對應的出場原因——這裡只有在
            # 「上一筆交易明確是被爆倉出場的」這個特定情境才會啟用，其他任何出場原因
            # （策略訊號、固定停損、Squeeze逃頂、跌破均線、KD死叉、資料區間結束強制
            # 平倉）都不會觸發這條路徑；設計方式（回看N根比較＋漲幅門檻確認長期均線
            # 真的轉向、且收盤價要先站回出場價之上）完全比照停損後歸隊補進場，見函式
            # docstring enable_liquidation_reentry 的說明。
            if (
                not entered
                and not enable_scored_entry
                and enable_liquidation_reentry
                and long_ma_series is not None
                and last_exit_reason == "爆倉"
                and last_exit_price is not None
                and curr_close > last_exit_price
            ):
                lookback_idx = i - liquidation_reentry_ma_lookback_bars
                if lookback_idx >= 0:
                    curr_long_ma = long_ma_series.iloc[i]
                    past_long_ma = long_ma_series.iloc[lookback_idx]
                    if (
                        pd.notna(curr_long_ma)
                        and pd.notna(past_long_ma)
                        and past_long_ma > 0
                        and curr_long_ma
                        > past_long_ma * (1 + liquidation_reentry_ma_min_rise_pct / 100.0)
                        and curr_close > curr_long_ma
                    ):
                        entered = True
                        entry_reason = "爆倉後歸隊補進場（長期均線轉為上升）"

            if not entered and not enable_scored_entry:
                signal = strategy.generate_signal(window)
                if enable_pending_confirmation_entry:
                    # 延遲確認模式：見函式docstring enable_pending_confirmation_entry
                    # 的說明。完全取代下面else分支那組即時濾網對「策略訊號」路徑的效果。
                    if signal.signal_type == "SELL":
                        pending_watch_active = False
                        pending_watch_start_idx = None
                    elif signal.signal_type == "BUY" and not pending_watch_active:
                        pending_watch_active = True
                        pending_watch_start_idx = i

                    # 只有「比觀察開始那一根更晚」的K棒才會檢查確認條件——確保一定是
                    # 先發出觀察訊號，之後某一根才可能真正進場，不會發訊號那一根剛好
                    # 條件已經成立就當根直接買進（等於沒有真的先觀察）
                    if (
                        pending_watch_active
                        and pending_watch_start_idx is not None
                        and i > pending_watch_start_idx
                        and ma5_series is not None
                        and ma20_series is not None
                        and long_ma_series is not None
                    ):
                        lookback_idx = i - pending_confirmation_ma_lookback_bars
                        if lookback_idx >= 0:
                            curr_ma5 = ma5_series.iloc[i]
                            curr_ma20 = ma20_series.iloc[i]
                            curr_long_ma = long_ma_series.iloc[i]
                            past_ma5 = ma5_series.iloc[lookback_idx]
                            past_ma20 = ma20_series.iloc[lookback_idx]
                            past_long_ma = long_ma_series.iloc[lookback_idx]
                            rise_ratio = 1 + pending_confirmation_ma_min_rise_pct / 100.0
                            confirmed = (
                                pd.notna(curr_ma5)
                                and pd.notna(curr_ma20)
                                and pd.notna(curr_long_ma)
                                and pd.notna(past_ma5)
                                and pd.notna(past_ma20)
                                and pd.notna(past_long_ma)
                                and past_ma5 > 0
                                and past_ma20 > 0
                                and past_long_ma > 0
                                and curr_ma5 > curr_ma20 > curr_long_ma
                                and curr_ma5 > past_ma5 * rise_ratio
                                and curr_ma20 > past_ma20 * rise_ratio
                                and curr_long_ma > past_long_ma * rise_ratio
                            )
                            if confirmed:
                                entered = True
                                entry_reason = "策略訊號進場（延遲確認：多頭排列＋三均線轉為上升趨勢）"
                else:
                    # enable_long_ma_watch_entry（跟enable_pending_confirmation_entry互相
                    # 獨立，這裡是它關閉時才會走的路徑）：觀察期間若策略又發出SELL訊號，
                    # 先取消觀察，要等下一次重新發出BUY才會重新開始觀察
                    if enable_long_ma_watch_entry and signal.signal_type == "SELL":
                        long_ma_watch_active = False
                        long_ma_watch_start_idx = None

                    if signal.signal_type == "BUY":
                        ok_to_enter = True
                        # 唯一被require_close_above_long_ma_to_enter這一濾網擋下時才會是
                        # True，用來判斷要不要進入enable_long_ma_watch_entry的觀察狀態
                        blocked_by_long_ma_filter = False
                        if require_close_above_ma5_ma20_to_enter and ma5_series is not None:
                            curr_ma5 = ma5_series.iloc[i]
                            curr_ma20 = ma20_series.iloc[i]
                            ok_to_enter = (
                                pd.notna(curr_ma5)
                                and pd.notna(curr_ma20)
                                and curr_close > curr_ma5
                                and curr_close > curr_ma20
                            )
                        if ok_to_enter and block_entry_when_ma20_downtrend and ma20_series is not None:
                            curr_ma20 = ma20_series.iloc[i]
                            prev_ma20 = ma20_series.iloc[i - 1]
                            if pd.notna(curr_ma20) and pd.notna(prev_ma20) and curr_ma20 < prev_ma20:
                                ok_to_enter = False
                        if ok_to_enter and block_entry_when_ma20_slope_below_deg and ma20_series is not None:
                            curr_ma20 = ma20_series.iloc[i]
                            prev_ma20 = ma20_series.iloc[i - 1]
                            if pd.notna(curr_ma20) and pd.notna(prev_ma20) and prev_ma20:
                                ma20_slope_pct = (curr_ma20 - prev_ma20) / prev_ma20
                                ma20_slope_deg = math.degrees(math.atan(ma20_slope_pct))
                                if ma20_slope_deg <= -ma20_slope_threshold_deg:
                                    ok_to_enter = False
                        if ok_to_enter and require_close_above_long_ma_to_enter and long_ma_series is not None:
                            curr_long_ma = long_ma_series.iloc[i]
                            long_ma_ok = pd.notna(curr_long_ma) and curr_close > curr_long_ma
                            if not long_ma_ok:
                                blocked_by_long_ma_filter = True
                            ok_to_enter = long_ma_ok
                        if ok_to_enter and require_long_ma_rising_to_enter and long_ma_series is not None:
                            curr_long_ma = long_ma_series.iloc[i]
                            prev_long_ma = long_ma_series.iloc[i - 1]
                            if pd.notna(curr_long_ma) and pd.notna(prev_long_ma) and prev_long_ma:
                                long_ma_slope_pct = (curr_long_ma - prev_long_ma) / prev_long_ma
                                long_ma_slope_deg = math.degrees(math.atan(long_ma_slope_pct))
                                ok_to_enter = long_ma_slope_deg > long_ma_rising_min_slope_deg
                            else:
                                ok_to_enter = False
                        if (
                            ok_to_enter
                            and require_ma_bullish_alignment_to_enter
                            and ma5_series is not None
                            and ma20_series is not None
                            and long_ma_series is not None
                        ):
                            curr_ma5 = ma5_series.iloc[i]
                            curr_ma20 = ma20_series.iloc[i]
                            curr_long_ma = long_ma_series.iloc[i]
                            ok_to_enter = (
                                pd.notna(curr_ma5)
                                and pd.notna(curr_ma20)
                                and pd.notna(curr_long_ma)
                                and curr_ma5 > curr_ma20 > curr_long_ma
                            )
                        if ok_to_enter:
                            entered = True
                            entry_reason = "策略訊號進場"
                        elif (
                            enable_long_ma_watch_entry
                            and blocked_by_long_ma_filter
                            and not long_ma_watch_active
                        ):
                            long_ma_watch_active = True
                            long_ma_watch_start_idx = i

                    # enable_long_ma_watch_entry 觀察中：只有「比觀察開始那一根更晚」的
                    # K棒才會檢查，避免同一根就直接進場；不需要這一根重新發出BUY訊號，
                    # 每根都會持續檢查收盤價是否已經站上長期均線
                    if (
                        not entered
                        and enable_long_ma_watch_entry
                        and long_ma_watch_active
                        and long_ma_watch_start_idx is not None
                        and i > long_ma_watch_start_idx
                        and long_ma_series is not None
                    ):
                        curr_long_ma = long_ma_series.iloc[i]
                        if pd.notna(curr_long_ma) and curr_close > curr_long_ma:
                            entered = True
                            entry_reason = "策略訊號進場（長期均線濾網解除觀察：收盤價站上長期均線）"

            # 第N次符合進場條件才真的進場（enable_signal_count_entry_filter，預設關閉）：
            # 不管上面是哪一條路徑判定entered=True，都在這個統一匯集點一起計算累計次數、
            # 一起套用門檻，詳細設計理念見函式docstring enable_signal_count_entry_filter
            # 的說明。注意這裡只是把entered改回False（這次不真的進場），不影響上面各
            # 進場路徑各自的判斷邏輯，也不會漏算次數。
            if entered and enable_signal_count_entry_filter:
                signal_count_seen += 1
                if signal_count_seen < signal_count_entry_threshold:
                    entered = False

            if entered:
                # 這筆交易實際套用的槓桿：預設就是 leverage；若開啟依波動度動態調整槓桿，
                # 改成依「進場當下的ATR佔收盤價百分比」在 leverage（低波動）跟
                # volatility_leverage_min_leverage（高波動）之間內插，波動越大槓桿越低，
                # 藉此縮小進場位置不好時的最大虧損金額。這筆交易全程（爆倉價位、停損價位）
                # 都固定用進場當下算出來的這個槓桿，不會中途變動。
                effective_leverage = leverage
                if enable_volatility_based_leverage and atr_pct_series is not None:
                    curr_atr_pct = atr_pct_series.iloc[i]
                    if pd.notna(curr_atr_pct):
                        if curr_atr_pct <= volatility_leverage_low_vol_pct:
                            effective_leverage = leverage
                        elif curr_atr_pct >= volatility_leverage_high_vol_pct:
                            effective_leverage = volatility_leverage_min_leverage
                        else:
                            span = (
                                volatility_leverage_high_vol_pct
                                - volatility_leverage_low_vol_pct
                            )
                            t = (curr_atr_pct - volatility_leverage_low_vol_pct) / span
                            effective_leverage = leverage - t * (
                                leverage - volatility_leverage_min_leverage
                            )
                        effective_leverage = max(
                            volatility_leverage_min_leverage,
                            min(leverage, effective_leverage),
                        )

                # enable_partial_capital_entry（可選，預設關閉）：這筆交易只拿目前
                # 全部本金（account_capital_before_trade）的 entry_capital_pct % 出來
                # 投入（capital_before，後面所有槓桿/手續費/分批進場計算都沿用這個
                # 「投入的部分」，完全不用改），剩下沒投入的閒置資金（sideline_capital）
                # 先擺著不動，等這筆交易完全平倉（不管正常出場、停損、還是爆倉）時，
                # 由 _finalize_trade() 把「投入部分的結算結果」＋「閒置資金」加總回全部
                # 本金。關閉時 entry_capital_pct 視同100，sideline_capital固定是0，
                # 跟舊版「每次都全額投入」的行為完全一致。
                account_capital_before_trade = capital
                if enable_partial_capital_entry:
                    capital_before = account_capital_before_trade * (entry_capital_pct / 100.0)
                else:
                    capital_before = account_capital_before_trade
                sideline_capital = account_capital_before_trade - capital_before
                total_planned_notional = capital_before * effective_leverage
                # 沒開啟分批進場時，第一批就直接用100%規劃金額進場，等同舊版「一次
                # 全額進場」的行為
                entry_pct_1 = scaled_entry_pct_1 if enable_scaled_entry else 100.0
                tranche1_notional = total_planned_notional * (entry_pct_1 / 100.0)
                entry_fee = tranche1_notional * fee_rate if apply_fee else 0.0
                capital_base_after_fills = capital_before - entry_fee
                position = {
                    "first_entry_time": bar_time,
                    "first_entry_price": curr_close,
                    "first_entry_reason": entry_reason,
                    "avg_entry_price": curr_close,
                    "open_notional": tranche1_notional,
                    "total_planned_notional": total_planned_notional,
                    "entry_pct_filled": entry_pct_1,
                    "entry_tranche_count": 1,
                    "exit_tranche_count": 0,
                    "entry_locked": False,
                    "leverage": effective_leverage,
                    "capital_before": capital_before,
                    "capital_base_after_fills": capital_base_after_fills,
                    # 給 enable_partial_capital_entry 用：這筆交易開始前「全部本金」
                    # （含閒置資金）跟「閒置、沒投入這筆交易的資金」，_finalize_trade()
                    # 平倉結算、以及交易明細表的「本次前本金」欄位要用；關閉這個功能時
                    # account_capital_before_trade == capital_before、sideline_capital
                    # 固定是0，等於沒有任何影響
                    "account_capital_before_trade": account_capital_before_trade,
                    "sideline_capital": sideline_capital,
                    # 本金已經歸零才進場的話（含閒置資金也歸零，不是只看這筆投入的部分），
                    # 這整趟（進場+之後的出場）都只是參考訊號，不是真的有資金在動
                    "reference_only": account_capital_before_trade <= 0,
                    # 持倉期間追蹤用：換算槓桿後的本金最大回撤百分比／發生時間，逐根K棒更新
                    "max_drawdown_pct": 0.0,
                    "max_drawdown_time": bar_time,
                    # 分批出場用的加權平均出場價累加器
                    "exit_price_weighted_sum": 0.0,
                    "exit_notional_total": 0.0,
                }
                # 進場成功，清空「上次出場」的記憶，避免下一次真的又空手時，
                # enable_stoploss_reentry 誤用到更早之前那次（不是這次）的出場資訊
                last_exit_reason = None
                last_exit_price = None
                # 進場成功（不管是哪條路徑），「觀察中」狀態也一併清空
                pending_watch_active = False
                pending_watch_start_idx = None
                long_ma_watch_active = False
                long_ma_watch_start_idx = None
                # 權益曲線要反映「全部本金」，不能只算投入的那一部分，所以要把還沒
                # 投入的閒置資金（sideline_capital，關閉enable_partial_capital_entry
                # 時固定是0）加回來
                equity_points.append((bar_time, capital_base_after_fills + sideline_capital))
            else:
                equity_points.append((bar_time, capital))
        else:
            curr_close = float(bar["close"])
            exited = False

            # 盤中最低價跌破MA5及MA20就提早出場（比收盤價更敏感）：這根K棒的最低價本來就
            # 是「這根還沒收盤前」就已經出現的價格，邏輯上比等這根收盤才判斷的規則更早反應，
            # 所以放在所有規則最前面檢查、優先權最高。用最低價當出場價（模擬盤中反應時
            # 大約能成交的價位，不是等收盤價才出場）。
            if exit_on_intrabar_low_below_ma5_ma20 and ma5_series is not None:
                curr_ma5 = ma5_series.iloc[i]
                curr_ma20 = ma20_series.iloc[i]
                bar_low = float(bar["low"])
                if (
                    pd.notna(curr_ma5)
                    and pd.notna(curr_ma20)
                    and bar_low < curr_ma5
                    and bar_low < curr_ma20
                ):
                    _close_remaining(bar_time, bar_low, "盤中最低價跌破MA5及MA20提早出場")
                    exited = True

            # Squeeze Momentum動能柱由亮綠（lime）轉黑綠（green）、且動能值夠強（>=門檻）
            # 就提早出場：動能還是正的，只是剛開始減弱，比「動能真的翻負」（KD死叉、收盤價
            # 跌破均線）更早反應，用意是逃頂。額外要求動能值門檻是為了避免零附近小幅震盪
            # 誤觸發，太敏感。優先權僅次於盤中最低價規則，早於策略本身的SELL訊號跟其他
            # 收盤價類規則。
            if not exited and exit_on_squeeze_lime_to_green and sqz_df is not None:
                prev_bcolor = str(sqz_df["bcolor"].iloc[i - 1])
                curr_bcolor = str(sqz_df["bcolor"].iloc[i])
                curr_val = sqz_df["val"].iloc[i]
                if (
                    prev_bcolor == "lime"
                    and curr_bcolor == "green"
                    and pd.notna(curr_val)
                    and curr_val >= squeeze_lime_to_green_min_val
                ):
                    _close_remaining(bar_time, curr_close, "Squeeze Momentum亮綠翻黑提早出場")
                    exited = True

            if not exited:
                signal = strategy.generate_signal(window)
            if not exited and signal.signal_type == "SELL":
                _close_remaining(bar_time, curr_close, "策略訊號出場")
                exited = True
            elif not exited and exit_on_close_below_ma5_ma20 and ma5_series is not None:
                curr_ma5 = ma5_series.iloc[i]
                curr_ma20 = ma20_series.iloc[i]
                if (
                    pd.notna(curr_ma5)
                    and pd.notna(curr_ma20)
                    and curr_close < curr_ma5
                    and curr_close < curr_ma20
                ):
                    _close_remaining(bar_time, curr_close, "收盤價跌破MA5及MA20提早出場")
                    exited = True
            elif not exited and exit_on_kd_death_cross_above_80 and kd_df is not None:
                curr_k = kd_df["k"].iloc[i]
                curr_d = kd_df["d"].iloc[i]
                prev_k = kd_df["k"].iloc[i - 1]
                prev_d = kd_df["d"].iloc[i - 1]
                if (
                    pd.notna(curr_k)
                    and pd.notna(curr_d)
                    and pd.notna(prev_k)
                    and pd.notna(prev_d)
                    and prev_k >= 80
                    and prev_d >= 80
                    and prev_k >= prev_d
                    and curr_k < curr_d
                ):
                    _close_remaining(bar_time, curr_close, "KD死叉（80以上）提早出場")
                    exited = True

            if exited:
                equity_points.append((bar_time, capital))
            else:
                open_notional = position["open_notional"]
                avg_entry_price = position["avg_entry_price"]
                unrealized = open_notional * (curr_close - avg_entry_price) / avg_entry_price
                # 權益曲線要反映「全部本金」，持倉中也要把閒置資金
                # （sideline_capital，關閉enable_partial_capital_entry時固定是0）
                # 加回來，不能只看這筆交易投入部分的未實現損益
                equity_points.append(
                    (
                        bar_time,
                        position["capital_base_after_fills"]
                        + unrealized
                        + position.get("sideline_capital", 0.0),
                    )
                )

    # 資料區間結束時仍持有部位：用最後一根收盤價強制平倉試算（標明是試算，不是真的出場訊號）
    if position is not None:
        last_time = df.index[-1]
        last_price = float(df["close"].iloc[-1])
        _close_remaining(last_time, last_price, "資料區間結束（試算強制平倉）")
        if equity_points and equity_points[-1][0] == last_time:
            equity_points[-1] = (last_time, capital)
        else:
            equity_points.append((last_time, capital))

    equity_curve = pd.Series(
        [v for _, v in equity_points],
        index=pd.Index([t for t, _ in equity_points], name="time"),
        name="equity",
    )

    final_capital = capital
    total_return_pct = (
        (final_capital - initial_capital) / initial_capital * 100 if initial_capital else 0.0
    )
    win_count = sum(1 for t in trades if t.pnl > 0)
    loss_count = sum(1 for t in trades if t.pnl <= 0)

    if not equity_curve.empty:
        running_max = equity_curve.cummax()
        safe_running_max = running_max.replace(0, pd.NA)
        drawdown = (equity_curve - running_max) / safe_running_max
        max_drawdown_pct = float(drawdown.min(skipna=True) * 100) if drawdown.notna().any() else 0.0
    else:
        max_drawdown_pct = 0.0

    return BacktestResult(
        trades=trades,
        equity_curve=equity_curve,
        initial_capital=initial_capital,
        final_capital=final_capital,
        total_return_pct=total_return_pct,
        win_count=win_count,
        loss_count=loss_count,
        liquidated=ever_liquidated,
        max_drawdown_pct=max_drawdown_pct,
    )
