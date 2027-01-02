@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
  echo The application Python environment is missing.
  popd
  exit /b 1
)
if "%~1"=="" (
  ".venv\Scripts\python.exe" -m insights.phase5_check --suite
) else (
  ".venv\Scripts\python.exe" -m insights.phase5_check %*
)
set "PHASE5_EXIT=%ERRORLEVEL%"
popd
exit /b %PHASE5_EXIT%
