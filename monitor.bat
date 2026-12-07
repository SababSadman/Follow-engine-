@echo off
REM Opens the Live monitor page (http://localhost:8503/monitor) in your browser.
REM If the Follow Engine is not running yet, it is started first (a black window opens: keep it open).
cd /d "%~dp0"
if not exist ".venv\Scripts\streamlit.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
curl.exe -s -f -m 2 http://localhost:8503/_stcore/health >nul 2>&1
if errorlevel 1 (
  start "Follow Engine - window (keep open)" ".venv\Scripts\streamlit.exe" run app.py --server.address localhost --server.port 8503 --server.headless true
  timeout /t 6 /nobreak >nul
)
start "" "http://localhost:8503/monitor"
