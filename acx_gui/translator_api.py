"""JS<->Python HermesAPI and pywebview launcher for the main Aquarius Codex PRO Translator window."""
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
import urllib.error
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import webview
try:
    import acx_online  # v1.7.9: raport błędu + sprawdzanie aktualizacji
except Exception:  # pragma: no cover
    acx_online = None

from acx_gui.translator_config import (
    ACTIVATION_API_URL,
    ACTIVATION_FREE_KEY_URL,
    ACTIVATION_GRACE_DAYS,
    ACTIVATION_KEY_RE,
    ACTIVATION_REQUIRED,
    ACTIVATION_TIMEOUT_S,
    APP_NAME,
    APP_VERSION,
    CONFIG_FILE,
    DEFAULT_CONFIG,
    DEFAULT_PROMPT_TEMPLATE_TXT,
    DEFAULT_RULES_TXT,
    FALLBACK_I18N,
    GLOSSARY_DIR,
    GUI_LANGUAGES,
    KOFI_URL,
    LANG_DIR,
    LANGUAGES_DISPLAY,
    MODELS_CACHE_FILE,
    MODELS_JSON_URL,
    SCRIPT_DIR,
    SUPPORT_EMAIL,
    TIKTOK_URL,
    TRANSLATOR,
    VERIFIED_MODELS_FILE,
    _build_models_endpoint,
    _is_gt_endpoint,
    fetch_provider_models,
    fetch_remote_models,
    get_logo_html,
    kill_process_tree,
    load_config,
    load_license_text,
    load_models_cache,
    load_ui_strings,
    load_verified_models,
    normalize_activation_key,
    probe_endpoint,
    record_verified_model,
    save_config,
    test_engine_chat,
    verify_activation_key_online,
)
from acx_gui.local_models import LocalModelsMixin
from acx_gui.ui_loader import load_ui_html

logger = logging.getLogger(__name__)

HTML_UI = load_ui_html("translator")

