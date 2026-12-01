<p align="center">
  <img src="banner.jpg" alt="Aquarius Codex Pro Banner" width="800">
</p>

<p align="center">
  <a href="EN_README.md">🇬🇧 English</a> &nbsp;|&nbsp;
  <b>🇵🇱 Polski</b> &nbsp;|&nbsp;
  <a href="RU_README.md">🇷🇺 Русский</a> &nbsp;|&nbsp;
  <a href="ZH_README.md">🇨🇳 中文</a>
</p>

# Aquarius Codex Pro v1.6.5 | Hybrydowy Tłumacz Książek AI

**Aquarius Codex Pro** to stawiająca na prywatność aplikacja desktopowa AI do tłumaczenia, korekty i pielęgnacji pełnych książek **PDF** oraz **EPUB** z eksportem do czystych plików **HTML**, **PDF (z klikalnymi zakładkami i Spisem treści)** oraz **EPUB 3**.

Zaprojektowana z myślą o długich i wymagających publikacjach (nawet powyżej 2000 stron), dzieli książki na odporne paczki, zachowuje układ i wzory dzięki **Docling**, prowadzi równoległą dwujęzyczną korektę AI oraz oferuje bezkosztowy moduł **Szybkiej przebudowy (`--rebuild`)** i **Błyskawicznej podmiany okładki**.

---

## 🖥️ Podgląd interfejsu

![Aquarius Codex Pro GUI](Aquarius_GUI3.png)

---

## ✨ Najważniejsze funkcje

### 🤖 Wielosilnikowy potok AI i praca równoległa
- **3 tryby pracy (sześciokątne karty HUD):**
  - **🏠 Tylko Lokalny:** 100% offline przez API zgodne z OpenAI (np. **LM Studio**) — pełna prywatność.
  - **⚡ Tryb Hybrydowy:** Połączenie szybkiego szkicu (**Google Translate** lub lokalny LLM) z równoległą **#4 Korektą AI („Nauczyciel języka”)** w chmurze/lokalnie oraz automatycznym failoverem.
  - **☁️ Tylko Chmura (kaskada 3 silników):** Łańcuch do 3 silników chmurowych z automatycznym przełączaniem przy limitach (`HTTP 429/503`) i inteligentnym nadzorcą (cooldown / EWMA).
- **Kontrola kreatywności i myślenia AI:** Suwak **Kreatywność AI (temperature)** oraz przełącznik **⚡ Bez myślenia (Reasoning OFF)** przyspieszający modele Gemma 4, Qwen 3 i GLM Flash.
- **Wsparcie dla słabszych PC (`Docling → Google Translate`):** Tłumaczenie całych książek bez mocnej karty graficznej i płatnych API z zachowaniem akapitów, nagłówków i zakładek PDF.
- **Natywna obsługa PDF i EPUB + Pauza/Wznawianie:** Bezpieczne przerywanie w dowolnym momencie — ukończone paczki i korekty zapisują się w `progress.json`.

### 🎓 Samodzielna korekta i 🔧 Szybka przebudowa (`--rebuild`)
- **🎓 Zakładka Korekta tłumaczenia (`PR_`):** Redakcja już przetłumaczonych plików PDF/EPUB bez ponownego tłumaczenia — z wyborem trybu **Lokalny / Hybryda / Chmura** i wielowątkową korektą.
- **🔧 Szybka przebudowa (`--rebuild` · 0 tokenów AI):** Przywraca gotowe paczki HTML z `backup/` (auto-wykrywanie lub ręczny wybór przez **📦 Folder**) i składa nowe PDF/EPUB w kilka minut z 6 przełącznikami naprawczymi:
  - **🧹 Duplikaty:** Usuwa powtórzone sąsiednie akapity oraz zdublowane grafiki (`dHash`).
  - **📑 Zakładki TOC:** Weryfikuje zakładki przez PDFium i buduje czysty Spis treści z nagłówków `H1/H2`, gdy oryginał jest uszkodzony.
  - **✨ Pseudowzory `$`:** Czyści błędne artefakty LaTeX wokół cudzysłowów w książkach nienaukowych.
  - **🖼️ Czyste grafiki:** Ukrywa robocze podpisy plików pod ilustracjami.
  - **✂️ Paginy i stary TOC:** Usuwa żywe paginy i zdublowany drukowany Spis treści.
  - **🧠 Tłumacz TOC (AI):** Opcjonalnie tłumaczy wyłącznie oryginalne zakładki (~3 s), bez ruszania treści książki.
