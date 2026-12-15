@echo off
setlocal
cd /d "%~dp0"
echo BharatSignal Market Insights: set up this copied folder on this PC
echo.
py -3.11 --version >nul 2>&1
if errorlevel 1 (
 echo Python 3.11 was not found. Install it first, then run this again:
 echo     winget install -e --id Python.Python.3.11
 pause
 exit /b 1
)
echo [1/4] Making a fresh Python environment, .venv, for this PC...
py -3.11 -m venv --clear .venv
if errorlevel 1 (
 echo Could not make .venv. Close the app if it is running and run this again.
 pause
 exit /b 1
)
echo [2/4] Installing the Python packages, 1 to 3 minutes...
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements-insights.txt
if errorlevel 1 (
 echo Trying again with the Windows certificate store...
 .venv\Scripts\python.exe -m pip install --disable-pip-version-check --use-feature=truststore -r requirements-insights.txt
 if errorlevel 1 (
  echo The Python packages did not install. Check the internet connection and run this again.
  pause
  exit /b 1
 )
)
echo [3/4] Pointing .env at this folder...
.venv\Scripts\python.exe tools\point_env_here.py
if errorlevel 1 (
 pause
 exit /b 1
)
echo [4/4] Checking the built web page...
if not exist web\dist\index.html (
 echo The built web page web\dist is missing. Install Node.js LTS, then run in this folder:
 echo     cd web
 echo     npm ci
 echo     npm run build
 pause
 exit /b 1
)
echo.
echo SETUP COMPLETE. Start the app with START_INSIGHTS.bat
pause
