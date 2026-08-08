"""
機器人「實際下單訊號」的額外進場濾網／出場規則 (Live Signal Rules)

背景：這些規則原本只存在「策略獲利試算」（pages/2_策略獲利試算.py）那個回測工具裡，
機器人實際下單（run_bot.py / run_bot_scheduled.py，透過 trading_engine.py）完全
不會套用，只單純看 strategy_engine.get_active_strategy() 算出來的原始
BUY/SELL/HOLD。這個模組把使用者在回測頁面確認過、且已經是畫面預設全部開啟的那組
濾網／出場規則（見 bot_config.py 的 LIVE_* 設定），接進機器人的訊號判斷流程。

跟 backtest_engine.py 的關鍵差異：
1. 回測是「逐根K棒重播、向量化計算」，這裡是「只看最新一根K棒，單次判斷」，
   語意上刻意對齊回測的規則優先權跟獨立路徑設計，但實作是分開寫的兩份程式碼
   （回測那份深埋在 run_backtest() 的迴圈裡，沒有抽成可重用的函式），
   所以兩邊未來各自調整時要留意語意是否還一致。
2. 機器人是現貨、沒有槓桿，LIVE_STOP_LOSS_PCT 是「價格本身跌幅」，不像回測的
   stop_loss_pct 是「槓桿放大後的本金虧損」。
3. 回測用一個記憶體中的 position dict 追蹤持倉；機器人的持倉狀態改用
   get_open_position() 查 trade_log_db（見下方函式說明其必要性）。

安全性：這個模組只負責「決定最終訊號是什麼」，不會呼叫任何下單API，該不該真的
送出訂單仍然要通過 risk_manager.check_signal() 那一關，跟這個模組完全獨立。
"""
from typing import Optional

import pandas as pd

from strategy_engine import Signal, compute_kd, compute_squeeze_momentum
from trade_log_db import TradeLogDB


def get_open_position(
    db: TradeLogDB, symbol: str, market_type: str = "SPOT"
) -> tuple[bool, Optional[float]]:
    """查 trade_log 判斷目前是否持有部位、進場價是多少。

    market_type：2026-08-06新增，'SPOT'／'FUTURES'，預設'SPOT'維持舊呼叫方式
    不用改的相容性。現貨機器人跟合約機器人（見trading_engine.TradingEngine的
    market_type參數）即使交易同一個symbol字串（例如都叫"BTCUSDT"），也必須
    只查自己那個市場的紀錄，不然現貨的一筆BUY會被合約那邊誤判成「已經持倉」，
    反之亦然。

    為什麼不用 risk_manager._current_position（它本來就有在追蹤部位）：
    trading_engine.run_once() 只有在「非 dry_run」（真的呼叫下單API）那個分支
    才會呼叫 risk_manager.update_position()，dry_run 分支完全沒呼叫。而目前
    bot_config.DRY_RUN 就是 True（機器人還在 Testnet 觀察階段），代表
    risk_manager 記憶體裡的部位狀態在目前的實際運作模式下永遠停在「空手」，
    完全不可靠。trade_log 資料庫則不管 dry_run 與否都會確實寫入每一筆
    （見 trading_engine.py 的 self.db.insert_trade(...) 沒有被包在 dry_run
    的條件判斷裡），而且是落地在 SQLite、跨程式重啟也不會遺失，所以改用
    「查這個交易對最後一筆 trade_log 紀錄」來判斷持倉狀態：最後一筆是 BUY
    就代表目前持有部位（進場價＝那筆的成交價），是 SELL 就代表空手。

    這是這次新增出場規則能不能正常運作的關鍵基礎——沒有這個，機器人在 dry_run
    模式下永遠不知道自己「已經買了」，出場規則無從檢查起。
    """
    trades = db.get_trades(symbol=symbol, market_type=market_type)
    if not trades:
        return False, None
    last = trades[-1]  # get_trades() 已經是依 timestamp ASC 排序
    if last["side"] == "BUY":
        price = last.get("price")
        return True, (float(price) if price is not None else None)
    return False, None


