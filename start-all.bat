@echo off
REM Every day: starts the Follow Engine (http://localhost:8503) and opens both pages in your browser:
REM   Follow        - load sheets, check Chrome, start / stop the run
REM   Live monitor  - which account, which step, waits, today vs. limits, log
REM The black window keeps it working: keep it open. Closing the browser never stops a run.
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
start "" "http://localhost:8503/"
timeout /t 1 /nobreak >nul
start "" "http://localhost:8503/monitor"
