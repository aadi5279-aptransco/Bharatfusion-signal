@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "APP_DIR=%~1"
if not defined APP_DIR set "APP_DIR=H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights"
set "APP_PY=%APP_DIR%\.venv\Scripts\python.exe"
if not exist "%APP_PY%" (
  echo The existing application environment was not found at "%APP_DIR%".
  echo Run UPDATE_AI_DASHBOARD.bat with the full path to your installed application in quotes.
  exit /b 1
)
where npm.cmd >nul 2>&1
if errorlevel 1 (
  echo Node.js and npm are required to build the updated interface.
  exit /b 1
)
echo Updating the installed application in "%APP_DIR%"...
"%APP_PY%" "%~dp0tools\install_fii_holdings_update.py" --project "%APP_DIR%"
if errorlevel 1 exit /b 1
pushd "%APP_DIR%" || exit /b 1
"%APP_PY%" -m pip install -r requirements-phase3.txt
if errorlevel 1 goto failed
"%APP_PY%" -m unittest insights.tests.test_ai_dashboard -v
if errorlevel 1 goto failed
call PHASE4_CHECK.bat
if errorlevel 1 goto failed
cd web || goto failed
if not exist "node_modules\.bin\vite.cmd" (
  call npm.cmd ci --no-audit --no-fund
  if errorlevel 1 goto failed
)
call npm.cmd run build
if errorlevel 1 goto failed
popd
echo AI Dash board installed and checked. Open "%APP_DIR%\START_INSIGHTS.bat".
exit /b 0
:failed
popd
echo The update stopped at the step shown above. Correct that error and rerun this command.
exit /b 1
