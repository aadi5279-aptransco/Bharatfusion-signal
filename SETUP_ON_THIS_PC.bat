@echo off
setlocal
cd /d "%~dp0"
echo BharatSignal Market Insights: set up this copied folder on this PC
echo Folder: %CD%
echo.
rem Python 3.11 is preferred; 3.12 to 3.14 also pass the tests. Packages go into .venv in this folder.
set "PY="
for %%v in (3.11 3.12 3.13 3.14) do if not defined PY (py -%%v --version >nul 2>&1 && set "PY=py -%%v")
if defined PY goto found
python -c "import sys; v = sys.version_info[:2]; sys.exit(0 if v >= (3, 11) and v <= (3, 14) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=python"
:found
if not defined PY (
 echo Python 3.11, 3.12, 3.13 or 3.14 was not found. Install Python 3.11, then run this again:
 echo     winget install -e --id Python.Python.3.11
 pause
 exit /b 1
)
for /f "delims=" %%a in ('%PY% --version 2^>^&1') do echo Using %%a
echo [1/4] Making a fresh Python environment, .venv, for this PC...
%PY% -m venv --clear .venv
if errorlevel 1 (
 echo Could not make .venv. Close the app if it is running and run this again.
 pause
 exit /b 1
)
echo [2/4] Installing the Python packages, 1 to 3 minutes...
.venv\Scripts\python.exe -m pip install --no-cache-dir --disable-pip-version-check -r requirements-insights.txt
if errorlevel 1 (
 echo Trying again with the Windows certificate store...
 .venv\Scripts\python.exe -m pip install --no-cache-dir --disable-pip-version-check --use-feature=truststore -r requirements-insights.txt
 if errorlevel 1 (
  echo The Python packages did not install. Check the internet connection and run this again.
  pause
  exit /b 1
 )
)
echo [3/4] Pointing .env at this folder and the saved data folder...
.venv\Scripts\python.exe tools\point_env_here.py
if errorlevel 1 (
 pause
 exit /b 1
)
echo [4/4] Checking the built web page...
.venv\Scripts\python.exe tools\web_is_current.py
if not errorlevel 1 goto built
where npm >nul 2>&1
if errorlevel 1 goto nonode
echo Building the web page with Node.js, about 1 minute...
pushd web
call npm ci --no-audit --no-fund
if errorlevel 1 goto buildfail
call npm run build
if errorlevel 1 goto buildfail
popd
goto built
:buildfail
popd
echo The web page did not build. Check the internet connection and run this again.
pause
exit /b 1
:nonode
if exist web\dist\index.html (
 echo Node.js was not found, so the existing web page is used without rebuilding it.
 goto built
)
echo The web page is not built yet and Node.js was not found. Install Node.js LTS, then run this again:
echo     winget install -e --id OpenJS.NodeJS.LTS
pause
exit /b 1
:built
echo.
echo SETUP COMPLETE. Start the app with START_INSIGHTS.bat
pause
