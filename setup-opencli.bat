@echo off
REM Follow Engine - step 2: OpenCLI (needs Node.js 20.18 or newer). Installs OpenCLI and the read-only
REM "already following?" check. Safe to run again.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
where node >nul 2>&1
if errorlevel 1 (
  echo.
  echo Node.js was not found.
  echo Install Node.js LTS from https://nodejs.org/ ^(keep the default options^), close this window,
  echo then double-click setup-opencli.bat again.
  pause
  exit /b 1
)
for /f "tokens=1 delims=." %%v in ('node -p "process.versions.node"') do set NODE_MAJOR=%%v
echo Node.js found: version
node --version
if %NODE_MAJOR% LSS 20 (
  echo Node.js is too old. Install the current LTS from https://nodejs.org/ and run this again.
  pause
  exit /b 1
)
echo.
echo Installing OpenCLI (npm install -g @jackwener/opencli) ...
call npm install -g @jackwener/opencli
if errorlevel 1 (
  echo.
  echo The OpenCLI install failed. Check your internet connection and run setup-opencli.bat again.
  pause
  exit /b 1
)
echo.
echo Installing the read-only "already following?" check ...
".venv\Scripts\python.exe" follow.py install-check
if errorlevel 1 (
  echo.
  echo The check could not be installed. See SETUP-GUIDE.md, Troubleshooting.
  pause
  exit /b 1
)
echo.
echo OpenCLI is ready. Next:
echo   1. In Chrome, install the OpenCLI extension from the Chrome Web Store (see SETUP-GUIDE.md, Part 2).
echo   2. Put your Instagram handle in config\follow.local.yaml (open it with Notepad).
echo   3. Double-click start.bat and press "Check Chrome".
pause
