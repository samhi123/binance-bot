# -*- coding: utf-8 -*-
"""
驗證 live_signal_rules.py：機器人實際下單訊號的進場濾網／出場規則。

涵蓋：
1. 總開關關閉時，原樣回傳base_signal（identity）
2. 進場濾網：MA5/MA20濾網單獨擋下、長期均線濾網單獨擋下、都放行時原樣通過
3. 額外進場規則（紅轉黑+K>D）：觸發、被長期均線濾網擋下
4. 出場規則優先權：固定停損 > Squeeze亮綠轉黑綠 > 跌破MA5/MA20
5. 持倉中base_signal又是BUY時壓成HOLD；base_signal是SELL時原樣放行
6. get_open_position()：空資料庫/BUY後持倉/BUY+SELL後空手/多次交易取最後一筆
"""
import types

import numpy as np
import pandas as pd

import live_signal_rules as lsr
from strategy_engine import Signal


def make_df(closes, start="2024-01-01"):
    n = len(closes)
    dates = pd.date_range(start, periods=n, freq="1D", tz="UTC")
    close = pd.Series(closes, index=dates)
    return pd.DataFrame(
        {
            "open": close,
            "high": close + 0.5,
            "low": close - 0.5,
            "close": close,
            "volume": 100.0,
        },
        index=dates,
    )


def make_cfg(**overrides):
    """建立一份最小可用的假設定物件，預設值跟bot_config.py的LIVE_*一致，
    測試各情境時只覆寫需要的欄位。"""
    base = dict(
        ENABLE_LIVE_ENTRY_EXIT_RULES=True,
        LIVE_REQUIRE_CLOSE_ABOVE_MA5_MA20=False,
        LIVE_REQUIRE_CLOSE_ABOVE_LONG_MA=False,
        LIVE_LONG_MA_PERIOD=10,
        LIVE_ENTER_ON_MA5_RED_TO_MAROON_KD=False,
        LIVE_ENTER_SQUEEZE_RED_TO_MAROON_MAX_VAL=-10000.0,
        LIVE_EXIT_ON_FIXED_STOP_LOSS=False,
        LIVE_STOP_LOSS_PCT=60.0,
        LIVE_EXIT_ON_SQUEEZE_LIME_TO_GREEN=False,
        LIVE_SQUEEZE_LIME_TO_GREEN_MIN_VAL=15000.0,
        LIVE_EXIT_ON_CLOSE_BELOW_MA5_MA20=False,
        SQZ_BB_LENGTH=20,
        SQZ_BB_MULT=2.0,
        SQZ_KC_LENGTH=20,
        SQZ_KC_MULT=1.5,
        SQZ_USE_TRUE_RANGE=True,
        KD_N=9,
        KD_M1=3,
        KD_M2=3,
    )
    base.update(overrides)
    return types.SimpleNamespace(**base)


BUY_SIGNAL = Signal(signal_type="BUY", strategy_name="ma_cross", confidence=0.8, reason="測試BUY", indicators={})
HOLD_SIGNAL = Signal(signal_type="HOLD", strategy_name="ma_cross", confidence=0.0, reason="測試HOLD", indicators={})
SELL_SIGNAL = Signal(signal_type="SELL", strategy_name="ma_cross", confidence=0.8, reason="測試SELL", indicators={})


# ---------------------------------------------------------------
# 1. 總開關關閉
# ---------------------------------------------------------------
df_flat = make_df([100.0] * 30)
cfg_off = make_cfg(ENABLE_LIVE_ENTRY_EXIT_RULES=False)
result = lsr.determine_final_signal(df_flat, BUY_SIGNAL, False, None, cfg_off)
assert result is BUY_SIGNAL, "總開關關閉時應該原樣回傳base_signal"
print("[OK] 1. 總開關關閉時原樣回傳base_signal")

