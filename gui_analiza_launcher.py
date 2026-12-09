import base64
import io
import json
import os
import re
import subprocess
import shutil
import sys
import threading
import webbrowser
from datetime import datetime
import webview
try:
    import acx_online  # v1.7.9: raport błędu + sprawdzanie aktualizacji
except Exception:  # pragma: no cover
    acx_online = None

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import analiza_backup as analyzer

APP_VERSION = "1.8.0"
APP_NAME = "Aquarius Codex Pro · Backup Analyzer"
SUPPORT_EMAIL = "dev.jogin87@gmail.com"
KOFI_URL = "https://ko-fi.com/jogin87"
TIKTOK_URL = "https://www.tiktok.com/@jogin87"
DEFAULT_BACKUP_DIR = os.path.join(SCRIPT_DIR, "backup")
DEFAULT_PDF_OUT_DIR = os.path.join(SCRIPT_DIR, "pdf_out")
REPORTS_DIR = os.path.join(SCRIPT_DIR, "Raports")
ANALYZER_SETTINGS_FILE = os.path.join(SCRIPT_DIR, "analyzer_settings.json")  # v1.7.8: ustawienia analizatora (folder chmury)
SYNC_DEST_SUGGEST = os.path.join(os.path.expanduser("~"), "Aquarius Codex Pro", "backup")
CONFIG_FILE = os.path.join(SCRIPT_DIR, "gui_config.json")

GUI_LANGUAGES = {
    "en": "English (en)",
    "pl": "Polski (pl)",
    "zh": "中文 (zh)",
    "ru": "Русский (ru)",
}

