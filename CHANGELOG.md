# Changelog — Aquarius Codex Pro

Lista zmian / Changelog. Pełna historia wersji w programie: `version/version_*.txt`.

## v1.8.0 — poprawki po wydaniu / post-release fixes (2026-12-10)

### 🇵🇱 Polski

**Tłumacz (`aquarius_translator.py`)**
- Naprawa: tytuł rozdziału z góry strony (żywa pagina), który model sformatował jako nagłówek, nie powtarza się już w środku rozdziału (np. „6. Życie i śmierć lasu” ×3). Usuwany jest tylko nagłówek identyczny z rozdziałem, który już się zaczął — nagłówki zsynchronizowane ze spisem treści zostają nietknięte. Razem z nim znika numer strony (osobny „69” lub doklejony „119 prostej rurze…”), powtórzony podtytuł, a zdanie rozcięte paginą jest sklejane („…minimalne. W | prostej rurze…” → jeden akapit).
- Naprawa: żywa pagina WIELKIMI LITERAMI z numerem strony na początku akapitu lub jako osobny blok („ROZPRZESTRZENIAJĄCE SIĘ POSZUKIWANIA NAUKOWE 137”, „BIBLIOGRAFIA 159”) jest usuwana.
- Naprawa: dosłowne „\n” zwrócone przez model jako tekst (czytelnik widział „…Natury.\n”) zamieniane na podział akapitu; zapis LaTeX (\nu, \neq…) nie jest ruszany.
- Bramka Jakości: listy adresów, instytucji i nazw własnych („Prof. E. A. Muller, D-3400 Gottingen, West Germany”) nie są już zgłaszane jako „NIEPRZETŁUMACZONY FRAGMENT” — koniec zbędnej auto-naprawy i kosztów API.
- Log: czytelny komunikat kontroli numerów rozdziałów w paczkach (zamiast sprzecznego „brakuje w tłumaczeniu 13”, gdy spis treści i tak synchronizuje nagłówki).
- Naprawa: rozdział, którego tytuł jest też drukowany u góry jego stron („WHO WAS VIKTOR SCHAUBERGER?”), nie wypada już ze spisu treści i zakładek. Ze spisu odpadają tylko paginy z tytułem książki/autorem.
- Naprawa: numery rozdziałów z oryginału (1–13) także przy długim wstępie i dodatkach bez numerów — wcześniej program numerował wszystko po kolei (nota wydawcy = 1).
- Naprawa: zdanie z końca akapitu powtórzone innymi słowami na początku następnego („…założył buty.” ¶ „Gdy rozmyślał…, ponownie włożył buty.”) jest usuwane; pusty „scene-break” między takimi akapitami też.
- PDF: grafiki zapisywane jako JPEG, szare ilustracje w skali szarości, stare strumienie usuwane — PDF z ilustracjami kilka razy mniejszy (test: 26 MB → 4,1 MB), mieści się w limicie załącznika e-mail.
- Naprawa: zdanie przerwane rysunkiem, podpisem ilustracji lub pustym „scene-break” na granicy strony („…Wtedy powstaje” ¶ podpis ¶ „zrównoważony ciek wodny…”) jest sklejane, a rysunek z podpisem trafia za akapit.
- Naprawa: akapity-kolosy (> 2200 znaków) dzielone na akapity — proza na granicach zdań (najchętniej przed cytatem i po dwukropku), sklejona lista przypisów po kolejnych numerach (numer strony przed pierwszym przypisem znika). Dzielony jest tylko zwykły tekst — kursywa, linki i przypisy zostają nietknięte.
- Naprawa: żywe paginy usuwane także w pisowni mieszanej („7. Ruch perpetuum mobile 79 wywołany…”) i gdy tytuł przetłumaczono inaczej niż nagłówek rozdziału.
- Nowość: „Spis ilustracji” bez numerów stron druku (nie pasowały do stron tłumaczenia, a EPUB stron nie ma) — każda pozycja jest linkiem do swojej ilustracji w PDF i EPUB (test: 32 z 35 pozycji; 3 rysunki wektorowe nie są grafikami).
- Naprawa: przesunięcie numeracji stron druku liczone z szerszego okna (książka miała 5 stron przedtytułowych — wychodziło -3 zamiast -5), więc numery rozdziałów z oryginału trafiają na właściwe strony; spis zapisany wcześniej z przesuniętymi stronami jest sprawdzany z przesunięciem 1–5 stron.

