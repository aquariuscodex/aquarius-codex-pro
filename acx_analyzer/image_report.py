"""Illustration report for one book backup (Phase 2b): what happened to every picture.

Data: progress.json -> 'translated_images' (keys '<file>|<lang>|<version>|ocr' = RapidOCR, '…|ai' = AIOCR),
the originals in '<images>/_orig_img/' and the written pictures in '<images>/'. Read-only: nothing in the book is
changed except the new HTML file in '<book>/_ACX_analizy/'.
"""

from __future__ import annotations

import base64
import glob
import html
import io
import json
import logging
import os
import re
from datetime import datetime

logger = logging.getLogger(__name__)

REPORT_DIR_NAME = "_ACX_analizy"
THUMB_SIDE = 420
_IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
_OK_LABEL = ("replaced", "same")

STATUS_TEXT = {
    "applied": "przetłumaczona",
    "kept_original": "w oryginale",
    "no_text": "bez napisów",
    "skip_small": "za mała",
    "": "brak wpisu",
}
LABEL_TEXT = {
    "replaced": "wpisano",
    "same": "bez zmian (wzór / nazwa / krótkie słowo)",
    "rolled_back": "cofnięto (inna etykieta nie przeszła)",
    "verify_failed": "odczyt kontrolny niezgodny",
    "untranslated": "nieprzetłumaczona",
    "skip_space": "brak miejsca",
    "box_mismatch": "ramka nie pasuje do napisu",
    "glued": "sklejone słowa",
    "tilted": "napis pochylony / pionowy",
    "overlap": "nachodzące napisy",
    "not_ready": "niepewny odczyt",
    "unverified": "ramka niezweryfikowana",
}


def _version_num(v: str) -> int:
    m = re.match(r"v(\d+)$", v or "")
    return int(m.group(1)) if m else 1


def find_progress_file(book_dir: str) -> str:
    cands = sorted(glob.glob(os.path.join(book_dir, "*_progress.json")) + glob.glob(os.path.join(book_dir, "progress.json")))
    return max(cands, key=os.path.getmtime) if cands else ""


def find_images_dir(book_dir: str, names: list[str]) -> str:
    """Folder with the book pictures: the one holding '_orig_img' or most of the cached file names."""
    best, score = "", -1
    for dp, dns, fns in os.walk(book_dir):
        if os.path.basename(dp) in ("_orig_img", REPORT_DIR_NAME) or "_orig_img" in dp.split(os.sep):
            continue
        s = sum(1 for n in names if n in fns) + (5 if "_orig_img" in dns else 0)
        if s > score:
            best, score = dp, s
    return best if score > 0 else ""


def collect_entries(progress: dict) -> list[dict]:
    """Rows of the newest cache version of every file (both engines when both ran in that version); older
    versions (earlier rebuilds) are left out. Sorted by file name."""
    newest: dict[tuple[str, str], tuple[int, str, dict]] = {}
    for key, val in (progress.get("translated_images") or {}).items():
        if not isinstance(val, dict):
            continue
        parts = key.split("|")
        fname = parts[0]
        lang = parts[1] if len(parts) > 1 else ""
        ver = parts[2] if len(parts) > 2 else "v1"
        eng = parts[3] if len(parts) > 3 else ("ai" if _version_num(ver) >= 2 else "")
        k = (fname, eng)
        n = _version_num(ver)
        if k not in newest or n > newest[k][0]:
            newest[k] = (n, key, {**val, "_lang": lang, "_ver": ver, "_engine": eng})
    top: dict[str, int] = {}
    for (fname, _eng), v in newest.items():
        top[fname] = max(top.get(fname, 0), v[0])
    rows = [dict(v[2], _key=v[1], _file=k[0]) for k, v in newest.items() if v[0] == top[k[0]]]
    rows.sort(key=lambda r: (r["_file"], r["_engine"]))
    return rows


def _thumb(path: str) -> str:
    if not path or not os.path.isfile(path):
        return ""
    try:
        from PIL import Image

        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((THUMB_SIDE, THUMB_SIDE))
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=85)
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        logger.debug("Thumbnail failed for %s", path, exc_info=True)
        return ""