I18N_DICT = {
    "pl": {
        "m_file": "Plik",
        "m_browse": "📂 Wybierz katalog / książkę...",
        "m_save_report": "💾 Zapisz raport (.txt)...",
        "m_whole_backup_report": "📚 Odczytaj raport całego backupu",
        "m_open_txt_report": "📂 Otwórz raport (.txt)...",
        "btn_whole_backup_report": "📚 Raport całego backupu",
        "tip_whole_backup_report_t": "📚 Raport całego backupu",
        "tip_whole_backup_report_b": "Wczytuje najnowsze zapisane analizy (.json) wszystkich książek z backup/ bez ponownego skanowania i wyświetla zbiorczą tabelę + pełny raport tekstowy.",
        "btn_open_txt_report": "📂 Otwórz raport (.txt)",
        "tip_open_txt_report_t": "📖 Otwórz zapisany raport (.txt)",
        "tip_open_txt_report_b": "Otwiera dowolny zapisany plik raportu .txt (np. z folderu Raports/) bezpośrednio w zakładce Raport tekstowy.",
        "whole_backup_loaded": "📚 Raport całego backupu: {n} książek (bez zapisu: {missing})",
        "txt_report_loaded": "📖 Otwarto raport: {name}",
        "m_open_backup": "📦 Otwórz folder backup/",
        "m_open_out": "📁 Otwórz folder pdf_out/",
        "m_exit": "❌ Zamknij",
        "m_info": "ℹ️ Jak działa diagnostyka",
        "m_manual": "📘 Instrukcja obsługi",
        "m_lang": "Język 🌐",
        "m_support": "Wsparcie ❤️",
        "m_kofi": "☕ Postaw kawę (Ko-fi)",
        "m_tiktok": "🎵 TikTok (@jogin87)",
        "topbar_ver": "Aquarius Codex Pro · Backup Analyzer v__APP_VERSION__",
        "hdr_title": "AQUARIUS CODEX PRO - BACKUP ANALYZER",
        "hdr_sub": "Audyt 1:1 paczek HTML ↔ PDF · Wykrywanie uciętych stron, wycieków języków, dubli i artefaktów OCR",
        "mode_all": "📁 Cały katalog backup/",
        "mode_all_tip_t": "📁 Cały katalog backup/",
        "st_files": "📂 wczytuję pliki książki i glosariusz",
        "st_sqlite": "🗄️ sprawdzam historię terminologii (SQLite)",
        "st_read_chunks": "📖 wczytuję paczki HTML {cur}/{tot}",
        "st_headers": "🔎 wykrywam żywe paginy w oryginale",
        "st_toc_heads": "📑 sprawdzam nagłówki spisu treści w paczkach",
        "st_chunks": "🔬 analizuję paczkę {cur}/{tot}",
        "st_final_html": "📘 plik końcowy HTML: objętość, spis treści, nagłówki",
        "st_source": "📚 porównuję spis i rozdziały z oryginałem",
        "st_images": "🖼️ grafiki i podpisy",
        "st_final_pdf": "📄 plik końcowy PDF: okładka, zakładki, strony",
        "st_score": "🧮 liczę ocenę jakości i raport",
        "tip_scan_t": "▶ Rozpocznij analizę",
        "tip_scan_b": "Sprawdza wybrane książki: każdą paczkę (urwania, pętle, brak tłumaczenia, wycieki), plik końcowy HTML i PDF, spis treści, zakładki, grafiki i glosariusz. Pasek pokazuje etap i procent.",
        "tip_stop_t": "⏹ Stop",
        "tip_stop_b": "Przerywa analizę po bieżącej paczce. Wyniki już sprawdzonych książek zostają.",
        "tip_save_report_t": "💾 Zapisz raport",
        "tip_save_report_b": "Zapisuje pełny raport tekstowy analizy do folderu Raports.",
        "tip_open_reports_t": "📂 Otwórz raporty",
        "tip_open_reports_b": "Otwiera folder Raports z zapisanymi raportami.",
        "tip_reset_all_t": "🔧 Resetuj uszkodzone",
        "tip_reset_all_b": "Usuwa paczki z błędami krytycznymi (np. brak tłumaczenia, pętla, śmieci) we wszystkich przeanalizowanych książkach. Przy następnym tłumaczeniu (Kontynuuj) zostaną przetłumaczone od nowa. Kopia progress.json zostaje jako .bak.",
        "tip_reset_trunc_t": "✂️ Resetuj urwane",
        "tip_reset_trunc_b": "Usuwa paczki, w których tłumaczenie jest wyraźnie krótsze od oryginału (urwany tekst). Przy następnym tłumaczeniu zostaną zrobione od nowa.",
        "tip_reset_both_t": "🔧✂️ Uszkodzone + urwane",
        "tip_reset_both_b": "Jednym kliknięciem resetuje paczki uszkodzone i urwane. Zaznacz „📦 Kopiuj do pdf_out/”, żeby od razu móc kontynuować tłumaczenie.",
        "tip_refresh_sort_t": "🔄 Odśwież listę",
        "tip_refresh_sort_b": "Ponownie wczytuje listę książek z folderu backup/ w wybranej kolejności.",
        "tip_sel_all_t": "☑️ Zaznacz wszystkie",
        "tip_sel_all_b": "Zaznacza wszystkie książki na liście do analizy.",
        "tip_sel_none_t": "⬜ Odznacz",
        "tip_sel_none_b": "Usuwa zaznaczenie ze wszystkich książek.",
        "tip_tab_table_t": "📊 Tabela paczek",
        "tip_tab_table_b": "Lista paczek wybranej książki ze statusem. Kliknij wiersz, aby zobaczyć wycinki wykrytych błędów.",
        "tip_tab_final_t": "📘 Plik końcowy",
        "tip_tab_final_b": "Wyniki audytu gotowej książki: objętość, spis treści, zakładki PDF, nagłówki, grafiki i ocena.",
        "tip_tab_compare_t": "⚖️ Porównaj A vs B",
        "tip_tab_compare_b": "Porównuje dwie wersje książki (np. przed i po przebudowie) — co się poprawiło, a co pogorszyło.",
        "tip_tab_report_t": "📋 Raport tekstowy",
        "tip_tab_report_b": "Pełny raport analizy w formie tekstu, gotowy do skopiowania.",
        "tip_copy_report_t": "📋 Kopiuj raport",
        "tip_copy_report_b": "Kopiuje raport tekstowy do schowka (np. żeby wkleić go w rozmowie).",
        "tip_report_bug_t": "🐞 Zgłoś błąd",
        "tip_report_bug_b": "Wysyła autorowi opis problemu z końcówką logu i danymi zaznaczonej książki (klucze API, e-maile i nazwa użytkownika są maskowane).",
        "tip_book_folder_t": "📂 Folder",
        "tip_book_folder_b": "Otwiera folder backupu wybranej książki.",
        "tip_reset_book_t": "🔧 Resetuj krytyczne",
        "tip_reset_book_b": "Resetuje tylko paczki z błędami krytycznymi w wybranej książce. Potem uruchom tłumaczenie i wybierz Kontynuuj.",
        "tip_restore_book_t": "📦 Przywróć do pdf_out/",
        "tip_restore_book_b": "Kopiuje paczki, progress.json, okładkę, glosariusz i grafiki z backupu do pdf_out/ — wtedy tłumaczenie może być kontynuowane zamiast zaczynać od zera.",
        "tip_copy_book_t": "📑 Kopia",
        "tip_copy_book_b": "Tworzy kopię folderu wybranej książki w backup/ (np. przed eksperymentami).",
        "tip_cmp_dir_t": "📂 Wybierz folder",
        "tip_cmp_dir_b": "Wskaż folder wersji książki do porównania.",
        "tip_cmp_run_t": "⚖️ Porównaj",
        "tip_cmp_run_b": "Porównuje wersję A i B: ocena, błędy krytyczne, ostrzeżenia, spis treści i zakładki.",
        "tip_cmp_save_t": "💾 Zapisz porównanie",
        "tip_cmp_save_b": "Zapisuje wynik porównania A vs B do folderu Raports.",
        "mode_all_tip_b": "Skanuje wszystkie podfoldery książek wewnątrz wybranego katalogu zbiorczego (domyślnie ./backup).",
        "mode_single": "📖 Jedna wybrana książka",
        "mode_single_tip_t": "📖 Jedna wybrana książka",
        "mode_single_tip_b": "Skanuje wyłącznie jeden konkretny folder tłumaczenia (np. backup\\HY_3_Missionarios_da_Luz_PL).",
        "refresh_tip_t": "🔄 Odśwież listę",
        "refresh_tip_b": "Ponownie skanuje podfoldery w katalogu ./backup.",
        "path_placeholder": "Ścieżka do backup/ lub podfolderu książki (możesz też upuścić folder tutaj)",
        "btn_browse": "📂 Wybierz",
        "btn_browse_tip_t": "📂 Wybierz folder",
        "btn_browse_tip_b": "Wskaż katalog główny backup/ lub pojedynczy folder tłumaczenia książki.",
        "btn_open_dir_tip_t": "📁 Otwórz w Eksploratorze",
        "btn_open_dir_tip_b": "Otwiera aktualnie wskazaną ścieżkę w systemowym menedżerze plików.",
        "pill_only_issues": "👁️ Tylko problemy",
        "pill_only_issues_tip_t": "👁️ Tylko problemy w tabeli",
        "pill_only_issues_tip_b": "W tabeli paczek pokazuje wyłącznie wiersze z błędami krytycznymi lub ostrzeżeniami (odznacz, aby zobaczyć też czyste paczki).",
        "pill_restore_out": "📦 Kopiuj do pdf_out/ po resecie",
        "pill_restore_out_tip_t": "📦 Auto-kopia do pdf_out/ po resecie",
        "pill_restore_out_tip_b": "Po wykonaniu resetu (--reset-bad) automatycznie kopiuje wyczyszczone pliki robocze i progress.json do pdf_out/, gotowe do natychmiastowego wznowienia w Aquarius Codex Pro.",
        "hex_books_t": "📚 Książki",
        "hex_books_sub_init": "gotowe do audytu",
        "hex_books_tip_t": "📚 Przeskanowane książki",
        "hex_books_tip_b": "Łączna liczba przeanalizowanych folderów tłumaczeń oraz liczba książek w 100% czystych.",
        "hex_chunks_t": "📄 Paczki",
        "hex_chunks_sub_init": "0 z PDF 1:1",
        "hex_chunks_tip_t": "📄 Paczki HTML ↔ PDF",
        "hex_chunks_tip_b": "Łączna liczba sprawdzonych paczek HTML oraz ile z nich miało parę *_chunk_N.pdf do porównania objętości 1:1.",
        "hex_crit_t": "❌ Krytyczne",
        "hex_crit_sub_init": "ucięte / język",
        "hex_crit_tip_t": "❌ Błędy krytyczne",
        "hex_crit_tip_b": "Paczki z uciętym tekstem (<72% oryginału), urwanym końcem, wyciekiem obcego języka, brakującym rozdziałem TOC lub dużymi dublami.",
        "hex_warn_t": "⚠️ Ostrzeżenia",
        "hex_warn_sub_init": "duble / artefakty",
        "hex_warn_tip_t": "⚠️ Ostrzeżenia",
        "hex_warn_tip_b": "Paczki z drobnymi dublami akapitów, nieformatowanymi nagłówkami <p>, artefaktami HTML/OCR, zbitą poezją lub dialogami jako lista.",
        "btn_scan": "ROZPOCZNIJ ANALIZĘ",
        "btn_scanning": "ANALIZOWANIE...",
        "btn_stop": "STOP",
        "prog_stopping": "Zatrzymuję analizę…",
        "prog_cancelled": "⏹ Analiza zatrzymana — poprzednie wyniki bez zmian.",
        "btn_reset_all": "RESETUJ USZKODZONE",
        "btn_reset_trunc": "✂️ RESETUJ URWANE",
        "mode_multi": "☑️ Wybrane książki",
        "mode_multi_tip_t": "☑️ Wybrane książki",
        "mode_multi_tip_b": "Zaznacz na liście tylko te książki z backup/, które chcesz przeanalizować.",
        "sort_lbl": "Sortuj:",
        "sort_name_asc": "Nazwa A→Z",
        "sort_name_desc": "Nazwa Z→A",
        "sort_created_desc": "Utworzone — najnowsze",
        "sort_created_asc": "Utworzone — najstarsze",
        "sort_modified_desc": "Zmodyfikowane — najnowsze",
        "sort_modified_asc": "Zmodyfikowane — najstarsze",
        "reset_one_btn": "🔄 Przetłumacz tę paczkę ponownie",
        "reset_one_t": "Ponowne tłumaczenie paczki #{idx}",
        "reset_one_b": "Książka: {name}\nPaczka #{idx} zostanie odpięta z progress.json (plik trafi do _ACX_analizy/reset_…, można go przywrócić).\n\nPotem uruchom szybką przebudowę z włączonym „🔁 Dotłumacz i napraw” — program przetłumaczy ją od nowa.\n• {restore_note}",
        "sel_all": "☑️ Zaznacz wszystkie",
        "sel_none": "⬜ Odznacz",
        "sel_count": "zaznaczono {n} z {tot}",
        "sel_created": "utw.",
        "sel_modified": "mod.",
        "err_no_sel_t": "Nic nie zaznaczono",
        "err_no_sel_b": "Zaznacz na liście co najmniej jedną książkę do analizy.",
        "btn_reset_both": "🔧✂️ USZKODZONE + URWANE",
        "btn_reset_warn": "⚠️ RESETUJ OSTRZEŻENIA",
        "tip_reset_warn_t": "⚠️ Resetuj wszystkie ostrzeżenia",
        "tip_reset_warn_b": "Odpina w progress.json i przenosi do _ACX_analizy/reset_* wszystkie paczki z ostrzeżeniami (⚠️) w przeanalizowanych książkach, aby przebudować je w Aquarius Codex Pro.",
        "btn_book_reset_warn_none": "⚠️ Brak ostrzeżeń",
        "btn_book_reset_warn_cnt": "⚠️ Resetuj ostrzeżenia ({n})",
        "tip_reset_book_warn_t": "⚠️ Resetuj ostrzeżenia tej książki",
        "tip_reset_book_warn_b": "Odpina w progress.json i przenosi do _ACX_analizy/reset_* wszystkie paczki z ostrzeżeniami (⚠️) w wybranej książce, aby przetłumaczyć je ponownie przy przebudowie.",
        "reset_warn_single_t": "⚠️ Potwierdź reset ostrzeżeń (--reset-warnings)",
        "reset_warn_single_b": "Książka: {name}\nPaczki z ostrzeżeniami do odpięcia z progress.json ({cnt}):\n{list}\n\n• Zostanie utworzona kopia zapasowa progress.json.bak\n• Pliki HTML trafią do _ACX_analizy/reset_* (można je przywrócić)\n• {restore_note}",
        "reset_warn_all_t": "⚠️ Reset wszystkich paczek z ostrzeżeniami",
        "reset_warn_all_b": "Zostaną zresetowane wszystkie paczki z ostrzeżeniami (⚠️) w {cnt} książkach:\n\n{lines}\n\nDla każdej książki powstanie kopia progress.json.bak, a pliki HTML trafią do _ACX_analizy/reset_*.{extra}",
        "btn_load_saved": "📥 WCZYTAJ ZAPISANĄ",
        "load_saved_tip_t": "📥 Wczytaj zapisaną analizę",
        "load_saved_tip_b": "Pokazuje ostatnią zapisaną analizę książek (zakres jak przy analizie: cały katalog / jedna / wybrane) bez ponownego skanowania. Każda analiza zapisuje się w folderze książki (_ACX_analizy).",
        "cmp_snap_tip_t": "📄 Zapisana analiza",
        "cmp_snap_tip_b": "Wybierz zapisaną analizę (np. sprzed ponownego tłumaczenia), aby porównać ją z obecnym stanem tej samej książki.",
        "snap_title": "📄 Zapisane analizy",
        "snap_intro": "Wybierz analizę do porównania (najnowsze na górze). Analizy zapisują się automatycznie w folderze książki.",
        "snap_other": "📂 Inny plik…",
        "snap_none": "Brak zapisanych analiz — uruchom analizę, a zapisze się automatycznie.",
        "snap_saved": "zapis",
        "snap_load_t": "📥 Zapisana analiza",
        "snap_loaded": "Wczytano zapisaną analizę ({n} książek) — bez ponownego skanowania",
        "reset_both_t": "🔧✂️ Reset paczek uszkodzonych i urwanych",
        "reset_both_b": "Paczki krytyczne (uszkodzone) oraz z urwanym tekstem zostaną usunięte i odpięte w progress.json, aby tłumacz przetłumaczył je ponownie — {cnt} książek:\n\n{lines}\n\nDla każdej książki powstanie kopia progress.json.bak.{extra}",
        "reset_trunc_t": "✂️ Reset paczek z urwanym tekstem",
        "reset_trunc_b": "Paczki z urwanymi zdaniami (których składanie nie naprawiło) zostaną usunięte i odpięte w progress.json, aby tłumacz przetłumaczył je ponownie — {cnt} książek:\n\n{lines}\n\nDla każdej książki powstanie kopia progress.json.bak.{extra}",
        "btn_save_report": "ZAPISZ RAPORT",
        "btn_open_reports": "📂 OTWÓRZ RAPORTY",
        "prog_ready": "Gotowy",
        "prog_scanning": "Skanowanie struktury folderów...",
        "prog_error": "Błąd",
        "prog_done": "Zakończono · {books} książek · {chunks} paczek",
        "books_panel_title": "📚 Wyniki wg książek",
        "empty_books_title": "Brak wyników skanowania",
        "empty_books_desc": "Wybierz cały katalog <b>backup/</b> lub jedną książkę i kliknij <b>ROZPOCZNIJ ANALIZĘ</b>.",
        "no_chunks_title": "Nie znaleziono paczek HTML",
        "no_chunks_desc": "Wskazany folder nie zawiera plików *_chunk_*.html.",
        "no_subfolders_opt": "— brak podfolderów z paczkami w backup/ (użyj 📂 Wybierz) —",
        "tab_table": "📊 Tabela paczek",
        "tab_report": "📋 Raport tekstowy",
        "btn_copy_report": "📋 Kopiuj raport",
        "btn_copied": "✓ Skopiowano!",
        "btn_book_folder": "📂 Folder",
        "btn_book_report": "💾 Raport",
        "btn_book_report_tip_t": "💾 Zapisz raport tej książki",
        "btn_book_report_tip_b": "Zapisuje raport wyłącznie dla zaznaczonej książki z nazwą <nazwa_książki>_raport_data_godzina.txt.",
        "btn_book_reset_none": "🔧 Brak krytycznych",
        "btn_book_reset_cnt": "🔧 Resetuj krytyczne ({n})",
        "btn_book_restore": "📦 Przywróć do pdf_out/",
        "m_sync": "☁️ Kopia w chmurze",
        "btn_book_copy": "📑 Kopia",
        "btn_copy_target": "📑 Zrób kopię",
        "copy_target_tip_t": "Zrób kopię folderu",
        "copy_target_tip_b": "Kopiuje cały wskazany folder (cały backup/ albo jedną książkę) obok oryginału jako „… — kopia 1”, „— kopia 2”… Oryginał zostaje bez zmian.",
        "copy_target_confirm_t": "📑 Zrobić kopię folderu?",
        "copy_target_confirm_b": "Zostanie skopiowany cały folder:\n{path}\n\nKopia powstanie obok jako „{name} — kopia N”. Przy całym backup/ może to zająć kilka minut i sporo miejsca na dysku.",
        "copy_btn_yes": "📑 Kopiuj",
        "copy_no_target": "Najpierw wskaż folder (📂 Wybierz).",
        "copy_running_t": "📑 Kopiowanie backupu…",
        "copy_running_b": "Tworzę kopię folderu:\n{name}\n\nPrzy dużych książkach może to potrwać kilka minut.",
        "copy_ok_t": "✅ Kopia gotowa",
        "copy_ok_b": "Utworzono kopię:\n{dest}\n\nPlików: {files} · {size}\n\nOryginał pozostał bez zmian. Kopia pojawi się na liście po ponownym skanie.",
        "copy_err_t": "❌ Kopia nieudana",
        "copy_partial_t": "⚠️ Kopia NIEPEŁNA",
        "copy_partial_b": "Nie skopiowano {count} plików — zniknęły lub zmieniły się w trakcie kopiowania (np. reset paczek w tym samym czasie):\n{files}\n\nNiepełna kopia została oznaczona nazwą:\n{dest}\n\nNie traktuj jej jako kopii zapasowej — usuń ją i zrób kopię ponownie.",
        "busy_reset": "Trwa kopiowanie lub synchronizacja tej książki — poczekaj na koniec, zanim zresetujesz paczki.",
        "sync_title": "☁️ Synchronizacja backupu z chmurą",
        "sync_desc": "Synchronizuje folder backup/ z folderem w chmurze (np. Dysk Google) — także między kilkoma komputerami. Jednostką jest cała książka. Nic nie jest usuwane. Gdy ta sama książka zmieniła się i tu, i w chmurze, lokalna wersja zostaje zachowana jako „… — kopia N”, a z chmury pobierana jest cała książka.",
        "sync_dest_lbl": "Folder docelowy w chmurze:",
        "sync_pick": "📂 Wybierz",
        "sync_reports": "📄 Wyślij też raporty (Raports/)",
        "sync_btn": "☁️ SYNCHRONIZUJ",
        "sync_skipped": "⏭️ Pominięte przy wysyłaniu (w chmurze jest nowsza wersja — użyj „W obie strony” lub „Pobierz”):",
        "sync_conflicts": "⚠️ Konflikty — lokalna wersja zachowana jako kopia, pobrano wersję z chmury:",
        "sync_btn_both": "🔄 W OBIE STRONY",
        "sync_btn_down": "⬇️ Pobierz",
        "sync_btn_up": "⬆️ Wyślij",
        "sync_last": "Ostatnia synchronizacja: {when}",
        "sync_never": "Jeszcze nie synchronizowano.",
        "sync_running": "⏳ Synchronizacja… {pct}% — {msg}",
        "sync_done": "✅ Zakończono ({secs} s): ⬆️ wysłano {up} plików ({size_up}), ⬇️ pobrano {down} plików ({size_down}), błędy: {errors}.",
        "sync_err": "❌ Błąd: {msg}",
        "sync_no_dest": "Wybierz folder docelowy.",
        "sync_busy": "Trwa inna operacja — poczekaj na jej koniec.",
        "empty_table_title": "Tabela diagnostyczna paczek",
        "empty_table_desc": "Po uruchomieniu analizy zobaczysz tu zestawienie 1:1 (HTML ↔ PDF) oraz listę wykrytych problemów.",
        "pick_book_title": "Wybierz książkę z listy po lewej",
        "pick_book_desc": "Zobrazuje się tu tabela paczek 1:1.",
        "book_no_chunks_title": "Brak plików *_chunk_*.html",
        "book_no_chunks_desc": "Ten podfolder nie zawiera przetłumaczonych paczek.",
        "all_clean_title": "✅ Wszystkie {n} paczek są w 100% czyste!",
        "all_clean_desc": "Zero uciętych stron, zero wycieków obcego języka, zero dubli i artefaktów.<br>Odznacz pigułkę <b>👁️ Tylko problemy</b>, aby obejrzeć statystyki wszystkich paczek.",
        "th_chunk": "Paczka",
        "th_html": "HTML zn.",
        "th_pdf": "PDF zn.",
        "th_ratio": "Stosunek",
        "th_status": "Status / Wykryte problemy",
        "na": "n/d",
        "report_placeholder": "Uruchom analizę, aby wygenerować raport tekstowy...",
        "footer_tip": "Wskazówka: Możesz przeciągnąć i upuścić dowolny folder z backupem w górny panel.",
        "footer_dropped": "Upuszczono folder: {path}",
        "footer_summary": "Ostatni audyt: {at} | Książek: {books} | Krytycznych: {crit} | Ostrzeżeń: {warn}",
        "stat_books_clean": "{ok} w 100% czystych",
        "stat_chunks_pdf": "{pdf} z PDF 1:1",
        "stat_crit_fix": "{n} książek do naprawy",
        "stat_crit_zero": "zero ucięć / wycieków",
        "stat_warn_some": "duble / artefakty",
        "stat_warn_zero": "czysta struktura",
        "book_meta_fmt": "{chunks} paczek ({pdf} PDF)",
        "book_toolbar_fmt": "📖 {name} ({chunks} paczek)",
        "modal_close": "Zamknij",
        "modal_cancel": "Anuluj",
        "modal_confirm_reset": "🔧 Tak, resetuj",
        "err_no_path_t": "Brak ścieżki",
        "err_no_path_b": "Wskaż folder backup/ lub konkretny podfolder książki przed uruchomieniem analizy.",
        "err_scan_t": "Błąd analizy",
        "err_scan_b": "Nie udało się przeprowadzić analizy.",
        "restore_ok_t": "Przywrócono do pdf_out/",
        "restore_ok_hint": "Możesz teraz uruchomić główny program Aquarius Codex Pro dla tej książki — dokończy tylko brakujące paczki bez ponownego tłumaczenia reszty.",
        "restore_err_t": "Błąd przywracania",
        "restore_err_b": "Nie udało się skopiować plików.",
        "reset_single_t": "🔧 Potwierdź reset paczek (--reset-bad)",
        "reset_single_b": "Książka: {name}\nKrytyczne paczki do usunięcia i odpięcia z progress.json ({cnt}):\n{list}\n\n• Zostanie utworzona kopia zapasowa progress.json.bak\n• Uszkodzone pliki HTML zostaną usunięte\n• {restore_note}",
        "reset_note_copy": "Zawartość folderu zostanie od razu skopiowana do pdf_out/ do wznowienia.",
        "reset_note_keep": "Pliki pozostaną w backup/ (możesz później kliknąć „Przywróć do pdf_out/”).",
        "reset_all_t": "🔧 Reset wszystkich uszkodzonych paczek",
        "reset_all_b": "Zostaną zresetowane krytyczne paczki w {cnt} książkach:\n\n{lines}\n\nDla każdej książki powstanie kopia progress.json.bak.{extra}",
        "reset_all_extra": "\nPo resecie pliki zostaną skopiowane do pdf_out/.",
        "reset_no_prog_t": "Brak progress.json",
        "reset_no_prog_b": "W wykrytych folderach z błędami brakuje pliku *_progress.json.",
        "reset_done_t": "Reset zakończony",
        "reset_err_t": "Błąd resetu",
        "reset_err_b": "Nie udało się zresetować paczek.",
        "save_ok_t": "Raport zapisany",
        "save_book_ok_t": "Raport książki zapisany",
        "save_ok_b": "Plik raportu został zapisany w:\n{path}",
        "save_err_t": "Błąd zapisu",
        "info_modal_t": "ℹ️ Jak działa diagnostyka backupu",
        "info_modal_b": (
            "Aquarius Codex Pro · Backup Analyzer sprawdza każdą paczkę HTML w folderze backup/ w zestawieniu 1:1 z jej oryginalnym plikiem *_chunk_N.pdf.\n\n"
            "Wykrywane problemy krytyczne (❌):\n"
            "• Ucięty tekst — wynikowy HTML ma poniżej 72% znaków oryginalnego PDF.\n"
            "• Urwany koniec / brak ciągłości zdań w środku paczki.\n"
            "• Wyciek obcego języka (sprawdzany akapit po akapicie) — wykrywa angielski/portugalski lub fragmenty nieprzetłumaczonego PDF.\n"
            "• Brakujące rozdziały ze Spisu Treści (TOC) oraz duże duble wieloakapitowe.\n\n"
            "Wykrywane ostrzeżenia (⚠️):\n"
            "• Drobne duble akapitów, nieformatowane tytuły rozdziałów (<p> zamiast <h2>), zbita poezja.\n"
            "• Artefakty HTML/OCR (np. <DRAFT_HTML>, paragraph>, .p>, $\\hat{E}$) oraz dialogi jako listy wypunktowane (•).\n\n"
            "Reset uszkodzonych (--reset-bad):\n"
            "Tworzy kopię progress.json.bak, usuwa tylko zepsute pliki HTML i odpina je w progress.json, aby wznowienie dograło wyłącznie brakujące paczki."
        ),
        "file_filter_txt": "Pliki tekstowe (*.txt)",
        "hex_score_t": "⭐ Ocena",
        "hex_score_sub_init": "skala 0–100",
        "hex_score_tip_t": "⭐ Średnia ocena jakości (0–100)",
        "hex_score_tip_b": "Łączna ocena uwzględniająca czystość paczek, plik końcowy (HTML/PDF), grafiki/podpisy AI oraz zgodność z 4-kol. glosariuszem i SQLite.",
        "tab_final": "📘 Plik końcowy",
        "tab_compare": "⚖️ Porównaj A vs B",
        "click_row_hint": "💡 Kliknij dowolny wiersz paczki, aby podejrzeć dokładne wycinki wykrytych błędów i fragment tekstu.",
        "chunk_modal_title": "🔍 Podgląd paczki #{idx} — {name}",
        "chunk_modal_no_issues": "✅ Brak wykrytych błędów w tej paczce.",
        "chunk_modal_snippets_hdr": "Wykryte problemy i cytaty z pliku:",
        "chunk_modal_preview_hdr": "Początek tekstu paczki:",
        "final_no_book": "Wybierz książkę po lewej, aby obejrzeć audyt pliku końcowego, grafik, glosariusza i SQLite.",
        "final_card_html_pdf": "📘 Plik końcowy (HTML + PDF) i Zakładki TOC",
        "final_card_imgs": "🖼️ Grafiki, Duplikaty (dHash) i Podpisy AI (Vision)",
        "final_card_gloss": "📖 Glosariusz 4-kol. i Historia SQLite",
        "final_card_score": "⭐ Rozbicie oceny jakości (0–100)",
        "final_issues_hdr": "Wykryte uwagi w pliku końcowym:",
        "final_no_issues": "✅ Plik końcowy, grafiki, zakładki i glosariusz nie mają żadnych uwag!",
        "final_missing_html": "Brak złożonego pliku końcowego *.html w tym folderze (audyt oparto na paczkach).",
        "cmp_title": "⚖️ Porównywarka modeli A vs B (ta sama książka)",
        "cmp_pick_a": "Wersja A:",
        "cmp_pick_b": "Wersja B:",
        "cmp_btn_run": "⚖️ PORÓWNAJ A vs B",
        "cmp_btn_save": "💾 Zapisz porównanie",
        "cmp_running": "Porównywanie A vs B...",
        "cmp_err_same": "Wybierz dwa różne foldery backupu (A oraz B).",
        "cmp_winner_lbl": "🏆 Zwycięzca:",
        "cmp_tie": "REMIS",
        "cmp_th_sim": "Zbieżność",
        "cmp_th_win": "Lepszy",
        "cmp_click_hint": "💡 Kliknij dowolny wiersz paczki poniżej, aby porównać tekst A i tekst B obok siebie.",
        "cmp_diff_modal_t": "⚖️ Porównanie paczki #{idx} (A vs B)",
        "stat_score_grade": "średnia ocena",
    },
    "en": {
        "m_file": "File",
        "m_browse": "📂 Choose folder / book...",
        "m_save_report": "💾 Save report (.txt)...",
        "m_whole_backup_report": "📚 Read full backup report",
        "m_open_txt_report": "📂 Open report (.txt)...",
        "btn_whole_backup_report": "📚 Full backup report",
        "tip_whole_backup_report_t": "📚 Full backup report",
        "tip_whole_backup_report_b": "Loads the latest saved analyses (.json) for all books in backup/ without rescanning and opens the summary table + full text report.",
        "btn_open_txt_report": "📂 Open report (.txt)",
        "tip_open_txt_report_t": "📖 Open saved report (.txt)",
        "tip_open_txt_report_b": "Opens any saved .txt report file (e.g. from Raports/) directly in the Text report tab.",
        "whole_backup_loaded": "📚 Full backup report: {n} books (without saved snapshot: {missing})",
        "txt_report_loaded": "📖 Opened report: {name}",
        "m_open_backup": "📦 Open backup/ folder",
        "m_open_out": "📁 Open pdf_out/ folder",
        "m_exit": "❌ Exit",
        "m_info": "ℹ️ How Diagnostics Work",
        "m_manual": "📘 User Guide",
        "m_lang": "Language 🌐",
        "m_support": "Support ❤️",
        "m_kofi": "☕ Buy me a coffee (Ko-fi)",
        "m_tiktok": "🎵 TikTok (@jogin87)",
        "topbar_ver": "Aquarius Codex Pro · Backup Analyzer v__APP_VERSION__",
        "hdr_title": "AQUARIUS CODEX PRO - BACKUP ANALYZER",
        "hdr_sub": "1:1 HTML ↔ PDF chunk audit · Detects truncated pages, language leaks, duplicates & OCR artifacts",
        "mode_all": "📁 Entire backup/ directory",
        "mode_all_tip_t": "📁 Entire backup/ directory",
        "st_files": "📂 loading book files and glossary",
        "st_sqlite": "🗄️ checking terminology history (SQLite)",
        "st_read_chunks": "📖 loading HTML chunks {cur}/{tot}",
        "st_headers": "🔎 detecting running headers in the original",
        "st_toc_heads": "📑 checking TOC headings in chunks",
        "st_chunks": "🔬 analysing chunk {cur}/{tot}",
        "st_final_html": "📘 final HTML: volume, TOC, headings",
        "st_source": "📚 comparing TOC and chapters with the original",
        "st_images": "🖼️ images and captions",
        "st_final_pdf": "📄 final PDF: cover, bookmarks, pages",
        "st_score": "🧮 computing quality score and report",
        "tip_scan_t": "▶ Start analysis",
        "tip_scan_b": "Checks the selected books: every chunk (truncation, loops, untranslated text, leaks), the final HTML and PDF, TOC, bookmarks, images and glossary. The bar shows the stage and percentage.",
        "tip_stop_t": "⏹ Stop",
        "tip_stop_b": "Stops the analysis after the current chunk. Results of books already checked are kept.",
        "tip_save_report_t": "💾 Save report",
        "tip_save_report_b": "Saves the full text report to the Raports folder.",
        "tip_open_reports_t": "📂 Open reports",
        "tip_open_reports_b": "Opens the Raports folder with saved reports.",
        "tip_reset_all_t": "🔧 Reset damaged",
        "tip_reset_all_b": "Removes chunks with critical errors (e.g. untranslated, loop, garbage) in all analysed books. The next translation run (Continue) redoes them. progress.json is kept as .bak.",
        "tip_reset_trunc_t": "✂️ Reset truncated",
        "tip_reset_trunc_b": "Removes chunks whose translation is clearly shorter than the original (cut-off text). The next translation run redoes them.",
        "tip_reset_both_t": "🔧✂️ Damaged + truncated",
        "tip_reset_both_b": "Resets damaged and truncated chunks in one click. Tick “📦 Copy to pdf_out/” to continue translating right away.",
        "tip_refresh_sort_t": "🔄 Refresh list",
        "tip_refresh_sort_b": "Reloads the book list from backup/ in the selected order.",
        "tip_sel_all_t": "☑️ Select all",
        "tip_sel_all_b": "Selects all books in the list for analysis.",
        "tip_sel_none_t": "⬜ Deselect",
        "tip_sel_none_b": "Clears the selection.",
        "tip_tab_table_t": "📊 Chunk table",
        "tip_tab_table_b": "Chunks of the selected book with their status. Click a row to see snippets of detected errors.",
        "tip_tab_final_t": "📘 Final file",
        "tip_tab_final_b": "Audit of the finished book: volume, TOC, PDF bookmarks, headings, images and score.",
        "tip_tab_compare_t": "⚖️ Compare A vs B",
        "tip_tab_compare_b": "Compares two versions of a book (e.g. before and after a rebuild) — what improved and what got worse.",
        "tip_tab_report_t": "📋 Text report",
        "tip_tab_report_b": "The full analysis report as text, ready to copy.",
        "tip_copy_report_t": "📋 Copy report",
        "tip_copy_report_b": "Copies the text report to the clipboard.",
        "tip_report_bug_t": "🐞 Report a bug",
        "tip_report_bug_b": "Sends the author a short description with the end of the log and the selected book details (API keys, e-mails and user name are masked).",
        "tip_book_folder_t": "📂 Folder",
        "tip_book_folder_b": "Opens the backup folder of the selected book.",
        "tip_reset_book_t": "🔧 Reset critical",
        "tip_reset_book_b": "Resets only chunks with critical errors in the selected book. Then start translation and choose Continue.",
        "tip_restore_book_t": "📦 Restore to pdf_out/",
        "tip_restore_book_b": "Copies chunks, progress.json, cover, glossary and images from backup to pdf_out/ so translation can continue instead of starting over.",
        "tip_copy_book_t": "📑 Copy",
        "tip_copy_book_b": "Makes a copy of the selected book folder in backup/ (e.g. before experimenting).",
        "tip_cmp_dir_t": "📂 Choose folder",
        "tip_cmp_dir_b": "Pick the folder of the book version to compare.",
        "tip_cmp_run_t": "⚖️ Compare",
        "tip_cmp_run_b": "Compares versions A and B: score, critical errors, warnings, TOC and bookmarks.",
        "tip_cmp_save_t": "💾 Save comparison",
        "tip_cmp_save_b": "Saves the A vs B comparison to the Raports folder.",
        "mode_all_tip_b": "Scans all book translation subfolders inside the selected root directory (default: ./backup).",
        "mode_single": "📖 Single book folder",
        "mode_single_tip_t": "📖 Single book folder",
        "mode_single_tip_b": "Scans only one specific book translation folder (e.g. backup\\HY_3_Missionarios_da_Luz_PL).",
        "refresh_tip_t": "🔄 Refresh list",
        "refresh_tip_b": "Re-scans book subfolders inside ./backup.",
        "path_placeholder": "Path to backup/ or a book subfolder (you can also drag & drop a folder here)",
        "btn_browse": "📂 Browse",
        "btn_browse_tip_t": "📂 Browse folder",
        "btn_browse_tip_b": "Pick the main backup/ folder or a single book translation folder.",
        "btn_open_dir_tip_t": "📁 Open in Explorer",
        "btn_open_dir_tip_b": "Opens the currently selected path in your system file manager.",
        "pill_only_issues": "👁️ Issues only",
        "pill_only_issues_tip_t": "👁️ Show issues only",
        "pill_only_issues_tip_b": "Shows only rows with critical errors or warnings in the chunk table (uncheck to view clean chunks as well).",
        "pill_restore_out": "📦 Copy to pdf_out/ after reset",
        "pill_restore_out_tip_t": "📦 Auto-copy to pdf_out/ after reset",
        "pill_restore_out_tip_b": "After running reset (--reset-bad), automatically copies cleaned working files and progress.json to pdf_out/, ready to resume in Aquarius Codex Pro.",
        "hex_books_t": "📚 Books",
        "hex_books_sub_init": "ready to audit",
        "hex_books_tip_t": "📚 Scanned books",
        "hex_books_tip_b": "Total number of analyzed translation folders and how many are 100% clean.",
        "hex_chunks_t": "📄 Chunks",
        "hex_chunks_sub_init": "0 with 1:1 PDF",
        "hex_chunks_tip_t": "📄 HTML ↔ PDF Chunks",
        "hex_chunks_tip_b": "Total HTML chunks checked and how many had a matching *_chunk_N.pdf pair for 1:1 length comparison.",
        "hex_crit_t": "❌ Critical",
        "hex_crit_sub_init": "truncated / lang",
        "hex_crit_tip_t": "❌ Critical errors",
        "hex_crit_tip_b": "Chunks with truncated text (<72% of source), broken endings, foreign language leaks, missing TOC chapters, or multi-paragraph duplicates.",
        "hex_warn_t": "⚠️ Warnings",
        "hex_warn_sub_init": "dups / artifacts",
        "hex_warn_tip_t": "⚠️ Warnings",
        "hex_warn_tip_b": "Chunks with minor duplicate paragraphs, unformatted <p> headings, HTML/OCR artifacts, glued verse, or bulleted dialogues.",
        "btn_scan": "START ANALYSIS",
        "btn_scanning": "ANALYZING...",
        "btn_stop": "STOP",
        "prog_stopping": "Stopping the analysis…",
        "prog_cancelled": "⏹ Analysis stopped — previous results unchanged.",
        "btn_reset_all": "RESET BAD CHUNKS",
        "btn_reset_trunc": "✂️ RESET TRUNCATED",
        "mode_multi": "☑️ Selected books",
        "mode_multi_tip_t": "☑️ Selected books",
        "mode_multi_tip_b": "Tick only the books in backup/ you want to analyse.",
        "sort_lbl": "Sort:",
        "sort_name_asc": "Name A→Z",
        "sort_name_desc": "Name Z→A",
        "sort_created_desc": "Created — newest",
        "sort_created_asc": "Created — oldest",
        "sort_modified_desc": "Modified — newest",
        "sort_modified_asc": "Modified — oldest",
        "reset_one_btn": "🔄 Re-translate this chunk",
        "reset_one_t": "Re-translate chunk #{idx}",
        "reset_one_b": "Book: {name}\nChunk #{idx} will be detached from progress.json (the file goes to _ACX_analizy/reset_… and can be restored).\n\nThen run a quick rebuild with „🔁 Translate missing & repair” enabled — the chunk will be translated again.\n• {restore_note}",
        "sel_all": "☑️ Select all",
        "sel_none": "⬜ Clear",
        "sel_count": "{n} of {tot} selected",
        "sel_created": "cr.",
        "sel_modified": "mod.",
        "err_no_sel_t": "Nothing selected",
        "err_no_sel_b": "Tick at least one book to analyse.",
        "btn_reset_both": "🔧✂️ DAMAGED + TRUNCATED",
        "btn_reset_warn": "⚠️ RESET WARNINGS",
        "tip_reset_warn_t": "⚠️ Reset all warnings",
        "tip_reset_warn_b": "Detaches in progress.json and moves to _ACX_analizy/reset_* all chunks with warnings (⚠️) across analyzed books for re-translation in Aquarius Codex Pro.",
        "btn_book_reset_warn_none": "⚠️ No warnings",
        "btn_book_reset_warn_cnt": "⚠️ Reset warnings ({n})",
        "tip_reset_book_warn_t": "⚠️ Reset this book's warnings",
        "tip_reset_book_warn_b": "Detaches in progress.json and moves to _ACX_analizy/reset_* all warning chunks (⚠️) in the selected book so rebuild re-translates them.",
        "reset_warn_single_t": "⚠️ Confirm warnings reset (--reset-warnings)",
        "reset_warn_single_b": "Book: {name}\nWarning chunks to detach from progress.json ({cnt}):\n{list}\n\n• A backup copy progress.json.bak will be created\n• HTML files will be moved to _ACX_analizy/reset_* (restorable)\n• {restore_note}",
        "reset_warn_all_t": "⚠️ Reset all warning chunks",
        "reset_warn_all_b": "All warning chunks (⚠️) will be reset in {cnt} book(s):\n\n{lines}\n\nA progress.json.bak backup will be created and HTML files moved to _ACX_analizy/reset_*.{extra}",
        "btn_load_saved": "📥 LOAD SAVED",
        "load_saved_tip_t": "📥 Load saved analysis",
        "load_saved_tip_b": "Shows the latest saved analysis of the books (same scope as scanning: whole folder / one / selected) without scanning again. Every analysis is saved in the book folder (_ACX_analizy).",
        "cmp_snap_tip_t": "📄 Saved analysis",
        "cmp_snap_tip_b": "Pick a saved analysis (e.g. from before re-translation) to compare it with the current state of the same book.",
        "snap_title": "📄 Saved analyses",
        "snap_intro": "Pick an analysis to compare (newest first). Analyses are saved automatically in the book folder.",
        "snap_other": "📂 Other file…",
        "snap_none": "No saved analyses — run an analysis and it will be saved automatically.",
        "snap_saved": "saved",
        "snap_load_t": "📥 Saved analysis",
        "snap_loaded": "Loaded saved analysis ({n} books) — no rescan",
        "reset_both_t": "🔧✂️ Reset damaged and truncated chunks",
        "reset_both_b": "Critical (damaged) chunks and chunks with truncated text will be removed and unpinned in progress.json for re-translation — {cnt} book(s):\n\n{lines}\n\nA progress.json.bak backup will be created for each book.{extra}",
        "reset_trunc_t": "✂️ Reset chunks with truncated text",
        "reset_trunc_b": "Chunks with truncated sentences (not fixed by assembly) will be removed and unpinned in progress.json for re-translation — {cnt} book(s):\n\n{lines}\n\nA progress.json.bak backup will be created for each book.{extra}",
        "btn_save_report": "SAVE REPORT",
        "btn_open_reports": "📂 OPEN REPORTS",
        "prog_ready": "Ready",
        "prog_scanning": "Scanning folder structure...",
        "prog_error": "Error",
        "prog_done": "Done · {books} books · {chunks} chunks",
        "books_panel_title": "📚 Results by book",
        "empty_books_title": "No scan results yet",
        "empty_books_desc": "Choose the entire <b>backup/</b> folder or a single book and click <b>START ANALYSIS</b>.",
        "no_chunks_title": "No HTML chunks found",
        "no_chunks_desc": "The selected folder contains no *_chunk_*.html files.",
        "no_subfolders_opt": "— no chunk folders in backup/ (use 📂 Browse) —",
        "tab_table": "📊 Chunks table",
        "tab_report": "📋 Text report",
        "btn_copy_report": "📋 Copy report",
        "btn_copied": "✓ Copied!",
        "btn_book_folder": "📂 Folder",
        "btn_book_report": "💾 Report",
        "btn_book_report_tip_t": "💾 Save this book's report",
        "btn_book_report_tip_b": "Saves a report for the selected book only as <book_name>_raport_date_time.txt.",
        "btn_book_reset_none": "🔧 No critical issues",
        "btn_book_reset_cnt": "🔧 Reset critical ({n})",
        "btn_book_restore": "📦 Restore to pdf_out/",
        "m_sync": "☁️ Cloud backup",
        "btn_book_copy": "📑 Copy",
        "btn_copy_target": "📑 Make copy",
        "copy_target_tip_t": "Copy the folder",
        "copy_target_tip_b": "Copies the whole selected folder (all of backup/ or a single book) beside the original as \"… — kopia 1\", \"— kopia 2\"… The original stays unchanged.",
        "copy_target_confirm_t": "📑 Copy this folder?",
        "copy_target_confirm_b": "The whole folder will be copied:\n{path}\n\nThe copy is created beside it as \"{name} — kopia N\". For the whole backup/ this may take a few minutes and a lot of disk space.",
        "copy_btn_yes": "📑 Copy",
        "copy_no_target": "Choose a folder first (📂 Browse).",
        "copy_running_t": "📑 Copying backup…",
        "copy_running_b": "Creating a copy of:\n{name}\n\nLarge books may take a few minutes.",
        "copy_ok_t": "✅ Copy ready",
        "copy_ok_b": "Copy created:\n{dest}\n\nFiles: {files} · {size}\n\nThe original is unchanged. The copy appears in the list after the next scan.",
        "copy_err_t": "❌ Copy failed",
        "copy_partial_t": "⚠️ INCOMPLETE copy",
        "copy_partial_b": "{count} files were not copied — they disappeared or changed during copying (e.g. chunks reset at the same time):\n{files}\n\nThe incomplete copy was renamed to:\n{dest}\n\nDo not use it as a backup — delete it and make the copy again.",
        "busy_reset": "A copy or sync of this book is running — wait until it finishes before resetting chunks.",
        "sync_title": "☁️ Sync backup to cloud",
        "sync_desc": "Syncs the backup/ folder with a cloud folder (e.g. Google Drive) — also between several computers. The unit is a whole book. Nothing is deleted. If the same book changed both here and in the cloud, the local version is kept as \"… — kopia N\" and the whole book is downloaded from the cloud.",
        "sync_dest_lbl": "Cloud destination folder:",
        "sync_pick": "📂 Browse",
        "sync_reports": "📄 Also send reports (Raports/)",
        "sync_btn": "☁️ SYNC NOW",
        "sync_skipped": "⏭️ Skipped when uploading (the cloud has a newer version — use \"Both ways\" or \"Download\"):",
        "sync_conflicts": "⚠️ Conflicts — local version kept as a copy, cloud version downloaded:",
        "sync_btn_both": "🔄 BOTH WAYS",
        "sync_btn_down": "⬇️ Download",
        "sync_btn_up": "⬆️ Upload",
        "sync_last": "Last sync: {when}",
        "sync_never": "Never synced yet.",
        "sync_running": "⏳ Syncing… {pct}% — {msg}",
        "sync_done": "✅ Done ({secs} s): ⬆️ sent {up} files ({size_up}), ⬇️ received {down} files ({size_down}), errors: {errors}.",
        "sync_err": "❌ Error: {msg}",
        "sync_no_dest": "Choose a destination folder.",
        "sync_busy": "Another operation is running — please wait.",
        "empty_table_title": "Diagnostic chunk table",
        "empty_table_desc": "Run the analysis to view 1:1 (HTML ↔ PDF) statistics and all detected issues.",
        "pick_book_title": "Select a book on the left",
        "pick_book_desc": "Its 1:1 chunk table will appear here.",
        "book_no_chunks_title": "No *_chunk_*.html files",
        "book_no_chunks_desc": "This subfolder contains no translated chunks.",
        "all_clean_title": "✅ All {n} chunks are 100% clean!",
        "all_clean_desc": "Zero truncated pages, zero language leaks, zero duplicates or artifacts.<br>Uncheck <b>👁️ Issues only</b> to inspect stats for all chunks.",
        "th_chunk": "Chunk",
        "th_html": "HTML ch.",
        "th_pdf": "PDF ch.",
        "th_ratio": "Ratio",
        "th_status": "Status / Detected issues",
        "na": "n/a",
        "report_placeholder": "Run the analysis to generate a text report...",
        "footer_tip": "Tip: You can drag and drop any backup folder into the top panel.",
        "footer_dropped": "Dropped folder: {path}",
        "footer_summary": "Last audit: {at} | Books: {books} | Critical: {crit} | Warnings: {warn}",
        "stat_books_clean": "{ok} 100% clean",
        "stat_chunks_pdf": "{pdf} with 1:1 PDF",
        "stat_crit_fix": "{n} book(s) to fix",
        "stat_crit_zero": "zero truncations / leaks",
        "stat_warn_some": "dups / artifacts",
        "stat_warn_zero": "clean structure",
        "book_meta_fmt": "{chunks} chunks ({pdf} PDF)",
        "book_toolbar_fmt": "📖 {name} ({chunks} chunks)",
        "modal_close": "Close",
        "modal_cancel": "Cancel",
        "modal_confirm_reset": "🔧 Yes, reset",
        "err_no_path_t": "Missing path",
        "err_no_path_b": "Please select the backup/ directory or a specific book subfolder before starting.",
        "err_scan_t": "Analysis error",
        "err_scan_b": "Failed to complete the analysis.",
        "restore_ok_t": "Restored to pdf_out/",
        "restore_ok_hint": "You can now launch Aquarius Codex Pro for this book — it will resume only the missing chunks without re-translating the rest.",
        "restore_err_t": "Restore error",
        "restore_err_b": "Could not copy files.",
        "reset_single_t": "🔧 Confirm chunk reset (--reset-bad)",
        "reset_single_b": "Book: {name}\nCritical chunks to delete and detach from progress.json ({cnt}):\n{list}\n\n• A backup copy progress.json.bak will be created\n• Broken HTML files will be removed\n• {restore_note}",
        "reset_note_copy": "Folder contents will be copied straight into pdf_out/ for resuming.",
        "reset_note_keep": "Files will stay in backup/ (you can click \"Restore to pdf_out/\" later).",
        "reset_all_t": "🔧 Reset all bad chunks",
        "reset_all_b": "Critical chunks will be reset in {cnt} book(s):\n\n{lines}\n\nA progress.json.bak backup will be created for each book.{extra}",
        "reset_all_extra": "\nFiles will be copied to pdf_out/ after reset.",
        "reset_no_prog_t": "Missing progress.json",
        "reset_no_prog_b": "No *_progress.json file was found in the folders with critical errors.",
        "reset_done_t": "Reset complete",
        "reset_err_t": "Reset error",
        "reset_err_b": "Failed to reset chunks.",
        "save_ok_t": "Report saved",
        "save_book_ok_t": "Book report saved",
        "save_ok_b": "Report saved to:\n{path}",
        "save_err_t": "Save error",
        "info_modal_t": "ℹ️ How Backup Diagnostics Work",
        "info_modal_b": (
            "Aquarius Codex Pro · Backup Analyzer compares each HTML chunk in backup/ 1:1 against its original *_chunk_N.pdf.\n\n"
            "Critical issues (❌):\n"
            "• Truncated text — output HTML has under 72% of original PDF characters.\n"
            "• Abrupt ending / broken sentence continuity inside a chunk.\n"
            "• Foreign language leak (checked paragraph-by-paragraph) — detects EN/PT leaks or untranslated PDF blocks.\n"
            "• Missing Table of Contents (TOC) chapters and large multi-paragraph duplicate blocks.\n\n"
            "Warnings (⚠️):\n"
            "• Minor duplicate paragraphs, unformatted chapter headings (<p> instead of <h2>), glued poetry lines.\n"
            "• HTML/OCR artifacts (<DRAFT_HTML>, paragraph>, .p>, $\\hat{E}$) and bulleted dialogues (•).\n\n"
            "Reset bad chunks (--reset-bad):\n"
            "Creates progress.json.bak, deletes only broken HTML files, and detaches them in progress.json so resuming re-translates only those chunks."
        ),
        "file_filter_txt": "Text files (*.txt)",
        "hex_score_t": "⭐ Score",
        "hex_score_sub_init": "0–100 scale",
        "hex_score_tip_t": "⭐ Average Quality Score (0–100)",
        "hex_score_tip_b": "Combined quality score covering chunk health, final HTML/PDF audit, images & AI captions, and 4-col glossary / SQLite compliance.",
        "tab_final": "📘 Final Book",
        "tab_compare": "⚖️ Compare A vs B",
        "click_row_hint": "💡 Click any chunk row to inspect exact quoted excerpts of detected issues and chunk preview.",
        "chunk_modal_title": "🔍 Chunk #{idx} Inspector — {name}",
        "chunk_modal_no_issues": "✅ No issues detected in this chunk.",
        "chunk_modal_snippets_hdr": "Detected issues & exact quotes:",
        "chunk_modal_preview_hdr": "Chunk text preview:",
        "final_no_book": "Select a book on the left to inspect its final HTML/PDF audit, images, glossary, and SQLite history.",
        "final_card_html_pdf": "📘 Final Book (HTML + PDF) & TOC Bookmarks",
        "final_card_imgs": "🖼️ Images, Visual Duplicates (dHash) & Vision Captions",
        "final_card_gloss": "📖 4-Col Glossary & SQLite Version History",
        "final_card_score": "⭐ Quality Score Breakdown (0–100)",
        "final_issues_hdr": "Detected issues in final book file:",
        "final_no_issues": "✅ Final book file, bookmarks, images, and glossary have zero issues!",
        "final_missing_html": "No compiled final *.html found in this folder (audit based on chunks).",
        "cmp_title": "⚖️ Model Comparator A vs B (same book)",
        "cmp_pick_a": "Version A:",
        "cmp_pick_b": "Version B:",
        "cmp_btn_run": "⚖️ COMPARE A vs B",
        "cmp_btn_save": "💾 Save comparison",
        "cmp_running": "Comparing A vs B...",
        "cmp_err_same": "Please select two different backup folders (A and B).",
        "cmp_winner_lbl": "🏆 Winner:",
        "cmp_tie": "TIE",
        "cmp_th_sim": "Similarity",
        "cmp_th_win": "Better",
        "cmp_click_hint": "💡 Click any chunk row below to inspect Text A vs Text B side-by-side.",
        "cmp_diff_modal_t": "⚖️ Chunk #{idx} Side-by-Side (A vs B)",
        "stat_score_grade": "average score",
    },
    "zh": {
        "m_file": "文件",
        "m_browse": "📂 选择目录 / 书籍...",
        "m_save_report": "💾 保存报告 (.txt)...",
        "m_whole_backup_report": "📚 读取完整备份报告",
        "m_open_txt_report": "📂 打开报告 (.txt)...",
        "btn_whole_backup_report": "📚 完整备份报告",
        "tip_whole_backup_report_t": "📚 完整备份报告",
        "tip_whole_backup_report_b": "无需重新扫描，载入 backup/ 中所有书籍的最新分析并显示汇总表与完整报告。",
        "btn_open_txt_report": "📂 打开报告 (.txt)",
        "tip_open_txt_report_t": "📖 打开已保存报告 (.txt)",
        "tip_open_txt_report_b": "直接打开 Raports/ 中的任意 .txt 报告文件。",
        "whole_backup_loaded": "📚 完整备份报告：{n} 本书（无保存：{missing}）",
        "txt_report_loaded": "📖 已打开报告：{name}",
        "m_open_backup": "📦 打开 backup/ 文件夹",
        "m_open_out": "📁 打开 pdf_out/ 文件夹",
        "m_exit": "❌ 退出",
        "m_info": "ℹ️ 诊断说明",
        "m_manual": "📘 使用手册",
        "m_lang": "语言 🌐",
        "m_support": "支持 ❤️",
        "m_kofi": "☕ 请作者喝咖啡 (Ko-fi)",
        "m_tiktok": "🎵 TikTok (@jogin87)",
        "topbar_ver": "Aquarius Codex Pro · 备份诊断器 v__APP_VERSION__",
        "hdr_title": "AQUARIUS CODEX PRO - BACKUP ANALYZER",
        "hdr_sub": "HTML ↔ PDF 1:1 分块审计 · 自动检测截断页面、外语残留、重复段落与 OCR 伪影",
        "mode_all": "📁 整个 backup/ 目录",
        "mode_all_tip_t": "📁 整个 backup/ 目录",
        "st_files": "📂 正在加载书籍文件和术语表",
        "st_sqlite": "🗄️ 正在检查术语历史（SQLite）",
        "st_read_chunks": "📖 正在加载 HTML 分块 {cur}/{tot}",
        "st_headers": "🔎 正在检测原文页眉页脚",
        "st_toc_heads": "📑 正在检查分块中的目录标题",
        "st_chunks": "🔬 正在分析分块 {cur}/{tot}",
        "st_final_html": "📘 最终 HTML：篇幅、目录、标题",
        "st_source": "📚 正在与原文比对目录和章节",
        "st_images": "🖼️ 图片和说明",
        "st_final_pdf": "📄 最终 PDF：封面、书签、页面",
        "st_score": "🧮 正在计算质量评分和报告",
        "tip_scan_t": "▶ 开始分析",
        "tip_scan_b": "检查所选书籍：每个分块（截断、循环、未翻译、泄漏）、最终 HTML 和 PDF、目录、书签、图片和术语表。进度条显示阶段和百分比。",
        "tip_stop_t": "⏹ 停止",
        "tip_stop_b": "在当前分块后停止分析，已检查书籍的结果会保留。",
        "tip_save_report_t": "💾 保存报告",
        "tip_save_report_b": "将完整文本报告保存到 Raports 文件夹。",
        "tip_open_reports_t": "📂 打开报告",
        "tip_open_reports_b": "打开保存报告的 Raports 文件夹。",
        "tip_reset_all_t": "🔧 重置损坏",
        "tip_reset_all_b": "删除所有已分析书籍中有严重错误的分块。下次翻译（继续）时会重新翻译。progress.json 会保留 .bak 备份。",
        "tip_reset_trunc_t": "✂️ 重置截断",
        "tip_reset_trunc_b": "删除译文明显短于原文（被截断）的分块，下次翻译时重新处理。",
        "tip_reset_both_t": "🔧✂️ 损坏 + 截断",
        "tip_reset_both_b": "一键重置损坏和截断的分块。勾选“📦 复制到 pdf_out/”即可直接继续翻译。",
        "tip_refresh_sort_t": "🔄 刷新列表",
        "tip_refresh_sort_b": "按所选顺序重新加载 backup/ 中的书籍列表。",
        "tip_sel_all_t": "☑️ 全选",
        "tip_sel_all_b": "选中列表中的所有书籍进行分析。",
        "tip_sel_none_t": "⬜ 取消选择",
        "tip_sel_none_b": "取消所有书籍的选择。",
        "tip_tab_table_t": "📊 分块表",
        "tip_tab_table_b": "所选书籍的分块及状态。点击一行可查看错误片段。",
        "tip_tab_final_t": "📘 最终文件",
        "tip_tab_final_b": "成书审核：篇幅、目录、PDF 书签、标题、图片和评分。",
        "tip_tab_compare_t": "⚖️ 比较 A 与 B",
        "tip_tab_compare_b": "比较书籍的两个版本（例如重建前后）。",
        "tip_tab_report_t": "📋 文本报告",
        "tip_tab_report_b": "完整的文本分析报告。",
        "tip_copy_report_t": "📋 复制报告",
        "tip_copy_report_b": "将文本报告复制到剪贴板。",
        "tip_report_bug_t": "🐞 报告错误",
        "tip_report_bug_b": "向作者发送问题描述、日志末尾及所选书籍信息（API 密钥、邮箱和用户名会自动隐藏）。",
        "tip_book_folder_t": "📂 文件夹",
        "tip_book_folder_b": "打开所选书籍的备份文件夹。",
        "tip_reset_book_t": "🔧 重置严重错误",
        "tip_reset_book_b": "仅重置所选书籍中有严重错误的分块。然后开始翻译并选择“继续”。",
        "tip_restore_book_t": "📦 恢复到 pdf_out/",
        "tip_restore_book_b": "将分块、progress.json、封面、术语表和图片从备份复制到 pdf_out/，以便继续翻译而不是从头开始。",
        "tip_copy_book_t": "📑 副本",
        "tip_copy_book_b": "在 backup/ 中创建所选书籍文件夹的副本。",
        "tip_cmp_dir_t": "📂 选择文件夹",
        "tip_cmp_dir_b": "选择要比较的书籍版本文件夹。",
        "tip_cmp_run_t": "⚖️ 比较",
        "tip_cmp_run_b": "比较 A 与 B：评分、严重错误、警告、目录和书签。",
        "tip_cmp_save_t": "💾 保存比较",
        "tip_cmp_save_b": "将 A 与 B 的比较保存到 Raports 文件夹。",
        "mode_all_tip_b": "扫描所选根目录下的所有书籍翻译子文件夹（默认 ./backup）。",
        "mode_single": "📖 单本指定书籍",
        "mode_single_tip_t": "📖 单本指定书籍",
        "mode_single_tip_b": "仅扫描一个指定的书籍翻译目录（例如 backup\\HY_3_Missionarios_da_Luz_PL）。",
        "refresh_tip_t": "🔄 刷新列表",
        "refresh_tip_b": "重新扫描 ./backup 中的书籍子目录。",
        "path_placeholder": "backup/ 或书籍子目录路径（也可直接拖拽文件夹到此处）",
        "btn_browse": "📂 选择",
        "btn_browse_tip_t": "📂 选择文件夹",
        "btn_browse_tip_b": "选择主 backup/ 目录或单本书籍的翻译目录。",
        "btn_open_dir_tip_t": "📁 在资源管理器中打开",
        "btn_open_dir_tip_b": "在系统文件管理器中打开当前选中的路径。",
        "pill_only_issues": "👁️ 仅显示问题",
        "pill_only_issues_tip_t": "👁️ 表格仅显示异常分块",
        "pill_only_issues_tip_b": "仅在分块表格中显示严重错误或警告行（取消勾选可查看全部正常分块）。",
        "pill_restore_out": "📦 重置后复制到 pdf_out/",
        "pill_restore_out_tip_t": "📦 重置后自动复制到 pdf_out/",
        "pill_restore_out_tip_b": "执行重置 (--reset-bad) 后自动将清理后的工作文件和 progress.json 复制到 pdf_out/，便于在主程序中立即续翻。",
        "hex_books_t": "📚 书籍",
        "hex_books_sub_init": "等待审计",
        "hex_books_tip_t": "📚 已扫描书籍",
        "hex_books_tip_b": "已分析的翻译目录总数以及 100% 干净的书籍数量。",
        "hex_chunks_t": "📄 分块",
        "hex_chunks_sub_init": "0 个 PDF 1:1",
        "hex_chunks_tip_t": "📄 HTML ↔ PDF 分块",
        "hex_chunks_tip_b": "已检查的 HTML 分块总数，以及匹配到 *_chunk_N.pdf 进行 1:1 长度比对的数量。",
        "hex_crit_t": "❌ 严重错误",
        "hex_crit_sub_init": "截断 / 语种",
        "hex_crit_tip_t": "❌ 严重错误",
        "hex_crit_tip_b": "存在文本截断 (<72%)、句子中断、外语残留、缺失目录章节或大段重复的分块。",
        "hex_warn_t": "⚠️ 警告",
        "hex_warn_sub_init": "重复 / 伪影",
        "hex_warn_tip_t": "⚠️ 警告",
        "hex_warn_tip_b": "存在少量重复段落、未格式化 <p> 标题、HTML/OCR 伪影、粘连诗句或列表式对话的分块。",
        "btn_scan": "开始分析",
        "btn_scanning": "正在分析...",
        "btn_stop": "停止",
        "prog_stopping": "正在停止分析…",
        "prog_cancelled": "⏹ 分析已停止——之前的结果保持不变。",
        "btn_reset_all": "重置损坏分块",
        "btn_reset_trunc": "✂️ 重置截断分块",
        "mode_multi": "☑️ 所选书籍",
        "mode_multi_tip_t": "☑️ 所选书籍",
        "mode_multi_tip_b": "在列表中仅勾选 backup/ 中需要分析的书籍。",
        "sort_lbl": "排序：",
        "sort_name_asc": "名称 A→Z",
        "sort_name_desc": "名称 Z→A",
        "sort_created_desc": "创建时间——最新",
        "sort_created_asc": "创建时间——最早",
        "sort_modified_desc": "修改时间——最新",
        "sort_modified_asc": "修改时间——最早",
        "reset_one_btn": "🔄 重新翻译此分块",
        "reset_one_t": "重新翻译分块 #{idx}",
        "reset_one_b": "书籍：{name}\n分块 #{idx} 将从 progress.json 中移除（文件移至 _ACX_analizy/reset_…，可恢复）。\n\n然后启用「🔁 补译并修复」运行快速重建 — 该分块将重新翻译。\n• {restore_note}",
        "sel_all": "☑️ 全选",
        "sel_none": "⬜ 清除",
        "sel_count": "已选 {n} / {tot}",
        "sel_created": "创建",
        "sel_modified": "修改",
        "err_no_sel_t": "未选择",
        "err_no_sel_b": "请至少勾选一本书进行分析。",
        "btn_reset_both": "🔧✂️ 重置损坏 + 截断",
        "btn_reset_warn": "⚠️ 重置警告分块",
        "tip_reset_warn_t": "⚠️ 重置所有警告分块",
        "tip_reset_warn_b": "在 progress.json 中解绑所有含警告（⚠️）的分块并将其移至 _ACX_analizy/reset_*，以便重新翻译。",
        "btn_book_reset_warn_none": "⚠️ 无警告",
        "btn_book_reset_warn_cnt": "⚠️ 重置警告 ({n})",
        "tip_reset_book_warn_t": "⚠️ 重置本书警告分块",
        "tip_reset_book_warn_b": "在 progress.json 中解绑并将本书所有含警告（⚠️）的分块移至 _ACX_analizy/reset_*。",
        "reset_warn_single_t": "⚠️ 确认重置警告分块 (--reset-warnings)",
        "reset_warn_single_b": "书籍：{name}\n将从 progress.json 解绑的警告分块 ({cnt})：\n{list}\n\n• 将创建 progress.json.bak 备份\n• HTML 文件将移至 _ACX_analizy/reset_*（可恢复）\n• {restore_note}",
        "reset_warn_all_t": "⚠️ 重置所有警告分块",
        "reset_warn_all_b": "将重置 {cnt} 本书中所有含警告（⚠️）的分块：\n\n{lines}\n\n每本书都会创建 progress.json.bak 备份，HTML 文件将移至 _ACX_analizy/reset_*。{extra}",
        "btn_load_saved": "📥 载入已保存",
        "load_saved_tip_t": "📥 载入已保存的分析",
        "load_saved_tip_b": "无需重新扫描，显示书籍最近一次保存的分析（范围与扫描相同：整个目录 / 单本 / 所选）。每次分析都会保存在书籍文件夹（_ACX_analizy）中。",
        "cmp_snap_tip_t": "📄 已保存的分析",
        "cmp_snap_tip_b": "选择已保存的分析（例如重新翻译之前的），与同一本书的当前状态进行对比。",
        "snap_title": "📄 已保存的分析",
        "snap_intro": "选择要对比的分析（最新在上）。分析会自动保存在书籍文件夹中。",
        "snap_other": "📂 其他文件…",
        "snap_none": "没有已保存的分析——运行分析后会自动保存。",
        "snap_saved": "保存于",
        "snap_load_t": "📥 已保存的分析",
        "snap_loaded": "已载入保存的分析（{n} 本书）——未重新扫描",
        "reset_both_t": "🔧✂️ 重置损坏及截断的分块",
        "reset_both_b": "将删除 {cnt} 本书中的严重（损坏）分块及文本截断的分块，并在 progress.json 中取消完成标记以便重新翻译：\n\n{lines}\n\n每本书都会先创建 progress.json.bak 备份。{extra}",
        "reset_trunc_t": "✂️ 重置文本截断的分块",
        "reset_trunc_b": "将删除 {cnt} 本书中句子被截断（组装时未修复）的分块，并在 progress.json 中取消完成标记以便重新翻译：\n\n{lines}\n\n每本书都会先创建 progress.json.bak 备份。{extra}",
        "btn_save_report": "保存报告",
        "btn_open_reports": "📂 打开报告文件夹",
        "prog_ready": "就绪",
        "prog_scanning": "正在扫描文件夹结构...",
        "prog_error": "错误",
        "prog_done": "完成 · {books} 本书 · {chunks} 个分块",
        "books_panel_title": "📚 按书籍查看结果",
        "empty_books_title": "暂无扫描结果",
        "empty_books_desc": "选择整个 <b>backup/</b> 目录或单本书籍，然后点击 <b>开始分析</b>。",
        "no_chunks_title": "未找到 HTML 分块",
        "no_chunks_desc": "所选目录中没有 *_chunk_*.html 文件。",
        "no_subfolders_opt": "— backup/ 中无分块目录（请点击 📂 选择）—",
        "tab_table": "📊 分块表格",
        "tab_report": "📋 文本报告",
        "btn_copy_report": "📋 复制报告",
        "btn_copied": "✓ 已复制！",
        "btn_book_folder": "📂 目录",
        "btn_book_report": "💾 报告",
        "btn_book_report_tip_t": "💾 保存本书报告",
        "btn_book_report_tip_b": "仅保存当前选中书籍的诊断报告（文件名自动包含书名与时间戳）。",
        "btn_book_reset_none": "🔧 无严重错误",
        "btn_book_reset_cnt": "🔧 重置严重分块 ({n})",
        "btn_book_restore": "📦 恢复到 pdf_out/",
        "m_sync": "☁️ 云端备份",
        "btn_book_copy": "📑 复制",
        "btn_copy_target": "📑 创建副本",
        "copy_target_tip_t": "复制文件夹",
        "copy_target_tip_b": "将所选文件夹（整个 backup/ 或单本书）复制到原文件夹旁，命名为「… — kopia 1」「— kopia 2」… 原文件夹保持不变。",
        "copy_target_confirm_t": "📑 复制此文件夹？",
        "copy_target_confirm_b": "将复制整个文件夹：\n{path}\n\n副本将创建在旁边，名为「{name} — kopia N」。复制整个 backup/ 可能需要几分钟并占用较多磁盘空间。",
        "copy_btn_yes": "📑 复制",
        "copy_no_target": "请先选择文件夹（📂 选择）。",
        "copy_running_t": "📑 正在复制备份…",
        "copy_running_b": "正在复制文件夹：\n{name}\n\n大型书籍可能需要几分钟。",
        "copy_ok_t": "✅ 复制完成",
        "copy_ok_b": "已创建副本：\n{dest}\n\n文件：{files} · {size}\n\n原文件夹未改动。重新扫描后副本会出现在列表中。",
        "copy_err_t": "❌ 复制失败",
        "copy_partial_t": "⚠️ 副本不完整",
        "copy_partial_b": "有 {count} 个文件未能复制——它们在复制过程中被删除或更改（例如同时重置了分块）：\n{files}\n\n不完整的副本已重命名为：\n{dest}\n\n请勿将其作为备份——删除后重新复制。",
        "busy_reset": "正在复制或同步此书——请等待完成后再重置分块。",
        "sync_title": "☁️ 备份同步到云端",
        "sync_desc": "将 backup/ 文件夹与云端文件夹（如 Google 云端硬盘）同步——也适用于多台电脑。以整本书为单位，不删除任何文件。若同一本书在本地和云端都有改动，本地版本会保留为「… — kopia N」，并从云端下载整本书。",
        "sync_dest_lbl": "云端目标文件夹：",
        "sync_pick": "📂 选择",
        "sync_reports": "📄 同时上传报告（Raports/）",
        "sync_btn": "☁️ 立即同步",
        "sync_skipped": "⏭️ 上传时跳过（云端有更新版本——请使用「双向同步」或「下载」）：",
        "sync_conflicts": "⚠️ 冲突——本地版本已保留为副本，并下载了云端版本：",
        "sync_btn_both": "🔄 双向同步",
        "sync_btn_down": "⬇️ 下载",
        "sync_btn_up": "⬆️ 上传",
        "sync_last": "上次同步：{when}",
        "sync_never": "尚未同步。",
        "sync_running": "⏳ 同步中… {pct}% — {msg}",
        "sync_done": "✅ 完成（{secs} 秒）：⬆️ 上传 {up} 个文件（{size_up}），⬇️ 下载 {down} 个文件（{size_down}），错误：{errors}。",
        "sync_err": "❌ 错误：{msg}",
        "sync_no_dest": "请选择目标文件夹。",
        "sync_busy": "另一个操作正在进行，请稍候。",
        "empty_table_title": "分块诊断表格",
        "empty_table_desc": "运行分析后，此处将显示 HTML ↔ PDF 1:1 统计及检测到的问题。",
        "pick_book_title": "请从左侧选择一本书",
        "pick_book_desc": "此处将显示该书的 1:1 分块明细。",
        "book_no_chunks_title": "缺少 *_chunk_*.html 文件",
        "book_no_chunks_desc": "该子目录中没有已翻译的分块。",
        "all_clean_title": "✅ 全部 {n} 个分块 100% 干净！",
        "all_clean_desc": "无截断页面、无外语残留、无重复段落与伪影。<br>取消勾选 <b>👁️ 仅显示问题</b> 可查看所有分块统计。",
        "th_chunk": "分块",
        "th_html": "HTML 字符",
        "th_pdf": "PDF 字符",
        "th_ratio": "比例",
        "th_status": "状态 / 检测到的问题",
        "na": "无",
        "report_placeholder": "运行分析以生成文本报告...",
        "footer_tip": "提示：可直接将任意备份文件夹拖拽到上方控制面板。",
        "footer_dropped": "已拖入目录：{path}",
        "footer_summary": "最近审计：{at} | 书籍：{books} | 严重：{crit} | 警告：{warn}",
        "stat_books_clean": "{ok} 本 100% 干净",
        "stat_chunks_pdf": "{pdf} 个含 PDF 1:1",
        "stat_crit_fix": "{n} 本需要修复",
        "stat_crit_zero": "无截断 / 无残留",
        "stat_warn_some": "重复 / 伪影",
        "stat_warn_zero": "结构干净",
        "book_meta_fmt": "{chunks} 分块 ({pdf} PDF)",
        "book_toolbar_fmt": "📖 {name} ({chunks} 个分块)",
        "modal_close": "关闭",
        "modal_cancel": "取消",
        "modal_confirm_reset": "🔧 确认重置",
        "err_no_path_t": "缺少路径",
        "err_no_path_b": "请在开始分析前选择 backup/ 目录或具体的书籍子文件夹。",
        "err_scan_t": "分析出错",
        "err_scan_b": "无法完成诊断分析。",
        "restore_ok_t": "已恢复到 pdf_out/",
        "restore_ok_hint": "现在可以启动 Aquarius Codex Pro 主程序处理该书——系统将仅补翻缺失分块，无需重翻其余内容。",
        "restore_err_t": "恢复失败",
        "restore_err_b": "无法复制文件。",
        "reset_single_t": "🔧 确认重置损坏分块 (--reset-bad)",
        "reset_single_b": "书籍：{name}\n将删除并从 progress.json 移除的严重分块 ({cnt})：\n{list}\n\n• 将自动创建 progress.json.bak 备份\n• 损坏的 HTML 文件将被删除\n• {restore_note}",
        "reset_note_copy": "目录内容将自动复制到 pdf_out/ 以供续翻。",
        "reset_note_keep": "文件将保留在 backup/（稍后可点击“恢复到 pdf_out/”）。",
        "reset_all_t": "🔧 重置所有损坏分块",
        "reset_all_b": "将重置 {cnt} 本书中的严重错误分块：\n\n{lines}\n\n每本书都会先创建 progress.json.bak 备份。{extra}",
        "reset_all_extra": "\n重置后将自动复制文件到 pdf_out/。",
        "reset_no_prog_t": "缺少 progress.json",
        "reset_no_prog_b": "在检测到错误的目录中未找到 *_progress.json 文件。",
        "reset_done_t": "重置完成",
        "reset_err_t": "重置失败",
        "reset_err_b": "未能重置分块。",
        "save_ok_t": "报告已保存",
        "save_book_ok_t": "书籍报告已保存",
        "save_ok_b": "报告文件已保存至：\n{path}",
        "save_err_t": "保存失败",
        "info_modal_t": "ℹ️ 备份诊断工作原理",
        "info_modal_b": (
            "Aquarius Codex Pro · 备份诊断器将 backup/ 中的每个 HTML 分块与其原始 *_chunk_N.pdf 进行 1:1 核验。\n\n"
            "严重错误 (❌)：\n"
            "• 文本截断 — HTML 字数低于原始 PDF 的 72%。\n"
            "• 结尾中断或分块内部句子不连贯。\n"
            "• 外语残留（逐段检测）— 捕获未翻译的原文段落或英文/葡文混入。\n"
            "• 目录 (TOC) 章节缺失以及多段落大块重复。\n\n"
            "警告 (⚠️)：\n"
            "• 少量重复段落、未格式化章节标题（<p> 而非 <h2>）、粘连诗句。\n"
            "• HTML/OCR 伪影（<DRAFT_HTML>, paragraph>, .p>, $\\hat{E}$）及项目符号化对话 (•)。\n\n"
            "重置损坏分块 (--reset-bad)：\n"
            "自动创建 progress.json.bak，仅删除损坏的 HTML 并从进度中解绑，续翻时只重新生成缺失分块。"
        ),
        "file_filter_txt": "Text files (*.txt)",
        "hex_score_t": "⭐ 评分",
        "hex_score_sub_init": "0–100 质量分",
        "hex_score_tip_t": "⭐ 平均翻译质量评分 (0–100)",
        "hex_score_tip_b": "综合评估分块完整度、成品 HTML/PDF、插图与 AI 图注，以及 4 列术语表和 SQLite 版本一致性。",
        "tab_final": "📘 成品审计",
        "tab_compare": "⚖️ A/B 对比",
        "click_row_hint": "💡 点击任意分块行，即可查看精确的问题原文摘录与分块预览。",
        "chunk_modal_title": "🔍 分块 #{idx} 详情 — {name}",
        "chunk_modal_no_issues": "✅ 该分块未检测到任何问题。",
        "chunk_modal_snippets_hdr": "检测到的问题及原文摘录：",
        "chunk_modal_preview_hdr": "分块正文开头预览：",
        "final_no_book": "请在左侧选择一本书，以查看成品 HTML/PDF、图片、术语表及 SQLite 审计结果。",
        "final_card_html_pdf": "📘 成品文件 (HTML + PDF) 与目录书签",
        "final_card_imgs": "🖼️ 插图、视觉去重 (dHash) 与 AI 图注",
        "final_card_gloss": "📖 4 列术语表与 SQLite 版本历史",
        "final_card_score": "⭐ 质量评分明细 (0–100)",
        "final_issues_hdr": "成品文件检测到的问题：",
        "final_no_issues": "✅ 成品文件、书签、插图与术语表均无任何异常！",
        "final_missing_html": "此目录中未找到合并后的成品 *.html（当前仅基于分块审计）。",
        "cmp_title": "⚖️ 模型质量对比 A vs B（同一本书）",
        "cmp_pick_a": "版本 A:",
        "cmp_pick_b": "版本 B:",
        "cmp_btn_run": "⚖️ 开始对比 A vs B",
        "cmp_btn_save": "💾 保存对比报告",
        "cmp_running": "正在对比 A vs B...",
        "cmp_err_same": "请选择两个不同的备份目录（A 与 B）。",
        "cmp_winner_lbl": "🏆 胜出：",
        "cmp_tie": "平局",
        "cmp_th_sim": "相似度",
        "cmp_th_win": "更优",
        "cmp_click_hint": "💡 点击下方任意分块行，即可并排对比 A 与 B 的译文内容。",
        "cmp_diff_modal_t": "⚖️ 分块 #{idx} 并排对比 (A vs B)",
        "stat_score_grade": "平均质量分",
    },
    "ru": {
        "m_file": "Файл",
        "m_browse": "📂 Выбрать папку / книгу...",
        "m_save_report": "💾 Сохранить отчёт (.txt)...",
        "m_whole_backup_report": "📚 Отчёт всего бэкапа",
        "m_open_txt_report": "📂 Открыть отчёт (.txt)...",
        "btn_whole_backup_report": "📚 Отчёт всего бэкапа",
        "tip_whole_backup_report_t": "📚 Отчёт всего бэкапа",
        "tip_whole_backup_report_b": "Загружает последние сохранённые анализы (.json) всех книг из backup/ без сканирования и открывает сводную таблицу + полный отчёт.",
        "btn_open_txt_report": "📂 Открыть отчёт (.txt)",
        "tip_open_txt_report_t": "📖 Открыть сохранённый отчёт (.txt)",
        "tip_open_txt_report_b": "Открывает любой сохранённый .txt файл отчёта (например, из Raports/) во вкладке Текстовый отчёт.",
        "whole_backup_loaded": "📚 Отчёт всего бэкапа: {n} книг (без записи: {missing})",
        "txt_report_loaded": "📖 Открыт отчёт: {name}",
        "m_open_backup": "📦 Открыть папку backup/",
        "m_open_out": "📁 Открыть папку pdf_out/",
        "m_exit": "❌ Выход",
        "m_info": "ℹ️ Как работает диагностика",
        "m_manual": "📘 Руководство",
        "m_lang": "Язык 🌐",
        "m_support": "Поддержка ❤️",
        "m_kofi": "☕ Угостить кофе (Ko-fi)",
        "m_tiktok": "🎵 TikTok (@jogin87)",
        "topbar_ver": "Aquarius Codex Pro · Анализатор бэкапов v__APP_VERSION__",
        "hdr_title": "AQUARIUS CODEX PRO - BACKUP ANALYZER",
        "hdr_sub": "Аудит пакетов HTML ↔ PDF 1:1 · Поиск обрывов текста, утечек языка, дублей и артефактов OCR",
        "mode_all": "📁 Вся папка backup/",
        "mode_all_tip_t": "📁 Вся папка backup/",
        "st_files": "📂 загружаю файлы книги и глоссарий",
        "st_sqlite": "🗄️ проверяю историю терминологии (SQLite)",
        "st_read_chunks": "📖 загружаю HTML-пакеты {cur}/{tot}",
        "st_headers": "🔎 ищу колонтитулы в оригинале",
        "st_toc_heads": "📑 проверяю заголовки оглавления в пакетах",
        "st_chunks": "🔬 анализирую пакет {cur}/{tot}",
        "st_final_html": "📘 итоговый HTML: объём, оглавление, заголовки",
        "st_source": "📚 сравниваю оглавление и главы с оригиналом",
        "st_images": "🖼️ изображения и подписи",
        "st_final_pdf": "📄 итоговый PDF: обложка, закладки, страницы",
        "st_score": "🧮 считаю оценку качества и отчёт",
        "tip_scan_t": "▶ Начать анализ",
        "tip_scan_b": "Проверяет выбранные книги: каждый пакет (обрывы, зацикливание, непереведённый текст, утечки), итоговые HTML и PDF, оглавление, закладки, изображения и глоссарий. Полоса показывает этап и процент.",
        "tip_stop_t": "⏹ Стоп",
        "tip_stop_b": "Останавливает анализ после текущего пакета. Результаты уже проверенных книг сохраняются.",
        "tip_save_report_t": "💾 Сохранить отчёт",
        "tip_save_report_b": "Сохраняет полный текстовый отчёт в папку Raports.",
        "tip_open_reports_t": "📂 Открыть отчёты",
        "tip_open_reports_b": "Открывает папку Raports с сохранёнными отчётами.",
        "tip_reset_all_t": "🔧 Сбросить повреждённые",
        "tip_reset_all_b": "Удаляет пакеты с критическими ошибками во всех проанализированных книгах. При следующем переводе (Продолжить) они будут переведены заново. Копия progress.json сохраняется как .bak.",
        "tip_reset_trunc_t": "✂️ Сбросить оборванные",
        "tip_reset_trunc_b": "Удаляет пакеты, перевод которых заметно короче оригинала. При следующем переводе они будут сделаны заново.",
        "tip_reset_both_t": "🔧✂️ Повреждённые + оборванные",
        "tip_reset_both_b": "Сбрасывает повреждённые и оборванные пакеты одним нажатием. Отметьте «📦 Копировать в pdf_out/», чтобы сразу продолжить перевод.",
        "tip_refresh_sort_t": "🔄 Обновить список",
        "tip_refresh_sort_b": "Заново загружает список книг из backup/ в выбранном порядке.",
        "tip_sel_all_t": "☑️ Выбрать все",
        "tip_sel_all_b": "Отмечает все книги в списке для анализа.",
        "tip_sel_none_t": "⬜ Снять выбор",
        "tip_sel_none_b": "Снимает отметку со всех книг.",
        "tip_tab_table_t": "📊 Таблица пакетов",
        "tip_tab_table_b": "Пакеты выбранной книги со статусом. Нажмите строку, чтобы увидеть фрагменты ошибок.",
        "tip_tab_final_t": "📘 Итоговый файл",
        "tip_tab_final_b": "Аудит готовой книги: объём, оглавление, закладки PDF, заголовки, изображения и оценка.",
        "tip_tab_compare_t": "⚖️ Сравнить A и B",
        "tip_tab_compare_b": "Сравнивает две версии книги (например, до и после пересборки).",
        "tip_tab_report_t": "📋 Текстовый отчёт",
        "tip_tab_report_b": "Полный отчёт анализа в виде текста.",
        "tip_copy_report_t": "📋 Копировать отчёт",
        "tip_copy_report_b": "Копирует текстовый отчёт в буфер обмена.",
        "tip_report_bug_t": "🐞 Сообщить об ошибке",
        "tip_report_bug_b": "Отправляет автору описание проблемы с концом лога и данными выбранной книги (ключи API, e-mail и имя пользователя скрываются).",
        "tip_book_folder_t": "📂 Папка",
        "tip_book_folder_b": "Открывает папку резервной копии выбранной книги.",
        "tip_reset_book_t": "🔧 Сбросить критические",
        "tip_reset_book_b": "Сбрасывает только пакеты с критическими ошибками в выбранной книге. Затем запустите перевод и выберите «Продолжить».",
        "tip_restore_book_t": "📦 Восстановить в pdf_out/",
        "tip_restore_book_b": "Копирует пакеты, progress.json, обложку, глоссарий и изображения из backup в pdf_out/, чтобы перевод продолжился, а не начался заново.",
        "tip_copy_book_t": "📑 Копия",
        "tip_copy_book_b": "Создаёт копию папки выбранной книги в backup/.",
        "tip_cmp_dir_t": "📂 Выбрать папку",
        "tip_cmp_dir_b": "Укажите папку версии книги для сравнения.",
        "tip_cmp_run_t": "⚖️ Сравнить",
        "tip_cmp_run_b": "Сравнивает версии A и B: оценка, критические ошибки, предупреждения, оглавление и закладки.",
        "tip_cmp_save_t": "💾 Сохранить сравнение",
        "tip_cmp_save_b": "Сохраняет сравнение A и B в папку Raports.",
        "mode_all_tip_b": "Сканирует все подпапки переводов книг внутри выбранного корневого каталога (по умолчанию ./backup).",
        "mode_single": "📖 Одна выбранная книга",
        "mode_single_tip_t": "📖 Одна выбранная книга",
        "mode_single_tip_b": "Сканирует только одну конкретную папку перевода (например, backup\\HY_3_Missionarios_da_Luz_PL).",
        "refresh_tip_t": "🔄 Обновить список",
        "refresh_tip_b": "Повторно сканирует подпапки книг в каталоге ./backup.",
        "path_placeholder": "Путь к backup/ или папке книги (можно перетащить папку сюда)",
        "btn_browse": "📂 Обзор",
        "btn_browse_tip_t": "📂 Выбрать папку",
        "btn_browse_tip_b": "Укажите общую папку backup/ или отдельную папку перевода книги.",
        "btn_open_dir_tip_t": "📁 Открыть в Проводнике",
        "btn_open_dir_tip_b": "Открывает указанный путь в системном файловом менеджере.",
        "pill_only_issues": "👁️ Только проблемы",
        "pill_only_issues_tip_t": "👁️ Только проблемы в таблице",
        "pill_only_issues_tip_b": "Показывает в таблице только пакеты с критическими ошибками или предупреждениями (снимите галочку, чтобы видеть и чистые).",
        "pill_restore_out": "📦 Копировать в pdf_out/ после сброса",
        "pill_restore_out_tip_t": "📦 Автокопия в pdf_out/ после сброса",
        "pill_restore_out_tip_b": "После сброса (--reset-bad) автоматически копирует очищенные файлы и progress.json в pdf_out/ для немедленного возобновления в Aquarius Codex Pro.",
        "hex_books_t": "📚 Книги",
        "hex_books_sub_init": "готово к аудиту",
        "hex_books_tip_t": "📚 Проверенные книги",
        "hex_books_tip_b": "Общее число проанализированных папок переводов и количество на 100% чистых книг.",
        "hex_chunks_t": "📄 Пакеты",
        "hex_chunks_sub_init": "0 с PDF 1:1",
        "hex_chunks_tip_t": "📄 Пакеты HTML ↔ PDF",
        "hex_chunks_tip_b": "Общее число проверенных HTML-пакетов и сколько из них имели пару *_chunk_N.pdf для сравнения 1:1.",
        "hex_crit_t": "❌ Критические",
        "hex_crit_sub_init": "обрывы / язык",
        "hex_crit_tip_t": "❌ Критические ошибки",
        "hex_crit_tip_b": "Пакеты с обрезанным текстом (<72%), обрывом фраз, утечкой чужого языка, пропавшей главой оглавления или крупными дублями.",
        "hex_warn_t": "⚠️ Предупреждения",
        "hex_warn_sub_init": "дубли / артефакты",
        "hex_warn_tip_t": "⚠️ Предупреждения",
        "hex_warn_tip_b": "Пакеты с мелкими дублями абзацев, неформатированными заголовками <p>, артефактами HTML/OCR, склеенными стихами или диалогами-списками.",
        "btn_scan": "НАЧАТЬ АНАЛИЗ",
        "btn_scanning": "АНАЛИЗ...",
        "btn_stop": "СТОП",
        "prog_stopping": "Останавливаю анализ…",
        "prog_cancelled": "⏹ Анализ остановлен — предыдущие результаты не изменены.",
        "btn_reset_all": "СБРОСИТЬ БИТЫЕ",
        "btn_reset_trunc": "✂️ СБРОС ОБРЕЗАННЫХ",
        "mode_multi": "☑️ Выбранные книги",
        "mode_multi_tip_t": "☑️ Выбранные книги",
        "mode_multi_tip_b": "Отметьте в списке только те книги из backup/, которые нужно проанализировать.",
        "sort_lbl": "Сортировка:",
        "sort_name_asc": "Название А→Я",
        "sort_name_desc": "Название Я→А",
        "sort_created_desc": "Создано — новые",
        "sort_created_asc": "Создано — старые",
        "sort_modified_desc": "Изменено — новые",
        "sort_modified_asc": "Изменено — старые",
        "reset_one_btn": "🔄 Перевести этот пакет заново",
        "reset_one_t": "Повторный перевод пакета #{idx}",
        "reset_one_b": "Книга: {name}\nПакет #{idx} будет отвязан от progress.json (файл переместится в _ACX_analizy/reset_…, его можно восстановить).\n\nЗатем запустите быструю пересборку с включённым «🔁 Доперевести и исправить» — пакет будет переведён заново.\n• {restore_note}",
        "sel_all": "☑️ Выбрать все",
        "sel_none": "⬜ Снять",
        "sel_count": "выбрано {n} из {tot}",
        "sel_created": "созд.",
        "sel_modified": "изм.",
        "err_no_sel_t": "Ничего не выбрано",
        "err_no_sel_b": "Отметьте хотя бы одну книгу для анализа.",
        "btn_reset_both": "🔧✂️ ПОВРЕЖД. + ОБРЕЗАН.",
        "btn_reset_warn": "⚠️ СБРОС ПРЕДУПРЕЖД.",
        "tip_reset_warn_t": "⚠️ Сбросить все предупреждения",
        "tip_reset_warn_b": "Отвязывает в progress.json и переносит в _ACX_analizy/reset_* все пакеты с предупреждениями (⚠️) для повторного перевода.",
        "btn_book_reset_warn_none": "⚠️ Нет предупреждений",
        "btn_book_reset_warn_cnt": "⚠️ Сбросить предупрежд. ({n})",
        "tip_reset_book_warn_t": "⚠️ Сбросить предупреждения книги",
        "tip_reset_book_warn_b": "Отвязывает в progress.json и переносит в _ACX_analizy/reset_* все пакеты с предупреждениями (⚠️) в выбранной книге.",
        "reset_warn_single_t": "⚠️ Подтвердите сброс предупреждений (--reset-warnings)",
        "reset_warn_single_b": "Книга: {name}\nПакеты с предупреждениями для отвязки из progress.json ({cnt}):\n{list}\n\n• Будет создана резервная копия progress.json.bak\n• HTML-файлы переместятся в _ACX_analizy/reset_* (можно восстановить)\n• {restore_note}",
        "reset_warn_all_t": "⚠️ Сброс всех пакетов с предупреждениями",
        "reset_warn_all_b": "Будут сброшены все пакеты с предупреждениями (⚠️) в {cnt} книгах:\n\n{lines}\n\nДля каждой книги будет создана копия progress.json.bak, а HTML перенесётся в _ACX_analizy/reset_*.{extra}",
        "btn_load_saved": "📥 ЗАГРУЗИТЬ СОХРАНЁННЫЙ",
        "load_saved_tip_t": "📥 Загрузить сохранённый анализ",
        "load_saved_tip_b": "Показывает последний сохранённый анализ книг (тот же охват, что и при сканировании: весь каталог / одна / выбранные) без повторного сканирования. Каждый анализ сохраняется в папке книги (_ACX_analizy).",
        "cmp_snap_tip_t": "📄 Сохранённый анализ",
        "cmp_snap_tip_b": "Выберите сохранённый анализ (например, до повторного перевода), чтобы сравнить его с текущим состоянием той же книги.",
        "snap_title": "📄 Сохранённые анализы",
        "snap_intro": "Выберите анализ для сравнения (новые сверху). Анализы сохраняются автоматически в папке книги.",
        "snap_other": "📂 Другой файл…",
        "snap_none": "Нет сохранённых анализов — запустите анализ, и он сохранится автоматически.",
        "snap_saved": "сохр.",
        "snap_load_t": "📥 Сохранённый анализ",
        "snap_loaded": "Загружен сохранённый анализ ({n} книг) — без повторного сканирования",
        "reset_both_t": "🔧✂️ Сброс повреждённых и обрезанных пакетов",
        "reset_both_b": "Критические (повреждённые) пакеты и пакеты с обрезанным текстом будут удалены и откреплены в progress.json для повторного перевода — {cnt} книг:\n\n{lines}\n\nДля каждой книги будет создана копия progress.json.bak.{extra}",
        "reset_trunc_t": "✂️ Сброс пакетов с обрезанным текстом",
        "reset_trunc_b": "Пакеты с оборванными предложениями (не исправленными при сборке) будут удалены и откреплены в progress.json для повторного перевода — {cnt} книг:\n\n{lines}\n\nДля каждой книги будет создана копия progress.json.bak.{extra}",
        "btn_save_report": "СОХРАНИТЬ ОТЧЁТ",
        "btn_open_reports": "📂 ОТКРЫТЬ ОТЧЁТЫ",
        "prog_ready": "Готов",
        "prog_scanning": "Сканирование структуры папок...",
        "prog_error": "Ошибка",
        "prog_done": "Готово · {books} книг · {chunks} пакетов",
        "books_panel_title": "📚 Результаты по книгам",
        "empty_books_title": "Нет результатов сканирования",
        "empty_books_desc": "Выберите всю папку <b>backup/</b> или одну книгу и нажмите <b>НАЧАТЬ АНАЛИЗ</b>.",
        "no_chunks_title": "HTML-пакеты не найдены",
        "no_chunks_desc": "В указанной папке нет файлов *_chunk_*.html.",
        "no_subfolders_opt": "— нет папок с пакетами в backup/ (нажмите 📂 Обзор) —",
        "tab_table": "📊 Таблица пакетов",
        "tab_report": "📋 Текстовый отчёт",
        "btn_copy_report": "📋 Копировать отчёт",
        "btn_copied": "✓ Скопировано!",
        "btn_book_folder": "📂 Папка",
        "btn_book_report": "💾 Отчёт",
        "btn_book_report_tip_t": "💾 Сохранить отчёт этой книги",
        "btn_book_report_tip_b": "Сохраняет отчёт только для выбранной книги под именем <название_книги>_raport_дата_время.txt.",
        "btn_book_reset_none": "🔧 Нет критических",
        "btn_book_reset_cnt": "🔧 Сбросить битые ({n})",
        "btn_book_restore": "📦 Вернуть в pdf_out/",
        "m_sync": "☁️ Копия в облаке",
        "btn_book_copy": "📑 Копия",
        "btn_copy_target": "📑 Сделать копию",
        "copy_target_tip_t": "Копия папки",
        "copy_target_tip_b": "Копирует всю выбранную папку (весь backup/ или одну книгу) рядом с оригиналом как «… — kopia 1», «— kopia 2»… Оригинал не меняется.",
        "copy_target_confirm_t": "📑 Сделать копию папки?",
        "copy_target_confirm_b": "Будет скопирована вся папка:\n{path}\n\nКопия появится рядом как «{name} — kopia N». Для всего backup/ это может занять несколько минут и много места на диске.",
        "copy_btn_yes": "📑 Копировать",
        "copy_no_target": "Сначала выберите папку (📂 Выбрать).",
        "copy_running_t": "📑 Копирование бэкапа…",
        "copy_running_b": "Создаю копию папки:\n{name}\n\nДля больших книг это может занять несколько минут.",
        "copy_ok_t": "✅ Копия готова",
        "copy_ok_b": "Создана копия:\n{dest}\n\nФайлов: {files} · {size}\n\nОригинал не изменён. Копия появится в списке после повторного сканирования.",
        "copy_err_t": "❌ Не удалось скопировать",
        "copy_partial_t": "⚠️ Копия НЕПОЛНАЯ",
        "copy_partial_b": "Не скопировано файлов: {count} — они исчезли или изменились во время копирования (например, одновременный сброс пакетов):\n{files}\n\nНеполная копия переименована в:\n{dest}\n\nНе используйте её как резервную — удалите и сделайте копию заново.",
        "busy_reset": "Идёт копирование или синхронизация этой книги — дождитесь окончания, прежде чем сбрасывать пакеты.",
        "sync_title": "☁️ Синхронизация бэкапа с облаком",
        "sync_desc": "Синхронизирует папку backup/ с папкой в облаке (например, Google Диск) — в том числе между несколькими компьютерами. Единица — целая книга. Ничего не удаляется. Если одна и та же книга изменилась и здесь, и в облаке, локальная версия сохраняется как «… — kopia N», а из облака скачивается вся книга.",
        "sync_dest_lbl": "Папка назначения в облаке:",
        "sync_pick": "📂 Выбрать",
        "sync_reports": "📄 Также отправить отчёты (Raports/)",
        "sync_btn": "☁️ СИНХРОНИЗИРОВАТЬ",
        "sync_skipped": "⏭️ Пропущено при отправке (в облаке более новая версия — используйте «В обе стороны» или «Скачать»):",
        "sync_conflicts": "⚠️ Конфликты — локальная версия сохранена как копия, скачана версия из облака:",
        "sync_btn_both": "🔄 В ОБЕ СТОРОНЫ",
        "sync_btn_down": "⬇️ Скачать",
        "sync_btn_up": "⬆️ Отправить",
        "sync_last": "Последняя синхронизация: {when}",
        "sync_never": "Ещё не синхронизировалось.",
        "sync_running": "⏳ Синхронизация… {pct}% — {msg}",
        "sync_done": "✅ Готово ({secs} с): ⬆️ отправлено {up} файлов ({size_up}), ⬇️ скачано {down} файлов ({size_down}), ошибок: {errors}.",
        "sync_err": "❌ Ошибка: {msg}",
        "sync_no_dest": "Выберите папку назначения.",
        "sync_busy": "Выполняется другая операция — подождите.",
        "empty_table_title": "Диагностическая таблица пакетов",
        "empty_table_desc": "Запустите анализ, чтобы увидеть статистику 1:1 (HTML ↔ PDF) и список найденных проблем.",
        "pick_book_title": "Выберите книгу в списке слева",
        "pick_book_desc": "Здесь отобразится таблица пакетов 1:1.",
        "book_no_chunks_title": "Нет файлов *_chunk_*.html",
        "book_no_chunks_desc": "В этой подпапке нет переведённых пакетов.",
        "all_clean_title": "✅ Все {n} пакетов на 100% чистые!",
        "all_clean_desc": "Никаких обрывов текста, утечек языка, дублей и артефактов.<br>Снимите фильтр <b>👁️ Только проблемы</b>, чтобы просмотреть статистику всех пакетов.",
        "th_chunk": "Пакет",
        "th_html": "HTML зн.",
        "th_pdf": "PDF зн.",
        "th_ratio": "Доля",
        "th_status": "Статус / Найденные проблемы",
        "na": "н/д",
        "report_placeholder": "Запустите анализ для создания текстового отчёта...",
        "footer_tip": "Совет: можно перетащить любую папку бэкапа прямо в верхнюю панель.",
        "footer_dropped": "Выбрана папка: {path}",
        "footer_summary": "Последний аудит: {at} | Книг: {books} | Критических: {crit} | Предупреждений: {warn}",
        "stat_books_clean": "{ok} на 100% чистых",
        "stat_chunks_pdf": "{pdf} с PDF 1:1",
        "stat_crit_fix": "{n} книг к исправлению",
        "stat_crit_zero": "нет обрывов / утечек",
        "stat_warn_some": "дубли / артефакты",
        "stat_warn_zero": "чистая структура",
        "book_meta_fmt": "{chunks} пакетов ({pdf} PDF)",
        "book_toolbar_fmt": "📖 {name} ({chunks} пакетов)",
        "modal_close": "Закрыть",
        "modal_cancel": "Отмена",
        "modal_confirm_reset": "🔧 Да, сбросить",
        "err_no_path_t": "Не указан путь",
        "err_no_path_b": "Укажите папку backup/ или конкретную подпапку книги перед запуском анализа.",
        "err_scan_t": "Ошибка анализа",
        "err_scan_b": "Не удалось выполнить анализ.",
        "restore_ok_t": "Восстановлено в pdf_out/",
        "restore_ok_hint": "Теперь можно запустить Aquarius Codex Pro для этой книги — программа допереведёт только недостающие пакеты.",
        "restore_err_t": "Ошибка восстановления",
        "restore_err_b": "Не удалось скопировать файлы.",
        "reset_single_t": "🔧 Подтвердите сброс пакетов (--reset-bad)",
        "reset_single_b": "Книга: {name}\nКритические пакеты для удаления и отвязки из progress.json ({cnt}):\n{list}\n\n• Будет создана резервная копия progress.json.bak\n• Повреждённые HTML-файлы будут удалены\n• {restore_note}",
        "reset_note_copy": "Содержимое папки сразу скопируется в pdf_out/ для возобновления.",
        "reset_note_keep": "Файлы останутся в backup/ (позже можно нажать «Вернуть в pdf_out/»).",
        "reset_all_t": "🔧 Сброс всех повреждённых пакетов",
        "reset_all_b": "Будут сброшены критические пакеты в {cnt} книгах:\n\n{lines}\n\nДля каждой книги будет создана копия progress.json.bak.{extra}",
        "reset_all_extra": "\nПосле сброса файлы будут скопированы в pdf_out/.",
        "reset_no_prog_t": "Нет progress.json",
        "reset_no_prog_b": "В папках с критическими ошибками отсутствует файл *_progress.json.",
        "reset_done_t": "Сброс завершён",
        "reset_err_t": "Ошибка сброса",
        "reset_err_b": "Не удалось сбросить пакеты.",
        "save_ok_t": "Отчёт сохранён",
        "save_book_ok_t": "Отчёт по книге сохранён",
        "save_ok_b": "Файл отчёта сохранён в:\n{path}",
        "save_err_t": "Ошибка сохранения",
        "info_modal_t": "ℹ️ Как работает диагностика бэкапа",
        "info_modal_b": (
            "Aquarius Codex Pro · Анализатор бэкапов сравнивает каждый HTML-пакет в backup/ 1:1 с исходным *_chunk_N.pdf.\n\n"
            "Критические ошибки (❌):\n"
            "• Обрезанный текст — объём HTML ниже 72% от исходного PDF.\n"
            "• Оборванный конец или разрыв связности предложений внутри пакета.\n"
            "• Утечка иностранного языка (поабзацная проверка) — выявляет EN/PT или непереведённые фрагменты PDF.\n"
            "• Пропавшие главы из оглавления (TOC) и крупные многоабзацные дубли.\n\n"
            "Предупреждения (⚠️):\n"
            "• Мелкие дубли абзацев, неформатированные заголовки (<p> вместо <h2>), склеенные стихи.\n"
            "• Артефакты HTML/OCR (<DRAFT_HTML>, paragraph>, .p>, $\\hat{E}$) и диалоги в виде списков (•).\n\n"
            "Сброс повреждённых (--reset-bad):\n"
            "Создаёт progress.json.bak, удаляет только битые HTML и отвязывает их в progress.json, чтобы доперевести только недостающие пакеты."
        ),
        "file_filter_txt": "Text files (*.txt)",
        "hex_score_t": "⭐ Оценка",
        "hex_score_sub_init": "шкала 0–100",
        "hex_score_tip_t": "⭐ Средняя оценка качества (0–100)",
        "hex_score_tip_b": "Общая оценка на основе пакетов, итогового HTML/PDF, графики/подписей ИИ, 4-кол. глоссария и SQLite.",
        "tab_final": "📘 Итоговый файл",
        "tab_compare": "⚖️ Сравнить A и B",
        "click_row_hint": "💡 Нажмите на любую строку пакета, чтобы посмотреть точные цитаты найденных ошибок и фрагмент текста.",
        "chunk_modal_title": "🔍 Просмотр пакета #{idx} — {name}",
        "chunk_modal_no_issues": "✅ В этом пакете ошибок не обнаружено.",
        "chunk_modal_snippets_hdr": "Найденные проблемы и цитаты из файла:",
        "chunk_modal_preview_hdr": "Начало текста пакета:",
        "final_no_book": "Выберите книгу слева, чтобы посмотреть аудит итогового HTML/PDF, графики, глоссария и SQLite.",
        "final_card_html_pdf": "📘 Итоговый файл (HTML + PDF) и закладки TOC",
        "final_card_imgs": "🖼️ Графика, дубликаты (dHash) и подписи ИИ (Vision)",
        "final_card_gloss": "📖 4-кол. глоссарий и история SQLite",
        "final_card_score": "⭐ Разбор оценки качества (0–100)",
        "final_issues_hdr": "Замечания в итоговом файле книги:",
        "final_no_issues": "✅ Итоговый файл, закладки, иллюстрации и глоссарий без замечаний!",
        "final_missing_html": "Итоговый файл *.html в этой папке не найден (аудит выполнен по пакетам).",
        "cmp_title": "⚖️ Сравнение моделей A vs B (одна и та же книга)",
        "cmp_pick_a": "Версия A:",
        "cmp_pick_b": "Версия B:",
        "cmp_btn_run": "⚖️ СРАВНИТЬ A и B",
        "cmp_btn_save": "💾 Сохранить сравнение",
        "cmp_running": "Сравнение A и B...",
        "cmp_err_same": "Выберите две разные папки бэкапа (A и B).",
        "cmp_winner_lbl": "🏆 Победитель:",
        "cmp_tie": "НИЧЬЯ",
        "cmp_th_sim": "Сходство",
        "cmp_th_win": "Лучше",
        "cmp_click_hint": "💡 Нажмите на строку пакета ниже, чтобы сравнить текст A и текст B рядом.",
        "cmp_diff_modal_t": "⚖️ Пакет #{idx}: сравнение A и B",
        "stat_score_grade": "средняя оценка",
    },
}


