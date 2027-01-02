@echo off
setlocal
cd /d "%~dp0"
echo AI Chart Reader: make one complete ZIP for another PC, with every Python package inside
if not exist .venv\Scripts\python.exe (
 echo First run SETUP_CHART_READER.bat
 pause
 exit /b 1
)
.venv\Scripts\python.exe tools\make_package.py
if errorlevel 1 (
 echo The package was not made. See above.
 pause
 exit /b 1
)
pause
endlocal
