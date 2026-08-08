"""
示範腳本：驗證交易所介接層 + 資料層是否打通

執行前準備：
1. pip install -r requirements.txt
2. 複製 .env.example 為 .env，填入 Binance Testnet 的 API Key/Secret
   （Testnet 申請： https://testnet.binance.vision/ ）
3. python main.py

這支腳本會依序：
1. 測試連線 (ping)
2. 查詢帳戶餘額
3. 拉取歷史 K 線並印出最後幾筆
4. 訂閱即時成交價 WebSocket，跑 15 秒後自動停止
"""
import time

from exchange_adapter import BinanceAdapter
from data_layer import DataLayer

SYMBOL = "BTCUSDT"


def main():
    adapter = BinanceAdapter()

    print("=== 1. 測試連線 ===")
    ok = adapter.ping()
    print("連線正常" if ok else "連線失敗，請檢查 API 金鑰與網路")
    if not ok:
        return

    print("\n=== 2. 查詢帳戶餘額 ===")
    balances = adapter.get_balances()
    if balances:
        for b in balances:
            print(f"{b.asset}: 可用 {b.free}, 凍結 {b.locked}")
    else:
        print("目前沒有餘額（Testnet 帳戶可能需要先去水龍頭領取測試資金）")

    print(f"\n=== 3. 拉取 {SYMBOL} 最近 10 根 1 小時 K 線 ===")
    data_layer = DataLayer(adapter)
    df = data_layer.get_historical_df(SYMBOL, interval="1h", limit=10)
    print(df[["open", "high", "low", "close", "volume"]])

    print(f"\n=== 4. 訂閱 {SYMBOL} 即時成交價（15 秒） ===")

    def on_price(update):
        print(f"[即時價格] {update['symbol']}: {update['price']}")

    data_layer.start_price_stream(SYMBOL, on_price_update=on_price)
    time.sleep(15)
    data_layer.stop()

    print("\n完成，交易所介接層 + 資料層驗證通過。")


if __name__ == "__main__":
    main()
