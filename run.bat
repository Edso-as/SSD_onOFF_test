@echo off
cd /d %~dp0

set "PY_CMD="

if exist "%~dp0.venv\Scripts\python.exe" (
	set "PY_CMD=%~dp0.venv\Scripts\python.exe"
) else if exist "%USERPROFILE%\Documents\.venv\Scripts\python.exe" (
	set "PY_CMD=%USERPROFILE%\Documents\.venv\Scripts\python.exe"
) else (
	set "PY_CMD=python"
)

if /I not "%NO_BROWSER%"=="1" (
	start "" powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 2; Start-Process 'http://127.0.0.1:8711'"
)

if /I "%NO_RELOAD%"=="1" (
	"%PY_CMD%" -m uvicorn app.main:app --host 0.0.0.0 --port 8711
) else (
	"%PY_CMD%" -m uvicorn app.main:app --host 0.0.0.0 --port 8711 --reload
)
