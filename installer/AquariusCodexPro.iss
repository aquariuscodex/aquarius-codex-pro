; =============================================================================
;  Aquarius Codex Pro v2.2.0 — instalator Windows (Inno Setup 6.1+)
;  Kompilacja: Build_Installer.bat  (lub otwórz ten plik w Inno Setup i naciśnij F9)
;  Wynik:      installer\Output\Aquarius_Codex_Pro_v.2.2.0_Setup.exe
;
;  Co robi instalator:
;   1. Kopiuje program do %LOCALAPPDATA%\Programs\Aquarius Codex Pro (bez uprawnień administratora —
;      program zapisuje backup/, pdf_out/ i konfigurację we własnym folderze).
;   2. Gdy brak Pythona 3.10–3.13, pobiera oficjalny Python 3.12 z python.org i instaluje go po cichu.
;   2b. Gdy brak Microsoft Edge WebView2 Runtime (silnik okna programu), pobiera go od Microsoftu i instaluje po cichu
;       (bez niego pywebview spada na stary silnik IE i interfejs się rozjeżdża — np. w Windows Sandbox).
;   3. Uruchamia Install.bat (venv + biblioteki: Docling/PyTorch — kilka-kilkanaście minut, wymaga internetu).
;   4. Tworzy skróty w menu Start i (opcjonalnie) na pulpicie, z ikoną programu.
;  Deinstalacja usuwa program i venv, ale ZOSTAWIA dane użytkownika (backup, pdf_out, logs, gui_config.json).
; =============================================================================

#define AppName "Aquarius Codex Pro"
#define AppVersion "2.2.0"
#define AppPublisher "jogin87 (Michał Chałupczak)"
#define AppURL "https://www.aquariuscodex.com"
#define PyVersion "3.12.10"
#define PyURL "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe"
#define WV2URL "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
#define WV2Guid "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"