# ---------------------------------------------------------------
# 2a. 進場濾網：MA5/MA20濾網擋下（價格下跌，收盤價低於MA5/MA20）
# ---------------------------------------------------------------
closes_falling = list(np.linspace(120, 100, 30))
df_falling = make_df(closes_falling)
cfg_ma_filter = make_cfg(LIVE_REQUIRE_CLOSE_ABOVE_MA5_MA20=True)
result = lsr.determine_final_signal(df_falling, BUY_SIGNAL, False, None, cfg_ma_filter)
assert result.signal_type == "HOLD", f"應該被MA5/MA20濾網擋下，實際{result.signal_type}"
assert "MA5及MA20" in result.reason, f"理由應提到MA5及MA20，實際：{result.reason}"
print("[OK] 2a. 進場濾網（MA5/MA20）正確擋下下跌趨勢的BUY訊號")

# ---------------------------------------------------------------
# 2b. 進場濾網：長期均線濾網擋下
# ---------------------------------------------------------------
cfg_long_ma_filter = make_cfg(LIVE_REQUIRE_CLOSE_ABOVE_LONG_MA=True, LIVE_LONG_MA_PERIOD=10)
result = lsr.determine_final_signal(df_falling, BUY_SIGNAL, False, None, cfg_long_ma_filter)
assert result.signal_type == "HOLD", f"應該被長期均線濾網擋下，實際{result.signal_type}"
assert "長期均線" in result.reason, f"理由應提到長期均線，實際：{result.reason}"
print("[OK] 2b. 進場濾網（長期均線）正確擋下下跌趨勢的BUY訊號")

# ---------------------------------------------------------------
# 2c. 進場濾網都放行：上漲趨勢，全部條件通過，原樣通過(identity)
# ---------------------------------------------------------------
closes_rising = list(np.linspace(80, 120, 30))
df_rising = make_df(closes_rising)
cfg_both_filters = make_cfg(
    LIVE_REQUIRE_CLOSE_ABOVE_MA5_MA20=True,
    LIVE_REQUIRE_CLOSE_ABOVE_LONG_MA=True,
    LIVE_LONG_MA_PERIOD=10,
)
result = lsr.determine_final_signal(df_rising, BUY_SIGNAL, False, None, cfg_both_filters)
assert result is BUY_SIGNAL, f"上漲趨勢兩個濾網都應該放行，應該原樣回傳base_signal，實際{result}"
print("[OK] 2c. 進場濾網都放行時，上漲趨勢的BUY訊號原樣通過")

# ---------------------------------------------------------------
# 3a. 額外進場規則（紅轉黑+K>D）觸發（monkeypatch squeeze/kd）
# ---------------------------------------------------------------
_orig_sqz = lsr.compute_squeeze_momentum
_orig_kd = lsr.compute_kd


def _fake_sqz_red_to_maroon(df, **kwargs):
    n = len(df)
    bcolor = ["green"] * (n - 2) + ["red", "maroon"]
    val = [1000.0] * (n - 2) + [-5000.0, -15000.0]
    return pd.DataFrame({"bcolor": bcolor, "val": val}, index=df.index)


def _fake_kd_k_above_d(df, **kwargs):
    n = len(df)
    return pd.DataFrame({"k": [50.0] * (n - 1) + [70.0], "d": [50.0] * (n - 1) + [40.0]}, index=df.index)


