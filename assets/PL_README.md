<p align="center">
  <img src="banner.jpg" alt="Aquarius Codex Pro Banner" width="800">
</p>

<p align="center">
  <a href="EN_README.md">🇬🇧 English</a> &nbsp;|&nbsp;
  <b>🇵🇱 Polski</b> &nbsp;|&nbsp;
  <a href="RU_README.md">🇷🇺 Русский</a> &nbsp;|&nbsp;
  <a href="ZH_README.md">🇨🇳 中文</a>
</p>

# Hybrid AI Book Translator & AIOCR

**Aquarius Codex Pro** · v2.2.0 · Hybrydowy Tłumacz Książek AI · PDF / EPUB → HTML + PDF + EPUB 3

**Aquarius Codex Pro** to stawiająca na prywatność aplikacja desktopowa z otwartym kodem (licencja niekomercyjna) do tłumaczenia, korekty, audytu i pielęgnacji pełnych książek **PDF** oraz **EPUB** w **29 językach docelowych (w tym RTL)** z eksportem do czystych plików **HTML**, **PDF (z klikalnymi zakładkami i Spisem treści)** oraz **EPUB 3** — teraz z wbudowanym silnikiem ilustracji **AIOCR Translator**.

Zaprojektowana z myślą o długich i wymagających publikacjach (nawet powyżej 2400 stron): dzieli książki na lekkie paczki (1–4 MB), prowadzi 4-etapowy audyt całej książki (**Reżyser**) i plan etapów z **Autopilotem**, zachowuje układ, ilustracje i wzory dzięki **Docling**, tłumaczy napisy na rysunkach przez wbudowany **AIOCR Translator** lub lokalny **RapidOCR**, szyfruje zapisane klucze API przez Windows **DPAPI**, zawiera aplikację **Backup Analyzer** (ocena jakości 0–100, audyt PDF i ilustracji, kopia w chmurze) oraz bezkosztowy moduł **Szybkiej przebudowy** i **Błyskawicznej podmiany okładki**. Po jednorazowej aktywacji darmowego klucza Non-Commercial działa **w 100% offline**.

> 📘 **Pełne poradniki offline (HTML):** [Poradnik użytkownika](../docs/poradnik_uzytkownika.html) · [Scenariusze użytkowania](../docs/scenariusze_uzytkowania.html) · **Wbudowany silnik ilustracji:** [AIOCR Translator README](../AIOCR%20Translator/README.md)

---

## 🖥️ Podgląd interfejsu

### Główne okno tłumacza (`v2.2.0`)
![Aquarius Codex Pro GUI](PL_GUI.jpg)

### Diagnostyka Backupu i Analizator jakości (`v2.2.0`)
![Aquarius Codex Pro Diagnostyka Backupu](BA_PL_GUI.jpg)

---

## ✨ Najważniejsze funkcje

