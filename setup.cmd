@echo off
setlocal
cd /d "%~dp0"
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 && set "PY=py -3"
if not defined PY (
  python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo Python 3.11 or newer was not found. Install it from python.org, then retry.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
if not exist ".venv\Scripts\python.exe" (
  echo Could not create the virtual environment.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo Dependency installation failed. Check your internet connection and retry.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" helix.py doctor
if errorlevel 1 (
  echo Diagnostics found a problem. See the FAIL lines above.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m unittest discover -s tests -t .
if errorlevel 1 (
  echo Self-tests failed. See the output above.
  pause
  exit /b 1
)
echo.
echo Setup complete. Try: helix.cmd inspect SYNTHETIC-demo.hlx
pause
