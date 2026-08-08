"""
策略層 (Strategy Engine)

定義統一的策略介面：輸入一段 K 線 DataFrame，輸出一個 Signal。
之後要新增其他策略（RSI、布林通道...），只要繼承 Strategy 並實作 generate_signal()，
不需要改動風控層/執行層的任何程式碼。
"""
from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd


@dataclass
class Signal:
    signal_type: str  # "BUY" / "SELL" / "HOLD"
    strategy_name: str
    confidence: float
    reason: str
    indicators: dict


class Strategy:
    name: str = "base_strategy"

    def generate_signal(self, df: pd.DataFrame) -> Signal:
        raise NotImplementedError


class MovingAverageCrossStrategy(Strategy):
    """
    最簡單的均線交叉策略：
    - 短均線 (fast_window) 上穿長均線 (slow_window) → BUY
    - 短均線下穿長均線 → SELL
    - 其他 → HOLD

    這是驗證「訊號→風控→下單→紀錄」全流程的試驗品，不代表這策略本身有獲利能力，
    正式使用前務必先回測。
    """

    name = "ma_cross"

    def __init__(self, fast_window: int = 5, slow_window: int = 20):
        self.fast_window = fast_window
        self.slow_window = slow_window

    def generate_signal(self, df: pd.DataFrame) -> Signal:
        if len(df) < self.slow_window + 1:
            return Signal(
                signal_type="HOLD",
                strategy_name=self.name,
                confidence=0.0,
                reason=f"資料不足（需要至少 {self.slow_window + 1} 根K線）",
                indicators={},
            )

        close = df["close"]
        ma_fast = close.rolling(self.fast_window).mean()
        ma_slow = close.rolling(self.slow_window).mean()

        prev_fast, prev_slow = ma_fast.iloc[-2], ma_slow.iloc[-2]
        curr_fast, curr_slow = ma_fast.iloc[-1], ma_slow.iloc[-1]

        indicators = {
            "ma_fast": round(float(curr_fast), 4),
            "ma_slow": round(float(curr_slow), 4),
            "prev_ma_fast": round(float(prev_fast), 4),
            "prev_ma_slow": round(float(prev_slow), 4),
            "last_close": round(float(close.iloc[-1]), 4),
        }

        crossed_up = prev_fast <= prev_slow and curr_fast > curr_slow
        crossed_down = prev_fast >= prev_slow and curr_fast < curr_slow

        # 用乖離幅度粗略當作信心度（差距越大，信心度越高，上限0.95）
        spread_pct = abs(curr_fast - curr_slow) / curr_slow if curr_slow else 0
        confidence = min(0.5 + spread_pct * 20, 0.95)

        if crossed_up:
            return Signal(
                signal_type="BUY",
                strategy_name=self.name,
                confidence=round(confidence, 3),
                reason=f"MA{self.fast_window} 上穿 MA{self.slow_window}",
                indicators=indicators,
            )
        elif crossed_down:
            return Signal(
                signal_type="SELL",
                strategy_name=self.name,
                confidence=round(confidence, 3),
                reason=f"MA{self.fast_window} 下穿 MA{self.slow_window}",
                indicators=indicators,
            )
        else:
            return Signal(
                signal_type="HOLD",
                strategy_name=self.name,
                confidence=0.0,
                reason="無交叉",
                indicators=indicators,
            )


def _linreg_endpoint(y: np.ndarray) -> float:
    """對應 Pine Script 的 linreg(src, length, 0)：
    對視窗內的資料做最小平方回歸，回傳回歸線在「最後一根K棒」上的擬合值
    （不是單純位移，是真的重新配適一條線）。"""
    x = np.arange(len(y))
    slope, intercept = np.polyfit(x, y, 1)
    return intercept + slope * (len(y) - 1)