def _check_red_to_maroon_kd_entry(
    df: pd.DataFrame,
    curr_close: float,
    curr_ma5: float,
    cfg,
    base_signal: Signal,
) -> Optional[Signal]:
    """額外進場規則：收盤價高於MA5＋Squeeze亮紅轉黑＋K>D，四個條件同時成立才觸發。
    跟 pages/2 的 enter_on_close_above_ma5_and_red_to_maroon_and_k_above_d 同一套邏輯。
    沒觸發回傳 None（呼叫端會維持原本的 base_signal，通常是 HOLD）。

    strategy_name 沿用 base_signal.strategy_name（也就是 ACTIVE_STRATEGY 本身的
    名字，例如"ma_cross"），不是另外取一個新名字，這樣 trade_log_db.strategy_summary()
    跟 run_bot.py 用 strategy_name 篩選 signal_log 時，這筆交易才會被正確歸類、
    不會因為訊號來源改了就從績效統計裡消失。
    """
    min_bars_sqz = max(cfg.SQZ_BB_LENGTH, cfg.SQZ_KC_LENGTH) + 5
    min_bars_kd = cfg.KD_N + 2
    if len(df) < max(min_bars_sqz, min_bars_kd):
        return None
    if pd.isna(curr_ma5) or curr_close <= curr_ma5:
        return None

    sqz = compute_squeeze_momentum(
        df,
        bb_length=cfg.SQZ_BB_LENGTH,
        bb_mult=cfg.SQZ_BB_MULT,
        kc_length=cfg.SQZ_KC_LENGTH,
        kc_mult=cfg.SQZ_KC_MULT,
        use_true_range=cfg.SQZ_USE_TRUE_RANGE,
    )
    prev_bcolor = str(sqz["bcolor"].iloc[-2])
    curr_bcolor = str(sqz["bcolor"].iloc[-1])
    curr_val = float(sqz["val"].iloc[-1])
    if not (prev_bcolor == "red" and curr_bcolor == "maroon"):
        return None
    if curr_val > cfg.LIVE_ENTER_SQUEEZE_RED_TO_MAROON_MAX_VAL:
        return None

    kd = compute_kd(df, n=cfg.KD_N, m1=cfg.KD_M1, m2=cfg.KD_M2)
    curr_k = float(kd["k"].iloc[-1])
    curr_d = float(kd["d"].iloc[-1])
    if not (curr_k > curr_d):
        return None

    return Signal(
        signal_type="BUY",
        strategy_name=base_signal.strategy_name,
        confidence=0.7,
        reason=(
            f"收盤價高於MA5＋Squeeze亮紅轉黑＋K>D進場 "
            f"val={curr_val:.2f} K={curr_k:.1f} D={curr_d:.1f}"
        ),
        indicators={"val": round(curr_val, 4), "k": round(curr_k, 2), "d": round(curr_d, 2)},
    )


def _apply_entry_rules(
    df: pd.DataFrame,
    base_signal: Signal,
    curr_close: float,
    curr_ma5: float,
    curr_ma20: float,
    curr_long_ma: float,
    cfg,
) -> Signal:
    """空手時的訊號判斷：策略本身訊號 + 額外進場規則（獨立路徑），
    再套用進場濾網（只影響策略本身訊號路徑；額外進場規則只受長期均線濾網限制）。
    """
    candidate = base_signal
    candidate_is_alternate_rule = False

    if candidate.signal_type != "BUY" and cfg.LIVE_ENTER_ON_MA5_RED_TO_MAROON_KD:
        alt = _check_red_to_maroon_kd_entry(df, curr_close, curr_ma5, cfg, base_signal)
        if alt is not None:
            candidate = alt
            candidate_is_alternate_rule = True

    if candidate.signal_type != "BUY":
        return candidate  # 維持 HOLD（或策略本身極少見的空手SELL，風控層會自己擋掉）

    if candidate_is_alternate_rule:
        # 這條規則只受「進場時收盤價必須高於長期均線」限制，不受MA5/MA20濾網限制，
        # 這是使用者在pages/2特別要求的耦合，跟其他一般進場濾網不一樣
        if cfg.LIVE_REQUIRE_CLOSE_ABOVE_LONG_MA:
            if pd.isna(curr_long_ma) or curr_close <= curr_long_ma:
                return Signal(
                    signal_type="HOLD",
                    strategy_name=candidate.strategy_name,
                    confidence=0.0,
                    reason="訊號被濾網擋下（收盤價未高於長期均線）",
                    indicators=candidate.indicators,
                )
        return candidate

    # 策略本身訊號路徑：MA5/MA20濾網跟長期均線濾網都要通過（兩個都開啟時要同時滿足）
    if cfg.LIVE_REQUIRE_CLOSE_ABOVE_MA5_MA20:
        if (
            pd.isna(curr_ma5)
            or pd.isna(curr_ma20)
            or not (curr_close > curr_ma5 and curr_close > curr_ma20)
        ):
            return Signal(
                signal_type="HOLD",
                strategy_name=candidate.strategy_name,
                confidence=0.0,
                reason="訊號被濾網擋下（收盤價未同時高於MA5及MA20）",
                indicators=candidate.indicators,
            )
    if cfg.LIVE_REQUIRE_CLOSE_ABOVE_LONG_MA:
        if pd.isna(curr_long_ma) or curr_close <= curr_long_ma:
            return Signal(
                signal_type="HOLD",
                strategy_name=candidate.strategy_name,
                confidence=0.0,
                reason="訊號被濾網擋下（收盤價未高於長期均線）",
                indicators=candidate.indicators,
            )
    return candidate


