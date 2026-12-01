@echo off
rem Start DistroDeck on http://127.0.0.1:5003 and open it in the default browser
rem Extra arguments are passed to the server, e.g.:  start.bat --interval 6 --host 0.0.0.0
setlocal
cd /d "%~dp0"

set "PY="
where py >nul 2>&1 && set "PY=py -3"
if not defined PY where python >nul 2>&1 && set "PY=python"
if not defined PY (
  echo Python 3.9+ is required but was not found.
  pause
  exit /b 1
)

%PY% backend\server.py --port 5003 --open %*
if errorlevel 1 pause
endlocal
