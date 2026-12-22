@echo off
rem Callback: scripts\cb <command>. The same as the "callback" command, and works before a new window is opened.
setlocal
set "CB_ROOT=%~dp0.."
set "CB_PY=%CB_ROOT%\.engine\venv\Scripts\python.exe"
if not "%CALLBACK_PYTHON%"=="" set "CB_PY=%CALLBACK_PYTHON%"
if not "%CALLBACK_PYTHON%"=="" goto run
if not exist "%CB_ROOT%\.engine\install.json" goto missing
if not exist "%CB_PY%" goto missing
"%CB_PY%" -c "" >nul 2>nul
if errorlevel 1 goto missing
:run
cd /d "%CB_ROOT%"
set "PYTHONUTF8=1"
set "PLAYWRIGHT_BROWSERS_PATH=%CB_ROOT%\.engine\browsers"
rem One line on purpose: "uninstall" removes this file while it runs, and Windows then cannot read a next line.
"%CB_PY%" -m callback %* & exit /b
:missing
if /i "%~1"=="mcp" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0mcp-wait.ps1"
  exit /b
)
if /i "%~1"=="repair" goto repair
echo Callback is not installed here yet, or its folder was moved.
echo Next: powershell -ExecutionPolicy Bypass -File "%CB_ROOT%\install.ps1"
if /i "%~1"=="next" exit /b 0
exit /b 3
:repair
powershell -NoProfile -ExecutionPolicy Bypass -File "%CB_ROOT%\install.ps1" -NoGuide
if errorlevel 1 exit /b 1
if not exist "%CB_PY%" exit /b 1
goto run