lsr.compute_squeeze_momentum = _fake_sqz_red_to_maroon
lsr.compute_kd = _fake_kd_k_above_d
try:
    closes_slightly_up = list(np.linspace(95, 105, 30))  # 收盤價最後會高於MA5
    df_alt = make_df(closes_slightly_up)
    cfg_alt = make_cfg(LIVE_ENTER_ON_MA5_RED_TO_MAROON_KD=True)
    result = lsr.determine_final_signal(df_alt, HOLD_SIGNAL, False, None, cfg_alt)
    assert result.signal_type == "BUY", f"額外進場規則應該觸發BUY，實際{result.signal_type}（{result.reason}）"
    assert "亮紅轉黑" in result.reason
    assert result.strategy_name == HOLD_SIGNAL.strategy_name, "strategy_name應該沿用base_signal的（給績效統計用）"
    print("[OK] 3a. 額外進場規則（紅轉黑+K>D）正確觸發BUY，strategy_name沿用base_signal")

    # 3b. 同樣條件，但長期均線濾網擋下（這條規則只受長期均線濾網限制）
    cfg_alt_blocked = make_cfg(
        LIVE_ENTER_ON_MA5_RED_TO_MAROON_KD=True,
        LIVE_REQUIRE_CLOSE_ABOVE_LONG_MA=True,
        LIVE_LONG_MA_PERIOD=25,
    )
    # 用一段先跌後微漲的序列：長期均線(25期)會被前面的下跌段拉高，讓最後收盤價低於長期均線
    closes_alt_blocked = list(np.linspace(150, 95, 25)) + list(np.linspace(95, 105, 5))
    df_alt_blocked = make_df(closes_alt_blocked)
    result = lsr.determine_final_signal(df_alt_blocked, HOLD_SIGNAL, False, None, cfg_alt_blocked)
    assert result.signal_type == "HOLD", f"應該被長期均線濾網擋下，實際{result.signal_type}"
    assert "長期均線" in result.reason
    print("[OK] 3b. 額外進場規則被長期均線濾網正確擋下")
finally:
    lsr.compute_squeeze_momentum = _orig_sqz
    lsr.compute_kd = _orig_kd

# ---------------------------------------------------------------
# 4a. 出場規則：固定停損觸發（優先權最高）
# ---------------------------------------------------------------
cfg_stoploss = make_cfg(LIVE_EXIT_ON_FIXED_STOP_LOSS=True, LIVE_STOP_LOSS_PCT=60.0)
df_crash = make_df([100.0] * 25 + [35.0] * 5)  # 從100跌到35，跌幅65% >= 60%門檻
result = lsr.determine_final_signal(df_crash, HOLD_SIGNAL, True, 100.0, cfg_stoploss)
assert result.signal_type == "SELL", f"應該觸發固定停損，實際{result.signal_type}"
assert "固定停損" in result.reason
assert result.strategy_name == HOLD_SIGNAL.strategy_name
print("[OK] 4a. 固定停損正確觸發SELL，strategy_name沿用base_signal")

# 停損不觸發的情況（跌幅不夠）
df_small_drop = make_df([100.0] * 25 + [90.0] * 5)  # 跌10%，不到60%門檻
result = lsr.determine_final_signal(df_small_drop, HOLD_SIGNAL, True, 100.0, cfg_stoploss)
assert result.signal_type == "HOLD", f"跌幅不到門檻不應該觸發停損，實際{result.signal_type}"
print("[OK] 4a-2. 跌幅不到門檻時固定停損不觸發")

# ---------------------------------------------------------------
# 4b. 出場規則：Squeeze亮綠轉黑綠觸發（停損不觸發時才會檢查到這條）
# ---------------------------------------------------------------
def _fake_sqz_lime_to_green(df, **kwargs):
    n = len(df)
    bcolor = ["lime"] * (n - 1) + ["green"]
    val = [10000.0] * (n - 1) + [20000.0]
    return pd.DataFrame({"bcolor": bcolor, "val": val}, index=df.index)


lsr.compute_squeeze_momentum = _fake_sqz_lime_to_green
try:
    cfg_sqz_exit = make_cfg(
        LIVE_EXIT_ON_FIXED_STOP_LOSS=True, LIVE_STOP_LOSS_PCT=60.0,
        LIVE_EXIT_ON_SQUEEZE_LIME_TO_GREEN=True, LIVE_SQUEEZE_LIME_TO_GREEN_MIN_VAL=15000.0,
    )
    df_small_gain = make_df(list(np.linspace(100, 105, 30)))  # 小幅獲利，停損不會觸發
    result = lsr.determine_final_signal(df_small_gain, HOLD_SIGNAL, True, 100.0, cfg_sqz_exit)
    assert result.signal_type == "SELL", f"應該觸發Squeeze逃頂，實際{result.signal_type}（{result.reason}）"
    assert "Squeeze" in result.reason and "亮綠" in result.reason
    print("[OK] 4b. Squeeze亮綠轉黑綠正確觸發SELL（優先權低於固定停損但停損沒觸發時仍會檢查）")