- **🖼️ Pełnostronicowa okładka A4 i ⚡ Błyskawiczna podmiana okładki:** Podmień lub dodaj własną okładkę (`PNG/JPG/WEBP`) na pełne A4 — albo kliknij **⚡**, aby w **2 sekundy (0 AI)** podmienić stronę 1 gotowego PDF i sąsiedniego EPUB.

### 🧪 Tryb naukowy i 📚 3-kolumnowy Glosariusz
- **🧪 Tryb naukowy / techniczny:** Rozpoznawanie wzorów w Docling, ochrona LaTeX/chemii, automatyczna temperatura `0.05` oraz natywny wektorowy render równań **SVG (`ziamath`) / MathML**.
- **📖 3-kolumnowy Glosariusz (`Oryginał | Tłumaczenie | Korekta człowieka → Nauczyciel AI`):** Automatyczne wykrywanie pojęć, auto-aktualizacja co 25 stron, załącznik na końcu książki oraz przycisk **`🔧 Zastosuj w gotowych HTML`** do punktowej korekty wybranych terminów.

### 📖 Typografia, ochrona i interfejs HUD
- **Eksport wieloformatowy:** Gotowe do czytania pliki **HTML**, **PDF (okładki 300 DPI, zakładki, opcjonalne numerowanie TOC)** oraz **EPUB 3**.
- **Ochrona niekomercyjna:** Zlokalizowany kolofon, subtelny znak wodny (logo 4%), podpis Zero-Width (EPUB/HTML) oraz metadane i podpis na każdej stronie PDF (`/ACX_ID`).
- **Futurystyczny HUD (4 języki):** Polski, angielski, rosyjski i chiński; diody statusu na żywo, pobieranie listy modeli (`🔄`), szybki test czatu (`⚡`), pamięć kluczy API, zwijane logi i powiadomienia e-mail.

---

## 🔑 Konfiguracja darmowych kluczy API w chmurze

| Dostawca | Darmowy plan | Gdzie pobrać klucz API | Adres bazowy (wbudowany w presety) |
| :--- | :---: | :--- | :--- |
| **Google Gemini** | ✅ Tak | [Google AI Studio](https://aistudio.google.com/app/apikey) | `https://generativelanguage.googleapis.com/v1beta/openai` |
| **Groq** | ✅ Tak | [Groq Console](https://console.groq.com/keys) | `https://api.groq.com/openai/v1` |
| **Z.ai (GLM Flash)** | ✅ Tak | [Z.ai Console](https://z.ai/) | `https://api.z.ai/api/paas/v4` |
| **NVIDIA NIM** | ✅ Tak | [NVIDIA Build](https://build.nvidia.com/) | `https://integrate.api.nvidia.com/v1` |
| **Cohere** | ✅ Tak | [Cohere Dashboard](https://dashboard.cohere.com/api-keys) | `https://api.cohere.ai/compatibility/v1` |
| **Mistral AI** | ✅ Tak | [Mistral Console](https://console.mistral.ai/api-keys/) | `https://api.mistral.ai/v1` |
| **OpenRouter** | ✅ Tak (`:free`) | [OpenRouter Keys](https://openrouter.ai/keys) | `https://openrouter.ai/api/v1` |
| **Google Translate** | ✅ Darmowy (bez klucza) | *Bez rejestracji* | `https://translate.googleapis.com/translate_a/single` |

---

## 🚀 Szybki start (Windows)

1. **Pobierz lub sklonuj** to repozytorium.
2. Uruchom **`install.bat`** — skrypt automatycznie utworzy środowisko `venv` i zainstaluje zależności.
3. Uruchom program, przeciągnij plik PDF lub EPUB, wybierz silniki i kliknij **▶ ROZPOCZNIJ TŁUMACZENIE**.

---

## 🎬 Prezentacja, wsparcie i licencja

- **Strona projektu:** [https://www.aquariuscodex.com](https://www.aquariuscodex.com)
- **Wideo demo i profil:** [Obejrzyj na TikToku](https://vm.tiktok.com/ZN8uUPYL8/) · [@jogin87](https://www.tiktok.com/@jogin87)
- **Wesprzyj na Ko-fi:** [https://ko-fi.com/jogin87](https://ko-fi.com/jogin87)

Copyright © 2026 Michał Chałupczak (@jogin87).  
Projekt udostępniany na licencji **Non-Commercial Source-Available License** (szczegóły w pliku [LICENSE](../LICENSE)).  
- **Zapytania komercyjne i wsparcie:** contact@aquariuscodex.com  
- **Zgłaszanie błędów i logi:** dev.jogin87@gmail.com