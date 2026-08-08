"""
設定管理模組
從 .env 讀取 API 金鑰與環境設定，不允許把金鑰寫死在程式碼裡。

2026-08-06新增：合約(Futures)專屬的一組金鑰設定，跟現貨完全分開讀取／驗證。
這不是隨便分的——幣安的現貨Testnet（testnet.binance.vision）跟合約Testnet
（testnet.binancefuture.com）是兩個完全獨立的沙盒平台，各自要單獨申請帳號、
金鑰互不通用；正式環境雖然可能同一組API金鑰只要有開權限就能同時操作現貨/合約
兩個錢包，但為了讓「現貨機器人」「合約機器人」兩個排程程式（見
run_bot_scheduled.py / run_bot_scheduled_futures.py）真的能各自獨立運作、
互不依賴對方的金鑰是否已設定，這裡刻意提供兩組完全分開的 Settings，各自
延遲載入、各自的 ValueError 訊息，只有真的要啟動對應的機器人才會要求對應的
那組金鑰存在。
"""
import os
from dataclasses import dataclass
from dotenv import load_dotenv

load_dotenv()


@dataclass
class Settings:
    api_key: str
    api_secret: str
    testnet: bool

    @classmethod
    def from_env(cls) -> "Settings":
        api_key = os.getenv("BINANCE_API_KEY", "")
        api_secret = os.getenv("BINANCE_API_SECRET", "")
        testnet = os.getenv("BINANCE_TESTNET", "true").lower() == "true"

        if not api_key or not api_secret:
            raise ValueError(
                "找不到 BINANCE_API_KEY / BINANCE_API_SECRET，"
                "請複製 .env.example 為 .env 並填入你的 Testnet 金鑰。"
            )

        return cls(api_key=api_key, api_secret=api_secret, testnet=testnet)


@dataclass
class FuturesSettings:
    api_key: str
    api_secret: str
    testnet: bool

    @classmethod
    def from_env(cls) -> "FuturesSettings":
        api_key = os.getenv("BINANCE_FUTURES_API_KEY", "")
        api_secret = os.getenv("BINANCE_FUTURES_API_SECRET", "")
        testnet = os.getenv("BINANCE_FUTURES_TESTNET", "true").lower() == "true"

        if not api_key or not api_secret:
            raise ValueError(
                "找不到 BINANCE_FUTURES_API_KEY / BINANCE_FUTURES_API_SECRET，"
                "請到 .env 填入你的合約（Futures）金鑰——注意這跟現貨的"
                "BINANCE_API_KEY 是兩組不同的金鑰，幣安合約Testnet"
                "（testnet.binancefuture.com）也是跟現貨Testnet"
                "（testnet.binance.vision）完全獨立的平台，需要另外申請。"
                "請參考 .env.example 裡的說明。"
            )

        return cls(api_key=api_key, api_secret=api_secret, testnet=testnet)


_settings: "Settings | None" = None
_futures_settings: "FuturesSettings | None" = None


def get_settings() -> Settings:
    """延遲載入現貨設定，避免模組被匯入時就強制要求 .env 存在。"""
    global _settings
    if _settings is None:
        _settings = Settings.from_env()
    return _settings


def get_futures_settings() -> FuturesSettings:
    """延遲載入合約設定，只有真的要建立 BinanceFuturesAdapter（合約機器人／
    合約看盤）時才會被呼叫，只跑現貨的人不會被要求一定要設定這組金鑰。"""
    global _futures_settings
    if _futures_settings is None:
        _futures_settings = FuturesSettings.from_env()
    return _futures_settings
