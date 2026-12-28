"""JS<->Python API and launcher for Aquarius Codex PRO Backup Analyzer GUI."""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime
import webview
try:
    import acx_online  # v1.7.9: raport błędu + sprawdzanie aktualizacji
except Exception:  # pragma: no cover
    acx_online = None

from acx_core.paths import APP_DIR
from acx_core.version import APP_VERSION
from acx_gui.ui_loader import load_i18n_dict, load_ui_html
import analiza_backup as analyzer

logger = logging.getLogger(__name__)

SCRIPT_DIR = APP_DIR
APP_NAME = "Aquarius Codex Pro · Backup Analyzer"
SUPPORT_EMAIL = "dev.jogin87@gmail.com"
KOFI_URL = "https://ko-fi.com/jogin87"
TIKTOK_URL = "https://www.tiktok.com/@jogin87"
DEFAULT_BACKUP_DIR = os.path.join(SCRIPT_DIR, "backup")
DEFAULT_PDF_OUT_DIR = os.path.join(SCRIPT_DIR, "pdf_out")
REPORTS_DIR = os.path.join(SCRIPT_DIR, "Raports")
ANALYZER_SETTINGS_FILE = os.path.join(SCRIPT_DIR, "analyzer_settings.json")
SYNC_DEST_SUGGEST = os.path.join(os.path.expanduser("~"), "Aquarius Codex Pro", "backup")
CONFIG_FILE = os.path.join(SCRIPT_DIR, "gui_config.json")

GUI_LANGUAGES = {
    "en": "English (en)",
    "pl": "Polski (pl)",
    "zh": "中文 (zh)",
    "ru": "Русский (ru)",
}

I18N_DICT = load_i18n_dict("analyzer", ("pl", "en", "zh", "ru"))
HTML_UI = load_ui_html("analyzer")

def load_saved_gui_lang() -> str:
    if os.path.isfile(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            lang = str(cfg.get("gui_lang") or "").strip().lower()
            if lang in GUI_LANGUAGES:
                return lang
        except Exception:
            logger.debug("Failed to read saved GUI language", exc_info=True)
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
    except Exception as err:
        logger.warning("Nie udało się zapisać języka interfejsu w konfiguracji: %s", err)


def get_i18n_bundle(lang_code: str) -> dict:
    code = lang_code if lang_code in I18N_DICT else "pl"
    out = dict(I18N_DICT["en"])
    out.update(I18N_DICT[code])
    if acx_online:
        try:
            out.update(acx_online.load_lang_keys(code))
        except Exception:
            logger.debug("Failed to load online language keys", exc_info=True)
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



class AnalyzerGUIAPI:
    def __init__(self, initial_target: str = ""):
        self._window = None
        self._lang = load_saved_gui_lang()
        self._initial_target = os.path.abspath(initial_target) if initial_target and os.path.isdir(initial_target) else ""

    def _js(self, code: str):
        if self._window:
            try:
                self._window.evaluate_js(code)
            except Exception:  # intentionally silent: evaluate_js is called many times per second by UI refresh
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
                logger.debug("Failed to stat backup folder", exc_info=True)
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
                    except Exception as err:
                        logger.warning("Nie udało się zapisać migawki analizy książki: %s", err)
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
        except Exception as err:
            logger.warning("Nie udało się zapisać ustawień analizatora: %s", err)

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
                    logger.debug("Failed to read guide file", exc_info=True)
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

    def build_image_report(self, book_dir: str) -> dict:
        """🖼️ Illustration report (phase 2b): HTML in <book>/_ACX_analizy/, opened in the default browser."""
        try:
            from acx_analyzer.image_report import build_image_report

            res = build_image_report(book_dir)
        except Exception as err:
            logger.warning("Nie udało się utworzyć raportu ilustracji: %s", err)
            return {"ok": False, "error": str(err)}
        if res.get("ok"):
            try:
                if sys.platform == "win32":
                    os.startfile(res["path"])
                else:
                    webbrowser.open("file://" + os.path.abspath(res["path"]))
            except Exception:
                logger.debug("Failed to open the illustration report", exc_info=True)
        return res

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
                logger.debug("Failed to open bug reports folder", exc_info=True)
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
            logger.debug("Failed to open download page in browser", exc_info=True)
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
        logger.debug("Failed to bind native drag-and-drop", exc_info=True)



WINDOW_TITLE = f"AC PRO - Backup Analyzer v{APP_VERSION}"  # same name as the launcher .exe


def launch_analyzer_gui(initial_target: str = "") -> None:
    """Start the pywebview Backup Analyzer window."""
    api = AnalyzerGUIAPI(initial_target=initial_target)
    html_rendered = load_ui_html("analyzer", {"__LOGO_HTML__": get_logo_html(), "__APP_VERSION__": APP_VERSION})
    window = webview.create_window(
        WINDOW_TITLE,
        html=html_rendered,
        js_api=api,
        width=1120,
        height=780,
        min_size=(700, 520),
        background_color="#091a2e",
    )
    api._window = window
    window.events.loaded += lambda: bind_native_dnd(window, api)
    from acx_gui.win_icon import prepare_app_window

    # own taskbar entry + Aquarius icon with a magnifier (Backup Analyzer) instead of the Python icon
    webview.start(**prepare_app_window("analyzer", window, WINDOW_TITLE))
