@echo off
REM Kippa terminal - double-click starter for Windows.
cd /d "%~dp0"
cls
echo Kippa terminal
echo ==============
echo.

set "PY="
for %%C in (py python python3) do (
  if not defined PY (
    %%C -c "import sys; raise SystemExit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
    if not errorlevel 1 set "PY=%%C"
  )
)

if not defined PY (
  echo Python 3.10 or newer is not installed.
  echo.
  echo Install it from https://www.python.org/downloads/
  echo IMPORTANT: tick "Add Python to PATH" in the installer.
  echo.
  pause
  exit /b 1
)

%PY% -c "import fastapi, uvicorn" >nul 2>&1
if errorlevel 1 (
  echo First run - installing what the screen needs ^(a minute or two^)...
  %PY% -m pip install --quiet -r requirements.txt
  if errorlevel 1 (
    echo.
    echo The install failed. Check your internet connection and try again.
    pause
    exit /b 1
  )
  echo Done.
  echo.
)

if not exist ".env" (
  echo NOTE: no .env file, so live data will be limited.
  echo       Copy .env.example to .env and put your EIA key in it.
  echo.
)

echo Opening your browser. Keep THIS window open while you use the screen.
echo It pulls fresh data by itself every 30 minutes, so you can leave it open.
echo The top of the screen always says when the data was last refreshed.
echo Close this window ^(or press Ctrl+C^) to stop it.
echo.
%PY% src\cli\oil.py terminal serve
pause