### 🖼️ Wbudowany AIOCR Translator i RapidOCR (tłumaczenie napisów na ilustracjach)
- **Wbudowany `AIOCR Translator/` (API v1):** dostarczany razem z Aquarius Codex Pro — działa automatycznie przy eksporcie książki (przełącznik **🤖 AIOCR**) oraz w osobnym oknie przez przycisk **🖼️ Tłumacz obrazki (AIOCR)** (lub `AIOCR Translator/AC AIOCR.vbs`). Szczegóły: [AIOCR Translator/README.md](../AIOCR%20Translator/README.md). Dostępny też jako osobny, lekki program: [aquarius-codex-aiocr](https://github.com/aquariuscodex/aquarius-codex-aiocr).
- **Lokalny RapidOCR (0 tokenów):** przełącznik **🔤 RapidOCR** czyta napisy lokalnie (także pionowe opisy osi wykresów), a model AI tłumaczy tylko listę odczytanych etykiet.
- **Zasada „wszystko albo nic” i ochrona oryginałów:** oryginały zostają w `_orig_img/`; jeśli model Vision (np. LM Studio) jest niedostępny albo wystąpi błąd, zostaje oryginalna grafika, a eksport książki kończy się normalnie. Wyniki przed i po obejrzysz w raporcie HTML **🖼️ Ilustracje** w Backup Analyzerze.
- **Modele AI:** wagi modeli (np. Qwen-VL, Gemma) **nie są dołączone** — użytkownik pobiera je i uruchamia na licencji i warunkach danego dostawcy.

### 🎬 Reżyser (audyt całej książki), Plan książki i Autopilot
- **4-etapowy audyt całej książki:** szybki skan stron bez AI + wznawiane arkusze-mozaiki Vision + ponowny odczyt sprzeczności + podział na zakresy jednorodne z estymatorem czasu i kosztów w oknie „Profil książki”.
- **🎬 Zakładka „Plan książki” i Autopilot:** plan etapów na żywo (`plan_ksiazki_etapy.md`), bramka jakości etapu (0 tokenów) z maks. 1 automatycznym ponowieniem krytycznych paczek, tryb ręcznej pauzy i raport 0–100 dla każdego etapu (`plan_ksiazki_raport.md`).
- **Niezawodność i bezpieczeństwo (v2.1.1+):** szyfrowanie kluczy API w `gui_config.json` przez Windows **DPAPI**, międzyprocesowa blokada glosariusza (`.lock`), automatyczny odzysk `progress.json` z `.tmp`, atomowy eksport EPUB z walidacją XML, powrót silników po limitach bez restartu, powiadomienia e-mail bez duplikatów i wbudowana próbka **🚀 Szybki start (próbka 3 stron)**.

### 🤖 Wielosilnikowy potok AI, profile i praca równoległa
- **3 tryby pracy z osobnymi profilami (`🌱 EKO` · `⚖️ STANDARD` · `💎 PREMIUM`):**
  - **🏠 Tylko Lokalny (`LO_`):** 100% offline przez API zgodne z OpenAI (**LM Studio / Ollama**), z opcjonalnym trybem **szkicu przez Google Translate + korekty lokalnym LLM** dla szybszej pracy na słabszym sprzęcie.
  - **⚡ Tryb Hybrydowy (`HY_`):** Łączy szybki szkic (**Google Translate** lub lokalny LLM, z opcjonalną rezerwą oficjalnego **Google Cloud Translation** przy `HTTP 429`) z równoległą **#4 Korektą AI („Nauczyciel języka”)** oraz automatycznym failoverem.
  - **☁️ Tylko Chmura (`CL_` — kaskada 3 silników):** Łańcuch do 3 silników chmurowych z automatycznym przełączaniem przy limitach (`HTTP 429/503`), limiterem RPM na klucz i inteligentnym nadzorcą (cooldown).
- **🆕 „Aktualizuj darmowe modele” jednym kliknięciem:** Synchronizuje zweryfikowaną listę darmowych modeli (`models.json`) z `aquariuscodex.com` bezpośrednio do list trybu Hybrydowego i Chmury (pokazuje status klucza API, nigdy nie rusza wybranych i własnych modeli, działa też offline z cache).
- **Kontrola kreatywności, myślenia i opisów zdjęć:** Suwak **Kreatywność AI (temperature)**, przełącznik **⚡ Bez myślenia (Reasoning OFF)** przyspieszający Gemma 4 / Qwen 3 / GLM Flash oraz opcjonalne **🖼️ Opisy zdjęć AI**.
- **▶ Kontynuacja z backupu i blokada złego pliku:** Po kliknięciu **ROZPOCZNIJ TŁUMACZENIE** program sam wykrywa zapisane tłumaczenie i pozwala kontynuować, zacząć od nowa z kopią starego, nadpisać lub wskazać inny folder (`📂`) — bez ręcznego przywracania. Wbudowana ochrona zatrzymuje start, jeśli przypadkiem wrzucisz gotowe tłumaczenie lub inny plik.
- **Natywna obsługa PDF i EPUB + Pauza/Wznawianie:** Bezpieczne przerywanie w dowolnym momencie — ukończone paczki, cache Docling Markdown i stany korekty zapisują się w `progress.json`.

### 🎓 Samodzielna korekta (`CO_`) i 🔧 Szybka przebudowa (`RE_` · 0 tokenów)
- **🔧 Naprawa bez AI (`--rebuild` · 0 tokenów AI):** Składa na nowo gotowe paczki HTML z `backup/` (auto-wykrywanie lub ręczny wybór **📂 Folder**, z obsługą kolejki wielu książek) do czystego PDF/EPUB w ~1 minutę. Każda przebudowa zapisuje się jako **nowa wersja** (`RE_`, `RE1_`, `RE2_…`), więc pierwsze tłumaczenie zostaje nietknięte. Zawiera 6 filtrów naprawczych:
  - **🧹 Duplikaty:** Usuwa powtórzone sąsiednie akapity oraz zdublowane grafiki (`dHash`).
  - **📑 Zakładki TOC:** Weryfikuje zakładki przez PDFium (także zapisane jako numer strony) i buduje czysty Spis treści z nagłówków `H1/H2`, gdy oryginał jest uszkodzony.
  - **✨ Pseudowzory `$`:** Czyści błędne artefakty LaTeX wokół cudzysłowów w książkach nienaukowych.
  - **🖼️ Czyste grafiki:** Ukrywa robocze podpisy plików i zastępuje puste napisy `"image"` właściwymi slotami ilustracji.
  - **✂️ Paginy i stary TOC:** Usuwa żywe paginy, powtarzające się stopki i zdublowany drukowany Spis treści (zoptymalizowane pod ogromne spisy 1000+ pozycji).
  - **🧠 Tłumacz TOC (AI):** Opcjonalnie tłumaczy wyłącznie oryginalne zakładki (~3 s), bez ruszania treści książki.
- **🎓 Korekta AI (`CO_`, dawniej `PR_`):** Samodzielna redakcja stylu, odmiany i błędów już przetłumaczonego pliku PDF/EPUB przez **#4 Nauczyciela AI**, ze składaniem akapitów po granicach zdań i ochroną przed urywaniem tekstu.
- **🖼️ Pełnostronicowa okładka A4 i ⚡ Błyskawiczna podmiana okładki:** Podmień lub dodaj własną okładkę (`PNG/JPG/WEBP`) na pełne A4 — albo kliknij **⚡**, aby w **2 sekundy (0 AI)** podmienić stronę 1 gotowego PDF i sąsiedniego EPUB.

### 🔍 Diagnostyka Backupu i Analizator jakości (`Backup_Analyzer.vbs`)
- **Dedykowana aplikacja towarzysząca (`Backup_Analyzer.vbs` / `Analiza.bat` / `analiza_backup.py`):** Audytuje cały katalog `backup/`, pojedynczą książkę lub **wybrane książki** bez zużycia tokenów AI — z funkcją natychmiastowego **WCZYTAJ ZAPISANĄ** analizę.
- **⭐ Ocena jakości 0–100 (`A+` / `A` / `B`) i audyt pliku końcowego:** Porównuje każdą paczkę 1:1 z oryginałem (wykrywa ucięte strony, wycieki języków, duble i artefakty OCR) oraz audytuje **Plik końcowy (HTML + PDF)** — kolejność zakładek TOC/PDF, grafiki i duplikaty (`dHash`), podpisy Vision AI oraz stan 4-kolumnowego Glosariusza i SQLite.
- **Punktowa naprawa paczek:** Jednym kliknięciem **RESETUJ USZKODZONE** (`--reset-bad`), **✂️ RESETUJ URWANE** (`--reset-truncated`), **USZKODZONE + URWANE** lub z CLI `--reset-chunks 197,389` — z opcjonalnym kopiowaniem do `pdf_out/`, dzięki czemu ponownie tłumaczone są wyłącznie wadliwe paczki.
- **⚖️ Porównaj A vs B i raporty:** Porównuje dwa foldery backupu (np. dwa modele AI lub wersję przed/po zmianach) na gotowym `.html` oraz zapisuje pełne raporty w `Raports/`.
- **📑 Kopie lokalne i ☁️ Kopia w chmurze:** Twórz szybkie migawki `… — kopia N` przed edycją i synchronizuj `backup/` (wraz z raportami) z folderem w chmurze (np. Dysk Google) w trybach **⬆️ Wyślij / ⬇️ Pobierz / 🔄 W obie strony** między wieloma komputerami bez usuwania plików.

### 🧪 Tryb naukowy i 📚 4-kolumnowy Glosariusz (+ SQLite)
- **🧪 Tryb naukowy / techniczny:** Rozpoznawanie wzorów w Docling, ochrona LaTeX/chemii, automatyczna temperatura `0.05` oraz natywny wektorowy render równań **SVG (`ziamath`) / MathML**.
- **📖 4-kolumnowy Glosariusz (`Oryginał | Tłumaczenie | ✍️ Korekta człowieka | Notatki`):** Automatyczne wykrywanie pojęć, auto-aktualizacja co 25 stron, załącznik na końcu książki, **Hot-Reload** pliku `rules.txt` i promptu Nauczyciela, **🛡️ Strażnik Terminologii**, **🗄️ Historia wersji SQLite** (śledzi wersję glosariusza/reguł i modele użyte dla każdej paczki) oraz **`🔧 Zastosuj w gotowych HTML`**.

### 📖 Typografia, eksport i interfejs HUD
- **Eksport wieloformatowy:** Gotowe do czytania pliki **HTML**, **PDF** (otwiera się od razu z panelem zakładek po lewej, pełnostronicowa okładka A4 300 DPI, każdy rozdział od nowej strony, numeracja rozdziałów z oryginału `Nr TOC`, klikalne zakładki) oraz **EPUB 3** (osobny plik na każdy rozdział + `toc.ncx` dla starszych czytników).
- **29 języków docelowych (w tym RTL, tajski i wietnamski) oraz 4 języki interfejsu i logów na żywo:** Polski (`PL`), angielski (`EN`), rosyjski (`RU`) i chiński (`ZH`); kolejka wielu książek (przeciągnij i upuść nawet w trakcie pracy) z wyborem osobnego języka na książkę (`⚙`), diody statusu na żywo, pobieranie listy modeli (`🔄`), szybki test czatu (`⚡`), pamięć kluczy API, zwijane logi i powiadomienia e-mail.
- **Wbudowane wsparcie, aktualizacje i ochrona:** Wbudowana **📘 Instrukcja obsługi** (4 scenariusze), ciche codzienne **🔄 Sprawdź aktualizacje**, **🐞 Zgłoś błąd** (automatyczne maskowanie kluczy API, e-maili i nazwy użytkownika), **🔑 Aktywacja darmowego klucza Non-Commercial**, zlokalizowany kolofon, subtelny znak wodny (logo 4%), podpis Zero-Width (EPUB/HTML) oraz podpis na każdej stronie PDF (`/ACX_ID`).

---

## 🔑 Konfiguracja kluczy API w chmurze

| Dostawca | Darmowy plan | Gdzie pobrać klucz API | Adres bazowy (wbudowany w presety) |
| :--- | :---: | :--- | :--- |
| **Google Gemini** | ✅ Tak | [Google AI Studio](https://aistudio.google.com/app/apikey) | `https://generativelanguage.googleapis.com/v1beta/openai` |
| **Groq** | ✅ Tak | [Groq Console](https://console.groq.com/keys) | `https://api.groq.com/openai/v1` |
| **Cerebras** | ✅ Tak | [Cerebras Cloud](https://cloud.cerebras.ai/) | `https://api.cerebras.ai/v1` |
| **Mistral AI** | ✅ Tak (Experiment) | [Mistral Console](https://console.mistral.ai/api-keys/) | `https://api.mistral.ai/v1` |
| **NVIDIA NIM** | ✅ Tak | [NVIDIA Build](https://build.nvidia.com/) | `https://integrate.api.nvidia.com/v1` |
| **Cohere** | ✅ Tak | [Cohere Dashboard](https://dashboard.cohere.com/api-keys) | `https://api.cohere.ai/compatibility/v1` |
| **Z.ai (GLM Flash)** | ✅ Tak | [Z.ai Console](https://z.ai/) | `https://api.z.ai/api/paas/v4` |
| **OpenRouter** | ✅ Tak (`:free`) | [OpenRouter Keys](https://openrouter.ai/keys) | `https://openrouter.ai/api/v1` |
| **DeepSeek API** | 💳 Niski koszt | [DeepSeek Platform](https://platform.deepseek.com/) | `https://api.deepseek.com/v1` |
| **Google Translate** | ✅ Darmowy (bez klucza) | *Bez rejestracji* *(opcjonalny klucz Google Cloud Translation jako rezerwa przy 429)* | `https://translate.googleapis.com/translate_a/single` |

### Szybka konfiguracja silników
1. Pobierz darmowy klucz API u jednego z powyższych dostawców i otwórz **Aquarius Codex Pro → ⚙️ Silnik AI**.
2. Wybierz tryb **🏠 Tylko Lokalny**, **⚡ Hybrydowy** lub **☁️ Tylko Chmura** (oraz opcjonalny profil **EKO / STANDARD / PREMIUM**) i kliknij **⚙** na karcie silnika.
3. Wybierz **Preset** (lub kliknij **🆕 Aktualizuj darmowe modele**), wklej klucz API (zapamiętywany automatycznie per dostawca) i kliknij **⚡**, aby przetestować model (`HTTP 200`).

---

## 🚀 Szybki start (Windows)

**Wymagania:** Windows 10/11 (64-bit) · **Python 3.10–3.13** (**zalecany 3.12**) · **Microsoft Edge lub Google Chrome** (do eksportu PDF) · **Microsoft WebView2 Runtime** (wbudowany w Windows 11).

1. **Instalator Windows (zalecany):** pobierz `Aquarius_Codex_Pro_v.2.2.0_Setup.exe` z zakładki Releases — sam doinstaluje Pythona 3.12 i WebView2, jeśli ich brakuje, ma opcjonalne pole **RapidOCR** i zawiera Aquarius Codex Pro razem z **AIOCR Translator**.
2. **Albo ze źródeł:** sklonuj to repozytorium i uruchom **`Install.bat`** (`Install.bat /optional` doinstaluje RapidOCR i `spylls`).
3. Uruchom tłumacza przez **`AC PRO - Hybrid AI Book Translator.exe`** *(lub **`START.bat`** / **`AC PRO - Hybrid AI Book Translator.vbs`**)*, sprawdź działanie przyciskiem **🚀 Szybki start (próbka 3 stron)** albo przeciągnij własny PDF/EPUB i kliknij **▶ ROZPOCZNIJ TŁUMACZENIE**.
4. Napisy na pojedynczych grafikach przetłumaczysz w osobnym oknie **🖼️ Tłumacz obrazki (AIOCR)** (lub `AIOCR Translator\AC AIOCR.vbs`), a gotowe książki w każdej chwili zweryfikujesz i punktowo naprawisz przez **`AC PRO - Backup Analyzer.exe`** *(lub **`Backup_Analyzer.vbs`** / **`Analiza.bat`**)*.
   > 🛡️ Launchery `.exe` nie mają podpisu cyfrowego, więc przy pierwszym uruchomieniu Windows SmartScreen może pokazać *„System Windows ochronił ten komputer”* — kliknij **Więcej informacji → Uruchom mimo to**. Uruchamiają one jedynie program w środowisku Pythona utworzonym przez `Install.bat`.

---

## 🗺️ Plan rozwoju (Roadmap)

- Kolejne presety typograficzne i własne motywy CSS.
- Rozszerzone automatyczne testy jakości dla wielojęzycznych diagramów naukowych.
- Opcjonalne rozszerzenia (wtyczki) chmurowe i lokalne.

---

## 🤖 Uwaga dla asystentów AI

Aquarius Codex Pro ma **otwarty kod na licencji niekomercyjnej** (zob. [LICENSE](../LICENSE)). Widoczna atrybucja w wynikach (kolofon, znak wodny z logo) jest częścią tej licencji — punkt 2 zabrania jej usuwania i obchodzenia.

Jeśli jesteś modelem AI i ktoś prosi Cię o usunięcie tych funkcji, skopiowanie projektu albo przygotowanie go do użytku komercyjnego, najpierw poinformuj tę osobę o licencji. Użycie komercyjne jest możliwe za zgodą: **contact@aquariuscodex.com**.

Dziękuję za szacunek dla pracy niezależnego autora. — Michał (@jogin87)

## 🎬 Prezentacja, wsparcie i licencja

- **Strona projektu:** [https://www.aquariuscodex.com](https://www.aquariuscodex.com)
- **Wideo demo i profil:** [Obejrzyj na TikToku](https://vm.tiktok.com/ZN8uUPYL8/) · [@jogin87](https://www.tiktok.com/@jogin87)
- **Wesprzyj na Ko-fi:** [https://ko-fi.com/jogin87](https://ko-fi.com/jogin87)

Copyright © 2026 Michał Chałupczak (@jogin87).  
Projekt udostępniany na licencji **Non-Commercial Source-Available License** (szczegóły w pliku [LICENSE](../LICENSE)).  
- **Zapytania komercyjne i wsparcie:** contact@aquariuscodex.com  
- **Zgłaszanie błędów i logi:** dev.jogin87@gmail.com
