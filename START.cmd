@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto failed
.venv\Scripts\python.exe run_local.py
pause
exit /b
:failed
echo Setup failed. Check Python 3.11+ and your internet connection.
pause
