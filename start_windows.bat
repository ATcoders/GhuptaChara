@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto fail
)
".venv\Scripts\python.exe" -m pip install -e .
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m alembic upgrade head
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -m app.cli seed-catalog
if errorlevel 1 goto fail
echo Open http://127.0.0.1:8000/dashboard in your browser.
echo Keep this window open while using GhuptaChara.
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
if errorlevel 1 goto fail
goto :eof
:fail
echo Startup failed. Confirm Python 3.11 or newer is installed and review errors above.
pause
exit /b 1
