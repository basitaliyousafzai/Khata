@echo off
setlocal
cd /d "%~dp0"
echo Stopping Khata App Server and running safety backup...

REM Trigger an online backup using the venv before terminating the server
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "from app.database import init_db, get_session_factory; from app.services.backup import create_backup; init_db(); db=get_session_factory()(); r=create_backup(db, backup_type='auto'); print('Backup saved:', r['file_name'], 'integrity_ok=', r['integrity_ok']); db.close()"
)

REM Stop any python process running run_server.py / uvicorn app.main:app
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'run_server\.py|app\.main:app' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"

echo Khata App stopped safely.
timeout /t 2 >nul
