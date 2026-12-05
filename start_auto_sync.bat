@echo off
cd /d "%~dp0"
taskkill /F /IM pythonw.exe >nul 2>&1
start "" ".venv\Scripts\pythonw.exe" "scripts\auto_sync_github.py"
exit /b 0
