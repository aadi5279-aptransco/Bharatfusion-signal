@echo off
cd /d "%~dp0"
title AI Chart Reader engine
if not exist .venv\Scripts\python.exe goto notset
.venv\Scripts\python.exe --version >nul 2>&1
if errorlevel 1 goto notset
.venv\Scripts\python.exe -m engine.main
if errorlevel 1 pause
exit /b
:notset
echo The Chart Reader is not set up on this PC yet ^(or its folder came from another PC^).
echo Double-click SETUP_CHART_READER.bat first.
pause
exit /b 1
