@echo off
REM Opens the Follow Engine window at http://localhost:8503. Close this console window to stop it.
cd /d "%~dp0"
if not exist ".venv\Scripts\streamlit.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\streamlit.exe" run app.py --server.address localhost --server.port 8503
