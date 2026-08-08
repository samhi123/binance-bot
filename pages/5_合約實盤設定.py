"""
合約(Futures)實盤設定（子頁面），2026-08-06新增

背景：使用者要求「現貨、合約都要能實盤下單」，且合約槓桿倍數要「跟回測工具一樣
可調」——不要像 bot_config.py 那樣改了要重啟排程程式才生效，而是像網頁表單一樣
隨時可以調整、下一次排程觸發就套用新值。這個頁面就是那個「表單」：讀寫
live_settings.json（透過 live_settings.py），run_bot_scheduled_futures.py 每次
排程觸發都會重新讀一次目前的槓桿設定。

這個頁面「不會」下單、也不會呼叫任何下單API，純粹是設定值的讀寫介面，跟機器人
本體（run_bot_scheduled_futures.py，獨立process）完全分開，改這裡的設定不會
立即產生任何交易行為，只有等機器人下一次排程觸發、真的判斷出BUY訊號時才會用到
這裡設定的槓桿倍數。
"""
import streamlit as st

import bot_config as cfg
import live_settings

st.set_page_config(page_title="合約實盤設定", layout="wide")

st.title("合約(Futures)實盤設定")

st.warning(
    "⚠️ 合約交易有槓桿，反向波動達門檻會爆倉（虧掉分配給那筆部位的保證金）。"
    "槓桿倍數越高，能承受的反向波動空間越小、爆倉風險越高。這個頁面只是調整"
    "設定值，不會立即下單；實際是否送出真實訂單，仍取決於 bot_config.py 的"
    "`LIVE_FUTURES_DRY_RUN`（True＝模擬，不會真的下單）跟 `.env` 的"
    "`BINANCE_FUTURES_TESTNET`（true＝合約Testnet沙盒，false＝正式環境真實資金）"
    "這兩個開關，這兩個開關本身不能在這個頁面調整（需要直接改設定檔＋重啟"
    "`run_bot_scheduled_futures.py`），刻意設計成這樣，避免在網頁上一鍵誤觸就從"
    "模擬切換成真實下單。"
)

st.divider()

# ---------- 目前環境狀態（唯讀顯示） ----------
st.subheader("目前環境狀態")
env_col1, env_col2, env_col3 = st.columns(3)

env_col1.metric(
    "下單模式",
    "🟡 模擬 (DRY_RUN)" if cfg.LIVE_FUTURES_DRY_RUN else "🔴 真實下單",
    help="對應 bot_config.py 的 LIVE_FUTURES_DRY_RUN，跟現貨的 DRY_RUN 是各自獨立"
    "的開關。要切換這個值，需要直接修改 bot_config.py 並重啟"
    "run_bot_scheduled_futures.py，這個頁面沒有提供切換按鈕。",
)

try:
    from config import get_futures_settings

    futures_settings = get_futures_settings()
    testnet_label = "🟡 Testnet（沙盒測試網）" if futures_settings.testnet else "🔴 正式環境（真實資金）"
    env_col2.metric("API環境", testnet_label)
    env_status_ok = True
except Exception as e:
    env_col2.metric("API環境", "⚪ 尚未設定")
    env_status_ok = False
    st.info(
        f"目前 `.env` 裡還沒有設定合約金鑰（`BINANCE_FUTURES_API_KEY` / "
        f"`BINANCE_FUTURES_API_SECRET`），這個頁面的槓桿設定仍然可以先調整"
        f"（存進 live_settings.json），但要實際啟動 `run_bot_scheduled_futures.py` "
        f"前，必須先在 `.env` 補上這組金鑰。錯誤訊息：{e}"
    )

env_col3.metric("保證金模式", f"逐倉 (ISOLATED)　固定")

st.caption(
    f"交易對：{cfg.FUTURES_SYMBOL}　計價貨幣：{cfg.FUTURES_QUOTE_ASSET}　"
    f"排程週期：{cfg.FUTURES_SCHEDULE_INTERVAL}　策略：{cfg.ACTIVE_STRATEGY}"
    "（跟現貨機器人共用同一套策略訊號判斷邏輯，只有下單的市場、槓桿、風控參數"
    "各自獨立）"
)

st.divider()

# ---------- 槓桿倍數（可即時調整） ----------
st.subheader("槓桿倍數")

current_leverage = live_settings.get_futures_leverage()
st.caption(f"目前設定值：**{current_leverage:.0f} 倍**（下面調整後，要按「儲存」才會套用）")

lev_col1, lev_col2 = st.columns([2, 3])
with lev_col1:
    new_leverage = st.number_input(
        "新的槓桿倍數",
        min_value=live_settings.MIN_FUTURES_LEVERAGE,
        max_value=live_settings.MAX_FUTURES_LEVERAGE,
        value=current_leverage,
        step=1.0,
        help=(
            f"範圍 {live_settings.MIN_FUTURES_LEVERAGE:.0f} ~ "
            f"{live_settings.MAX_FUTURES_LEVERAGE:.0f} 倍。儲存後，"
            "run_bot_scheduled_futures.py 會在下一次排程觸發時自動讀到新值，"
            "不需要重啟那支程式。"
        ),
    )
    if st.button("💾 儲存槓桿設定"):
        try:
            live_settings.set_futures_leverage(new_leverage)
            st.success(f"已儲存，新的槓桿倍數：{new_leverage:.0f} 倍")
            st.rerun()
        except ValueError as e:
            st.error(f"儲存失敗：{e}")

with lev_col2:
    st.info(
        "**這個設定什麼時候生效？**\n\n"
        "只影響機器人「下一次」判斷出BUY訊號、要開新倉的那一刻——不會影響"
        "「目前已經持有的部位」的槓桿（幣安規定槓桿只在建立新倉位前設定才會"
        "生效，對已有部位呼叫這個設定不會回頭改變它）。也就是說，如果現在已經"
        "持有合約部位，這裡調整槓桿不會立即改變那筆部位的風險，要等這筆平倉、"
        "下一次重新開倉才會套用新槓桿。"
    )

st.divider()

# ---------- 風控參數（唯讀顯示，來自bot_config.py） ----------
st.subheader("風控參數（machine 實際套用值，唯讀）")
risk_col1, risk_col2, risk_col3 = st.columns(3)
risk_col1.metric("單筆最大保證金比例", f"{cfg.RISK_FUTURES_MAX_POSITION_PCT:.0%}")
risk_col2.metric("單日虧損熔斷", f"-{cfg.RISK_FUTURES_DAILY_LOSS_LIMIT_PCT:.0%}")
risk_col3.metric("最低信心度門檻", f"{cfg.RISK_FUTURES_MIN_CONFIDENCE}")
st.caption(
    "這三個風控參數目前只能透過修改 bot_config.py 的 RISK_FUTURES_* 設定並重啟"
    "run_bot_scheduled_futures.py 來調整，這個頁面沒有提供線上修改（風控參數"
    "改動影響較大，刻意保留在設定檔、需要有意識地重啟程式才會生效，不像槓桿"
    "倍數那樣設計成隨時可調）。"
)

st.divider()
st.subheader("啟動方式")
st.code("python run_bot_scheduled_futures.py", language="bash")
st.caption(
    "這是一支獨立於現貨機器人（run_bot_scheduled.py）的程式，需要另外手動啟動、"
    "可以自行決定要不要同時開啟兩支。啟動前請確認上面「目前環境狀態」看起來符合"
    "預期（尤其是下單模式跟API環境），避免在還沒準備好的情況下不小心切到真實"
    "下單。"
)
