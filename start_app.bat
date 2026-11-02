@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo First-time setup is starting. This may take a few minutes.
    set "SETUP_FROM_START=1"
    call setup.bat
    set "SETUP_FROM_START="
    if not exist ".venv\Scripts\python.exe" (
        echo Setup failed. Please check the messages above.
        pause
        exit /b 1
    )
)

    netstat -ano | findstr ":5101 .*LISTENING" >nul
if errorlevel 1 (
    start "Excel Transfer" /b ".venv\Scripts\python.exe" -m waitress --host=127.0.0.1 --port=5101 --threads=8 app:app
    timeout /t 2 /nobreak >nul
)

start "" "http://127.0.0.1:5101/"
endlocal
