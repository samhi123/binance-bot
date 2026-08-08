@echo off
REM One-click launcher: opens two separate windows, one for the trading bot,
REM one for the dashboard. Double-click this file to run.
REM Before first use, run once in this folder: pip install -r requirements.txt

cd /d "%~dp0"

echo Starting Trading Bot (dry-run) ...
start "TradingBot" "%~dp0_run_bot_window.bat"

timeout /t 3 /nobreak >nul

echo Starting Dashboard (Streamlit) ...
start "Dashboard" "%~dp0_run_dashboard_window.bat"

echo.
echo Two new windows have been opened:
echo   1. "TradingBot" window - keep it open, runs in background
echo   2. "Dashboard" window - browser opens http://localhost:8501, keep it open
echo.
echo To stop everything, close those two windows.
echo This launcher window can be closed now, it won't affect the other two.
pause
