@echo off
cd /d "%~dp0"
echo === Sinkronisasi Otomatis ke GitHub ===
git add .
git diff --cached --quiet
if %errorlevel%==0 (
    echo Tidak ada perubahan baru untuk di-commit.
    git pull --rebase origin main
    pause
    exit /b 0
)
for /f "tokens=1-3 delims=/ " %%a in ('date /t') do set TGL=%%a-%%b-%%c
git commit -m "Update proyek %TGL% %TIME:~0,5%"
git pull --rebase origin main
git push origin main
echo === Selesai! Perubahan sudah masuk ke GitHub ===
pause
