@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "TARGET=%~dp0gui_launcher.py"

if not exist "%TARGET%" (
    echo [ERROR] File not found: "%TARGET%"
    pause
    exit /b 1
)

set "PY_CMD="

:: 1. Prefer Python with required packages (bs4, pypdf)
call :find_python 1
:: 2. Fallback: any working Python 3
if not defined PY_CMD call :find_python 0

if not defined PY_CMD (
    echo [ERROR] No working Python 3 interpreter found.
    echo Install Python 3.12 or check python / venv / .venv folders.
    pause
    exit /b 1
)

%PY_CMD% "%TARGET%" %*
set "RC=%ERRORLEVEL%"

if not "%RC%"=="0" (
    echo.
    echo [ERROR] Aquarius Codex Pro exited with code %RC%.
    pause
)
exit /b %RC%

:find_python
set "REQ=%~1"
if "%REQ%"=="1" (
    set "CHECK=import bs4, pypdf"
) else (
    set "CHECK=import sys"
)

for %%P in (
    "%~dp0python\python.exe"
    "%~dp0venv\Scripts\python.exe"
    "%~dp0.venv\Scripts\python.exe"
) do (
    if exist %%P (
        %%P -c "%CHECK%" >nul 2>&1
        if not errorlevel 1 (
            set "PY_CMD=%%P"
            exit /b 0
        )
    )
)

for %%C in ("py -3.12" "py -3" "python") do (
    %%~C -c "%CHECK%" >nul 2>&1
    if not errorlevel 1 (
        set "PY_CMD=%%~C"
        exit /b 0
    )
)
exit /b 1