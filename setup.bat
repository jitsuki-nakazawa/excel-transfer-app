@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install Python 3.11 or later on the server PC.
    if not defined SETUP_FROM_START pause
    exit /b 1
)
py -3 -m venv .venv
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
echo Setup completed. You can start the app with start_app.bat.
if not defined SETUP_FROM_START pause
