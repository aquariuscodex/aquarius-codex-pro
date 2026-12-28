"""AQUARIUS CODEX PRO — AIOCR · STABILNE API DLA PROGRAMÓW ZEWNĘTRZNYCH (v2.11.0, Plan 5F).

Punkt integracji dla Hybrid AI Book Translator i innych narzędzi:
- bez zależności GUI (webview/tkinter), bez `sys.exit`, bez `print` (wyłącznie callback `log`),
- ścieżka katalogu AIOCR wykrywana automatycznie względem tego pliku (`__file__`), bez ścieżek absolutnych,
- stabilny kontrakt:
    - `AIOCR_API_VERSION = "1"`
    - `audit_images(paths, cfg=None) -> list[dict]`
    - `translate_images(paths, out_dir, cfg=None, log=None, progress=None, stop=None, ai=None) -> list[dict]`
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import sys
import tempfile
from types import SimpleNamespace
from typing import Callable, Iterable

AIOCR_API_VERSION = "1"

_AIOCR_DIR = os.path.dirname(os.path.abspath(__file__))
if _AIOCR_DIR not in sys.path:
    sys.path.insert(0, _AIOCR_DIR)

import aiocr_enhance as _enhance
import aiocr_translate as _engine

DEFAULT_GLOSSARY_PATH = os.path.join(_AIOCR_DIR, "aiocr_glosariusz.txt")


def _noop_log(_msg: str = "") -> None:
    return None


def _normalize_paths(paths: str | Iterable[str] | None) -> list[str]:
    """Rozwija pojedynczą ścieżkę lub kolekcję plików/katalogów do uporządkowanej listy plików obrazów."""
    if not paths:
        return []
    raw_list = [paths] if isinstance(paths, (str, os.PathLike)) else list(paths)
    out: list[str] = []
    for item in raw_list:
        p = os.fspath(item)
        if os.path.isdir(p):
            for f in sorted(glob.glob(os.path.join(p, "*"))):
                if f.lower().endswith(_engine.IMG_EXT) and os.path.isfile(f):
                    out.append(os.path.abspath(f))
        else:
            out.append(os.path.abspath(p))
    return out


def _prepare_glossary_file(glossary_cfg, work_dir: str) -> tuple[str, str | None]:
    """Zamienia konfigurację glosariusza (ścieżka, lista par `[(en, pl)]`, słownik lub None)
    na ścieżkę pliku zrozumiałą dla `aiocr_translate.run()`. Zwraca `(ścieżka, plik_tymczasowy_do_usunięcia)`."""
    if glossary_cfg is None:
        return (DEFAULT_GLOSSARY_PATH if os.path.isfile(DEFAULT_GLOSSARY_PATH) else ""), None
    if isinstance(glossary_cfg, (str, os.PathLike)):
        return os.fspath(glossary_cfg), None

    pairs: list[tuple[str, str]] = []
    if isinstance(glossary_cfg, dict):
        for k, v in glossary_cfg.items():
            ks, vs = str(k).strip(), str(v).strip()
            if ks and vs:
                pairs.append((ks, vs))
    else:
        for entry in glossary_cfg:
            if isinstance(entry, (list, tuple)) and len(entry) >= 2:
                ks, vs = str(entry[0]).strip(), str(entry[1]).strip()
                if ks and vs:
                    pairs.append((ks, vs))

    if not pairs:
        return (DEFAULT_GLOSSARY_PATH if os.path.isfile(DEFAULT_GLOSSARY_PATH) else ""), None

    # Merge default AIOCR glossary as base, then override with book-specific glossary pairs
    merged: dict[str, tuple[str, str]] = {}
    if os.path.isfile(DEFAULT_GLOSSARY_PATH):
        try:
            with open(DEFAULT_GLOSSARY_PATH, "r", encoding="utf-8") as df:
                for raw_ln in df:
                    ln = raw_ln.strip()
                    if not ln or ln.startswith("#") or "=" not in ln:
                        continue
                    dk, dv = ln.split("=", 1)
                    dk, dv = dk.strip(), dv.strip()
                    if dk and dv:
                        merged[dk.lower()] = (dk, dv)
        except Exception:
            pass
    for ks, vs in pairs:
        merged[ks.lower()] = (ks, vs)

    os.makedirs(work_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix="_aiocr_api_glossary_", suffix=".txt", dir=work_dir)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        for ks, vs in merged.values():
            f.write(f"{ks} = {vs}\n")
    return tmp_path, tmp_path


def _sync_cache_in(cache_dir: str, out_dir: str) -> tuple[str, str] | None:
    """Jeśli `cache_dir` jest podany i inny niż `out_dir`, wczytuje pamięć tłumaczeń z `cache_dir` do `out_dir`."""
    if not cache_dir:
        return None
    cdir = os.path.abspath(cache_dir)
    odir = os.path.abspath(out_dir)
    if cdir == odir:
        return None
    os.makedirs(cdir, exist_ok=True)
    os.makedirs(odir, exist_ok=True)
    src = os.path.join(cdir, "aiocr_pamiec_tlumaczen.json")
    dst = os.path.join(odir, "aiocr_pamiec_tlumaczen.json")
    if os.path.isfile(src):
        try:
            shutil.copy2(src, dst)
        except Exception:
            pass
    return src, dst


def _sync_cache_out(pair: tuple[str, str] | None) -> None:
    """Odkłada zaktualizowaną pamięć tłumaczeń z `out_dir` z powrotem do `cache_dir`."""
    if not pair:
        return
    src, dst = pair
    if os.path.isfile(dst):
        try:
            shutil.copy2(dst, src)
        except Exception:
            pass


def audit_images(paths: str | Iterable[str], cfg: dict | None = None) -> list[dict]:
    """v2.11.0 (5F): sam audyt obrazków (bez modeli AI, bez sieci, bez `print`/`sys.exit`).

    Zwraca listę słowników — po jednym na obrazek:
      `plik`, `sciezka`, `pomiary`, `receptura`, `powody`, `typ`, `pewnosc` (+ opcjonalnie `blad`).
    """
    _ = cfg  # zarezerwowane na przyszłe progi w cfg bez łamania sygnatury
    img_paths = _normalize_paths(paths)
    results: list[dict] = []
    for p in img_paths:
        try:
            img = _engine._open_rgb(p)
            aud = _enhance.audit_image(img, p)
            entry = dict(aud)
            entry["sciezka"] = p
            entry["api_version"] = AIOCR_API_VERSION
            results.append(entry)
        except Exception as e:
            results.append({
                "plik": os.path.basename(p),
                "sciezka": p,
                "pomiary": {},
                "receptura": [],
                "powody": [],
                "typ": "nieznany",
                "pewnosc": 0.0,
                "blad": f"{type(e).__name__}: {e}",
                "api_version": AIOCR_API_VERSION,
            })
    return results


def translate_images(
    paths: str | Iterable[str],
    out_dir: str,
    cfg: dict | None = None,
    log: Callable[[str], None] | None = None,
    progress: Callable[[int], None] | None = None,
    stop=None,
    ai=None,
) -> list[dict]:
    """v2.11.0 (5F): tłumaczenie listy obrazków przez silnik AIOCR bez GUI, `print` i `sys.exit`.

    Parametry:
      - `paths`: ścieżka lub lista ścieżek plików/katalogów z obrazkami,
      - `out_dir`: katalog wyjściowy dla przetłumaczonych obrazków i raportu,
      - `cfg`: słownik opcji (`api_url`, `vision_model`, `translate_model`, `api_key`, `target_lang`,
        `context`, `glossary` jako lista par `(en, pl)` / dict / ścieżka, `tryb_modeli`, `jakosc`,
        `cache_dir`, `detector`, `timeout`, `dry_run`),
      - `log`: callback `log(str)` (domyślnie cisza — brak `print`),
      - `progress`: callback `progress(int 0..100)`,
      - `stop`: `threading.Event` do bezpiecznego przerwania po bieżącym obrazku,
      - `ai`: opcjonalna instancja/atrapa klienta AI (do testów bez sieci).

    Zwraca listę wyników — po jednym słowniku na wejściowy obrazek:
      `plik`, `sciezka`, `status`, `liczba_napisow`, `liczba_blokow`, `sciezka_po`,
      `sciezka_podglad_po`, `sciezka_ramki`, `receptura`, `typ`, `bledy`, `raport`, `api_version`.
    """
    log_fn = log if callable(log) else _noop_log
    cfg_d = dict(cfg or {})
    img_paths = _normalize_paths(paths)
    if not img_paths:
        return []

    out_abs = os.path.abspath(out_dir)
    os.makedirs(out_abs, exist_ok=True)

    tryb_modeli = str(cfg_d.get("tryb_modeli", "auto") or "auto").strip().lower()
    if tryb_modeli not in ("auto", "razem", "po-kolei"):
        tryb_modeli = "auto"
    jakosc = str(cfg_d.get("jakosc", "wylacz") or "wylacz").strip().lower()
    if jakosc not in ("wylacz", "auto", "zawsze"):
        jakosc = "wylacz"
    detector = str(cfg_d.get("detector", "hybrid") or "hybrid").strip().lower()
    if detector not in ("hybrid", "pixel"):
        detector = "hybrid"

    glossary_path, tmp_glossary = _prepare_glossary_file(cfg_d.get("glossary"), out_abs)
    cache_pair = _sync_cache_in(str(cfg_d.get("cache_dir") or ""), out_abs)

    ns = SimpleNamespace(
        input=img_paths,
        out=out_abs,
        api_url=str(cfg_d.get("api_url") or _engine.DEFAULT_API_URL).strip(),
        vision_model=str(cfg_d.get("vision_model") or _engine.DEFAULT_VISION_MODEL).strip(),
        translate_model=str(cfg_d.get("translate_model") or _engine.DEFAULT_TRANSLATE_MODEL).strip(),
        api_key=str(cfg_d.get("api_key", os.environ.get("AQUARIUS_AIOCR_API_KEY", "")) or ""),
        target_lang=str(cfg_d.get("target_lang") or "pl").strip(),
        context=str(cfg_d.get("context") or "illustrated book").strip(),
        glossary=glossary_path,
        timeout=int(cfg_d.get("timeout", 300) or 300),
        limit=int(cfg_d.get("limit", 0) or 0),
        dry_run=bool(cfg_d.get("dry_run", False)),
        detector=detector,
        tryb_modeli=tryb_modeli,
        jakosc=jakosc,
    )

    try:
        run_res = _engine.run(ns, ai=ai, log=log_fn, progress=progress, stop=stop)
    except Exception as e:
        err_txt = f"{type(e).__name__}: {e}"
        log_fn(f"AIOCR API błąd: {err_txt}")
        return [
            {
                "plik": os.path.basename(p),
                "sciezka": p,
                "status": "blad",
                "liczba_napisow": 0,
                "liczba_blokow": 0,
                "sciezka_po": "",
                "sciezka_podglad_po": "",
                "sciezka_ramki": "",
                "receptura": [],
                "typ": "nieznany",
                "bledy": [err_txt],
                "raport": "",
                "api_version": AIOCR_API_VERSION,
            }
            for p in img_paths
        ]
    finally:
        _sync_cache_out(cache_pair)
        if tmp_glossary and os.path.isfile(tmp_glossary):
            try:
                os.remove(tmp_glossary)
            except Exception:
                pass

    report_html = str(run_res.get("report") or "")
    rep_dir = os.path.dirname(report_html) if report_html else ""
    raw_results: list[dict] = []
    wyniki_json = os.path.join(rep_dir, "wyniki.json") if rep_dir else ""
    if wyniki_json and os.path.isfile(wyniki_json):
        try:
            with open(wyniki_json, encoding="utf-8") as f:
                raw_results = list(json.load(f).get("results") or [])
        except Exception:
            raw_results = []

    out_items: list[dict] = []
    for idx, p in enumerate(img_paths):
        rec = raw_results[idx] if idx < len(raw_results) else None
        if rec is None:
            out_items.append({
                "plik": os.path.basename(p),
                "sciezka": p,
                "status": "pominieto",
                "liczba_napisow": 0,
                "liczba_blokow": 0,
                "sciezka_po": "",
                "sciezka_podglad_po": "",
                "sciezka_ramki": "",
                "receptura": [],
                "typ": "nieznany",
                "bledy": [],
                "raport": report_html,
                "api_version": AIOCR_API_VERSION,
            })
            continue

        blocks = rec.get("blocks") or []
        n_tr = sum(1 for b in blocks if b.get("status") == "przetłumaczono")
        err_msg = str(rec.get("error") or "").strip()
        bledy = [err_msg] if err_msg else []
        audit = rec.get("audit") or {}
        thumb_out = str(rec.get("thumb_out") or "")
        thumb_in = str(rec.get("thumb_in") or "")
        out_path = str(rec.get("out") or "")
        if bledy:
            status = "blad"
        elif n_tr > 0:
            status = "przetlumaczono"
        else:
            status = "bez_zmian"

        out_items.append({
            "plik": str(rec.get("file") or os.path.basename(p)),
            "sciezka": p,
            "status": status,
            "liczba_napisow": int(n_tr),
            "liczba_blokow": int(len(blocks)),
            "sciezka_po": out_path,
            "sciezka_podglad_po": os.path.join(rep_dir, thumb_out) if (rep_dir and thumb_out) else "",
            "sciezka_ramki": os.path.join(rep_dir, thumb_in) if (rep_dir and thumb_in) else "",
            "receptura": list(audit.get("receptura") or []),
            "typ": str(audit.get("typ") or "nieznany"),
            "bledy": bledy,
            "raport": report_html,
            "api_version": AIOCR_API_VERSION,
        })
    return out_items
