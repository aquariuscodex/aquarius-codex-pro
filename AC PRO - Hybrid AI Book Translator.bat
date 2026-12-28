@echo off
chcp 65001 >nul
title Aquarius Codex Pro

if "%~1"=="" (
    echo =======================================================
    echo                Aquarius Codex Pro
    echo =======================================================
    echo Przeciagnij i upusc pliki PDF na ten plik, aby je przetlumaczyc.
    echo Wyniki trafia do folderu: %~dp0pdf_out
    echo.
    pause
    exit /b
)

rem Kolejnosc: venv programu -^> .venv -^> przenosny python -^> systemowy Python
set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=%~dp0python\python.exe"
if not exist "%PYTHON_EXE%" set "PYTHON_EXE=python"

for %%F in (%*) do (
    echo =======================================================
    echo [Aquarius] Rozpoczynam tlumaczenie: %%~nxF
    echo =======================================================
    "%PYTHON_EXE%" "%~dp0aquarius_translator.py" "%%~F"
)

echo.
echo =======================================================
echo Wszystkie pliki z kolejki zostaly przetworzone!
echo =======================================================
pause
