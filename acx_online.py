# -*- coding: utf-8 -*-
"""Aquarius Codex Pro v1.8.0 — wspólne funkcje online (bez zewnętrznych bibliotek):
  • raport błędu (🐞 Zgłoś błąd) → Cloudflare Worker /report, awaryjnie zapis do bug_reports/
  • sprawdzanie aktualizacji (version.json na aquariuscodex.com)
Używane przez gui_launcher.py i gui_analiza_launcher.py.
"""
from __future__ import annotations

import json
import os
import platform
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))

# Jedno miejsce na adres Workera (patrz cloudflare_worker/README_WDROZENIE.md).
ACX_API_BASE = "https://aquarius-codex-api.aquariuscodex.workers.dev"
REPORT_API_URL = ACX_API_BASE + "/report"
VERSION_JSON_URL = "https://www.aquariuscodex.com/version.json"
DOWNLOAD_PAGE_URL = "https://www.aquariuscodex.com"
BUG_REPORT_EMAIL = "dev.jogin87@gmail.com"

LOGS_DIR = os.path.join(SCRIPT_DIR, "logs")
BUG_REPORTS_DIR = os.path.join(SCRIPT_DIR, "bug_reports")
REPORT_LOG_MAX_BYTES = 250 * 1024
NET_TIMEOUT_S = 15

