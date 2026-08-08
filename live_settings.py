# -*- coding: utf-8 -*-
"""
可即時調整的實盤設定 (Live Settings)，2026-08-06新增。

背景：合約(Futures)機器人的槓桿倍數，使用者要求要「跟回測工具一樣可調」——不要
像 bot_config.py 那樣寫死在設定檔裡（改了要重啟排程程式才生效），而是希望像
「策略獲利試算」頁面的槓桿倍數輸入框一樣，隨時可以調整。但這裡的情境跟回測不同：
回測是同一個Streamlit頁面裡表單送出、立刻算給你看；這裡是「儀表板頁面」（一個
process）調整槓桿，「run_bot_scheduled_futures.py」（另一個獨立process，背景
持續跑）要能讀到最新值，兩個process之間沒有共用記憶體，一定要透過某種落地儲存
才能溝通。

設計選擇：用一個簡單的JSON檔案（live_settings.json）當作跨process的溝通媒介，
不是SQLite資料庫（trading.db那些table是「歷史紀錄」性質，一直往裡面塞資料；
這裡只有幾個「目前設定值」，用KV結構的JSON檔案更直覺、也不用碰資料庫schema）。
每次讀取都直接開檔案讀最新內容（不快取），確保即時性；每次寫入都是整個檔案
覆寫（讀-改-寫），檔案很小，效能不是問題。

安全機制：槓桿倍數設定範圍限制在 1~125（幣安BTCUSDT合約目前上限，同一個範圍
跟bot_config.py其他槓桿相關欄位的精神一致），超出範圍直接拋出ValueError擋下，
不會讓一個誤觸的極端值（例如打錯多打一個0變成1250倍）意外生效。
"""
import json
from pathlib import Path
from typing import Optional

SETTINGS_PATH = Path(__file__).parent / "live_settings.json"

DEFAULT_FUTURES_LEVERAGE = 3.0
MIN_FUTURES_LEVERAGE = 1.0
MAX_FUTURES_LEVERAGE = 125.0

_DEFAULTS = {
    "futures_leverage": DEFAULT_FUTURES_LEVERAGE,
}


def _read_all() -> dict:
    if not SETTINGS_PATH.exists():
        return dict(_DEFAULTS)
    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        merged = dict(_DEFAULTS)
        merged.update(data)
        return merged
    except (json.JSONDecodeError, OSError):
        # 檔案損壞或讀取失敗時，退回預設值，不要讓整個機器人因為一個設定檔
        # 壞掉就掛掉——這是「即時可調」功能本身，不該變成單點故障
        return dict(_DEFAULTS)


def _write_all(data: dict):
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_futures_leverage() -> float:
    """取得目前設定的合約槓桿倍數。run_bot_scheduled_futures.py 的每一次排程
    觸發（job()呼叫run_once()）都會呼叫這個函式重新讀一次，不是啟動時讀一次
    就快取住，這樣才能讓dashboard頁面調整後、下一次排程觸發就生效，不用重啟。
    """
    return float(_read_all().get("futures_leverage", DEFAULT_FUTURES_LEVERAGE))


def set_futures_leverage(value: float):
    """設定合約槓桿倍數，範圍限制1~125（超出拋出ValueError）。給合約設定頁面
    （pages/5_合約實盤設定.py）的「儲存」按鈕呼叫。"""
    value = float(value)
    if not (MIN_FUTURES_LEVERAGE <= value <= MAX_FUTURES_LEVERAGE):
        raise ValueError(
            f"合約槓桿倍數必須介於{MIN_FUTURES_LEVERAGE:.0f}到"
            f"{MAX_FUTURES_LEVERAGE:.0f}之間，收到{value}"
        )
    data = _read_all()
    data["futures_leverage"] = value
    _write_all(data)
