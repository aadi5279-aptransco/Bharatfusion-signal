@echo off
setlocal
cd /d "%~dp0"
echo AI Chart Reader: full test, including a real browser run of the extension
if not exist .venv\Scripts\python.exe (
 echo First run SETUP_CHART_READER.bat
 pause
 exit /b 1
)
echo [1/2] Installing the browser test tool, Playwright (uses the Edge or Chrome already on this PC)...
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -q "playwright>=1.50,<2"
if errorlevel 1 .venv\Scripts\python.exe -m pip install --disable-pip-version-check -q --use-feature=truststore "playwright>=1.50,<2"
echo [2/2] Running every test, about five minutes...
set "CHART_READER_BROWSER_TEST=1"
.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
if errorlevel 1 (
 echo SOME TESTS FAILED. See above.
 pause
 exit /b 1
)
echo ALL TESTS PASSED.
pause
endlocal
