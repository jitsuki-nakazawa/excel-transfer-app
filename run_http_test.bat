@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Python environment not found. Run setup.bat first.
    pause
    exit /b 1
)
echo WARNING: HTTP LAN TEST ONLY. Passwords and session cookies are NOT encrypted.
echo Use test accounts only. Stop this server after testing.
echo URL: http://10.168.122.60:5101/
set "ALLOW_INSECURE_HTTP=true"
set "SESSION_HTTPS_ONLY=false"
".venv\Scripts\python.exe" -m waitress --host=10.168.122.60 --port=5101 --threads=8 app:app
pause
endlocal
