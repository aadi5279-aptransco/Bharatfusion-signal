@echo off
rem Started by Chrome/Edge when you press Engine On in the AI Chart Reader popup. Prints nothing itself:
rem the browser talks to native_host.py through this window-less program.
"%~dp0..\.venv\Scripts\python.exe" -u "%~dp0native_host.py" %*