def summarize(rows: list[dict], unchecked: int = 0) -> dict:
    s = {"total": len(rows), "applied": 0, "labels": 0, "mixed": 0, "kept_original": 0, "no_text": 0, "skip_small": 0,
         "unchecked": unchecked}
    for r in rows:
        st = r.get("status", "")
        if st == "applied":
            s["applied"] += 1
            s["labels"] += int(r.get("replaced") or 0)
            if any(lb.get("status") not in _OK_LABEL for lb in r.get("labels") or []):
                s["mixed"] += 1
        else:
            s["kept_original"] += 1
            if st in ("no_text", "skip_small"):
                s[st] += 1
    return s


def why_original(r: dict) -> str:
    st = r.get("status", "")
    if st == "applied":
        return ""
    if st in ("no_text", "skip_small"):
        return STATUS_TEXT[st]
    bad = [lb for lb in r.get("labels") or [] if lb.get("status") not in _OK_LABEL + ("rolled_back",)]
    if bad:
        return "; ".join(f"„{lb.get('text', '')}”: {LABEL_TEXT.get(lb.get('status', ''), lb.get('status', '') or '?')}"
                         for lb in bad[:4])
    return "zasada „wszystko albo nic”"


def _e(x) -> str:
    return html.escape(str(x if x is not None else ""))


def render_html(book_name: str, rows: list[dict], images_dir: str, summary: dict, unchecked_files: list[str]) -> str:
    orig_dir = os.path.join(images_dir, "_orig_img") if images_dir else ""
    s = summary
    head = (f"Ilustracje: przetłumaczono {s['applied']} szt. ({s['labels']} napisów; mieszane: {s['mixed']}) | "
            f"w oryginale: {s['kept_original']} (bez napisów: {s['no_text']}, za małe: {s['skip_small']}) | "
            f"bez wpisu w cache: {s['unchecked']}")
    out = [
        "<!DOCTYPE html><html lang=\"pl\"><head><meta charset=\"utf-8\">",
        f"<title>Raport ilustracji — {_e(book_name)}</title>",
        "<style>body{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#1d2430;background:#f6f7f9}"
        "h1{font-size:22px;margin:0 0 4px}.sum{background:#fff;border:1px solid #d9dde3;border-radius:8px;padding:10px 14px;margin:12px 0 20px}"
        ".card{background:#fff;border:1px solid #d9dde3;border-radius:8px;padding:12px 14px;margin:0 0 16px}"
        ".card h2{font-size:16px;margin:0 0 8px}.st{display:inline-block;padding:1px 8px;border-radius:10px;font-size:12px;margin-left:6px}"
        ".applied{background:#d8f3dc;color:#1b5e20}.kept_original,.no_text,.skip_small{background:#fff1d6;color:#7a4b00}.none{background:#eceff3;color:#444}"
        ".imgs{display:flex;gap:14px;flex-wrap:wrap}.imgs figure{margin:0}.imgs img{max-width:420px;max-height:420px;border:1px solid #ccd}"
        "figcaption{font-size:12px;color:#556}table{border-collapse:collapse;margin-top:10px;font-size:13px;width:100%}"
        "th,td{border:1px solid #dde1e6;padding:3px 7px;text-align:left;vertical-align:top}th{background:#f0f2f5}"
        ".bad{color:#a12}.why{color:#7a4b00;margin:6px 0 0}.muted{color:#667;font-size:12px}</style></head><body>",
        f"<h1>🖼️ Raport ilustracji — {_e(book_name)}</h1>",
        f"<div class=\"muted\">Wygenerowano {datetime.now():%Y-%m-%d %H:%M} | folder grafik: {_e(images_dir or '—')}</div>",
        f"<div class=\"sum\">{_e(head)}</div>",
    ]
    for r in rows:
        fname = r["_file"]
        st = r.get("status", "")
        eng = {"ocr": "RapidOCR", "ai": "AIOCR"}.get(r.get("_engine", ""), r.get("_engine", "") or "—")
        before = os.path.join(orig_dir, fname) if orig_dir and os.path.isfile(os.path.join(orig_dir, fname)) else \
            (os.path.join(images_dir, fname) if images_dir else "")
        after = os.path.join(images_dir, fname) if images_dir else ""
        out.append(f"<div class=\"card\"><h2>{_e(fname)}<span class=\"st {_e(st or 'none')}\">"
                   f"{_e(STATUS_TEXT.get(st, st))}</span> <span class=\"muted\">{_e(eng)} · {_e(r.get('engine', ''))} · "
                   f"{_e(r.get('_key', ''))}</span></h2>")
        tb, ta = _thumb(before), (_thumb(after) if st == "applied" else "")
        if tb or ta:
            out.append("<div class=\"imgs\">")
            if tb:
                out.append(f"<figure><img src=\"{tb}\" alt=\"przed\"><figcaption>przed (oryginał)</figcaption></figure>")
            if ta:
                out.append(f"<figure><img src=\"{ta}\" alt=\"po\"><figcaption>po (w książce)</figcaption></figure>")
            out.append("</div>")
        why = why_original(r)
        if why:
            out.append(f"<div class=\"why\">Powód: {_e(why)}</div>")
        labels = r.get("labels") or []
        if labels:
            out.append("<table><tr><th>Tekst</th><th>Tłumaczenie</th><th>Status</th><th>Odczyt kontrolny</th></tr>")
            for lb in labels:
                ls = lb.get("status", "")
                cls = "" if ls in _OK_LABEL else " class=\"bad\""
                out.append(f"<tr><td>{_e(lb.get('text'))}</td><td>{_e(lb.get('translation'))}</td>"
                           f"<td{cls}>{_e(LABEL_TEXT.get(ls, ls))}</td><td>{_e(lb.get('readback', ''))}</td></tr>")
            out.append("</table>")
            if r.get("total") is not None:
                out.append(f"<div class=\"muted\">wpisano {_e(r.get('replaced', 0))}/{_e(r.get('total'))}</div>")
        out.append("</div>")
    if unchecked_files:
        out.append("<div class=\"card\"><h2>Bez wpisu w cache (nie sprawdzano albo błąd odczytu — błędy nie są "
                   "zapisywane)</h2><div class=\"muted\">" + ", ".join(_e(f) for f in unchecked_files) + "</div></div>")
    out.append("</body></html>")
    return "\n".join(out)