class HermesAPI(LocalModelsMixin):
    def __init__(self):
        self._window = None
        self._process = None
        self._stopped_by_user = False
        self._cfg = load_config()
        self._lang = self._cfg.get("gui_lang", "en")
        if self._lang not in GUI_LANGUAGES:
            self._lang = "en"
        self._queue_lock = threading.Lock()
        self._queue_items = []
        self._next_q_id = 1
        self._is_running = False
        self._completed_books = 0
        self._pdf_queue = []
        self._custom_glossary_path = ""
        self._custom_cover_path = ""
        self._rebuild_backup_dir = ""

        if len(sys.argv) >= 2:
            init_paths = [os.path.abspath(arg) for arg in sys.argv[1:] if os.path.exists(arg)]
            if init_paths:
                self._add_paths_to_queue(init_paths, self._cfg.get("target_lang", "pl"), replace_when_idle=True)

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

    def _detect_lang_from_path(self, file_path: str, fallback_lang: str) -> tuple[str, bool]:
        """Podpowiada kod języka docelowego z końcówki nazwy folderu (np. 03_zh_ZH, 06_ar_AR, 08_zh_to_JA)."""
        fb = (fallback_lang or self._cfg.get("target_lang") or "pl").strip().lower()
        if fb not in LANGUAGES_DISPLAY:
            fb = "pl"
        try:
            parent_name = os.path.basename(os.path.dirname(os.path.abspath(file_path)))
            m = re.search(r"(?:^|[_\-\s])([A-Za-z]{2})$", parent_name)
            if m:
                cand = m.group(1).lower()
                if cand in LANGUAGES_DISPLAY:
                    return cand, True
        except Exception:
            logger.debug("Failed to detect language from parent folder name", exc_info=True)
        return fb, False

    def _expand_book_paths(self, paths: list) -> list[str]:
        out: list[str] = []
        for raw in (paths or []):
            if not raw:
                continue
            p = os.path.abspath(str(raw))
            if os.path.isfile(p) and p.lower().endswith((".pdf", ".epub")):
                out.append(p)
            elif os.path.isdir(p):
                for root_d, dirs, files in os.walk(p):
                    dirs.sort()
                    for fn in sorted(files):
                        if fn.lower().endswith((".pdf", ".epub")):
                            out.append(os.path.join(root_d, fn))
        return out

    def _sync_pdf_queue_locked(self):
        self._pdf_queue = [it["path"] for it in self._queue_items]

    def _has_multi_lang_queue_locked(self) -> bool:
        if not self._queue_items:
            return False
        langs = {it["lang"] for it in self._queue_items}
        return len(langs) > 1 or any(it.get("auto_lang") or it.get("custom_lang") for it in self._queue_items)

    def _add_paths_to_queue(
        self,
        paths: list,
        default_lang: str = "",
        replace_when_idle: bool = True,
        allow_same_file_diff_lang: bool = True,
    ) -> dict:
        books = self._expand_book_paths(paths)
        if not books:
            return {"added": [], "added_ids": [], "auto_detected": False, "live_added": False, "label": self._format_queue_label()}
        fb_lang = (default_lang or self._cfg.get("target_lang") or "pl").strip().lower()
        if fb_lang not in LANGUAGES_DISPLAY:
            fb_lang = "pl"

        added_items: list[dict] = []
        any_auto = False
        with self._queue_lock:
            is_live = self._is_running
            if not is_live and replace_when_idle:
                self._queue_items = []
            existing_pairs = {
                (os.path.normcase(it["path"]), it["lang"])
                for it in self._queue_items
                if it["status"] in ("pending", "running")
            }
            for p in books:
                lang, is_auto = self._detect_lang_from_path(p, fb_lang)
                if is_auto:
                    any_auto = True
                pair_key = (os.path.normcase(p), lang)
                if pair_key in existing_pairs:
                    # Jeśli użytkownik świadomie dodaje ten sam plik przez przycisk „Dodaj plik(i)” w oknie kolejki,
                    # dopuszczamy duplikat, żeby mógł od razu zmienić jego język w okienku.
                    if allow_same_file_diff_lang and not replace_when_idle:
                        pass
                    else:
                        continue
                existing_pairs.add(pair_key)
                item = {
                    "id": self._next_q_id,
                    "path": p,
                    "lang": lang,
                    "auto_lang": is_auto,
                    "custom_lang": False,
                    "status": "pending",
                }
                self._next_q_id += 1
                self._queue_items.append(item)
                added_items.append(dict(item))
            self._sync_pdf_queue_locked()
            total = len(self._queue_items)
            done = self._completed_books
            has_multi = self._has_multi_lang_queue_locked()
            label = self._format_queue_label()

        return {
            "added": added_items,
            "added_ids": [it["id"] for it in added_items],
            "auto_detected": any_auto,
            "live_added": is_live,
            "label": label,
            "total": total,
            "done": done,
            "has_multi": has_multi,
        }

    def get_queue_items(self):
        with self._queue_lock:
            items = [
                {
                    "id": it["id"],
                    "path": it["path"],
                    "name": os.path.basename(it["path"]),
                    "lang": it["lang"],
                    "auto_lang": bool(it.get("auto_lang")),
                    "custom_lang": bool(it.get("custom_lang")),
                    "status": it["status"],
                }
                for it in self._queue_items
            ]
            return {
                "items": items,
                "running": self._is_running,
                "done": self._completed_books,
                "total": len(items),
                "has_multi": self._has_multi_lang_queue_locked(),
                "label": self._format_queue_label(),
            }

    def set_queue_item_lang(self, item_id: int, lang: str):
        code = (lang or "pl").strip().lower()
        if code not in LANGUAGES_DISPLAY:
            return {"error": "invalid language"}
        with self._queue_lock:
            for it in self._queue_items:
                if it["id"] == int(item_id) and it["status"] == "pending":
                    it["lang"] = code
                    it["custom_lang"] = True
                    it["auto_lang"] = False
                    break
            return {
                "ok": True,
                "label": self._format_queue_label(),
                "has_multi": self._has_multi_lang_queue_locked(),
            }

    def set_all_pending_lang(self, lang: str):
        code = (lang or "pl").strip().lower()
        if code not in LANGUAGES_DISPLAY:
            return {"error": "invalid language"}
        with self._queue_lock:
            for it in self._queue_items:
                if it["status"] == "pending":
                    it["lang"] = code
                    it["custom_lang"] = False
                    it["auto_lang"] = False
            return {
                "ok": True,
                "label": self._format_queue_label(),
                "has_multi": self._has_multi_lang_queue_locked(),
            }

    def sync_default_lang_if_uniform(self, lang: str):
        code = (lang or "pl").strip().lower()
        if code not in LANGUAGES_DISPLAY:
            return {"ok": False}
        with self._queue_lock:
            if not self._is_running:
                for it in self._queue_items:
                    if it["status"] == "pending" and not it.get("custom_lang") and not it.get("auto_lang"):
                        it["lang"] = code
            return {
                "ok": True,
                "label": self._format_queue_label(),
                "has_multi": self._has_multi_lang_queue_locked(),
            }

    def remove_queue_item(self, item_id: int):
        with self._queue_lock:
            self._queue_items = [
                it for it in self._queue_items
                if not (it["id"] == int(item_id) and it["status"] == "pending")
            ]
            self._sync_pdf_queue_locked()
            return {
                "ok": True,
                "label": self._format_queue_label(),
                "has_multi": self._has_multi_lang_queue_locked(),
                "done": self._completed_books,
                "total": len(self._queue_items),
            }

    def clear_pending_queue(self):
        with self._queue_lock:
            self._queue_items = [it for it in self._queue_items if it["status"] != "pending"]
            self._sync_pdf_queue_locked()
            return {
                "ok": True,
                "label": self._format_queue_label(),
                "has_multi": self._has_multi_lang_queue_locked(),
                "done": self._completed_books,
                "total": len(self._queue_items),
            }

    def add_files_to_queue(self, default_lang: str = ""):
        dlg_type = getattr(webview, "OPEN_DIALOG", None) or webview.FileDialog.OPEN
        result = self._window.create_file_dialog(
            dlg_type, allow_multiple=True,
            file_types=("Books (*.pdf;*.epub)", "PDF Files (*.pdf)", "EPUB Files (*.epub)"),
        )
        if not result:
            return {"added_ids": []}
        res = self._add_paths_to_queue(list(result), default_lang=default_lang, replace_when_idle=False, allow_same_file_diff_lang=True)
        if res["live_added"] and res["added"]:
            total = res["total"]
            start_pos = total - len(res["added"]) + 1
            for offset, it in enumerate(res["added"]):
                msg = f"➕ Dodano do aktywnej kolejki (pozycja {start_pos + offset}/{total}): {os.path.basename(it['path'])} [{it['lang'].upper()}]\n"
                self._js(f"appendLog({json.dumps(msg)})")
        return res

    def _format_queue_label(self):
        items = self._queue_items
        if not items:
            return ""
        if len(items) == 1:
            it = items[0]
            base = os.path.basename(it["path"])
            return f"{base} [{it['lang'].upper()}]" if (it.get("auto_lang") or it.get("custom_lang")) else base
        langs = list(dict.fromkeys(it["lang"].upper() for it in items))
        l_tag = f" [{'/'.join(langs[:4])}{'…' if len(langs) > 4 else ''}]" if len(langs) > 1 or any(it.get("auto_lang") or it.get("custom_lang") for it in items) else ""
        return f"{len(items)}x 📚{l_tag} ({os.path.basename(items[0]['path'])} + {len(items) - 1})"

    def _get_glossary_path(self, target_lang: str) -> str:
        if not self._pdf_queue:
            return ""
        base_name = os.path.splitext(os.path.basename(self._pdf_queue[0]))[0]
        lang_upper = (target_lang or "pl").strip().upper()
        output_dir = os.path.join(SCRIPT_DIR, "pdf_out")
        os.makedirs(output_dir, exist_ok=True)
        return os.path.join(output_dir, f"{base_name}_{lang_upper}_glossary.txt")

    def get_init_state(self):
        return {
            "cfg": self._cfg,
            "verified_models": load_verified_models().get("providers", {}),
            "gui_lang": self._lang,
            "i18n": load_ui_strings(self._lang, force_reload=True),
            "gui_languages": dict(sorted(GUI_LANGUAGES.items())),
            "target_languages": LANGUAGES_DISPLAY,
            "initial_file": self._format_queue_label(),
            "activation": self._activation_state(),
            "remote_models": load_models_cache(),
        }

    def set_gui_language(self, new_lang: str):
        if new_lang in GUI_LANGUAGES:
            self._lang = new_lang
            self._cfg["gui_lang"] = new_lang
            save_config(self._cfg)
        return {"gui_lang": self._lang, "i18n": load_ui_strings(self._lang, force_reload=True)}

    # ---- v1.7.9: aktywacja licencji Non-Commercial ----
    def _grace_days_left(self) -> int:
        """v1.8.0: dni pozostałe na aktywację, liczone od pierwszego uruchomienia (first_run_at)."""
        first = str(self._cfg.get("first_run_at") or "").strip()
        now = datetime.now()
        try:
            first_dt = datetime.strptime(first, "%Y-%m-%d %H:%M") if first else None
        except ValueError:
            first_dt = None
        if first_dt is None:
            self._cfg["first_run_at"] = now.strftime("%Y-%m-%d %H:%M")
            try:
                save_config(self._cfg)
            except Exception as err:
                logger.warning("Nie udało się zapisać konfiguracji (data pierwszego uruchomienia): %s", err)
            return int(ACTIVATION_GRACE_DAYS)
        used_days = max(0, (now - first_dt).days)
        return max(0, int(ACTIVATION_GRACE_DAYS) - used_days)

    def _activation_state(self):
        act = self._cfg.get("activation")
        act = act if isinstance(act, dict) else {}
        activated = bool(act.get("activated")) and bool(act.get("key"))
        return {
            "activated": activated,
            "key": act.get("key", ""),
            "activated_at": act.get("activated_at", ""),
            "type": act.get("type", ""),
            "required": bool(ACTIVATION_REQUIRED),
            "grace_days": int(ACTIVATION_GRACE_DAYS),
            "grace_days_left": int(ACTIVATION_GRACE_DAYS) if activated else self._grace_days_left(),
        }

    def get_remote_models(self):
        return load_models_cache()

    def sync_free_models(self):
        return fetch_remote_models()

    def get_activation_state(self):
        return self._activation_state()

    # ---- v1.7.9: 🐞 raport błędu ----
    def list_report_logs(self):
        return acx_online.list_recent_logs() if acx_online else []

    def preview_report_log(self, name: str):
        if not acx_online:
            return ""
        txt = acx_online.read_log_tail(name, 12 * 1024)
        return txt

    def send_bug_report(self, description: str, email: str, log_name: str, include_log: bool):
        if not acx_online:
            return {"ok": False, "code": "server"}
        rep = acx_online.build_report(description, email, log_name, bool(include_log),
                                      APP_VERSION, app="translator", gui_lang=self._lang)
        res = acx_online.send_report(rep)
        if not res.get("ok") and res.get("saved_path"):
            acx_online.open_mail_for_report(res["saved_path"], APP_VERSION)
        return res

    def open_bug_reports_dir(self):
        if not acx_online:
            return False
        try:
            os.makedirs(acx_online.BUG_REPORTS_DIR, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(acx_online.BUG_REPORTS_DIR)
            else:
                webbrowser.open("file://" + acx_online.BUG_REPORTS_DIR)
        except Exception:
            logger.debug("Failed to open bug reports folder", exc_info=True)
        return True

    # ---- v1.7.9: 🔄 sprawdzanie aktualizacji ----
    def check_updates(self, manual: bool = False):
        if not acx_online:
            return {"ok": False, "code": "network", "update": False, "current": APP_VERSION}
        if not manual:
            last = str(self._cfg.get("update_check_at") or "")
            try:
                if last and (datetime.now() - datetime.strptime(last, "%Y-%m-%d %H:%M")).total_seconds() < 86400:
                    cached = self._cfg.get("update_check_last")
                    if isinstance(cached, dict) and cached.get("latest") and acx_online.is_newer(cached["latest"], APP_VERSION):
                        return dict(cached, update=True, current=APP_VERSION)
                    return {"skipped": True}
            except Exception:
                logger.debug("Failed to parse cached update check", exc_info=True)
        res = acx_online.check_for_update(APP_VERSION, self._lang)
        res["current"] = APP_VERSION
        if res.get("ok"):
            self._cfg["update_check_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            self._cfg["update_check_last"] = {k: res.get(k, "") for k in ("latest", "date", "url", "notes")}
            save_config(self._cfg)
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

    def open_free_key_page(self):
        try:
            webbrowser.open(ACTIVATION_FREE_KEY_URL)
        except Exception:
            logger.debug("Failed to open free key page in browser", exc_info=True)
        return True

    def activate_license(self, key: str):
        res = verify_activation_key_online(key)
        if res.get("ok"):
            info = res.get("info") or {}
            self._cfg["activation"] = {
                "key": normalize_activation_key(key),
                "activated": True,
                "activated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "type": str(info.get("type") or "non-commercial"),
            }
            save_config(self._cfg)
        return {"code": res.get("code", "server"), "state": self._activation_state()}

    def check_engines(self, targets: list[dict]):
        items = [it for it in (targets or []) if it and it.get("key")]
        if not items:
            return {}

        def _probe_one(item):
            return item["key"], probe_endpoint(
                item.get("url", ""),
                item.get("api_key", ""),
                item.get("model_id", ""),
                is_local=bool(item.get("is_local", False)),
            )

        out: dict[str, dict] = {}
        with ThreadPoolExecutor(max_workers=min(6, len(items))) as ex:
            for k, res in ex.map(_probe_one, items):
                out[k] = res
        return out

    def fetch_models(self, url: str, api_key: str, preset_key: str = "custom", is_local: bool = False):
        res = fetch_provider_models(url, api_key, is_local=bool(is_local))
        if res.get("ok") and res.get("models") and preset_key:
            cache = self._cfg.get("provider_models_cache")
            if not isinstance(cache, dict):
                cache = {}
            cache[preset_key] = res["models"][:200]
            self._cfg["provider_models_cache"] = cache
            save_config(self._cfg)
        return res

    # v1.7.9c: Google Cloud Translation — licznik miesięczny (wspólny z aquarius_translator.py) i test klucza
    def get_gcloud_translate_usage(self):
        path = os.path.join(SCRIPT_DIR, "logs", "gcloud_translate_usage.json")
        month = datetime.now().strftime("%Y-%m")
        try:
            with open(path, "r", encoding="utf-8") as fh:
                d = json.load(fh) or {}
        except Exception:
            d = {}
        if d.get("month") != month:
            return {"month": month, "chars": 0, "requests": 0}
        return {"month": month, "chars": int(d.get("chars", 0)), "requests": int(d.get("requests", 0))}

    def save_mode_profiles(self, profiles):
        """v1.7.9u: profil EKO / STANDARD / PREMIUM zapamiętany osobno dla każdego trybu."""
        clean = {"local": "std", "hybrid": "std", "cloud": "std"}
        if isinstance(profiles, dict):
            for m in clean:
                v = str(profiles.get(m) or "std").strip().lower()
                clean[m] = v if v in ("eco", "std", "premium") else "std"
        self._cfg["mode_profiles"] = clean
        save_config(self._cfg)
        return {"ok": True}

    def save_gct_settings(self, api_key: str, month_limit=480000):
        self._cfg["gct_api_key"] = (api_key or "").strip()
        try:
            self._cfg["gct_month_limit"] = max(0, int(month_limit))
        except (TypeError, ValueError):
            self._cfg["gct_month_limit"] = 480000
        save_config(self._cfg)
        return {"ok": True}

    def test_gcloud_translate(self, api_key: str):
        key = (api_key or "").strip()
        if not key:
            return {"ok": False, "detail": "brak klucza / no key"}
        import urllib.parse
        body = json.dumps({"q": ["Hello"], "target": "pl", "format": "text"}).encode("utf-8")
        req = urllib.request.Request(
            "https://translation.googleapis.com/language/translate/v2?key=" + urllib.parse.quote(key),
            data=body, method="POST", headers={"Content-Type": "application/json; charset=utf-8"},
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            out = ((data.get("data") or {}).get("translations") or [{}])[0].get("translatedText", "")
            # test zużywa 5 znaków — doliczamy do wspólnego licznika
            try:
                path = os.path.join(SCRIPT_DIR, "logs", "gcloud_translate_usage.json")
                cur = self.get_gcloud_translate_usage()
                cur["chars"] += 5
                cur["requests"] += 1
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(cur, fh, ensure_ascii=False, indent=2)
            except Exception as err:
                logger.warning("Nie udało się zapisać licznika użycia Google Cloud Translate: %s", err)
            return {"ok": True, "detail": f"Hello → {out}"}
        except urllib.error.HTTPError as e:
            try:
                msg = (json.loads(e.read().decode("utf-8", "replace")).get("error") or {}).get("message", "")
            except Exception:
                msg = ""
            return {"ok": False, "detail": f"HTTP {e.code}: {msg[:200]}"}
        except Exception as e:
            return {"ok": False, "detail": f"{type(e).__name__}: {e}"[:200]}

    def test_engine(self, url: str, api_key: str, model_id: str, is_local: bool = False):
        return test_engine_chat(url, api_key, model_id, is_local=bool(is_local))

    def save_provider_model(self, preset_key: str, model_id: str):
        if not preset_key or preset_key == "google_translate":
            return {"ok": True}
        custom = self._cfg.get("provider_custom_models")
        if not isinstance(custom, dict):
            custom = {}
        custom[preset_key] = (model_id or "").strip()
        self._cfg["provider_custom_models"] = custom
        save_config(self._cfg)
        return {"ok": True}

    def get_version_info(self):
        version_dir = os.path.join(SCRIPT_DIR, "version")
        for fname in (f"version_{self._lang}.txt", f"version_{self._lang}", "version_en.txt", "version_en"):
            fpath = os.path.join(version_dir, fname)
            if os.path.isfile(fpath):
                try:
                    with open(fpath, "r", encoding="utf-8") as f:
                        txt = f.read().strip()
                    if txt:
                        return txt
                except Exception:
                    logger.debug("Failed to read version file", exc_info=True)
        return load_ui_strings(self._lang).get("version_content", "")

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
        return "guide/guide_en.txt — not found."

    def get_license_text(self):
        return load_license_text()

    def open_url(self, key: str):
        webbrowser.open(KOFI_URL if key == "kofi" else TIKTOK_URL)

    def copy_to_clipboard(self, text: str):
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

    def set_logs_window_mode(self, collapsed: bool, delta_css: int = 0, inner_h: int = 0):
        if not self._window:
            return {"ok": False}
        try:
            cur_w = int(self._window.width)
            cur_h = int(self._window.height)
            if collapsed:
                if not getattr(self, "_logs_win_collapsed", False):
                    self._expanded_win_height = cur_h
                self._logs_win_collapsed = True
                if delta_css > 40 and inner_h > 200:
                    delta_win = int(round(cur_h * (delta_css / float(inner_h))))
                    target_h = max(655, cur_h - delta_win)
                else:
                    target_h = max(655, min(cur_h, 675))
                if target_h < cur_h:
                    self._window.resize(cur_w, target_h)
            else:
                self._logs_win_collapsed = False
                restore_h = getattr(self, "_expanded_win_height", None) or 840
                if restore_h > cur_h:
                    self._window.resize(cur_w, int(restore_h))
            return {"ok": True}
        except Exception:
            return {"ok": False}

    def close_app(self):
        if self._process is not None:
            self._stopped_by_user = True
            kill_process_tree(self._process)
        if self._window:
            self._window.destroy()

    def open_output_folder(self):
        output_dir = os.path.join(SCRIPT_DIR, "pdf_out")
        os.makedirs(output_dir, exist_ok=True)
        self._open_folder_native(output_dir)

    def open_aiocr_window(self):
        """Launch standalone AIOCR GUI window from the built-in AIOCR Translator folder."""
        from acx_core.builders.aiocr_adapter import discover_aiocr_dir

        aiocr_dir = discover_aiocr_dir(app_dir=SCRIPT_DIR)
        if not aiocr_dir:
            return {"ok": False, "error": "Nie znaleziono wbudowanego folderu AIOCR Translator."}
        gui_script = os.path.join(aiocr_dir, "image_text_GUI.py")
        if not os.path.isfile(gui_script):
            return {"ok": False, "error": f"Brak pliku {gui_script}."}
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            subprocess.Popen([sys.executable, gui_script], cwd=aiocr_dir, env=env, creationflags=flags)
            return {"ok": True, "dir": aiocr_dir, "script": gui_script}
        except Exception as err:
            logger.warning("Nie udało się uruchomić okna AIOCR: %s", err)
            return {"ok": False, "error": f"Nie udało się uruchomić AIOCR: {err}"}

    def new_translation(self, target_lang: str = "pl"):
        if self._process is not None:
            self._stopped_by_user = True
            kill_process_tree(self._process)
            self._process = None
        output_dir = os.path.join(SCRIPT_DIR, "pdf_out")
        lang_upper = (target_lang or "pl").strip().upper()
        for pdf_path in self._pdf_queue:
            base_name = os.path.splitext(os.path.basename(pdf_path))[0]
            for fname in (f"{base_name}_{lang_upper}_progress.json", f"{base_name}_cover.png"):
                fpath = os.path.join(output_dir, fname)
                if os.path.exists(fpath):
                    try:
                        os.remove(fpath)
                    except Exception as err:
                        logger.warning("Nie udało się usunąć pliku postępu/okładki przed nowym tłumaczeniem: %s", err)
        with self._queue_lock:
            self._queue_items = []
            self._pdf_queue = []
            self._is_running = False
            self._completed_books = 0
        self._custom_cover_path = ""
        self._rebuild_backup_dir = ""
        self._js("setRunning(false);")
        return {"ok": True}

    def check_glossary_before_start(self, target_lang: str, use_glossary: bool, glossary_text: str):
        if not self._pdf_queue or not use_glossary:
            return {"ask": False}
        if glossary_text and glossary_text.strip():
            return {"ask": False}
        g_path = self._get_glossary_path(target_lang)
        if g_path and os.path.exists(g_path):
            return {"ask": False}
        if self._cfg.get("glossary_prompt_shown"):
            return {"ask": False}
        return {"ask": True}

    def _glossary_json_path(self, g_path: str) -> str:
        if not g_path:
            return ""
        if g_path.lower().endswith(".txt"):
            return g_path[:-4] + ".json"
        return g_path if g_path.lower().endswith(".json") else (g_path + ".json")

    def _editor_json_path(self, g_path: str) -> str:
        if not g_path:
            return ""
        if g_path.lower().endswith(".txt"):
            return g_path[:-4] + "_editor.json"
        if g_path.lower().endswith(".json"):
            return g_path[:-5] + "_editor.json"
        return g_path + "_editor.json"

    def _entry_key(self, orig: str, tr: str) -> tuple[str, str]:
        o = (orig or "").strip().lower()
        return ("o", o) if len(o) >= 2 else ("t", (tr or "").strip().lower())

    def _parse_json_entries_file(self, j_path: str) -> list[dict]:
        if not j_path or not os.path.isfile(j_path):
            return []
        out: list[dict] = []
        try:
            with open(j_path, "r", encoding="utf-8", errors="replace") as f:
                raw = json.load(f)
        except Exception:
            return []
        if isinstance(raw, dict):
            if isinstance(raw.get("entries"), list):
                items = raw["entries"]
            else:
                for k, v in raw.items():
                    if str(k).startswith("_") or str(k).lower() in ("version", "updated_at", "profile"):
                        continue
                    orig = str(k).strip()
                    if isinstance(v, dict):
                        tr = str(v.get("translation") or "").strip()
                        he = str(v.get("human_edit") or "").strip()
                        ae = str(v.get("ai_edit") or "").strip()
                    else:
                        tr, he, ae = str(v or "").strip(), "", ""
                    if len(orig) >= 2 and (tr or he or ae):
                        out.append({"original": orig, "translation": tr or ae or he, "human_edit": he, "ai_edit": ae})
                return out
        elif isinstance(raw, list):
            items = raw
        else:
            return []
        for it in items:
            if not isinstance(it, dict):
                continue
            orig = str(it.get("original") or "").strip()
            tr = str(it.get("translation") or "").strip()
            he = str(it.get("human_edit") or "").strip()
            ae = str(it.get("ai_edit") or "").strip()
            if (len(orig) >= 2 and (tr or he or ae)) or (tr and (he or ae)):
                out.append({"original": orig, "translation": tr, "human_edit": he, "ai_edit": ae})
        return out

    def _read_glossary_entries(self, g_path: str) -> list[dict]:
        entries: list[dict] = []
        seen: dict[tuple[str, str], int] = {}

        def _absorb(lst: list[dict]):
            for it in lst:
                orig = str(it.get("original") or "").strip()
                tr = str(it.get("translation") or "").strip()
                he = str(it.get("human_edit") or "").strip()
                ae = str(it.get("ai_edit") or "").strip()
                if not ((len(orig) >= 2 and (tr or he or ae)) or (tr and (he or ae))):
                    continue
                key = self._entry_key(orig, tr)
                if key in seen:
                    cur = entries[seen[key]]
                    if he:
                        cur["human_edit"] = he
                    if ae:
                        cur["ai_edit"] = ae
                    if tr and not cur["translation"]:
                        cur["translation"] = tr
                else:
                    seen[key] = len(entries)
                    entries.append({"original": orig, "translation": tr, "human_edit": he, "ai_edit": ae})

        sources: list[tuple[float, list[dict]]] = []
        ed_path = self._editor_json_path(g_path)
        j_path = self._glossary_json_path(g_path)
        if ed_path and os.path.isfile(ed_path):
            sources.append((os.path.getmtime(ed_path), self._parse_json_entries_file(ed_path)))
        if j_path and j_path != ed_path and os.path.isfile(j_path):
            sources.append((os.path.getmtime(j_path), self._parse_json_entries_file(j_path)))
        if g_path and g_path.lower().endswith(".txt") and os.path.isfile(g_path):
            txt_rows: list[dict] = []
            try:
                with open(g_path, "r", encoding="utf-8", errors="replace") as f:
                    for raw_ln in f:
                        ln = raw_ln.strip()
                        if not ln or ln.startswith("#") or "=" not in ln:
                            continue
                        ae = ""
                        if "| AI:" in ln:
                            ln, ae_p = ln.split("| AI:", 1)
                            ae = ae_p.strip()
                            ln = ln.strip()
                        orig, rest = ln.split("=", 1)
                        orig, rest = orig.strip(), rest.strip()
                        if "=>" in rest:
                            tr, he = rest.split("=>", 1)
                            tr, he = tr.strip(), he.strip()
                        else:
                            tr, he = rest, ""
                        if (len(orig) >= 2 and (tr or he or ae)) or (tr and (he or ae)):
                            txt_rows.append({"original": orig, "translation": tr, "human_edit": he, "ai_edit": ae})
            except Exception:
                logger.debug("Failed to read glossary file", exc_info=True)
            sources.append((os.path.getmtime(g_path), txt_rows))

        sources.sort(key=lambda x: x[0])
        for _, lst in sources:
            _absorb(lst)
        return entries

    def _write_glossary_entries(self, g_path: str, entries: list[dict]):
        os.makedirs(os.path.dirname(g_path), exist_ok=True)
        cleaned: list[dict] = []
        seen: set[tuple[str, str]] = set()
        for it in entries or []:
            if not isinstance(it, dict):
                continue
            orig = str(it.get("original") or "").strip()
            tr = str(it.get("translation") or "").strip()
            he = str(it.get("human_edit") or "").strip()
            ae = str(it.get("ai_edit") or "").strip()
            if not ((len(orig) >= 2 and (tr or he or ae)) or (tr and (he or ae))):
                continue
            key = self._entry_key(orig, tr or ae or he)
            if key in seen:
                continue
            seen.add(key)
            cleaned.append({"original": orig, "translation": tr or ae or he, "human_edit": he, "ai_edit": ae})

        payload = {"updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "entries": cleaned}
        for target_j in (self._glossary_json_path(g_path), self._editor_json_path(g_path)):
            if not target_j:
                continue
            tmp_j = target_j + ".tmp"
            with open(tmp_j, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2, ensure_ascii=False)
            os.replace(tmp_j, target_j)

        if g_path.lower().endswith(".txt"):
            tmp_t = g_path + ".tmp"
            with open(tmp_t, "w", encoding="utf-8") as f:
                for it in cleaned:
                    ai_part = f" | AI: {it['ai_edit']}" if it["ai_edit"] else ""
                    if it["human_edit"]:
                        f.write(f"{it['original']} = {it['translation']} => {it['human_edit']}{ai_part}\n")
                    else:
                        f.write(f"{it['original']} = {it['translation']}{ai_part}\n")
            os.replace(tmp_t, g_path)

    def _ensure_glossary_profile_dir(self, profile: str = "default") -> tuple[str, str, str, str]:
        os.makedirs(GLOSSARY_DIR, exist_ok=True)
        prof = re.sub(r'[\\/*?:"<>|]+', "_", (profile or "default").strip()) or "default"
        if prof.lower() in ("default", "domyślny", "domyslny"):
            prof = "default"
            target_dir = GLOSSARY_DIR
        else:
            target_dir = os.path.join(GLOSSARY_DIR, prof)
            os.makedirs(target_dir, exist_ok=True)
        rules_p = os.path.join(target_dir, "rules.txt")
        prompt_p = os.path.join(target_dir, "prompt_template.txt")
        shared_j = os.path.join(target_dir, "glossary.json")
        if not os.path.isfile(rules_p):
            with open(rules_p, "w", encoding="utf-8") as f:
                f.write(DEFAULT_RULES_TXT)
        if not os.path.isfile(prompt_p):
            with open(prompt_p, "w", encoding="utf-8") as f:
                f.write(DEFAULT_PROMPT_TEMPLATE_TXT)
        if not os.path.isfile(shared_j):
            with open(shared_j, "w", encoding="utf-8") as f:
                json.dump({"_info": "Shared terminology base (Hot-Reload)", "entries": []}, f, indent=2, ensure_ascii=False)
        return prof, rules_p, prompt_p, shared_j

    def _list_glossary_profiles(self) -> list[str]:
        os.makedirs(GLOSSARY_DIR, exist_ok=True)
        profs = ["default"]
        for d in sorted(os.listdir(GLOSSARY_DIR), key=lambda s: s.lower()):
            if os.path.isdir(os.path.join(GLOSSARY_DIR, d)) and not d.startswith("."):
                profs.append(d)
        return profs

    def load_glossary_workspace(self, profile: str = "default"):
        prof, rules_p, prompt_p, _ = self._ensure_glossary_profile_dir(profile)
        rules_txt = ""
        prompt_txt = ""
        try:
            with open(rules_p, "r", encoding="utf-8", errors="replace") as f:
                rules_txt = f.read()
        except Exception:
            logger.debug("Failed to read glossary rules file", exc_info=True)
        try:
            with open(prompt_p, "r", encoding="utf-8", errors="replace") as f:
                prompt_txt = f.read()
        except Exception:
            logger.debug("Failed to read glossary prompt file", exc_info=True)
        rel_prompt = os.path.relpath(prompt_p, SCRIPT_DIR)
        return {
            "profile": prof,
            "profiles": self._list_glossary_profiles(),
            "rules_text": rules_txt,
            "prompt_template": prompt_txt,
            "prompt_file_label": f"{rel_prompt} (#4 Nauczyciel AI)",
        }

    def set_glossary_profile(self, profile: str = "default"):
        prof = (profile or "default").strip() or "default"
        self._cfg["glossary_profile"] = prof
        save_config(self._cfg)
        return {"ok": True, "profile": prof}

    def create_glossary_profile(self, name: str):
        clean = re.sub(r'[^A-Za-z0-9ĄĆĘŁŃÓŚŹŻąćęłńóśźż_\- ]+', "", (name or "").strip()).replace(" ", "_")
        if len(clean) < 2:
            return {"error": "Nazwa profilu musi mieć minimum 2 znaki."}
        prof, _, _, _ = self._ensure_glossary_profile_dir(clean)
        self._cfg["glossary_profile"] = prof
        save_config(self._cfg)
        return {"ok": True, "profile": prof}

    def save_rules_file(self, profile: str, content: str):
        prof, rules_p, _, _ = self._ensure_glossary_profile_dir(profile)
        tmp_p = rules_p + ".tmp"
        with open(tmp_p, "w", encoding="utf-8") as f:
            f.write(content or "")
        os.replace(tmp_p, rules_p)
        return {"ok": True, "label": os.path.relpath(rules_p, SCRIPT_DIR)}

    def save_prompt_template_file(self, profile: str, content: str):
        prof, _, prompt_p, _ = self._ensure_glossary_profile_dir(profile)
        tmp_p = prompt_p + ".tmp"
        with open(tmp_p, "w", encoding="utf-8") as f:
            f.write(content or "")
        os.replace(tmp_p, prompt_p)
        return {"ok": True, "label": os.path.relpath(prompt_p, SCRIPT_DIR)}

    def reset_prompt_template(self, profile: str):
        prof, _, prompt_p, _ = self._ensure_glossary_profile_dir(profile)
        with open(prompt_p, "w", encoding="utf-8") as f:
            f.write(DEFAULT_PROMPT_TEMPLATE_TXT)
        return {"ok": True, "prompt_template": DEFAULT_PROMPT_TEMPLATE_TXT}

    def answer_book_profile(self, answer_path: str, accept: list, tools: dict | None = None, mode: str = "") -> dict:
        """v1.8.1 / v2.2: odpowiedź z okna „Profil książki” (audyt Vision + tryb AUTO/MANUAL i narzędzia ON/OFF)."""
        try:
            ap = os.path.abspath(str(answer_path or ""))
            if not ap.endswith("_profile_answer.json") or not os.path.isdir(os.path.dirname(ap)):
                return {"ok": False}
            allowed = {"start_p1", "start_p2", "scientific", "no_toc_numbers", "careful_filters", "translate_image_labels"}
            allowed_tools = {
                "vision_direct_latex",
                "docling_ocr",
                "pdf_script_restore",
                "careful_filters",
                "vector_crop",
                "aiocr_labels",
                "skip_dense_charts",
            }
            keys = [str(k) for k in (accept or []) if str(k) in allowed]
            clean_tools: dict[str, bool] = {}
            if isinstance(tools, dict):
                for tk, tv in tools.items():
                    if str(tk) in allowed_tools and isinstance(tv, bool):
                        clean_tools[str(tk)] = tv
            chosen_mode = "auto" if str(mode or "").strip().lower() == "auto" else ("manual" if str(mode or "").strip().lower() == "manual" else "")
            if chosen_mode in ("auto", "manual"):
                self._cfg["vision_audit_control"] = chosen_mode
                save_config(self._cfg)
            payload_out: dict = {"accept": keys}
            if clean_tools:
                payload_out["tools"] = clean_tools
            if chosen_mode:
                payload_out["mode"] = chosen_mode
            tmp = ap + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload_out, f)
            os.replace(tmp, ap)
            return {"ok": True, "mode": chosen_mode or self._cfg.get("vision_audit_control", "auto")}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def set_vision_audit_control(self, mode: str) -> dict:
        """Przełącznik trybu Audytu Vision: 'auto' (autonomiczny) lub 'manual' (ręczny wybór narzędzi ON/OFF)."""
        val = "manual" if str(mode or "").strip().lower() == "manual" else "auto"
        self._cfg["vision_audit_control"] = val
        save_config(self._cfg)
        return {"ok": True, "vision_audit_control": val}

    def set_ui_scale(self, scale: str) -> dict:
        """Zapisuje wybraną skalę interfejsu ('auto', '85', '90', '100', '110')."""
        s = str(scale or "auto").strip().lower()
        if s not in ("auto", "85", "90", "95", "100", "110"):
            s = "auto"
        self._cfg["ui_scale"] = s
        save_config(self._cfg)
        return {"ok": True, "ui_scale": s}

    def answer_audit_mode(self, answer_path: str, mode: str) -> dict:
        """PRO 6: wybór trybu audytu (full / fast) dla dużych książek (> 800 stron)."""
        try:
            ap = os.path.abspath(str(answer_path or ""))
            if not ap.endswith("_audit_mode_answer.json") or not os.path.isdir(os.path.dirname(ap)):
                return {"ok": False}
            chosen = "fast" if str(mode or "").strip().lower() == "fast" else "full"
            tmp = ap + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"mode": chosen}, f)
            os.replace(tmp, ap)
            return {"ok": True, "mode": chosen}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def _find_book_plan_dir(self, target_lang: str = "") -> str:
        last_md = getattr(self, "_last_plan_md_path", "") or ""
        if last_md and os.path.isfile(last_md):
            return os.path.dirname(os.path.abspath(last_md))

        rb_dir = getattr(self, "_rebuild_backup_dir", "") or ""
        if rb_dir and os.path.isfile(os.path.join(rb_dir, "plan_ksiazki_etapy.md")):
            return os.path.abspath(rb_dir)

        backup_root = os.path.join(SCRIPT_DIR, "backup")
        if not os.path.isdir(backup_root):
            return ""

        lang_up = (target_lang or self._cfg.get("target_lang") or "pl").strip().upper()
        cands: list[tuple[float, str]] = []
        selected_stem = ""
        if getattr(self, "_pdf_queue", None):
            first_pdf = self._pdf_queue[0]
            base_n = os.path.splitext(os.path.basename(first_pdf))[0]
            selected_stem = re.sub(r'[\\/*?:"<>|]', "_", base_n).lower()

        for dname in os.listdir(backup_root):
            full_d = os.path.join(backup_root, dname)
            md_p = os.path.join(full_d, "plan_ksiazki_etapy.md")
            if not os.path.isfile(md_p):
                continue
            dlow = dname.lower()
            if selected_stem:
                if selected_stem in dlow and (not lang_up or dlow.endswith(f"_{lang_up.lower()}")):
                    cands.append((os.path.getmtime(md_p) + 1e9, full_d))
                elif selected_stem in dlow:
                    cands.append((os.path.getmtime(md_p) + 5e8, full_d))
            else:
                cands.append((os.path.getmtime(md_p), full_d))

        if not cands and selected_stem:
            # Fallback to newest available book plan if current selection has not started yet
            for dname in os.listdir(backup_root):
                full_d = os.path.join(backup_root, dname)
                md_p = os.path.join(full_d, "plan_ksiazki_etapy.md")
                if os.path.isfile(md_p):
                    cands.append((os.path.getmtime(md_p), full_d))

        if not cands:
            return ""
        cands.sort(key=lambda x: x[0], reverse=True)
        return os.path.abspath(cands[0][1])

    def get_book_plan(self, target_lang: str = "") -> dict:
        """PRO 6 (Podetap 5A): pobierz aktualny stan planu etapowego książki do panelu GUI."""
        from acx_core.shared.book_plan import load_book_plan_pair

        autopilot = bool(self._cfg.get("autopilot", True))
        vision_ctrl = "manual" if str(self._cfg.get("vision_audit_control", "auto")).lower() == "manual" else "auto"
        pause_ans = getattr(self, "_pause_answer_path", "") or ""
        paused_stage = getattr(self, "_paused_stage_id", "") or ""
        is_paused = bool(paused_stage and pause_ans and getattr(self, "_process", None) is not None)

        bdir = self._find_book_plan_dir(target_lang=target_lang)
        if not bdir:
            return {
                "ok": True,
                "has_plan": False,
                "autopilot": autopilot,
                "vision_audit_control": vision_ctrl,
                "paused": is_paused,
                "paused_stage": paused_stage,
                "backup_dir": "",
                "md_path": "",
                "report_path": "",
                "book_title": "",
                "stages": [],
            }

        md_path = os.path.join(bdir, "plan_ksiazki_etapy.md")
        js_path = os.path.join(bdir, "plan_ksiazki.json")
        rep_path = os.path.join(bdir, "plan_ksiazki_raport.md")
        plan = load_book_plan_pair(md_path, js_path)
        if not plan:
            return {
                "ok": True,
                "has_plan": False,
                "autopilot": autopilot,
                "vision_audit_control": vision_ctrl,
                "paused": is_paused,
                "paused_stage": paused_stage,
                "backup_dir": bdir,
                "md_path": "",
                "report_path": "",
                "book_title": "",
                "stages": [],
            }

        return {
            "ok": True,
            "has_plan": True,
            "autopilot": autopilot,
            "vision_audit_control": vision_ctrl,
            "paused": is_paused,
            "paused_stage": paused_stage,
            "backup_dir": bdir,
            "md_path": md_path if os.path.isfile(md_path) else "",
            "report_path": rep_path if os.path.isfile(rep_path) else "",
            "book_title": str(plan.get("book_title") or ""),
            "total_pages": int(plan.get("total_pages") or 0),
            "total_chunks": int(plan.get("total_chunks") or 0),
            "stages": list(plan.get("stages") or []),
        }

    def set_plan_stage_tool(self, stage_id: str, tool_key: str, enabled: bool, target_lang: str = "") -> dict:
        """Tryb MANUAL w zakładce Plan książki: włącza lub wygasza wybrane narzędzie dla etapu 2X."""
        from acx_core.shared.book_plan import load_book_plan_pair, set_stage_tool_override

        bdir = self._find_book_plan_dir(target_lang=target_lang)
        if not bdir:
            return {"ok": False, "error": "Nie znaleziono planu książki."}
        md_path = os.path.join(bdir, "plan_ksiazki_etapy.md")
        js_path = os.path.join(bdir, "plan_ksiazki.json")
        plan = load_book_plan_pair(md_path, js_path)
        if not plan:
            return {"ok": False, "error": "Nie można odczytać planu książki."}
        set_stage_tool_override(plan, str(stage_id or ""), str(tool_key or ""), bool(enabled), md_path=md_path, json_path=js_path)
        return self.get_book_plan(target_lang=target_lang)

    def set_autopilot(self, enabled: bool) -> dict:
        """PRO 6 (Podetap 5A): przełącznik Autopilot wł./wył."""
        val = bool(enabled)
        self._cfg["autopilot"] = val
        save_config(self._cfg)
        return {"ok": True, "autopilot": val}

    def continue_manual_stage(self, action: str = "continue") -> dict:
        """PRO 6 (Podetap 5A): przycisk „Kontynuuj” w trybie ręcznym (AUTOPILOT=0)."""
        try:
            ans_p = getattr(self, "_pause_answer_path", "") or os.path.join(SCRIPT_DIR, "pdf_out", "plan_stage_continue.json")
            os.makedirs(os.path.dirname(os.path.abspath(ans_p)), exist_ok=True)
            act = "stop" if str(action or "").strip().lower() == "stop" else "continue"
            tmp = ans_p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"action": act}, fh)
            os.replace(tmp, ans_p)
            self._paused_stage_id = ""
            return {"ok": True, "action": act}
        except Exception as err:
            return {"ok": False, "error": str(err)}

    def retry_plan_stage(self, stage_id: str, target_lang: str = "") -> dict:
        """PRO 6 (Podetap 5A): przycisk „Ponów etap” — resetuje paczki wybranego etapu i przywraca status [ ]."""
        from acx_analyzer.actions import reset_chunks_in_book_dir
        from acx_core.shared.book_plan import load_book_plan_pair, reset_stage_critical_chunks, update_stage_status
        from acx_core.state import load_progress, save_progress

        sid = str(stage_id or "").strip()
        if not sid:
            return {"ok": False, "error": "Wybierz etap do ponowienia."}
        bdir = self._find_book_plan_dir(target_lang=target_lang)
        if not bdir:
            return {"ok": False, "error": "Nie znaleziono planu książki."}

        md_path = os.path.join(bdir, "plan_ksiazki_etapy.md")
        js_path = os.path.join(bdir, "plan_ksiazki.json")
        plan = load_book_plan_pair(md_path, js_path)
        if not plan:
            return {"ok": False, "error": "Nie udało się wczytać pliku planu książki."}

        target_st = next((s for s in (plan.get("stages") or []) if str(s.get("id")) == sid), None)
        if not target_st:
            return {"ok": False, "error": f"Nie znaleziono etapu {sid} w planie."}
        chunks = [int(c) for c in (target_st.get("chunks") or []) if str(c).isdigit()]
        if not chunks:
            return {"ok": False, "error": f"Etap {sid} nie zawiera paczek tłumaczenia do zresetowania."}

        out_dir = os.path.join(SCRIPT_DIR, "pdf_out")
        reset_msg_parts: list[str] = []

        # 1. Reset in backup dir (if progress.json already moved to backup)
        res_bk = reset_chunks_in_book_dir(bdir, chunks, restore_to_out_dir=out_dir)
        if res_bk.get("ok") and res_bk.get("reset_count"):
            reset_msg_parts.append(f"backup: {res_bk['reset_count']} paczek")

        # 2. Reset in working pdf_out dir (if session interrupted before stage_export)
        if os.path.isdir(out_dir):
            for fn in os.listdir(out_dir):
                if fn.lower().endswith("_progress.json"):
                    pf_out = os.path.join(out_dir, fn)
                    prog_out = load_progress(pf_out)
                    html_map_out = {
                        int(k): v for k, v in (prog_out.get("completed") or {}).items() if str(k).isdigit()
                    }
                    res_out = reset_stage_critical_chunks(
                        stage=target_st,
                        critical_chunks=chunks,
                        html_files=html_map_out,
                        progress=prog_out,
                        progress_file=pf_out,
                        save_progress_fn=save_progress,
                        backup_dir=bdir,
                    )
                    if res_out.get("reset_chunks"):
                        reset_msg_parts.append(f"pdf_out: {len(res_out['reset_chunks'])} paczek")

        update_stage_status(
            plan,
            sid,
            " ",
            result_line="zresetowano paczki etapu — gotowy do ponownego uruchomienia",
            md_path=md_path,
            json_path=js_path,
            extra_fields={"score": None, "grade": "", "critical_chunks": []},
        )
        detail = ", ".join(reset_msg_parts) if reset_msg_parts else f"paczki {chunks}"
        return {
            "ok": True,
            "stage_id": sid,
            "reset_chunks": chunks,
            "message": f"Zresetowano etap {sid} ({detail}). Uruchom tłumaczenie, aby przetworzyć ten etap ponownie.",
        }

    def open_book_plan_file(self, target_lang: str = "") -> dict:
        """PRO 6 (Podetap 5A): przycisk „Otwórz plan” (plan_ksiazki_etapy.md)."""
        bdir = self._find_book_plan_dir(target_lang=target_lang)
        md_path = os.path.join(bdir, "plan_ksiazki_etapy.md") if bdir else ""
        if not md_path or not os.path.isfile(md_path):
            return {"ok": False, "error": "Brak pliku plan_ksiazki_etapy.md dla wybranej książki."}
        self._open_folder_native(md_path)
        return {"ok": True, "path": md_path}

    def open_book_plan_report(self, target_lang: str = "") -> dict:
        """PRO 6 (Podetap 5A): przycisk „Raport” (plan_ksiazki_raport.md)."""
        from acx_core.shared.book_plan import load_book_plan_pair, write_plan_report_md

        bdir = self._find_book_plan_dir(target_lang=target_lang)
        if not bdir:
            return {"ok": False, "error": "Brak katalogu planu dla wybranej książki."}
        rep_path = os.path.join(bdir, "plan_ksiazki_raport.md")
        md_path = os.path.join(bdir, "plan_ksiazki_etapy.md")
        js_path = os.path.join(bdir, "plan_ksiazki.json")
        if not os.path.isfile(rep_path):
            plan = load_book_plan_pair(md_path, js_path)
            if not plan:
                return {"ok": False, "error": "Brak danych planu do wygenerowania raportu."}
            write_plan_report_md(plan, rep_path, book_backup_dir=bdir)
        self._open_folder_native(rep_path)
        return {"ok": True, "path": rep_path}

    def open_glossary_folder(self):
        os.makedirs(GLOSSARY_DIR, exist_ok=True)
        self._open_folder_native(GLOSSARY_DIR)

    def save_pr_tab_mode(self, mode: str):
        m = "ai" if mode == "ai" else "repair"
        self._cfg["pr_tab_mode"] = m
        save_config(self._cfg)
        return {"ok": True}

    def save_typography(self, opts: dict):
        if not isinstance(opts, dict):
            return {"ok": False}
        fam = str(opts.get("book_font_family") or "georgia").strip().lower()
        try:
            b_sz = max(8.5, min(22.0, float(opts.get("book_font_size", 11.5))))
        except (TypeError, ValueError):
            b_sz = 11.5
        try:
            h_sz = max(11.0, min(28.0, float(opts.get("book_heading_size", 15.0))))
        except (TypeError, ValueError):
            h_sz = 15.0
        self._cfg["book_font_family"] = fam
        self._cfg["book_font_size"] = round(b_sz, 1)
        self._cfg["book_heading_size"] = round(h_sz, 1)
        self._cfg["book_heading_bold"] = bool(opts.get("book_heading_bold", True))
        self._cfg["book_heading_underline"] = bool(opts.get("book_heading_underline", False))
        save_config(self._cfg)
        return {"ok": True}

    def check_outdated_chunks(self, target_lang: str = "pl", profile: str = "default", reprocess: bool = False):
        if not self._pdf_queue:
            return {"error": load_ui_strings(self._lang)["warn_no_file"]}
        pdf_path = self._pdf_queue[0]
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["AQUARIUS_UI_LANG"] = self._lang
        env["AQUARIUS_GLOSSARY_DIR"] = GLOSSARY_DIR
        env["AQUARIUS_GLOSSARY_PROFILE"] = (profile or "default").strip()
        if self._custom_glossary_path and os.path.isfile(self._custom_glossary_path):
            env["AQUARIUS_CUSTOM_GLOSSARY_FILE"] = self._custom_glossary_path
        flag = "--reprocess-outdated" if reprocess else "--check-outdated"
        try:
            creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            res = subprocess.run(
                [sys.executable, TRANSLATOR, pdf_path, target_lang or "pl", flag],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                env=env, timeout=30, creationflags=creation_flags,
            )
            out_txt = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
            return {"ok": True, "output": out_txt}
        except Exception as e:
            return {"error": str(e)}

    def load_glossary(self, target_lang: str):
        g_path = self._get_glossary_path(target_lang)
        if g_path and not os.path.exists(g_path) and self._custom_glossary_path and os.path.exists(self._custom_glossary_path):
            g_path = self._custom_glossary_path
        elif not g_path and self._custom_glossary_path and os.path.exists(self._custom_glossary_path):
            g_path = self._custom_glossary_path
        if not g_path:
            return {"text": "", "entries": [], "file_label": ""}
        entries = self._read_glossary_entries(g_path)
        txt = "\n".join(f"{e['original']} = {e['human_edit'] or e['translation']}" for e in entries)
        return {"text": txt, "entries": entries, "file_label": os.path.basename(g_path)}

    def save_glossary_entries(self, entries: list[dict], target_lang: str):
        g_path = self._get_glossary_path(target_lang) or self._custom_glossary_path
        if not g_path:
            return {"error": load_ui_strings(self._lang)["warn_no_file"]}
        try:
            self._write_glossary_entries(g_path, entries)
            return {"ok": True, "file_label": os.path.basename(g_path)}
        except Exception as e:
            return {"error": str(e)}

    def save_glossary(self, text: str, target_lang: str):
        entries = []
        for raw_ln in (text or "").splitlines():
            ln = raw_ln.strip()
            if not ln or ln.startswith("#") or "=" not in ln:
                continue
            orig, rest = ln.split("=", 1)
            orig, rest = orig.strip(), rest.strip()
            if "=>" in rest:
                tr, he = rest.split("=>", 1)
                tr, he = tr.strip(), he.strip()
            else:
                tr, he = rest, ""
            if (len(orig) >= 2 and (tr or he)) or (tr and he):
                entries.append({"original": orig, "translation": tr, "human_edit": he})
        return self.save_glossary_entries(entries, target_lang)

    def import_glossary_file(self, target_lang: str):
        dlg_type = getattr(webview, "OPEN_DIALOG", None) or webview.FileDialog.OPEN
        result = self._window.create_file_dialog(
            dlg_type, allow_multiple=False,
            file_types=("Glossary Files (*.txt;*.json)", "Text Files (*.txt)", "JSON Editor (*.json)"),
        )
        if result and len(result) > 0 and os.path.exists(result[0]):
            picked = result[0]
            entries: list[dict] = []
            if picked.lower().endswith(".json"):
                entries = self._parse_json_entries_file(picked)
            else:
                entries = self._read_glossary_entries(picked)

            g_path = self._get_glossary_path(target_lang)
            if g_path:
                self._write_glossary_entries(g_path, entries)
                self._custom_glossary_path = g_path
                lbl = os.path.basename(picked)
            else:
                self._custom_glossary_path = picked
                lbl = os.path.basename(picked)

            txt = "\n".join(f"{e['original']} = {e['human_edit'] or e['translation']}" for e in entries)
            return {"text": txt, "entries": entries, "file_label": lbl}
        return {}

    def apply_glossary_to_chunks(self, target_lang: str = "pl"):
        if not self._pdf_queue:
            return {"error": load_ui_strings(self._lang)["warn_no_file"]}
        pdf_path = self._pdf_queue[0]
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["AQUARIUS_UI_LANG"] = self._lang
        if self._custom_glossary_path and os.path.isfile(self._custom_glossary_path):
            env["AQUARIUS_CUSTOM_GLOSSARY_FILE"] = self._custom_glossary_path
            

        self._stopped_by_user = False
        self._js("setRunning(true);")

        def run_apply():
            try:
                cmd = [sys.executable, TRANSLATOR, pdf_path, target_lang or "pl", "--apply-glossary"]
                creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace",
                    env=env, bufsize=1, creationflags=creation_flags,
                )
                self._process = proc
                if proc.stdout is not None:
                    for line in proc.stdout:
                        self._js(f"appendLog({json.dumps(line)})")
                proc.wait()
            except Exception as e:
                err_msg = f'\nERROR: {e}\n'
                self._js(f'appendLog({json.dumps(err_msg)})')
            finally:
                self._process = None
                self._js("setRunning(false);")

        threading.Thread(target=run_apply, daemon=True).start()
        return {"ok": True}

    def _build_env_from_payload(self, payload: dict, log_retention_days: int = 7, translate_title: bool = True):
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["AQUARIUS_UI_LANG"] = self._lang

        ai_mode = payload.get("ai_mode", "hybrid")
        if ai_mode not in ("local", "cloud", "hybrid"):
            ai_mode = "hybrid"

        def _mk(name: str, m: str, u: str, k: str):
            m, u, k = (m or "").strip(), (u or "").strip(), (k or "").strip()
            if not m or not u:
                return None
            return {"name": name, "model_id": m, "api_url": u, "api_key": k or "local"}

        def _is_gt(eng: dict) -> bool:
            if not eng:
                return False
            return "translate.googleapis.com" in eng["api_url"].lower() or eng["model_id"].lower() in ("google-translate", "google_translate", "gtranslate")

        local_eng = _mk("Local", payload.get("model_id"), payload.get("api_url"), payload.get("api_key") or "local")
        exp1_eng = _mk("Chmura #1", payload.get("expert_model_id"), payload.get("expert_api_url"), payload.get("expert_api_key"))
        exp2_eng = (
            _mk("Chmura #2", payload.get("expert2_model_id"), payload.get("expert2_api_url"), payload.get("expert2_api_key"))
            if payload.get("use_expert2")
            else None
        )
        gt_eng = {
            "name": "Google Translate",
            "model_id": "google-translate",
            "api_url": "https://translate.googleapis.com/translate_a/single",
            "api_key": "free",
        }

        raw_slots = payload.get("cloud_slots") or []
        cloud_slots = []
        for idx, s in enumerate(raw_slots, start=1):
            if not isinstance(s, dict):
                continue
            eng = _mk(f"Cloud #{idx}", s.get("model_id"), s.get("api_url"), s.get("api_key"))
            if eng:
                if _is_gt(eng):
                    eng["name"] = f"Cloud #{idx} (Google Translate)"
                    eng["api_key"] = "free"
                cloud_slots.append(eng)

        cloud_non_gt = [e for e in cloud_slots if not _is_gt(e)]

        analysis_chain: list[dict] = []
        translation_chain: list[dict] = []
        proofread_chain: list[dict] = []

        local_gt_on = ai_mode == "local" and bool(payload.get("local_gt_draft")) and not payload.get("proofread_only")
        if ai_mode == "local":
            analysis_chain = [e for e in (local_eng,) if e]
            translation_chain = [e for e in (local_eng,) if e]
            if local_gt_on:
                # v1.7.9w: szkic przez Google Translate, model lokalny robi korektę (przy blokadzie — sam tłumaczy)
                translation_chain = [gt_eng] + [e for e in (local_eng,) if e]
            if payload.get("local_pr_enabled"):
                l_src = (payload.get("local_pr_source") or "same").strip().lower()
                if l_src == "same" and local_eng:
                    proofread_chain = [local_eng]
                elif l_src in ("lan", "cloud"):
                    lbl = "Nauczyciel LAN" if l_src == "lan" else "Nauczyciel Cloud"
                    lpr = _mk(lbl, payload.get("local_pr_model"), payload.get("local_pr_url"), payload.get("local_pr_key") or ("local" if l_src == "lan" else ""))
                    if lpr:
                        proofread_chain = [lpr]
            if local_gt_on and not proofread_chain and local_eng:
                proofread_chain = [local_eng]
        elif ai_mode == "hybrid":
            h_analysis = (payload.get("hybrid_analysis_engine") or "cloud").strip().lower()
            h_draft = (payload.get("hybrid_draft_engine") or "google_translate").strip().lower()
            if h_analysis == "local":
                analysis_chain = [e for e in (local_eng, exp1_eng, exp2_eng) if e]
            else:
                analysis_chain = [e for e in (exp1_eng, exp2_eng, local_eng) if e]

            if h_draft == "google_translate":
                translation_chain = [gt_eng] + [e for e in (local_eng, exp1_eng, exp2_eng) if e]
            elif h_draft == "local":
                translation_chain = [e for e in (local_eng, exp1_eng, exp2_eng, gt_eng) if e]
            else:
                translation_chain = [e for e in (exp1_eng, exp2_eng, local_eng, gt_eng) if e]

            if payload.get("hybrid_pr_enabled"):
                h_pr_src = (payload.get("hybrid_pr_source") or "cloud").strip().lower()
                if h_pr_src == "local" and local_eng:
                    proofread_chain = [local_eng]
                elif h_pr_src == "both":
                    proofread_chain = [e for e in (local_eng, exp1_eng, exp2_eng) if e]
                    env["AQUARIUS_PR_INCLUDE_LOCAL"] = "1"
                elif h_pr_src == "custom":
                    hpr = _mk("Nauczyciel Custom", payload.get("hybrid_pr_model"), payload.get("hybrid_pr_url"), payload.get("hybrid_pr_key"))
                    proofread_chain = [e for e in (hpr, exp1_eng, exp2_eng, local_eng) if e]
                else:
                    proofread_chain = [e for e in (exp1_eng, exp2_eng, local_eng) if e]
        else:
            analysis_chain = cloud_non_gt or cloud_slots or [gt_eng]
            translation_chain = cloud_slots or [gt_eng]
            if payload.get("cloud_pr_enabled"):
                c_pr_src = (payload.get("cloud_pr_source") or "cascade").strip().lower()
                if c_pr_src == "slot2" and len(cloud_non_gt) >= 2:
                    proofread_chain = [cloud_non_gt[1], cloud_non_gt[0]] + cloud_non_gt[2:]
                elif c_pr_src == "custom":
                    cpr = _mk("Nauczyciel Cloud", payload.get("cloud_pr_model"), payload.get("cloud_pr_url"), payload.get("cloud_pr_key"))
                    proofread_chain = [e for e in (cpr,) if e] + cloud_non_gt
                else:
                    proofread_chain = list(cloud_non_gt)

        env["AQUARIUS_AI_MODE"] = ai_mode
        env["AQUARIUS_MODEL_ID"] = (payload.get("model_id") or "").strip()
        env["AQUARIUS_API_URL"] = (payload.get("api_url") or "").strip()
        env["AQUARIUS_API_KEY"] = (payload.get("api_key") or "local").strip()

        env["AQUARIUS_USE_EXPERT"] = "1" if ai_mode != "local" else "0"
        env["AQUARIUS_EXPERT_MODEL_ID"] = (payload.get("expert_model_id") or "").strip()
        env["AQUARIUS_EXPERT_API_URL"] = (payload.get("expert_api_url") or "").strip()
        env["AQUARIUS_EXPERT_API_KEY"] = (payload.get("expert_api_key") or "").strip()

        env["AQUARIUS_USE_EXPERT2"] = "1" if payload.get("use_expert2") else "0"
        env["AQUARIUS_EXPERT2_ROLE"] = "fallback"
        env["AQUARIUS_EXPERT2_MODEL_ID"] = (payload.get("expert2_model_id") or "").strip()
        env["AQUARIUS_EXPERT2_API_URL"] = (payload.get("expert2_api_url") or "").strip()
        env["AQUARIUS_EXPERT2_API_KEY"] = (payload.get("expert2_api_key") or "").strip()

        env["AQUARIUS_USE_HYBRID_GT"] = "1" if payload.get("use_hybrid_gt") else "0"
        env["AQUARIUS_HYBRID_GT_ROLE"] = (payload.get("hybrid_gt_role") or "fallback").strip()

        proofread_only = bool(payload.get("proofread_only", False))
        env["AQUARIUS_PROOFREAD_ONLY"] = "1" if proofread_only else "0"
        if proofread_only:
            raw_pr_list = payload.get("pr_only_engines") or []
            proofread_chain = []
            has_local_pr = False
            for idx_p, item in enumerate(raw_pr_list, start=1):
                if not isinstance(item, dict):
                    continue
                u_c = (item.get("url") or "").strip()
                m_c = (item.get("model") or "").strip()
                is_loc_c = u_c.lower().startswith("http://")
                pr_mode_sel = (payload.get("pr_only_mode") or "cloud").strip().lower()
                if pr_mode_sel == "local" and not is_loc_c:
                    continue
                if pr_mode_sel == "cloud" and is_loc_c:
                    continue
                k_c = (item.get("key") or "").strip() or ("local" if is_loc_c else "")
                lbl = f"Korekta #{idx_p} (Local)" if is_loc_c else f"Korekta #{idx_p}"
                eng = _mk(lbl, m_c, u_c, k_c)
                if eng:
                    if is_loc_c:
                        has_local_pr = True
                    proofread_chain.append(eng)
            if has_local_pr:
                env["AQUARIUS_PR_INCLUDE_LOCAL"] = "1"
            analysis_chain = list(proofread_chain)
            env["AQUARIUS_LOCAL_PARALLEL_GPU"] = "1" if payload.get("pr_only_parallel_gpu") else "0"
        else:
            env["AQUARIUS_LOCAL_PARALLEL_GPU"] = "1" if payload.get("local_parallel_gpu") else "0"

        env["AQUARIUS_ANALYSIS_CHAIN_JSON"] = json.dumps(analysis_chain, ensure_ascii=False)
        env["AQUARIUS_TRANSLATION_CHAIN_JSON"] = json.dumps(translation_chain, ensure_ascii=False)
        env["AQUARIUS_PROOFREAD_CHAIN_JSON"] = json.dumps(proofread_chain, ensure_ascii=False)
        env["AQUARIUS_PROOFREAD_MODE"] = "off" if not proofread_chain else ("local" if proofread_chain[0]["api_url"].lower().startswith("http://") else "cloud")

        env["AQUARIUS_CLOUD_SLOTS_JSON"] = json.dumps(raw_slots, ensure_ascii=False)
        env["AQUARIUS_LOG_RETENTION_DAYS"] = str(log_retention_days)
        env["AQUARIUS_TRANSLATE_TITLE"] = "1" if translate_title else "0"
        env["AQUARIUS_SCIENTIFIC_MODE"] = "1" if payload.get("scientific_mode") else "0"
        env["AQUARIUS_NUMBER_TOC"] = "1" if payload.get("number_toc") else "0"
        # v1.7.9c: Google Cloud Translation — rezerwa przy blokadzie darmowego GT (klucz zostaje lokalnie)
        _gct_key = payload.get("gct_api_key")
        if _gct_key is None:
            _gct_key = self._cfg.get("gct_api_key", "")
        env["AQUARIUS_GCT_API_KEY"] = (_gct_key or "").strip()
        _gct_lim = payload.get("gct_month_limit")
        if _gct_lim is None:
            _gct_lim = self._cfg.get("gct_month_limit", 480000)
        try:
            env["AQUARIUS_GCT_MONTH_LIMIT"] = str(max(0, int(_gct_lim)))
        except (TypeError, ValueError):
            env["AQUARIUS_GCT_MONTH_LIMIT"] = "480000"
        env["AQUARIUS_DISABLE_REASONING"] = "1" if payload.get("disable_reasoning", True) else "0"
        _prof = str(payload.get("run_profile") or (self._cfg.get("mode_profiles") or {}).get(ai_mode, "std") or "std").strip().lower()
        env["AQUARIUS_PROFILE"] = _prof if _prof in ("eco", "std", "premium") else "std"
        # v1.7.9w: Tylko lokalny + szkic GT — rezerwa GCT: EKO nigdy, STANDARD za zgodą, PREMIUM tak
        env["AQUARIUS_LOCAL_GT_DRAFT"] = "1" if local_gt_on else "0"
        if ai_mode == "local":
            _allow = env["AQUARIUS_PROFILE"] == "premium" or (env["AQUARIUS_PROFILE"] == "std" and bool(payload.get("local_gt_reserve")))
            env["AQUARIUS_GCT_ALLOW"] = "1" if (local_gt_on and _allow) else "0"
        else:
            env["AQUARIUS_GCT_ALLOW"] = "1"
        env["AQUARIUS_FIX_DEDUPE"] = "1" if payload.get("fix_dedupe", True) else "0"
        env["AQUARIUS_FIX_TOC"] = "1" if payload.get("fix_toc", True) else "0"
        env["AQUARIUS_FIX_SPURIOUS_LATEX"] = "1" if payload.get("fix_spurious_latex", True) else "0"
        env["AQUARIUS_DEBUG_IMG_CAPTIONS"] = "0" if payload.get("fix_hide_img_caps", True) else "1"
        env["AQUARIUS_FIX_STRIP_HEADERS"] = "1" if payload.get("fix_strip_headers", True) else "0"
        env["AQUARIUS_REBUILD_TRANSLATE_TOC"] = "1" if payload.get("rebuild_translate_toc", False) else "0"
        env["AQUARIUS_REBUILD_HEAL"] = "1" if payload.get("rebuild_heal", False) else "0"
        env["AQUARIUS_TERM_GUARDIAN"] = "1" if payload.get("term_guardian", True) else "0"
        env["AQUARIUS_DYNAMIC_GLOSSARY_AI"] = "1" if payload.get("dynamic_glossary_ai", True) else "0"
        env["AQUARIUS_AI_IMAGE_CAPTIONING"] = "1" if payload.get("ai_image_captioning", True) else "0"
        env["AQUARIUS_VISION_AUDIT"] = "1" if payload.get("vision_audit", True) else "0"
        _v_ctrl = str(payload.get("vision_audit_control") or self._cfg.get("vision_audit_control", "auto") or "auto").strip().lower()
        env["AQUARIUS_VISION_AUDIT_CONTROL"] = "manual" if _v_ctrl == "manual" else "auto"
        _img_ocr = str(payload.get("image_ocr_engine", self._cfg.get("image_ocr_engine", "off")) or "off").strip().lower()
        _img_ocr = _img_ocr if _img_ocr in ("rapidocr", "aiocr") else "off"
        env["AQUARIUS_IMAGE_OCR"] = _img_ocr
        env["AQUARIUS_TRANSLATE_IMAGE_LABELS"] = "0" if _img_ocr == "off" else "1"
        env["AQUARIUS_AUTOPILOT"] = "1" if payload.get("autopilot", self._cfg.get("autopilot", True)) else "0"
        _aiocr_dir = str(payload.get("aiocr_dir") or self._cfg.get("aiocr_dir") or "").strip()
        if _aiocr_dir:
            env["AQUARIUS_AIOCR_DIR"] = _aiocr_dir
        _eyes = str(self._cfg.get("aiocr_vision_model") or "").strip()
        if _eyes:  # empty = the default of AIOCR's own set
            env["AQUARIUS_AIOCR_VISION_MODEL"] = _eyes
        env["AQUARIUS_VISION_AUDIT_CONFIRM"] = "1"
        env["AQUARIUS_GLOSSARY_DIR"] = GLOSSARY_DIR
        env["AQUARIUS_GLOSSARY_PROFILE"] = (payload.get("glossary_profile") or self._cfg.get("glossary_profile", "default") or "default").strip()
        env["AQUARIUS_FONT_FAMILY"] = str(payload.get("book_font_family") or self._cfg.get("book_font_family", "georgia") or "georgia").strip().lower()
        env["AQUARIUS_FONT_SIZE"] = str(payload.get("book_font_size") if payload.get("book_font_size") is not None else self._cfg.get("book_font_size", 11.5))
        env["AQUARIUS_HEADING_SIZE"] = str(payload.get("book_heading_size") if payload.get("book_heading_size") is not None else self._cfg.get("book_heading_size", 15.0))
        env["AQUARIUS_HEADING_BOLD"] = "1" if payload.get("book_heading_bold", self._cfg.get("book_heading_bold", True)) else "0"
        env["AQUARIUS_HEADING_UNDERLINE"] = "1" if payload.get("book_heading_underline", self._cfg.get("book_heading_underline", False)) else "0"
        if payload.get("rebuild_only") and payload.get("rebuild_translate_toc"):
            pr_mode_sel = (payload.get("pr_only_mode") or "cloud").strip().lower()
            toc_pr_chain = []
            for idx_p, item in enumerate(payload.get("pr_only_engines") or [], start=1):
                if not isinstance(item, dict):
                    continue
                u_c = (item.get("url") or "").strip()
                m_c = (item.get("model") or "").strip()
                is_loc_c = u_c.lower().startswith("http://")
                if pr_mode_sel == "local" and not is_loc_c:
                    continue
                if pr_mode_sel == "cloud" and is_loc_c:
                    continue
                k_c = (item.get("key") or "").strip() or ("local" if is_loc_c else "")
                eng = _mk(f"TOC #{idx_p}", m_c, u_c, k_c)
                if eng:
                    toc_pr_chain.append(eng)
            if toc_pr_chain:
                env["AQUARIUS_ANALYSIS_CHAIN_JSON"] = json.dumps(toc_pr_chain + analysis_chain, ensure_ascii=False)
        try:
            temp_val = max(0.0, min(1.0, float(payload.get("ai_temperature", 0.2))))
        except (TypeError, ValueError):
            temp_val = 0.2
        env["AQUARIUS_TEMPERATURE"] = f"{temp_val:.2f}"
        if self._custom_glossary_path and os.path.isfile(self._custom_glossary_path):
            env["AQUARIUS_CUSTOM_GLOSSARY_FILE"] = self._custom_glossary_path
        if self._custom_cover_path and os.path.isfile(self._custom_cover_path):
            env["AQUARIUS_CUSTOM_COVER_PATH"] = self._custom_cover_path
        else:
            env.pop("AQUARIUS_CUSTOM_COVER_PATH", None)
        if payload.get("rebuild_only") and self._rebuild_backup_dir and os.path.isdir(self._rebuild_backup_dir):
            env["AQUARIUS_REBUILD_BACKUP_DIR"] = self._rebuild_backup_dir
        else:
            env.pop("AQUARIUS_REBUILD_BACKUP_DIR", None)
        return env

    def scan_glossary(self, payload: dict):
        if not self._pdf_queue:
            return {"error": load_ui_strings(self._lang)["warn_no_file"]}
        self._cfg["auto_scan_glossary"] = True
        self._cfg["glossary_prompt_shown"] = True
        save_config(self._cfg)

        target_lang = payload.get("target_lang", "pl")
        env = self._build_env_from_payload(payload)
        pdf_path = self._pdf_queue[0]
        self._stopped_by_user = False
        self._js("setRunning(true);")

        def run_scan():
            try:
                cmd = [sys.executable, TRANSLATOR, pdf_path, target_lang, "--scan-glossary"]
                creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, encoding="utf-8", errors="replace",
                    env=env, bufsize=1, creationflags=creation_flags,
                )
                self._process = proc
                if proc.stdout is not None:
                    for line in proc.stdout:
                        self._js(f"appendLog({json.dumps(line)})")
                proc.wait()
            except Exception as e:
                err_msg = f'\nERROR: {e}\n'
                self._js(f'appendLog({json.dumps(err_msg)})')
            finally:
                self._process = None
                self._js("reloadGlossary(); setRunning(false);")

        threading.Thread(target=run_scan, daemon=True).start()
        return {"ok": True}

    def _pick_folder(self):
        dlg_type = getattr(webview, "FOLDER_DIALOG", None) or webview.FileDialog.FOLDER
        result = self._window.create_file_dialog(dlg_type)
        return result[0] if result else ""

    def browse_export_dir(self):
        chosen = self._pick_folder()
        if chosen:
            self._cfg["export_dir"] = chosen
            save_config(self._cfg)
            return chosen
        return ""

    def clear_export_dir(self):
        self._cfg["export_dir"] = ""
        save_config(self._cfg)
        return ""

    def open_export_dir(self):
        path = self._cfg.get("export_dir", "").strip()
        if path and os.path.isdir(path):
            self._open_folder_native(path)

    def set_log_retention(self, days: int):
        try:
            self._cfg["log_retention_days"] = max(0, int(days))
        except Exception:
            self._cfg["log_retention_days"] = 7
        save_config(self._cfg)
        return {"ok": True}

    def clear_logs_now(self):
        logs_dir = os.path.join(SCRIPT_DIR, "logs")
        removed = 0
        if os.path.isdir(logs_dir):
            for fname in os.listdir(logs_dir):
                fpath = os.path.join(logs_dir, fname)
                if os.path.isfile(fpath) and fname.lower().endswith((".txt", ".log")):
                    try:
                        os.remove(fpath)
                        removed += 1
                    except OSError:
                        pass
        return {"ok": True, "removed": removed}

    def set_translate_title(self, enabled: bool):
        self._cfg["translate_title"] = bool(enabled)
        save_config(self._cfg)
        return {"ok": True}

    def save_pr_engines(self, engines: list):
        cleaned = []
        for item in (engines or []):
            if not isinstance(item, dict):
                continue
            cleaned.append({
                "preset": str(item.get("preset") or "custom").strip(),
                "model": str(item.get("model") or "").strip(),
                "url": str(item.get("url") or "").strip(),
                "key": str(item.get("key") or "").strip(),
            })
        self._cfg["pr_only_engines"] = cleaned
        save_config(self._cfg)
        return {"ok": True}

    def save_provider_key(self, preset_key: str, api_key: str):
        if not preset_key or preset_key == "google_translate":
            return {"ok": True}
        keys = self._cfg.get("provider_keys")
        if not isinstance(keys, dict):
            keys = {}
        keys[preset_key] = (api_key or "").strip()
        self._cfg["provider_keys"] = keys
        save_config(self._cfg)
        return {"ok": True}

    def _copy_results_to(self, target_dir: str):
        output_dir = os.path.join(SCRIPT_DIR, "pdf_out")
        if not os.path.isdir(output_dir):
            return {"error": load_ui_strings(self._lang)["msg_no_results"]}
        os.makedirs(target_dir, exist_ok=True)
        copied = []
        for fname in os.listdir(output_dir):
            if fname.lower().endswith((".pdf", ".epub")):
                shutil.copy2(os.path.join(output_dir, fname), os.path.join(target_dir, fname))
                copied.append(fname)
        if not copied:
            return {"error": load_ui_strings(self._lang)["msg_no_results"]}
        return {"ok": True, "path": target_dir, "copied": copied}

    def save_results(self):
        target_dir = self._cfg.get("export_dir", "").strip()
        if not target_dir:
            chosen = self._pick_folder()
            if not chosen:
                return {"cancelled": True}
            self._cfg["export_dir"] = chosen
            save_config(self._cfg)
            target_dir = chosen
        res = self._copy_results_to(target_dir)
        res["export_dir"] = target_dir
        return res

    def save_results_as(self):
        chosen = self._pick_folder()
        if not chosen:
            return {"cancelled": True}
        return self._copy_results_to(chosen)

    def browse_file(self, default_lang: str = ""):
        dlg_type = getattr(webview, "OPEN_DIALOG", None) or webview.FileDialog.OPEN
        result = self._window.create_file_dialog(
            dlg_type, allow_multiple=True,
            file_types=("Books (*.pdf;*.epub)", "PDF Files (*.pdf)", "EPUB Files (*.epub)"),
        )
        if result:
            res = self._add_paths_to_queue(list(result), default_lang=default_lang, replace_when_idle=True)
            if res["added"]:
                if res["live_added"]:
                    total = res["total"]
                    start_pos = total - len(res["added"]) + 1
                    for offset, it in enumerate(res["added"]):
                        msg = f"➕ Dodano do aktywnej kolejki (pozycja {start_pos + offset}/{total}): {os.path.basename(it['path'])} [{it['lang'].upper()}]\n"
                        self._js(f"appendLog({json.dumps(msg)})")
                return res
        return ""

    def load_quickstart_sample(self, default_lang: str = ""):
        """Ładuje wbudowaną 3-stronicową próbkę PDF (tryb 'Szybki start' v2.0)."""
        from acx_core.quickstart import ensure_quickstart_sample

        sample_path = ensure_quickstart_sample()
        res = self._add_paths_to_queue([sample_path], default_lang=default_lang or "pl", replace_when_idle=True)
        if isinstance(res, dict):
            res["quickstart"] = True
            res["sample_path"] = sample_path
        return res
    def browse_custom_cover(self):
        dlg_type = getattr(webview, "OPEN_DIALOG", None) or webview.FileDialog.OPEN
        result = self._window.create_file_dialog(
            dlg_type, allow_multiple=False,
            file_types=("Images (*.png;*.jpg;*.jpeg;*.webp;*.bmp)", "All Files (*.*)"),
        )
        if result and len(result) > 0 and os.path.isfile(result[0]):
            picked = os.path.abspath(result[0])
            self._custom_cover_path = picked
            thumb_b64 = ""
            try:
                from PIL import Image, ImageOps
                img = ImageOps.exif_transpose(Image.open(picked)).convert("RGB")
                img.thumbnail((64, 90), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=85)
                thumb_b64 = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            except Exception:
                logger.debug("Failed to build custom cover thumbnail", exc_info=True)
            return {"ok": True, "name": os.path.basename(picked), "thumb": thumb_b64}
        return {}

    def clear_custom_cover(self):
        self._custom_cover_path = ""
        return {"ok": True}
    def swap_cover_only(self, prepend: bool = False):
        t = load_ui_strings(self._lang)
        if not self._pdf_queue:
            return {"error": t["warn_no_file"]}
        if not self._custom_cover_path or not os.path.isfile(self._custom_cover_path):
            return {"error": t.get("warn_no_cover", "Pick a cover image first!")}

        try:
            import zipfile
            from PIL import Image, ImageOps
            from pypdf import PdfReader, PdfWriter
            from pypdf.generic import NameObject, TextStringObject

            raw_img = ImageOps.exif_transpose(Image.open(self._custom_cover_path))
            if raw_img.mode in ("RGBA", "LA") or (raw_img.mode == "P" and "transparency" in raw_img.info):
                rgba = raw_img.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[3])
                rgb_img = bg
            else:
                rgb_img = raw_img.convert("RGB")

            a4_img = rgb_img.resize((1240, 1754), Image.Resampling.LANCZOS)
            pdf_buf = io.BytesIO()
            a4_img.save(pdf_buf, format="PDF", resolution=150.0)
            cover_pdf_bytes = pdf_buf.getvalue()

            png_buf = io.BytesIO()
            a4_img.save(png_buf, format="PNG")
            cover_png_bytes = png_buf.getvalue()

            jpg_buf = io.BytesIO()
            a4_img.save(jpg_buf, format="JPEG", quality=92)
            cover_jpg_bytes = jpg_buf.getvalue()

            def _swap_epub_cover(ep_path: str) -> bool:
                tmp_ep = ep_path + ".cov_tmp.epub"
                replaced = False
                with zipfile.ZipFile(ep_path, "r") as zin, zipfile.ZipFile(tmp_ep, "w") as zout:
                    names = zin.namelist()
                    cov_entry = next(
                        (n for n in names if n.lower().endswith(("images/cover.png", "images/cover.jpg", "images/cover.jpeg", "cover.png", "cover.jpg", "cover.jpeg"))),
                        None,
                    )
                    if not cov_entry:
                        return False
                    for item in zin.infolist():
                        if item.filename == "mimetype":
                            zout.writestr(item, zin.read(item.filename), compress_type=zipfile.ZIP_STORED)
                        elif item.filename == cov_entry:
                            new_bytes = cover_jpg_bytes if cov_entry.lower().endswith((".jpg", ".jpeg")) else cover_png_bytes
                            zout.writestr(item.filename, new_bytes, compress_type=zipfile.ZIP_DEFLATED)
                            replaced = True
                        else:
                            zout.writestr(item, zin.read(item.filename), compress_type=zipfile.ZIP_DEFLATED)
                if replaced:
                    os.replace(tmp_ep, ep_path)
                    return True
                if os.path.exists(tmp_ep):
                    os.remove(tmp_ep)
                return False

            updated: list[str] = []
            seen_epubs: set[str] = set()

            for book_path in self._pdf_queue:
                low_p = book_path.lower()
                if low_p.endswith(".pdf"):
                    cov_page = PdfReader(io.BytesIO(cover_pdf_bytes)).pages[0]
                    src_reader = PdfReader(book_path)
                    acx_sig = (src_reader.metadata or {}).get("/ACX_ID")
                    if acx_sig:
                        cov_page[NameObject("/ACX_ID")] = TextStringObject(str(acx_sig))

                    try:
                        writer = PdfWriter(clone_from=book_path)
                    except Exception:
                        writer = PdfWriter()
                        writer.append(book_path)

                    writer.insert_page(cov_page, index=0)
                    if not prepend and len(writer.pages) > 1:
                        del writer.pages[1]

                    tmp_pdf = book_path + ".cov_tmp.pdf"
                    with open(tmp_pdf, "wb") as f_out:
                        writer.write(f_out)
                    os.replace(tmp_pdf, book_path)
                    updated.append(os.path.basename(book_path))

                    sibling_epub = os.path.splitext(book_path)[0] + ".epub"
                    if os.path.isfile(sibling_epub) and sibling_epub.lower() not in seen_epubs:
                        seen_epubs.add(sibling_epub.lower())
                        if _swap_epub_cover(sibling_epub):
                            updated.append(os.path.basename(sibling_epub))

                elif low_p.endswith(".epub") and low_p not in seen_epubs:
                    seen_epubs.add(low_p)
                    if _swap_epub_cover(book_path):
                        updated.append(os.path.basename(book_path))

            if not updated:
                return {"error": t.get("warn_cover_no_slot", "No cover slot found inside this EPUB (use Quick Rebuild instead).")}
            return {"ok": True, "updated": updated}
        except Exception as e:
            return {"error": str(e)}
    def browse_rebuild_backup(self):
        dlg_type = getattr(webview, "FOLDER_DIALOG", None) or webview.FileDialog.FOLDER
        backup_root = os.path.join(SCRIPT_DIR, "backup")
        start_dir = backup_root if os.path.isdir(backup_root) else SCRIPT_DIR
        try:
            result = self._window.create_file_dialog(dlg_type, directory=start_dir)
        except TypeError:
            result = self._window.create_file_dialog(dlg_type)
        if result and len(result) > 0 and os.path.isdir(result[0]):
            picked = os.path.abspath(result[0])
            self._rebuild_backup_dir = picked
            return {"ok": True, "name": os.path.basename(picked.rstrip("\\/")), "path": picked}
        return {}

    def clear_rebuild_backup(self):
        self._rebuild_backup_dir = ""
        return {"ok": True}

    # ---- v1.7.9: wersje tłumaczeń w backup/ (HY_, RE_, RE1_, CO_…) przed startem ----
    _BOOK_PREFIX_RE = re.compile(r"^(?:(?:RE\d*_)?(?:LO|HY|CL|PR|CO)_)+", re.IGNORECASE)

    def _book_core(self, pdf_path: str, lang_upper: str) -> str:
        stem = os.path.splitext(os.path.basename(pdf_path))[0]
        stem = self._BOOK_PREFIX_RE.sub("", stem)
        stem = re.sub(rf"_{re.escape(lang_upper)}$", "", stem, flags=re.IGNORECASE)
        return re.sub(r'[\\/*?:"<>|]', "_", stem)

    def _scan_book_versions(self, core: str, lang_upper: str) -> list[dict]:
        backup_root = os.path.join(SCRIPT_DIR, "backup")
        out: list[dict] = []
        if not os.path.isdir(backup_root):
            return out
        pat = re.compile(
            rf"^((?:RE\d*_)?(?:(?:CO|PR)_)?(?:LO|HY|CL|PR|CO))_{re.escape(core)}_{re.escape(lang_upper)}(?:_{re.escape(lang_upper)})?$",
            re.IGNORECASE,
        )
        for dn in os.listdir(backup_root):
            full = os.path.join(backup_root, dn)
            m = pat.match(dn)
            if not m or not os.path.isdir(full):
                continue
            n_html = 0
            try:
                n_html = sum(1 for fn in os.listdir(full) if "_chunk_" in fn and fn.lower().endswith(".html"))
            except OSError:
                pass
            try:
                mt = os.path.getmtime(full)
            except OSError:
                mt = 0
            out.append({
                "name": dn, "path": full, "prefix": m.group(1).upper(), "chunks": n_html,
                "mtime": mt, "date": datetime.fromtimestamp(mt).strftime("%Y-%m-%d %H:%M") if mt else "",
            })
        out.sort(key=lambda d: d["mtime"], reverse=True)
        return out

    def check_existing_versions(self, target_lang: str, ai_mode: str, rebuild_only: bool = False):
        default_lang = (target_lang or "pl").strip().lower()
        mode = {"local": "LO", "hybrid": "HY", "cloud": "CL"}.get(ai_mode or "hybrid", "HY")
        out_dir = os.path.join(SCRIPT_DIR, "pdf_out")
        books = []
        with self._queue_lock:
            items = list(self._queue_items) if self._queue_items else [
                {"id": f"legacy_{i}", "path": f, "lang": default_lang}
                for i, f in enumerate(self._pdf_queue)
            ]
        for it in items:
            f = it["path"]
            item_lang = (it.get("lang") or default_lang).strip().lower()
            if item_lang not in LANGUAGES_DISPLAY:
                item_lang = default_lang
            lang_upper = item_lang.upper()
            core = self._book_core(f, lang_upper)
            resume = False
            pf = os.path.join(out_dir, f"{core}_{lang_upper}_progress.json")
            try:
                if os.path.isfile(pf):
                    with open(pf, "r", encoding="utf-8") as fh:
                        resume = bool((json.load(fh) or {}).get("completed"))
            except Exception:
                resume = False
            books.append({
                "item_id": it.get("id") or f"{f}|{item_lang}",
                "file": f,
                "lang": item_lang,
                "lang_upper": lang_upper,
                "name": f"{os.path.basename(f)} [{lang_upper}]",
                "core": core,
                "resume": resume,
                # korekty (CO_/PR_) mają inne pliki robocze — przy zwykłym tłumaczeniu nie proponujemy kontynuacji z nich
                "versions": [
                    v for v in self._scan_book_versions(core, lang_upper)
                    if rebuild_only or not re.match(r"^(?:RE\d*_)?(?:CO|PR)", v["prefix"])
                ],
                "same_mode_name": f"{mode}_{core}_{lang_upper}",
                "manual_backup": bool(rebuild_only and self._rebuild_backup_dir),
            })
        return {"books": books}

    def browse_backup_dir(self):
        dlg_type = getattr(webview, "FOLDER_DIALOG", None) or webview.FileDialog.FOLDER
        backup_root = os.path.join(SCRIPT_DIR, "backup")
        start_dir = backup_root if os.path.isdir(backup_root) else SCRIPT_DIR
        try:
            result = self._window.create_file_dialog(dlg_type, directory=start_dir)
        except TypeError:
            result = self._window.create_file_dialog(dlg_type)
        if result and len(result) > 0 and os.path.isdir(result[0]):
            picked = os.path.abspath(result[0])
            return {"ok": True, "name": os.path.basename(picked.rstrip("\\/")), "path": picked}
        return {}

    def _apply_version_plan(self, pdf_path: str, plan: dict, env: dict, lang_upper: str) -> dict:
        """Wykonuje wybór z okna wersji tuż przed startem książki; zwraca env dla tej książki."""
        env_f = dict(env)
        env_f.pop("AQUARIUS_BACKUP_TARGET_DIR", None)
        plan = plan or {}
        plan_lang = (plan.get("lang") or "").strip().upper()
        if plan_lang and plan_lang != lang_upper:
            return env_f
        act = plan.get("action") or ""
        path = plan.get("path") or ""
        out_dir = os.path.join(SCRIPT_DIR, "pdf_out")
        if act in ("resume_backup", "rebuild_source") and path:
            bname = os.path.basename(path.rstrip("\\/"))
            m_blang = re.search(r"_([A-Z]{2})(?:\s+—\s+kopia\s+\d+)?$", bname)
            if m_blang and m_blang.group(1) != lang_upper:
                _warn_tpl = {
                    "pl": f"⚠️ Pominięto backup „{bname}” — inny język ({m_blang.group(1)}) niż bieżąca książka ({lang_upper}). Start od zera.",
                    "en": f"⚠️ Skipped backup '{bname}' — different language ({m_blang.group(1)}) than current book ({lang_upper}). Starting fresh.",
                    "ru": f"⚠️ Пропущен бэкап «{bname}» — другой язык ({m_blang.group(1)}), а не текущей книги ({lang_upper}). Старт с нуля.",
                    "zh": f"⚠️ 已跳过备份「{bname}」— 语言（{m_blang.group(1)}）与当前书籍（{lang_upper}）不符，将从头开始。",
                }
                _ui_l = getattr(self, "_lang", "en")
                warn_msg = _warn_tpl.get(_ui_l, _warn_tpl["en"])
                self._js(f"appendLog({json.dumps(warn_msg + chr(10))})")
                return env_f
        if act == "rebuild_source" and path and os.path.isdir(path):
            env_f["AQUARIUS_REBUILD_BACKUP_DIR"] = path
            _rb_lbl = {
                "pl": f"📦 Źródło przebudowy: {os.path.basename(path)}",
                "en": f"📦 Rebuild source: {os.path.basename(path)}",
                "ru": f"📦 Источник пересборки: {os.path.basename(path)}",
                "zh": f"📦 重建来源：{os.path.basename(path)}",
            }.get(getattr(self, "_lang", "en"), f"📦 Rebuild source: {os.path.basename(path)}")
            self._js(f"appendLog({json.dumps(_rb_lbl + chr(10))})")
        elif act == "resume_backup" and path and os.path.isdir(path):
            try:
                import importlib.util as _ilu
                spec = _ilu.spec_from_file_location("analiza_backup", os.path.join(SCRIPT_DIR, "analiza_backup.py"))
                ab_mod = _ilu.module_from_spec(spec)
                spec.loader.exec_module(ab_mod)
                res = ab_mod.restore_backup_to_pdf_out(path, out_dir)
                _res_tpl = {
                    "pl": f"📦 Kontynuacja z backupu {os.path.basename(path)}: {res.get('message', '')}",
                    "en": f"📦 Resuming from backup {os.path.basename(path)}: {res.get('message', '')}",
                    "ru": f"📦 Продолжение из бэкапа {os.path.basename(path)}: {res.get('message', '')}",
                    "zh": f"📦 从备份继续 {os.path.basename(path)}：{res.get('message', '')}",
                }
                msg = _res_tpl.get(getattr(self, "_lang", "en"), _res_tpl["en"])
            except Exception as e:
                _err_tpl = {
                    "pl": f"⚠️ Nie udało się przywrócić backupu {os.path.basename(path)}: {e}",
                    "en": f"⚠️ Failed to restore backup {os.path.basename(path)}: {e}",
                    "ru": f"⚠️ Не удалось восстановить бэкап {os.path.basename(path)}: {e}",
                    "zh": f"⚠️ 无法恢复备份 {os.path.basename(path)}：{e}",
                }
                msg = _err_tpl.get(getattr(self, "_lang", "en"), _err_tpl["en"])
            env_f["AQUARIUS_BACKUP_TARGET_DIR"] = path
            self._js(f"appendLog({json.dumps(msg + chr(10))})")
        elif act == "keep_old":
            core = self._book_core(pdf_path, lang_upper)
            name = (plan or {}).get("same_mode_name") or ""
            src = os.path.join(SCRIPT_DIR, "backup", name) if name else ""
            notes = []
            if src and os.path.isdir(src):
                n = 1
                while os.path.exists(f"{src} — kopia {n}"):
                    n += 1
                try:
                    os.rename(src, f"{src} — kopia {n}")
                    notes.append(f"backup → „{os.path.basename(src)} — kopia {n}”")
                except OSError as e:
                    notes.append(f"backup: {e}")
                pref = name.split("_", 1)[0]
                if os.path.isdir(out_dir):
                    for fn in os.listdir(out_dir):
                        low = fn.lower()
                        if low.endswith((".pdf", ".epub", ".html")) and fn.startswith(f"{pref}_{core}_{lang_upper}"):
                            stem, ext = os.path.splitext(fn)
                            try:
                                os.rename(os.path.join(out_dir, fn), os.path.join(out_dir, f"{stem} (kopia {n}){ext}"))
                                notes.append(f"{fn} → (kopia {n})")
                            except OSError:
                                pass
            if notes:
                self._js(f"appendLog({json.dumps('🗂️ Zachowano poprzednie tłumaczenie: ' + '; '.join(notes) + chr(10))})")
        return env_f

    def handle_dropped_files(self, paths: list):
        cur_lang = self._cfg.get("target_lang", "pl")
        if self._window:
            try:
                js_lang = self._window.evaluate_js("document.getElementById('target-lang')?.value || ''")
                if js_lang and str(js_lang).strip().lower() in LANGUAGES_DISPLAY:
                    cur_lang = str(js_lang).strip().lower()
            except Exception:
                logger.debug("Failed to read target language from UI", exc_info=True)
        res = self._add_paths_to_queue(paths, default_lang=cur_lang, replace_when_idle=True, allow_same_file_diff_lang=False)
        if res["added"]:
            if res["live_added"]:
                total = res["total"]
                start_pos = total - len(res["added"]) + 1
                for offset, it in enumerate(res["added"]):
                    auto_note = " (auto z folderu)" if it.get("auto_lang") else ""
                    msg = f"➕ Dodano do aktywnej kolejki (pozycja {start_pos + offset}/{total}): {os.path.basename(it['path'])} [{it['lang'].upper()}]{auto_note}\n"
                    self._js(f"appendLog({json.dumps(msg)})")
                self._js(
                    f"onLiveQueueAdded({json.dumps(res['label'])}, {json.dumps(res['added_ids'])}, "
                    f"{int(res['done'])}, {int(res['total'])}, {json.dumps(bool(res['has_multi']))}, true)"
                )
            else:
                self._js(
                    f"onLiveQueueAdded({json.dumps(res['label'])}, {json.dumps(res['added_ids'])}, "
                    f"0, {int(res['total'])}, {json.dumps(bool(res['has_multi']))}, false)"
                )
        elif self._expand_book_paths(paths):
            # Wszystkie upuszczone pary (plik, język) były już w kolejce — otwórz okno kolejki, żeby użytkownik mógł zmienić język
            self._js("openQueueModal()")
        else:
            t = load_ui_strings(self._lang)
            self._js(f"alert({json.dumps(t['warn_bad_file'])})")

    def stop_translation(self):
        if self._process is not None:
            self._stopped_by_user = True
            kill_process_tree(self._process)

    def start_translation(self, payload: dict):
        t = load_ui_strings(self._lang)
        if not self._pdf_queue:
            return {"error": t["warn_no_file"]}
        if payload.get("send_email") and not payload.get("email", "").strip():
            return {"error": t["warn_no_email"]}

        chunk_size = max(1, min(10, int(payload.get("chunk_size", 5) or 5)))
        translate_from_p1 = bool(payload.get("translate_from_p1", False))
        use_glossary = bool(payload.get("use_glossary", True))
        auto_glossary = bool(payload.get("auto_update_glossary", True))

        if payload.get("auto_scan_choice") is not None:
            self._cfg["glossary_prompt_shown"] = True
            self._cfg["auto_scan_glossary"] = bool(payload.get("auto_scan_choice"))

        if use_glossary:
            entries_in = payload.get("glossary_entries")
            if isinstance(entries_in, list) and any(
                (e.get("original") or "").strip()
                or ((e.get("translation") or "").strip() and (e.get("human_edit") or "").strip())
                for e in entries_in
            ):
                self.save_glossary_entries(entries_in, payload.get("target_lang", "pl"))
            elif payload.get("glossary_text", "").strip():
                self.save_glossary(payload["glossary_text"], payload.get("target_lang", "pl"))

        ai_mode = payload.get("ai_mode", "hybrid")
        if ai_mode not in ("local", "cloud", "hybrid"):
            ai_mode = "hybrid"
        try:
            raw_ret = payload.get("log_retention_days")
            log_retention_days = 7 if raw_ret is None else max(0, int(raw_ret))
        except (TypeError, ValueError):
            log_retention_days = 7
        translate_title = bool(payload.get("translate_title", True))

        slots = payload.get("cloud_slots") or []
        s1 = slots[0] if len(slots) > 0 else {}
        s2 = slots[1] if len(slots) > 1 else {}
        s3 = slots[2] if len(slots) > 2 else {}

        cleaned_pr_engines = []
        if payload.get("proofread_only") and isinstance(payload.get("pr_only_engines"), list):
            for item in payload["pr_only_engines"]:
                if not isinstance(item, dict):
                    continue
                cleaned_pr_engines.append({
                    "preset": str(item.get("preset") or "custom").strip(),
                    "model": str(item.get("model") or "").strip(),
                    "url": str(item.get("url") or "").strip(),
                    "key": str(item.get("key") or "").strip(),
                })
        else:
            cleaned_pr_engines = self._cfg.get("pr_only_engines", [])

        self._cfg.update({
            "target_lang": payload.get("target_lang", "pl"),
            "chunk_size": chunk_size,
            "translate_from_p1": translate_from_p1,
            "scientific_mode": bool(payload.get("scientific_mode", False)),
            "number_toc": bool(payload.get("number_toc", False)),
            "disable_reasoning": bool(payload.get("disable_reasoning", True)),
            "ai_temperature": max(0.0, min(1.0, float(payload.get("ai_temperature", 0.2) or 0.0))),
            "fix_dedupe": bool(payload.get("fix_dedupe", True)),
            "fix_toc": bool(payload.get("fix_toc", True)),
            "fix_spurious_latex": bool(payload.get("fix_spurious_latex", True)),
            "fix_hide_img_caps": bool(payload.get("fix_hide_img_caps", True)),
            "fix_strip_headers": bool(payload.get("fix_strip_headers", True)),
            "rebuild_translate_toc": bool(payload.get("rebuild_translate_toc", False)),
            "rebuild_heal": bool(payload.get("rebuild_heal", False)),
            "term_guardian": bool(payload.get("term_guardian", True)),
            "dynamic_glossary_ai": bool(payload.get("dynamic_glossary_ai", True)),
            "ai_image_captioning": bool(payload.get("ai_image_captioning", True)),
            "vision_audit": bool(payload.get("vision_audit", True)),
            "vision_audit_control": (
                "manual"
                if str(payload.get("vision_audit_control") or self._cfg.get("vision_audit_control", "auto")).strip().lower() == "manual"
                else "auto"
            ),
            "ui_scale": (
                str(payload.get("ui_scale") or self._cfg.get("ui_scale", "auto")).strip().lower()
                if str(payload.get("ui_scale") or self._cfg.get("ui_scale", "auto")).strip().lower() in ("auto", "85", "90", "95", "100", "110")
                else "auto"
            ),
            "image_ocr_engine": (str(payload.get("image_ocr_engine") or "off").strip().lower()
                                 if str(payload.get("image_ocr_engine") or "off").strip().lower() in ("rapidocr", "aiocr") else "off"),
            "glossary_profile": (payload.get("glossary_profile") or self._cfg.get("glossary_profile", "default") or "default").strip(),
            "pr_tab_mode": (payload.get("pr_tab_mode") or self._cfg.get("pr_tab_mode", "repair") or "repair").strip(),
            "book_font_family": str(payload.get("book_font_family") or self._cfg.get("book_font_family", "georgia") or "georgia").strip().lower(),
            "book_font_size": round(max(8.5, min(22.0, float(payload.get("book_font_size") or self._cfg.get("book_font_size", 11.5)))), 1),
            "book_heading_size": round(max(11.0, min(28.0, float(payload.get("book_heading_size") or self._cfg.get("book_heading_size", 15.0)))), 1),
            "book_heading_bold": bool(payload.get("book_heading_bold", self._cfg.get("book_heading_bold", True))),
            "book_heading_underline": bool(payload.get("book_heading_underline", self._cfg.get("book_heading_underline", False))),
            "pr_only_mode": (payload.get("pr_only_mode") or self._cfg.get("pr_only_mode", "cloud") or "cloud").strip(),
            "pr_only_model": (payload.get("pr_only_model") or self._cfg.get("pr_only_model", "") or "").strip(),
            "pr_only_url": (payload.get("pr_only_url") or self._cfg.get("pr_only_url", "") or "").strip(),
            "pr_only_key": (payload.get("pr_only_key") or self._cfg.get("pr_only_key", "") or "").strip(),
            "pr_only_parallel_gpu": bool(payload.get("pr_only_parallel_gpu", self._cfg.get("pr_only_parallel_gpu", False))),
            "pr_only_engines": cleaned_pr_engines,
            "use_glossary": use_glossary,
            "auto_update_glossary": auto_glossary,
            "model_id": (payload.get("model_id") or "").strip(),
            "api_url": (payload.get("api_url") or "").strip(),
            "api_key": (payload.get("api_key") or "local").strip(),
            "ai_mode": ai_mode,
            "use_expert": ai_mode != "local",
            "expert_model_id": (payload.get("expert_model_id") or "").strip(),
            "expert_api_url": (payload.get("expert_api_url") or "").strip(),
            "expert_api_key": (payload.get("expert_api_key") or "").strip(),
            "use_expert2": bool(payload.get("use_expert2", False)),
            "expert2_role": (payload.get("expert2_role") or "fallback").strip(),
            "expert2_model_id": (payload.get("expert2_model_id") or "").strip(),
            "expert2_api_url": (payload.get("expert2_api_url") or "").strip(),
            "expert2_api_key": (payload.get("expert2_api_key") or "").strip(),
            "use_hybrid_gt": bool(payload.get("use_hybrid_gt", False)),
            "gct_api_key": (payload.get("gct_api_key") if payload.get("gct_api_key") is not None else self._cfg.get("gct_api_key", "") or "").strip(),
            "gct_month_limit": max(0, int(payload.get("gct_month_limit") if payload.get("gct_month_limit") is not None else self._cfg.get("gct_month_limit", 480000) or 0)),
            "hybrid_gt_role": (payload.get("hybrid_gt_role") or "fallback").strip(),
            "local_parallel_gpu": bool(payload.get("local_parallel_gpu", False)),
            "local_gt_draft": bool(payload.get("local_gt_draft", False)),
            "local_gt_reserve": bool(payload.get("local_gt_reserve", False)),
            "local_pr_enabled": bool(payload.get("local_pr_enabled", False)),
            "local_pr_source": (payload.get("local_pr_source") or "same").strip(),
            "local_pr_model": (payload.get("local_pr_model") or "").strip(),
            "local_pr_url": (payload.get("local_pr_url") or "").strip(),
            "local_pr_key": (payload.get("local_pr_key") or "").strip(),
            "hybrid_analysis_engine": (payload.get("hybrid_analysis_engine") or "cloud").strip(),
            "hybrid_draft_engine": (payload.get("hybrid_draft_engine") or "google_translate").strip(),
            "hybrid_pr_enabled": bool(payload.get("hybrid_pr_enabled", True)),
            "hybrid_pr_source": (payload.get("hybrid_pr_source") or "cloud").strip(),
            "hybrid_pr_model": (payload.get("hybrid_pr_model") or "").strip(),
            "hybrid_pr_url": (payload.get("hybrid_pr_url") or "").strip(),
            "hybrid_pr_key": (payload.get("hybrid_pr_key") or "").strip(),
            "cloud_pr_enabled": bool(payload.get("cloud_pr_enabled", True)),
            "cloud_pr_source": (payload.get("cloud_pr_source") or "cascade").strip(),
            "cloud_pr_model": (payload.get("cloud_pr_model") or "").strip(),
            "cloud_pr_url": (payload.get("cloud_pr_url") or "").strip(),
            "cloud_pr_key": (payload.get("cloud_pr_key") or "").strip(),
            "cloud_slot1_model": (s1.get("model_id") or "").strip(),
            "cloud_slot1_url": (s1.get("api_url") or "").strip(),
            "cloud_slot1_key": (s1.get("api_key") or "").strip(),
            "cloud_slot2_model": (s2.get("model_id") or "").strip(),
            "cloud_slot2_url": (s2.get("api_url") or "").strip(),
            "cloud_slot2_key": (s2.get("api_key") or "").strip(),
            "cloud_slot3_model": (s3.get("model_id") or "").strip(),
            "cloud_slot3_url": (s3.get("api_url") or "").strip(),
            "cloud_slot3_key": (s3.get("api_key") or "").strip(),
            "send_email": bool(payload.get("send_email", False)),
            "email": (payload.get("email") or "").strip(),
            "gui_lang": self._lang,
            "log_retention_days": log_retention_days,
            "translate_title": translate_title,
        })
        save_config(self._cfg)

        env = self._build_env_from_payload(payload, log_retention_days=log_retention_days, translate_title=translate_title)
        if payload.get("proofread_only"):
            try:
                pr_chk = json.loads(env.get("AQUARIUS_PROOFREAD_CHAIN_JSON", "[]"))
                has_usable = any(
                    (e.get("api_url", "").lower().startswith("http://"))
                    or (e.get("api_key", "").strip().lower() not in ("", "local", "none", "changeme"))
                    for e in pr_chk
                )
            except Exception:
                has_usable = False
            if not has_usable:
                return {"error": t.get("warn_no_pr_engine", "Configure a Local or Cloud AI engine (with API key) before starting proofreading!")}
        env["AQUARIUS_CHUNK_SIZE"] = str(chunk_size)
        env["AQUARIUS_TRANSLATE_FROM_P1"] = "1" if translate_from_p1 else "0"
        env["AQUARIUS_USE_GLOSSARY"] = "1" if use_glossary else "0"
        env["AQUARIUS_AUTO_GLOSSARY"] = "1" if auto_glossary else "0"
        env["AQUARIUS_AUTO_SCAN_GLOSSARY"] = "1" if self._cfg.get("auto_scan_glossary") else "0"

        export_dir = self._cfg.get("export_dir", "").strip()
        if export_dir:
            env["AQUARIUS_EXPORT_DIR"] = export_dir
        else:
            env.pop("AQUARIUS_EXPORT_DIR", None)

        if self._cfg["send_email"]:
            env["EMAIL_USER"] = self._cfg["email"]
            if payload.get("password"):
                env["EMAIL_PASS"] = payload["password"]
        else:
            env.pop("EMAIL_USER", None)
            env.pop("EMAIL_PASS", None)

        self._stopped_by_user = False
        self._js("clearLogs(); setProgress(0, ''); setRunning(true);")
        default_run_lang = (self._cfg.get("target_lang") or "pl").strip().lower()
        with self._queue_lock:
            self._is_running = True
            self._completed_books = 0
            for it in self._queue_items:
                it["status"] = "pending"
                if not it.get("lang") or it["lang"] not in LANGUAGES_DISPLAY:
                    it["lang"] = default_run_lang
            init_total = len(self._queue_items)

        def run():
            try:
                completed_books = 0
                processed_idx = 0
                self._js(f"setQueueProgress(0, {init_total}); refreshQueueModalIfOpen();")

                while True:
                    if self._stopped_by_user:
                        break
                    with self._queue_lock:
                        next_item = next((it for it in self._queue_items if it["status"] == "pending"), None)
                        if next_item is None:
                            break
                        next_item["status"] = "running"
                        cur_item_id = next_item["id"]
                        pdf_path = next_item["path"]
                        book_lang = next_item["lang"] or default_run_lang
                        total = len(self._queue_items)
                    processed_idx += 1
                    self._js(f"setProgress(0, ''); setQueueProgress({completed_books}, {total}); refreshQueueModalIfOpen();")
                    vplan_map = payload.get("version_plan") or {}
                    book_vplan = (
                        vplan_map.get(cur_item_id)
                        or vplan_map.get(f"{pdf_path}|{book_lang}")
                        or vplan_map.get(pdf_path)
                        or {}
                    )
                    env_book = self._apply_version_plan(
                        pdf_path, book_vplan, env,
                        book_lang.upper(),
                    )
                    cmd = [sys.executable, TRANSLATOR, pdf_path, book_lang]
                    if payload.get("rebuild_only"):
                        cmd.append("--rebuild")
                    cur_t = load_ui_strings(self._lang)
                    header_lines = f"\n═══ [{processed_idx}/{total}] {os.path.basename(pdf_path)} [{book_lang.upper()}] ═══\n"
                    self._js(f"appendLog({json.dumps(header_lines)})")

                    creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                    proc = subprocess.Popen(
                        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, encoding="utf-8", errors="replace",
                        env=env_book, bufsize=1, creationflags=creation_flags,
                    )
                    self._process = proc

                    if proc.stdout is not None:
                        for line in proc.stdout:
                            m_stage = re.match(r"^@@PROGRESS:(\d+)\|(.*)@@$", line.strip())
                            if m_stage:
                                self._js(f"setProgress({int(m_stage.group(1))}, {json.dumps(m_stage.group(2))})")
                                continue
                            m_bp = re.match(r"^@@BOOK_PROFILE:(\{.*\})@@$", line.strip())
                            if m_bp:
                                try:
                                    # v1.8.1: osobny wątek — okno profilu nie może wstrzymać czytania logu tłumacza
                                    threading.Thread(
                                        target=self._js,
                                        args=(f"showBookProfile({json.dumps(json.loads(m_bp.group(1)))})",),
                                        daemon=True,
                                    ).start()
                                except Exception:
                                    logger.debug("Failed to start book profile UI thread", exc_info=True)
                                continue
                            m_pu = re.match(r"^@@PLAN_UPDATE:(\{.*\})@@$", line.strip())
                            if m_pu:
                                try:
                                    _pu_d = json.loads(m_pu.group(1))
                                    if _pu_d.get("plan_md"):
                                        self._last_plan_md_path = str(_pu_d["plan_md"])
                                    self._js("refreshBookPlan(true);")
                                except Exception:
                                    logger.debug("Failed to process PLAN_UPDATE event", exc_info=True)
                                continue
                            m_pp = re.match(r"^@@PLAN_STAGE_PAUSE:(\{.*\})@@$", line.strip())
                            if m_pp:
                                try:
                                    _pp_d = json.loads(m_pp.group(1))
                                    self._pause_answer_path = str(_pp_d.get("answer") or "")
                                    self._paused_stage_id = str(_pp_d.get("stage_id") or "")
                                    if _pp_d.get("plan_md"):
                                        self._last_plan_md_path = str(_pp_d["plan_md"])
                                    self._js(f"onPlanStagePaused({json.dumps(_pp_d)});")
                                except Exception:
                                    logger.debug("Failed to process PLAN_STAGE_PAUSE event", exc_info=True)
                                continue
                            m_ama = re.match(r"^@@AUDIT_MODE_ASK:(\{.*\})@@$", line.strip())
                            if m_ama:
                                try:
                                    _ama_d = json.loads(m_ama.group(1))
                                    threading.Thread(
                                        target=self._js,
                                        args=(f"onAuditModeAsk({json.dumps(_ama_d)})",),
                                        daemon=True,
                                    ).start()
                                except Exception:
                                    logger.debug("Failed to start audit mode ask UI thread", exc_info=True)
                                continue
                            self._js(f"appendLog({json.dumps(line)})")
                            if any(k in line for k in (
                                "Glosariusz zaktualizowany", "Auto-aktualizacja glosariusza",
                                "Glossary updated", "Глоссарий обновлён", "术语表已更新",
                                "NADZORCA TERMINOLOGICZNY", "[Nauczyciel AI → Glosariusz]", "[HOT-RELOAD]",
                            )):
                                self._js("reloadGlossary();")
                    proc.wait()
                    self._paused_stage_id = ""
                    self._js("refreshBookPlan(true);")

                    if self._stopped_by_user:
                        with self._queue_lock:
                            for it in self._queue_items:
                                if it["id"] == cur_item_id and it["status"] == "running":
                                    it["status"] = "pending"
                        self._js(f"appendLog({json.dumps(cur_t['log_stopped'])}); refreshQueueModalIfOpen();")
                        break
                    else:
                        with self._queue_lock:
                            for it in self._queue_items:
                                if it["id"] == cur_item_id:
                                    it["status"] = "done" if proc.returncode == 0 else "error"
                            if proc.returncode == 0:
                                completed_books += 1
                                self._completed_books = completed_books
                            total_now = len(self._queue_items)
                        if proc.returncode == 0:
                            self._js(f"setQueueProgress({completed_books}, {total_now});")
                        msg = cur_t["translation_done"].format(code=proc.returncode)
                        self._js(f"appendLog({json.dumps(msg)}); refreshQueueModalIfOpen();")
                        self._js("reloadGlossary();")
            except Exception as e:
                err_msg = f'\nERROR: {e}\n'
                self._js(f'appendLog({json.dumps(err_msg)})')
            finally:
                self._process = None
                with self._queue_lock:
                    self._is_running = False
                if payload.get("password"):
                    cur_t = load_ui_strings(self._lang)
                    self._js("clearPasswordField();")
                    self._js(f"appendLog({json.dumps(cur_t['password_cleared'])})")
                self._js("setRunning(false); refreshQueueModalIfOpen();")

        threading.Thread(target=run, daemon=True).start()
        return {"ok": True}


