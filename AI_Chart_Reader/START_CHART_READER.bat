@echo off
cd /d "%~dp0"
title AI Chart Reader engine
if not exist .venv\Scripts\python.exe (
 echo First run SETUP_CHART_READER.bat
 pause
 exit /b 1
)
.venv\Scripts\python.exe -m engine.main
if errorlevel 1 pause
