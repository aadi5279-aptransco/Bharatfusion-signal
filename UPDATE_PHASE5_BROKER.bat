@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "APP_DIR=%~1"
if not defined APP_DIR set "APP_DIR=H:\BharatSignal_Fusion_Ready\BharatSignal_Fusion_Insights"
set "APP_PY=%APP_DIR%\.venv\Scripts\python.exe"
if not exist "%APP_PY%" (
  echo The existing application Python was not found at "%APP_DIR%".
  exit /b 1
)
"%APP_PY%" "%~dp0tools\install_fii_holdings_update.py" --phase5-broker --project "%APP_DIR%"
if errorlevel 1 exit /b 1
pushd "%APP_DIR%" || exit /b 1
"%APP_PY%" -m unittest insights.tests.test_phase5_sandbox insights.tests.test_phase5_runner insights.tests.test_phase5_matrix insights.tests.test_phase0_evidence insights.tests.test_phase0_contracts -v
set "TEST_RESULT=%ERRORLEVEL%"
popd
if not "%TEST_RESULT%"=="0" exit /b %TEST_RESULT%
echo Broker update verified. For an older sandbox sample, run PHASE5_CHECK.bat --compare-live from "%APP_DIR%".
exit /b 0