def _apply_exit_rules(
    df: pd.DataFrame,
    base_signal: Signal,
    entry_price: Optional[float],
    curr_close: float,
    curr_ma5: float,
    curr_ma20: float,
    cfg,
) -> Signal:
    """持倉中的訊號判斷：依優先權檢查出場規則（固定停損 > Squeeze逃頂 >
    跌破MA5/MA20），任何一個觸發直接SELL全部平倉；都沒觸發才看策略本身訊號
    （若策略本身又發出BUY，代表已經持有部位卻又要重複進場，這裡壓成HOLD，
    避免dry_run模式下風控層的持倉追蹤失準導致重複下單，見get_open_position()
    的說明）。

    這裡回傳的SELL訊號一律沿用 base_signal.strategy_name，不是另外取一個新
    名字（例如"live_exit_rule"）：這筆平倉本質上還是屬於目前這個 ACTIVE_STRATEGY
    的交易生命週期，只是被這組風控規則提早強制出場，strategy_name 保持一致才能讓
    trade_log_db.strategy_summary() 正確統計這個策略的完整績效（含被提早停損的
    交易），不會因為訊號來源換了就被漏算或歸到別的分類。
    """
    if cfg.LIVE_EXIT_ON_FIXED_STOP_LOSS and entry_price:
        drop_pct = (entry_price - curr_close) / entry_price * 100.0
        if drop_pct >= cfg.LIVE_STOP_LOSS_PCT:
            return Signal(
                signal_type="SELL",
                strategy_name=base_signal.strategy_name,
                confidence=1.0,
                reason=(
                    f"固定停損提早出場（跌幅{drop_pct:.2f}%，"
                    f"門檻{cfg.LIVE_STOP_LOSS_PCT}%）"
                ),
                indicators={
                    "entry_price": round(entry_price, 4),
                    "curr_close": round(curr_close, 4),
                    "drop_pct": round(drop_pct, 2),
                },
            )

    if cfg.LIVE_EXIT_ON_SQUEEZE_LIME_TO_GREEN:
        min_bars = max(cfg.SQZ_BB_LENGTH, cfg.SQZ_KC_LENGTH) + 5
        if len(df) >= min_bars:
            sqz = compute_squeeze_momentum(
                df,
                bb_length=cfg.SQZ_BB_LENGTH,
                bb_mult=cfg.SQZ_BB_MULT,
                kc_length=cfg.SQZ_KC_LENGTH,
                kc_mult=cfg.SQZ_KC_MULT,
                use_true_range=cfg.SQZ_USE_TRUE_RANGE,
            )
            prev_bcolor = str(sqz["bcolor"].iloc[-2])
            curr_bcolor = str(sqz["bcolor"].iloc[-1])
            curr_val = float(sqz["val"].iloc[-1])
            if (
                prev_bcolor == "lime"
                and curr_bcolor == "green"
                and curr_val >= cfg.LIVE_SQUEEZE_LIME_TO_GREEN_MIN_VAL
            ):
                return Signal(
                    signal_type="SELL",
                    strategy_name=base_signal.strategy_name,
                    confidence=1.0,
                    reason=f"Squeeze Momentum亮綠翻黑提早出場 val={curr_val:.2f}",
                    indicators={"val": round(curr_val, 4)},
                )

    if cfg.LIVE_EXIT_ON_CLOSE_BELOW_MA5_MA20:
        if pd.notna(curr_ma5) and pd.notna(curr_ma20):
            if curr_close < curr_ma5 and curr_close < curr_ma20:
                return Signal(
                    signal_type="SELL",
                    strategy_name=base_signal.strategy_name,
                    confidence=1.0,
                    reason="收盤價跌破MA5及MA20提早出場",
                    indicators={
                        "curr_close": round(curr_close, 4),
                        "ma5": round(float(curr_ma5), 4),
                        "ma20": round(float(curr_ma20), 4),
                    },
                )

    if base_signal.signal_type == "BUY":
        return Signal(
            signal_type="HOLD",
            strategy_name=base_signal.strategy_name,
            confidence=0.0,
            reason="已持有部位，略過重複進場訊號",
            indicators=base_signal.indicators,
        )
    return base_signal


def determine_final_signal(
    df: pd.DataFrame,
    base_signal: Signal,
    in_position: bool,
    entry_price: Optional[float],
    cfg,
) -> Signal:
    """整合入口：套用 bot_config.py 的 LIVE_* 進場濾網／出場規則，
    回傳最終要送進 risk_manager.check_signal() 的訊號。

    cfg.ENABLE_LIVE_ENTRY_EXIT_RULES 是總開關，關閉時原樣回傳 base_signal，
    完全恢復成只用策略本身訊號的舊行為。
    """
    if not getattr(cfg, "ENABLE_LIVE_ENTRY_EXIT_RULES", False):
        return base_signal

    close = df["close"]
    curr_close = float(close.iloc[-1])
    ma5 = close.rolling(5).mean()
    ma20 = close.rolling(20).mean()
    curr_ma5 = ma5.iloc[-1]
    curr_ma20 = ma20.iloc[-1]

    long_ma_period = getattr(cfg, "LIVE_LONG_MA_PERIOD", 50)
    long_ma = close.rolling(long_ma_period).mean()
    curr_long_ma = long_ma.iloc[-1]

    if in_position:
        return _apply_exit_rules(df, base_signal, entry_price, curr_close, curr_ma5, curr_ma20, cfg)
    return _apply_entry_rules(df, base_signal, curr_close, curr_ma5, curr_ma20, curr_long_ma, cfg)
