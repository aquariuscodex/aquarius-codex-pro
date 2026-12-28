"""Translator GUI configuration, remote models cache, language files, provider probes and logo helpers."""
from __future__ import annotations

import base64
import io
import json
import logging
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from acx_core.licensing import (
    ACTIVATION_API_URL,
    ACTIVATION_FREE_KEY_URL,
    ACTIVATION_GRACE_DAYS,
    ACTIVATION_KEY_RE,
    ACTIVATION_REQUIRED,
    ACTIVATION_TIMEOUT_S,
    APP_VERSION,
    load_license_text,
    normalize_activation_key,
    verify_activation_key_online,
)
from acx_core.llm.client import normalize_api_url
from acx_core.paths import APP_DIR
from acx_core.shared.secret_store import protect_config, unprotect_config
from acx_gui.ui_loader import I18N_DIR

logger = logging.getLogger(__name__)

SCRIPT_DIR = APP_DIR
TRANSLATOR = os.path.join(SCRIPT_DIR, "aquarius_translator.py")
CONFIG_FILE = os.path.join(SCRIPT_DIR, "gui_config.json")
VERIFIED_MODELS_FILE = os.path.join(SCRIPT_DIR, "verified_models.json")
LANG_DIR = os.path.join(SCRIPT_DIR, "lang")
GLOSSARY_DIR = os.path.join(SCRIPT_DIR, "glossary")

# =========================================================================
# v1.7.9: Nowe darmowe modele (models.json na aquariuscodex.com) — synchronizacja jednym kliknięciem
# =========================================================================
MODELS_JSON_URL = "https://aquariuscodex.com/models.json"
MODELS_CACHE_FILE = os.path.join(SCRIPT_DIR, "models_cache.json")
MODELS_TIMEOUT_S = 10
_MODEL_PROVIDER_RE = re.compile(r"^[a-z0-9_]{2,32}$")


def _clean_remote_models(data) -> list[dict]:
    """Walidacja models.json: tylko darmowe modele z poprawnymi polami (bez wykonywania czegokolwiek)."""
    out: list[dict] = []
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        return out
    seen: set[str] = set()
    for m in data["models"][:500]:
        if not isinstance(m, dict):
            continue
        mid = str(m.get("id") or "").strip()[:200]
        prov = str(m.get("provider") or "").strip().lower()
        if not mid or not _MODEL_PROVIDER_RE.match(prov) or any(c in mid for c in "\r\n\t<>\"'"):
            continue
        if str(m.get("tier") or "free").strip().lower() != "free":
            continue
        modes = [x for x in (m.get("modes") or ["hybrid", "cloud"]) if x in ("hybrid", "cloud")] if isinstance(m.get("modes") or [], list) else []
        roles = [x for x in (m.get("roles") or []) if x in ("translate", "proofread", "toc")] if isinstance(m.get("roles") or [], list) else []
        key = f"{prov}:{mid}"
        if key in seen or not modes:
            continue
        seen.add(key)
        out.append({
            "id": mid,
            "name": str(m.get("name") or mid).strip()[:120],
            "provider": prov,
            "modes": modes,
            "roles": roles,
            "rpm_hint": str(m.get("rpm_hint") or "").strip()[:40],
            "note": str(m.get("note") or "").strip()[:200],
        })
    return out