# ---------------------------------------------------------------------------
# Maskowanie danych wrażliwych w logach
# ---------------------------------------------------------------------------
_SECRET_PATTERNS = [
    (re.compile(r"\bsk-(?:or-v1-|proj-|ant-)?[A-Za-z0-9_\-]{12,}"), "sk-***"),
    (re.compile(r"\bgsk_[A-Za-z0-9]{12,}"), "gsk_***"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"), "AIza***"),
    (re.compile(r"\bxkeysib-[A-Za-z0-9\-]{12,}"), "xkeysib-***"),
    (re.compile(r"\bhf_[A-Za-z0-9]{12,}"), "hf_***"),
    (re.compile(r"\bnvapi-[A-Za-z0-9_\-]{12,}"), "nvapi-***"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-]{8,}"), r"\1 ***"),
    (re.compile(r"(?i)([\"']?(?:api[_-]?key|token|secret|password|authorization)[\"']?\s*[:=]\s*[\"']?)[^\s\"',;]{4,}"), r"\1***"),
    (re.compile(r"\bACP-[A-Z0-9]{2,8}(?:-[A-Z0-9]{4}){2,4}\b"), "ACP-***"),
    (re.compile(r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,190}\.[A-Za-z]{2,24}"), "***@***"),
]


def mask_sensitive(text: str) -> str:
    s = str(text or "")
    for rx, rep in _SECRET_PATTERNS:
        s = rx.sub(rep, s)
    # nazwa użytkownika Windows w ścieżkach → <user>
    s = re.sub(r"(?i)([A-Z]:[\\/]+Users[\\/]+)[^\\/\s\"']+", r"\1<user>", s)
    s = re.sub(r"(/home/|/Users/)[^/\s\"']+", r"\1<user>", s)
    try:
        u = os.environ.get("USERNAME") or os.environ.get("USER") or ""
        if len(u) >= 3:
            s = re.sub(rf"(?i)\b{re.escape(u)}\b", "<user>", s)
    except Exception:
        pass
    return s


# ---------------------------------------------------------------------------
# Logi
# ---------------------------------------------------------------------------
def list_recent_logs(limit: int = 12) -> list[dict]:
    out = []
    try:
        for name in os.listdir(LOGS_DIR):
            p = os.path.join(LOGS_DIR, name)
            if os.path.isfile(p) and name.lower().endswith((".txt", ".log")):
                st = os.stat(p)
                out.append({"name": name, "mtime": st.st_mtime, "size": st.st_size,
                            "date": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")})
    except Exception:
        return []
    out.sort(key=lambda x: x["mtime"], reverse=True)
    return out[:limit]


def read_log_tail(name: str, max_bytes: int = REPORT_LOG_MAX_BYTES) -> str:
    """Końcówka wskazanego logu (tylko z folderu logs/), zamaskowana."""
    base = os.path.basename(str(name or ""))
    if not base:
        return ""
    p = os.path.join(LOGS_DIR, base)
    if not os.path.isfile(p):
        return ""
    try:
        size = os.path.getsize(p)
        with open(p, "rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
            raw = f.read(max_bytes)
        text = raw.decode("utf-8", "replace")
        if size > max_bytes:
            nl = text.find("\n")
            text = f"[… pominięto początek logu: {size - max_bytes} B …]\n" + (text[nl + 1:] if 0 <= nl < 2000 else text)
        return mask_sensitive(text)
    except Exception:
        return ""


def system_info(app_version: str, app: str = "translator", gui_lang: str = "") -> dict:
    return {
        "app": app,
        "app_version": app_version,
        "os": f"{platform.system()} {platform.release()} ({platform.version()[:40]}) {platform.machine()}",
        "python": sys.version.split()[0],
        "gui_lang": gui_lang,
    }


# ---------------------------------------------------------------------------
# Raport błędu
# ---------------------------------------------------------------------------
def build_report(description: str, email: str, log_name: str, include_log: bool,
                 app_version: str, app: str = "translator", gui_lang: str = "") -> dict:
    rep = system_info(app_version, app, gui_lang)
    rep["description"] = str(description or "").strip()[:5000]
    rep["email"] = str(email or "").strip()[:200]
    rep["log_name"] = os.path.basename(log_name or "") if include_log else ""
    rep["log_tail"] = read_log_tail(log_name) if include_log and log_name else ""
    return rep


def save_report_locally(rep: dict) -> str:
    os.makedirs(BUG_REPORTS_DIR, exist_ok=True)
    path = os.path.join(BUG_REPORTS_DIR, f"ACP_bug_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")
    head = [
        "AQUARIUS CODEX PRO — RAPORT BŁĘDU / BUG REPORT",
        f"Wyślij ten plik na / send this file to: {BUG_REPORT_EMAIL}",
        "=" * 60,
    ]
    for k in ("app", "app_version", "os", "python", "gui_lang", "email", "log_name"):
        head.append(f"{k}: {rep.get(k, '')}")
    body = "\n".join(head) + "\n\nOPIS / DESCRIPTION:\n" + rep.get("description", "") + "\n\n" + "=" * 60 + "\nLOG:\n" + rep.get("log_tail", "")
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    return path


def send_report(rep: dict) -> dict:
    """{"ok", "code": ok|description|rate|network|server|mail, "id", "saved_path"}.
    Przy błędzie sieci/serwera raport jest zapisywany lokalnie w bug_reports/."""
    if len(rep.get("description", "")) < 5:
        return {"ok": False, "code": "description"}
    body = json.dumps(rep, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        REPORT_API_URL, data=body, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8", "Accept": "application/json",
                 "User-Agent": f"AquariusCodexPro/{rep.get('app_version', '')}"},
    )
    status, data = 0, {}
    try:
        with urllib.request.urlopen(req, timeout=NET_TIMEOUT_S) as resp:
            status = resp.status
            data = json.loads(resp.read(65536).decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        status = e.code
        try:
            data = json.loads(e.read(65536).decode("utf-8", "replace") or "{}")
        except Exception:
            data = {}
    except Exception:
        status = -1
    if isinstance(data, dict) and data.get("ok"):
        return {"ok": True, "code": "ok", "id": str(data.get("id", ""))}
    code = "rate" if status == 429 else ("network" if status == -1 else "server")
    if isinstance(data, dict) and data.get("code") == "mail":
        code = "mail"  # v1.8.0: serwer działa, ale wysyłka e-maila (Brevo) się nie udała
    saved = ""
    try:
        saved = save_report_locally(rep)
    except Exception:
        pass
    return {"ok": False, "code": code, "saved_path": saved}


def open_mail_for_report(saved_path: str, app_version: str) -> None:
    import urllib.parse
    import webbrowser
    subj = urllib.parse.quote(f"[ACP {app_version}] Bug report")
    body = urllib.parse.quote(f"Raport w załączniku / report attached:\n{saved_path}\n")
    try:
        webbrowser.open(f"mailto:{BUG_REPORT_EMAIL}?subject={subj}&body={body}")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Sprawdzanie aktualizacji
# ---------------------------------------------------------------------------
def _ver_tuple(v: str) -> tuple:
    nums = re.findall(r"\d+", str(v or ""))
    return tuple(int(x) for x in nums[:4]) or (0,)


def is_newer(remote: str, local: str) -> bool:
    return _ver_tuple(remote) > _ver_tuple(local)


def check_for_update(app_version: str, lang: str = "en") -> dict:
    """{"ok", "code": ok|network|format, "update": bool, "latest", "date", "url", "notes"}"""
    req = urllib.request.Request(VERSION_JSON_URL, headers={
        "Accept": "application/json", "User-Agent": f"AquariusCodexPro/{app_version}", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read(256 * 1024).decode("utf-8-sig", "replace"))
    except Exception:
        return {"ok": False, "code": "network", "update": False}
    if not isinstance(data, dict) or not re.match(r"^\d+(?:\.\d+){1,3}$", str(data.get("latest", ""))):
        return {"ok": False, "code": "format", "update": False}
    notes = data.get("notes") or {}
    note = ""
    if isinstance(notes, dict):
        note = str(notes.get(lang) or notes.get("en") or "")
    elif isinstance(notes, str):
        note = notes
    url = str(data.get("download_url") or DOWNLOAD_PAGE_URL)
    if not url.startswith("https://"):
        url = DOWNLOAD_PAGE_URL
    latest = str(data["latest"])
    return {
        "ok": True, "code": "ok", "update": is_newer(latest, app_version),
        "latest": latest, "date": str(data.get("date") or "")[:20], "url": url, "notes": note[:3000],
    }


# ---------------------------------------------------------------------------
# Teksty interfejsu z lang/int_XX.txt (dla Analyzera — jedno źródło tłumaczeń)
# ---------------------------------------------------------------------------
def load_lang_keys(lang: str, prefixes: tuple = ("bug_", "upd_", "menu_bug_report", "menu_check_updates")) -> dict:
    out: dict = {}
    for code in ("en", lang):
        p = os.path.join(SCRIPT_DIR, "lang", f"int_{code}.txt")
        try:
            with open(p, "r", encoding="utf-8") as f:
                for raw in f:
                    line = raw.rstrip("\r\n")
                    s = line.strip()
                    if not s or s.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k = k.strip()
                    if k.startswith(prefixes):
                        out[k] = v.strip().replace("\\n", "\n")
        except Exception:
            pass
    return out
