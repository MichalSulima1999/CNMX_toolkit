@echo off
setlocal
cd /d "%~dp0"
python server\app.py --open
if errorlevel 1 pause
endlocal