def compute_squeeze_momentum(
    df: pd.DataFrame,
    bb_length: int = 20,
    bb_mult: float = 2.0,
    kc_length: int = 20,
    kc_mult: float = 1.5,
    use_true_range: bool = True,
) -> pd.DataFrame:
    """
    計算 LazyBear 的 Squeeze Momentum Indicator（TTM Squeeze 衍生版）。

    原始 Pine Script 有個已知 bug：計算布林通道(BB)寬度時誤用了 KC 的乘數
    （multKC）而不是 BB 自己的乘數（mult），這裡已經修正為用 bb_mult。

    回傳的 DataFrame 跟輸入的 df 同樣的 index，多出以下欄位：
    - upper_bb / lower_bb：布林通道上下軌
    - upper_kc / lower_kc：肯特納通道上下軌
    - sqz_on：布林通道收縮在肯特納通道之內（低波動、擠壓中）
    - sqz_off：布林通道擴張到肯特納通道之外（正常/高波動）
    - no_sqz：兩者皆非（邊界情況，較少見）
    - val：動能值（用線性回歸擬合出來的動能，不是單純的價差）
    - bcolor：動能柱狀圖顏色分類（lime/green/red/maroon），對應原始指標的視覺配色
    - scolor：擠壓狀態顏色（black=擠壓中 / gray=已釋放 / blue=邊界情況）
    """
    source = df["close"]

    basis = source.rolling(bb_length).mean()
    bb_dev = bb_mult * source.rolling(bb_length).std(ddof=0)
    upper_bb = basis + bb_dev
    lower_bb = basis - bb_dev

    ma = source.rolling(kc_length).mean()
    if use_true_range:
        prev_close = source.shift(1)
        tr = pd.concat(
            [
                df["high"] - df["low"],
                (df["high"] - prev_close).abs(),
                (df["low"] - prev_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
    else:
        tr = df["high"] - df["low"]
    range_ma = tr.rolling(kc_length).mean()
    upper_kc = ma + range_ma * kc_mult
    lower_kc = ma - range_ma * kc_mult

    # 前 bb_length/kc_length 根K棒的通道還沒有足夠資料可算（rolling window 未滿），
    # upper_bb/upper_kc 等會是 NaN。NaN 做比較預設回傳 False，若不特別處理，
    # sqz_on/sqz_off 會同時變 False，導致 no_sqz 被誤判為 True（顯示藍色X，
    # 看起來像「沒有擠壓」，但其實只是資料還沒準備好），這裡用 valid 遮罩排除這段暖身期。
    valid = upper_bb.notna() & lower_bb.notna() & upper_kc.notna() & lower_kc.notna()
    sqz_on = valid & (lower_bb > lower_kc) & (upper_bb < upper_kc)
    sqz_off = valid & (lower_bb < lower_kc) & (upper_bb > upper_kc)
    no_sqz = valid & ~sqz_on & ~sqz_off

    highest_high = df["high"].rolling(kc_length).max()
    lowest_low = df["low"].rolling(kc_length).min()
    sma_close = source.rolling(kc_length).mean()
    avg_hl = (highest_high + lowest_low) / 2
    avg_all = (avg_hl + sma_close) / 2
    diff = source - avg_all
    val = diff.rolling(kc_length).apply(_linreg_endpoint, raw=True)

    prev_val = val.shift(1)
    is_positive = val > 0
    is_increasing = val > prev_val
    bcolor = np.select(
        [
            is_positive & is_increasing,
            is_positive & ~is_increasing,
            ~is_positive & (val < prev_val),
        ],
        ["lime", "green", "red"],
        default="maroon",
    )
    # 暖身期（資料不足）不給狀態顏色，讓儀表板知道這幾根K棒不該畫擠壓狀態的X標記
    scolor = np.select([~valid, no_sqz, sqz_on], [None, "blue", "black"], default="gray")

    result = pd.DataFrame(
        {
            "upper_bb": upper_bb,
            "lower_bb": lower_bb,
            "upper_kc": upper_kc,
            "lower_kc": lower_kc,
            "sqz_on": sqz_on,
            "sqz_off": sqz_off,
            "no_sqz": no_sqz,
            "val": val,
            "bcolor": bcolor,
            "scolor": scolor,
        },
        index=df.index,
    )
    return result


def compute_kd(
    df: pd.DataFrame,
    n: int = 9,
    m1: int = 3,
    m2: int = 3,
) -> pd.DataFrame:
    """
    計算 KD 指標（隨機指標 Stochastic Oscillator，台灣慣用的「KD值」平滑算法）。

    RSV = (收盤價 - n期最低價) / (n期最高價 - n期最低價) * 100
    K   = 前一日K值 * (m1-1)/m1 + 今日RSV * 1/m1     （預設 m1=3，即 K = 2/3*K_prev + 1/3*RSV）
    D   = 前一日D值 * (m2-1)/m2 + 今日K值 * 1/m2     （預設 m2=3，即 D = 2/3*D_prev + 1/3*K）

    第一根K棒沒有前一日資料，K/D 初始值設為 50（業界常見慣例）。
    回傳的 DataFrame 跟輸入的 df 同樣的 index，多出 k / d 兩欄。
    """
    lowest_low = df["low"].rolling(n).min()
    highest_high = df["high"].rolling(n).max()
    denom = (highest_high - lowest_low).replace(0, np.nan)  # 避免除以0（極端盤整）
    rsv = ((df["close"] - lowest_low) / denom * 100).fillna(50)

    k_values = []
    d_values = []
    prev_k, prev_d = 50.0, 50.0
    for r in rsv:
        curr_k = prev_k * (m1 - 1) / m1 + r / m1
        curr_d = prev_d * (m2 - 1) / m2 + curr_k / m2
        k_values.append(curr_k)
        d_values.append(curr_d)
        prev_k, prev_d = curr_k, curr_d

    return pd.DataFrame({"k": k_values, "d": d_values}, index=df.index)


class SqueezeMomentumStrategy(Strategy):
    """
    LazyBear Squeeze Momentum Indicator 的交易規則版本，
    交易邏輯依 John Carter《Mastering the Trade》第11章的建議簡化而來：

    - 進場（BUY）：擠壓剛釋放（上一根還在擠壓=黑，這一根已釋放=灰）且動能 val > 0
      → 做多，方向跟隨釋放當下的動能方向
    - 出場（SELL）：動能由正翻負（val 由正變負/零）→ 出場
      這是「動能改變方向」的簡化判斷；原文描述的「顏色改變就出場」在實務上幾乎每根都會變色，
      過於敏感，這裡改用「正負翻轉」這個更穩健、可回測的版本，之後可以再調整。
    - 本機器人目前只做多單（現貨），擠壓釋放但動能為負的情況（理論上該做空）目前判定為 HOLD，
      沒有實作放空邏輯。

    注意：這只是把一個「視覺化指標」轉譯成「進出場規則」的其中一種合理版本，
    不代表這樣一定能獲利，正式使用前務必先回測、觀察 dry-run 一段時間。
    """

    name = "squeeze_momentum"

    def __init__(
        self,
        bb_length: int = 20,
        bb_mult: float = 2.0,
        kc_length: int = 20,
        kc_mult: float = 1.5,
        use_true_range: bool = True,
    ):
        self.bb_length = bb_length
        self.bb_mult = bb_mult
        self.kc_length = kc_length
        self.kc_mult = kc_mult
        self.use_true_range = use_true_range

    def generate_signal(self, df: pd.DataFrame) -> Signal:
        min_bars = max(self.bb_length, self.kc_length) + 5
        if len(df) < min_bars:
            return Signal(
                signal_type="HOLD",
                strategy_name=self.name,
                confidence=0.0,
                reason=f"資料不足（需要至少 {min_bars} 根K線）",
                indicators={},
            )

        ind = compute_squeeze_momentum(
            df,
            bb_length=self.bb_length,
            bb_mult=self.bb_mult,
            kc_length=self.kc_length,
            kc_mult=self.kc_mult,
            use_true_range=self.use_true_range,
        )

        prev_sqz_on = bool(ind["sqz_on"].iloc[-2])
        curr_val = float(ind["val"].iloc[-1])
        prev_val = float(ind["val"].iloc[-2])

        squeeze_release = prev_sqz_on and bool(ind["sqz_off"].iloc[-1])
        momentum_flip_bearish = prev_val > 0 and curr_val <= 0

        indicators = {
            "val": round(curr_val, 4),
            "prev_val": round(prev_val, 4),
            "sqz_state": "ON(擠壓中)" if ind["sqz_on"].iloc[-1] else (
                "OFF(已釋放)" if ind["sqz_off"].iloc[-1] else "NONE"
            ),
            "bcolor": str(ind["bcolor"].iloc[-1]),
        }

        # 信心度暫時用固定值（正式判定事件才給），之後可以改用動能强度/ATR正規化來動態調整
        FIXED_CONFIDENCE = 0.7

        if squeeze_release and curr_val > 0:
            return Signal(
                signal_type="BUY",
                strategy_name=self.name,
                confidence=FIXED_CONFIDENCE,
                reason=f"擠壓釋放（黑轉灰）且動能轉正 val={curr_val:.2f}",
                indicators=indicators,
            )
        elif momentum_flip_bearish:
            return Signal(
                signal_type="SELL",
                strategy_name=self.name,
                confidence=FIXED_CONFIDENCE,
                reason=f"動能由正轉負 val={curr_val:.2f}（上一根 {prev_val:.2f}）",
                indicators=indicators,
            )
        else:
            return Signal(
                signal_type="HOLD",
                strategy_name=self.name,
                confidence=0.0,
                reason="沒有進出場事件",
                indicators=indicators,
            )


class SqueezeMomentumColorStrategy(Strategy):
    """
    純粹用 Squeeze Momentum 動能柱的顏色轉換來判斷進出場，跟 SqueezeMomentumStrategy
    （擠壓釋放＋動能正負翻轉那個版本）是兩種不同的規則、互相獨立，方便使用者用同一個
    「策略獲利試算」頁面比較兩種版本的績效。

    動能柱顏色（跟 compute_squeeze_momentum() 的 bcolor 完全一致）：
    - lime（亮綠）：val > 0 且比前一根高（多頭動能在加速）
    - green（黑綠/暗綠）：val > 0 但比前一根低（多頭動能在減弱，仍是正的）
    - red（亮紅）：val <= 0 且比前一根更低（空頭動能在加速）
    - maroon（黑紅/暗紅）：val <= 0 但沒有更低、比前一根高或持平（空頭動能在減弱）

    進場（BUY，只要滿足其中一種）：
    1. 黑紅轉綠：上一根是 red 或 maroon（動能為負），這一根變成 green 或 lime
       （動能由負翻正），是最基本的「動能翻多」訊號
    2. 亮紅翻黑：上一根 red、這一根 maroon（動能還是負的，但下跌力道開始減弱），
       不用等動能真的轉正就先進場，比訊號1更早、也更容易被雜訊洗（動能可能之後
       又轉強下跌，不會真的翻正）
    3. 黑綠翻亮綠：上一根 green、這一根 lime（動能本來就是正的、中途稍微減弱後
       又重新加速），用來抓「回檔後動能重新走強」的加碼/再進場點

    出場（SELL）：
    - 亮綠翻黑：上一根 lime、這一根 green（多頭動能剛開始減弱，還沒轉負），
      這是用意在提早出場（逃頂）——不用等動能真的翻負，只要「還在漲但漲的力道
      開始變弱」就先出場，比等 val 真的 <= 0 反應更快，代價是可能提早出場、
      少賺後面動能又重新加速的部分。

    只做多單、沒有放空邏輯，跟其他策略一致。這是把一種視覺化判讀習慣（看動能柱顏色
    轉換）轉譯成規則版本，不代表這樣一定能獲利，正式使用前務必先回測、觀察一段時間。
    """

    name = "squeeze_momentum_color"

    def __init__(
        self,
        bb_length: int = 20,
        bb_mult: float = 2.0,
        kc_length: int = 20,
        kc_mult: float = 1.5,
        use_true_range: bool = True,
    ):
        self.bb_length = bb_length
        self.bb_mult = bb_mult
        self.kc_length = kc_length
        self.kc_mult = kc_mult
        self.use_true_range = use_true_range

    def generate_signal(self, df: pd.DataFrame) -> Signal:
        min_bars = max(self.bb_length, self.kc_length) + 5
        if len(df) < min_bars:
            return Signal(
                signal_type="HOLD",
                strategy_name=self.name,
                confidence=0.0,
                reason=f"資料不足（需要至少 {min_bars} 根K線）",
                indicators={},
            )

        ind = compute_squeeze_momentum(
            df,
            bb_length=self.bb_length,
            bb_mult=self.bb_mult,
            kc_length=self.kc_length,
            kc_mult=self.kc_mult,
            use_true_range=self.use_true_range,
        )

        prev_bcolor = str(ind["bcolor"].iloc[-2])
        curr_bcolor = str(ind["bcolor"].iloc[-1])
        curr_val = float(ind["val"].iloc[-1])

        indicators = {
            "val": round(curr_val, 4),
            "prev_bcolor": prev_bcolor,
            "bcolor": curr_bcolor,
        }

        # 信心度暫時用固定值，之後可以改用動能強度/ATR正規化來動態調整
        FIXED_CONFIDENCE = 0.7

        if prev_bcolor in ("red", "maroon") and curr_bcolor in ("green", "lime"):
            return Signal(
                signal_type="BUY",
                strategy_name=self.name,
                confidence=FIXED_CONFIDENCE,
                reason=f"黑紅轉綠（動能由負轉正，{prev_bcolor}→{curr_bcolor}）",
                indicators=indicators,
            )
        elif prev_bcolor == "red" and curr_bcolor == "maroon":
            return Signal(
                signal_type="BUY",
                strategy_name=self.name,
                confidence=FIXED_CONFIDENCE,
                reason="亮紅翻黑（空頭動能減弱，尚未轉正）",
                indicators=indicators,
            )
        elif prev_bcolor == "green" and curr_bcolor == "lime":
            return Signal(
                signal_type="BUY",
                strategy_name=self.name,
                confidence=FIXED_CONFIDENCE,
                reason="黑綠翻亮綠（多頭動能重新加速）",
                indicators=indicators,
            )
        elif prev_bcolor == "lime" and curr_bcolor == "green":
            return Signal(
                signal_type="SELL",
                strategy_name=self.name,
                confidence=FIXED_CONFIDENCE,
                reason="亮綠翻黑（多頭動能開始減弱，提早出場）",
                indicators=indicators,
            )
        else:
            return Signal(
                signal_type="HOLD",
                strategy_name=self.name,
                confidence=0.0,
                reason="沒有進出場事件",
                indicators=indicators,
            )


class LongMATrendStrategy(Strategy):
    """
    單一長期均線趨勢策略：只看一條長期均線（預設50根K棒，週期可自訂）本身的斜率，
    完全不看價格有沒有站上/站下均線、也不看短期均線交叉——只要這條均線本身是上升
    趨勢（這根比前一根高）就進場做多，不是上升趨勢（走平或下降）就出場。

    設計目的：拿掉短期價格雜訊的干擾，完全跟著長期均線本身的方向做多。跟
    MovingAverageCrossStrategy（看MA5/MA20交叉）、SqueezeMomentumStrategy／
    SqueezeMomentumColorStrategy（看動能柱）都是不同性質的訊號來源——這個策略的
    訊號變化很慢（均線本身通常要連續好幾根K棒才會真的轉向），進出場次數會比其他
    策略少很多，代價是反應慢、容易晚進場也晚出場（趨勢已經走了一段才追上、反轉後
    也要等均線真的轉向才出場，來回會有滯後的損耗）。

    只在「策略獲利試算」頁面的獨立策略選單可選（讀 bot_config.LONG_MA_TREND_PERIOD
    當預設週期），沒有接到 get_active_strategy()／bot_config.ACTIVE_STRATEGY，
    機器人實際下單不會用到這個策略。
    """

    name = "long_ma_trend"

    def __init__(self, ma_period: int = 50):
        self.ma_period = ma_period

    def generate_signal(self, df: pd.DataFrame) -> Signal:
        if len(df) < self.ma_period + 1:
            return Signal(
                signal_type="HOLD",
                strategy_name=self.name,
                confidence=0.0,
                reason=f"資料不足（需要至少 {self.ma_period + 1} 根K線）",
                indicators={},
            )

        ma = df["close"].rolling(self.ma_period).mean()
        curr_ma = ma.iloc[-1]
        prev_ma = ma.iloc[-2]

        if pd.isna(curr_ma) or pd.isna(prev_ma):
            return Signal(
                signal_type="HOLD",
                strategy_name=self.name,
                confidence=0.0,
                reason=f"MA{self.ma_period}資料不足",
                indicators={},
            )

        indicators = {"ma": float(curr_ma), "prev_ma": float(prev_ma)}
        rising = curr_ma > prev_ma

        if rising:
            return Signal(
                signal_type="BUY",
                strategy_name=self.name,
                confidence=0.6,
                reason=f"MA{self.ma_period}呈現上升趨勢就進場（{prev_ma:.2f}→{curr_ma:.2f}）",
                indicators=indicators,
            )
        return Signal(
            signal_type="SELL",
            strategy_name=self.name,
            confidence=0.6,
            reason=f"MA{self.ma_period}不是上升趨勢就出場（{prev_ma:.2f}→{curr_ma:.2f}）",
            indicators=indicators,
        )


def get_active_strategy() -> Strategy:
    """
    依 bot_config.ACTIVE_STRATEGY 決定要用哪個策略，run_bot.py / run_bot_scheduled.py /
    dashboard.py 都呼叫這個函式取得策略物件，確保三邊用的是同一個策略、同一組參數。
    想切換策略或調整參數，只需要改 bot_config.py，不用改這三個檔案。
    """
    import bot_config as cfg

    if cfg.ACTIVE_STRATEGY == "ma_cross":
        return MovingAverageCrossStrategy(
            fast_window=cfg.STRATEGY_FAST_WINDOW, slow_window=cfg.STRATEGY_SLOW_WINDOW
        )
    elif cfg.ACTIVE_STRATEGY == "squeeze_momentum":
        return SqueezeMomentumStrategy(
            bb_length=cfg.SQZ_BB_LENGTH,
            bb_mult=cfg.SQZ_BB_MULT,
            kc_length=cfg.SQZ_KC_LENGTH,
            kc_mult=cfg.SQZ_KC_MULT,
            use_true_range=cfg.SQZ_USE_TRUE_RANGE,
        )
    else:
        raise ValueError(
            f"bot_config.ACTIVE_STRATEGY='{cfg.ACTIVE_STRATEGY}' 不是有效選項，"
            "請設為 'ma_cross' 或 'squeeze_momentum'"
        )
