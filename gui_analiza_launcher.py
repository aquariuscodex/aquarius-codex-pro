import base64
import io
import json
import os
import re
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime
import webview

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import analiza_backup as analyzer

APP_VERSION = "1.7.2"
APP_NAME = "Aquarius Codex Pro · Backup Analyzer"
SUPPORT_EMAIL = "dev.jogin87@gmail.com"
KOFI_URL = "https://ko-fi.com/jogin87"
TIKTOK_URL = "https://www.tiktok.com/@jogin87"
DEFAULT_BACKUP_DIR = os.path.join(SCRIPT_DIR, "backup")
DEFAULT_PDF_OUT_DIR = os.path.join(SCRIPT_DIR, "pdf_out")
REPORTS_DIR = os.path.join(SCRIPT_DIR, "Raports")  # v1.7.6: wszystkie raporty .txt trafiają tutaj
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
        "hdr_title": "AQUARIUS CODEX PRO · DIAGNOSTYKA BACKUPU",
        "hdr_sub": "Audyt 1:1 paczek HTML ↔ PDF · Wykrywanie uciętych stron, wycieków języków, dubli i artefaktów OCR",
        "mode_all": "📁 Cały katalog backup/",
        "mode_all_tip_t": "📁 Cały katalog backup/",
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
        "btn_reset_all": "RESETUJ USZKODZONE (--reset-bad)",
        "btn_reset_trunc": "✂️ RESETUJ URWANE",
        "reset_trunc_t": "✂️ Reset paczek z urwanym tekstem",
        "reset_trunc_b": "Paczki z urwanymi zdaniami (których składanie nie naprawiło) zostaną usunięte i odpięte w progress.json, aby tłumacz przetłumaczył je ponownie — {cnt} książek:\n\n{lines}\n\nDla każdej książki powstanie kopia progress.json.bak.{extra}",
        "btn_save_report": "ZAPISZ RAPORT (.TXT)",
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
        "hdr_title": "AQUARIUS CODEX PRO · BACKUP DIAGNOSTICS",
        "hdr_sub": "1:1 HTML ↔ PDF chunk audit · Detects truncated pages, language leaks, duplicates & OCR artifacts",
        "mode_all": "📁 Entire backup/ directory",
        "mode_all_tip_t": "📁 Entire backup/ directory",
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
        "btn_reset_all": "RESET BAD CHUNKS (--reset-bad)",
        "btn_reset_trunc": "✂️ RESET TRUNCATED",
        "reset_trunc_t": "✂️ Reset chunks with truncated text",
        "reset_trunc_b": "Chunks with truncated sentences (not fixed by assembly) will be removed and unpinned in progress.json for re-translation — {cnt} book(s):\n\n{lines}\n\nA progress.json.bak backup will be created for each book.{extra}",
        "btn_save_report": "SAVE REPORT (.TXT)",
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
        "hdr_title": "AQUARIUS CODEX PRO · 备份诊断工具",
        "hdr_sub": "HTML ↔ PDF 1:1 分块审计 · 自动检测截断页面、外语残留、重复段落与 OCR 伪影",
        "mode_all": "📁 整个 backup/ 目录",
        "mode_all_tip_t": "📁 整个 backup/ 目录",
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
        "btn_reset_all": "重置损坏分块 (--reset-bad)",
        "btn_reset_trunc": "✂️ 重置截断分块",
        "reset_trunc_t": "✂️ 重置文本截断的分块",
        "reset_trunc_b": "将删除 {cnt} 本书中句子被截断（组装时未修复）的分块，并在 progress.json 中取消完成标记以便重新翻译：\n\n{lines}\n\n每本书都会先创建 progress.json.bak 备份。{extra}",
        "btn_save_report": "保存报告 (.TXT)",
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
        "file_filter_txt": "文本文件 (*.txt)",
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
        "hdr_title": "AQUARIUS CODEX PRO · ДИАГНОСТИКА БЭКАПА",
        "hdr_sub": "Аудит пакетов HTML ↔ PDF 1:1 · Поиск обрывов текста, утечек языка, дублей и артефактов OCR",
        "mode_all": "📁 Вся папка backup/",
        "mode_all_tip_t": "📁 Вся папка backup/",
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
        "btn_reset_all": "СБРОСИТЬ БИТЫЕ (--reset-bad)",
        "btn_reset_trunc": "✂️ СБРОС ОБРЕЗАННЫХ",
        "reset_trunc_t": "✂️ Сброс пакетов с обрезанным текстом",
        "reset_trunc_b": "Пакеты с оборванными предложениями (не исправленными при сборке) будут удалены и откреплены в progress.json для повторного перевода — {cnt} книг:\n\n{lines}\n\nДля каждой книги будет создана копия progress.json.bak.{extra}",
        "btn_save_report": "СОХРАНИТЬ ОТЧЁТ (.TXT)",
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
        "file_filter_txt": "Текстовые файлы (*.txt)",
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

  .top-hud-grid {
    display: grid; grid-template-columns: 1.15fr 1fr; gap: 12px; align-items: stretch;
  }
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
  .mode-switch { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }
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
    display: grid; grid-template-columns: repeat(5, 1fr); gap: 6px;
    align-items: stretch;
  }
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
  .cmp-pick-row { display: grid; grid-template-columns: 74px 1fr auto; gap: 6px; align-items: center; font-size: 12px; }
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

  .actions { display: grid; grid-template-columns: 1.15fr 1.15fr 0.95fr 0.95fr 0.8fr; gap: 10px; }
  .actions .pill-btn { padding: 9px 10px; font-size: 12.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .pill-btn {
    border-radius: 999px; padding: 9px 16px; font-size: 13.5px; font-weight: 800;
    color: #ffffff; cursor: pointer; display: flex; align-items: center; justify-content: center; gap: 8px;
    transition: filter 0.15s ease;
  }
  .pill-btn:hover:not(:disabled) { filter: brightness(1.08); }
  .btn-start { background: linear-gradient(180deg, #1680c2 0%, #0c588c 100%); border: 2px solid #5ee2ff; }
  .btn-start:disabled { opacity: 0.55; cursor: not-allowed; }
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
        <hr>
        <div id="m-open-backup" onclick="pywebview.api.open_folder('backup')">📦 Otwórz folder backup/</div>
        <div id="m-open-out" onclick="pywebview.api.open_folder('pdf_out')">📁 Otwórz folder pdf_out/</div>
        <hr>
        <div id="m-exit" onclick="pywebview.api.close_app()">❌ Zamknij</div>
      </div>
    </div>
    <div class="menu-item" onclick="openInfoModal()"><span id="m-info">ℹ️ Jak działa diagnostyka</span></div>
    <div class="menu-item" onclick="openManualModal()"><span id="m-manual">📘 Instrukcja obsługi</span></div>
    <div class="menu-item">
      <span id="m-lang">Język 🌐</span>
      <div class="dropdown" id="lang-dropdown"></div>
    </div>
    <div class="menu-item">
      <span id="m-support">Wsparcie ❤️</span>
      <div class="dropdown">
        <div id="m-kofi" onclick="pywebview.api.open_url('kofi')">☕ Postaw kawę (Ko-fi)</div>
        <div id="m-tiktok" onclick="pywebview.api.open_url('tiktok')">🎵 TikTok (@jogin87)</div>
      </div>
    </div>
  </div>
  <div class="topbar-right" id="topbar-ver">Aquarius Codex Pro · Backup Analyzer v__APP_VERSION__</div>
</div>

<div class="container">
  <div class="header">
    <div>
      <div class="header-title" id="hdr-title">AQUARIUS CODEX PRO · DIAGNOSTYKA BACKUPU</div>
      <div class="header-sub" id="hdr-sub">Audyt 1:1 paczek HTML ↔ PDF · Wykrywanie uciętych stron, wycieków języków, dubli i artefaktów OCR</div>
    </div>
    __LOGO_HTML__
  </div>

  <div class="top-hud-grid">
    <div class="hud-card" id="target-drop-card">
      <div class="mode-switch">
        <button type="button" class="mode-btn active" id="mode-all" onclick="setScanMode('all')" data-tip-title="" data-tip-body="">
          📁 Cały katalog backup/
        </button>
        <button type="button" class="mode-btn" id="mode-single" onclick="setScanMode('single')" data-tip-title="" data-tip-body="">
          📖 Jedna wybrana książka
        </button>
      </div>

      <div class="path-row" id="row-single-select" style="display:none;">
        <select class="book-select" id="quick-book-select" onchange="onQuickBookPicked()"></select>
        <button type="button" class="hud-icon-btn" id="btn-refresh-books" onclick="refreshBookList()" data-tip-title="" data-tip-body="">🔄</button>
      </div>

      <div class="path-row">
        <input type="text" class="path-input" id="target-path" placeholder="">
        <button type="button" class="hud-icon-btn" id="btn-browse" onclick="browseFolder()" data-tip-title="" data-tip-body="">📂 Wybierz</button>
        <button type="button" class="hud-icon-btn" id="btn-open-target" onclick="openCurrentTarget()" data-tip-title="" data-tip-body="">📁</button>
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
  </div>

  <div class="actions">
    <button type="button" class="pill-btn btn-start" id="btn-scan" onclick="startScan()">▶ <span id="txt-scan">ROZPOCZNIJ ANALIZĘ</span></button>
    <button type="button" class="pill-btn btn-reset" id="btn-reset-all" onclick="askResetAll()" disabled>🔧 <span id="txt-reset-all">RESETUJ USZKODZONE (--reset-bad)</span></button>
    <button type="button" class="pill-btn btn-reset" id="btn-reset-trunc" onclick="askResetTruncated()" disabled><span id="txt-reset-trunc">✂️ RESETUJ URWANE</span></button>
    <button type="button" class="pill-btn btn-save" id="btn-save-report" onclick="saveReport()" disabled>💾 <span id="txt-save-report">ZAPISZ RAPORT (.TXT)</span></button>
    <button type="button" class="pill-btn btn-save" id="btn-open-reports" onclick="pywebview.api.open_folder('raports')"><span id="txt-open-reports">📂 OTWÓRZ RAPORTY</span></button>
  </div>

  <div class="progress-wrap">
    <div class="progress-track"><div class="progress-fill" id="progress-fill"></div></div>
    <div class="progress-label" id="progress-label">Gotowy</div>
  </div>

  <div class="results-grid">
    <div class="books-panel">
      <div class="panel-head">
        <span id="books-panel-title">📚 Wyniki wg książek</span>
        <span id="books-count-badge" style="color:#7dd3fc; font-size:11.5px; font-family:'Consolas',monospace;">0</span>
      </div>
      <div class="books-list" id="books-list"></div>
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
              <button type="button" class="btn-sm ok" id="btn-restore-book" onclick="restoreSelectedBook()">📦 Przywróć do pdf_out/</button>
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
              <button type="button" class="btn-sm" onclick="browseCompareDir('a')">📂</button>
            </div>
            <div class="cmp-pick-row">
              <span style="font-weight:700; color:#f5c754;" id="lbl-cmp-b">Wersja B:</span>
              <select class="book-select" id="cmp-sel-b"></select>
              <button type="button" class="btn-sm" onclick="browseCompareDir('b')">📂</button>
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
          <div class="report-pre" id="report-pre"></div>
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
    setTxt("m-open-backup", tr("m_open_backup"));
    setTxt("m-open-out", tr("m_open_out"));
    setTxt("m-exit", tr("m_exit"));
    setTxt("m-info", tr("m_info"));
    setTxt("m-manual", tr("m_manual"));
    setTxt("m-lang", tr("m_lang"));
    setTxt("m-support", tr("m_support"));
    setTxt("m-kofi", tr("m_kofi"));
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
    setTxt("txt-reset-all", tr("btn_reset_all"));
    setTxt("txt-reset-trunc", tr("btn_reset_trunc"));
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
    setTxt("btn-copy-report", tr("btn_copy_report"));
    setTxt("btn-book-folder", tr("btn_book_folder"));
    setTxt("btn-book-report", tr("btn_book_report"));
    setTip("btn-book-report", "btn_book_report_tip_t", "btn_book_report_tip_b");
    setTxt("btn-restore-book", tr("btn_book_restore"));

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
    document.getElementById("progress-label").textContent = text ? `${p}% — ${text}` : `${p}%`;
  }

  function setRunning(on) {
    STATE.running = !!on;
    document.getElementById("btn-scan").disabled = STATE.running;
    document.getElementById("txt-scan").textContent = STATE.running ? tr("btn_scanning") : tr("btn_scan");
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
  }

  function setScanMode(mode) {
    STATE.mode = mode === "single" ? "single" : "all";
    document.getElementById("mode-all").classList.toggle("active", STATE.mode === "all");
    document.getElementById("mode-single").classList.toggle("active", STATE.mode === "single");
    document.getElementById("row-single-select").style.display = STATE.mode === "single" ? "flex" : "none";

    if (STATE.mode === "all") {
      document.getElementById("target-path").value = STATE.defaultBackupDir;
    } else {
      const sel = document.getElementById("quick-book-select");
      if (sel && sel.value) {
        document.getElementById("target-path").value = sel.value;
      }
    }
  }

  function populateBookDropdown(books) {
    const prevVal = document.getElementById("quick-book-select")?.value || "";
    STATE.availableBooks = books || [];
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
    const books = await pywebview.api.list_backup_books();
    populateBookDropdown(books || []);
    if (STATE.mode === "single" && books && books.length) {
      document.getElementById("target-path").value = books[0].path;
    }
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
    setRunning(true);
    setProgress(2, tr("prog_scanning"));
    pywebview.api.start_analysis(targetPath);
  }

  function onAnalysisFinished(result) {
    setRunning(false);
    if (!result || result.error) {
      setProgress(0, tr("prog_error"));
      showInfo(tr("err_scan_t"), (result && result.error) || tr("err_scan_b"));
      return;
    }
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
      const res = await pywebview.api.reset_books([{ path: book.path, chunks: book.critical_chunks }], restoreOut);
      if (res && res.ok) {
        showInfo(tr("reset_done_t"), res.summary);
        startScan();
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
      const res = await pywebview.api.reset_books(targets, restoreOut);
      if (res && res.ok) {
        showInfo(tr("reset_done_t"), res.summary);
        startScan();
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
      const res = await pywebview.api.reset_books(targets, restoreOut);
      if (res && res.ok) {
        showInfo(tr("reset_done_t"), res.summary);
        startScan();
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
      `AQUARIUS CODEX PRO — RAPORT DIAGNOSTYKI BACKUPU (${STATE.lastResult.scanned_at || ""})`,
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
    if (!STATE.lastResult || !STATE.lastResult.report_text) return;
    const res = await pywebview.api.copy_to_clipboard(STATE.lastResult.report_text);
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
    document.getElementById("modal-foot").innerHTML =
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_close"))}</button>`;
    document.getElementById("modal-box").classList.add("open");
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
        return [{"name": os.path.basename(d), "path": d} for d in dirs]

    def get_init_state(self) -> dict:
        books = self.list_backup_books()
        initial_is_single = analyzer.is_book_backup_dir(self._initial_target) if self._initial_target else False
        return {
            "default_backup_dir": DEFAULT_BACKUP_DIR if os.path.isdir(DEFAULT_BACKUP_DIR) else SCRIPT_DIR,
            "books": books,
            "initial_target": self._initial_target,
            "initial_is_single": initial_is_single,
            "gui_lang": self._lang,
            "gui_languages": GUI_LANGUAGES,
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

    def start_analysis(self, target_path: str):
        target = os.path.abspath((target_path or "").strip())
        if not target or not os.path.isdir(target):
            self._js(f"onAnalysisFinished({json.dumps({'error': f'Nie znaleziono katalogu / Folder not found: {target}'})})")
            return {"ok": False}

        def _worker():
            try:
                def _prog_cb(pct: int, msg: str):
                    self._js(f"setProgress({int(pct)}, {json.dumps(msg)})")

                res = analyzer.analyze_target(target, reset_bad=False, progress_cb=_prog_cb)
                self._js(f"onAnalysisFinished({json.dumps(res, ensure_ascii=False)})")
            except Exception as e:
                self._js(f"onAnalysisFinished({json.dumps({'error': str(e)})})")

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True}

    def start_compare(self, dir_a: str, dir_b: str):
        pa = os.path.abspath((dir_a or "").strip())
        pb = os.path.abspath((dir_b or "").strip())
        if not os.path.isdir(pa) or not os.path.isdir(pb):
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
        except TypeError:
            result = self._window.create_file_dialog(dlg_type)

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
