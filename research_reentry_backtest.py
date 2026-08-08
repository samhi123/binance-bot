# -*- coding: utf-8 -*-
"""
研究腳本（非正式引擎的一部分）：比較「空手時補進場機制」的4種方案在真實BTC
週線資料上的表現，用來回答使用者「停損出場後錯過整段漲幅，有沒有追蹤補進場
機制」的問題。

資料來源：因為這個沙盒環境連不到Binance API（測試過，403），改用
btc_daily_2017_2026.csv（已透過金融資料API抓取的BTC/USD日線，2017-01-01～
2026-08-02，共3501根，無缺口），這裡resample成週線（週一開盤～週日收盤，
盡量對齊Binance"1w"K線的週期慣例）。

策略/濾網邏輯完全比照目前機器人實際使用的設定（bot_config.py的LIVE_*系列 +
strategy_engine.py的ma_cross／compute_kd／compute_squeeze_momentum），
只是把它們搬到這裡做向量化前處理＋序列式回測，不是去改動正式引擎檔案。

4個方案，全部共用同一套「基礎進場路徑」（策略本身MA5/MA20交叉事件 + 額外
的Squeeze紅轉黑紅+K>D進場規則）跟同一套「出場規則」（固定停損 > Squeeze
逃頂 > 跌破MA5/MA20 > 策略本身死亡交叉），差別只在「空手時多一條額外的
補進場觸發條件」：

- baseline：沒有額外補進場（＝目前系統實際行為）
- A_bullish_state：只要收盤價 > MA5 > MA20 > MA50（多頭排列成立，不需要
  交叉事件），空手就直接補進場
- B_return_to_exit：空手時，收盤價漲回「上次出場價」之上，且收盤價站上
  長期均線，就補進場（"歸隊"概念）
- C_atr_trail(mult)：空手時追蹤「空手期間以來的最高價」，收盤價從高點拉回
  又重新站上「高點 - mult*ATR14」之上，且收盤價站上長期均線，就補進場
  （類似Chandelier Exit的反向用法），mult分別測2.5跟3.5兩組
"""
import json

import numpy as np
import pandas as pd

from strategy_engine import compute_kd, compute_squeeze_momentum

# ---------------------------------------------------------------
# 1. 讀日線資料、resample成週線
# ---------------------------------------------------------------
daily = pd.read_csv("btc_daily_2017_2026.csv", index_col=0, parse_dates=True)

