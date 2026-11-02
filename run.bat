@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Python仮想環境がありません。先に setup.bat を実行してください。
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m waitress --host=0.0.0.0 --port=5101 --threads=8 app:app
pause
