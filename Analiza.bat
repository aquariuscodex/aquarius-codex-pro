@echo off
cd /d "%~dp0"

rem Aquarius Codex Pro - Backup Analyzer (GUI)
if exist "%~dp0python\pythonw.exe" (
    start "" "%~dp0python\pythonw.exe" "%~dp0gui_analiza_launcher.py" %*
) else if exist "%~dp0venv\Scripts\pythonw.exe" (
    start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0gui_analiza_launcher.py" %*
) else (
    start "" pyw -3.12 "%~dp0gui_analiza_launcher.py" %*
)
exit
