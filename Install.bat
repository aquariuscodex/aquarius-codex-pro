@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ============================================================================
echo   HYBRID AI BOOK TRANSLATOR ^| AQUARIUS CODEX PRO v2.2.0 - INSTALATOR (Win)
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
rem venv jest uszkodzony, gdy brak python.exe albo interpreter nie startuje (np. usuniety/przeniesiony Python bazowy)
set "VBROKEN=0"
if exist "venv" if not exist "venv\Scripts\python.exe" set "VBROKEN=1"
if exist "venv\Scripts\python.exe" (
    "venv\Scripts\python.exe" -c "import sys" >nul 2>&1
    if errorlevel 1 set "VBROKEN=1"
)
if "!VBROKEN!"=="1" (
    set "VBAD=venv_uszkodzony_!RANDOM!"
    echo       venv jest uszkodzony ^(brak lub niedzialajacy python.exe^) - odkladam go jako !VBAD! i tworze nowy...
    ren "venv" "!VBAD!"
    if exist "venv" (
        echo [BLAD] Nie udalo sie odlozyc folderu venv - zamknij program Aquarius Codex Pro i uruchom Install.bat ponownie.
        pause
        exit /b 1
    )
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
"%VPY%" -c "import PIL, bs4" >nul 2>&1
if errorlevel 1 (
    echo       venv niekompletny ^(brak bibliotek PIL / bs4^) - zostana zainstalowane w kroku 5.
) else (
    echo       OK - venv dziala ^(PIL, bs4^); krok 5 sprawdzi i uzupelni pozostale biblioteki.
)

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

rem ---------------------------------------------------------------------------
rem Pakiety opcjonalne (requirements-optional.txt) - program dziala bez nich.
rem Install.bat /optional = instaluj bez pytania, Install.bat /nooptional = pomin bez pytania.
rem Instalator wywoluje: Install.bat /optional /fromsetup  lub  Install.bat /nooptional /fromsetup
rem ---------------------------------------------------------------------------
echo.
set "OPT=ASK"
if /i "%~1"=="/optional" set "OPT=T"
if /i "%~1"=="/nooptional" set "OPT=N"
if not exist "requirements-optional.txt" set "OPT=N"
if "!OPT!"=="ASK" (
    echo Pakiety opcjonalne: RapidOCR - lokalny OCR napisow na ilustracjach, przycisk "RapidOCR" ^(ok. 50 MB^).
    choice /c TN /t 30 /d N /m "Zainstalowac pakiety opcjonalne? T = tak, N = nie (domyslnie N po 30 s)"
    if errorlevel 2 (set "OPT=N") else (set "OPT=T")
)
if "!OPT!"=="T" (
    "%VPY%" -m pip install -r requirements-optional.txt
    if errorlevel 1 (
        echo [OSTRZEZENIE] Pakiety opcjonalne nie zainstalowaly sie - program dziala bez nich ^(bez przycisku RapidOCR^).
    ) else (
        echo       OK - pakiety opcjonalne zainstalowane.
    )
) else (
    echo       Pominieto pakiety opcjonalne. Pozniej: venv\Scripts\python.exe -m pip install -r requirements-optional.txt
)

echo.
echo ============================================================================
echo   INSTALACJA ZAKONCZONA POMYSLNIE!
echo   Uruchom program: "AC PRO - Hybrid AI Book Translator.exe"  (lub START.bat)
echo   Analiza backupow: "AC PRO - Backup Analyzer.exe"  (lub Analiza.bat)
echo ============================================================================
echo.
rem Wywolanie z instalatora (drugi parametr /fromsetup): okno zamyka sie samo po 10 s, zeby instalacja mogla sie zakonczyc.
rem Przy recznym uruchomieniu okno czeka na klawisz, jak dotad. Pauzy przy bledach zostaja w obu przypadkach.
if /i "%~2"=="/fromsetup" (
    echo   To okno zamknie sie samo za 10 sekund...
    timeout /t 10 >nul
) else (
    pause
)
endlocal
