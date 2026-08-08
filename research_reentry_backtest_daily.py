# -*- coding: utf-8 -*-
"""
補充測試：日線＋較敏感停損（模擬「策略獲利試算」頁面日線+槓桿的情境，也就是
使用者截圖那個「停損後錯過整段漲幅」實際發生的環境），驗證窄化版補進場規則
（B2：僅固定停損後才歸隊 / B3：再加上長期均線需呈上升趨勢）在停損確實會被
觸發的環境下，是否真的能接住原本會被漏掉的行情、且不會讓整體績效變差。

跟research_reentry_backtest.py（週線、STOP_LOSS_PCT=60即時現貨版本）差異：
只有資料週期（日線）跟STOP_LOSS_PCT（改成10%，對應約6倍槓桿時60%本金虧損）
不同，其餘策略/濾網/出場規則邏輯完全一致。
"""
import json

import numpy as np
import pandas as pd

from strategy_engine import compute_kd, compute_squeeze_momentum

daily = pd.read_csv("btc_daily_2017_2026.csv", index_col=0, parse_dates=True)

SQZ_KWARGS = dict(bb_length=20, bb_mult=2.0, kc_length=20, kc_mult=1.5, use_true_range=True)
KD_KWARGS = dict(n=9, m1=3, m2=3)
LONG_MA_PERIOD = 50
STOP_LOSS_PCT = 10.0  # 模擬約6倍槓桿、60%本金停損換算成的現貨價格跌幅
SQUEEZE_LIME_TO_GREEN_MIN_VAL = 15000.0
SQUEEZE_RED_TO_MAROON_MAX_VAL = -10000.0
ATR_PERIOD = 14

close = daily["close"]
high = daily["high"]
low = daily["low"]

ma5 = close.rolling(5).mean()
ma20 = close.rolling(20).mean()
ma50 = close.rolling(LONG_MA_PERIOD).mean()

sqz = compute_squeeze_momentum(daily, **SQZ_KWARGS)
kd = compute_kd(daily, **KD_KWARGS)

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

LONG_MA_TREND_LOOKBACK = 10  # 日線用10根（約對應週線5根的時間跨度*2，粗略換算）
LONG_MA_TREND_MIN_RISE_PCT = 1.5
long_ma_rising = ma50 > ma50.shift(LONG_MA_TREND_LOOKBACK) * (1 + LONG_MA_TREND_MIN_RISE_PCT / 100.0)

n = len(daily)
dates = daily.index


