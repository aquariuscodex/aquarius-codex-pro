# 🆓 FREE_API_GUIDE_PL — Przewodnik po darmowych API (Aquarius Codex Pro)

> Kompletny przewodnik konfiguracji darmowych kluczy API do tłumaczenia i korekty AI.
> Wersja: 1.8.0 · Ostatnia aktualizacja: grudzień 2026
>
> ⚠️ Darmowe limity zmieniają się często i bez zapowiedzi. Liczby poniżej sprawdzono 9 grudnia 2026 r. Aktualny stan zawsze widzisz na stronie limitów u dostawcy, a w programie: 🔄 (pobierz modele) i ⚡ (test).

---

## 📑 Spis treści

1. [Google Gemini](#1-google-gemini) — obowiązkowy #1 (także Vision)
2. [Mistral AI](#2-mistral-ai) — największy limit
3. [Groq](#3-groq) — ultraszybki
4. [Z.ai / GLM](#4-zai--glm) — darmowe modele bez limitu tokenów
5. [NVIDIA NIM](#5-nvidia-nim) — duże modele za darmo (do testów)
6. [OpenRouter](#6-openrouter) — jeden klucz, wiele modeli
7. [Cohere](#7-cohere) — zero konfiguracji
8. [Cerebras](#8-cerebras) — ⚠️ już bez stałego darmowego planu
9. [DeepSeek API](#9-deepseek-api) — 💳 płatny, tani
10. [Google Cloud Translation](#10-google-cloud-translation--zapas-przy-http-429) — zapas przy HTTP 429
11. [Nowości w 1.8.0: profile i aktualizacja modeli](#-nowości-w-180-profile-i-aktualizacja-modeli)
12. [Polecane konfiguracje (Aquarius Codex Pro)](#-polecane-konfiguracje-aquarius-codex-pro)
13. [Bezpieczeństwo danych](#-bezpieczeństwo-danych)
14. [Szybkie porównanie](#-szybkie-porównanie)
15. [Zweryfikowane darmowe modele (HTTP 200 ✅)](#-verified-free-cloud-models-tested-in-aquarius-codex-pro-v180)

---

## 1. Google Gemini
**🏆 Obowiązkowy #1 — najlepsza jakość języka polskiego i silnik Vision**

| | |
|---|---|
| **Strona** | https://aistudio.google.com |
| **Karta** | ❌ nie wymagana |
| **Limit** | per projekt (nie per klucz), ok. 5–15 zapytań/min na darmowym planie; dokładne liczby w AI Studio → Rate Limits |
| **Modele (Free Tier)** | `gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite` |

**Kroki:**
1. Zaloguj się zwykłym kontem Google.
2. Menu → **Get API key** → **Create API key** → wybierz nowy projekt.
3. Skopiuj klucz (`AIza...`).
4. W programie: preset **Google Gemini** → wklej klucz → 🔄 (pobierz modele) → ⚡ (test).

> ⚠️ **Pułapki:**
> - **NIE podpinaj Billingu** — puste konto rozliczeniowe blokuje klucz błędem **HTTP 402**.
> - Wybieraj **tylko modele tekstowe Free Tier** (lista wyżej). Unikaj wariantów `-tts` (audio) i modeli wyłącznie płatnych (Pro, Argon, modele obrazu i wideo).
> - Modele **Gemini 2.5 zostały wyłączone 16 października 2026 r.** Stare ID (`gemini-2.5-flash` itd.) zwrócą błąd — kliknij 🔄 i wybierz nowy model.
> - Limit liczony jest **na projekt**, nie na klucz — 5 kluczy w jednym projekcie ≠ 5× limit. Dzienny licznik zeruje się o północy czasu pacyficznego (ok. 9:00 w Polsce).
> - Modele preview mają ostrzejsze limity niż stabilne.

> 🆕 **1.8.0 — Vision:** przy książkach naukowych program sam doczytuje strony ze zgubionymi wzorami modelem Vision. Gemini jest w tej kolejce **pierwszy**, więc warto mieć go ustawionego w dowolnym slocie chmury, nawet w trybie Hybryda.

---

## 2. Mistral AI
**🥇 Największy darmowy limit — do 1 mld tokenów / miesiąc (na model)**

| | |
|---|---|
| **Strona** | https://console.mistral.ai |
| **Karta** | ❌ nie wymagana (wymaga SMS; jeden numer = jedno konto) |
| **Plan** | Experiment (darmowy) |
| **Limit** | ok. 1 zapytanie/s · 500 tys. tokenów/min · 1 mld tokenów/mies. — **osobno dla każdego modelu** |
| **Modele** | `mistral-small-latest`, `mistral-medium-latest`, `open-mistral-nemo` |

**Kroki:**
1. Załóż konto (Google/GitHub) → utwórz Workspace.
2. **KROK KRYTYCZNY:** `Admin Console` → `Subscription` → zakładka **Mistral AI Studio** → **Compare plans** → **Experiment for free**.
   - Wymaga weryfikacji **SMS** + zgody na trenowanie modeli na Twoich danych.
   - ❌ Bez aktywacji planu Experiment dostaniesz **HTTP 402 (`billing_no_api_budget_configured`)**, a modele z wyższych planów zwrócą **HTTP 403 (`tier_not_allowed`)**.
3. **Dopiero po aktywacji planu:** `API Keys` → `Create new key` → skopiuj (pokazuje się **tylko raz**).
4. W programie: preset **Mistral AI** → zostaw `mistral-small-latest` → wklej klucz → ⚡.

> 💡 Aktualne limity swojego konta sprawdzisz w `admin.mistral.ai` → **Limits**.

---

## 3. Groq
**⚡ Ultraszybki — świetny do TOC, Glosariusza, małych paczek**

| | |
|---|---|
| **Strona** | https://console.groq.com |
| **Karta** | ❌ nie wymagana |
| **Limit** | 30 zapytań/min · 1 000 zapytań/dzień · 8 000 tokenów/min · 200 tys. tokenów/dzień (na model, dla całej organizacji) |
| **Modele** | `openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b` |

**Kroki:**
1. Zaloguj się (Google).
2. `API Keys` → `Create API Key` → skopiuj (`gsk_...`).
3. W programie: preset **Groq** → wklej klucz → 🔄 → ⚡.

> ⚠️ **Uwaga:**
> - `llama-3.3-70b-versatile` i `qwen/qwen3.6-27b` zostały **wycofane** — używaj `openai/gpt-oss-120b` lub `qwen/qwen3.8-27b`.
> - Kilka kluczy w jednej organizacji **dzieli** ten sam limit.
> - Część użytkowników dostała zapowiedź zaostrzenia darmowego planu od **14 grudnia 2026 r.** (ok. 10 zapytań/min i 100/dzień na model). Groq tego jeszcze nie opublikował w dokumentacji — po tej dacie sprawdź **Settings → Limits** w konsoli.
> - Limit 8 000 tokenów/min to mało na duże paczki: przy Groq jako głównym silniku ustaw suwak na **2–3 strony/paczkę**.

---

## 4. Z.ai / GLM
**🆓 3 modele całkowicie darmowe ($0 za tokeny)**

| | |
|---|---|
| **Strona** | https://z.ai/model-api |
| **Karta** | ❌ nie wymagana |
| **Limit** | brak limitu tokenów, ale ok. **1 zapytanie naraz** (1 równoległe połączenie) |
| **Modele $0** | `glm-4.7-flash` (kontekst ~200 tys.), `glm-4.5-flash`, `glm-4.6v-flash` (Vision) |

**Kroki:**
1. **UWAGA:** zwykłe logowanie w czacie **NIE tworzy klucza API** — rejestruj się na `z.ai/model-api`.
2. Wygeneruj klucz: https://z.ai/manage-apikey/apikey-list
3. W programie: preset **Z.ai** → wpisz `glm-4.7-flash` → wklej klucz → ⚡.

> ⚠️ Używaj **wyłącznie** modeli wycenionych na **$0**. Nowsze (`glm-5.x`, `glm-4.7-flashx`) są płatne i bez doładowania zwrócą `code 1113`.
> 💡 Z.ai deklaruje, że nie trenuje modeli na danych z API (chyba że wyrazisz zgodę). Przez limit 1 połączenia ustaw go jako **zapas**, nie główny silnik równoległy.

---

## 5. NVIDIA NIM
**💎 Duże modele (Mistral Large 4 / Kimi / DeepSeek) za darmo — do testów i rozwoju**

| | |
|---|---|
| **Strona** | https://build.nvidia.com |
| **Karta** | ❌ nie wymagana |
| **Limit** | ok. **40 zapytań/min**; na start ~1 000 kredytów (aktualny stan w prawym górnym rogu strony) |
| **Modele** | `mistralai/mistral-large-4`, `moonshotai/kimi-k3.1-pro`, `deepseek-ai/deepseek-v4-flash`, `nvidia/nemotron-3.5-super-vl-120b-a12b` |

**Kroki:**
1. Załóż konto NVIDIA Developer.
2. Kliknij dowolny model → **Get API Key** (klucz `nvapi-...` działa **dla wszystkich** modeli w katalogu).
3. W programie: preset **NVIDIA NIM** → wklej klucz → 🔄 → wybierz aktywny model → ⚡.

> ⚠️ **Uwaga:**
> - Darmowy dostęp jest przeznaczony **do testów i rozwoju**, nie do produkcji (regulamin NVIDIA).
> - Prośby o podniesienie limitu na forum NVIDII nie są rozpatrywane.
> - Starszy `meta/llama-3.3-70b-instruct` został wycofany (`HTTP 410 Gone`) — wybieraj tylko modele z listy `🔄` potwierdzone przyciskiem `⚡`.

---

## 6. OpenRouter
**🔑 Jeden klucz do wielu darmowych modeli `:free`**

| | |
|---|---|
| **Strona** | https://openrouter.ai |
| **Karta** | ❌ nie wymagana |
| **Limit** | 20 zapytań/min · **50 zapytań/dzień** (1 000/dzień po jednorazowym zakupie min. $10 kredytów) |
| **Modele** | `openrouter/free`, Nemotron 3 / 3.5, GLM 4.7 Flash, ERNIE (rotacja!) |

**Kroki:**
1. Załóż konto.
2. `Keys` → `Create Key` → skopiuj (`sk-or-v1-...`).
3. W programie: preset **OpenRouter** → wklej klucz → 🔄 Pobierz modele.
4. W polu Model wpisz `openrouter/free` (automatyczny router darmowych modeli) **lub** wpisz `:free`, aby zobaczyć aktualnie aktywne modele z podpowiedzi.

> ⚠️ **Uwaga:**
> - Lista modeli `:free` **regularnie się rotuje** — starsze wersje (np. `meta-llama/llama-3.3-70b-instruct:free`) zostały wycofane (`HTTP 404`).
> - **Nieudane próby też liczą się do dziennego limitu**, a ujemne saldo konta blokuje modele `:free`.
> - Licznik zeruje się o północy UTC (1:00 w Polsce).
> 💡 Jednorazowe doładowanie **$10** podnosi limit `:free` do **1000 zapytań/dzień na stałe** — nawet gdy potem wydasz te środki.

---

## 7. Cohere
**✨ 1000 darmowych zapytań / miesiąc — zero konfiguracji**

| | |
|---|---|
| **Strona** | https://dashboard.cohere.com |
| **Karta** | ❌ nie wymagana |
| **Limit** | 20 zapytań/min · **1000 zapytań/mies.** (łącznie dla wszystkich endpointów) |
| **Modele** | `command-a-03-2025`, `command-a-plus-05-2026` |

**Kroki:**
1. Rejestracja.
2. Zakładka `API Keys` → gotowy **Trial key** czeka — skopiuj.
3. W programie: preset **Cohere** → wklej Trial key → zostaw `command-a-03-2025` → ⚡.

> ⚠️ Klucz Trial jest **tylko do użytku niekomercyjnego** i testów. Po przekroczeniu limitu dostaniesz błąd „Trial keys are throttled”.

---

## 8. Cerebras
**⚠️ Najszybsze API, ale już BEZ stałego darmowego planu**

| | |
|---|---|
| **Strona** | https://cloud.cerebras.ai |
| **Karta** | 💳 **wymagana** (karta odblokowuje kredyt startowy) |
| **Plan** | Free Trial: **$5 kredytu ważne 30 dni**, potem płatnie |
| **Limit (Free Trial)** | 5 zapytań/min · 30 tys. tokenów wejścia/min · 1 mln tokenów/dzień |
| **Modele** | `gpt-oss-120b`, `qwen-3.8-27b` |

**Co się zmieniło:** otwarty darmowy plan (1 mln tokenów dziennie bez karty) **zakończył się 21 lipca 2026 r.** Starsze poradniki nadal go opisują — dla nowych kont już nie obowiązuje.

**Kroki (jeśli chcesz z niego skorzystać):**
1. Rejestracja → dodaj metodę płatności → otrzymasz $5 kredytu.
2. `API Keys` → `Create API Key` → skopiuj.
3. W programie: preset **Cerebras** → wklej klucz → 🔄 (sprawdź dokładne ID modelu) → ⚡.

> 💡 Dzięki wbudowanemu limiterowi RPM i kolejce dobrze sprawdza się jako **szybki zapas na krótką metę**. Do darmowej pracy wybierz Groq, Mistral lub Z.ai.

---

## 9. DeepSeek API
**💳 Płatny, ale bardzo tani**

- Oficjalne API (`platform.deepseek.com`) **nie ma stałego planu darmowego**.
- Klucz bez doładowania → **HTTP 402**.
- W programie jest gotowy preset (`https://api.deepseek.com/v1`, model `deepseek-chat`) — używaj go **wyłącznie jako ostatniego zapasu**.
- ✅ **Alternatywa za darmo:** modele DeepSeek przez **NVIDIA NIM** (punkt 5).

---

## 10. Google Cloud Translation — zapas przy HTTP 429

**🛟 Oficjalny klucz Google jako rezerwa dla darmowego Google Translate**

Darmowy Google Translate (bez klucza) potrafi zablokować się błędem **HTTP 429** przy dużych książkach. Od 1.7.9 program może wtedy przełączyć się na **oficjalne Google Cloud Translation API** z Twoim kluczem.

1. W Google Cloud Console włącz **Cloud Translation API** i utwórz klucz API (wymaga konta rozliczeniowego; Google daje miesięczny darmowy limit znaków — sprawdź aktualny cennik).
2. W programie: sekcja **☁️ Google Cloud Translation (API key) — backup** → wklej klucz.
3. Zaznacz zgodę na użycie zapasu, gdy darmowy Google jest zablokowany.

> 💡 W profilu **🌱 EKO** program czeka do ~12 min na odblokowanie darmowego Google, zanim użyje płatnej chmury. W **💎 PREMIUM** przełącza się od razu.
> ⚠️ To jedyny element tej listy, który może naliczać opłaty — ustaw w Google Cloud **limit budżetu**.

---

## 🆕 Nowości w 1.8.0: profile i aktualizacja modeli

### Profile przy każdym trybie (przycisk **PR** obok trybu)

| Profil | Co robi |
|---|---|
| **🌱 EKO** | Mniej wywołań AI: bez myślenia (reasoning), bez AI-glosariusza i AI-podpisów obrazów, 1 przebieg naprawy. W Hybrydzie czeka na odblokowanie Google zamiast używać płatnej chmury. **Najlepszy dla darmowych limitów.** |
| **⚖️ STANDARD** | Twoje obecne ustawienia — nic nie zmienia. |
| **💎 PREMIUM** | 2 przebiegi Auto-Naprawy Bramki Jakości, bez czekania na Google (więcej tokenów). |

### 🆕 „Aktualizuj darmowe modele”
Jednym kliknięciem pobiera aktualną listę darmowych modeli (`models.json` z aquariuscodex.com) do list wyboru w trybach Hybryda i Tylko Chmura — z oznaczeniem, czy masz już klucz do danego dostawcy. Wybrane i własne modele nie są ruszane. Działa też offline (z pamięci podręcznej). **Używaj go zamiast przepisywać ID modeli z tego przewodnika.**

---

## 🎯 Polecane konfiguracje (Aquarius Codex Pro)

### Tryb ⚡ Hybrid (HY_) — najlepszy stosunek jakości do prędkości

**Koszt: 0 zł · profil 🌱 EKO lub ⚖️ STANDARD**

| Etap | Silnik |
|---|---|
| #1/#2 Analiza (TOC + Glosariusz) | ☁️ Chmura #1 → #2 |
| #3 Draft (Tłumaczenie robocze) | 🌐 Google Translate (bez klucza) + opcjonalnie Google Cloud Translation jako zapas |
| #4 🎓 Korekta AI (Wątek 2, równolegle) | ☁️ Chmura #1 → #2 |
| 👁️ Vision (zgubione wzory, książki naukowe) | automatycznie — Gemini jako pierwszy |

- **Chmura #1:** Google Gemini (`gemini-3.6-flash` lub `gemini-3.8-flash`)
- **Chmura #2 (zapas):** Mistral (`mistral-small-latest`) **lub** Groq (`openai/gpt-oss-120b`) **lub** Z.ai (`glm-4.7-flash`)

---

### Tryb ☁️ Cloud Only (CL_) — bez mocnego GPU

**Koszt: 0 zł · suwak na 3 strony/paczkę · profil 🌱 EKO**

**Lewa kolumna (#1/#2/#3 — Kaskada):**
| Slot | Silnik |
|---|---|
| Slot 1 | Mistral (`mistral-small-latest`) **lub** NVIDIA NIM (`mistralai/mistral-large-4`) |
| Slot 2 | Groq (`openai/gpt-oss-120b`) **lub** Z.ai (`glm-4.7-flash`) |
| Slot 3 | OpenRouter (`openrouter/free`) **lub** Google Translate |

**Prawa kolumna (#4 🎓 Nauczyciel):**
- 🌟 **Dedykowany model Nauczyciela** = Google Gemini (`gemini-3.6-flash`)

> 💡 Dzięki osobnemu kluczowi Draft i Korekta działają w **100% równolegle**, bez konfliktu RPM.
> 💡 Cohere (1000 zapytań/mies.) i OpenRouter (50/dzień) zostaw jako **ostatnie** zapasy — szybko się wyczerpują.

---

## 🔒 Bezpieczeństwo danych

> ⚠️ **Ważne:** darmowe plany chmurowe (**szczególnie Gemini Free Tier, Mistral Experiment oraz część modeli `:free` na OpenRouter**) mogą wykorzystywać wysyłane teksty do **trenowania swoich modeli**.

- 📄 **Dokumenty prywatne/poufne** → zawsze używaj trybu **🏠 Tylko Lokalny (LO_)** z **LM Studio / Ollama**.
- 📢 **Dokumenty publiczne** → darmowe chmury są OK.
- 🔑 Klucze API są zapisywane tylko lokalnie. **Nigdy nie wklejaj kluczy** do zgłoszeń błędów ani na forach — 🐞 Zgłoś błąd maskuje je automatycznie.

---

## 📊 Szybkie porównanie

| Usługa | Limit | Karta | RPM | Polecany model |
|---|---|---|---|---|
| **Gemini** | per projekt | ❌ | ~5–15 | `gemini-3.6-flash` |
| **Mistral** | 1 mld tok./mies. (na model) | ❌ (SMS) | ~60 | `mistral-small-latest` |
| **Groq** | 1000 zapytań i 200k tok./dzień | ❌ | 30* | `openai/gpt-oss-120b` |
| **Z.ai** | $0, 1 połączenie naraz | ❌ | — | `glm-4.7-flash` |
| **NVIDIA NIM** | ~1000 kredytów, do testów | ❌ | 40 | `mistralai/mistral-large-4` |
| **OpenRouter** | 50 zapytań/dzień (1000 po $10) | ❌ | 20 | `openrouter/free` |
| **Cohere** | 1000 zapytań/mies. | ❌ | 20 | `command-a-03-2025` |
| **Cerebras** | $5 na 30 dni | 💳 | 5 | `gpt-oss-120b` |
| **DeepSeek** | ❌ brak | 💳 | — | `deepseek-chat` |
| **Google Cloud Translation** | darmowa pula znaków/mies. | 💳 | — | (zapas dla Google Translate) |

\* możliwe zaostrzenie od 14.12.2026 — sprawdź w konsoli Groq.

---

## 🆓 Verified Free Cloud Models (Tested in Aquarius Codex Pro v1.8.0)

All providers below offer **free API tiers without a credit card**:

| Provider | API Endpoint | Verified Working Model ID | Recommended Role |
| :--- | :--- | :--- | :--- |
| **Google Gemini** | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-3.6-flash` *(or `gemini-3.8-flash`)* | **#4 AI Proofreading (Teacher)**, **#1/#2 Analysis** & **👁️ Vision** |
| **Mistral AI** | `https://api.mistral.ai/v1` | `mistral-small-latest` | **#2/#3 Failover** & **#4 Proofreading** (Experiment plan) |
| **Groq** | `https://api.groq.com/openai/v1` | `openai/gpt-oss-120b` | **#1 TOC / #2 Glossary** & fast **#3 Draft** |
| **Z.ai (GLM)** | `https://api.z.ai/api/paas/v4` | `glm-4.7-flash` *(or `glm-4.5-flash`)* | **#2/#3 Failover** ($0 free model) |
| **NVIDIA NIM** | `https://integrate.api.nvidia.com/v1` | `mistralai/mistral-large-4` / `moonshotai/kimi-k3.1-pro` | **#4 AI Proofreading** & **#2/#3 Failover** |
| **Cohere** | `https://api.cohere.ai/compatibility/v1` | `command-a-03-2025` | **#2/#3 Failover** (1,000 req/month free) |
| **OpenRouter** | `https://openrouter.ai/api/v1` | `openrouter/free` | **#3 Failover** (auto-routes to active `:free` models) |
| **Google Translate** | `https://translate.googleapis.com/translate_a/single` | `google-translate` *(no API key)* | **#3 Draft** in Hybrid mode |

> 💡 **Tip:** Inside the **AI Engine** tab, click **`🆕 Update Free Models`** to load the current free model list, **`🔄`** next to any Model field to fetch live models from your account, and **`⚡`** to run a live `chat/completions` check before starting a book.
