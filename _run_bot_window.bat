@echo off
cd /d "%~dp0"
echo === Trading Bot (dry-run) ===
echo Keep this window open. Closing it stops the bot.
echo.
python run_bot_scheduled.py
echo.
echo Bot stopped (closed or errored - scroll up to see messages).
pause
