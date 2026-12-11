@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
where py >nul 2>&1
if errorlevel 1 (
    python launch.py
) else (
    py -3 launch.py
)
if errorlevel 1 (
    echo.
    echo Q-Meter could not start. See Q-Meter-startup.log in this folder.
    pause
)