def load_models_cache() -> dict:
    try:
        if os.path.exists(MODELS_CACHE_FILE):
            with open(MODELS_CACHE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data["models"] = _clean_remote_models(data)
                data["expired"] = [str(x) for x in (data.get("expired") or []) if isinstance(x, str)][:1000]
                return data
    except Exception:
        logger.debug("Failed to load models cache", exc_info=True)
    return {"schema_version": 1, "updated_at": "", "fetched_at": "", "models": [], "expired": []}


def fetch_remote_models() -> dict:
    """Pobiera models.json, scala z lokalnym cache i zwraca podsumowanie.
    {"ok", "code": ok|network|format, "added": [...], "expired": [...], "updated_at", "cache"}"""
    old = load_models_cache()
    req = urllib.request.Request(
        MODELS_JSON_URL,
        headers={"Accept": "application/json", "User-Agent": f"AquariusCodexPro/{APP_VERSION}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=MODELS_TIMEOUT_S) as resp:
            raw = resp.read(2 * 1024 * 1024)
    except Exception:
        return {"ok": False, "code": "network", "added": [], "expired": [], "updated_at": old.get("updated_at", ""), "cache": old}
    try:
        data = json.loads(raw.decode("utf-8-sig", "replace"))
    except Exception:
        data = None
    models = _clean_remote_models(data)
    if not models:
        return {"ok": False, "code": "format", "added": [], "expired": [], "updated_at": old.get("updated_at", ""), "cache": old}
    old_keys = {f"{m['provider']}:{m['id']}" for m in old.get("models", [])}
    new_keys = {f"{m['provider']}:{m['id']}" for m in models}
    added = sorted(new_keys - old_keys)
    expired_now = sorted(old_keys - new_keys)
    # wygasłe trzymamy w pamięci listy (żeby nie wracały z wbudowanych podpowiedzi), ale model, który wrócił do models.json, odblokowujemy
    expired = sorted((set(old.get("expired", [])) | set(expired_now)) - new_keys)
    cache = {
        "schema_version": data.get("schema_version", 1) if isinstance(data, dict) else 1,
        "updated_at": str((data or {}).get("updated_at") or "")[:40],
        "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "models": models,
        "expired": expired,
    }
    try:
        with open(MODELS_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=2, ensure_ascii=False)
    except Exception as err:
        logger.warning("Nie udało się zapisać pamięci podręcznej modeli: %s", err)
    return {"ok": True, "code": "ok", "added": added, "expired": expired_now, "updated_at": cache["updated_at"], "cache": cache}


DEFAULT_RULES_TXT = """# AQUARIUS CODEX PRO — REGUŁY TŁUMACZENIA I KOREKTY (glossary\\rules.txt)
# Plik jest przeładowywany NA ŻYWO (Hot-Reload) przed każdą kolejną paczką!
# Wpisuj konkretne zasady dla całej serii/tematyki (jedna zasada w linii).
# Linie zaczynające się od # są komentarzem i nie są wysyłane do AI.
#
# Przykłady:
# - Ojas tłumacz jako "ojas (energia witalna)" przy pierwszym wystąpieniu, a dalej jako "ojas".
# - Zawsze tłumacz "samadhi" jako "głębokie skupienie", nie używaj słowa "ekstaza".
# - Nie tłumacz nazw technik źródłowych (np. Tan Sau, Wu Sau, Fook Sau, Biu Tze, Fa-Jing, Dim Mak).
# - Zwracaj się do czytelnika w naturalnej formie "ty" (bez sztucznego "Pan/Pani").
"""

DEFAULT_PROMPT_TEMPLATE_TXT = """# AQUARIUS CODEX PRO — SZABLON PROMPTU NAUCZYCIELA AI (glossary\\prompt_template.txt)
# Przeładowywany NA ŻYWO (Hot-Reload) przed każdą paczką w #4 Korekta AI.
# Zmienne podstawiane automatycznie:
#   {TARGET_LANG}, {TASK_BLOCK}, {RULES}, {GLOSSARY}, {HUMAN_CORRECTIONS}, {SCIENTIFIC_RULES}, {DYNAMIC_GLOSSARY}

You are an experienced bilingual literary editor and native {TARGET_LANG} language teacher.
{TASK_BLOCK}
STRICT RULES:
1. Preserve ALL HTML tags (<h1>, <h2>, <h3>, <p>, <table>, <img>, <ul>, <li>, <!-- image -->, etc.) and their attributes intact.
2. Do NOT omit, summarize, merge, or add any sentences. Keep the exact scope of <DRAFT_HTML> — if <SOURCE_TEXT> contains extra surrounding sentences before or after <DRAFT_HTML>, IGNORE them and NEVER translate or append them.
3. Do NOT convert numbers, dates, currencies, or units of measurement unless explicitly instructed in CUSTOM BOOK RULES below.
4. Preserve brand names, proper nouns, and terminology consistently throughout the excerpt.
5. Return ONLY the corrected HTML fragment for <DRAFT_HTML>, with NO <DRAFT_HTML> wrapper tags, NO explanations, and NO markdown code fences.
{RULES}{GLOSSARY}{HUMAN_CORRECTIONS}{SCIENTIFIC_RULES}{DYNAMIC_GLOSSARY}"""
APP_NAME = "Aquarius Codex Pro"
SUPPORT_EMAIL = "dev.jogin87@gmail.com"
KOFI_URL = "https://ko-fi.com/jogin87"
TIKTOK_URL = "https://www.tiktok.com/@jogin87"


def load_verified_models() -> dict:
    if os.path.exists(VERIFIED_MODELS_FILE):
        try:
            with open(VERIFIED_MODELS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("providers"), dict):
                return data
        except Exception:
            logger.debug("Failed to load verified models", exc_info=True)
    return {
        "_comment": "Public list of verified free-tier cloud models for Aquarius Codex Pro (no API keys stored here).",
        "updated_at": "",
        "providers": {},
    }


def record_verified_model(api_url: str, model_id: str) -> list[str]:
    """Dopisuje potwierdzony model (HTTP 200) do publicznego pliku verified_models.json (bez kluczy API)."""
    u = (api_url or "").strip().rstrip("/")
    m = (model_id or "").strip()
    if not u or not m or u.lower().startswith("http://") or "translate.googleapis.com" in u.lower():
        return []
    if "-tts" in m.lower() or "embed" in m.lower() or "moderation" in m.lower() or "voxtral" in m.lower():
        return []

    data = load_verified_models()
    providers = data.setdefault("providers", {})
    entry = providers.get(u)
    if not isinstance(entry, dict):
        entry = {"name": u.split("//")[-1].split("/")[0], "models": []}
        providers[u] = entry

    models = entry.setdefault("models", [])
    if m not in models:
        models.insert(0, m)
        data["updated_at"] = datetime.now().strftime("%Y-%m-%d")
        try:
            with open(VERIFIED_MODELS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
        except Exception as err:
            logger.warning("Nie udało się zapisać listy zweryfikowanych modeli: %s", err)
    return list(models)



GUI_LANGUAGES = {
    "en": "English (en)",
    "pl": "Polski (pl)",
    "zh": "中文 (zh)",
    "ru": "Русский (ru)",
}

LANGUAGES_DISPLAY = {
    "ar": "Arabic",
    "bg": "Bulgarian",
    "zh": "Chinese",
    "hr": "Croatian",
    "cs": "Czech",
    "da": "Danish",
    "nl": "Dutch",
    "en": "English",
    "fi": "Finnish",
    "fr": "French",
    "de": "German",
    "he": "Hebrew",
    "hi": "Hindi",
    "hu": "Hungarian",
    "it": "Italian",
    "ja": "Japanese",
    "ko": "Korean",
    "no": "Norwegian",
    "pl": "Polish",
    "pt": "Portuguese",
    "ro": "Romanian",
    "ru": "Russian",
    "sk": "Slovak",
    "es": "Spanish",
    "sv": "Swedish",
    "th": "Thai",
    "tr": "Turkish",
    "uk": "Ukrainian",
    "vi": "Vietnamese",
}


with open(I18N_DIR / "translator_fallback.json", "r", encoding="utf-8") as _fb_f:
    FALLBACK_I18N = json.load(_fb_f)
FALLBACK_I18N["notes_body"] = FALLBACK_I18N.get("notes_body", "").replace("{SUPPORT_EMAIL}", SUPPORT_EMAIL)

_LANG_CACHE: dict[str, dict[str, str]] = {}


def _parse_lang_file(path: str) -> dict[str, str]:
    data: dict[str, str] = {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.rstrip("\r\n")
                s = line.strip()
                if not s or s.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                data[k.strip()] = v.strip().replace("\\n", "\n")
    except Exception:
        logger.debug("Failed to parse language file", exc_info=True)
    return data


def load_ui_strings(lang_code: str, force_reload: bool = False) -> dict[str, str]:
    code = lang_code if lang_code in GUI_LANGUAGES else "en"
    if not force_reload and code in _LANG_CACHE:
        return _LANG_CACHE[code]

    base = dict(FALLBACK_I18N)
    if code != "en":
        en_path = os.path.join(LANG_DIR, "int_en.txt")
        if os.path.isfile(en_path):
            base.update(_parse_lang_file(en_path))

    lang_path = os.path.join(LANG_DIR, f"int_{code}.txt")
    if os.path.isfile(lang_path):
        base.update(_parse_lang_file(lang_path))

    lic = load_license_text()
    for k, v in list(base.items()):
        base[k] = (
            v.replace("{SUPPORT_EMAIL}", SUPPORT_EMAIL)
             .replace("{APP_VERSION}", APP_VERSION)
             .replace("{LICENSE_TEXT}", lic)
        )
    base["license_content"] = lic

    _LANG_CACHE[code] = base
    return base


DEFAULT_CONFIG = {
    "email": "",
    "send_email": False,
    "target_lang": "pl",
    "chunk_size": 5,
    "translate_from_p1": False,
    "use_glossary": True,
    "auto_update_glossary": True,
    "auto_scan_glossary": False,
    "glossary_prompt_shown": False,
    "model_id": "google/gemma-4-12b",
    "api_url": "http://127.0.0.1:1234/v1",
    "api_key": "local",
    "ai_mode": "hybrid",
    "use_expert": False,
    "expert_model_id": "gemini-3.6-flash",
    "expert_api_url": "https://generativelanguage.googleapis.com/v1beta/openai",
    "expert_api_key": "",
    "use_expert2": False,
    "expert2_role": "fallback",
    "expert2_model_id": "openai/gpt-oss-120b",
    "expert2_api_url": "https://api.groq.com/openai/v1",
    "expert2_api_key": "",
    "use_hybrid_gt": False,
    "hybrid_gt_role": "fallback",
    "cloud_slot1_model": "gemini-3.6-flash",
    "cloud_slot1_url": "https://generativelanguage.googleapis.com/v1beta/openai",
    "cloud_slot1_key": "",
    "cloud_slot2_model": "openai/gpt-oss-120b",
    "cloud_slot2_url": "https://api.groq.com/openai/v1",
    "cloud_slot2_key": "",
    "cloud_slot3_model": "google-translate",
    "cloud_slot3_url": "https://translate.googleapis.com/translate_a/single",
    "cloud_slot3_key": "free",
    "gui_lang": "en",
    "export_dir": "",
    "log_retention_days": 7,
    "translate_title": True,
    "provider_keys": {},
    "provider_custom_models": {},
    "provider_models_cache": {},
    "proofread_mode": "off",
    "local_parallel_gpu": False,
    "local_gt_draft": False,
    "local_gt_reserve": False,
    "local_pr_enabled": False,
    "local_pr_source": "same",
    "local_pr_model": "gemini-3.6-flash",
    "local_pr_url": "https://generativelanguage.googleapis.com/v1beta/openai",
    "local_pr_key": "",
    "hybrid_analysis_engine": "cloud",
    "hybrid_draft_engine": "google_translate",
    "gct_api_key": "",
    "gct_month_limit": 480000,
    "mode_profiles": {"local": "std", "hybrid": "std", "cloud": "std"},
    "hybrid_pr_enabled": True,
    "hybrid_pr_source": "cloud",
    "hybrid_pr_model": "gemini-3.6-flash",
    "hybrid_pr_url": "https://generativelanguage.googleapis.com/v1beta/openai",
    "hybrid_pr_key": "",
    "cloud_pr_enabled": True,
    "cloud_pr_source": "cascade",
    "cloud_pr_model": "gemini-3.6-flash",
    "cloud_pr_url": "https://generativelanguage.googleapis.com/v1beta/openai",
    "cloud_pr_key": "",
    "scientific_mode": False,
    "pr_only_mode": "cloud",
    "pr_only_model": "gemini-3.6-flash",
    "pr_only_url": "https://generativelanguage.googleapis.com/v1beta/openai",
    "pr_only_key": "",
    "pr_only_parallel_gpu": False,
    "number_toc": False,
    "pr_only_engines": [],
    "disable_reasoning": True,
    "ai_temperature": 0.2,
    "fix_dedupe": True,
    "fix_toc": True,
    "fix_spurious_latex": True,
    "fix_hide_img_caps": True,
    "fix_strip_headers": True,
    "rebuild_translate_toc": False,
    "rebuild_heal": False,
    "term_guardian": True,
    "dynamic_glossary_ai": True,
    "glossary_profile": "default",
    "pr_tab_mode": "repair",
    "book_font_family": "georgia",
    "book_font_size": 11.5,
    "book_heading_size": 15.0,
    "book_heading_bold": True,
    "book_heading_underline": False,
    "ai_image_captioning": True,
    "vision_audit": True,
    "vision_audit_control": "auto",  # "auto" (autonomiczny dobór i wygaszanie narzędzi) | "manual" (wybór ON/OFF przez użytkownika)
    "ui_scale": "auto",              # "auto" (dopasowanie do okna) | "85" | "90" | "100" | "110"
    "image_ocr_engine": "off",  # rapidocr | aiocr | off — napisy na ilustracjach (przyciski RapidOCR / AIOCR)
    "autopilot": True,
    "aiocr_dir": "",
    "aiocr_vision_model": "",  # model czytający obrazki w AIOCR; pusty = domyślny zestaw AIOCR
}


def load_config():
    """gui_config.json -> settings. API keys stored as 'dpapi:…' are decrypted (Windows DPAPI, current user);
    plain-text keys of older configs are accepted as they are. A key that cannot be decrypted becomes ''."""
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                raw = unprotect_config(raw)
            cfg = {**DEFAULT_CONFIG, **raw}
            if "ai_mode" not in raw:
                cfg["ai_mode"] = "hybrid" if raw.get("use_expert") else "local"
            if not cfg.get("cloud_slot1_key") and cfg.get("expert_api_key"):
                cfg["cloud_slot1_model"] = cfg.get("expert_model_id", cfg["cloud_slot1_model"])
                cfg["cloud_slot1_url"] = cfg.get("expert_api_url", cfg["cloud_slot1_url"])
                cfg["cloud_slot1_key"] = cfg["expert_api_key"]
            return cfg
        except Exception:
            logger.debug("Failed to load GUI config, using defaults", exc_info=True)
    return dict(DEFAULT_CONFIG)


def save_config(cfg):
    """Writes the settings; API key fields are encrypted with DPAPI on Windows (cfg in memory stays plain)."""
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(protect_config(cfg), f, indent=2, ensure_ascii=False)


def kill_process_tree(proc):
    if proc is None or proc.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        else:
            proc.terminate()
    except Exception:
        try:
            proc.kill()
        except Exception:  # intentionally silent: process cleanup (kill) after failed terminate
            pass


def get_logo_html():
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
        with open(logo_path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        return f'<img class="logo-img" style="mix-blend-mode: lighten;" src="data:image/png;base64,{b64}" alt="Aquarius Logo">'


_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _is_gt_endpoint(url: str, model_id: str) -> bool:
    u = (url or "").strip().lower()
    m = (model_id or "").strip().lower()
    return "translate.googleapis.com" in u or m in ("google-translate", "google_translate", "gtranslate")


def _build_models_endpoint(url: str, api_key: str) -> tuple[str, dict]:
    u = (url or "").strip().rstrip("/")
    key = (api_key or "").strip()
    headers = {"User-Agent": _BROWSER_UA, "Accept": "application/json"}

    if "generativelanguage.googleapis.com" in u.lower() and "/openai" not in u.lower():
        base = u if u.lower().endswith("/v1beta") else f"{u}/v1beta"
        return f"{base}/models?key={key}", headers

    if re.search(r"/(?:v\d+(?:beta)?|openai|paas/v\d+)$", u, flags=re.IGNORECASE):
        models_url = f"{u}/models"
    else:
        models_url = f"{u}/v1/models"

    if key and key.lower() not in ("local", "none", "free"):
        headers["Authorization"] = f"Bearer {key}"
    return models_url, headers


def fetch_provider_models(url: str, api_key: str, is_local: bool = False) -> dict:
    """Pobiera aktywną listę modeli przez GET /models z danego API."""
    u = (url or "").strip().rstrip("/")
    key = (api_key or "").strip()
    if not u:
        return {"ok": False, "models": [], "detail": "no URL"}
    if _is_gt_endpoint(u, ""):
        return {"ok": True, "models": ["google-translate"], "detail": "Google Translate"}
    if not is_local and not u.lower().startswith("http://") and (not key or key.lower() in ("local", "none", "changeme")):
        return {"ok": False, "models": [], "detail": "no API key"}

    models_url, headers = _build_models_endpoint(u, key)
    req = urllib.request.Request(models_url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
        models: list[str] = []
        if isinstance(raw, dict):
            items = raw.get("data") or raw.get("models") or []
            for item in items:
                if isinstance(item, dict):
                    mid = str(item.get("id") or item.get("name") or "").strip()
                    if mid.startswith("models/"):
                        mid = mid.split("/", 1)[1]
                    if mid:
                        models.append(mid)
                elif isinstance(item, str) and item.strip():
                    models.append(item.strip())
        elif isinstance(raw, list):
            for item in raw:
                if isinstance(item, dict) and item.get("id"):
                    models.append(str(item["id"]).strip())
                elif isinstance(item, str) and item.strip():
                    models.append(item.strip())

        unique_models = sorted(set(models), key=lambda s: s.lower())
        return {"ok": True, "models": unique_models, "detail": f"{len(unique_models)} models"}
    except urllib.error.HTTPError as e:
        err_txt = ""
        try:
            err_txt = e.read().decode("utf-8", errors="ignore")[:120]
        except Exception:
            logger.debug("Failed to read HTTP error body", exc_info=True)
        return {"ok": False, "models": [], "detail": f"HTTP {e.code}" + (f" ({err_txt[:50]})" if err_txt else "")}
    except Exception as e:
        msg = "timeout" if "timed out" in str(e).lower() else str(e)[:60]
        return {"ok": False, "models": [], "detail": msg}


def test_engine_chat(url: str, api_key: str, model_id: str, is_local: bool = False) -> dict:
    """Wysyła mikro-zapytanie chat/completions ('OK') — od razu wyłapuje 401/402/403/404 i zapisuje działający model."""
    u = (url or "").strip().rstrip("/")
    key = (api_key or "").strip()
    m = (model_id or "").strip()
    if not u:
        return {"ok": False, "detail": "no URL"}
    if _is_gt_endpoint(u, m):
        return probe_endpoint(u, key, m, is_local=False)
    if not m:
        return {"ok": False, "detail": "no model ID"}
    if not is_local and not u.lower().startswith("http://") and (not key or key.lower() in ("local", "none", "changeme")):
        return {"ok": False, "detail": "no API key"}

    u = normalize_api_url(u)
    chat_url = u if u.lower().endswith("/chat/completions") else f"{u}/chat/completions"
    headers = {"Content-Type": "application/json", "User-Agent": _BROWSER_UA}
    if key and key.lower() not in ("local", "none", "free"):
        headers["Authorization"] = f"Bearer {key}"
    payload = {
        "model": m,
        "messages": [{"role": "user", "content": "Reply with OK"}],
        "max_tokens": 5,
        "temperature": 0.0,
    }
    req = urllib.request.Request(chat_url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20 if is_local or u.lower().startswith("http://") else 12) as resp:
            code = getattr(resp, "status", 200)
            try:
                body = json.loads(resp.read().decode("utf-8", errors="replace"))
            except ValueError:
                body = {}
            if isinstance(body, dict) and (body.get("error") or not body.get("choices")):  # LM Studio zgłasza zły adres z kodem 200
                err = body.get("error")
                return {"ok": False, "detail": (str(err.get("message") if isinstance(err, dict) else err or "") or "odpowiedź bez treści")[:120]}
            if 200 <= code < 300:
                verified_list = [] if is_local else record_verified_model(u, m)
                return {"ok": True, "detail": f"HTTP {code} ✅ ({m})", "verified_models": verified_list}
            return {"ok": False, "detail": f"HTTP {code}"}
    except urllib.error.HTTPError as e:
        err_body = ""
        try:
            err_body = e.read().decode("utf-8", errors="ignore")
        except Exception:
            logger.debug("Failed to read HTTP error body", exc_info=True)
        hint = ""
        low = err_body.lower()
        if e.code == 402 or "billing" in low:
            hint = " — brak budżetu/planu"
        elif e.code == 404 or "model_not_found" in low:
            hint = " — model nie istnieje"
        elif e.code in (401, 403):
            hint = " — zły klucz lub blokada"
        elif e.code == 429:
            hint = " — limit RPM (klucz OK)"
        return {"ok": False, "detail": f"HTTP {e.code}{hint}", "raw_error": err_body[:240]}
    except Exception as e:
        msg = "timeout" if "timed out" in str(e).lower() else str(e)[:60]
        return {"ok": False, "detail": msg}


def probe_endpoint(url: str, api_key: str, model_id: str, is_local: bool = False) -> dict:
    """Szybki test dostępności endpointu AI / Google Translate (nie blokuje GUI)."""
    u = (url or "").strip().rstrip("/")
    key = (api_key or "").strip()
    if not u:
        return {"ok": False, "detail": "no URL"}

    if _is_gt_endpoint(u, model_id):
        try:
            test_url = "https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=pl&dt=t&q=Hello"
            req = urllib.request.Request(test_url, headers={"User-Agent": _BROWSER_UA})
            with urllib.request.urlopen(req, timeout=4) as resp:
                code = getattr(resp, "status", 200)
                return {"ok": 200 <= code < 300, "detail": f"HTTP {code} (Google Translate)"}
        except Exception as e:
            return {"ok": False, "detail": str(e)[:40]}

    if not is_local and not u.lower().startswith("http://") and (not key or key.lower() in ("local", "none", "changeme")):
        return {"ok": False, "detail": "no API key"}

    models_url, headers = _build_models_endpoint(u, key)
    req = urllib.request.Request(models_url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            code = getattr(resp, "status", 200)
            return {"ok": 200 <= code < 300, "detail": f"HTTP {code} ({model_id or 'ok'})"}
    except urllib.error.HTTPError as e:
        return {"ok": False, "detail": f"HTTP {e.code}"}
    except Exception as e:
        msg = "timeout" if "timed out" in str(e).lower() else str(e)[:40]
        return {"ok": False, "detail": msg}