def run_variant(name, extra_entry_check, long_ma_mode="loose"):
    in_position = False
    entry_price = None
    entry_i = None
    state = {"last_exit_price": None, "highest_since_flat": None, "last_exit_reason": None}
    trades = []
    equity = [1.0]
    position_flags = []

    for i in range(n):
        c = close.iloc[i]
        if pd.isna(ma20.iloc[i]) or pd.isna(ma50.iloc[i]):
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

            bar_ret = c / close.iloc[i - 1] - 1.0 if i > 0 else 0.0
            equity.append(equity[-1] * (1 + bar_ret))

            if exit_reason is not None:
                trades.append(
                    dict(
                        entry_date=dates[entry_i], exit_date=dates[i],
                        entry_price=entry_price, exit_price=c,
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
                equity.append(equity[-1])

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
                if c > ma5.iloc[i] and c > ma20.iloc[i] and long_ma_ok_base:
                    do_entry = True
            if not do_entry and alt_buy:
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

    if in_position:
        trades.append(
            dict(
                entry_date=dates[entry_i], exit_date=dates[-1],
                entry_price=entry_price, exit_price=close.iloc[-1],
                bars_held=n - 1 - entry_i,
                ret_pct=(close.iloc[-1] / entry_price - 1.0) * 100.0,
                reason="資料結束強制平倉（未實際觸發出場規則，仍在持倉）",
            )
        )

    equity = np.array(equity[:n])
    running_max = np.maximum.accumulate(equity)
    drawdown = (equity - running_max) / running_max
    max_dd = drawdown.min() * 100.0

    total_return_pct = (equity[-1] / equity[0] - 1.0) * 100.0
    closed_trades = [t for t in trades if "未實際觸發" not in t["reason"]]
    wins = [t for t in closed_trades if t["ret_pct"] > 0]
    win_rate = (len(wins) / len(closed_trades) * 100.0) if closed_trades else 0.0
    quick_losers = [t for t in closed_trades if t["bars_held"] <= 5 and t["ret_pct"] < 0]
    stoploss_exits = [t for t in closed_trades if t["reason"] == "固定停損"]
    time_in_market_pct = sum(position_flags) / len(position_flags) * 100.0

    return dict(
        name=name, total_return_pct=total_return_pct, max_drawdown_pct=max_dd,
        num_trades=len(trades), win_rate_pct=win_rate,
        avg_bars_held=np.mean([t["bars_held"] for t in trades]) if trades else 0.0,
        quick_losers=len(quick_losers), stoploss_exits=len(stoploss_exits),
        time_in_market_pct=time_in_market_pct, trades=trades,
    )


def no_extra(i, state):
    return False


def return_to_exit_check(i, state):
    if state["last_exit_price"] is None:
        return False
    return close.iloc[i] > state["last_exit_price"]


def narrow_return_to_exit_after_stoploss_check(i, state):
    if state["last_exit_price"] is None:
        return False
    if state.get("last_exit_reason") != "固定停損":
        return False
    return close.iloc[i] > state["last_exit_price"]


def narrow_return_to_exit_stoploss_and_rising_ma_check(i, state):
    if not narrow_return_to_exit_after_stoploss_check(i, state):
        return False
    if pd.isna(long_ma_rising.iloc[i]):
        return False
    return bool(long_ma_rising.iloc[i])


variants = [
    ("baseline（現況）", no_extra, "loose"),
    ("B_歸隊補進場（全出場原因都適用）", return_to_exit_check, "loose"),
    ("B2_窄化：僅固定停損後才歸隊", narrow_return_to_exit_after_stoploss_check, "loose"),
    ("B3_窄化+長期均線需上升趨勢", narrow_return_to_exit_stoploss_and_rising_ma_check, "loose"),
    ("D_加嚴長期均線濾網(僅策略進場路徑)", no_extra, "strict_base_only"),
    ("D_加嚴長期均線濾網(策略+額外規則都要)", no_extra, "strict_all"),
]

results = []
for name, check, mode in variants:
    r = run_variant(name, check, long_ma_mode=mode)
    results.append(r)

valid_start = ma50.first_valid_index()
bh_close = close.loc[valid_start:]
bh_return_pct = (bh_close.iloc[-1] / bh_close.iloc[0] - 1.0) * 100.0
bh_equity = bh_close / bh_close.iloc[0]
bh_dd = ((bh_equity - bh_equity.cummax()) / bh_equity.cummax()).min() * 100.0

print(f"日線資料：{n}根，{dates[0].date()} ~ {dates[-1].date()}，STOP_LOSS_PCT={STOP_LOSS_PCT}%")
print(f"回測期間（暖身完成後）：{valid_start.date()} ~ {dates[-1].date()}")
print(f"Buy & Hold 對照：總報酬 {bh_return_pct:,.1f}%，最大回撤 {bh_dd:.1f}%")
print("=" * 110)
header = f"{'方案':35s}{'總報酬%':>12s}{'最大回撤%':>10s}{'交易次數':>8s}{'停損次數':>8s}{'勝率%':>8s}{'快速虧損':>8s}{'持倉時間%':>10s}"
print(header)
for r in results:
    print(
        f"{r['name']:35s}{r['total_return_pct']:>12,.1f}{r['max_drawdown_pct']:>10.1f}"
        f"{r['num_trades']:>8d}{r['stoploss_exits']:>8d}{r['win_rate_pct']:>8.1f}"
        f"{r['quick_losers']:>8d}{r['time_in_market_pct']:>10.1f}"
    )

# 印出baseline跟B3裡，緊接在「固定停損」出場之後的幾筆交易，看B3有沒有接回行情
print("\n--- baseline：固定停損出場後，下一筆交易的間隔 ---")
base_trades = results[0]["trades"]
for idx, t in enumerate(base_trades):
    if t["reason"] == "固定停損":
        nxt = base_trades[idx + 1] if idx + 1 < len(base_trades) else None
        if nxt is not None:
            gap = (nxt["entry_date"] - t["exit_date"]).days
            entry_p = nxt["entry_price"]
            print(f"停損出場 {t['exit_date'].date()} @ {t['exit_price']:.0f} -> "
                  f"下一筆進場 {nxt['entry_date'].date()} @ {entry_p:.0f} (間隔約{gap}天)")
        else:
            print(f"停損出場 {t['exit_date'].date()} @ {t['exit_price']:.0f} -> 之後沒有再進場")

print("\n--- B3：固定停損出場後，下一筆交易的間隔 ---")
b3_trades = results[3]["trades"]
for idx, t in enumerate(b3_trades):
    if t["reason"] == "固定停損":
        nxt = b3_trades[idx + 1] if idx + 1 < len(b3_trades) else None
        if nxt:
            gap = (nxt["entry_date"] - t["exit_date"]).days
            print(f"停損出場 {t['exit_date'].date()} @ {t['exit_price']:.0f} -> "
                  f"下一筆進場 {nxt['entry_date'].date()} @ {nxt['entry_price']:.0f} (間隔約{gap}天)")
        else:
            print(f"停損出場 {t['exit_date'].date()} @ {t['exit_price']:.0f} -> 之後沒有再進場")
