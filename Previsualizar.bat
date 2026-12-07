@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
    python bot.py --dry-run
) else (
    py -3 bot.py --dry-run
)
pause
