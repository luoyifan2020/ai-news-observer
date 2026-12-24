@echo off
setlocal
cd /d "%~dp0"
where py.exe >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
    if not errorlevel 1 goto launch_py
)
where python.exe >nul 2>nul
if not errorlevel 1 (
    python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
    if not errorlevel 1 goto launch_python
)
echo Install Python 3.10 or newer from https://www.python.org/downloads/windows/
echo Enable Add Python to PATH during installation, then start this file again.
pause
exit /b 1

:launch_py
py -3 -X utf8 -B app.py --skip-import --open-browser %*
goto finish

:launch_python
python -X utf8 -B app.py --skip-import --open-browser %*

:finish
set "AINewsExitCode=%errorlevel%"
if not "%AINewsExitCode%"=="0" pause
exit /b %AINewsExitCode%