[Setup]
AppId={{6C2B7E2A-4A1D-4E8B-9C3F-AC0DEC5A1800}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppUpdatesURL=https://github.com/aquariuscodex/aquarius-codex-pro
AppCopyright=© Michał Chałupczak (jogin87) — Non-Commercial License
VersionInfoVersion={#AppVersion}.0
VersionInfoProductName={#AppName}
VersionInfoDescription={#AppName} Setup
SourceDir=..
OutputDir=installer\Output
OutputBaseFilename=Aquarius_Codex_Pro_v.{#AppVersion}_Setup
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
SetupIconFile=assets\aquarius.ico
UninstallDisplayIcon={app}\AC PRO - Hybrid AI Book Translator.exe
UninstallDisplayName={#AppName} {#AppVersion}
WizardStyle=modern
WizardImageFile=installer\wizard_large_100.bmp,installer\wizard_large.bmp
WizardSmallImageFile=installer\wizard_small_100.bmp,installer\wizard_small.bmp
LicenseFile=LICENSE
Compression=lzma2/max
SolidCompression=yes
ShowLanguageDialog=yes
CloseApplications=yes
; log instalatora: %TEMP%\Setup Log RRRR-MM-DD #NNN.txt (do diagnozy)
SetupLogging=yes

[Languages]
Name: "polish";  MessagesFile: "compiler:Languages\Polish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "chinese"; MessagesFile: "compiler:Default.isl,installer\ChineseSimplified.isl"

[CustomMessages]
polish.TaskDesktop=Utwórz ikony na pulpicie
english.TaskDesktop=Create desktop icons
russian.TaskDesktop=Создать значки на рабочем столе
chinese.TaskDesktop=创建桌面快捷方式
polish.OptionalFeatures=Dodatkowe moduły (opcjonalne):
english.OptionalFeatures=Optional modules:
russian.OptionalFeatures=Дополнительные модули (необязательно):
chinese.OptionalFeatures=可选模块：
polish.TaskOptionalOCR=Zainstaluj RapidOCR — lokalny odczyt napisów na ilustracjach, 0 tokenów (~50 MB)
english.TaskOptionalOCR=Install RapidOCR — local OCR for text on illustrations, 0 tokens (~50 MB)
russian.TaskOptionalOCR=Установить RapidOCR — локальное чтение надписей на иллюстрациях, 0 токенов (~50 МБ)
chinese.TaskOptionalOCR=安装 RapidOCR —— 插图文字本地 OCR 识别，0 token（约 50 MB）
polish.Analyzer=Backup Analyzer (diagnostyka tłumaczeń)
english.Analyzer=Backup Analyzer (translation diagnostics)
russian.Analyzer=Анализатор бэкапов (диагностика переводов)
chinese.Analyzer=备份诊断器（翻译质量诊断）
polish.GuideUser=Poradnik użytkownika
english.GuideUser=User guide (Polish)
russian.GuideUser=Руководство пользователя (на польском)
chinese.GuideUser=用户指南（波兰语）
polish.GuideScen=Scenariusze użytkowania
english.GuideScen=Usage scenarios (Polish)
russian.GuideScen=Сценарии использования (на польском)
chinese.GuideScen=使用场景（波兰语）
polish.RepairLibs=Napraw biblioteki (Install.bat)
english.RepairLibs=Repair libraries (Install.bat)
russian.RepairLibs=Восстановить библиотеки (Install.bat)
chinese.RepairLibs=修复依赖库 (Install.bat)
polish.RunInstallBat=Instalacja bibliotek Pythona (Docling, PyTorch) — kilka–kilkanaście minut, nie zamykaj czarnego okna...
english.RunInstallBat=Installing Python libraries (Docling, PyTorch) — several minutes, do not close the black window...
russian.RunInstallBat=Установка библиотек Python (Docling, PyTorch) — несколько минут, не закрывайте чёрное окно...
chinese.RunInstallBat=正在安装 Python 库（Docling、PyTorch）——需要几分钟到十几分钟，请勿关闭黑色窗口...
polish.LaunchApp=Uruchom Aquarius Codex Pro
english.LaunchApp=Launch Aquarius Codex Pro
russian.LaunchApp=Запустить Aquarius Codex Pro
chinese.LaunchApp=运行 Aquarius Codex Pro
polish.PyDownload=Pobieranie Pythona {#PyVersion} (python.org)...
english.PyDownload=Downloading Python {#PyVersion} (python.org)...
russian.PyDownload=Загрузка Python {#PyVersion} (python.org)...
chinese.PyDownload=正在下载 Python {#PyVersion}（python.org）...
polish.PyInstalling=Instalowanie Pythona {#PyVersion}... (to może potrwać kilka minut — widać okno instalatora Pythona)
english.PyInstalling=Installing Python {#PyVersion}... (this may take a few minutes — the Python installer window is shown)
russian.PyInstalling=Установка Python {#PyVersion}... (это может занять несколько минут — открыто окно установщика Python)
chinese.PyInstalling=正在安装 Python {#PyVersion}...（可能需要几分钟）
polish.PyFailed=Nie udało się pobrać lub zainstalować Pythona.%n%nZainstaluj ręcznie Python 3.12 z https://www.python.org/downloads/ (zaznacz „Add Python to PATH”), a potem uruchom Install.bat w folderze programu.
english.PyFailed=Could not download or install Python.%n%nInstall Python 3.12 manually from https://www.python.org/downloads/ (tick “Add Python to PATH”), then run Install.bat in the program folder.
russian.PyFailed=Не удалось загрузить или установить Python.%n%nУстановите Python 3.12 вручную с https://www.python.org/downloads/ (отметьте «Add Python to PATH»), затем запустите Install.bat в папке программы.
chinese.PyFailed=无法下载或安装 Python。%n%n请从 https://www.python.org/downloads/ 手动安装 Python 3.12（勾选“Add Python to PATH”），然后运行程序文件夹中的 Install.bat。
polish.WV2Download=Pobieranie Microsoft Edge WebView2 (silnik okna programu)...
english.WV2Download=Downloading Microsoft Edge WebView2 (program window engine)...
russian.WV2Download=Загрузка Microsoft Edge WebView2 (движок окна программы)...
chinese.WV2Download=正在下载 Microsoft Edge WebView2（程序窗口引擎）...
polish.WV2Installing=Instalowanie Microsoft Edge WebView2... (około minuty)
english.WV2Installing=Installing Microsoft Edge WebView2... (about a minute)
russian.WV2Installing=Установка Microsoft Edge WebView2... (около минуты)
chinese.WV2Installing=正在安装 Microsoft Edge WebView2...（约一分钟）
polish.WV2Failed=Nie udało się zainstalować Microsoft Edge WebView2 — bez niego okno programu może wyglądać nieprawidłowo.%n%nPobierz „Evergreen Bootstrapper” ze strony:%nhttps://developer.microsoft.com/microsoft-edge/webview2/%ni uruchom go. Instalacja programu będzie kontynuowana.
english.WV2Failed=Could not install Microsoft Edge WebView2 — without it the program window may look broken.%n%nDownload the “Evergreen Bootstrapper” from:%nhttps://developer.microsoft.com/microsoft-edge/webview2/%nand run it. Setup will continue.
russian.WV2Failed=Не удалось установить Microsoft Edge WebView2 — без него окно программы может отображаться неправильно.%n%nСкачайте «Evergreen Bootstrapper» с:%nhttps://developer.microsoft.com/microsoft-edge/webview2/%nи запустите его. Установка продолжится.
chinese.WV2Failed=无法安装 Microsoft Edge WebView2——缺少它，程序窗口可能显示异常。%n%n请从以下网址下载 “Evergreen Bootstrapper” 并运行：%nhttps://developer.microsoft.com/microsoft-edge/webview2/%n安装将继续。
polish.KeepData=Twoje dane (backup, pdf_out, logs, gui_config.json) zostały w folderze:%n%1%n%nMożesz je usunąć ręcznie, jeśli nie są już potrzebne.
english.KeepData=Your data (backup, pdf_out, logs, gui_config.json) was kept in:%n%1%n%nYou can delete it manually if you no longer need it.
russian.KeepData=Ваши данные (backup, pdf_out, logs, gui_config.json) сохранены в папке:%n%1%n%nЕё можно удалить вручную, если она больше не нужна.
chinese.KeepData=您的数据（backup、pdf_out、logs、gui_config.json）已保留在：%n%1%n%n如不再需要，可手动删除。

[Tasks]
Name: "desktopicon"; Description: "{cm:TaskDesktop}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "optionalocr"; Description: "{cm:TaskOptionalOCR}"; GroupDescription: "{cm:OptionalFeatures}"; Flags: unchecked

[Files]
; --- program ---
Source: "aquarius_translator.py";   DestDir: "{app}"; Flags: ignoreversion
Source: "gui_launcher.py";          DestDir: "{app}"; Flags: ignoreversion
Source: "gui_analiza_launcher.py";  DestDir: "{app}"; Flags: ignoreversion
Source: "analiza_backup.py";        DestDir: "{app}"; Flags: ignoreversion
Source: "acx_online.py";            DestDir: "{app}"; Flags: ignoreversion
; --- pakiety modularne v2.0 (rdzeń, analizator, GUI + HTML/CSS/JS/i18n, próbka Quick Start) ---
Source: "acx_core\*";               DestDir: "{app}\acx_core";     Excludes: "__pycache__,*.pyc,*.pyo"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "acx_analyzer\*";           DestDir: "{app}\acx_analyzer"; Excludes: "__pycache__,*.pyc,*.pyo"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "acx_gui\*";                DestDir: "{app}\acx_gui";      Excludes: "__pycache__,*.pyc,*.pyo"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "samples\quickstart_sample_3p.pdf"; DestDir: "{app}\samples"; Flags: ignoreversion
Source: "AC PRO - Hybrid AI Book Translator.exe";   DestDir: "{app}"; Flags: ignoreversion
Source: "AC PRO - Backup Analyzer.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "AC PRO - AIOCR Translator.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "Install.bat";              DestDir: "{app}"; Flags: ignoreversion
Source: "START.bat";                DestDir: "{app}"; Flags: ignoreversion
Source: "Analiza.bat";              DestDir: "{app}"; Flags: ignoreversion
Source: "*.vbs";                    DestDir: "{app}"; Flags: ignoreversion
Source: "AC PRO - Hybrid AI Book Translator*.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "requirements.txt";         DestDir: "{app}"; Flags: ignoreversion
Source: "requirements-optional.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "models.json";              DestDir: "{app}"; Flags: ignoreversion
Source: "verified_models.json";     DestDir: "{app}"; Flags: ignoreversion
Source: "styl.css";                 DestDir: "{app}"; Flags: ignoreversion
Source: "logo.png";                 DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSE";                  DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD_PARTY_LICENSES";     DestDir: "{app}"; Flags: ignoreversion
Source: "README.md";                DestDir: "{app}"; Flags: ignoreversion
Source: "FREE_API_GUIDE_PL.md";     DestDir: "{app}"; Flags: ignoreversion
Source: "lang\int_*.txt";           DestDir: "{app}\lang";    Flags: ignoreversion
Source: "guide\guide_*.txt";        DestDir: "{app}\guide";   Flags: ignoreversion
Source: "version\version_*.txt";    DestDir: "{app}\version"; Flags: ignoreversion
Source: "docs\*.html";              DestDir: "{app}\docs";    Flags: ignoreversion
; --- wbudowany AIOCR Translator (API v1, bez tests i bez plikow prywatnych) ---
Source: "AIOCR Translator\aiocr_*.py";          DestDir: "{app}\AIOCR Translator"; Flags: ignoreversion
Source: "AIOCR Translator\image_text_GUI.py";   DestDir: "{app}\AIOCR Translator"; Flags: ignoreversion
Source: "AIOCR Translator\AC AIOCR.vbs";        DestDir: "{app}\AIOCR Translator"; Flags: ignoreversion
Source: "AIOCR Translator\aiocr_silniki.json";  DestDir: "{app}\AIOCR Translator"; Flags: ignoreversion
Source: "AIOCR Translator\aiocr_glosariusz.txt"; DestDir: "{app}\AIOCR Translator"; Flags: onlyifdoesntexist
Source: "AIOCR Translator\README.md";           DestDir: "{app}\AIOCR Translator"; Flags: ignoreversion
Source: "AIOCR Translator\LICENSE";             DestDir: "{app}\AIOCR Translator"; Flags: ignoreversion
Source: "AIOCR Translator\requirements.txt";    DestDir: "{app}\AIOCR Translator"; Flags: ignoreversion
Source: "AIOCR Translator\example_aiocr_demo.png"; DestDir: "{app}\AIOCR Translator"; Flags: ignoreversion
Source: "AIOCR Translator\AC PRO - AIOCR Translator.exe"; DestDir: "{app}\AIOCR Translator"; Flags: ignoreversion
Source: "AIOCR Translator\i18n\aiocr_*.json";  DestDir: "{app}\AIOCR Translator\i18n"; Flags: ignoreversion
Source: "AIOCR Translator\assets\aiocr_logo.png"; DestDir: "{app}\AIOCR Translator\assets"; Flags: ignoreversion
Source: "AIOCR Translator\slownik_pl\*";        DestDir: "{app}\AIOCR Translator\slownik_pl"; Flags: ignoreversion
Source: "assets\aquarius.ico";      DestDir: "{app}\assets";  Flags: ignoreversion
Source: "assets\analyzer.ico";      DestDir: "{app}\assets";  Flags: ignoreversion
Source: "assets\*_README.md";       DestDir: "{app}\assets";  Flags: ignoreversion
; --- glosariusz domyślny: nie nadpisuj, jeśli użytkownik go zmienił ---
Source: "glossary\glossary.json";        DestDir: "{app}\glossary"; Flags: onlyifdoesntexist
Source: "glossary\rules.txt";            DestDir: "{app}\glossary"; Flags: onlyifdoesntexist
Source: "glossary\prompt_template.txt";  DestDir: "{app}\glossary"; Flags: onlyifdoesntexist

[Dirs]
Name: "{app}\backup"
Name: "{app}\pdf_out"
Name: "{app}\logs"
Name: "{app}\_cache"
Name: "{app}\samples"

[Icons]
Name: "{group}\{#AppName}";            Filename: "{app}\AC PRO - Hybrid AI Book Translator.exe"; WorkingDir: "{app}"
Name: "{group}\{cm:Analyzer}";         Filename: "{app}\AC PRO - Backup Analyzer.exe"; WorkingDir: "{app}"; IconFilename: "{app}\assets\analyzer.ico"
Name: "{group}\AC PRO - AIOCR Translator"; Filename: "{app}\AC PRO - AIOCR Translator.exe"; WorkingDir: "{app}"
Name: "{group}\{cm:GuideUser}";        Filename: "{app}\docs\poradnik_uzytkownika.html"
Name: "{group}\{cm:GuideScen}";        Filename: "{app}\docs\scenariusze_uzytkowania.html"
Name: "{group}\{cm:RepairLibs}"; Filename: "{app}\Install.bat"; WorkingDir: "{app}"
Name: "{group}\aquariuscodex.com";     Filename: "{#AppURL}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\{#AppName}";      Filename: "{app}\AC PRO - Hybrid AI Book Translator.exe"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{userdesktop}\{#AppName} - Backup Analyzer"; Filename: "{app}\AC PRO - Backup Analyzer.exe"; WorkingDir: "{app}"; IconFilename: "{app}\assets\analyzer.ico"; Tasks: desktopicon
Name: "{userdesktop}\AC PRO - AIOCR Translator"; Filename: "{app}\AC PRO - AIOCR Translator.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Install.bat"; Parameters: "/optional /fromsetup"; WorkingDir: "{app}"; StatusMsg: "{cm:RunInstallBat}"; Flags: shellexec waituntilterminated; Tasks: optionalocr
Filename: "{app}\Install.bat"; Parameters: "/nooptional /fromsetup"; WorkingDir: "{app}"; StatusMsg: "{cm:RunInstallBat}"; Flags: shellexec waituntilterminated; Tasks: not optionalocr
Filename: "{app}\AC PRO - Hybrid AI Book Translator.exe"; WorkingDir: "{app}"; Description: "{cm:LaunchApp}"; Flags: postinstall nowait skipifsilent

[InstallDelete]
; v2.2.0: launchery zmieniły nazwy na „AC PRO - …” — przy aktualizacji usuń stare pliki, żeby nie zostały dwa zestawy
Type: files; Name: "{app}\Aquarius Codex Pro.exe"
Type: files; Name: "{app}\Aquarius Codex Pro - Backup Analyzer.exe"
Type: files; Name: "{app}\Aquarius Codex Pro - Hybrid AI Book Translator.vbs"
Type: files; Name: "{app}\Aquarius Codex Pro - Hybrid AI Book Translator.bat"
Type: files; Name: "{app}\Aquarius Codex Pro - Hybrid AI Book Translator GUI.bat"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\venv"
Type: filesandordirs; Name: "{app}\venv_uszkodzony_*"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\_cache"
Type: filesandordirs; Name: "{app}\acx_core"
Type: filesandordirs; Name: "{app}\acx_analyzer"
Type: filesandordirs; Name: "{app}\acx_gui"
Type: filesandordirs; Name: "{app}\AIOCR Translator\__pycache__"
Type: files; Name: "{app}\AIOCR Translator\aiocr_*.py"
Type: files; Name: "{app}\AIOCR Translator\image_text_GUI.py"
Type: files; Name: "{app}\AIOCR Translator\AC AIOCR.vbs"
Type: files; Name: "{app}\AIOCR Translator\aiocr_silniki.json"
Type: files; Name: "{app}\AIOCR Translator\README.md"
Type: files; Name: "{app}\AIOCR Translator\LICENSE"
Type: files; Name: "{app}\AIOCR Translator\requirements.txt"
Type: files; Name: "{app}\AIOCR Translator\example_aiocr_demo.png"
Type: filesandordirs; Name: "{app}\AIOCR Translator\slownik_pl"
Type: filesandordirs; Name: "{app}\AIOCR Translator\i18n"
Type: filesandordirs; Name: "{app}\AIOCR Translator\assets"
Type: dirifempty; Name: "{app}\AIOCR Translator"

[Code]
var
  DownloadPage: TDownloadWizardPage;
  PyExe: string;
  WV2Codes: string;

function SetEnvironmentVariable(lpName, lpValue: string): Boolean;
  external 'SetEnvironmentVariableW@kernel32.dll stdcall';

{ Python 3.10–3.13 z rejestru (instalacje z python.org: HKCU = dla użytkownika, HKLM = dla wszystkich) }
function PythonFromRegistry(RootKey: Integer; Ver: string; var Exe: string): Boolean;
var
  P: string;
begin
  Result := False;
  if RegQueryStringValue(RootKey, 'Software\Python\PythonCore\' + Ver + '\InstallPath', 'ExecutablePath', P) and FileExists(P) then begin
    Exe := P; Result := True; exit;
  end;
  if RegQueryStringValue(RootKey, 'Software\Python\PythonCore\' + Ver + '\InstallPath', '', P) then begin
    P := AddBackslash(P) + 'python.exe';
    if FileExists(P) then begin Exe := P; Result := True; end;
  end;
end;

function FindPython(var Exe: string): Boolean;
var
  Vers: array[0..3] of string;
  I: Integer;
begin
  Result := False;
  Vers[0] := '3.12'; Vers[1] := '3.13'; Vers[2] := '3.11'; Vers[3] := '3.10';
  for I := 0 to 3 do begin
    if PythonFromRegistry(HKCU, Vers[I], Exe) then begin Result := True; exit; end;
    if PythonFromRegistry(HKLM64, Vers[I], Exe) then begin Result := True; exit; end;
    if PythonFromRegistry(HKLM32, Vers[I], Exe) then begin Result := True; exit; end;
  end;
  { instalacja domyślna bez wpisu w rejestrze }
  Exe := ExpandConstant('{localappdata}\Programs\Python\Python312\python.exe');
  Result := FileExists(Exe);
  if not Result then Exe := '';
end;

{ Python 3.10–3.13 dostępny już w PATH (np. ze Sklepu Microsoft) — wtedy nic nie pobieramy }
function PythonInPath: Boolean;
var
  ResultCode: Integer;
begin
  Result := Exec(ExpandConstant('{cmd}'),
    '/c python -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] < (3,14) else 1)"',
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0);
end;

{ Install.bat szuka „python” w PATH — dopisujemy znalezionego Pythona do PATH procesu instalatora (dziedziczy go Install.bat) }
procedure ExposePython;
var
  Dir: string;
begin
  if PyExe = '' then exit;
  Dir := ExtractFileDir(PyExe);
  SetEnvironmentVariable('PATH', Dir + ';' + Dir + '\Scripts;' + GetEnv('PATH'));
end;

procedure InitializeWizard;
begin
  DownloadPage := CreateDownloadPage(SetupMessage(msgWizardPreparing), CustomMessage('PyDownload'), nil);
end;

{ Microsoft Edge WebView2 Runtime — wpis „pv” w EdgeUpdate (dla komputera: 32-bitowy widok rejestru; dla użytkownika: HKCU) }
function WV2FromKey(RootKey: Integer; SubKey: string): Boolean;
var
  V: string;
begin
  Result := RegQueryStringValue(RootKey, SubKey + '\Microsoft\EdgeUpdate\Clients\{#WV2Guid}', 'pv', V)
            and (V <> '') and (V <> '0.0.0.0');
end;

function WebView2Installed: Boolean;
begin
  Result := WV2FromKey(HKLM32, 'SOFTWARE') or WV2FromKey(HKLM64, 'SOFTWARE') or WV2FromKey(HKCU, 'Software');
end;

function InstallWebView2: Boolean;
var
  ResultCode: Integer;
begin
  Result := False;
  DownloadPage.Clear;
  DownloadPage.SetText(CustomMessage('WV2Download'), '');
  DownloadPage.Add('{#WV2URL}', 'MicrosoftEdgeWebview2Setup.exe', '');
  DownloadPage.Show;
  try
    try
      DownloadPage.Download;
      DownloadPage.SetText(CustomMessage('WV2Installing'), '');
      DownloadPage.SetProgress(100, 100);
      { 1) bez uprawnień administratora bootstrapper instaluje WebView2 dla bieżącego użytkownika }
      Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install', '',
           SW_HIDE, ewWaitUntilTerminated, ResultCode);
      WV2Codes := Format('user=0x%.8x', [ResultCode]);
      Log('WebView2 per-user exit code: ' + WV2Codes);
      { 2) gdy się nie udało — instalacja dla całego komputera (jedno okno UAC „Tak/Nie”) }
      if not WebView2Installed then begin
        if not ShellExec('runas', ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install', '',
                         SW_HIDE, ewWaitUntilTerminated, ResultCode) then
          Log('WebView2 elevated run failed to start');
        WV2Codes := WV2Codes + Format(', admin=0x%.8x', [ResultCode]);
        Log('WebView2 elevated exit code: ' + WV2Codes);
      end;
      Result := WebView2Installed;
    except
      WV2Codes := 'download/run error: ' + GetExceptionMessage;
      Log('WebView2 download/install error: ' + GetExceptionMessage);
    end;
  finally
    DownloadPage.Hide;
  end;
end;

function InstallPython: Boolean;
var
  ResultCode: Integer;
begin
  Result := False;
  DownloadPage.Clear;
  DownloadPage.SetText(CustomMessage('PyDownload'), '');
  DownloadPage.Add('{#PyURL}', 'python-{#PyVersion}-amd64.exe', '');
  DownloadPage.Show;
  try
    try
      DownloadPage.Download;
      DownloadPage.SetText(CustomMessage('PyInstalling'), '');
      DownloadPage.SetProgress(100, 100);
      if Exec(ExpandConstant('{tmp}\python-{#PyVersion}-amd64.exe'),
              '/passive InstallAllUsers=0 InstallLauncherAllUsers=0 PrependPath=1 Include_launcher=1 Include_test=0 Include_doc=0 Shortcuts=0 ' +
              '/log "' + ExpandConstant('{tmp}\python-install.log') + '"',
              '', SW_SHOW, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0) then
        Result := FindPython(PyExe);
    except
      Log('Python download/install error: ' + GetExceptionMessage);
    end;
  finally
    DownloadPage.Hide;
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpReady then begin
    if not WebView2Installed then begin
      if not InstallWebView2 then
        SuppressibleMsgBox(CustomMessage('WV2Failed') + #13#10#13#10 + '[' + WV2Codes + ']', mbInformation, MB_OK, IDOK);
    end;
    if (not FindPython(PyExe)) and (not PythonInPath) then begin
      if not InstallPython then begin
        PyExe := '';
        SuppressibleMsgBox(CustomMessage('PyFailed'), mbError, MB_OK, IDOK);
        { instalacja programu idzie dalej — użytkownik doinstaluje Pythona i uruchomi Install.bat }
      end;
    end;
    ExposePython;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and DirExists(ExpandConstant('{app}')) then
    MsgBox(FmtMessage(CustomMessage('KeepData'), [ExpandConstant('{app}')]), mbInformation, MB_OK);
end;
