@echo off
cd /d "%~dp0"
where py >nul 2>&1
if %errorlevel%==0 (
    py -3 -m pavilion home --screen-control --open
) else (
    python -m pavilion home --screen-control --open
)
if errorlevel 1 pause
