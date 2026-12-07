@echo off
REM Follow Engine - step 1: Python part. Creates .venv, installs the packages, creates config\follow.local.yaml.
cd /d "%~dp0"
set "PY="
py -3.12 --version >nul 2>&1 && set "PY=py -3.12"
if not defined PY ( py -3 --version >nul 2>&1 && set "PY=py -3" )
if not defined PY ( python --version >nul 2>&1 && set "PY=python" )
if not defined PY (
  echo.
  echo Python was not found.
  echo Install Python 3.12 from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH"^),
  echo then double-click setup.bat again.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo Creating the virtual environment with %PY% ...
  %PY% -m venv .venv
  if errorlevel 1 ( echo Could not create .venv. & pause & exit /b 1 )
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo Installing the packages failed. Check your internet connection and run setup.bat again.
  pause
  exit /b 1
)
if not exist "config\follow.local.yaml" (
  copy "config\follow.local.yaml.example" "config\follow.local.yaml" >nul
  echo Created config\follow.local.yaml - open it with Notepad and put in your Instagram handle.
)
if not exist "input" mkdir input
echo.
echo Python part done. Next: double-click setup-opencli.bat
pause
