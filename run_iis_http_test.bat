@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Python environment not found. Run setup.bat first.
    pause
    exit /b 1
)
echo WARNING: HTTP LAN TEST ONLY. Use test accounts and dummy data only.
echo Public URL: http://10.168.122.60/excel-transfer/
".venv\Scripts\python.exe" run_iis_http_test.py
pause
endlocal