def build_image_report(book_dir: str, out_path: str = "") -> dict:
    """-> {'ok': True, 'path': <html>, 'summary': {...}, 'summary_text': str} or {'ok': False, 'error': str}."""
    book_dir = os.path.abspath(book_dir or "")
    if not os.path.isdir(book_dir):
        return {"ok": False, "error": f"Nie znaleziono folderu: {book_dir}"}
    prog_path = find_progress_file(book_dir)
    if not prog_path:
        return {"ok": False, "error": "Brak pliku postępu (*_progress.json) w folderze książki."}
    try:
        with open(prog_path, "r", encoding="utf-8") as f:
            progress = json.load(f)
    except Exception as err:
        return {"ok": False, "error": f"Nie da się odczytać pliku postępu: {err}"}
    rows = collect_entries(progress if isinstance(progress, dict) else {})
    if not rows:
        return {"ok": False, "error": "Ta książka nie ma zapisanych wyników tłumaczenia ilustracji "
                                      "(funkcja RapidOCR / AIOCR nie była włączona)."}
    names = sorted({r["_file"] for r in rows})
    images_dir = find_images_dir(book_dir, names)
    unchecked: list[str] = []
    if images_dir:
        for fn in sorted(os.listdir(images_dir)):
            if fn.lower().endswith(_IMG_EXT) and fn not in names and "_cover." not in fn.lower():
                unchecked.append(fn)
    summary = summarize(rows, len(unchecked))
    if not out_path:
        out_dir = os.path.join(book_dir, REPORT_DIR_NAME)
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, f"ilustracje_{datetime.now():%Y-%m-%d_%H-%M-%S}.html")
    page = render_html(os.path.basename(book_dir.rstrip("\\/")), rows, images_dir, summary, unchecked)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(page)
    text = (f"Przetłumaczono {summary['applied']} ({summary['labels']} napisów), w oryginale {summary['kept_original']} "
            f"(bez napisów {summary['no_text']}, za małe {summary['skip_small']}), bez wpisu {summary['unchecked']}.")
    return {"ok": True, "path": out_path, "summary": summary, "summary_text": text}
