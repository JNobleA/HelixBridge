@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
if not exist "requirements.txt" goto :not_extracted
if not exist "helix.py" goto :not_extracted
set "VPY=.venv\Scripts\python.exe"
set "LOG=setup-tests.log"

rem A .venv from an interrupted setup or a removed Python cannot be reused.
if not exist "%VPY%" goto :find_python
"%VPY%" -c "import sys, pip; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 goto :install
echo The existing .venv no longer works, so it will be rebuilt.

:find_python
echo Checking for Python...
set "PY="
rem "call" matters: tools such as pyenv-win provide py and python as .bat files.
call py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if defined PY goto :make_venv
call python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 set "PY=python"
if defined PY goto :make_venv
echo Python 3.11 or newer was not found. Install it from python.org, then retry.
goto :failed

:make_venv
echo Creating a private Python environment in .venv...
if not exist ".venv" goto :create
set "OLD_ENV=.venv-backup-%RANDOM%-%RANDOM%"
echo Preserving the incomplete environment as %OLD_ENV%.
ren ".venv" "%OLD_ENV%"
if errorlevel 1 goto :venv_failed
:create
call %PY% -m venv .venv
if errorlevel 1 goto :venv_failed
if exist "%VPY%" goto :install

:venv_failed
echo Could not create the virtual environment.
echo Close any program using HelixBridge, including Claude or Codex, then retry.
goto :failed

:install
echo Installing the MCP SDK. This can take a minute...
"%VPY%" -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Dependency installation failed. See the messages above.
  echo The usual cause is the internet connection: check it, then retry.
  goto :failed
)
"%VPY%" helix.py doctor
if errorlevel 1 (
  echo Diagnostics found a problem. See the FAIL lines above.
  goto :failed
)
echo Running self-tests...
"%VPY%" -m unittest discover -s tests -t . >"%LOG%" 2>&1
if errorlevel 1 (
  type "%LOG%"
  echo Self-tests failed. The output above is also saved in %LOG%.
  goto :failed
)
echo.
echo Setup complete. Open connect.cmd to connect your assistant.
pause
exit /b 0

:not_extracted
echo The other HelixBridge files are missing from this folder.
echo If you opened setup.cmd inside the zip, close this window, right-click the zip,
echo choose Extract All, then run setup.cmd from the extracted folder.

:failed
pause
exit /b 1