**Analizator (`analiza_backup.py`)**
- Nowe ostrzeżenie: zdublowane zdania na styku akapitów (z cytatem i niewielką karą w ocenie).

**Instalator (`installer/`) — w przygotowaniu, jeszcze nieopublikowany**
- Automatyczna instalacja Microsoft Edge WebView2 Runtime, gdy go brakuje (bez niego okno programu wyświetla się w starym silniku IE — rozjechany interfejs). Najpierw dla użytkownika, w razie potrzeby dla całego komputera (jedno okno UAC); kod błędu w komunikacie i log instalatora w %TEMP%.
- Naprawa: błąd „IPersistFile::Save 0x80070003” przy tworzeniu skrótu w menu Start (ukośnik w nazwie skrótu); nazwa skrótu naprawy bibliotek w 4 językach.
- Naprawa: nazwa języka chińskiego na liście wyboru języka instalatora.

### 🇬🇧 English

**Translator**
- Fixed: chapter-title running headers formatted as headings by the model no longer repeat in the middle of a chapter. Only a heading identical to an already-started chapter is removed (TOC-synced headings are never touched), together with the leftover page number, a duplicated subheading, and the sentence split by the header is re-joined.
- Fixed: UPPERCASE running headers with a page number at the start of a paragraph or as a standalone block are removed.
- Fixed: literal “\n” returned by the model as text is turned into a paragraph break (LaTeX such as \nu, \neq is left intact).
- Quality Gate: lists of addresses / institutions / proper names are no longer flagged as “UNTRANSLATED FRAGMENT” (no needless auto-repair and API cost).
- Log: clearer chapter-number check message.
- Fixed: a chapter whose title is also printed at the top of its pages no longer drops out of the TOC and bookmarks (only book-title/author running headers are filtered out).
- Fixed: chapter numbers from the original (1–13) even with long unnumbered front/back matter — previously everything was numbered sequentially.
- Fixed: a sentence from the end of a paragraph repeated in other words at the start of the next one is removed.
- PDF: images stored as JPEG (grey illustrations in greyscale), orphaned streams dropped — illustrated PDFs several times smaller (test: 26 MB → 4.1 MB).
- Fixed: a sentence interrupted by a figure, caption or empty scene break at a page boundary is re-joined; the figure and caption move after the paragraph.
- Fixed: oversized paragraphs (> 2,200 chars) are split — prose at sentence boundaries (preferably before quotes and after colons), a glued list of notes by note numbers. Only plain text is split; italics, links and footnote markers stay intact.
- Fixed: running headers are removed also in mixed case and when the title was translated differently from the chapter heading.
- New: the “List of illustrations” loses its printed page numbers (they don't match the translation, and EPUB has no pages) — every entry links to its illustration in PDF and EPUB.
- Fixed: printed page-number offset is calibrated over a wider window (5 unnumbered front pages gave -3 instead of -5), so original chapter numbers are read from the right pages; a previously saved TOC with shifted pages is checked with a 1–5 page shift.
- Analyzer: new warning for duplicated sentences at paragraph boundaries.

**Installer — in preparation, not yet released**
- Automatically installs Microsoft Edge WebView2 Runtime when missing (per-user first, per-machine with one UAC prompt as fallback); error code in the message and setup log in %TEMP%.
- Fixed “IPersistFile::Save 0x80070003” when creating the Start-menu shortcut (slash in the shortcut name); repair-libraries shortcut name in 4 languages.
- Fixed the Chinese language name in the setup language list.
