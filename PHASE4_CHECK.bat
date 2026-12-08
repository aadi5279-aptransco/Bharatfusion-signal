@echo off
setlocal
cd /d "%~dp0"
call PHASE3_CHECK.bat
if errorlevel 1 exit /b 1
.venv\Scripts\python.exe -m unittest insights.tests.test_phase4_tabs -v
if errorlevel 1 exit /b 1
.venv\Scripts\python.exe tools\benchmark_phase4_scanner.py
if errorlevel 1 exit /b 1
echo Phase 4 offline checks passed.
exit /b 0
