@echo off
title BharatSignal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
 echo The app is not set up on this PC yet. Double-click SETUP_ON_THIS_PC.bat first.
 pause
 exit /b 1
)
.venv\Scripts\python.exe tools\start_app.py
if errorlevel 1 (
 pause
 exit /b 1
)
%SystemRoot%\System32\timeout.exe /t 3 /nobreak >nul 2>&1
exit /b 0
