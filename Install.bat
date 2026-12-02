@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ============================================================================
echo   AQUARIUS CODEX PRO v1.6.5 ^| HYBRID AI BOOK TRANSLATOR - INSTALATOR (Win)
echo ============================================================================
echo.

echo [1/4] Sprawdzanie wersji Pythona (wymagany 3.10+)...
python --version >nul 2>&1
if errorlevel 1 (
    echo [BLAD] Nie znaleziono Pythona w PATH!
    echo        Pobierz Python 3.10+: https://www.python.org/downloads/
    echo        WAZNE: Zaznacz opcje "Add Python to PATH".
    pause
    exit /b 1
)
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if errorlevel 1 (
    echo [BLAD] Wymagany jest Python 3.10 lub nowszy.
    pause
    exit /b 1
)

echo [2/4] Sprawdzanie przegladarki do eksportu PDF (Edge / Chrome)...
set BROWSER_FOUND=0
if exist "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe" set BROWSER_FOUND=1
if exist "C:\Program Files\Microsoft\Edge\Application\msedge.exe" set BROWSER_FOUND=1
if exist "%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe" set BROWSER_FOUND=1
if exist "C:\Program Files\Google\Chrome\Application\chrome.exe" set BROWSER_FOUND=1
if exist "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe" set BROWSER_FOUND=1
if exist "%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe" set BROWSER_FOUND=1
if "%BROWSER_FOUND%"=="1" (
    echo       OK - znaleziono Edge lub Chrome.
) else (
    echo [OSTRZEZENIE] Brak Edge/Chrome - eksport PDF nie zadziala ^(HTML i EPUB zadzialaja^).
)

echo [3/4] Konfiguracja wirtualnego srodowiska (venv)...
if not exist "venv" (
    python -m venv venv
    if errorlevel 1 (
        echo [BLAD] Nie udalo sie utworzyc venv.
        pause
        exit /b 1
    )
)
call "venv\Scripts\activate.bat"

echo [4/4] Instalacja zaleznosci z requirements.txt...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo [BLAD] Instalacja z requirements.txt nie powiodla sie. Sprawdz polaczenie z internetem.
    pause
    exit /b 1
)

echo.
echo ============================================================================
echo   INSTALACJA ZAKONCZONA POMYSLNIE! Mozesz uruchomic program przez start.bat
echo ============================================================================
echo.
pause
endlocal