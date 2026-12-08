@echo off
rem Start the MineGeo app from this folder (development copy; the offline installer comes later).
rem Opens http://127.0.0.1:8560 in the browser. The app stops by itself 30 minutes after the page is closed.
cd /d "%~dp0"
set PYTHONPATH=%~dp0src
python -m minegeo.cli app %*
if errorlevel 1 pause
