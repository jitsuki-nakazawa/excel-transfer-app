@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Python environment not found. Run setup.bat first.
    pause
    exit /b 1
)
set "SESSION_HTTPS_ONLY=true"
".venv\Scripts\python.exe" -m waitress --host=127.0.0.1 --port=5101 --threads=8 --trusted-proxy=127.0.0.1 --trusted-proxy-count=1 --trusted-proxy-headers=x-forwarded-proto app:app
pause
endlocal
