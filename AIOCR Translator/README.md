# AIOCR Translator — Aquarius Codex Pro (API v1)

![Przykład działania AIOCR / AIOCR Example](example_aiocr_demo.png)

[🇵🇱 Polski](#-polski) &nbsp;|&nbsp; [🇬🇧 English](#-english)

---

## 🇵🇱 Polski

**AIOCR Translator** to wbudowany silnik tłumaczenia napisów bezpośrednio na ilustracjach, schematach, wykresach i diagramach w projekcie **Aquarius Codex Pro** (od wersji 2.2.0). Działa zarówno automatycznie wewnątrz Tłumacza książek (przez `aiocr_api.py`, `AIOCR_API_VERSION = "1"`), jak i jako samodzielna aplikacja okienkowa (`AC AIOCR.vbs` / `image_text_GUI.py`).

### Co robi AIOCR Translator
- **Wykrywanie napisów:** łączy lokalną detekcję pikseli oraz opcjonalny detektor DBNet (`rapidocr_onnxruntime`) i model Vision, rozdzielając napisy poziome, pionowe i skośne przy ochronie linii, strzałek, osi i wzorów chemicznych/matematycznych.
- **Tłumaczenie z glosariuszem:** tłumaczy wykryte etykiety z poszanowaniem glosariusza książki (`aiocr_glosariusz.txt` lub glosariusz przekazany z PRO) oraz opcjonalnym polskim słownikiem korekty (`slownik_pl/`).
- **Bezpieczna podmiana:** usuwa wyłącznie piksele oryginalnych liter na dopasowanym tle i wpisuje tłumaczenie w odpowiednim kolorze, rozmiarze i kroju. Oryginały są chronione w `_orig_img/`, a w razie błędu lub niedostępności modelu rysunek pozostaje w oryginale (eksport książki nie zostaje przerwany).

### Wymagania i instalacja
- **Python:** 3.10–3.13 (zalecany **3.12**; uwaga: opcjonalny `rapidocr_onnxruntime<2` wspiera Python 3.10–3.12).
- **Wymagane biblioteki** (`requirements.txt`): `numpy>=1.24.0`, `pillow>=10.0.0`.
- **Opcjonalne biblioteki** (program działa bez nich z wbudowanymi ścieżkami zapasowymi):
  - `opencv-python>=4.8.0` — przyspieszenie operacji morfologicznych,
  - `rapidocr_onnxruntime>=1.3.0,<2` — hybrydowy detektor tekstu DBNet (0 tokenów za detekcję),
  - `spylls>=0.1.7` — lokalna korekta pisowni ze słownikiem `slownik_pl/`,
  - `pywebview>=5.0.0` — samodzielne okno graficzne (`image_text_GUI.py`, instalowane już przez PRO).
- Instalacja w ramach PRO: uruchom `Install.bat` w katalogu głównym (`Install.bat /optional` doinstaluje również pakiety opcjonalne).
- Instalacja samodzielna: `python -m pip install -r "AIOCR Translator/requirements.txt"`.

### Uruchomienie
1. **Z okna Aquarius Codex Pro (Tłumacza):**
   - Automatycznie podczas tłumaczenia książki: włącz pigułkę **🤖 AIOCR** na pasku opcji.
   - Samodzielne okno dla pojedynczych grafik / folderów: kliknij przycisk **🖼️ Tłumacz obrazki (AIOCR)** w lewej kolumnie okna Tłumacza.
2. **Osobno (bez uruchamiania Tłumacza):**
   - Dwuklik na **`AC PRO - AIOCR Translator.exe`** (w folderze `AIOCR Translator` albo w głównym folderze programu; po instalacji także skrót w menu Start). Starsze sposoby: `AC AIOCR.vbs` (szuka Pythona najpierw w `..\venv`, potem w `PATH`) lub z terminala: `python "AIOCR Translator\image_text_GUI.py"`.
3. **Okno programu:** interfejs w 4 językach (menu **Język 🌐**: PL, EN, RU, ZH), wbudowany poradnik (**Informacje → 📘 Jak korzystać**), wersja w nagłówku oraz menu **Wsparcie ❤️**.

### Modele AI
- Domyślny zestaw (lokalny serwer OpenAI-compatible, np. **LM Studio** pod `http://127.0.0.1:1234/v1`): model Vision (np. `qwen/qwen3-vl-4b`) + model tłumaczący (np. `google/gemma-4-12b-qat`). Możesz też użyć modeli Vision w chmurze (np. Google Gemini) przez ustawienia w PRO.
- **Ważne:** Wagi modeli AI (Qwen-VL, Gemma itp.) **nie są dołączone** do repozytorium ani instalatora. Użytkownik pobiera je samodzielnie i podlega ich własnym licencjom oraz warunkom użycia.
- Dodatkowe adresy serwerów lokalnych można podać przez zmienną środowiskową `AQUARIUS_AIOCR_EXTRA_URLS` lub lokalny plik `aiocr_local.json` (ignorowany przez git).

### Ograniczenia
- Do pełnego odczytu i tłumaczenia wymagany jest dostępny model z obsługą obrazu (Vision); sam szybki audyt (`audit_images`) działa lokalnie bez modeli i bez sieci.
- Przy bardzo gęstym lub silnie zniekształconym tle AIOCR celowo pozostawia oryginał zamiast psuć grafikę.
- Program korzysta wyłącznie z czcionek zainstalowanych w systemie operacyjnym (nie rozpowszechnia plików czcionek).

### Licencje
- Kod **AIOCR Translator** jest **kodem dostępnym do użytku niekomercyjnego** (*source-available for non-commercial use*) na warunkach opisanych w [LICENSE](LICENSE) (identycznych z głównym [../LICENSE](../LICENSE)).
- Słownik `slownik_pl/` (`pl_PL.aff`, `pl_PL.dic` z `sjp.pl`) jest rozpowszechniany na wybranej z wielolicencji licencji **Apache 2.0** (oryginalny plik informacji licencyjnej pozostaje w `slownik_pl/LICENCJA_SLOWNIKA_PL.txt`).
- Pełna lista licencji bibliotek zewnętrznych: [../THIRD_PARTY_LICENSES](../THIRD_PARTY_LICENSES).

---

## 🇬🇧 English

**AIOCR Translator** is the built-in illustration text translation engine shipped inside **Aquarius Codex Pro** (since v2.2.0). It runs automatically inside the book translation pipeline (`aiocr_api.py`, `AIOCR_API_VERSION = "1"`) and also works as a standalone desktop window (`AC AIOCR.vbs` / `image_text_GUI.py`).

### What It Does
- **Text detection:** combines pixel-level detection with optional DBNet (`rapidocr_onnxruntime`) and Vision models, handling horizontal, vertical, and angled labels while protecting arrows, axes, and formulas.
- **Glossary-aware translation:** translates labels using the book glossary (`aiocr_glosariusz.txt` or the glossary passed from PRO) and an optional offline Polish spellcheck dictionary (`slownik_pl/`).
- **Safe in-place rendering:** replaces only letter pixels on matched backgrounds, keeps originals safely in `_orig_img/`, and leaves an illustration untouched on error or when the model is unreachable (book export never aborts).

### Requirements & Installation
- **Python:** 3.10–3.13 (**3.12 recommended**; note: optional `rapidocr_onnxruntime<2` supports Python 3.10–3.12).
- **Required** (`requirements.txt`): `numpy>=1.24.0`, `pillow>=10.0.0`.
- **Optional** (graceful fallbacks when missing): `opencv-python>=4.8.0`, `rapidocr_onnxruntime>=1.3.0,<2`, `spylls>=0.1.7`, `pywebview>=5.0.0`.
- Installed automatically with Aquarius Codex Pro via `Install.bat` (`Install.bat /optional` also installs optional OCR/spellcheck packages), or standalone via `python -m pip install -r "AIOCR Translator/requirements.txt"`.

### Running AIOCR Translator
1. **From Aquarius Codex Pro:** enable the **🤖 AIOCR** pill for book illustrations, or click **🖼️ Translate images (AIOCR)** in the left sidebar to open the standalone AIOCR window.
2. **Standalone:** double-click **`AC PRO - AIOCR Translator.exe`** (in the `AIOCR Translator` folder or the main program folder; the installer also adds a Start menu shortcut). Older ways: `AC AIOCR.vbs` (prefers `..\venv`, then `PATH`) or `python "AIOCR Translator\image_text_GUI.py"`.
3. **Program window:** interface in 4 languages (**Language 🌐** menu: PL, EN, RU, ZH), built-in guide (**Information → 📘 How to use**), version in the header and a **Support ❤️** menu.

### AI Models & Limitations
- Works with local OpenAI-compatible servers (such as **LM Studio** at `http://127.0.0.1:1234/v1` with e.g. `qwen/qwen3-vl-4b` + `google/gemma-4-12b-qat`) or cloud Vision APIs configured in PRO.
- **Note:** AI model weights (Qwen-VL, Gemma, etc.) are **not bundled** — users download models themselves under each model provider's own license and terms.
- Uses system-installed fonts only (no font files are redistributed). Complex busy backgrounds are safely left original rather than degraded.

### Licensing
- **AIOCR Translator** is **source-available for non-commercial use** under [LICENSE](LICENSE) (same terms as [../LICENSE](../LICENSE)).
- The Polish spellcheck dictionary in `slownik_pl/` (`pl_PL.aff`, `pl_PL.dic` from `sjp.pl`) is redistributed under the **Apache License 2.0** selected from its multi-license; see `slownik_pl/LICENCJA_SLOWNIKA_PL.txt` and [../THIRD_PARTY_LICENSES](../THIRD_PARTY_LICENSES).
