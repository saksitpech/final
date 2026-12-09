@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv
    if errorlevel 1 (
        echo Could not create the Python environment. Please install Python 3 first.
        pause
        exit /b 1
    )
)

".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo Flask could not be installed. Check your internet connection and try again.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" app.py
pause
