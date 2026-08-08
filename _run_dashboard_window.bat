@echo off
cd /d "%~dp0"
echo === Dashboard (Streamlit) ===
echo Keep this window open. Closing it stops the dashboard.
echo Browser should open automatically at http://localhost:8501
echo.
python -m streamlit run dashboard.py
echo.
echo Dashboard stopped (closed or errored - scroll up to see messages).
pause
