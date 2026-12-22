@echo off
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Run setup.cmd first.
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" "%~dp0helix.py" %*
exit /b %errorlevel%