finally:
    lsr.compute_squeeze_momentum = _orig_sqz

# ---------------------------------------------------------------
# 4c. 出場規則：跌破MA5/MA20觸發（前兩個規則都關閉時）
# ---------------------------------------------------------------
cfg_ma_break_exit = make_cfg(LIVE_EXIT_ON_CLOSE_BELOW_MA5_MA20=True)
df_break = make_df(list(np.linspace(100, 120, 25)) + list(np.linspace(120, 90, 5)))
result = lsr.determine_final_signal(df_break, HOLD_SIGNAL, True, 100.0, cfg_ma_break_exit)
assert result.signal_type == "SELL", f"應該觸發跌破均線出場，實際{result.signal_type}"
assert "跌破MA5及MA20" in result.reason
print("[OK] 4c. 跌破MA5/MA20正確觸發SELL出場")

# ---------------------------------------------------------------
# 5a. 持倉中base_signal又是BUY，應該被壓成HOLD
# ---------------------------------------------------------------
cfg_no_exit_rules = make_cfg()  # 全部出場規則關閉
df_stable = make_df([100.0] * 30)
result = lsr.determine_final_signal(df_stable, BUY_SIGNAL, True, 100.0, cfg_no_exit_rules)
assert result.signal_type == "HOLD", f"持倉中重複BUY應該被壓成HOLD，實際{result.signal_type}"
assert "已持有部位" in result.reason
print("[OK] 5a. 持倉中重複BUY訊號正確被壓成HOLD")

# ---------------------------------------------------------------
# 5b. 持倉中base_signal是SELL（策略本身出場），沒有規則觸發時原樣放行
# ---------------------------------------------------------------
result = lsr.determine_final_signal(df_stable, SELL_SIGNAL, True, 100.0, cfg_no_exit_rules)
assert result is SELL_SIGNAL, "策略本身SELL訊號、沒有規則觸發時應該原樣放行"
print("[OK] 5b. 持倉中策略本身SELL訊號正確原樣放行")

# ---------------------------------------------------------------
# 6. get_open_position()
# ---------------------------------------------------------------
import tempfile
from pathlib import Path
from trade_log_db import TradeLogDB, TradeRecord, now_iso

with tempfile.TemporaryDirectory() as tmpdir:
    db_path = Path(tmpdir) / "test_trading.db"
    db = TradeLogDB(db_path=db_path)

    in_pos, price = lsr.get_open_position(db, "BTCUSDT")
    assert in_pos is False and price is None, "空資料庫應該回傳空手"
    print("[OK] 6a. 空資料庫時get_open_position()回傳空手")

    db.insert_trade(TradeRecord(
        trade_id="t1", timestamp=now_iso(), symbol="BTCUSDT", side="BUY",
        price=50000.0, entry_or_exit="OPEN",
    ))
    in_pos, price = lsr.get_open_position(db, "BTCUSDT")
    assert in_pos is True and price == 50000.0, f"BUY後應該持倉，價格50000，實際{in_pos},{price}"
    print("[OK] 6b. BUY後get_open_position()正確回傳持倉中+進場價")

    db.insert_trade(TradeRecord(
        trade_id="t2", timestamp=now_iso(), symbol="BTCUSDT", side="SELL",
        price=51000.0, entry_or_exit="CLOSE",
    ))
    in_pos, price = lsr.get_open_position(db, "BTCUSDT")
    assert in_pos is False and price is None, "SELL後應該空手"
    print("[OK] 6c. SELL後get_open_position()正確回傳空手")

    db.insert_trade(TradeRecord(
        trade_id="t3", timestamp=now_iso(), symbol="BTCUSDT", side="BUY",
        price=52000.0, entry_or_exit="OPEN",
    ))
    in_pos, price = lsr.get_open_position(db, "BTCUSDT")
    assert in_pos is True and price == 52000.0, "第二次BUY後應該用最新那筆的價格"
    print("[OK] 6d. 多次交易後get_open_position()正確取最後一筆判斷")

print("\n全部驗證通過")
