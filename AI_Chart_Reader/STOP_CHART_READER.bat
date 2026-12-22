@echo off
cd /d "%~dp0"
rem Turns the AI Chart Reader engine off. Saved chart pictures stay in the data folder.
if not exist .venv\Scripts\python.exe (
 echo The chart reader is not set up in this folder, so there is nothing to stop.
 pause
 exit /b 0
)
.venv\Scripts\python.exe tools\stop_engine.py
timeout /t 4 >nul
