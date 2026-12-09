@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ============================================================================
echo   AQUARIUS CODEX PRO v1.8.0 ^| HYBRID AI BOOK TRANSLATOR - INSTALATOR (Win)
echo ============================================================================
echo.

rem ---------------------------------------------------------------------------
rem [1/5] Python 3.10+ (zalecany 3.12) - najpierw "python" z PATH, potem launcher "py"
rem ---------------------------------------------------------------------------
echo [1/5] Sprawdzanie Pythona (wymagany 3.10+, zalecany 3.12)...
set "PY="
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=python"
if not defined PY (
    py -3.12 -c "import sys" >nul 2>&1
    if not errorlevel 1 set "PY=py -3.12"
)
if not defined PY (
    py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
    echo [BLAD] Nie znaleziono Pythona 3.10+ ^(ani w PATH, ani przez launcher "py"^).
    echo        Pobierz Python 3.12: https://www.python.org/downloads/
    echo        WAZNE: Zaznacz opcje "Add Python to PATH".
    pause
    exit /b 1
)
for /f "usebackq delims=" %%V in (`!PY! -c "import sys; print(sys.version.split()[0])"`) do set "PYVER=%%V"
echo       OK - Python !PYVER! ^(!PY!^)
!PY! -c "import sys; sys.exit(0 if sys.version_info < (3, 14) else 1)" >nul 2>&1
if errorlevel 1 (
    echo [UWAGA] Python !PYVER! jest bardzo nowy - Docling/PyTorch moga nie miec jeszcze gotowych pakietow.
    echo         Jesli instalacja sie nie powiedzie, zainstaluj Python 3.12 i uruchom Install.bat ponownie.
)

rem ---------------------------------------------------------------------------
rem [2/5] Edge / Chrome - potrzebne tylko do eksportu PDF
rem ---------------------------------------------------------------------------
echo [2/5] Sprawdzanie przegladarki do eksportu PDF (Edge / Chrome)...
set BROWSER_FOUND=0
if exist "%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe" set BROWSER_FOUND=1
if exist "%ProgramFiles%\Microsoft\Edge\Application\msedge.exe" set BROWSER_FOUND=1
if exist "%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe" set BROWSER_FOUND=1
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set BROWSER_FOUND=1
if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set BROWSER_FOUND=1
if exist "%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe" set BROWSER_FOUND=1
if "%BROWSER_FOUND%"=="1" (
    echo       OK - znaleziono Edge lub Chrome.
) else (
    echo [OSTRZEZENIE] Brak Edge/Chrome - eksport PDF nie zadziala ^(HTML i EPUB zadzialaja^).
)

rem ---------------------------------------------------------------------------
rem [3/5] Microsoft WebView2 Runtime - silnik okna GUI (pywebview)
rem ---------------------------------------------------------------------------
echo [3/5] Sprawdzanie Microsoft WebView2 Runtime (okno programu)...
set WV2_FOUND=0
reg query "HKLM\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" /v pv >nul 2>&1 && set WV2_FOUND=1
reg query "HKLM\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" /v pv >nul 2>&1 && set WV2_FOUND=1
reg query "HKCU\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" /v pv >nul 2>&1 && set WV2_FOUND=1
if "%WV2_FOUND%"=="1" (
    echo       OK - WebView2 dostepny.
) else (
    echo [OSTRZEZENIE] Nie wykryto WebView2 Runtime - okno GUI moze sie nie otworzyc.
    echo               Pobierz: https://developer.microsoft.com/microsoft-edge/webview2/
)
if exist "%SystemRoot%\System32\vcruntime140.dll" (
    echo       OK - Visual C++ Runtime ^(vcruntime140.dll^) dostepny.
) else (
    echo [OSTRZEZENIE] Brak Visual C++ Redistributable x64 ^(vcruntime140.dll^) - PyTorch/Docling moze tego wymagac.
    echo               Pobierz: https://aka.ms/vs/17/release/vc_redist.x64.exe
)

rem ---------------------------------------------------------------------------
rem [4/5] Wirtualne srodowisko venv (odtwarzane, jesli jest uszkodzone)
rem ---------------------------------------------------------------------------
echo [4/5] Konfiguracja wirtualnego srodowiska (venv)...
if exist "venv" if not exist "venv\Scripts\python.exe" (
    set "VBAD=venv_uszkodzony_!RANDOM!"
    echo       venv jest niekompletny - odkladam go jako !VBAD! i tworze nowy...
    ren "venv" "!VBAD!"
)
if not exist "venv\Scripts\python.exe" (
    !PY! -m venv venv
    if errorlevel 1 (
        echo [BLAD] Nie udalo sie utworzyc venv.
        pause
        exit /b 1
    )
)
set "VPY=%~dp0venv\Scripts\python.exe"

rem ---------------------------------------------------------------------------
rem [5/5] Zaleznosci z requirements.txt (Docling pobiera PyTorch - to moze potrwac kilka-kilkanascie minut)
rem ---------------------------------------------------------------------------
echo [5/5] Instalacja zaleznosci z requirements.txt (Docling + PyTorch: kilka-kilkanascie minut)...
"%VPY%" -m pip install --upgrade pip
"%VPY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [BLAD] Instalacja z requirements.txt nie powiodla sie. Sprawdz polaczenie z internetem.
    pause
    exit /b 1
)

echo.
echo Kontrola bibliotek...
"%VPY%" -c "import bs4, pypdf, pypdfium2, PIL, markdown, webview, ziamath, latex2mathml; print('      OK - biblioteki podstawowe')"
if errorlevel 1 (
    echo [BLAD] Czesc bibliotek nie zaimportowala sie - uruchom Install.bat ponownie.
    pause
    exit /b 1
)
"%VPY%" -c "import docling; print('      OK - Docling')" 2>nul || echo [OSTRZEZENIE] Docling nie zaimportowal sie - analiza ukladu PDF bedzie ograniczona.

echo.
echo ============================================================================
echo   INSTALACJA ZAKONCZONA POMYSLNIE!
echo   Uruchom program: START.bat  (lub "Aquarius Codex Pro - Hybrid AI Book Translator.vbs")
echo   Analiza backupow: Backup_Analyzer.vbs  (lub Analiza.bat)
echo ============================================================================
echo.
pause
endlocal
