# -*- coding: utf-8 -*-
"""
驗證 risk_manager.py 新增的 leverage 參數（合約下單用的槓桿感知部位大小計算）：
1. 不傳leverage（沿用預設值1.0）時，行為跟舊版完全一致（回歸測試）
2. leverage>1時，名目金額＝保證金×槓桿，數量隨槓桿等比放大
3. leverage=1.0明確傳入時，效果等同不傳
"""
from risk_manager import RiskManager, RiskConfig
from strategy_engine import Signal

risk_manager = RiskManager(
    RiskConfig(max_position_pct=0.1, daily_loss_limit_pct=0.05, min_confidence=0.5)
)

buy_signal = Signal(signal_type="BUY", strategy_name="test", confidence=0.9, reason="test", indicators={})

# ---------------------------------------------------------------
# 1. 不傳leverage時，行為完全跟舊版一致
# ---------------------------------------------------------------
result_default = risk_manager.check_signal(
    signal=buy_signal, symbol="BTCUSDT", current_price=100.0, account_balance_quote=10000.0
)
assert result_default.passed
# 舊公式：quantity = (10000 * 0.1) / 100 = 10.0
assert abs(result_default.quantity - 10.0) < 1e-6, f"預期10.0，實際{result_default.quantity}"
print(f"[OK] 1. 不傳leverage時，數量={result_default.quantity}，跟舊版公式完全一致")

# ---------------------------------------------------------------
# 2. leverage>1時，名目金額×槓桿，數量等比放大
# ---------------------------------------------------------------
risk_manager2 = RiskManager(
    RiskConfig(max_position_pct=0.1, daily_loss_limit_pct=0.05, min_confidence=0.5)
)
result_lev5 = risk_manager2.check_signal(
    signal=buy_signal, symbol="BTCUSDT", current_price=100.0,
    account_balance_quote=10000.0, leverage=5.0,
)
assert result_lev5.passed
# 保證金=10000*0.1=1000，名目=1000*5=5000，數量=5000/100=50.0
assert abs(result_lev5.quantity - 50.0) < 1e-6, f"預期50.0（=10.0×5倍槓桿），實際{result_lev5.quantity}"
assert abs(result_lev5.quantity - result_default.quantity * 5) < 1e-6
print(f"[OK] 2. leverage=5.0時，數量={result_lev5.quantity}，正確等於不加槓桿時的5倍")

# ---------------------------------------------------------------
# 3. leverage=1.0明確傳入，效果等同不傳
# ---------------------------------------------------------------
risk_manager3 = RiskManager(
    RiskConfig(max_position_pct=0.1, daily_loss_limit_pct=0.05, min_confidence=0.5)
)
result_lev1_explicit = risk_manager3.check_signal(
    signal=buy_signal, symbol="BTCUSDT", current_price=100.0,
    account_balance_quote=10000.0, leverage=1.0,
)
assert abs(result_lev1_explicit.quantity - result_default.quantity) < 1e-6
print("[OK] 3. leverage=1.0明確傳入時，數量跟不傳完全一致")

print("\n全部驗證通過")
