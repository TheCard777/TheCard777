@echo off
cd /d "%~dp0"
set "PY="
rem The bot needs Python 3.10 to 3.14 (some parts are not built for newer versions yet).
for %%V in (3.13 3.12 3.14 3.11 3.10) do (
  if not defined PY py -%%V -c "import sys" >nul 2>nul && set "PY=py -%%V"
)
if not defined PY python -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,14) else 1)" >nul 2>nul && set "PY=python"
if not defined PY (
  echo.
  echo Python 3.13 is needed. Download "Python 3.13" from python.org/downloads/windows
  echo and tick "Add python.exe to PATH" during the install. Then run install.bat again.
  echo ^(A newer Python like 3.15 does not work yet with this bot.^)
  pause
  exit /b 1
)
echo Using %PY%
if not exist ".venv\Scripts\python.exe" (
  echo Creating the Python environment...
  %PY% -m venv .venv
)
echo Installing dependencies, please wait...
".venv\Scripts\python.exe" -m pip install --upgrade pip -q
".venv\Scripts\python.exe" -m pip install -r requirements.txt -q
if errorlevel 1 (
  echo Install failed. Check your internet and run install.bat again.
  echo If it keeps failing, delete the .venv folder and run install.bat again.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" setup_wizard.py
pause