def load_saved_gui_lang() -> str:
    if os.path.isfile(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            lang = str(cfg.get("gui_lang") or "").strip().lower()
            if lang in GUI_LANGUAGES:
                return lang
        except Exception:
            pass
    return "pl"


def save_gui_lang(lang_code: str):
    if lang_code not in GUI_LANGUAGES:
        return
    cfg = {}
    if os.path.isfile(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                cfg = loaded
        except Exception:
            cfg = {}
    cfg["gui_lang"] = lang_code
    try:
        tmp = CONFIG_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
        os.replace(tmp, CONFIG_FILE)
    except Exception:
        pass


def get_i18n_bundle(lang_code: str) -> dict:
    code = lang_code if lang_code in I18N_DICT else "pl"
    out = dict(I18N_DICT["en"])
    out.update(I18N_DICT[code])
    if acx_online:
        try:
            out.update(acx_online.load_lang_keys(code))
        except Exception:
            pass
    for k, v in list(out.items()):
        if isinstance(v, str) and "__APP_VERSION__" in v:
            out[k] = v.replace("__APP_VERSION__", APP_VERSION)
    return out


def get_logo_html() -> str:
    logo_path = os.path.join(SCRIPT_DIR, "logo.png")
    if not os.path.exists(logo_path):
        return ""
    try:
        from PIL import Image
        img = Image.open(logo_path).convert("RGBA")
        pixels = img.load()
        w, h = img.size
        bg_r, bg_g, bg_b, _ = pixels[0, 0]
        for y in range(h):
            for x in range(w):
                r, g, b, a = pixels[x, y]
                diff = abs(r - bg_r) + abs(g - bg_g) + abs(b - bg_b)
                if diff < 35:
                    pixels[x, y] = (r, g, b, 0)
                elif diff < 75:
                    new_a = int(a * (diff - 35) / 40)
                    pixels[x, y] = (r, g, b, new_a)
        bbox = img.getbbox()
        if bbox:
            img = img.crop(bbox)
        img.thumbnail((360, 140), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f'<img class="logo-img" src="data:image/png;base64,{b64}" alt="Aquarius Logo">'
    except Exception:
        try:
            with open(logo_path, "rb") as f:
                b64 = base64.b64encode(f.read()).decode("ascii")
            return f'<img class="logo-img" style="mix-blend-mode: lighten;" src="data:image/png;base64,{b64}" alt="Aquarius Logo">'
        except Exception:
            return ""


HTML_UI = r"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="UTF-8">
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; user-select: none; }
  html { width: 100%; height: 100%; overflow: hidden; background: #061221; }
  body {
    font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
    background: radial-gradient(circle at 18% 12%, #133252 0%, #091a2e 55%, #061221 100%);
    color: #ffffff;
    width: 100vw;
    height: 100vh;
    position: relative;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  .topbar {
    display: flex; justify-content: space-between; align-items: center;
    background: rgba(5, 15, 28, 0.85); border-bottom: 1px solid rgba(56, 189, 248, 0.25);
    padding: 6px 18px; font-size: 13px;
  }
  .menu-left { display: flex; gap: 14px; align-items: center; }
  .menu-item { position: relative; cursor: pointer; color: #cde4f7; padding: 4px 8px; border-radius: 6px; }
  .menu-item:hover { background: rgba(56, 189, 248, 0.15); color: #fff; }
  .dropdown {
    display: none; position: absolute; top: 100%; left: 0; min-width: 230px;
    background: #0d2239; border: 1px solid #38bdf8; border-radius: 10px;
    box-shadow: 0 10px 28px rgba(0,0,0,0.6); padding: 6px 0; z-index: 100;
  }
  .menu-item:hover .dropdown { display: block; }
  .dropdown div { padding: 8px 14px; color: #e2f1ff; cursor: pointer; white-space: nowrap; }
  .dropdown div:hover { background: #16426b; color: #fff; }
  .dropdown div.lang-active { color: #f5c754; font-weight: 700; }
  .dropdown hr { border: none; border-top: 1px solid rgba(56, 189, 248, 0.2); margin: 4px 0; }
  .topbar-right { color: #8ec5e8; font-weight: 600; font-size: 13px; }

  .container { flex: 1; display: flex; flex-direction: column; padding: 12px 24px 10px 24px; gap: 10px; min-height: 0; }
  .header { display: flex; justify-content: space-between; align-items: center; }
  .header-title { font-size: 23px; font-weight: 800; letter-spacing: 0.6px; }
  .header-sub { font-size: 13px; color: #9bc0e0; margin-top: 2px; }
  .logo-img { height: 56px; width: auto; object-fit: contain; }

  /* v1.7.9b: lewa kolumna = wybór + lista książek (pełna wysokość), prawa = wskaźniki, przyciski, pasek, szczegóły */
  .main-cols { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(380px, 37%) 1fr; gap: 12px; }
  .left-col, .right-col { display: flex; flex-direction: column; gap: 10px; min-height: 0; min-width: 0; }
  .left-col .books-panel { flex: 1; }
  .right-col .detail-col { flex: 1; min-height: 0; }
  #target-drop-card .path-row { flex-wrap: wrap; }
  .hud-card {
    background: rgba(12, 32, 54, 0.92); border: 1.5px solid #38bdf8;
    border-radius: 14px; padding: 10px 14px;
    display: flex; flex-direction: column; gap: 8px;
  }
  .hud-card.dragover {
    border-color: #f5c754;
    box-shadow: 0 0 16px rgba(245, 199, 84, 0.35);
    background: rgba(18, 48, 80, 0.96);
  }
  .mode-switch { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 6px; }
  .sort-row { display: flex; gap: 6px; align-items: center; font-size: 12px; color: #9bc0e0; }
  .sort-row select { background: #061322; border: 1px solid #265078; border-radius: 8px; color: #fff; padding: 4px 8px; font-size: 12px; }
  .multi-tools { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
  .multi-count { margin-left: auto; font-size: 11.5px; color: #7dd3fc; font-family: 'Consolas', monospace; }
  .multi-list { max-height: 150px; overflow-y: auto; border: 1px solid #265078; border-radius: 8px; background: #061322; padding: 4px 6px; }
  .multi-item { display: flex; gap: 8px; align-items: center; padding: 3px 4px; border-radius: 6px; cursor: pointer; font-size: 12.5px; color: #e2f1ff; }
  .multi-item:hover { background: rgba(56, 189, 248, 0.12); }
  .multi-item input { accent-color: #38bdf8; }
  .multi-item .mi-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .multi-item .mi-date { font-size: 11px; color: #7f9bb5; font-family: 'Consolas', monospace; white-space: nowrap; }
  .mode-btn {
    padding: 6px 10px; border-radius: 8px; border: 1px solid rgba(56, 189, 248, 0.3);
    background: rgba(6, 19, 34, 0.85); color: #9bc0e0; font-size: 12.5px; font-weight: 700;
    cursor: pointer; display: flex; align-items: center; justify-content: center; gap: 6px;
    transition: all 0.15s ease;
  }
  .mode-btn.active {
    background: linear-gradient(180deg, #1b5080, #123659); border-color: #38bdf8; color: #ffffff;
    box-shadow: 0 0 10px rgba(56, 189, 248, 0.35);
  }
  .path-row { display: flex; gap: 6px; align-items: center; }
  .path-input, .book-select {
    flex: 1; min-width: 0; background: #061322; border: 1px solid #265078; border-radius: 8px;
    color: #ffffff; padding: 6px 10px; font-size: 12.5px; font-family: 'Consolas', 'Segoe UI', monospace;
    outline: none; user-select: text !important;
  }
  .book-select { font-family: 'Segoe UI', sans-serif; }
  .path-input:focus, .book-select:focus { border-color: #38bdf8; box-shadow: 0 0 8px rgba(56, 189, 248, 0.3); }

  .hud-icon-btn {
    height: 31px; padding: 0 10px; border-radius: 8px;
    border: 1px solid rgba(56, 189, 248, 0.45); background: rgba(6, 22, 40, 0.88);
    color: #ccebff; font-size: 12px; font-weight: 700; cursor: pointer;
    display: inline-flex; align-items: center; justify-content: center; gap: 5px;
    flex-shrink: 0; transition: all 0.15s ease;
  }
  .hud-icon-btn:hover { border-color: #f5c754; color: #fff; box-shadow: 0 0 10px rgba(56, 189, 248, 0.35); }
  .hud-icon-btn:disabled { opacity: 0.45; cursor: not-allowed; }

  .hud-pills-row { display: flex; gap: 7px; flex-wrap: wrap; align-items: center; }
  .hud-pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: 5px 10px; border-radius: 999px; cursor: pointer;
    background: rgba(6, 19, 34, 0.72); border: 1px solid rgba(100, 140, 175, 0.35);
    color: #88a8c4; font-size: 11.5px; font-weight: 700; white-space: nowrap;
    transition: all 0.16s ease;
  }
  .hud-pill input[type="checkbox"] { display: none; }
  .hud-pill .pill-dot { width: 8px; height: 8px; border-radius: 50%; background: #475569; flex-shrink: 0; }
  .hud-pill:hover { border-color: rgba(56, 189, 248, 0.7); color: #e2f3ff; }
  .hud-pill.active {
    background: linear-gradient(180deg, rgba(16, 62, 98, 0.92), rgba(9, 36, 62, 0.95));
    border-color: #38bdf8; color: #ffffff;
    box-shadow: 0 0 10px rgba(56, 189, 248, 0.32);
  }
  .hud-pill.active .pill-dot { background: #38bdf8; box-shadow: 0 0 8px #38bdf8; }
  .hud-pill.pill-gold.active { border-color: #f5c754; color: #fef08a; }
  .hud-pill.pill-gold.active .pill-dot { background: #f5c754; box-shadow: 0 0 8px #f5c754; }

  .hex-grid {
    display: grid; grid-template-columns: repeat(5, minmax(0, 168px)); gap: 8px;
    justify-content: center; align-items: center;
  }
  /* proporcje plastra miodu jak w głównym oknie tłumacza (szerokość ≈ 1,75 × wysokość) */
  .hex-grid .hex-card-wrap { aspect-ratio: 1.75 / 1; }
  .hex-grid .hex-card-inner { min-height: 0; padding: 6px 16px; gap: 2px; }
  .hex-grid .hex-val { font-size: 20px; }
  .hex-grid .hex-title { font-size: 10.5px; }
  .hex-grid .hex-sub { font-size: 9.8px; }
  table.diag-table tbody tr { cursor: pointer; transition: background 0.12s ease; }
  table.diag-table tbody tr:hover { background: rgba(56, 189, 248, 0.16) !important; }
  .click-hint-bar {
    padding: 4px 12px; font-size: 11px; color: #7dd3fc;
    background: rgba(6, 19, 34, 0.72); border-bottom: 1px solid rgba(56, 189, 248, 0.16);
  }
  .final-scroll { flex: 1; overflow-y: auto; padding: 10px 12px; display: flex; flex-direction: column; gap: 10px; }
  .final-scroll::-webkit-scrollbar { width: 6px; }
  .final-scroll::-webkit-scrollbar-thumb { background: rgba(56, 189, 248, 0.45); border-radius: 4px; }
  .audit-cards-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 9px; }
  .audit-box {
    background: rgba(12, 32, 54, 0.85); border: 1px solid rgba(56, 189, 248, 0.32);
    border-radius: 10px; padding: 9px 12px; display: flex; flex-direction: column; gap: 5px; font-size: 12px;
  }
  .audit-box-title { font-weight: 800; color: #f5c754; font-size: 12.5px; border-bottom: 1px solid rgba(56, 189, 248, 0.2); padding-bottom: 4px; }
  .audit-kv { display: flex; justify-content: space-between; gap: 8px; color: #cde4f7; }
  .audit-kv b { color: #ffffff; font-family: 'Consolas', monospace; }
  .audit-kv b.bad { color: #f87171; }
  .audit-kv b.warn { color: #fcd34d; }
  .audit-kv b.good { color: #4ade80; }
  .snip-card {
    background: rgba(6, 19, 34, 0.9); border-left: 3px solid #38bdf8;
    border-radius: 6px; padding: 7px 10px; margin-bottom: 7px; font-size: 12px;
  }
  .snip-card.sev-critical { border-left-color: #ef4444; background: rgba(127, 29, 29, 0.22); }
  .snip-card.sev-warning { border-left-color: #f59e0b; background: rgba(146, 64, 14, 0.18); }
  .snip-msg { font-weight: 700; color: #ffffff; margin-bottom: 3px; }
  .snip-quote { font-family: 'Consolas', monospace; font-size: 11.5px; color: #dbeafe; white-space: pre-wrap; word-break: break-word; user-select: text !important; }
  .cmp-bar {
    padding: 8px 12px; background: rgba(13, 34, 57, 0.88);
    border-bottom: 1px solid rgba(56, 189, 248, 0.25);
    display: flex; flex-direction: column; gap: 6px;
  }
  .cmp-pick-row { display: grid; grid-template-columns: 74px 1fr auto auto; gap: 6px; align-items: center; font-size: 12px; }
  .cmp-summary-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 9px; margin-bottom: 8px; }
  .cmp-side-card {
    background: rgba(12, 32, 54, 0.88); border: 1.5px solid rgba(56, 189, 248, 0.35);
    border-radius: 10px; padding: 9px 12px; font-size: 12px; display: flex; flex-direction: column; gap: 4px;
  }
  .cmp-side-card.winner { border-color: #4ade80; box-shadow: 0 0 12px rgba(74, 222, 128, 0.25); }
  .side-diff-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .side-diff-box {
    background: #061322; border: 1px solid rgba(56, 189, 248, 0.35); border-radius: 8px;
    padding: 9px 10px; font-family: 'Consolas', monospace; font-size: 11.5px; line-height: 1.45;
    max-height: 360px; overflow-y: auto; white-space: pre-wrap; user-select: text !important; color: #e2f1ff;
  }
  .modal-card.wide { width: 820px; max-width: 94vw; }
  .hex-card-wrap {
    filter: drop-shadow(0 0 6px rgba(56, 189, 248, 0.35));
    transition: transform 0.15s ease, filter 0.15s ease;
  }
  .hex-card-wrap:hover { transform: translateY(-2px); filter: drop-shadow(0 0 11px rgba(56, 189, 248, 0.65)); }
  .hex-card-wrap.st-ok { filter: drop-shadow(0 0 7px rgba(52, 211, 153, 0.52)); }
  .hex-card-wrap.st-err { filter: drop-shadow(0 0 8px rgba(248, 113, 113, 0.65)); }
  .hex-card-wrap.st-busy { filter: drop-shadow(0 0 8px rgba(245, 199, 84, 0.65)); }

  .hex-card-border {
    padding: 1.8px; height: 100%;
    clip-path: polygon(13% 0%, 87% 0%, 100% 50%, 87% 100%, 13% 100%, 0% 50%);
    background: linear-gradient(135deg, #38bdf8, #0ea5e9 55%, #34d399);
  }
  .hex-card-wrap.st-ok .hex-card-border { background: linear-gradient(135deg, #38bdf8, #22c55e); }
  .hex-card-wrap.st-err .hex-card-border { background: linear-gradient(135deg, #f87171, #ef4444); }
  .hex-card-wrap.st-busy .hex-card-border { background: linear-gradient(135deg, #f5c754, #f97316); }

  .hex-card-inner {
    clip-path: polygon(13% 0%, 87% 0%, 100% 50%, 87% 100%, 13% 100%, 0% 50%);
    background: radial-gradient(circle at 50% 25%, rgba(20, 58, 92, 0.96), rgba(7, 22, 39, 0.98));
    padding: 10px 12px; min-height: 112px; height: 100%;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    text-align: center; gap: 4px;
  }
  .hex-title { font-size: 11.5px; font-weight: 700; color: #9bc8e8; text-transform: uppercase; letter-spacing: 0.3px; }
  .hex-val { font-size: 25px; font-weight: 800; font-family: 'Consolas', monospace; color: #ffffff; line-height: 1.05; }
  .hex-card-wrap.st-ok .hex-val { color: #4ade80; }
  .hex-card-wrap.st-err .hex-val { color: #f87171; }
  .hex-card-wrap.st-busy .hex-val { color: #f5c754; }
  .hex-sub { font-size: 10.5px; color: #7dd3fc; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

  .actions { display: grid; grid-template-columns: 1.25fr 0.7fr 1fr 1fr; gap: 7px; }
  .actions .pill-btn { padding: 8px 6px; font-size: 11.5px; gap: 5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .btn-load { background: linear-gradient(180deg, #4f46e5 0%, #3730a3 100%); border: 2px solid #a5b4fc; }
  .pill-btn {
    border-radius: 999px; padding: 9px 16px; font-size: 13.5px; font-weight: 800;
    color: #ffffff; cursor: pointer; display: flex; align-items: center; justify-content: center; gap: 8px;
    transition: filter 0.15s ease;
  }
  .pill-btn:hover:not(:disabled) { filter: brightness(1.08); }
  .btn-start { background: linear-gradient(180deg, #1680c2 0%, #0c588c 100%); border: 2px solid #5ee2ff; }
  .btn-start:disabled { opacity: 0.55; cursor: not-allowed; }
  .btn-stop { background: linear-gradient(180deg, #e84525 0%, #b82911 100%); border: 2px solid #ff8c69; min-width: 0; }
  .btn-stop:disabled { background: #3b262b; border-color: #633d44; color: #9c7a80; cursor: not-allowed; }
  .btn-reset { background: linear-gradient(180deg, #d97706 0%, #b45309 100%); border: 2px solid #fcd34d; }
  .btn-reset.danger { background: linear-gradient(180deg, #e84525 0%, #b82911 100%); border: 2px solid #ff8c69; }
  .btn-reset:disabled { background: #3b262b; border-color: #633d44; color: #9c7a80; cursor: not-allowed; }
  .btn-save { background: linear-gradient(180deg, #25b34f 0%, #178236 100%); border: 2px solid #6bf091; }
  .btn-save:disabled { opacity: 0.45; cursor: not-allowed; }

  .progress-wrap { display: flex; align-items: center; gap: 12px; }
  .progress-track { flex: 1; height: 14px; background: rgba(5, 15, 28, 0.92); border: 1px solid rgba(56, 189, 248, 0.5); border-radius: 999px; overflow: hidden; }
  .progress-fill {
    height: 100%; width: 0%; transition: width 0.25s ease;
    background:
      repeating-linear-gradient(90deg, rgba(6, 18, 33, 0.45) 0 2px, transparent 2px 10px),
      linear-gradient(90deg, #0ea5e9, #38bdf8, #34d399);
    box-shadow: 0 0 10px rgba(56, 189, 248, 0.55);
  }
  .progress-label { min-width: 180px; max-width: 380px; text-align: right; font-size: 12px; font-weight: 700; color: #f5c754; font-family: 'Consolas', monospace; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

  .results-grid {
    flex: 1; min-height: 0; display: grid; grid-template-columns: 31% 1fr; gap: 12px;
  }
  .books-panel {
    background: rgba(5, 15, 28, 0.92); border: 1.5px solid rgba(56, 189, 248, 0.55);
    border-radius: 14px; display: flex; flex-direction: column; overflow: hidden; min-height: 0;
  }
  .panel-head {
    display: flex; justify-content: space-between; align-items: center; gap: 8px;
    padding: 7px 12px; background: rgba(13, 34, 57, 0.88);
    border-bottom: 1px solid rgba(56, 189, 248, 0.25); font-size: 13px; font-weight: 700; color: #e2f1ff;
  }
  .books-list { flex: 1; overflow-y: auto; padding: 8px; display: flex; flex-direction: column; gap: 6px; }
  .books-list::-webkit-scrollbar, .table-wrap::-webkit-scrollbar, .report-pre::-webkit-scrollbar { width: 6px; }
  .books-list::-webkit-scrollbar-thumb, .table-wrap::-webkit-scrollbar-thumb, .report-pre::-webkit-scrollbar-thumb { background: rgba(56, 189, 248, 0.45); border-radius: 4px; }

  .book-item {
    padding: 8px 10px; border-radius: 10px; cursor: pointer;
    background: rgba(12, 32, 54, 0.75); border: 1px solid rgba(56, 189, 248, 0.25);
    display: flex; flex-direction: column; gap: 4px; transition: all 0.14s ease;
  }
  .book-item:hover { border-color: #38bdf8; background: rgba(18, 48, 80, 0.85); }
  .book-item.active {
    border-color: #f5c754; background: linear-gradient(135deg, rgba(22, 62, 102, 0.95), rgba(10, 32, 56, 0.95));
    box-shadow: 0 0 10px rgba(245, 199, 84, 0.25);
  }
  .book-item-top { display: flex; align-items: center; gap: 7px; }
  .book-name { font-size: 12.5px; font-weight: 700; color: #fff; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: 1; }
  .book-meta { display: flex; justify-content: space-between; align-items: center; font-size: 11px; color: #9bc0e0; font-family: 'Consolas', monospace; }

  .led { display: inline-block; width: 9px; height: 9px; border-radius: 50%; background: #64748b; flex-shrink: 0; }
  .led.ok { background: #22c55e; box-shadow: 0 0 8px #22c55e; }
  .led.err { background: #ef4444; box-shadow: 0 0 8px #ef4444; }
  .led.busy { background: #f59e0b; box-shadow: 0 0 8px #f59e0b; }

  .badge-mini { padding: 1px 6px; border-radius: 999px; font-size: 10.5px; font-weight: 800; }
  .b-ok { background: rgba(34, 197, 94, 0.18); color: #4ade80; border: 1px solid rgba(74, 222, 128, 0.5); }
  .b-warn { background: rgba(245, 158, 11, 0.20); color: #fcd34d; border: 1px solid rgba(252, 211, 77, 0.5); }
  .b-crit { background: rgba(239, 68, 68, 0.22); color: #fca5a5; border: 1px solid rgba(248, 113, 113, 0.6); }

  .detail-col { display: flex; flex-direction: column; min-height: 0; min-width: 0; }
  .tab-bar { display: flex; justify-content: space-between; align-items: flex-end; gap: 6px; }
  .tab-btns { display: flex; gap: 5px; }
  .tab-btn {
    padding: 7px 14px; border-radius: 10px 10px 0 0; background: rgba(14, 35, 58, 0.8);
    border: 1px solid rgba(56, 189, 248, 0.3); border-bottom: none; color: #9bc0e0;
    font-weight: 700; font-size: 12.5px; cursor: pointer;
  }
  .tab-btn.active { background: linear-gradient(180deg, #1b5080, #123659); color: #ffffff; border-color: #38bdf8; }
  .detail-actions { display: flex; gap: 6px; padding-bottom: 4px; }

  .detail-body {
    flex: 1; min-height: 0; background: rgba(5, 15, 28, 0.92);
    border: 1.5px solid #38bdf8; border-radius: 0 12px 12px 12px;
    display: flex; flex-direction: column; overflow: hidden;
  }
  .book-toolbar {
    display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap;
    padding: 7px 12px; background: rgba(13, 34, 57, 0.82);
    border-bottom: 1px solid rgba(56, 189, 248, 0.22); font-size: 12px;
  }
  .book-toolbar-title { font-weight: 700; color: #f5c754; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 310px; }
  .book-toolbar-btns { display: flex; gap: 6px; flex-wrap: wrap; }

  .btn-sm {
    padding: 4px 10px; border-radius: 7px; border: 1px solid rgba(56, 189, 248, 0.45);
    background: rgba(22, 66, 107, 0.75); color: #e2f1ff; font-size: 11.5px; font-weight: 700; cursor: pointer;
  }
  .btn-sm:hover:not(:disabled) { border-color: #f5c754; color: #fff; }
  .btn-sm:disabled { opacity: 0.4; cursor: not-allowed; }
  .btn-sm.warn { background: linear-gradient(180deg, #d97706, #b45309); border-color: #fcd34d; color: #fff; }
  .btn-sm.ok { background: linear-gradient(180deg, #15803d, #166534); border-color: #4ade80; color: #fff; }

  .table-wrap { flex: 1; overflow-y: auto; }
  table.diag-table { width: 100%; border-collapse: collapse; font-size: 12px; }
  table.diag-table th {
    position: sticky; top: 0; z-index: 2;
    background: #0d2239; color: #7dd3fc; font-weight: 700; text-align: left;
    padding: 7px 10px; border-bottom: 1px solid rgba(56, 189, 248, 0.35);
  }
  table.diag-table td {
    padding: 6px 10px; border-bottom: 1px solid rgba(56, 189, 248, 0.14);
    font-family: 'Consolas', monospace; vertical-align: top; user-select: text !important;
  }
  table.diag-table tr.row-crit { background: rgba(127, 29, 29, 0.22); }
  table.diag-table tr.row-warn { background: rgba(146, 64, 14, 0.18); }
  table.diag-table tr.row-ok td { color: #cbd5e1; }
  .flag-crit { color: #fca5a5; font-family: 'Segoe UI', sans-serif; font-weight: 600; }
  .flag-warn { color: #fcd34d; font-family: 'Segoe UI', sans-serif; font-weight: 600; }
  .flag-ok { color: #4ade80; font-family: 'Segoe UI', sans-serif; font-weight: 600; }

  .empty-state {
    flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
    padding: 28px; text-align: center; color: #8cb3d4; gap: 8px; font-size: 13px;
  }
  .empty-state strong { color: #e2f1ff; font-size: 15px; }

  .report-pre {
    flex: 1; padding: 12px 14px; overflow-y: auto;
    font-family: 'Consolas', monospace; font-size: 12px; line-height: 1.45;
    color: #dbeafe; white-space: pre-wrap; user-select: text !important; cursor: text;
  }

  .footer { display: flex; justify-content: space-between; align-items: center; gap: 10px; font-size: 12px; color: #7ea3c4; flex-shrink: 0; }
  .footer-right { display: flex; align-items: center; gap: 10px; }
  .social-badge { display: inline-flex; align-items: center; gap: 4px; padding: 3px 10px; border-radius: 999px; font-weight: 700; font-size: 11.5px; cursor: pointer; color: #fff; }
  .badge-kofi { background: #ff5e5b; }
  .badge-tiktok { background: #1e293b; border: 1px solid #38bdf8; }

  .modal-overlay { display: none; position: absolute; inset: 0; background: rgba(3, 10, 18, 0.78); backdrop-filter: blur(4px); align-items: center; justify-content: center; z-index: 200; }
  .modal-overlay.open { display: flex; }
  .modal-card { width: 580px; max-width: 90vw; max-height: 82vh; background: #0d2239; border: 1.5px solid #38bdf8; border-radius: 16px; display: flex; flex-direction: column; overflow: hidden; }
  .modal-head { padding: 13px 18px; background: #081728; border-bottom: 1px solid rgba(56,189,248,0.25); font-size: 15px; font-weight: 700; color: #f5c754; }
  .modal-body { padding: 16px 18px; overflow-y: auto; font-size: 13px; line-height: 1.55; color: #e2f1ff; white-space: pre-wrap; user-select: text !important; }
  .modal-foot { padding: 12px 18px; display: flex; justify-content: flex-end; gap: 10px; background: #081728; }

  #hud-tooltip {
    position: fixed; z-index: 9999; pointer-events: none;
    max-width: 390px; padding: 8px 11px; border-radius: 9px;
    background: rgba(6, 18, 33, 0.94); backdrop-filter: blur(10px);
    border: 1px solid rgba(56, 189, 248, 0.85);
    box-shadow: 0 8px 26px rgba(0, 0, 0, 0.65), 0 0 14px rgba(56, 189, 248, 0.28);
    color: #e2f3ff; font-size: 11.5px; line-height: 1.4;
    opacity: 0; transform: translateY(4px); transition: opacity 0.12s ease, transform 0.12s ease;
  }
  #hud-tooltip.visible { opacity: 1; transform: translateY(0); }
  #hud-tooltip .tt-title { font-weight: 800; color: #38bdf8; margin-bottom: 3px; font-size: 12px; }
  #hud-tooltip .tt-body { white-space: pre-line; color: #dbeafe; }
</style>
</head>
<body>

<div class="topbar">
  <div class="menu-left">
    <div class="menu-item">
      <span id="m-file">Plik</span>
      <div class="dropdown">
        <div id="m-browse" onclick="browseFolder()">📂 Wybierz katalog / książkę...</div>
        <div id="m-save-report" onclick="saveReport()">💾 Zapisz raport (.txt)...</div>
        <div id="m-whole-backup-report" onclick="loadWholeBackupReport()">📚 Odczytaj raport całego backupu</div>
        <div id="m-open-txt-report" onclick="openSavedTextReport()">📂 Otwórz raport (.txt)...</div>
        <hr>
        <div id="m-open-backup" onclick="pywebview.api.open_folder('backup')">📦 Otwórz folder backup/</div>
        <div id="m-open-out" onclick="pywebview.api.open_folder('pdf_out')">📁 Otwórz folder pdf_out/</div>
        <hr>
        <div id="m-exit" onclick="pywebview.api.close_app()">❌ Zamknij</div>
      </div>
    </div>
    <div class="menu-item" onclick="openInfoModal()"><span id="m-info">ℹ️ Jak działa diagnostyka</span></div>
    <div class="menu-item" onclick="openManualModal()"><span id="m-manual">📘 Instrukcja obsługi</span></div>
    <div class="menu-item" onclick="openSyncModal()"><span id="m-sync">☁️ Kopia w chmurze</span></div>
    <div class="menu-item">
      <span id="m-lang">Język 🌐</span>
      <div class="dropdown" id="lang-dropdown"></div>
    </div>
    <div class="menu-item">
      <span id="m-support">Wsparcie ❤️</span>
      <div class="dropdown">
        <div id="m-kofi" onclick="pywebview.api.open_url('kofi')">☕ Postaw kawę (Ko-fi)</div>
        <div id="m-tiktok" onclick="pywebview.api.open_url('tiktok')">🎵 TikTok (@jogin87)</div>
        <div id="m-bug-report" onclick="openBugModal()">🐞 Zgłoś błąd</div>
        <div id="m-check-updates" onclick="checkUpdates(true)">🔄 Sprawdź aktualizacje</div>
      </div>
    </div>
  </div>
  <div class="topbar-right"><span id="upd-badge" style="display:none;cursor:pointer;margin-right:10px;padding:2px 9px;border-radius:10px;background:rgba(34,197,94,0.2);border:1px solid rgba(34,197,94,0.6);color:#bbf7d0;font-size:12px;" onclick="checkUpdates(true)"></span><span id="topbar-ver">Aquarius Codex Pro · Backup Analyzer v__APP_VERSION__</span></div>
</div>

<div class="container">
  <div class="header">
    <div>
      <div class="header-title" id="hdr-title">AQUARIUS CODEX PRO - BACKUP ANALYZER</div>
      <div class="header-sub" id="hdr-sub">Audyt 1:1 paczek HTML ↔ PDF · Wykrywanie uciętych stron, wycieków języków, dubli i artefaktów OCR</div>
    </div>
    __LOGO_HTML__
  </div>

  <div class="main-cols">
    <div class="left-col">
      <div class="hud-card" id="target-drop-card">
        <div class="mode-switch">
          <button type="button" class="mode-btn active" id="mode-all" onclick="setScanMode('all')" data-tip-title="" data-tip-body="">
            📁 Cały katalog backup/
          </button>
          <button type="button" class="mode-btn" id="mode-single" onclick="setScanMode('single')" data-tip-title="" data-tip-body="">
            📖 Jedna wybrana książka
          </button>
          <button type="button" class="mode-btn" id="mode-multi" onclick="setScanMode('multi')" data-tip-title="" data-tip-body="">
            ☑️ Wybrane książki
          </button>
        </div>

        <div class="sort-row" id="row-sort" style="display:none;">
          <span id="txt-sort-lbl">Sortuj:</span>
          <select id="book-sort" onchange="onBookSortChanged()">
            <option value="name_asc" id="opt-sort-name-asc">Nazwa A→Z</option>
            <option value="name_desc" id="opt-sort-name-desc">Nazwa Z→A</option>
            <option value="created_desc" id="opt-sort-created-desc">Utworzone — najnowsze</option>
            <option value="created_asc" id="opt-sort-created-asc">Utworzone — najstarsze</option>
            <option value="modified_desc" id="opt-sort-modified-desc">Zmodyfikowane — najnowsze</option>
            <option value="modified_asc" id="opt-sort-modified-asc">Zmodyfikowane — najstarsze</option>
          </select>
          <button type="button" class="hud-icon-btn" id="btn-refresh-sort" onclick="refreshBookList()">🔄</button>
        </div>

        <div id="row-multi-select" style="display:none; flex-direction:column; gap:6px;">
          <div class="multi-tools">
            <button type="button" class="btn-sm" id="btn-sel-all" onclick="multiSelectAll(true)">☑️ Zaznacz wszystkie</button>
            <button type="button" class="btn-sm" id="btn-sel-none" onclick="multiSelectAll(false)">⬜ Odznacz</button>
            <span class="multi-count" id="multi-count"></span>
          </div>
          <div class="multi-list" id="multi-list"></div>
        </div>

        <div class="path-row" id="row-single-select" style="display:none;">
          <select class="book-select" id="quick-book-select" onchange="onQuickBookPicked()"></select>
          <button type="button" class="hud-icon-btn" id="btn-refresh-books" onclick="refreshBookList()" data-tip-title="" data-tip-body="">🔄</button>
        </div>

        <div class="path-row">
          <input type="text" class="path-input" id="target-path" placeholder="">
          <button type="button" class="hud-icon-btn" id="btn-browse" onclick="browseFolder()" data-tip-title="" data-tip-body="">📂 Wybierz</button>
          <button type="button" class="hud-icon-btn" id="btn-open-target" onclick="openCurrentTarget()" data-tip-title="" data-tip-body="">📁</button>
          <button type="button" class="hud-icon-btn" id="btn-copy-target" onclick="askCopyCurrentTarget()" data-tip-title="" data-tip-body="">📑 Zrób kopię</button>
        </div>

        <div class="hud-pills-row">
          <label class="hud-pill active" id="pill-only-issues" data-tip-title="" data-tip-body="">
            <input type="checkbox" id="chk-only-issues" checked onchange="onFilterPillsChanged()">
            <span class="pill-dot"></span><span id="txt-only-issues">👁️ Tylko problemy</span>
          </label>
          <label class="hud-pill pill-gold" id="pill-restore-out" data-tip-title="" data-tip-body="">
            <input type="checkbox" id="chk-restore-out" onchange="onFilterPillsChanged()">
            <span class="pill-dot"></span><span id="txt-restore-out">📦 Kopiuj do pdf_out/ po resecie</span>
          </label>
        </div>
      </div>

      <div class="books-panel">
        <div class="panel-head">
          <span id="books-panel-title">📚 Wyniki wg książek</span>
          <span id="books-count-badge" style="color:#7dd3fc; font-size:11.5px; font-family:'Consolas',monospace;">0</span>
        </div>
        <div class="books-list" id="books-list"></div>
      </div>

    </div>

    <div class="right-col">
      <div class="hex-grid">
        <div class="hex-card-wrap" id="hex-books" data-tip-title="" data-tip-body="">
          <div class="hex-card-border">
            <div class="hex-card-inner">
              <div class="hex-title" id="hex-books-t">📚 Książki</div>
              <div class="hex-val" id="stat-books">—</div>
              <div class="hex-sub" id="stat-books-sub">gotowe do audytu</div>
            </div>
          </div>
        </div>

        <div class="hex-card-wrap" id="hex-score" data-tip-title="" data-tip-body="">
          <div class="hex-card-border">
            <div class="hex-card-inner">
              <div class="hex-title" id="hex-score-t">⭐ Ocena</div>
              <div class="hex-val" id="stat-score">—</div>
              <div class="hex-sub" id="stat-score-sub">skala 0–100</div>
            </div>
          </div>
        </div>

        <div class="hex-card-wrap" id="hex-chunks" data-tip-title="" data-tip-body="">
          <div class="hex-card-border">
            <div class="hex-card-inner">
              <div class="hex-title" id="hex-chunks-t">📄 Paczki</div>
              <div class="hex-val" id="stat-chunks">—</div>
              <div class="hex-sub" id="stat-chunks-sub">0 z PDF 1:1</div>
            </div>
          </div>
        </div>

        <div class="hex-card-wrap" id="hex-crit" data-tip-title="" data-tip-body="">
          <div class="hex-card-border">
            <div class="hex-card-inner">
              <div class="hex-title" id="hex-crit-t">❌ Krytyczne</div>
              <div class="hex-val" id="stat-crit">—</div>
              <div class="hex-sub" id="stat-crit-sub">ucięte / język</div>
            </div>
          </div>
        </div>

        <div class="hex-card-wrap" id="hex-warn" data-tip-title="" data-tip-body="">
          <div class="hex-card-border">
            <div class="hex-card-inner">
              <div class="hex-title" id="hex-warn-t">⚠️ Ostrzeżenia</div>
              <div class="hex-val" id="stat-warn">—</div>
              <div class="hex-sub" id="stat-warn-sub">duble / artefakty</div>
            </div>
          </div>
        </div>
      </div>

      <div class="actions">
        <button type="button" class="pill-btn btn-start" id="btn-scan" onclick="startScan()">▶ <span id="txt-scan">ROZPOCZNIJ ANALIZĘ</span></button>
        <button type="button" class="pill-btn btn-stop" id="btn-stop" onclick="stopScan()" disabled>⏹ <span id="txt-stop">STOP</span></button>
        <button type="button" class="pill-btn btn-save" id="btn-save-report" onclick="saveReport()" disabled>💾 <span id="txt-save-report">ZAPISZ RAPORT</span></button>
        <button type="button" class="pill-btn btn-save" id="btn-open-reports" onclick="pywebview.api.open_folder('raports')"><span id="txt-open-reports">📂 OTWÓRZ RAPORTY</span></button>
        <button type="button" class="pill-btn btn-reset" id="btn-reset-all" onclick="askResetAll()" disabled>🔧 <span id="txt-reset-all">RESETUJ USZKODZONE</span></button>
        <button type="button" class="pill-btn btn-reset" id="btn-reset-trunc" onclick="askResetTruncated()" disabled><span id="txt-reset-trunc">✂️ RESETUJ URWANE</span></button>
        <button type="button" class="pill-btn btn-reset" id="btn-reset-both" onclick="askResetBoth()" disabled><span id="txt-reset-both">🔧✂️ USZKODZONE + URWANE</span></button>
        <button type="button" class="pill-btn btn-load" id="btn-load-saved" onclick="loadSavedAnalyses()" data-tip-title="" data-tip-body=""><span id="txt-load-saved">📥 WCZYTAJ ZAPISANĄ</span></button>
        <button type="button" class="pill-btn btn-reset" id="btn-reset-warn" style="grid-column: 1 / 3;" onclick="askResetWarnings()" disabled><span id="txt-reset-warn">⚠️ RESETUJ OSTRZEŻENIA</span></button>
        <button type="button" class="pill-btn btn-load" id="btn-whole-backup-top" style="grid-column: 3 / 5;" onclick="loadWholeBackupReport()" data-tip-title="" data-tip-body=""><span id="txt-whole-backup-top">📚 RAPORT CAŁEGO BACKUPU</span></button>
      </div>

    <div class="progress-wrap">
      <div class="progress-track"><div class="progress-fill" id="progress-fill"></div></div>
      <div class="progress-label" id="progress-label">Gotowy</div>
    </div>

      <div class="detail-col">
        <div class="tab-bar">
          <div class="tab-btns">
            <button type="button" class="tab-btn active" id="tab-table" onclick="switchView('table')">📊 Tabela paczek</button>
            <button type="button" class="tab-btn" id="tab-final" onclick="switchView('final')">📘 Plik końcowy</button>
            <button type="button" class="tab-btn" id="tab-compare" onclick="switchView('compare')">⚖️ Porównaj A vs B</button>
            <button type="button" class="tab-btn" id="tab-report" onclick="switchView('report')">📋 Raport tekstowy</button>
          </div>
          <div class="detail-actions">
            <button type="button" class="btn-sm" id="btn-copy-report" onclick="copyReport()" disabled>📋 Kopiuj raport</button>
            <button type="button" class="btn-sm" id="btn-report-bug" onclick="openBugModalFromReport()">🐞</button>
          </div>
        </div>

        <div class="detail-body">
          <div id="view-table" style="display:flex; flex-direction:column; flex:1; min-height:0;">
            <div class="book-toolbar" id="book-toolbar" style="display:none;">
              <div class="book-toolbar-title" id="sel-book-title">—</div>
              <div class="book-toolbar-btns">
                <button type="button" class="btn-sm" id="btn-book-folder" onclick="openSelectedBookDir()">📂 Folder</button>
                <button type="button" class="btn-sm" id="btn-book-report" onclick="saveSelectedBookReport()" data-tip-title="" data-tip-body="">💾 Raport</button>
                <button type="button" class="btn-sm warn" id="btn-reset-book" onclick="askResetSelectedBook()">🔧 Resetuj krytyczne</button>
                <button type="button" class="btn-sm warn" id="btn-reset-book-warn" onclick="askResetSelectedBookWarnings()" disabled>⚠️ Brak ostrzeżeń</button>
                <button type="button" class="btn-sm ok" id="btn-restore-book" onclick="restoreSelectedBook()">📦 Przywróć do pdf_out/</button>
                <button type="button" class="btn-sm" id="btn-copy-book" onclick="copySelectedBook()">📑 Kopia</button>
              </div>
            </div>
            <div class="click-hint-bar" id="click-row-hint" style="display:none;">💡 Kliknij dowolny wiersz paczki, aby podejrzeć dokładne wycinki wykrytych błędów.</div>
            <div class="table-wrap" id="table-wrap"></div>
          </div>

          <div id="view-final" style="display:none; flex-direction:column; flex:1; min-height:0;">
            <div class="final-scroll" id="final-audit-wrap"></div>
          </div>

          <div id="view-compare" style="display:none; flex-direction:column; flex:1; min-height:0;">
            <div class="cmp-bar">
              <div class="cmp-pick-row">
                <span style="font-weight:700; color:#38bdf8;" id="lbl-cmp-a">Wersja A:</span>
                <select class="book-select" id="cmp-sel-a"></select>
                <button type="button" class="btn-sm" onclick="browseCompareDir('a')" id="btn-cmp-dir-a">📂</button>
                <button type="button" class="btn-sm" onclick="pickCompareSnapshot('a')" id="btn-cmp-snap-a">📄</button>
              </div>
              <div class="cmp-pick-row">
                <span style="font-weight:700; color:#f5c754;" id="lbl-cmp-b">Wersja B:</span>
                <select class="book-select" id="cmp-sel-b"></select>
                <button type="button" class="btn-sm" onclick="browseCompareDir('b')" id="btn-cmp-dir-b">📂</button>
                <button type="button" class="btn-sm" onclick="pickCompareSnapshot('b')" id="btn-cmp-snap-b">📄</button>
              </div>
              <div style="display:flex; gap:8px; align-items:center;">
                <button type="button" class="btn-sm ok" id="btn-cmp-run" onclick="runCompareAB()">⚖️ PORÓWNAJ A vs B</button>
                <button type="button" class="btn-sm" id="btn-cmp-save" onclick="saveCompareReport()" disabled>💾 Zapisz porównanie</button>
                <span id="cmp-status-msg" style="font-size:11.5px; color:#9bc0e0; margin-left:auto;"></span>
              </div>
            </div>
            <div class="final-scroll" id="compare-results-wrap"></div>
          </div>

          <div id="view-report" style="display:none; flex-direction:column; flex:1; min-height:0;">
            <div class="book-toolbar" id="report-toolbar">
              <div class="book-toolbar-title" id="report-toolbar-title">📋 Raport tekstowy</div>
              <div class="book-toolbar-btns">
                <button type="button" class="btn-sm" id="btn-whole-backup-report" onclick="loadWholeBackupReport()">📚 Raport całego backupu</button>
                <button type="button" class="btn-sm" id="btn-open-txt-report" onclick="openSavedTextReport()">📂 Otwórz raport (.txt)</button>
              </div>
            </div>
            <div class="report-pre" id="report-pre"></div>
          </div>
        </div>
      </div>

    </div>
  </div>

  <div class="footer">
    <span id="status-foot"></span>
    <div class="footer-right">
      <span>creator: jogin87</span>
      <span class="social-badge badge-kofi" onclick="pywebview.api.open_url('kofi')">☕ Ko-fi</span>
      <span class="social-badge badge-tiktok" onclick="pywebview.api.open_url('tiktok')">🎵 TikTok</span>
    </div>
  </div>
</div>

<div class="modal-overlay" id="snap-modal" onclick="if(event.target===this) closeSnapModal()">
  <div class="modal-card" style="width:640px;">
    <div class="modal-head" id="snap-title">📄</div>
    <div class="modal-body" style="white-space:normal; display:flex; flex-direction:column; gap:8px;">
      <div id="snap-intro" style="font-size:12.5px; opacity:0.9;"></div>
      <div class="multi-list" id="snap-list" style="max-height:320px;"></div>
    </div>
    <div class="modal-foot">
      <button type="button" class="btn-sm" id="snap-other" onclick="pickSnapshotFile()">📂</button>
      <button type="button" class="btn-sm" id="snap-close" onclick="closeSnapModal()">✕</button>
    </div>
  </div>
</div>
<div class="modal-overlay" id="bug-modal" onclick="if(event.target===this) closeBugModal()">
  <div class="modal-card" style="width:640px;">
    <div class="modal-head" id="bug-title">🐞</div>
    <div class="modal-body" style="white-space:normal;display:flex;flex-direction:column;gap:9px;">
      <div id="bug-intro" style="font-size:12.5px;opacity:0.9;"></div>
      <textarea id="bug-desc" rows="5" maxlength="5000" style="padding:8px 10px;border-radius:8px;border:1px solid rgba(56,189,248,0.5);background:#081728;color:#e2f1ff;font-size:13px;resize:vertical;"></textarea>
      <input type="email" id="bug-email" maxlength="200" autocomplete="off" style="padding:7px 10px;border-radius:8px;border:1px solid rgba(56,189,248,0.5);background:#081728;color:#e2f1ff;font-size:13px;">
      <label style="display:flex;gap:8px;align-items:center;font-size:13px;"><input type="checkbox" id="bug-include-log" checked onchange="bugPreviewLog()"><span id="bug-include-log-lbl"></span></label>
      <select id="bug-log" onchange="bugPreviewLog()" style="padding:6px 8px;border-radius:8px;border:1px solid rgba(56,189,248,0.5);background:#081728;color:#e2f1ff;font-size:12.5px;"></select>
      <textarea id="bug-log-preview" rows="6" readonly style="padding:6px 8px;border-radius:8px;border:1px solid rgba(155,192,224,0.3);background:#06111f;color:#9fb6cc;font-family:Consolas,monospace;font-size:11px;resize:vertical;"></textarea>
      <div id="bug-privacy" style="font-size:11.5px;opacity:0.75;"></div>
      <div id="bug-msg" style="min-height:18px;font-size:13px;white-space:pre-line;"></div>
    </div>
    <div class="modal-foot">
      <button type="button" class="btn-sm" id="bug-open-dir" style="display:none;" onclick="pywebview.api.open_bug_reports_dir()">📂</button>
      <button type="button" class="btn-sm ok" id="bug-send" onclick="sendBugReport()">📨</button>
      <button type="button" class="btn-sm" id="bug-close" onclick="closeBugModal()">✕</button>
    </div>
  </div>
</div>
<div class="modal-overlay" id="modal-box" onclick="if(event.target===this) closeModal()">
  <div class="modal-card">
    <div class="modal-head" id="modal-title"></div>
    <div class="modal-body" id="modal-body"></div>
    <div class="modal-foot" id="modal-foot"></div>
  </div>
</div>

<div id="hud-tooltip"><div class="tt-title"></div><div class="tt-body"></div></div>

<script>
  let STATE = {
    guiLang: "pl",
    i18n: {},
    guiLanguages: {},
    mode: "all",
    defaultBackupDir: "",
    availableBooks: [],
    lastResult: null,
    lastCompare: null,
    selectedBookIdx: -1,
    running: false,
    view: "table",
  };

  function tr(key, vars) {
    let s = (STATE.i18n && STATE.i18n[key] !== undefined) ? String(STATE.i18n[key]) : key;
    if (vars) {
      for (const [k, v] of Object.entries(vars)) {
        s = s.replaceAll(`{${k}}`, String(v));
      }
    }
    return s;
  }

  // ---- v1.7.9: 🐞 raport błędu / 🔄 aktualizacje ----
  async function openBugModal() {
    setTxt("bug-title", tr("bug_title")); setTxt("bug-intro", tr("bug_intro"));
    document.getElementById("bug-desc").placeholder = tr("bug_desc_ph");
    document.getElementById("bug-email").placeholder = tr("bug_email_ph");
    setTxt("bug-include-log-lbl", tr("bug_include_log")); setTxt("bug-privacy", tr("bug_privacy"));
    setTxt("bug-send", tr("bug_send")); setTxt("bug-close", tr("bug_close")); setTxt("bug-open-dir", tr("bug_open_dir"));
    setTxt("bug-msg", "");
    document.getElementById("bug-open-dir").style.display = "none";
    document.getElementById("bug-send").disabled = false;
    const sel = document.getElementById("bug-log");
    sel.innerHTML = "";
    let logs = [];
    try { logs = await pywebview.api.list_report_logs(); } catch (e) {}
    for (const lg of (logs || [])) {
      const o = document.createElement("option"); o.value = lg.name; o.textContent = `${lg.date} · ${lg.name}`; sel.appendChild(o);
    }
    if (!logs || !logs.length) { const o = document.createElement("option"); o.value = ""; o.textContent = tr("bug_no_logs"); sel.appendChild(o); }
    document.getElementById("bug-modal").classList.add("open");
    bugPreviewLog();
  }
  function closeBugModal() { document.getElementById("bug-modal").classList.remove("open"); }
  // v1.8.0: 🐞 obok „Kopiuj raport” — zgłoszenie z nazwą i oceną zaznaczonej książki
  async function openBugModalFromReport() {
    await openBugModal();
    const desc = document.getElementById("bug-desc");
    const book = (STATE.lastResult && STATE.selectedBookIdx >= 0) ? (STATE.lastResult.books || [])[STATE.selectedBookIdx] : null;
    if (desc && !desc.value.trim() && book) {
      const score = book.score !== undefined ? ` · ${book.score}/100 (${book.grade || ""})` : "";
      desc.value = tr("bug_prefill_book", { NAME: book.folder_name || "", SCORE: score, CRIT: book.critical_count || 0, WARN: book.warning_count || 0 }) + "\n\n";
      desc.focus(); desc.setSelectionRange(desc.value.length, desc.value.length);
    }
  }
  async function bugPreviewLog() {
    const on = document.getElementById("bug-include-log").checked;
    const name = document.getElementById("bug-log").value;
    const pv = document.getElementById("bug-log-preview");
    document.getElementById("bug-log").disabled = !on;
    pv.style.display = on ? "" : "none";
    if (!on || !name) { pv.value = ""; return; }
    try { pv.value = await pywebview.api.preview_report_log(name); } catch (e) { pv.value = ""; }
    pv.scrollTop = pv.scrollHeight;
  }
  async function sendBugReport() {
    const msg = document.getElementById("bug-msg");
    const btn = document.getElementById("bug-send");
    const desc = (document.getElementById("bug-desc").value || "").trim();
    if (desc.length < 5) { msg.style.color = "#fbbf24"; msg.textContent = tr("bug_err_description"); return; }
    btn.disabled = true; msg.style.color = "#cde4f7"; msg.textContent = tr("bug_sending");
    let res = null;
    try {
      res = await pywebview.api.send_bug_report(desc, document.getElementById("bug-email").value || "",
        document.getElementById("bug-log").value || "", document.getElementById("bug-include-log").checked);
    } catch (e) { res = { code: "server" }; }
    const code = (res && res.code) || "server";
    if (code === "ok") { msg.style.color = "#86efac"; msg.textContent = tr("bug_ok", { ID: res.id || "" }); return; }
    btn.disabled = false; msg.style.color = "#fbbf24";
    let txt = code === "rate" ? tr("bug_err_rate") : (code === "mail" ? tr("bug_err_mail") : tr("bug_err_network"));
    if (res && res.saved_path) { txt += "\n" + tr("bug_saved", { PATH: res.saved_path }); document.getElementById("bug-open-dir").style.display = ""; }
    msg.textContent = txt;
  }
  async function checkUpdates(manual) {
    let r = null;
    try { r = await pywebview.api.check_updates(!!manual); } catch (e) {}
    const b = document.getElementById("upd-badge");
    if (r && r.update && b) { b.textContent = tr("upd_badge", { VER: r.latest }); b.style.display = ""; }
    if (!manual || !r || r.skipped) return;
    let body;
    if (r.code === "network") body = tr("upd_err_network");
    else if (r.code === "format") body = tr("upd_err_format");
    else if (r.update) body = tr("upd_available", { VER: r.latest, DATE: r.date || "", CUR: r.current }) + (r.notes ? "\n\n" + r.notes : "") + "\n\n" + tr("upd_howto");
    else body = tr("upd_latest", { CUR: r.current });
    setTxt("modal-title", tr("upd_title"));
    const mb = document.getElementById("modal-body");
    mb.innerHTML = escapeHtml(body).replace(/\n/g, "<br>");
    const UPD_URL = r.url || "";
    document.getElementById("modal-foot").innerHTML =
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_close"))}</button>` +
      (r.update ? `<button type="button" class="btn-sm ok" id="upd-dl-btn">${escapeHtml(tr("upd_download"))}</button>` : "");
    const dl = document.getElementById("upd-dl-btn");
    if (dl) dl.onclick = () => pywebview.api.open_download_page(UPD_URL);
    document.getElementById("modal-box").classList.add("open");
  }

  function setTxt(id, val) {
    const el = document.getElementById(id);
    if (el && val !== undefined) el.textContent = val;
  }

  function setTip(id, titleKey, bodyKey) {
    const el = document.getElementById(id);
    if (!el) return;
    el.setAttribute("data-tip-title", tr(titleKey));
    el.setAttribute("data-tip-body", tr(bodyKey));
  }

  function renderLangDropdown() {
    const dd = document.getElementById("lang-dropdown");
    if (!dd) return;
    dd.innerHTML = "";
    for (const [code, label] of Object.entries(STATE.guiLanguages || {})) {
      const item = document.createElement("div");
      const active = code === STATE.guiLang;
      item.className = active ? "lang-active" : "";
      item.textContent = (active ? "✓ " : "   ") + label;
      item.onclick = async () => {
        const res = await pywebview.api.set_gui_language(code);
        applyI18n(res);
      };
      dd.appendChild(item);
    }
  }

  function applyI18n(payload) {
    if (payload && payload.gui_lang) STATE.guiLang = payload.gui_lang;
    if (payload && payload.i18n) STATE.i18n = payload.i18n;
    document.documentElement.lang = STATE.guiLang || "pl";

    setTxt("m-file", tr("m_file"));
    setTxt("m-browse", tr("m_browse"));
    setTxt("m-save-report", tr("m_save_report"));
    setTxt("m-whole-backup-report", tr("m_whole_backup_report"));
    setTxt("m-open-txt-report", tr("m_open_txt_report"));
    setTxt("m-open-backup", tr("m_open_backup"));
    setTxt("m-open-out", tr("m_open_out"));
    setTxt("m-exit", tr("m_exit"));
    setTxt("m-info", tr("m_info"));
    setTxt("m-manual", tr("m_manual"));
    setTxt("m-lang", tr("m_lang"));
    setTxt("m-support", tr("m_support"));
    setTxt("m-kofi", tr("m_kofi"));
    setTxt("m-bug-report", tr("menu_bug_report"));
    setTxt("m-check-updates", tr("menu_check_updates"));
    setTxt("m-tiktok", tr("m_tiktok"));
    setTxt("topbar-ver", tr("topbar_ver"));

    setTxt("hdr-title", tr("hdr_title"));
    setTxt("hdr-sub", tr("hdr_sub"));

    setTxt("mode-all", tr("mode_all"));
    setTip("mode-all", "mode_all_tip_t", "mode_all_tip_b");
    setTxt("mode-single", tr("mode_single"));
    setTip("mode-single", "mode_single_tip_t", "mode_single_tip_b");
    setTip("btn-refresh-books", "refresh_tip_t", "refresh_tip_b");

    const pathInp = document.getElementById("target-path");
    if (pathInp) pathInp.placeholder = tr("path_placeholder");
    setTxt("btn-browse", tr("btn_browse"));
    setTip("btn-browse", "btn_browse_tip_t", "btn_browse_tip_b");
    setTip("btn-open-target", "btn_open_dir_tip_t", "btn_open_dir_tip_b");
    setTip("btn-copy-target", "copy_target_tip_t", "copy_target_tip_b");
    setTxt("btn-copy-target", tr("btn_copy_target"));

    setTxt("txt-only-issues", tr("pill_only_issues"));
    setTip("pill-only-issues", "pill_only_issues_tip_t", "pill_only_issues_tip_b");
    setTxt("txt-restore-out", tr("pill_restore_out"));
    setTip("pill-restore-out", "pill_restore_out_tip_t", "pill_restore_out_tip_b");

    setTxt("hex-books-t", tr("hex_books_t"));
    setTip("hex-books", "hex_books_tip_t", "hex_books_tip_b");
    setTxt("hex-score-t", tr("hex_score_t"));
    setTip("hex-score", "hex_score_tip_t", "hex_score_tip_b");
    setTxt("hex-chunks-t", tr("hex_chunks_t"));
    setTip("hex-chunks", "hex_chunks_tip_t", "hex_chunks_tip_b");
    setTxt("hex-crit-t", tr("hex_crit_t"));
    setTip("hex-crit", "hex_crit_tip_t", "hex_crit_tip_b");
    setTxt("hex-warn-t", tr("hex_warn_t"));
    setTip("hex-warn", "hex_warn_tip_t", "hex_warn_tip_b");

    setTxt("txt-scan", STATE.running ? tr("btn_scanning") : tr("btn_scan"));
    setTxt("txt-stop", tr("btn_stop"));
    setTxt("txt-reset-all", tr("btn_reset_all"));
    setTxt("txt-reset-trunc", tr("btn_reset_trunc"));
    setTxt("txt-reset-both", tr("btn_reset_both"));
    setTxt("txt-reset-warn", (STATE.lastResult && STATE.lastResult.total_warnings > 0)
      ? `${tr("btn_reset_warn")} (${STATE.lastResult.total_warnings})`
      : tr("btn_reset_warn"));
    setTxt("txt-load-saved", tr("btn_load_saved"));
    setTip("btn-load-saved", "load_saved_tip_t", "load_saved_tip_b");
    setTip("btn-cmp-snap-a", "cmp_snap_tip_t", "cmp_snap_tip_b");
    setTip("btn-cmp-snap-b", "cmp_snap_tip_t", "cmp_snap_tip_b");
    setTxt("mode-multi", tr("mode_multi"));
    setTip("mode-multi", "mode_multi_tip_t", "mode_multi_tip_b");
    setTxt("txt-sort-lbl", tr("sort_lbl"));
    [["opt-sort-name-asc","sort_name_asc"],["opt-sort-name-desc","sort_name_desc"],["opt-sort-created-desc","sort_created_desc"],
     ["opt-sort-created-asc","sort_created_asc"],["opt-sort-modified-desc","sort_modified_desc"],["opt-sort-modified-asc","sort_modified_asc"]]
      .forEach(([id, k]) => setTxt(id, tr(k)));
    setTxt("btn-sel-all", tr("sel_all"));
    setTxt("btn-sel-none", tr("sel_none"));
    if (STATE.availableBooks) renderMultiList();
    setTxt("txt-save-report", tr("btn_save_report"));
    setTxt("txt-open-reports", tr("btn_open_reports"));

    setTxt("books-panel-title", tr("books_panel_title"));
    setTxt("tab-table", tr("tab_table"));
    setTxt("tab-final", tr("tab_final"));
    setTxt("tab-compare", tr("tab_compare"));
    setTxt("tab-report", tr("tab_report"));
    setTxt("click-row-hint", tr("click_row_hint"));
    setTxt("lbl-cmp-a", tr("cmp_pick_a"));
    setTxt("lbl-cmp-b", tr("cmp_pick_b"));
    setTxt("btn-cmp-run", tr("cmp_btn_run"));
    setTxt("btn-cmp-save", tr("cmp_btn_save"));
    setTxt("txt-whole-backup-top", tr("btn_whole_backup_report").toUpperCase());
    setTxt("report-toolbar-title", tr("tab_report"));
    setTxt("btn-whole-backup-report", tr("btn_whole_backup_report"));
    setTxt("btn-open-txt-report", tr("btn_open_txt_report"));
    setTxt("btn-copy-report", tr("btn_copy_report"));
    setTxt("btn-book-folder", tr("btn_book_folder"));
    setTxt("btn-book-report", tr("btn_book_report"));
    setTip("btn-book-report", "btn_book_report_tip_t", "btn_book_report_tip_b");
    setTxt("btn-restore-book", tr("btn_book_restore"));
    setTxt("btn-copy-book", tr("btn_book_copy"));
    setTxt("m-sync", tr("m_sync"));
    // v1.7.9x: podpowiedzi w chmurce dla każdego przycisku
    [["btn-scan","tip_scan"],["btn-stop","tip_stop"],["btn-save-report","tip_save_report"],["btn-open-reports","tip_open_reports"],
     ["btn-reset-all","tip_reset_all"],["btn-reset-trunc","tip_reset_trunc"],["btn-reset-both","tip_reset_both"],
     ["btn-reset-warn","tip_reset_warn"],["btn-reset-book-warn","tip_reset_book_warn"],
     ["btn-refresh-sort","tip_refresh_sort"],["btn-sel-all","tip_sel_all"],["btn-sel-none","tip_sel_none"],
     ["tab-table","tip_tab_table"],["tab-final","tip_tab_final"],["tab-compare","tip_tab_compare"],["tab-report","tip_tab_report"],
     ["btn-whole-backup-top","tip_whole_backup_report"],["btn-whole-backup-report","tip_whole_backup_report"],["btn-open-txt-report","tip_open_txt_report"],["btn-copy-report","tip_copy_report"],["btn-report-bug","tip_report_bug"],["btn-book-folder","tip_book_folder"],["btn-reset-book","tip_reset_book"],
     ["btn-restore-book","tip_restore_book"],["btn-copy-book","tip_copy_book"],["btn-cmp-dir-a","tip_cmp_dir"],["btn-cmp-dir-b","tip_cmp_dir"],
     ["btn-cmp-run","tip_cmp_run"],["btn-cmp-save","tip_cmp_save"]]
      .forEach(([id, k]) => setTip(id, k + "_t", k + "_b"));

    renderLangDropdown();
    populateBookDropdown(STATE.availableBooks);

    if (STATE.lastResult) {
      renderSummaryHex(STATE.lastResult);
      renderBooksList(STATE.lastResult.books || []);
      renderSelectedBookDetail();
      renderFinalBookAudit();
      if (!STATE.running) {
        setProgress(100, tr("prog_done", { books: STATE.lastResult.books_count, chunks: STATE.lastResult.total_chunks }));
      }
      setTxt("status-foot", tr("footer_summary", {
        at: STATE.lastResult.scanned_at,
        books: STATE.lastResult.books_count,
        crit: STATE.lastResult.total_critical,
        warn: STATE.lastResult.total_warnings,
      }));
    } else {
      setTxt("stat-books-sub", tr("hex_books_sub_init"));
      setTxt("stat-score-sub", tr("hex_score_sub_init"));
      setTxt("stat-chunks-sub", tr("hex_chunks_sub_init"));
      setTxt("stat-crit-sub", tr("hex_crit_sub_init"));
      setTxt("stat-warn-sub", tr("hex_warn_sub_init"));
      if (!STATE.running) setTxt("progress-label", tr("prog_ready"));
      document.getElementById("books-list").innerHTML =
        `<div class="empty-state"><strong>${escapeHtml(tr("empty_books_title"))}</strong><span>${tr("empty_books_desc")}</span></div>`;
      document.getElementById("table-wrap").innerHTML =
        `<div class="empty-state"><strong>${escapeHtml(tr("empty_table_title"))}</strong><span>${escapeHtml(tr("empty_table_desc"))}</span></div>`;
      setTxt("report-pre", tr("report_placeholder"));
      setTxt("status-foot", tr("footer_tip"));
    }
  }

  function setProgress(pct, text) {
    const p = Math.max(0, Math.min(100, Number(pct) || 0));
    document.getElementById("progress-fill").style.width = p + "%";
    // v1.7.9x: etapy analizy przychodzą jako „§klucz|bieżąca|wszystkie” — tłumaczymy je na język interfejsu
    const txt = String(text || "").replace(/§(\w+)(?:\|(\d+)\|(\d+))?/g, (_, k, c, t) => tr(k, { cur: c || "", tot: t || "" }).replace(/\s+\/\s*$/, ""));
    document.getElementById("progress-label").textContent = txt ? `${p}% — ${txt}` : `${p}%`;
  }

  function setRunning(on) {
    STATE.running = !!on;
    document.getElementById("btn-scan").disabled = STATE.running;
    document.getElementById("txt-scan").textContent = STATE.running ? tr("btn_scanning") : tr("btn_scan");
    const stopBtn = document.getElementById("btn-stop");
    if (stopBtn) stopBtn.disabled = !STATE.running;
    updateActionButtons();
  }

  function updateActionButtons() {
    const res = STATE.lastResult;
    const hasRes = !!(res && Array.isArray(res.books) && res.books.length > 0);
    const hasCrit = !!(res && res.total_critical > 0);
    document.getElementById("btn-save-report").disabled = STATE.running || !hasRes;
    document.getElementById("btn-copy-report").disabled = STATE.running || !hasRes;
    const btnResetAll = document.getElementById("btn-reset-all");
    btnResetAll.disabled = STATE.running || !hasCrit;
    btnResetAll.classList.toggle("danger", hasCrit);
    const hasTrunc = !!(res && res.total_truncated > 0);
    const btnResetTrunc = document.getElementById("btn-reset-trunc");
    if (btnResetTrunc) btnResetTrunc.disabled = STATE.running || !hasTrunc;
    const btnResetBoth = document.getElementById("btn-reset-both");
    if (btnResetBoth) {
      btnResetBoth.disabled = STATE.running || !(hasCrit || hasTrunc);
      btnResetBoth.classList.toggle("danger", hasCrit || hasTrunc);
    }
    const hasWarn = !!(res && res.total_warnings > 0);
    const btnResetWarn = document.getElementById("btn-reset-warn");
    if (btnResetWarn) {
      btnResetWarn.disabled = STATE.running || !hasWarn;
      const tw = document.getElementById("txt-reset-warn");
      if (tw) tw.textContent = hasWarn ? `${tr("btn_reset_warn")} (${res.total_warnings})` : tr("btn_reset_warn");
    }
  }

  function setScanMode(mode) {
    STATE.mode = ["single", "multi"].includes(mode) ? mode : "all";
    document.getElementById("mode-all").classList.toggle("active", STATE.mode === "all");
    document.getElementById("mode-single").classList.toggle("active", STATE.mode === "single");
    document.getElementById("mode-multi").classList.toggle("active", STATE.mode === "multi");
    document.getElementById("row-single-select").style.display = STATE.mode === "single" ? "flex" : "none";
    document.getElementById("row-multi-select").style.display = STATE.mode === "multi" ? "flex" : "none";
    document.getElementById("row-sort").style.display = STATE.mode === "all" ? "none" : "flex";

    if (STATE.mode === "all" || STATE.mode === "multi") {
      document.getElementById("target-path").value = STATE.defaultBackupDir;
      if (STATE.mode === "multi") renderMultiList();
    } else {
      const sel = document.getElementById("quick-book-select");
      if (sel && sel.value) {
        document.getElementById("target-path").value = sel.value;
      }
    }
  }

  // ---- v1.7.9: sortowanie listy książek + zaznaczanie wybranych ----
  function getBookSort() {
    let v = STATE.bookSort;
    if (!v) { try { v = localStorage.getItem("acx_an_book_sort") || ""; } catch (e) { v = ""; } }
    return ["name_asc","name_desc","created_desc","created_asc","modified_desc","modified_asc"].includes(v) ? v : "created_desc";
  }
  function sortBooks(list) {
    const mode = getBookSort();
    const [key, dir] = mode.split("_");
    const arr = (list || []).slice();
    arr.sort((a, b) => {
      let r;
      if (key === "name") r = String(a.name).localeCompare(String(b.name), undefined, { numeric: true, sensitivity: "base" });
      else r = (Number(a[key]) || 0) - (Number(b[key]) || 0);
      return dir === "desc" ? -r : r;
    });
    return arr;
  }
  function onBookSortChanged() {
    STATE.bookSort = document.getElementById("book-sort").value;
    try { localStorage.setItem("acx_an_book_sort", STATE.bookSort); } catch (e) {}
    // v1.7.9zj: zapamiętaj sortowanie na stałe (analyzer_settings.json) — localStorage w oknie bywa czyszczony
    try { pywebview.api.save_book_sort(STATE.bookSort); } catch (e) {}
    populateBookDropdown(STATE.availableBooks || []);
  }
  function fmtTs(ts) {
    if (!ts) return "—";
    const d = new Date(ts * 1000);
    const p = n => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }
  function renderMultiList() {
    const box = document.getElementById("multi-list");
    if (!box) return;
    if (!STATE.multiSel) STATE.multiSel = new Set();
    const books = STATE.availableBooks || [];
    const key = getBookSort().startsWith("created") ? "created" : "modified";
    const dateLbl = key === "created" ? tr("sel_created") : tr("sel_modified");
    box.innerHTML = "";
    if (!books.length) {
      box.textContent = tr("no_subfolders_opt");
    }
    books.forEach(b => {
      const lab = document.createElement("label");
      lab.className = "multi-item";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = STATE.multiSel.has(b.path);
      cb.onchange = () => { if (cb.checked) STATE.multiSel.add(b.path); else STATE.multiSel.delete(b.path); updateMultiCount(); };
      const nm = document.createElement("span"); nm.className = "mi-name"; nm.textContent = `📖 ${b.name}`; nm.title = b.path;
      const dt = document.createElement("span"); dt.className = "mi-date"; dt.textContent = `${dateLbl} ${fmtTs(b[key])}`;
      lab.appendChild(cb); lab.appendChild(nm); lab.appendChild(dt);
      box.appendChild(lab);
    });
    updateMultiCount();
  }
  function updateMultiCount() {
    const books = STATE.availableBooks || [];
    const n = books.filter(b => STATE.multiSel && STATE.multiSel.has(b.path)).length;
    setTxt("multi-count", tr("sel_count", { n, tot: books.length }));
  }
  function multiSelectAll(on) {
    STATE.multiSel = new Set(on ? (STATE.availableBooks || []).map(b => b.path) : []);
    renderMultiList();
  }

  function populateBookDropdown(books) {
    const prevVal = document.getElementById("quick-book-select")?.value || "";
    STATE.availableBooks = sortBooks(books || []);
    const sortSel = document.getElementById("book-sort");
    if (sortSel) sortSel.value = getBookSort();
    if (STATE.multiSel) {
      const valid = new Set(STATE.availableBooks.map(b => b.path));
      STATE.multiSel = new Set([...STATE.multiSel].filter(p => valid.has(p)));
    }
    renderMultiList();
    const sel = document.getElementById("quick-book-select");
    if (!sel) return;
    sel.innerHTML = "";
    if (!STATE.availableBooks.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = tr("no_subfolders_opt");
      sel.appendChild(opt);
      return;
    }
    STATE.availableBooks.forEach(item => {
      const opt = document.createElement("option");
      opt.value = item.path;
      opt.textContent = `📖 ${item.name}`;
      sel.appendChild(opt);
    });
    if (prevVal && STATE.availableBooks.some(b => b.path === prevVal)) {
      sel.value = prevVal;
    }
    ["cmp-sel-a", "cmp-sel-b"].forEach((cid, idxC) => {
      const csel = document.getElementById(cid);
      if (!csel) return;
      const prevC = csel.value;
      csel.innerHTML = "";
      STATE.availableBooks.forEach(item => {
        const opt = document.createElement("option");
        opt.value = item.path;
        opt.textContent = `📖 ${item.name}`;
        csel.appendChild(opt);
      });
      if (prevC && STATE.availableBooks.some(b => b.path === prevC)) {
        csel.value = prevC;
      } else if (STATE.availableBooks.length > idxC) {
        csel.value = STATE.availableBooks[idxC].path;
      }
    });
  }

  function onQuickBookPicked() {
    const val = document.getElementById("quick-book-select").value;
    if (val) document.getElementById("target-path").value = val;
  }

  async function refreshBookList() {
    // v1.7.9zj: odświeżenie bez restartu — nowe foldery (np. RE2_…) od razu na liście i automatycznie wybrane
    const before = new Set((STATE.availableBooks || []).map(b => b.path));
    const books = await pywebview.api.list_backup_books();
    populateBookDropdown(books || []);
    const fresh = (STATE.availableBooks || []).filter(b => !before.has(b.path));
    const sel = document.getElementById("quick-book-select");
    if (fresh.length && sel) {
      const newest = fresh.slice().sort((a, b) => (Number(b.created) || 0) - (Number(a.created) || 0))[0];
      sel.value = newest.path;
    }
    if (STATE.mode === "single" && sel && sel.value) {
      document.getElementById("target-path").value = sel.value;
    }
    const btns = ["btn-refresh-books", "btn-refresh-sort"].map(id => document.getElementById(id)).filter(Boolean);
    btns.forEach(b => { b.textContent = fresh.length ? `✅ +${fresh.length}` : "✅"; });
    setTimeout(() => btns.forEach(b => { b.textContent = "🔄"; }), 1800);
  }

  async function browseFolder() {
    const res = await pywebview.api.browse_target_folder(STATE.mode);
    if (res && res.path) {
      document.getElementById("target-path").value = res.path;
      if (res.is_single_book && STATE.mode === "all") {
        setScanMode("single");
        document.getElementById("target-path").value = res.path;
      }
    }
  }

  function openCurrentTarget() {
    const p = (document.getElementById("target-path").value || "").trim();
    if (p) pywebview.api.open_path(p);
  }

  function onFilterPillsChanged() {
    document.getElementById("pill-only-issues").classList.toggle("active", document.getElementById("chk-only-issues").checked);
    document.getElementById("pill-restore-out").classList.toggle("active", document.getElementById("chk-restore-out").checked);
    renderSelectedBookDetail();
  }

  function switchView(v) {
    STATE.view = ["table", "final", "compare", "report"].includes(v) ? v : "table";
    ["table", "final", "compare", "report"].forEach(k => {
      const tb = document.getElementById("tab-" + k);
      const vw = document.getElementById("view-" + k);
      if (tb) tb.classList.toggle("active", STATE.view === k);
      if (vw) vw.style.display = STATE.view === k ? "flex" : "none";
    });
    if (STATE.view === "final") renderFinalBookAudit();
  }

  function startScan() {
    const targetPath = (document.getElementById("target-path").value || "").trim();
    if (!targetPath) {
      showInfo(tr("err_no_path_t"), tr("err_no_path_b"));
      return;
    }
    let selected = null;
    if (STATE.mode === "multi") {
      // kolejność analizy = kolejność na posortowanej liście
      selected = (STATE.availableBooks || []).map(b => b.path).filter(p => STATE.multiSel && STATE.multiSel.has(p));
      if (!selected.length) {
        showInfo(tr("err_no_sel_t"), tr("err_no_sel_b"));
        return;
      }
    }
    setRunning(true);
    setProgress(2, tr("prog_scanning"));
    pywebview.api.start_analysis(STATE.mode === "multi" ? STATE.defaultBackupDir : targetPath, selected);
  }

  async function stopScan() {
    const stopBtn = document.getElementById("btn-stop");
    if (stopBtn) stopBtn.disabled = true;
    const lbl = document.getElementById("progress-label");
    if (lbl) lbl.textContent = tr("prog_stopping");
    try { await pywebview.api.stop_analysis(); } catch (e) {}
  }

  function onAnalysisFinished(result) {
    setRunning(false);
    if (result && result.cancelled) {
      setProgress(0, tr("prog_cancelled"));
      return;
    }
    if (!result || result.error) {
      setProgress(0, tr("prog_error"));
      showInfo(tr("err_scan_t"), (result && result.error) || tr("err_scan_b"));
      return;
    }
    STATE.openedReportText = null;
    STATE.lastResult = result;
    setProgress(100, tr("prog_done", { books: result.books_count, chunks: result.total_chunks }));
    renderSummaryHex(result);
    renderBooksList(result.books || []);
    document.getElementById("report-pre").textContent = result.report_text || "";

    if (result.books && result.books.length) {
      const badIdx = result.books.findIndex(b => b.critical_count > 0 || b.warning_count > 0);
      selectBook(badIdx >= 0 ? badIdx : 0);
    } else {
      STATE.selectedBookIdx = -1;
      renderSelectedBookDetail();
    }
    updateActionButtons();
    setTxt("status-foot", tr("footer_summary", {
      at: result.scanned_at,
      books: result.books_count,
      crit: result.total_critical,
      warn: result.total_warnings,
    }));
  }

  function renderSummaryHex(res) {
    document.getElementById("stat-books").textContent = String(res.books_count);
    document.getElementById("stat-books-sub").textContent = tr("stat_books_clean", { ok: res.books_ok });
    document.getElementById("hex-books").className = "hex-card-wrap " + (res.books_count > 0 ? "st-ok" : "");

    const avgS = Number(res.avg_score || 0);
    document.getElementById("stat-score").textContent = res.total_chunks > 0 ? `${avgS}/100` : "—";
    document.getElementById("stat-score-sub").textContent = tr("stat_score_grade");
    document.getElementById("hex-score").className = "hex-card-wrap " + (avgS >= 88 ? "st-ok" : (avgS >= 65 ? "st-busy" : "st-err"));

    document.getElementById("stat-chunks").textContent = String(res.total_chunks);
    document.getElementById("stat-chunks-sub").textContent = tr("stat_chunks_pdf", { pdf: res.chunks_with_pdf });
    document.getElementById("hex-chunks").className = "hex-card-wrap " + (res.total_chunks > 0 ? "st-ok" : "");

    document.getElementById("stat-crit").textContent = String(res.total_critical);
    document.getElementById("stat-crit-sub").textContent = res.total_critical > 0
      ? tr("stat_crit_fix", { n: res.books_critical })
      : tr("stat_crit_zero");
    document.getElementById("hex-crit").className = "hex-card-wrap " + (res.total_critical > 0 ? "st-err" : "st-ok");

    document.getElementById("stat-warn").textContent = String(res.total_warnings);
    document.getElementById("stat-warn-sub").textContent = res.total_warnings > 0
      ? tr("stat_warn_some")
      : tr("stat_warn_zero");
    document.getElementById("hex-warn").className = "hex-card-wrap " + (res.total_warnings > 0 ? "st-busy" : "st-ok");
  }

  function renderBooksList(books) {
    const listEl = document.getElementById("books-list");
    document.getElementById("books-count-badge").textContent = String(books.length);
    listEl.innerHTML = "";
    if (!books.length) {
      listEl.innerHTML = `<div class="empty-state"><strong>${escapeHtml(tr("no_chunks_title"))}</strong><span>${escapeHtml(tr("no_chunks_desc"))}</span></div>`;
      return;
    }
    books.forEach((b, idx) => {
      const div = document.createElement("div");
      div.className = "book-item" + (idx === STATE.selectedBookIdx ? " active" : "");
      div.id = `book-item-${idx}`;
      div.onclick = () => selectBook(idx);

      const ledCls = b.status === "critical" ? "err" : (b.status === "warning" ? "busy" : "ok");
      let badges = "";
      if (b.total_chunks > 0 && b.score !== undefined) {
        const scCls = b.score >= 88 ? "b-ok" : (b.score >= 65 ? "b-warn" : "b-crit");
        badges += `<span class="badge-mini ${scCls}">⭐${b.score}</span> `;
      }
      if (b.critical_count > 0) badges += `<span class="badge-mini b-crit">❌ ${b.critical_count}</span> `;
      if (b.warning_count > 0) badges += `<span class="badge-mini b-warn">⚠️ ${b.warning_count}</span> `;
      if (b.critical_count === 0 && b.warning_count === 0 && b.total_chunks > 0) badges += `<span class="badge-mini b-ok">✓</span>`;

      div.innerHTML = `
        <div class="book-item-top">
          <span class="led ${ledCls}"></span>
          <span class="book-name" title="${escapeHtml(b.folder_name)}">${escapeHtml(b.folder_name)}</span>
        </div>
        <div class="book-meta">
          <span>${escapeHtml(tr("book_meta_fmt", { chunks: b.total_chunks, pdf: b.chunks_with_pdf }))}</span>
          <span>${badges}</span>
        </div>`;
      listEl.appendChild(div);
    });
  }

  function selectBook(idx) {
    STATE.selectedBookIdx = idx;
    document.querySelectorAll(".book-item").forEach((el, i) => el.classList.toggle("active", i === idx));
    renderSelectedBookDetail();
    renderFinalBookAudit();
  }

  function escapeHtml(s) {
    return String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function renderSelectedBookDetail() {
    const toolbar = document.getElementById("book-toolbar");
    const wrap = document.getElementById("table-wrap");
    if (!STATE.lastResult || STATE.selectedBookIdx < 0 || !STATE.lastResult.books[STATE.selectedBookIdx]) {
      toolbar.style.display = "none";
      if (STATE.lastResult) {
        wrap.innerHTML = `<div class="empty-state"><strong>${escapeHtml(tr("pick_book_title"))}</strong><span>${escapeHtml(tr("pick_book_desc"))}</span></div>`;
      }
      return;
    }

    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    toolbar.style.display = "flex";
    const scoreBadge = book.total_chunks > 0 && book.score !== undefined ? ` · ⭐ ${book.score}/100 (${book.grade || ""})` : "";
    document.getElementById("sel-book-title").textContent = tr("book_toolbar_fmt", {
      name: book.folder_name,
      chunks: book.total_chunks,
    }) + scoreBadge;
    const hintBar = document.getElementById("click-row-hint");
    if (hintBar) hintBar.style.display = book.rows && book.rows.length ? "block" : "none";
    const btnResetBook = document.getElementById("btn-reset-book");
    btnResetBook.disabled = STATE.running || book.critical_count === 0 || !book.has_progress;
    btnResetBook.textContent = book.critical_count > 0
      ? tr("btn_book_reset_cnt", { n: book.critical_count })
      : tr("btn_book_reset_none");
    const btnResetBookWarn = document.getElementById("btn-reset-book-warn");
    if (btnResetBookWarn) {
      const wCnt = (book.warning_chunks || []).length;
      btnResetBookWarn.disabled = STATE.running || wCnt === 0 || !book.has_progress;
      btnResetBookWarn.textContent = wCnt > 0
        ? tr("btn_book_reset_warn_cnt", { n: wCnt })
        : tr("btn_book_reset_warn_none");
    }

    const onlyIssues = document.getElementById("chk-only-issues").checked;
    const rows = onlyIssues ? book.rows.filter(r => r.status !== "ok") : book.rows;

    if (!book.rows.length) {
      wrap.innerHTML = `<div class="empty-state"><strong>${escapeHtml(tr("book_no_chunks_title"))}</strong><span>${escapeHtml(tr("book_no_chunks_desc"))}</span></div>`;
      return;
    }

    if (!rows.length) {
      wrap.innerHTML = `
        <div class="empty-state">
          <strong style="color:#4ade80;">${escapeHtml(tr("all_clean_title", { n: book.total_chunks }))}</strong>
          <span>${tr("all_clean_desc")}</span>
        </div>`;
      return;
    }

    const naTxt = escapeHtml(tr("na"));
    let html = `
      <table class="diag-table">
        <thead>
          <tr>
            <th style="width:78px;">${escapeHtml(tr("th_chunk"))}</th>
            <th style="width:92px;">${escapeHtml(tr("th_html"))}</th>
            <th style="width:92px;">${escapeHtml(tr("th_pdf"))}</th>
            <th style="width:86px;">${escapeHtml(tr("th_ratio"))}</th>
            <th>${escapeHtml(tr("th_status"))}</th>
          </tr>
        </thead>
        <tbody>`;

    rows.forEach(r => {
      const cls = r.status === "critical" ? "row-crit" : (r.status === "warning" ? "row-warn" : "row-ok");
      const ratioStr = r.ratio !== null && r.ratio !== undefined ? `${Number(r.ratio).toFixed(1)}%` : naTxt;
      const pdfStr = r.pdf_len ? String(r.pdf_len) : naTxt;
      const msgs = [];
      (r.crit_flags || []).forEach(m => msgs.push(`<span class="flag-crit">❌ ${escapeHtml(m)}</span>`));
      (r.warn_flags || []).forEach(m => msgs.push(`<span class="flag-warn">⚠️ ${escapeHtml(m)}</span>`));
      if (!msgs.length) msgs.push(`<span class="flag-ok">✓ OK</span>`);

      html += `
        <tr class="${cls}" onclick="openChunkInspector(${r.idx})">
          <td><b>#${r.idx}</b></td>
          <td>${r.html_len}</td>
          <td>${pdfStr}</td>
          <td>${ratioStr}</td>
          <td>${msgs.join(" &nbsp;·&nbsp; ")}</td>
        </tr>`;
    });
    html += "</tbody></table>";
    wrap.innerHTML = html;
  }

  function openSelectedBookDir() {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (book && book.path) pywebview.api.open_path(book.path);
  }

  // v1.7.8: kopia backupu książki (… — kopia 1, 2, 3) i synchronizacja backup/ z chmurą
  async function copySelectedBook() {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (!book) return;
    const res = await pywebview.api.copy_book_backup(book.path);
    if (res && res.started) {
      showInfo(tr("copy_running_t"), tr("copy_running_b", { name: book.folder_name }));
    } else {
      showInfo(tr("copy_err_t"), (res && res.error) || "?");
    }
  }

  function askCopyCurrentTarget() {
    const path = (document.getElementById("target-path").value || "").trim();
    if (!path) { showInfo(tr("copy_target_tip_t"), tr("copy_no_target")); return; }
    const name = path.replace(/[\\\/]+$/, "").split(/[\\\/]/).pop();
    showInfo(tr("copy_target_confirm_t"), tr("copy_target_confirm_b", { path: path, name: name }));
    document.getElementById("modal-foot").innerHTML =
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_cancel"))}</button>` +
      `<button type="button" class="btn-sm ok" onclick="doCopyCurrentTarget()">${escapeHtml(tr("copy_btn_yes"))}</button>`;
  }

  async function doCopyCurrentTarget() {
    const path = (document.getElementById("target-path").value || "").trim();
    closeModal();
    const res = await pywebview.api.copy_book_backup(path);
    if (res && res.started) {
      showInfo(tr("copy_running_t"), tr("copy_running_b", { name: res.dest }));
    } else {
      showInfo(tr("copy_err_t"), (res && res.error) || "?");
    }
  }

  function onCopyFinished(res) {
    if (res && res.partial) {
      showInfo(tr("copy_partial_t"), tr("copy_partial_b", { count: res.count, files: res.files, dest: res.dest }));
      try { refreshBookList(); } catch (e) {}
      return;
    }
    if (res && res.ok) {
      showInfo(tr("copy_ok_t"), tr("copy_ok_b", { dest: res.dest, files: res.files, size: res.size }));
      try { refreshBookList(); } catch (e) {}
    } else {
      showInfo(tr("copy_err_t"), (res && res.error) || "?");
    }
  }

  async function openSyncModal() {
    let cfg = {};
    try { cfg = await pywebview.api.get_sync_settings(); } catch (e) {}
    const card = document.querySelector("#modal-box .modal-card");
    if (card) card.classList.add("wide");
    document.getElementById("modal-title").textContent = tr("sync_title");
    const last = cfg.last_sync ? tr("sync_last", { when: cfg.last_sync }) : tr("sync_never");
    document.getElementById("modal-body").innerHTML = `
      <div style="margin-bottom:10px;">${escapeHtml(tr("sync_desc"))}</div>
      <div style="margin:6px 0 4px;font-weight:600;">${escapeHtml(tr("sync_dest_lbl"))}</div>
      <div class="path-row">
        <input type="text" class="path-input" id="sync-dest" value="${escapeHtml(cfg.dir || "")}" placeholder="${escapeHtml(cfg.suggest || "")}">
        <button type="button" class="hud-icon-btn" onclick="pickSyncFolder()">${escapeHtml(tr("sync_pick"))}</button>
      </div>
      <label style="display:flex;gap:8px;align-items:center;margin:10px 0;">
        <input type="checkbox" id="sync-reports" ${cfg.include_reports === false ? "" : "checked"}>
        <span>${escapeHtml(tr("sync_reports"))}</span>
      </label>
      <div id="sync-status" style="margin-top:8px;opacity:.9;">${escapeHtml(last)}</div>`;
    document.getElementById("modal-foot").innerHTML =
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_close"))}</button>` +
      `<button type="button" class="btn-sm sync-btn" onclick="startCloudSync('down')">${escapeHtml(tr("sync_btn_down"))}</button>` +
      `<button type="button" class="btn-sm sync-btn" onclick="startCloudSync('up')">${escapeHtml(tr("sync_btn_up"))}</button>` +
      `<button type="button" class="btn-sm ok sync-btn" onclick="startCloudSync('both')">${escapeHtml(tr("sync_btn_both"))}</button>`;
    document.getElementById("modal-box").classList.add("open");
  }

  async function pickSyncFolder() {
    const r = await pywebview.api.pick_sync_folder();
    if (r && r.path) document.getElementById("sync-dest").value = r.path;
  }

  async function startCloudSync(mode) {
    const inp = document.getElementById("sync-dest");
    const dest = (inp.value || inp.placeholder || "").trim();
    const st = document.getElementById("sync-status");
    if (!dest) { st.textContent = tr("sync_no_dest"); return; }
    inp.value = dest;
    const inclReports = document.getElementById("sync-reports").checked;
    const res = await pywebview.api.start_cloud_sync(dest, inclReports, mode || "both");
    if (res && res.started) {
      document.querySelectorAll(".sync-btn").forEach(b => b.disabled = true);
      st.textContent = tr("sync_running", { pct: 0, msg: "…" });
    } else {
      st.textContent = tr("sync_err", { msg: (res && res.error) || "?" });
    }
  }

  function onSyncProgress(pct, msg) {
    const st = document.getElementById("sync-status");
    if (st) st.textContent = tr("sync_running", { pct: pct, msg: msg });
  }

  function onSyncFinished(res) {
    const st = document.getElementById("sync-status");
    document.querySelectorAll(".sync-btn").forEach(b => b.disabled = false);
    let txt;
    if (res && res.ok) {
      txt = tr("sync_done", { up: res.up, down: res.down, size_up: res.size_up, size_down: res.size_down, errors: res.errors, secs: res.secs });
      if (res.conflicts && res.conflicts.length) txt += "\n\n" + tr("sync_conflicts") + "\n• " + res.conflicts.join("\n• ");
      if (res.skipped_conflicts && res.skipped_conflicts.length) txt += "\n\n" + tr("sync_skipped") + "\n• " + res.skipped_conflicts.join("\n• ");
      if (res.error_list && res.error_list.length) txt += "\n\n" + res.error_list.join("\n");
      if (res.down) { try { refreshBookList(); } catch (e) {} }
    } else {
      txt = tr("sync_err", { msg: (res && res.error) || "?" });
    }
    if (st) { st.style.whiteSpace = "pre-wrap"; st.textContent = txt; }
    else showInfo(tr("sync_title"), txt);
  }

  async function restoreSelectedBook() {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (!book) return;
    const res = await pywebview.api.restore_book_to_out(book.path);
    if (res && res.ok) {
      showInfo(tr("restore_ok_t"), `${res.message}\n\n${tr("restore_ok_hint")}`);
    } else {
      showInfo(tr("restore_err_t"), (res && res.message) || tr("restore_err_b"));
    }
  }

  function applyResetToUI(items) {
    if (!STATE.lastResult || !Array.isArray(STATE.lastResult.books) || !Array.isArray(items)) return;
    for (const it of items) {
      const book = STATE.lastResult.books.find(b => b.path === it.path);
      if (!book) continue;
      const rm = new Set((it.chunks || []).map(Number));
      if (!rm.size) continue;
      book.rows = (book.rows || []).filter(r => !rm.has(Number(r.idx)));
      book.critical_chunks = (book.critical_chunks || []).filter(c => !rm.has(Number(c)));
      book.warning_chunks = (book.warning_chunks || []).filter(c => !rm.has(Number(c)));
      book.truncated_chunks = (book.truncated_chunks || []).filter(c => !rm.has(Number(c)));
      book.critical_count = book.critical_chunks.length;
      book.warning_count = book.warning_chunks.length;
      book.ok_count = book.rows.filter(r => r.status === "ok").length;
      book.total_chunks = book.rows.length;
      book.chunks_with_pdf = book.rows.filter(r => r.pdf_file).length;
      const finIssues = (book.final_audit && book.final_audit.issues) || [];
      const hasFinCrit = finIssues.some(x => x.severity === "critical");
      book.status = (book.critical_count > 0 || hasFinCrit) ? "critical" : ((book.warning_count > 0 || finIssues.length > 0) ? "warning" : "ok");
    }
    const books = STATE.lastResult.books;
    STATE.lastResult.total_chunks = books.reduce((s, b) => s + (b.total_chunks || 0), 0);
    STATE.lastResult.chunks_with_pdf = books.reduce((s, b) => s + (b.chunks_with_pdf || 0), 0);
    STATE.lastResult.total_critical = books.reduce((s, b) => s + (b.critical_count || 0), 0);
    STATE.lastResult.total_warnings = books.reduce((s, b) => s + (b.warning_count || 0), 0);
    STATE.lastResult.total_truncated = books.reduce((s, b) => s + ((b.truncated_chunks || []).length), 0);
    STATE.lastResult.books_ok = books.filter(b => b.status === "ok").length;
    STATE.lastResult.books_warning = books.filter(b => b.status === "warning").length;
    STATE.lastResult.books_critical = books.filter(b => b.status === "critical").length;
    renderSummaryHex(STATE.lastResult);
    renderBooksList(books);
    renderSelectedBookDetail();
    updateActionButtons();
  }

  function askResetSelectedBook() {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (!book || !book.critical_chunks.length) return;
    const restoreOut = document.getElementById("chk-restore-out").checked;
    const body = tr("reset_single_b", {
      name: book.folder_name,
      cnt: book.critical_chunks.length,
      list: book.critical_chunks.join(", "),
      restore_note: restoreOut ? tr("reset_note_copy") : tr("reset_note_keep"),
    });

    openConfirmModal(tr("reset_single_t"), body, async () => {
      const _resetItems = [{ path: book.path, chunks: book.critical_chunks }];
      const res = await pywebview.api.reset_books(_resetItems, restoreOut);
      if (res && res.ok) {
        applyResetToUI(_resetItems);
        showInfo(tr("reset_done_t"), res.summary);
      } else {
        showInfo(tr("reset_err_t"), (res && res.error) || tr("reset_err_b"));
      }
    });
  }

  function askResetSelectedBookWarnings() {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    const wChunks = (book && book.warning_chunks) || [];
    if (!book || !wChunks.length) return;
    const restoreOut = document.getElementById("chk-restore-out").checked;
    const body = tr("reset_warn_single_b", {
      name: book.folder_name,
      cnt: wChunks.length,
      list: wChunks.join(", "),
      restore_note: restoreOut ? tr("reset_note_copy") : tr("reset_note_keep"),
    });
    openConfirmModal(tr("reset_warn_single_t"), body, async () => {
      const _resetItems = [{ path: book.path, chunks: wChunks }];
      const res = await pywebview.api.reset_books(_resetItems, restoreOut);
      if (res && res.ok) {
        applyResetToUI(_resetItems);
        showInfo(tr("reset_done_t"), res.summary);
      } else {
        showInfo(tr("reset_err_t"), (res && res.error) || tr("reset_err_b"));
      }
    });
  }

  function askResetWarnings() {
    if (!STATE.lastResult || !STATE.lastResult.total_warnings) return;
    const targets = STATE.lastResult.books
      .filter(b => b.warning_chunks && b.warning_chunks.length > 0 && b.has_progress)
      .map(b => ({ path: b.path, name: b.folder_name, chunks: b.warning_chunks }));
    if (!targets.length) {
      showInfo(tr("reset_no_prog_t"), tr("reset_no_prog_b"));
      return;
    }
    const restoreOut = document.getElementById("chk-restore-out").checked;
    const lines = targets.map(t => `• ${t.name}: [${t.chunks.join(", ")}]`);
    const body = tr("reset_warn_all_b", {
      cnt: targets.length,
      lines: lines.join("\n"),
      extra: restoreOut ? tr("reset_all_extra") : "",
    });
    openConfirmModal(tr("reset_warn_all_t"), body, async () => {
      const _resetItems = targets;
      const res = await pywebview.api.reset_books(_resetItems, restoreOut);
      if (res && res.ok) {
        applyResetToUI(_resetItems);
        showInfo(tr("reset_done_t"), res.summary);
      } else {
        showInfo(tr("reset_err_t"), (res && res.error) || tr("reset_err_b"));
      }
    });
  }

  function askResetAll() {
    if (!STATE.lastResult || !STATE.lastResult.total_critical) return;
    const targets = STATE.lastResult.books
      .filter(b => b.critical_chunks && b.critical_chunks.length > 0 && b.has_progress)
      .map(b => ({ path: b.path, name: b.folder_name, chunks: b.critical_chunks }));
    if (!targets.length) {
      showInfo(tr("reset_no_prog_t"), tr("reset_no_prog_b"));
      return;
    }
    const restoreOut = document.getElementById("chk-restore-out").checked;
    const lines = targets.map(t => `• ${t.name}: [${t.chunks.join(", ")}]`);
    const body = tr("reset_all_b", {
      cnt: targets.length,
      lines: lines.join("\n"),
      extra: restoreOut ? tr("reset_all_extra") : "",
    });

    openConfirmModal(tr("reset_all_t"), body, async () => {
      const _resetItems = targets;
      const res = await pywebview.api.reset_books(_resetItems, restoreOut);
      if (res && res.ok) {
        applyResetToUI(_resetItems);
        showInfo(tr("reset_done_t"), res.summary);
      } else {
        showInfo(tr("reset_err_t"), (res && res.error) || tr("reset_err_b"));
      }
    });
  }

  function askResetTruncated() {
    if (!STATE.lastResult || !STATE.lastResult.total_truncated) return;
    const targets = STATE.lastResult.books
      .filter(b => b.truncated_chunks && b.truncated_chunks.length > 0 && b.has_progress)
      .map(b => ({ path: b.path, name: b.folder_name, chunks: b.truncated_chunks }));
    if (!targets.length) {
      showInfo(tr("reset_no_prog_t"), tr("reset_no_prog_b"));
      return;
    }
    const restoreOut = document.getElementById("chk-restore-out").checked;
    const lines = targets.map(t => `• ${t.name}: [${t.chunks.join(", ")}]`);
    const body = tr("reset_trunc_b", {
      cnt: targets.length,
      lines: lines.join("\n"),
      extra: restoreOut ? tr("reset_all_extra") : "",
    });
    openConfirmModal(tr("reset_trunc_t"), body, async () => {
      const _resetItems = targets;
      const res = await pywebview.api.reset_books(_resetItems, restoreOut);
      if (res && res.ok) {
        applyResetToUI(_resetItems);
        showInfo(tr("reset_done_t"), res.summary);
      } else {
        showInfo(tr("reset_err_t"), (res && res.error) || tr("reset_err_b"));
      }
    });
  }

  function askResetBoth() {
    if (!STATE.lastResult || !(STATE.lastResult.total_critical || STATE.lastResult.total_truncated)) return;
    const targets = STATE.lastResult.books
      .filter(b => b.has_progress && ((b.critical_chunks && b.critical_chunks.length) || (b.truncated_chunks && b.truncated_chunks.length)))
      .map(b => ({
        path: b.path, name: b.folder_name,
        chunks: [...new Set([...(b.critical_chunks || []), ...(b.truncated_chunks || [])])].sort((x, y) => x - y),
      }));
    if (!targets.length) {
      showInfo(tr("reset_no_prog_t"), tr("reset_no_prog_b"));
      return;
    }
    const restoreOut = document.getElementById("chk-restore-out").checked;
    const lines = targets.map(t => `• ${t.name}: [${t.chunks.join(", ")}]`);
    const body = tr("reset_both_b", { cnt: targets.length, lines: lines.join("\n"), extra: restoreOut ? tr("reset_all_extra") : "" });
    openConfirmModal(tr("reset_both_t"), body, async () => {
      const _resetItems = targets;
      const res = await pywebview.api.reset_books(_resetItems, restoreOut);
      if (res && res.ok) {
        applyResetToUI(_resetItems);
        showInfo(tr("reset_done_t"), res.summary);
      } else {
        showInfo(tr("reset_err_t"), (res && res.error) || tr("reset_err_b"));
      }
    });
  }

  async function saveReport() {
    if (!STATE.lastResult || !STATE.lastResult.report_text) return;
    const books = STATE.lastResult.books || [];
    let namePrefix = "";
    if (books.length === 1 && books[0].folder_name) {
      namePrefix = books[0].folder_name;
    } else if (books.length > 1) {
      const targetBase = String(STATE.lastResult.target || "backup").replace(/[\\/]+$/, "").split(/[\\/]/).pop() || "backup";
      namePrefix = `${targetBase}_${books.length}_ksiazki`;
    }
    const res = await pywebview.api.save_report_dialog(STATE.lastResult.report_text, namePrefix);
    if (res && res.ok) {
      showInfo(tr("save_ok_t"), tr("save_ok_b", { path: res.path }));
    } else if (res && res.error) {
      showInfo(tr("save_err_t"), res.error);
    }
  }

  async function saveSelectedBookReport() {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (!book) return;
    const header = [
      `AQUARIUS CODEX PRO - BACKUP ANALYZER (${STATE.lastResult.scanned_at || ""})`,
      `Cel skanowania: ${book.path || ""}`,
      "",
    ];
    const text = header.concat(book.text_lines || []).join("\n");
    const res = await pywebview.api.save_report_dialog(text, book.folder_name || "");
    if (res && res.ok) {
      showInfo(tr("save_book_ok_t"), tr("save_ok_b", { path: res.path }));
    } else if (res && res.error) {
      showInfo(tr("save_err_t"), res.error);
    }
  }

  async function copyReport() {
    const txt = (STATE.openedReportText !== undefined && STATE.openedReportText !== null)
      ? STATE.openedReportText
      : ((STATE.lastResult && STATE.lastResult.report_text) || "");
    if (!txt) return;
    const res = await pywebview.api.copy_to_clipboard(txt);
    const btn = document.getElementById("btn-copy-report");
    if (res && res.ok) {
      btn.textContent = tr("btn_copied");
      setTimeout(() => { btn.textContent = tr("btn_copy_report"); }, 1500);
    }
  }

  function openChunkInspector(chunkIdx) {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (!book) return;
    const row = (book.rows || []).find(r => r.idx === chunkIdx);
    if (!row) return;

    const card = document.querySelector("#modal-box .modal-card");
    if (card) card.classList.add("wide");
    document.getElementById("modal-title").textContent = tr("chunk_modal_title", { idx: row.idx, name: book.folder_name });

    const bodyEl = document.getElementById("modal-body");
    const snips = row.snippets || [];
    let html = `<div style="margin-bottom:8px; font-family:'Consolas',monospace; font-size:12px; color:#9bc0e0;">` +
      `HTML: <b style="color:#fff;">${row.html_len}</b> · PDF: <b style="color:#fff;">${row.pdf_len || tr("na")}</b> · ` +
      `Ratio: <b style="color:#f5c754;">${row.ratio !== null && row.ratio !== undefined ? row.ratio + "%" : tr("na")}</b> · ` +
      `File: <b style="color:#7dd3fc;">${escapeHtml(row.html_file || "")}</b></div>`;

    if (!snips.length) {
      html += `<div class="snip-card" style="border-left-color:#4ade80;"><div class="snip-msg" style="color:#4ade80;">${escapeHtml(tr("chunk_modal_no_issues"))}</div></div>`;
    } else {
      html += `<div style="font-weight:800; color:#f5c754; margin-bottom:6px;">${escapeHtml(tr("chunk_modal_snippets_hdr"))}</div>`;
      snips.forEach(s => {
        const icon = s.severity === "critical" ? "❌" : "⚠️";
        html += `<div class="snip-card sev-${escapeHtml(s.severity)}">
          <div class="snip-msg">${icon} ${escapeHtml(s.message)}</div>
          ${s.excerpt ? `<div class="snip-quote">${escapeHtml(s.excerpt)}</div>` : ""}
        </div>`;
      });
    }

    if (row.preview) {
      html += `<div style="font-weight:800; color:#7dd3fc; margin:10px 0 5px 0;">${escapeHtml(tr("chunk_modal_preview_hdr"))}</div>` +
        `<div class="snip-card"><div class="snip-quote">${escapeHtml(row.preview)}</div></div>`;
    }

    bodyEl.innerHTML = html;
    // v1.7.9zn: ponowne tłumaczenie JEDNEJ paczki (także z ostrzeżeniem, np. zgubione wzory / za krótka)
    const canReset = row.status === "warning" || row.status === "critical";
    document.getElementById("modal-foot").innerHTML =
      (canReset ? `<button type="button" class="btn-sm" style="margin-right:auto;" onclick="askResetOneChunk(${row.idx})">${escapeHtml(tr("reset_one_btn"))}</button>` : "") +
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_close"))}</button>`;
    document.getElementById("modal-box").classList.add("open");
  }

  function askResetOneChunk(idx) {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (!book) return;
    const restoreOut = document.getElementById("chk-restore-out").checked;
    const body = tr("reset_one_b", {
      name: book.folder_name, idx: idx,
      restore_note: restoreOut ? tr("reset_note_copy") : tr("reset_note_keep"),
    });
    openConfirmModal(tr("reset_one_t", { idx: idx }), body, async () => {
      const _resetItems = [{ path: book.path, chunks: [idx] }];
      const res = await pywebview.api.reset_books(_resetItems, restoreOut);
      if (res && res.ok) {
        applyResetToUI(_resetItems);
        showInfo(tr("reset_done_t"), res.summary);
      } else {
        showInfo(tr("reset_err_t"), (res && res.error) || tr("reset_err_b"));
      }
    });
  }

  function renderFinalBookAudit() {
    const wrap = document.getElementById("final-audit-wrap");
    if (!wrap) return;
    if (!STATE.lastResult || STATE.selectedBookIdx < 0 || !STATE.lastResult.books[STATE.selectedBookIdx]) {
      wrap.innerHTML = `<div class="empty-state"><strong>${escapeHtml(tr("tab_final"))}</strong><span>${escapeHtml(tr("final_no_book"))}</span></div>`;
      return;
    }
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    const fa = book.final_audit || {};
    const imgs = fa.images || {};
    const ga = book.glossary_audit || {};
    const sq = book.sqlite_audit || {};
    const sb = book.score_breakdown || {};

    const kv = (k, v, cls = "") => `<div class="audit-kv"><span>${escapeHtml(k)}</span><b class="${cls}">${escapeHtml(String(v))}</b></div>`;

    let html = `<div class="audit-cards-2">`;

    const scCls = book.score >= 88 ? "good" : (book.score >= 65 ? "warn" : "bad");
    html += `<div class="audit-box">
      <div class="audit-box-title">${escapeHtml(tr("final_card_score"))}</div>
      ${kv("Score", `${book.score}/100 (${book.grade || "—"})`, scCls)}
      ${kv("Chunks penalty", `-${sb.chunks_penalty || 0}`, (sb.chunks_penalty || 0) > 0 ? "warn" : "good")}
      ${kv("Final HTML/PDF penalty", `-${sb.final_penalty || 0}`, (sb.final_penalty || 0) > 0 ? "bad" : "good")}
      ${kv("Images penalty", `-${sb.images_penalty || 0}`, (sb.images_penalty || 0) > 0 ? "warn" : "good")}
      ${kv("Glossary / SQLite penalty", `-${sb.glossary_penalty || 0}`, (sb.glossary_penalty || 0) > 0 ? "warn" : "good")}
    </div>`;

    html += `<div class="audit-box">
      <div class="audit-box-title">${escapeHtml(tr("final_card_html_pdf"))}</div>
      ${fa.has_final_html
        ? kv("HTML", `${fa.final_html_file} (${(fa.final_html_chars || 0).toLocaleString()} ch.${fa.final_pct !== null && fa.final_pct !== undefined ? ` / ${fa.final_pct}%` : ""})`)
        : `<div style="color:#9bc0e0; font-style:italic;">${escapeHtml(tr("final_missing_html"))}</div>`}
      ${kv("TOC HTML (H1-H4 / <p> / fallback)", `${fa.toc_heading_targets || 0} / ${fa.toc_p_targets || 0} / ${fa.toc_fallback_targets || 0}`, (fa.toc_p_targets || 0) > 0 ? "warn" : "good")}
      ${kv("Dead / Out-of-order TOC (HTML)", `${fa.toc_dead_links || 0} / ${fa.toc_out_of_order || 0}`, ((fa.toc_dead_links || 0) + (fa.toc_out_of_order || 0)) > 0 ? "bad" : "good")}
      ${kv("Duplicate TOC / Running headers", `${fa.duplicate_toc_blocks || 0} / ${fa.running_header_leaks || 0}`, (fa.duplicate_toc_blocks || 0) > 0 ? "bad" : ((fa.running_header_leaks || 0) > 0 ? "warn" : "good"))}
      ${kv("JSON / <think> leaks (final)", `${fa.json_leak_final ? "YES" : "0"} / ${fa.think_leak_final || 0}`, (fa.json_leak_final || (fa.think_leak_final || 0) > 0) ? "bad" : "good")}
      ${fa.has_final_pdf ? kv("PDF Outline (total / out-of-order)", `${fa.pdf_bookmarks_total || 0} / ${fa.pdf_bookmarks_out_of_order || 0}`, (fa.pdf_bookmarks_out_of_order || 0) > 0 ? "bad" : "good") : ""}
    </div>`;

    html += `<div class="audit-box">
      <div class="audit-box-title">${escapeHtml(tr("final_card_imgs"))}</div>
      ${kv("Total images / Missing files", `${imgs.total || 0} / ${imgs.missing_files || 0}`, (imgs.missing_files || 0) > 0 ? "bad" : "good")}
      ${kv("Visual duplicates (dHash) / Empty slots", `${imgs.visual_duplicates || 0} / ${imgs.empty_slots || 0}`, ((imgs.visual_duplicates || 0) + (imgs.empty_slots || 0)) > 0 ? "warn" : "good")}
      ${kv("Debug captions / OCR noise", `${imgs.debug_captions || 0} / ${imgs.ocr_noise_near_img || 0}`, ((imgs.debug_captions || 0) + (imgs.ocr_noise_near_img || 0)) > 0 ? "warn" : "good")}
      ${kv("Captions: Orig 1:1 / AI Vision / None", `${imgs.orig_captions || 0} / ${imgs.ai_captions || 0} / ${imgs.uncaptioned || 0}`)}
      ${kv("AI vs Original 1:1 collisions", `${imgs.caption_collisions || 0}`, (imgs.caption_collisions || 0) > 0 ? "warn" : "good")}
    </div>`;

    const modelsStr = sq.models_used ? Object.entries(sq.models_used).slice(0, 3).map(([k, v]) => `${k} (${v})`).join(", ") : "—";
    html += `<div class="audit-box">
      <div class="audit-box-title">${escapeHtml(tr("final_card_gloss"))}</div>
      ${kv("Glossary entries (Total / ✍️ Human / 🎓 AI)", `${ga.total_entries || 0} / ${ga.human_entries || 0} / ${ga.ai_entries || 0}`)}
      ${kv("Col. 3 Human Edit violations", `${ga.human_violations_count || 0}`, (ga.human_violations_count || 0) > 0 ? "warn" : "good")}
      ${kv("Untranslated glossary terms", `${ga.untranslated_terms_count || 0}`, (ga.untranslated_terms_count || 0) > 0 ? "warn" : "good")}
      ${kv("SQLite tracked / Outdated chunks", sq.has_db ? `${sq.tracked_chunks || 0} / ${(sq.outdated_chunks || []).length}` : "—", (sq.outdated_chunks || []).length > 0 ? "warn" : "good")}
      ${sq.has_db ? kv("Models in SQLite", modelsStr || "—") : ""}
    </div>`;

    html += `</div>`;

    const fIssues = fa.issues || [];
    if (!fIssues.length) {
      html += `<div class="snip-card" style="border-left-color:#4ade80;"><div class="snip-msg" style="color:#4ade80;">${escapeHtml(tr("final_no_issues"))}</div></div>`;
    } else {
      html += `<div style="font-weight:800; color:#f5c754; font-size:12.5px;">${escapeHtml(tr("final_issues_hdr"))} (${fIssues.length})</div>`;
      fIssues.forEach(it => {
        const icon = it.severity === "critical" ? "❌" : "⚠️";
        html += `<div class="snip-card sev-${escapeHtml(it.severity)}">
          <div class="snip-msg">${icon} ${escapeHtml(it.message)}</div>
          ${it.excerpt ? `<div class="snip-quote">${escapeHtml(it.excerpt)}</div>` : ""}
        </div>`;
      });
    }
    wrap.innerHTML = html;
  }

  async function browseCompareDir(side) {
    const res = await pywebview.api.browse_target_folder("single");
    if (!res || !res.path) return;
    const sel = document.getElementById(side === "a" ? "cmp-sel-a" : "cmp-sel-b");
    if (!sel) return;
    let opt = Array.from(sel.options).find(o => o.value === res.path);
    if (!opt) {
      opt = document.createElement("option");
      opt.value = res.path;
      opt.textContent = "📖 " + res.path.replace(/[\/]+$/, "").split(/[\/]/).pop();
      sel.appendChild(opt);
    }
    sel.value = res.path;
  }

  // ---- v1.7.9b: zapisane analizy (wczytanie bez skanowania + porównanie „przed / po”) ----
  let SNAP_SIDE = "a";
  function _addCmpOption(side, value, label) {
    const sel = document.getElementById(side === "a" ? "cmp-sel-a" : "cmp-sel-b");
    if (!sel) return;
    let opt = Array.from(sel.options).find(o => o.value === value);
    if (!opt) {
      opt = document.createElement("option");
      opt.value = value;
      opt.textContent = label;
      sel.appendChild(opt);
    }
    sel.value = value;
  }
  function _bookDirOf(v) {
    v = String(v || "");
    if (/\.json$/i.test(v)) return v.replace(/[\\\/][^\\\/]+[\\\/][^\\\/]+$/, "");
    return v;
  }
  async function pickCompareSnapshot(side) {
    SNAP_SIDE = side;
    const sel = document.getElementById(side === "a" ? "cmp-sel-a" : "cmp-sel-b");
    const other = document.getElementById(side === "a" ? "cmp-sel-b" : "cmp-sel-a");
    const dirs = [...new Set([_bookDirOf(sel && sel.value), _bookDirOf(other && other.value)].filter(Boolean))];
    let items = [];
    try { items = await pywebview.api.list_saved_analyses(dirs.length ? dirs : null); } catch (e) {}
    setTxt("snap-title", tr("snap_title"));
    setTxt("snap-intro", tr("snap_intro"));
    setTxt("snap-other", tr("snap_other"));
    setTxt("snap-close", tr("modal_close"));
    const box = document.getElementById("snap-list");
    box.innerHTML = "";
    if (!items || !items.length) box.textContent = tr("snap_none");
    (items || []).forEach(it => {
      const row = document.createElement("div");
      row.className = "multi-item";
      const nm = document.createElement("span"); nm.className = "mi-name";
      nm.textContent = `📄 ${it.book}`; nm.title = it.path;
      const dt = document.createElement("span"); dt.className = "mi-date";
      dt.textContent = `${it.saved_at} · ⭐${it.score ?? "—"} · ❌${it.critical ?? "—"} · ⚠️${it.warnings ?? "—"}`;
      row.appendChild(nm); row.appendChild(dt);
      row.onclick = () => { _useSnapshot(it.path, it.book, it.saved_at); closeSnapModal(); };
      box.appendChild(row);
    });
    document.getElementById("snap-modal").classList.add("open");
  }
  function _useSnapshot(path, book, savedAt) {
    _addCmpOption(SNAP_SIDE, path, `📄 ${book} · ${tr("snap_saved")} ${savedAt || ""}`.trim());
  }
  async function pickSnapshotFile() {
    let r = null;
    try { r = await pywebview.api.pick_snapshot_file(); } catch (e) {}
    if (r && r.path) { _useSnapshot(r.path, r.book || r.path.split(/[\\\/]/).pop(), r.saved_at || ""); closeSnapModal(); }
  }
  function closeSnapModal() { document.getElementById("snap-modal").classList.remove("open"); }

  async function loadSavedAnalyses() {
    let dirs = null;
    let rootDir = "";
    if (STATE.mode === "multi") {
      dirs = (STATE.availableBooks || []).map(b => b.path).filter(p => STATE.multiSel && STATE.multiSel.has(p));
      if (!dirs.length) { showInfo(tr("err_no_sel_t"), tr("err_no_sel_b")); return; }
    } else if (STATE.mode === "single") {
      const v = (document.getElementById("target-path").value || "").trim();
      dirs = v ? [v] : null;
    } else {
      rootDir = (document.getElementById("target-path").value || "").trim();
    }
    STATE.openedReportText = null;
    let res = null;
    try { res = await pywebview.api.load_saved_analyses(dirs, rootDir); } catch (e) { res = { error: String(e) }; }
    if (!res || res.error) { showInfo(tr("snap_load_t"), (res && res.error) || tr("snap_none")); return; }
    if (!res.books || !res.books.length) { showInfo(tr("snap_load_t"), tr("snap_none")); return; }
    onAnalysisFinished(res);
    setProgress(100, tr("snap_loaded", { n: res.books.length }));
  }

  async function loadWholeBackupReport() {
    const curPath = (document.getElementById("target-path").value || "").trim();
    STATE.openedReportText = null;
    let res = null;
    try { res = await pywebview.api.load_whole_backup_report(curPath); } catch (e) { res = { error: String(e) }; }
    if (!res || res.error) { showInfo(tr("btn_whole_backup_report"), (res && res.error) || tr("snap_none")); return; }
    if (!res.books || !res.books.length) { showInfo(tr("btn_whole_backup_report"), tr("snap_none")); return; }
    onAnalysisFinished(res);
    switchView("report");
    setProgress(100, tr("whole_backup_loaded", { n: res.books.length, missing: res.missing_snapshots || 0 }));
  }

  async function openSavedTextReport() {
    let res = null;
    try { res = await pywebview.api.open_text_report_dialog(); } catch (e) { res = { error: String(e) }; }
    if (!res || res.cancelled) return;
    if (res.error) { showInfo(tr("btn_open_txt_report"), res.error); return; }
    STATE.openedReportText = res.text || "";
    document.getElementById("report-pre").textContent = STATE.openedReportText;
    document.getElementById("btn-copy-report").disabled = !STATE.openedReportText;
    switchView("report");
    setProgress(100, tr("txt_report_loaded", { name: res.name || "" }));
    setTxt("status-foot", `${tr("txt_report_loaded", { name: res.name || "" })} (${res.path || ""})`);
  }

  function runCompareAB() {
    const pA = (document.getElementById("cmp-sel-a")?.value || "").trim();
    const pB = (document.getElementById("cmp-sel-b")?.value || "").trim();
    if (!pA || !pB || pA === pB) {
      showInfo(tr("tab_compare"), tr("cmp_err_same"));
      return;
    }
    document.getElementById("btn-cmp-run").disabled = true;
    document.getElementById("cmp-status-msg").textContent = tr("cmp_running");
    pywebview.api.start_compare(pA, pB);
  }

  function onCompareFinished(comp) {
    document.getElementById("btn-cmp-run").disabled = false;
    document.getElementById("cmp-status-msg").textContent = "";
    if (!comp || comp.error) {
      showInfo(tr("err_scan_t"), (comp && comp.error) || tr("err_scan_b"));
      return;
    }
    STATE.lastCompare = comp;
    document.getElementById("btn-cmp-save").disabled = false;
    renderCompareResults(comp);
  }

  function renderCompareResults(comp) {
    const wrap = document.getElementById("compare-results-wrap");
    if (!wrap || !comp) return;
    const a = comp.a, b = comp.b;
    const winTxt = comp.overall_winner === "tie" ? tr("cmp_tie") : comp.overall_winner;

    const sideCard = (lbl, d, isWin) => {
      const mList = d.sqlite_audit && d.sqlite_audit.models_used ? Object.keys(d.sqlite_audit.models_used).slice(0, 3).join(", ") : "—";
      return `<div class="cmp-side-card${isWin ? " winner" : ""}">
        <div style="display:flex; justify-content:space-between; align-items:center;">
          <strong style="color:${lbl === "A" ? "#38bdf8" : "#f5c754"};">${lbl}: ${escapeHtml(d.folder_name)}</strong>
          <span class="badge-mini ${d.score >= 88 ? "b-ok" : (d.score >= 65 ? "b-warn" : "b-crit")}">⭐ ${d.score}/100 (${escapeHtml(d.grade)})</span>
        </div>
        <div class="audit-kv"><span>Chunks / Critical / Warn</span><b>${d.total_chunks} / ❌${d.critical_count} / ⚠️${d.warning_count}</b></div>
        <div class="audit-kv"><span>Total chars / Ratio</span><b>${(d.sum_html_chars || 0).toLocaleString()} (${d.overall_ratio !== null ? d.overall_ratio + "%" : "n/a"})</b></div>
        <div class="audit-kv"><span>Glossary Col. 3 violations</span><b>${(d.glossary_audit || {}).human_violations_count || 0}</b></div>
        <div class="audit-kv"><span>Final HTML/PDF issues</span><b>${((d.final_audit || {}).issues || []).length}</b></div>
        <div class="audit-kv"><span>Models (SQLite)</span><b style="font-size:10.5px;">${escapeHtml(mList || "—")}</b></div>
      </div>`;
    };

    let html = `<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:2px;">
      <strong style="color:#4ade80; font-size:13px;">${escapeHtml(tr("cmp_winner_lbl"))} ${escapeHtml(winTxt)} &nbsp;(A: ${comp.wins_a} · B: ${comp.wins_b} · =: ${comp.ties})</strong>
      <span style="font-size:11px; color:#7dd3fc;">${escapeHtml(tr("cmp_click_hint"))}</span>
    </div>`;

    html += `<div class="cmp-summary-grid">${sideCard("A", a, comp.overall_winner === "A")}${sideCard("B", b, comp.overall_winner === "B")}</div>`;

    html += `<table class="diag-table"><thead><tr>
      <th style="width:62px;">${escapeHtml(tr("th_chunk"))}</th>
      <th>A (chars / % / status)</th>
      <th>B (chars / % / status)</th>
      <th style="width:76px;">${escapeHtml(tr("cmp_th_sim"))}</th>
      <th style="width:68px;">${escapeHtml(tr("cmp_th_win"))}</th>
    </tr></thead><tbody>`;

    (comp.chunk_diffs || []).forEach(d => {
      const fmtS = (st) => st === "ok" ? `<span class="flag-ok">✓ OK</span>` : (st === "warning" ? `<span class="flag-warn">⚠️ warn</span>` : `<span class="flag-crit">❌ ${escapeHtml(st)}</span>`);
      const wBadge = d.winner === "A" ? `<span class="badge-mini b-ok">A</span>` : (d.winner === "B" ? `<span class="badge-mini b-warn">B</span>` : `=`);
      html += `<tr onclick="openCompareDiffModal(${d.idx})">
        <td><b>#${d.idx}</b></td>
        <td>${d.len_a} · ${d.ratio_a !== null ? d.ratio_a + "%" : "—"} · ${fmtS(d.status_a)}</td>
        <td>${d.len_b} · ${d.ratio_b !== null ? d.ratio_b + "%" : "—"} · ${fmtS(d.status_b)}</td>
        <td>${d.similarity_pct !== null ? d.similarity_pct + "%" : "—"}</td>
        <td>${wBadge}</td>
      </tr>`;
    });
    html += `</tbody></table>`;
    wrap.innerHTML = html;
  }

  function openCompareDiffModal(chunkIdx) {
    if (!STATE.lastCompare) return;
    const d = (STATE.lastCompare.chunk_diffs || []).find(x => x.idx === chunkIdx);
    if (!d) return;
    const card = document.querySelector("#modal-box .modal-card");
    if (card) card.classList.add("wide");
    document.getElementById("modal-title").textContent = tr("cmp_diff_modal_t", { idx: d.idx });
    document.getElementById("modal-body").innerHTML = `
      <div class="side-diff-grid">
        <div>
          <div style="font-weight:800; color:#38bdf8; margin-bottom:5px;">A: ${escapeHtml(STATE.lastCompare.a.folder_name)} (${d.len_a} ch.)</div>
          ${d.flags_a.length ? `<div style="font-size:11px; color:#fca5a5; margin-bottom:5px;">${escapeHtml(d.flags_a.join(" · "))}</div>` : ""}
          <div class="side-diff-box">${escapeHtml(d.excerpt_a || "—")}</div>
        </div>
        <div>
          <div style="font-weight:800; color:#f5c754; margin-bottom:5px;">B: ${escapeHtml(STATE.lastCompare.b.folder_name)} (${d.len_b} ch.)</div>
          ${d.flags_b.length ? `<div style="font-size:11px; color:#fca5a5; margin-bottom:5px;">${escapeHtml(d.flags_b.join(" · "))}</div>` : ""}
          <div class="side-diff-box">${escapeHtml(d.excerpt_b || "—")}</div>
        </div>
      </div>`;
    document.getElementById("modal-foot").innerHTML =
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_close"))}</button>`;
    document.getElementById("modal-box").classList.add("open");
  }

  async function saveCompareReport() {
    if (!STATE.lastCompare || !STATE.lastCompare.report_text) return;
    const prefix = `compare_${STATE.lastCompare.a.folder_name}_VS_${STATE.lastCompare.b.folder_name}`;
    const res = await pywebview.api.save_report_dialog(STATE.lastCompare.report_text, prefix);
    if (res && res.ok) showInfo(tr("save_ok_t"), tr("save_ok_b", { path: res.path }));
    else if (res && res.error) showInfo(tr("save_err_t"), res.error);
  }

  function openInfoModal() {
    showInfo(tr("info_modal_t"), tr("info_modal_b"));
  }

  async function openManualModal() {
    let txt = "";
    try { txt = await pywebview.api.get_manual_info(); } catch (e) { txt = String(e); }
    showInfo(tr("m_manual"), txt || "guide/guide_en.txt — not found.");
    const card = document.querySelector("#modal-box .modal-card");
    if (card) card.classList.add("wide");
  }

  function showInfo(title, body) {
    const card = document.querySelector("#modal-box .modal-card");
    if (card) card.classList.remove("wide");
    document.getElementById("modal-title").textContent = title;
    document.getElementById("modal-body").textContent = body;
    document.getElementById("modal-foot").innerHTML =
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_close"))}</button>`;
    document.getElementById("modal-box").classList.add("open");
  }

  let _CONFIRM_CB = null;
  function openConfirmModal(title, body, onYes) {
    _CONFIRM_CB = onYes;
    document.getElementById("modal-title").textContent = title;
    document.getElementById("modal-body").textContent = body;
    document.getElementById("modal-foot").innerHTML =
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_cancel"))}</button>` +
      `<button type="button" class="btn-sm warn" onclick="runConfirmModal()">${escapeHtml(tr("modal_confirm_reset"))}</button>`;
    document.getElementById("modal-box").classList.add("open");
  }
  async function runConfirmModal() {
    const cb = _CONFIRM_CB;
    closeModal();
    if (cb) await cb();
  }
  function closeModal() {
    _CONFIRM_CB = null;
    const card = document.querySelector("#modal-box .modal-card");
    if (card) card.classList.remove("wide");
    document.getElementById("modal-box").classList.remove("open");
  }

  function handleDroppedFolder(path, isSingleBook) {
    if (!path) return;
    setScanMode(isSingleBook ? "single" : "all");
    document.getElementById("target-path").value = path;
    setTxt("status-foot", tr("footer_dropped", { path }));
  }

  let _TT_TIMER = null;
  let _TT_TARGET = null;
  function _hideTip() {
    clearTimeout(_TT_TIMER);
    _TT_TARGET = null;
    document.getElementById("hud-tooltip").classList.remove("visible");
  }
  function _showTip(el) {
    const tip = document.getElementById("hud-tooltip");
    const t = el.getAttribute("data-tip-title") || "";
    const b = el.getAttribute("data-tip-body") || "";
    if (!t && !b) return;
    tip.querySelector(".tt-title").textContent = t;
    tip.querySelector(".tt-body").textContent = b;
    tip.style.left = "-9999px";
    tip.style.top = "-9999px";
    tip.classList.add("visible");
    const r = el.getBoundingClientRect();
    const trRect = tip.getBoundingClientRect();
    let top = (r.top - trRect.height - 10) >= 8 ? (r.top - trRect.height - 10) : (r.bottom + 10);
    let left = Math.max(10, Math.min(window.innerWidth - trRect.width - 10, r.left + r.width / 2 - trRect.width / 2));
    tip.style.left = `${Math.round(left)}px`;
    tip.style.top = `${Math.round(top)}px`;
  }
  function initTooltips() {
    document.addEventListener("pointerover", e => {
      const target = e.target?.closest?.("[data-tip-title], [data-tip-body]");
      if (!target || _TT_TARGET === target) return;
      _TT_TARGET = target;
      clearTimeout(_TT_TIMER);
      _TT_TIMER = setTimeout(() => { if (_TT_TARGET === target) _showTip(target); }, 120);
    });
    document.addEventListener("pointerout", e => {
      if (!_TT_TARGET) return;
      const rel = e.relatedTarget?.closest?.("[data-tip-title], [data-tip-body]");
      if (rel !== _TT_TARGET) _hideTip();
    });
    document.addEventListener("pointerdown", _hideTip);
  }

  function fitWindowScale() {
    const BASE_W = 1120, BASE_H = 780;
    const w = window.innerWidth || BASE_W, h = window.innerHeight || BASE_H;
    const scale = Math.max(0.55, Math.min(1, w / BASE_W, h / BASE_H));
    if (scale < 0.999) {
      document.body.style.zoom = scale;
      document.body.style.width = (w / scale) + "px";
      document.body.style.height = (h / scale) + "px";
    } else {
      document.body.style.zoom = 1;
      document.body.style.width = "100vw";
      document.body.style.height = "100vh";
    }
  }
  window.addEventListener("resize", fitWindowScale);
  window.addEventListener("load", fitWindowScale);

  const dropCard = document.getElementById("target-drop-card");
  document.addEventListener("dragover", e => e.preventDefault());
  document.addEventListener("drop", e => { e.preventDefault(); dropCard.classList.remove("dragover"); });
  dropCard.addEventListener("dragover", e => { e.preventDefault(); dropCard.classList.add("dragover"); });
  dropCard.addEventListener("dragleave", () => dropCard.classList.remove("dragover"));

  window.addEventListener("pywebviewready", async () => {
    initTooltips();
    fitWindowScale();
    const init = await pywebview.api.get_init_state();
    try { const bs = await pywebview.api.get_book_sort(); if (bs) STATE.bookSort = bs; } catch (e) {}
    STATE.defaultBackupDir = init.default_backup_dir || "";
    STATE.guiLanguages = init.gui_languages || {};
    STATE.availableBooks = init.books || [];
    applyI18n({ gui_lang: init.gui_lang || "pl", i18n: init.i18n || {} });
    if (init.initial_target) {
      setScanMode(init.initial_is_single ? "single" : "all");
      document.getElementById("target-path").value = init.initial_target;
    } else {
      setScanMode("all");
    }
    onFilterPillsChanged();
  });
</script>
</body>
</html>
"""


class AnalyzerGUIAPI:
    def __init__(self, initial_target: str = ""):
        self._window = None
        self._lang = load_saved_gui_lang()
        self._initial_target = os.path.abspath(initial_target) if initial_target and os.path.isdir(initial_target) else ""

    def _js(self, code: str):
        if self._window:
            try:
                self._window.evaluate_js(code)
            except Exception:
                pass

    def _open_folder_native(self, path: str):
        if not path or not os.path.isdir(path):
            return
        if sys.platform == "win32":
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])

    def list_backup_books(self) -> list[dict]:
        if not os.path.isdir(DEFAULT_BACKUP_DIR):
            return []
        dirs = analyzer.discover_book_dirs(DEFAULT_BACKUP_DIR)
        out = []
        for d in dirs:
            created = modified = 0.0
            try:
                st = os.stat(d)
                created = st.st_ctime  # Windows: data utworzenia folderu
                modified = st.st_mtime
                # data modyfikacji = najnowszy plik w folderze (folder nie zawsze zmienia mtime przy zmianie pliku)
                with os.scandir(d) as it:
                    for e in it:
                        if e.is_file():
                            modified = max(modified, e.stat().st_mtime)
            except Exception:
                pass
            out.append({"name": os.path.basename(d), "path": d, "created": created, "modified": modified})
        return out

    def get_init_state(self) -> dict:
        books = self.list_backup_books()
        initial_is_single = analyzer.is_book_backup_dir(self._initial_target) if self._initial_target else False
        return {
            "default_backup_dir": DEFAULT_BACKUP_DIR if os.path.isdir(DEFAULT_BACKUP_DIR) else SCRIPT_DIR,
            "books": books,
            "initial_target": self._initial_target,
            "initial_is_single": initial_is_single,
            "gui_lang": self._lang,
            "gui_languages": dict(sorted(GUI_LANGUAGES.items())),
            "i18n": get_i18n_bundle(self._lang),
        }

    def set_gui_language(self, new_lang: str) -> dict:
        if new_lang in GUI_LANGUAGES:
            self._lang = new_lang
            save_gui_lang(new_lang)
        return {"gui_lang": self._lang, "i18n": get_i18n_bundle(self._lang)}

    def browse_target_folder(self, mode: str = "all") -> dict:
        dlg_type = getattr(webview, "FOLDER_DIALOG", None) or webview.FileDialog.FOLDER
        start_dir = DEFAULT_BACKUP_DIR if os.path.isdir(DEFAULT_BACKUP_DIR) else SCRIPT_DIR
        try:
            result = self._window.create_file_dialog(dlg_type, directory=start_dir)
        except TypeError:
            result = self._window.create_file_dialog(dlg_type)
        if result and len(result) > 0 and os.path.isdir(result[0]):
            picked = os.path.abspath(result[0])
            return {"path": picked, "is_single_book": analyzer.is_book_backup_dir(picked)}
        return {}

    def start_analysis(self, target_path: str, selected: list | None = None):
        target = os.path.abspath((target_path or "").strip())
        only_dirs = None
        if selected:
            only_dirs = [os.path.abspath(str(p)) for p in selected if p and os.path.isdir(str(p))]
            if not only_dirs:
                self._js(f"onAnalysisFinished({json.dumps({'error': 'Nie znaleziono zaznaczonych folderów / Selected folders not found.'})})")
                return {"ok": False}
        if not target or not os.path.isdir(target):
            self._js(f"onAnalysisFinished({json.dumps({'error': f'Nie znaleziono katalogu / Folder not found: {target}'})})")
            return {"ok": False}

        self._cancel_event = threading.Event()
        cancel_event = self._cancel_event

        def _worker():
            try:
                def _prog_cb(pct: int, msg: str):
                    if not cancel_event.is_set():
                        self._js(f"setProgress({int(pct)}, {json.dumps(msg)})")

                res = analyzer.analyze_target(target, reset_bad=False, progress_cb=_prog_cb, cancel_event=cancel_event,
                                              only_dirs=only_dirs)
                # v1.7.9b: zapis analizy w folderze każdej książki (wczytanie bez skanowania / porównanie przed-po)
                for _b in res.get("books") or []:
                    try:
                        analyzer.save_analysis_snapshot(_b, APP_VERSION)
                    except Exception:
                        pass
                self._js(f"onAnalysisFinished({json.dumps(res, ensure_ascii=False)})")
            except analyzer.AnalysisCancelled:
                self._js(f"onAnalysisFinished({json.dumps({'cancelled': True})})")
            except Exception as e:
                self._js(f"onAnalysisFinished({json.dumps({'error': str(e)})})")

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    def stop_analysis(self):
        """v1.7.9: przerywa trwającą analizę (sprawdzane przed każdą paczką i każdą książką)."""
        ev = getattr(self, "_cancel_event", None)
        if ev is not None:
            ev.set()
        return {"ok": True}

    # ---- v1.7.9b: zapisane analizy ----
    def _book_dirs_for(self, dirs) -> list:
        if dirs:
            return [os.path.abspath(str(d)) for d in dirs if d and os.path.isdir(str(d))]
        return analyzer.discover_book_dirs(DEFAULT_BACKUP_DIR)

    def list_saved_analyses(self, dirs=None):
        try:
            bd = self._book_dirs_for(dirs)
            # gdy podano jedną książkę — pokaż też jej inne wersje (RE_, kopie) z backup/
            return analyzer.list_analysis_snapshots(bd)
        except Exception:
            return []

    def load_saved_analyses(self, dirs=None, root_dir: str = ""):
        try:
            target_root = DEFAULT_BACKUP_DIR
            if not dirs and root_dir and os.path.isdir(root_dir):
                target_root = os.path.abspath(root_dir)
                book_dirs = analyzer.discover_book_dirs(target_root)
            else:
                book_dirs = self._book_dirs_for(dirs)
                if dirs and len(dirs) == 1 and os.path.isdir(str(dirs[0])):
                    target_root = os.path.abspath(str(dirs[0]))
            books, missing = [], 0
            for bd in book_dirs:
                snaps = analyzer.list_analysis_snapshots([bd])
                if not snaps:
                    missing += 1
                    continue
                d = analyzer.load_analysis_snapshot(snaps[0]["path"])
                res = d["result"]
                res["path"] = bd
                books.append(res)
            note = f"📥 Wczytano zapisane analizy (bez ponownego skanowania). Książek bez zapisu: {missing}."
            out = analyzer.summarize_books(books, target_root, note)
            out["missing_snapshots"] = missing
            return out
        except Exception as e:
            return {"error": str(e)}

    def load_whole_backup_report(self, cur_path: str = ""):
        # Wczytuje najnowsze zapisane analizy ze wszystkich ksiazek w katalogu backup/ (caly backup)
        root = DEFAULT_BACKUP_DIR
        cand = os.path.abspath((cur_path or "").strip()) if cur_path else ""
        if cand and os.path.isdir(cand) and not analyzer.is_book_backup_dir(cand):
            if analyzer.discover_book_dirs(cand):
                root = cand
        return self.load_saved_analyses(dirs=None, root_dir=root)

    def open_text_report_dialog(self) -> dict:
        # Otwiera zapisany plik raportu (.txt) z folderu Raports/ do odczytu w zakladce Raport tekstowy
        dlg_type = getattr(webview, "OPEN_DIALOG", None) or webview.FileDialog.OPEN
        start_dir = REPORTS_DIR if os.path.isdir(REPORTS_DIR) else (DEFAULT_BACKUP_DIR if os.path.isdir(DEFAULT_BACKUP_DIR) else SCRIPT_DIR)
        ftypes = ("Pliki tekstowe (*.txt)", "Wszystkie pliki (*.*)") if self._lang == "pl" else ("Text files (*.txt)", "All files (*.*)")
        try:
            result = self._window.create_file_dialog(dlg_type, directory=start_dir, allow_multiple=False, file_types=ftypes)
        except (TypeError, ValueError):
            result = self._window.create_file_dialog(dlg_type, directory=start_dir)
        if not result:
            return {"cancelled": True}
        fpath = os.path.abspath(result[0] if isinstance(result, (list, tuple)) else str(result))
        if not os.path.isfile(fpath):
            return {"error": f"Nie znaleziono pliku: {fpath}"}
        txt = ""
        for enc in ("utf-8-sig", "utf-8", "cp1250", "latin-1"):
            try:
                with open(fpath, "r", encoding=enc) as fh:
                    txt = fh.read()
                break
            except Exception:
                continue
        return {"ok": True, "path": fpath, "name": os.path.basename(fpath), "text": txt}

    def pick_snapshot_file(self):
        dlg_type = getattr(webview, "OPEN_DIALOG", None) or webview.FileDialog.OPEN
        try:
            result = self._window.create_file_dialog(
                dlg_type, directory=DEFAULT_BACKUP_DIR if os.path.isdir(DEFAULT_BACKUP_DIR) else SCRIPT_DIR,
                file_types=("JSON (*.json)",),
            )
        except (TypeError, ValueError):
            result = self._window.create_file_dialog(dlg_type)
        if not result:
            return {}
        path = os.path.abspath(result[0] if isinstance(result, (list, tuple)) else result)
        try:
            d = analyzer.load_analysis_snapshot(path)
            return {"path": path, "book": os.path.basename(d.get("book_dir") or ""), "saved_at": d.get("saved_at", "")}
        except Exception as e:
            return {"error": str(e)}

    def start_compare(self, dir_a: str, dir_b: str):
        pa = os.path.abspath((dir_a or "").strip())
        pb = os.path.abspath((dir_b or "").strip())

        def _ok(p):
            return os.path.isdir(p) or (os.path.isfile(p) and p.lower().endswith(".json"))

        if not _ok(pa) or not _ok(pb):
            self._js(f"onCompareFinished({json.dumps({'error': 'Nie znaleziono wskazanych folderów A/B.'})})")
            return {"ok": False}

        def _worker():
            try:
                res = analyzer.compare_book_dirs(pa, pb)
                self._js(f"onCompareFinished({json.dumps(res, ensure_ascii=False)})")
            except Exception as e:
                self._js(f"onCompareFinished({json.dumps({'error': str(e)})})")

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    def reset_books(self, items: list[dict], restore_to_out: bool = False) -> dict:
        if not items:
            return {"ok": False, "error": "No books selected."}
        if self._bg_busy:
            # v1.7.9: reset w trakcie kopiowania/synchronizacji psuł kopię (pliki znikały w połowie copytree)
            return {"ok": False, "error": get_i18n_bundle(self._lang).get("busy_reset", "Busy")}
        self._bg_busy = True
        try:
            return self._reset_books_impl(items, restore_to_out)
        finally:
            self._bg_busy = False

    def _reset_books_impl(self, items: list[dict], restore_to_out: bool = False) -> dict:
        out_dir = DEFAULT_PDF_OUT_DIR if restore_to_out else ""
        lines: list[str] = []
        for it in items:
            bpath = (it.get("path") or "").strip()
            chunks = it.get("chunks") or []
            if not bpath or not os.path.isdir(bpath) or not chunks:
                continue
            r = analyzer.reset_chunks_in_book_dir(bpath, chunks, restore_to_out_dir=out_dir)
            bname = os.path.basename(os.path.normpath(bpath))
            icon = "✅" if r.get("ok") else "⚠️"
            lines.append(f"{icon} {bname}: {r.get('message', '')}")
        if not lines:
            return {"ok": False, "error": "No chunks were reset."}
        return {"ok": True, "summary": "\n".join(lines)}

    def restore_book_to_out(self, book_dir: str) -> dict:
        return analyzer.restore_backup_to_pdf_out(book_dir, DEFAULT_PDF_OUT_DIR)

    # ── v1.7.8: kopie backupu i synchronizacja z chmurą ─────────────────────
    _bg_busy = False

    @staticmethod
    def _fmt_size(n: int) -> str:
        for unit in ("B", "KB", "MB", "GB"):
            if n < 1024 or unit == "GB":
                return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
            n /= 1024.0
        return f"{n:.1f} GB"

    @staticmethod
    def _load_az_settings() -> dict:
        try:
            with open(ANALYZER_SETTINGS_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}

    @staticmethod
    def _save_az_settings(d: dict) -> None:
        try:
            tmp = ANALYZER_SETTINGS_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=2, ensure_ascii=False)
            os.replace(tmp, ANALYZER_SETTINGS_FILE)
        except Exception:
            pass

    def copy_book_backup(self, book_dir: str) -> dict:
        """Kopia folderu książki obok oryginału: '<nazwa> — kopia 1', '— kopia 2'… (oryginał bez zmian)."""
        src = os.path.abspath((book_dir or "").strip())
        if not src or not os.path.isdir(src):
            return {"ok": False, "error": "Folder not found."}
        if self._bg_busy:
            return {"ok": False, "error": get_i18n_bundle(self._lang).get("sync_busy", "Busy")}
        parent = os.path.dirname(src)
        base = re.sub(r"\s+—\s+kopia(?:\s+\d+)?$", "", os.path.basename(src), flags=re.IGNORECASE)
        n = 1
        while os.path.exists(os.path.join(parent, f"{base} — kopia {n}")):
            n += 1
        dest = os.path.join(parent, f"{base} — kopia {n}")
        self._bg_busy = True

        def run():
            try:
                partial: list = []
                try:
                    shutil.copytree(src, dest)
                except shutil.Error as e_part:
                    # v1.7.9: część plików zniknęła/zmieniła się w trakcie kopiowania → kopia NIEPEŁNA, czytelny komunikat
                    partial = list(e_part.args[0]) if e_part.args and isinstance(e_part.args[0], list) else [str(e_part)]
                if partial:
                    bad_dest = dest + " (NIEPEŁNA)"
                    k = 2
                    while os.path.exists(bad_dest):
                        bad_dest = f"{dest} (NIEPEŁNA {k})"
                        k += 1
                    try:
                        os.rename(dest, bad_dest)
                    except OSError:
                        bad_dest = dest
                    names = []
                    for it in partial[:8]:
                        src_f = it[0] if isinstance(it, (list, tuple)) and it else str(it)
                        names.append("• " + os.path.basename(str(src_f)))
                    if len(partial) > 8:
                        names.append(f"• … (+{len(partial) - 8})")
                    self._js(f"onCopyFinished({json.dumps({'ok': False, 'partial': True, 'count': len(partial), 'files': chr(10).join(names), 'dest': os.path.basename(bad_dest)}, ensure_ascii=False)})")
                    return
                files, size = 0, 0
                for root, _dirs, fns in os.walk(dest):
                    for fn in fns:
                        files += 1
                        try:
                            size += os.path.getsize(os.path.join(root, fn))
                        except OSError:
                            pass
                res = {"ok": True, "dest": os.path.basename(dest), "files": files, "size": self._fmt_size(size)}
            except Exception as e:
                res = {"ok": False, "error": str(e)}
            finally:
                self._bg_busy = False
            self._js(f"onCopyFinished({json.dumps(res, ensure_ascii=False)})")

        threading.Thread(target=run, daemon=True).start()
        return {"started": True, "dest": os.path.basename(dest)}

    # v1.7.9zj: zapamiętane sortowanie listy książek (domyślnie: utworzone — najnowsze)
    _BOOK_SORTS = ("name_asc", "name_desc", "created_desc", "created_asc", "modified_desc", "modified_asc")

    def get_book_sort(self) -> str:
        v = str(self._load_az_settings().get("book_sort") or "")
        return v if v in self._BOOK_SORTS else "created_desc"

    def save_book_sort(self, value: str) -> bool:
        v = str(value or "")
        if v not in self._BOOK_SORTS:
            return False
        st = self._load_az_settings()
        st["book_sort"] = v
        self._save_az_settings(st)
        return True

    def get_sync_settings(self) -> dict:
        st = self._load_az_settings()
        return {
            "dir": st.get("cloud_sync_dir", ""),
            "suggest": SYNC_DEST_SUGGEST,
            "include_reports": bool(st.get("cloud_sync_reports", True)),
            "last_sync": st.get("cloud_last_sync", ""),
        }

    def pick_sync_folder(self) -> dict:
        dlg_type = getattr(webview, "FOLDER_DIALOG", None) or webview.FileDialog.FOLDER
        cur = self._load_az_settings().get("cloud_sync_dir", "")
        start_dir = cur if cur and os.path.isdir(cur) else SCRIPT_DIR
        try:
            result = self._window.create_file_dialog(dlg_type, directory=start_dir)
        except TypeError:
            result = self._window.create_file_dialog(dlg_type)
        if result and len(result) > 0:
            return {"path": os.path.abspath(result[0])}
        return {}

    # ── v1.7.8: synchronizacja z chmurą — wyślij / pobierz / w obie strony (po całych książkach) ──
    _SYNC_SKIP_EXT = (".tmp", ".part")
    _SYNC_SKIP_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}

    @classmethod
    def _scan_tree(cls, root: str) -> dict:
        """{ścieżka względna: (rozmiar, mtime)} dla wszystkich plików pod root (bez plików tymczasowych)."""
        out: dict = {}
        if not root or not os.path.isdir(root):
            return out
        for r, _dirs, fns in os.walk(root):
            for fn in fns:
                if fn.endswith(cls._SYNC_SKIP_EXT) or fn.lower() in cls._SYNC_SKIP_NAMES:
                    continue
                fp = os.path.join(r, fn)
                try:
                    st = os.stat(fp)
                except OSError:
                    continue
                out[os.path.relpath(fp, root)] = (st.st_size, st.st_mtime)
        return out

    @staticmethod
    def _newer(a: tuple, b: tuple) -> bool:
        """Czy plik a jest nowszy/inny niż b (b może nie istnieć)."""
        if b is None:
            return True
        return a[1] > b[1] + 2 or (abs(a[1] - b[1]) <= 2 and a[0] != b[0] and a[1] >= b[1])

    @staticmethod
    def _conflict_copy_name(parent: str, base: str) -> str:
        base = re.sub(r"\s+—\s+kopia(?:\s+\d+)?$", "", base, flags=re.IGNORECASE)
        n = 1
        while os.path.exists(os.path.join(parent, f"{base} — kopia {n}")):
            n += 1
        return os.path.join(parent, f"{base} — kopia {n}")

    def start_cloud_sync(self, dest_dir: str, include_reports: bool = True, mode: str = "both") -> dict:
        """
        mode: 'up' (wyślij do chmury), 'down' (pobierz z chmury), 'both' (w obie strony).
        Jednostką jest KSIĄŻKA (folder w backup/), żeby nie mieszać progress.json z jednego komputera z paczkami z drugiego.
        Nic nie jest kasowane. KONFLIKT (książka zmieniona i lokalnie, i w chmurze): lokalna wersja zostaje zachowana
        jako '<nazwa> — kopia N', a z chmury pobierana jest cała książka. W trybie 'up' konfliktowa książka jest pomijana.
        """
        mode = mode if mode in ("up", "down", "both") else "both"
        dest = os.path.abspath((dest_dir or "").strip())
        src_root = os.path.abspath(DEFAULT_BACKUP_DIR)
        if not (dest_dir or "").strip():
            return {"ok": False, "error": "No destination."}
        d_low, s_low = os.path.normcase(dest), os.path.normcase(src_root)
        if d_low == s_low or d_low.startswith(s_low + os.sep) or s_low.startswith(d_low + os.sep):
            return {"ok": False, "error": "Destination cannot be inside backup/ (or contain it)."}
        drive = os.path.splitdrive(dest)[0]
        if drive and not os.path.exists(drive + os.sep):
            return {"ok": False, "error": f"Drive {drive} is not available (cloud app not running?)."}
        if mode == "down" and not os.path.isdir(dest):
            return {"ok": False, "error": f"Cloud folder not found: {dest}"}
        if self._bg_busy:
            return {"ok": False, "error": get_i18n_bundle(self._lang).get("sync_busy", "Busy")}
        os.makedirs(src_root, exist_ok=True)

        st = self._load_az_settings()
        st["cloud_sync_dir"] = dest
        st["cloud_sync_reports"] = bool(include_reports)
        self._save_az_settings(st)
        self._bg_busy = True

        def run():
            try:
                res = _run_sync()
            except Exception as e:
                res = {"ok": False, "error": str(e)}
            self._bg_busy = False
            self._js(f"onSyncFinished({json.dumps(res, ensure_ascii=False)})")

        def _emit(pct: int, msg: str):
            self._js(f"onSyncProgress({int(pct)}, {json.dumps(msg[-80:], ensure_ascii=False)})")

        def _run_sync() -> dict:
            import time
            t0 = time.time()
            os.makedirs(dest, exist_ok=True)
            jobs: list[tuple[str, str, str, str]] = []  # (src, dst, rel_label, 'up'|'down')
            conflicts: list[str] = []
            skipped_conflicts: list[str] = []
            renamed_local: list[tuple[str, str]] = []

            _emit(0, "…scan")
            local_items = {n for n in os.listdir(src_root)}
            cloud_items = {n for n in os.listdir(dest)} if os.path.isdir(dest) else set()

            def _plan_files(l_map: dict, c_map: dict, l_root: str, c_root: str, label: str, allow_up: bool, allow_down: bool):
                for rel, meta in l_map.items():
                    if allow_up and self._newer(meta, c_map.get(rel)):
                        jobs.append((os.path.join(l_root, rel), os.path.join(c_root, rel), os.path.join(label, rel), "up"))
                for rel, meta in c_map.items():
                    if allow_down and self._newer(meta, l_map.get(rel)):
                        jobs.append((os.path.join(c_root, rel), os.path.join(l_root, rel), os.path.join(label, rel), "down"))

            all_names = sorted(local_items | cloud_items)
            for i_n, name in enumerate(all_names, 1):
                if name.lower() in self._SYNC_SKIP_NAMES or name.endswith(self._SYNC_SKIP_EXT):
                    continue
                lp, cp = os.path.join(src_root, name), os.path.join(dest, name)
                l_is_dir, c_is_dir = os.path.isdir(lp), os.path.isdir(cp)
                _emit(int(i_n * 15 / max(1, len(all_names))), f"…{name}")
                if not l_is_dir and not c_is_dir:
                    # pojedynczy plik w katalogu głównym backup/ — wygrywa nowszy
                    l_map = {name: (os.path.getsize(lp), os.path.getmtime(lp))} if os.path.isfile(lp) else {}
                    c_map = {name: (os.path.getsize(cp), os.path.getmtime(cp))} if os.path.isfile(cp) else {}
                    _plan_files(l_map, c_map, src_root, dest, "", mode in ("up", "both"), mode in ("down", "both"))
                    continue
                l_map = self._scan_tree(lp) if l_is_dir else {}
                c_map = self._scan_tree(cp) if c_is_dir else {}
                local_changes = any(self._newer(m, c_map.get(r)) for r, m in l_map.items())
                cloud_changes = any(self._newer(m, l_map.get(r)) for r, m in c_map.items())
                if not local_changes and not cloud_changes:
                    continue
                if l_is_dir and c_is_dir and local_changes and cloud_changes:
                    if mode == "up":
                        skipped_conflicts.append(name)
                        continue
                    # KONFLIKT: lokalna wersja zachowana jako kopia, z chmury pobieramy całą książkę
                    keep = self._conflict_copy_name(src_root, name)
                    os.rename(lp, keep)
                    renamed_local.append((name, os.path.basename(keep)))
                    conflicts.append(f"{name} → {os.path.basename(keep)}")
                    _plan_files({}, c_map, lp, cp, name, False, True)
                    if mode == "both":  # kopia konfliktu od razu trafia też do chmury (drugi komputer ją zobaczy)
                        k_name = os.path.basename(keep)
                        _plan_files(l_map, {}, keep, os.path.join(dest, k_name), k_name, True, False)
                    continue
                _plan_files(l_map, c_map, lp, cp, name, mode in ("up", "both"), mode in ("down", "both"))

            if include_reports:
                rep_cloud = os.path.join(os.path.dirname(dest), "Raports")
                r_l, r_c = self._scan_tree(REPORTS_DIR), self._scan_tree(rep_cloud)
                _plan_files(r_l, r_c, REPORTS_DIR, rep_cloud, "Raports", mode in ("up", "both"), mode in ("down", "both"))

            total = len(jobs) or 1
            up = down = 0
            bytes_up = bytes_down = 0
            errors: list[str] = []
            last_emit = 0.0
            for i, (sp, dp, label, direction) in enumerate(jobs, 1):
                try:
                    size = os.path.getsize(sp)
                    os.makedirs(os.path.dirname(dp), exist_ok=True)
                    tmp = dp + ".part"
                    shutil.copy2(sp, tmp)
                    os.replace(tmp, dp)
                    if direction == "up":
                        up += 1
                        bytes_up += size
                    else:
                        down += 1
                        bytes_down += size
                except Exception as e:
                    errors.append(f"{label}: {e}")
                now = time.time()
                if now - last_emit > 0.5 or i == total:
                    last_emit = now
                    _emit(15 + int(i * 85 / total), ("⬆️ " if direction == "up" else "⬇️ ") + label)

            st2 = self._load_az_settings()
            st2["cloud_last_sync"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            self._save_az_settings(st2)
            return {
                "ok": True, "mode": mode,
                "up": up, "down": down,
                "size_up": self._fmt_size(bytes_up), "size_down": self._fmt_size(bytes_down),
                "conflicts": conflicts, "skipped_conflicts": skipped_conflicts,
                "errors": len(errors), "error_list": errors[:10],
                "secs": int(time.time() - t0),
            }

        threading.Thread(target=run, daemon=True).start()
        return {"started": True}

    def _sanitize_report_prefix(self, name: str) -> str:
        s = (name or "").strip()
        s = re.sub(r'[\\/*?:"<>|]+', "_", s)
        s = re.sub(r"\s+", "_", s)
        s = re.sub(r"_+", "_", s).strip("._ ")
        return s[:90]

    def save_report_dialog(self, report_text: str, name_prefix: str = "") -> dict:
        dlg_type = getattr(webview, "SAVE_DIALOG", None) or webview.FileDialog.SAVE
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        safe_prefix = self._sanitize_report_prefix(name_prefix)
        if safe_prefix:
            default_name = f"{safe_prefix}_raport_{ts}.txt"
        else:
            default_name = f"raport_diagnozy_{ts}.txt"
        bundle = get_i18n_bundle(self._lang)
        ft_label = bundle.get("file_filter_txt", "Text files (*.txt)")
        if not re.fullmatch(r"[A-Za-z0-9 ]+\(\*\.txt\)", ft_label or ""):
            ft_label = "Text files (*.txt)"
        try:
            os.makedirs(REPORTS_DIR, exist_ok=True)
        except OSError:
            pass
        try:
            result = self._window.create_file_dialog(
                dlg_type,
                directory=REPORTS_DIR if os.path.isdir(REPORTS_DIR) else SCRIPT_DIR,
                save_filename=default_name,
                file_types=(ft_label,),
            )
        except (TypeError, ValueError):
            result = self._window.create_file_dialog(
                dlg_type,
                directory=REPORTS_DIR if os.path.isdir(REPORTS_DIR) else SCRIPT_DIR,
                save_filename=default_name,
            )

        save_path = ""
        if isinstance(result, (list, tuple)) and result:
            save_path = result[0]
        elif isinstance(result, str):
            save_path = result

        if not save_path:
            return {"cancelled": True}
        if not save_path.lower().endswith(".txt"):
            save_path += ".txt"
        try:
            with open(save_path, "w", encoding="utf-8") as f:
                f.write(report_text or "")
            return {"ok": True, "path": os.path.abspath(save_path)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def copy_to_clipboard(self, text: str) -> dict:
        try:
            if sys.platform == "win32":
                p = subprocess.Popen(
                    ["clip"],
                    stdin=subprocess.PIPE,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                p.communicate(input=(text or "").encode("utf-16le"))
                return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}
        return {"ok": False}

    def get_manual_info(self):
        """v1.7.7: instrukcja obsługi (scenariusze) z guide/guide_<język>.txt."""
        guide_dir = os.path.join(SCRIPT_DIR, "guide")
        for fname in (f"guide_{self._lang}.txt", "guide_en.txt"):
            fpath = os.path.join(guide_dir, fname)
            if os.path.isfile(fpath):
                try:
                    with open(fpath, "r", encoding="utf-8") as f:
                        txt = f.read().strip()
                    if txt:
                        return txt
                except Exception:
                    pass
        return ""

    def open_folder(self, which: str):
        if which == "backup":
            os.makedirs(DEFAULT_BACKUP_DIR, exist_ok=True)
            self._open_folder_native(DEFAULT_BACKUP_DIR)
        elif which == "pdf_out":
            os.makedirs(DEFAULT_PDF_OUT_DIR, exist_ok=True)
            self._open_folder_native(DEFAULT_PDF_OUT_DIR)
        elif which == "raports":
            os.makedirs(REPORTS_DIR, exist_ok=True)
            self._open_folder_native(REPORTS_DIR)

    def open_path(self, path: str):
        if path and os.path.isdir(path):
            self._open_folder_native(path)

    # ---- v1.7.9: 🐞 raport błędu / 🔄 aktualizacje (wspólny moduł acx_online) ----
    def list_report_logs(self):
        return acx_online.list_recent_logs() if acx_online else []

    def preview_report_log(self, name: str):
        return acx_online.read_log_tail(name, 12 * 1024) if acx_online else ""

    def send_bug_report(self, description: str, email: str, log_name: str, include_log: bool):
        if not acx_online:
            return {"ok": False, "code": "server"}
        rep = acx_online.build_report(description, email, log_name, bool(include_log),
                                      APP_VERSION, app="analyzer", gui_lang=self._lang)
        res = acx_online.send_report(rep)
        if not res.get("ok") and res.get("saved_path"):
            acx_online.open_mail_for_report(res["saved_path"], APP_VERSION)
        return res

    def open_bug_reports_dir(self):
        if acx_online:
            try:
                os.makedirs(acx_online.BUG_REPORTS_DIR, exist_ok=True)
                if sys.platform == "win32":
                    os.startfile(acx_online.BUG_REPORTS_DIR)
            except Exception:
                pass
        return True

    def check_updates(self, manual: bool = False):
        if not acx_online:
            return {"ok": False, "code": "network", "update": False, "current": APP_VERSION}
        if not manual:
            return {"skipped": True}  # automatyczne sprawdzanie robi główny program
        res = acx_online.check_for_update(APP_VERSION, self._lang)
        res["current"] = APP_VERSION
        return res

    def open_download_page(self, url: str = ""):
        u = str(url or "")
        if not u.startswith("https://"):
            u = acx_online.DOWNLOAD_PAGE_URL if acx_online else "https://www.aquariuscodex.com"
        try:
            webbrowser.open(u)
        except Exception:
            pass
        return True

    def open_url(self, key: str):
        webbrowser.open(KOFI_URL if key == "kofi" else TIKTOK_URL)

    def close_app(self):
        if self._window:
            self._window.destroy()

    def handle_dropped_paths(self, paths: list):
        for p in paths or []:
            if not p:
                continue
            cand = os.path.abspath(p)
            if os.path.isfile(cand):
                cand = os.path.dirname(cand)
            if os.path.isdir(cand):
                is_single = analyzer.is_book_backup_dir(cand)
                self._js(f"handleDroppedFolder({json.dumps(cand)}, {json.dumps(is_single)})")
                return


def bind_native_dnd(window, api: AnalyzerGUIAPI):
    try:
        from webview.dom import DOMEventHandler

        def on_drop(e):
            files = e.get("dataTransfer", {}).get("files", [])
            paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
            if paths:
                threading.Thread(target=api.handle_dropped_paths, args=(paths,), daemon=True).start()

        window.dom.document.events.drop += DOMEventHandler(on_drop, True, True)
    except Exception:
        pass


if __name__ == "__main__":
    arg_target = sys.argv[1] if len(sys.argv) >= 2 else ""
    api = AnalyzerGUIAPI(initial_target=arg_target)
    html_rendered = HTML_UI.replace("__LOGO_HTML__", get_logo_html()).replace("__APP_VERSION__", APP_VERSION)
    window = webview.create_window(
        f"{APP_NAME} v{APP_VERSION}",
        html=html_rendered,
        js_api=api,
        width=1120,
        height=780,
        min_size=(700, 520),
        background_color="#091a2e",
    )
    api._window = window
    window.events.loaded += lambda: bind_native_dnd(window, api)
    webview.start()