weekly = daily.resample("W-MON", label="left", closed="left").agg(
    {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
).dropna()

print(f"週線資料：{len(weekly)}根，{weekly.index.min().date()} ~ {weekly.index.max().date()}")
print(f"（確認週期起始是星期幾，應該都是Monday=0）："
      f"{weekly.index.to_series().dt.dayofweek.unique()}")

# ---------------------------------------------------------------
# 2. 套用跟bot_config.py LIVE_*一致的參數，計算指標
# ---------------------------------------------------------------
SQZ_KWARGS = dict(bb_length=20, bb_mult=2.0, kc_length=20, kc_mult=1.5, use_true_range=True)
KD_KWARGS = dict(n=9, m1=3, m2=3)
LONG_MA_PERIOD = 50
STOP_LOSS_PCT = 60.0  # LIVE_STOP_LOSS_PCT（現貨價格跌幅%，非槓桿）
SQUEEZE_LIME_TO_GREEN_MIN_VAL = 15000.0
SQUEEZE_RED_TO_MAROON_MAX_VAL = -10000.0
ATR_PERIOD = 14

close = weekly["close"]
high = weekly["high"]
low = weekly["low"]

ma5 = close.rolling(5).mean()
ma20 = close.rolling(20).mean()
ma50 = close.rolling(LONG_MA_PERIOD).mean()

sqz = compute_squeeze_momentum(weekly, **SQZ_KWARGS)
kd = compute_kd(weekly, **KD_KWARGS)

prev_close = close.shift(1)
tr = pd.concat(
    [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
).max(axis=1)
atr = tr.rolling(ATR_PERIOD).mean()

prev_ma5 = ma5.shift(1)
prev_ma20 = ma20.shift(1)
crossed_up = (prev_ma5 <= prev_ma20) & (ma5 > ma20)
crossed_down = (prev_ma5 >= prev_ma20) & (ma5 < ma20)

bcolor = sqz["bcolor"]
prev_bcolor = bcolor.shift(1)
sqz_val = sqz["val"]

alt_entry_event = (
    (close > ma5)
    & (prev_bcolor == "red")
    & (bcolor == "maroon")
    & (sqz_val <= SQUEEZE_RED_TO_MAROON_MAX_VAL)
    & (kd["k"] > kd["d"])
)

exit_squeeze_event = (
    (prev_bcolor == "lime") & (bcolor == "green") & (sqz_val >= SQUEEZE_LIME_TO_GREEN_MIN_VAL)
)
exit_below_ma_event = (close < ma5) & (close < ma20)

bullish_state = (close > ma5) & (ma5 > ma20) & (ma20 > ma50)

# 長期均線（MA50）「呈上升趨勢」的定義：跟N根之前比＋斜率門檻，
# 比單純跟前一根比更抗雜訊，比連續N根都要漲更不會反應太慢。
LONG_MA_TREND_LOOKBACK = 5  # 跟5週前比
LONG_MA_TREND_MIN_RISE_PCT = 1.5  # 至少要漲1.5%才算「真的在上升」
long_ma_rising = ma50 > ma50.shift(LONG_MA_TREND_LOOKBACK) * (1 + LONG_MA_TREND_MIN_RISE_PCT / 100.0)

n = len(weekly)
dates = weekly.index


# ---------------------------------------------------------------
# 3. 序列式模擬器：逐週判斷進出場（因為要追蹤持倉狀態、上次出場價、
#    空手以來最高點，沒辦法完全向量化，用一個簡單的狀態機模擬）
# ---------------------------------------------------------------
def run_variant(name, extra_entry_check, long_ma_mode="loose"):
    """extra_entry_check(i, state) -> bool，i是目前bar索引，state是dict
    (帶last_exit_price、highest_since_flat)，回傳True代表這條額外規則要進場。

    long_ma_mode：修改「進場時收盤價必須高於長期均線」這條既有濾網本身，
    不是新增補進場路徑（比B2/B3更單純的做法）：
    - "loose"：現況，只要求 close > MA50
    - "strict_base_only"：策略本身進場路徑（MA5/MA20交叉事件）除了
      close > MA50，還要求MA50本身呈上升趨勢；額外進場規則（Squeeze紅轉
      黑紅+K>D）維持原本只看close > MA50，不受影響
    - "strict_all"：策略本身路徑 + 額外進場規則路徑都要求MA50呈上升趨勢
    """
    in_position = False
    entry_price = None
    entry_i = None
    state = {"last_exit_price": None, "highest_since_flat": None, "last_exit_reason": None}

    trades = []  # (entry_date, exit_date, entry_price, exit_price, bars_held, reason)
    equity = [1.0]  # 起始資金正規化為1.0
    position_flags = []

    for i in range(n):
        c = close.iloc[i]
        if pd.isna(ma20.iloc[i]) or pd.isna(ma50.iloc[i]):
            # 暖身期資料不足，均線還沒有值，不做任何判斷
            position_flags.append(False)
            if i > 0:
                equity.append(equity[-1])
            continue

        if in_position:
            position_flags.append(True)
            drop_pct = (entry_price - c) / entry_price * 100.0
            exit_reason = None
            if drop_pct >= STOP_LOSS_PCT:
                exit_reason = "固定停損"
            elif exit_squeeze_event.iloc[i]:
                exit_reason = "Squeeze逃頂"
            elif exit_below_ma_event.iloc[i]:
                exit_reason = "跌破MA5/MA20"
            elif crossed_down.iloc[i]:
                exit_reason = "MA死亡交叉"

            # 逐bar按收盤價估算權益（用bar內報酬更新equity，近似持有期間市值）
            bar_ret = c / close.iloc[i - 1] - 1.0 if i > 0 else 0.0
            equity.append(equity[-1] * (1 + bar_ret))

            if exit_reason is not None:
                trades.append(
                    dict(
                        entry_date=dates[entry_i],
                        exit_date=dates[i],
                        entry_price=entry_price,
                        exit_price=c,
                        bars_held=i - entry_i,
                        ret_pct=(c / entry_price - 1.0) * 100.0,
                        reason=exit_reason,
                    )
                )
                state["last_exit_price"] = c
                state["last_exit_reason"] = exit_reason
                state["highest_since_flat"] = high.iloc[i]
                in_position = False
                entry_price = None
                entry_i = None
        else:
            position_flags.append(False)
            if i > 0:
                equity.append(equity[-1])  # 空手，權益不變

            # 更新空手以來最高價（給ATR方案用；其他方案用不到也沒差）
            if state["highest_since_flat"] is None:
                state["highest_since_flat"] = high.iloc[i]
            else:
                state["highest_since_flat"] = max(state["highest_since_flat"], high.iloc[i])

            base_buy = crossed_up.iloc[i]
            alt_buy = alt_entry_event.iloc[i]

            long_ma_ok_base = c > ma50.iloc[i]
            long_ma_ok_alt = c > ma50.iloc[i]
            if long_ma_mode == "strict_base_only":
                long_ma_ok_base = long_ma_ok_base and bool(long_ma_rising.iloc[i])
            elif long_ma_mode == "strict_all":
                long_ma_ok_base = long_ma_ok_base and bool(long_ma_rising.iloc[i])
                long_ma_ok_alt = long_ma_ok_alt and bool(long_ma_rising.iloc[i])

            do_entry = False
            if base_buy:
                # 策略本身訊號路徑：套用MA5/MA20濾網 + 長期均線濾網
                if c > ma5.iloc[i] and c > ma20.iloc[i] and long_ma_ok_base:
                    do_entry = True
            if not do_entry and alt_buy:
                # 額外進場規則：只受長期均線濾網限制
                if long_ma_ok_alt:
                    do_entry = True
            if not do_entry and extra_entry_check is not None:
                if extra_entry_check(i, state) and c > ma50.iloc[i]:
                    do_entry = True

            if do_entry:
                in_position = True
                entry_price = c
                entry_i = i
                state["last_exit_price"] = None
                state["last_exit_reason"] = None
                state["highest_since_flat"] = None

    # 收尾：若跑完資料還持倉中，用最後一根收盤價強制平倉估算報酬（不計入次數統計勝率外的東西，只影響equity已經算入）
    if in_position:
        trades.append(
            dict(
                entry_date=dates[entry_i],
                exit_date=dates[-1],
                entry_price=entry_price,
                exit_price=close.iloc[-1],
                bars_held=n - 1 - entry_i,
                ret_pct=(close.iloc[-1] / entry_price - 1.0) * 100.0,
                reason="資料結束強制平倉（未實際觸發出場規則，仍在持倉）",
            )
        )

    equity = np.array(equity[: n])  # 保險裁切成一樣長度
    running_max = np.maximum.accumulate(equity)
    drawdown = (equity - running_max) / running_max
    max_dd = drawdown.min() * 100.0

    total_return_pct = (equity[-1] / equity[0] - 1.0) * 100.0
    closed_trades = [t for t in trades if "未實際觸發" not in t["reason"]]
    wins = [t for t in closed_trades if t["ret_pct"] > 0]
    win_rate = (len(wins) / len(closed_trades) * 100.0) if closed_trades else 0.0
    quick_losers = [t for t in closed_trades if t["bars_held"] <= 2 and t["ret_pct"] < 0]
    time_in_market_pct = sum(position_flags) / len(position_flags) * 100.0

    return dict(
        name=name,
        total_return_pct=total_return_pct,
        max_drawdown_pct=max_dd,
        num_trades=len(trades),
        win_rate_pct=win_rate,
        avg_bars_held=np.mean([t["bars_held"] for t in trades]) if trades else 0.0,
        quick_losers=len(quick_losers),
        time_in_market_pct=time_in_market_pct,
        trades=trades,
    )


def no_extra(i, state):
    return False


def bullish_state_check(i, state):
    return bool(bullish_state.iloc[i])


def return_to_exit_check(i, state):
    if state["last_exit_price"] is None:
        return False
    return close.iloc[i] > state["last_exit_price"]


def narrow_return_to_exit_after_stoploss_check(i, state):
    """跟B一樣，但只有在「上次出場原因是固定停損」時才啟用，其他出場原因
    （Squeeze逃頂、跌破均線、死亡交叉）代表策略本身已經正常判斷該出場，
    不需要額外補回去，避免在盤整/轉空的階段被反覆巴來巴去。"""
    if state["last_exit_price"] is None:
        return False
    if state.get("last_exit_reason") != "固定停損":
        return False
    return close.iloc[i] > state["last_exit_price"]


def narrow_return_to_exit_stoploss_and_rising_ma_check(i, state):
    """在窄化版B的基礎上，再加上使用者要求的條件：長期均線（MA50）本身
    也要呈上升趨勢（跟5週前比至少漲1.5%）才補進場，避免在長期均線都還在
    下彎/走平的階段，光靠「價格漲回出場價」就貿然補進場。"""
    if not narrow_return_to_exit_after_stoploss_check(i, state):
        return False
    if pd.isna(long_ma_rising.iloc[i]):
        return False
    return bool(long_ma_rising.iloc[i])


def make_atr_trail_check(mult):
    def _check(i, state):
        if state["highest_since_flat"] is None or pd.isna(atr.iloc[i]):
            return False
        threshold = state["highest_since_flat"] - mult * atr.iloc[i]
        return close.iloc[i] > threshold

    return _check


variants = [
    ("baseline（現況：純事件觸發）", no_extra, "loose"),
    ("A_多頭排列狀態式補進場", bullish_state_check, "loose"),
    ("B_歸隊補進場（漲回上次出場價）", return_to_exit_check, "loose"),
    ("C_ATR追蹤補進場(2.5x ATR14)", make_atr_trail_check(2.5), "loose"),
    ("C_ATR追蹤補進場(3.5x ATR14)", make_atr_trail_check(3.5), "loose"),
    ("B2_窄化：僅固定停損後才歸隊", narrow_return_to_exit_after_stoploss_check, "loose"),
    ("B3_窄化+長期均線需上升趨勢", narrow_return_to_exit_stoploss_and_rising_ma_check, "loose"),
    ("D_加嚴長期均線濾網(僅策略進場路徑)", no_extra, "strict_base_only"),
    ("D_加嚴長期均線濾網(策略+額外規則都要)", no_extra, "strict_all"),
]

results = []
for name, check, mode in variants:
    r = run_variant(name, check, long_ma_mode=mode)
    results.append(r)

# ---------------------------------------------------------------
# 4. Buy & Hold 對照組
# ---------------------------------------------------------------
valid_start = ma50.first_valid_index()
bh_close = close.loc[valid_start:]
bh_return_pct = (bh_close.iloc[-1] / bh_close.iloc[0] - 1.0) * 100.0
bh_equity = bh_close / bh_close.iloc[0]
bh_dd = ((bh_equity - bh_equity.cummax()) / bh_equity.cummax()).min() * 100.0

print("\n" + "=" * 100)
print(f"回測期間（長期均線暖身完成後）：{valid_start.date()} ~ {dates[-1].date()}")
print(f"Buy & Hold 對照：總報酬 {bh_return_pct:,.1f}%，最大回撤 {bh_dd:.1f}%")
print("=" * 100)
header = f"{'方案':35s}{'總報酬%':>12s}{'最大回撤%':>10s}{'交易次數':>8s}{'勝率%':>8s}{'平均持有(週)':>12s}{'快速虧損次數':>10s}{'持倉時間%':>10s}"
print(header)
for r in results:
    print(
        f"{r['name']:35s}{r['total_return_pct']:>12,.1f}{r['max_drawdown_pct']:>10.1f}"
        f"{r['num_trades']:>8d}{r['win_rate_pct']:>8.1f}{r['avg_bars_held']:>12.1f}"
        f"{r['quick_losers']:>10d}{r['time_in_market_pct']:>10.1f}"
    )

with open("research_reentry_results.json", "w", encoding="utf-8") as f:
    json.dump(
        [{k: v for k, v in r.items() if k != "trades"} for r in results]
        + [{"name": "buy_and_hold", "total_return_pct": bh_return_pct, "max_drawdown_pct": bh_dd}],
        f,
        ensure_ascii=False,
        indent=2,
        default=str,
    )
print("\n結果已存成 research_reentry_results.json")
