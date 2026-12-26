@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  where uv >nul 2>&1
  if errorlevel 1 (
    python -m venv .venv || goto fail
  ) else (
    uv venv .venv --python 3.12 || goto fail
  )
)
".venv\Scripts\python.exe" -c "import fastapi, multipart, uvicorn, engine" >nul 2>&1
if errorlevel 1 (
  where uv >nul 2>&1
  if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail
  ) else (
    uv pip install --python ".venv\Scripts\python.exe" -r requirements.txt || goto fail
  )
)
echo Open http://127.0.0.1:8731 after startup. Press Ctrl+C to stop.
".venv\Scripts\python.exe" -m uvicorn main:app --host 127.0.0.1 --port 8731 || goto fail
exit /b 0
:fail
echo Startup failed. Check Python, network or port 8731.
pause
exit /b 1
