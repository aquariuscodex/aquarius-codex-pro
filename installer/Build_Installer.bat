@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
cd /d "%~dp0"
rem ============================================================================
rem  Aquarius Codex Pro - budowanie instalatora Setup.exe (Inno Setup 6.1+ / 7)
rem  Darmowe Inno Setup: https://jrsoftware.org/isdl.php
rem ============================================================================
set "ISCC="

rem 1) ISCC w PATH
for %%X in (ISCC.exe) do if not "%%~$PATH:X"=="" set "ISCC=%%~$PATH:X"

rem 2) typowe foldery: Inno Setup 5/6/7 w Program Files, Program Files (x86), AppData
if not defined ISCC (
  for %%R in ("%ProgramFiles(x86)%" "%ProgramFiles%" "%LOCALAPPDATA%\Programs") do (
    if not defined ISCC (
      for /d %%D in ("%%~R\Inno Setup*") do (
        if exist "%%~D\ISCC.exe" set "ISCC=%%~D\ISCC.exe"
      )
    )
  )
)

rem 3) rejestr (wpis deinstalatora Inno Setup)
if not defined ISCC (
  for %%K in (
    "HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 6_is1"
    "HKLM\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 6_is1"
    "HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 6_is1"
    "HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 7_is1"
    "HKLM\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 7_is1"
    "HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 7_is1"
  ) do (
    if not defined ISCC (
      for /f "tokens=2,*" %%A in ('reg query %%K /v InstallLocation 2^>nul ^| find "InstallLocation"') do (
        if exist "%%~BISCC.exe" set "ISCC=%%~BISCC.exe"
        if exist "%%~B\ISCC.exe" set "ISCC=%%~B\ISCC.exe"
      )
    )
  )
)

if not defined ISCC (
  echo [BLAD] Nie znaleziono kompilatora Inno Setup ^(ISCC.exe^).
  echo        Zainstaluj: https://jrsoftware.org/isdl.php
  echo        albo otworz AquariusCodexPro.iss w Inno Setup i nacisnij F9.
  pause
  exit /b 1
)
echo Kompilator: "!ISCC!"
if not exist "..\AC PRO - Hybrid AI Book Translator.exe" (
  echo [BLAD] Brak "AC PRO - Hybrid AI Book Translator.exe" w folderze programu.
  pause
  exit /b 1
)
if not exist "..\samples\quickstart_sample_3p.pdf" (
  python -c "import sys; sys.path.insert(0, '..'); from acx_core.quickstart import ensure_quickstart_sample; ensure_quickstart_sample()" >nul 2>&1
)
echo Kompiluje instalator...
"!ISCC!" "AquariusCodexPro.iss"
if errorlevel 1 (
  echo [BLAD] Kompilacja nie powiodla sie - sprawdz komunikaty powyzej.
  pause
  exit /b 1
)
echo.
echo GOTOWE: installer\Output\Aquarius_Codex_Pro_v.2.2.0_Setup.exe
explorer "%~dp0Output"
pause