def bind_native_dnd(window, api: HermesAPI):
    try:
        from webview.dom import DOMEventHandler

        def on_drop(e):
            files = e.get("dataTransfer", {}).get("files", [])
            paths = [f.get("pywebviewFullPath") for f in files if f.get("pywebviewFullPath")]
            if paths:
                threading.Thread(target=api.handle_dropped_files, args=(paths,), daemon=True).start()

        window.dom.document.events.drop += DOMEventHandler(on_drop, True, True)
    except Exception as e:
        print(f"[!] Błąd DND: {e}")



WINDOW_TITLE = f"AC PRO - Hybrid AI Book Translator v{APP_VERSION}"  # same name as the launcher .exe


def launch_translator_gui() -> None:
    """Start the main Aquarius Codex PRO pywebview window."""
    api = HermesAPI()
    html_rendered = load_ui_html("translator", {"__LOGO_HTML__": get_logo_html(), "__APP_VERSION__": APP_VERSION})
    window = webview.create_window(
        WINDOW_TITLE,
        html=html_rendered,
        js_api=api,
        width=1140,
        height=840,
        min_size=(640, 480),
        background_color="#091a2e",
    )
    api._window = window

    def on_closing():
        if api._process is not None:
            api._stopped_by_user = True
            kill_process_tree(api._process)

    window.events.closing += on_closing
    window.events.loaded += lambda: bind_native_dnd(window, api)
    from acx_gui.win_icon import prepare_app_window

    # own taskbar entry + Aquarius icon in the title bar / taskbar (instead of the Python icon)
    webview.start(**prepare_app_window("translator", window, WINDOW_TITLE))
