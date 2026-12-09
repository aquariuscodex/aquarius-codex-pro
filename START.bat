@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist "venv\Scripts\pythonw.exe" (
    echo [INFO] Brak srodowiska venv - uruchamiam najpierw Install.bat...
    call "%~dp0Install.bat"
    if not exist "venv\Scripts\pythonw.exe" exit /b 1
)

if not exist "%~dp0gui_launcher.py" (
    echo [BLAD] Nie znaleziono pliku gui_launcher.py w tym folderze.
    pause
    exit /b 1
)

start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0gui_launcher.py" %*
