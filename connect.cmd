@echo off
setlocal
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo HelixBridge is not set up yet. Extract the zip and run setup.cmd first.
  pause
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" "%~dp0helix.py" connect %*
set "CODE=%errorlevel%"
echo.
pause
exit /b %CODE%
