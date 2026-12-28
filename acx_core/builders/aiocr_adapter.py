"""Adapter integrating standalone Aquarius Codex AIOCR (API v1) as illustration engine for PRO."""

from __future__ import annotations

import importlib
import importlib.util
import json
import logging
import os
import re
import shutil
import sys
import time
from typing import Any, Callable, Sequence

from acx_core import runtime
from acx_core.builders.image_translate import (
    load_glossary_pairs,
    sort_image_vision_chain,
    translate_book_images_safe,
)
from acx_core.llm.router import _is_google_translate_engine
from acx_core.paths import APP_DIR, CACHE_DIR

logger = logging.getLogger(__name__)

SUPPORTED_AIOCR_API_VERSION = "1"
AIOCR_CACHE_VERSION = "v8"
DEFAULT_AIOCR_API_URL = "http://127.0.0.1:1234/v1"
DEFAULT_AIOCR_VISION_MODEL = "qwen/qwen3-vl-4b"
DEFAULT_AIOCR_TRANSLATE_MODEL = "google/gemma-4-12b-qat"

BOOK_KIND_CONTEXT_MAP: dict[str, str] = {
    "scientific": "science and technical textbook with diagrams, formulas and charts",
    "manual": "practical manual and step-by-step technical guide with labeled illustrations",
    "nonfiction": "illustrated nonfiction book",
    "fiction": "illustrated fiction book",
    "unknown": "illustrated book",
}

def _has_aiocr_api_file(folder: str) -> bool:
    if not folder:
        return False
    try:
        return os.path.isfile(os.path.join(folder, "aiocr_api.py"))
    except OSError:
        return False


def discover_aiocr_dir(aiocr_dir: str = "", app_dir: str | None = None) -> str:
    """Locate AIOCR directory: 1) explicit path, 2) built-in <PRO>/AIOCR Translator, 3) legacy named siblings."""
    candidates: list[str] = []
    # 1) Explicitly provided folder (argument, runtime setting, environment variable)
    for raw in (
        aiocr_dir,
        getattr(runtime, "AIOCR_DIR", ""),
        os.environ.get("AQUARIUS_AIOCR_DIR", ""),
        os.environ.get("AIOCR_DIR", ""),
    ):
        cleaned = str(raw or "").strip().strip('"').strip("'")
        if cleaned:
            candidates.append(cleaned)

    base_app = os.path.abspath(app_dir or APP_DIR)
    # 2) Built-in folder inside PRO
    candidates.append(os.path.join(base_app, "AIOCR Translator"))

    # 3) Legacy known neighbor names (compatibility only — no directory scanning of the disk)
    parent = os.path.dirname(base_app)
    grandparent = os.path.dirname(parent) if parent and os.path.dirname(parent) != parent else ""
    for root in [r for r in (parent, grandparent) if r]:
        for rel in (
            "Aquarius Codex AIOCR",
            "AIOCR",
            "aiocr",
            os.path.join("Aquarius Ideas", "Aquarius Codex AIOCR"),
            os.path.join("Aquarius Ideas", "AIOCR"),
        ):
            candidates.append(os.path.join(root, rel))

    for cand in candidates:
        try:
            abs_cand = os.path.abspath(cand)
        except OSError:
            continue
        if _has_aiocr_api_file(abs_cand):
            return abs_cand

    return ""


def _validate_aiocr_module(mod: Any) -> tuple[bool, str]:
    if mod is None:
        return False, "brak modułu aiocr_api"
    ver = str(getattr(mod, "AIOCR_API_VERSION", "") or "").strip()
    if ver != SUPPORTED_AIOCR_API_VERSION:
        return False, f"niezgodna wersja AIOCR_API_VERSION={ver!r} (wymagana {SUPPORTED_AIOCR_API_VERSION!r})"
    for fn_name in ("audit_images", "translate_images"):
        if not callable(getattr(mod, fn_name, None)):
            return False, f"brak funkcji {fn_name}() w aiocr_api"
    return True, ""


def load_aiocr_api(
    aiocr_dir: str = "",
    app_dir: str | None = None,
    api_module: Any | None = None,
) -> tuple[Any | None, str]:
    """Import and validate aiocr_api (API v1). Returns (module, '') or (None, reason)."""
    if api_module is not None:
        ok, reason = _validate_aiocr_module(api_module)
        return (api_module, "") if ok else (None, reason)

    resolved_dir = discover_aiocr_dir(aiocr_dir=aiocr_dir, app_dir=app_dir)
    if not resolved_dir:
        return (
            None,
            "nie znaleziono katalogu AIOCR (brak wbudowanego folderu 'AIOCR Translator' w katalogu programu "
            "oraz brak prawidłowej ścieżki w AIOCR_DIR / AQUARIUS_AIOCR_DIR)",
        )

    api_file = os.path.join(resolved_dir, "aiocr_api.py")
    if resolved_dir not in sys.path:
        sys.path.insert(0, resolved_dir)

    try:
        existing = sys.modules.get("aiocr_api")
        existing_file = os.path.abspath(getattr(existing, "__file__", "") or "") if existing else ""
        if existing is not None and existing_file == os.path.abspath(api_file):
            mod = existing
        elif existing is not None and existing_file and existing_file != os.path.abspath(api_file):
            spec = importlib.util.spec_from_file_location("aiocr_api", api_file)
            if spec is None or spec.loader is None:
                return None, f"nie można utworzyć specyfikacji modułu dla {api_file}"
            mod = importlib.util.module_from_spec(spec)
            sys.modules["aiocr_api"] = mod
            spec.loader.exec_module(mod)
        else:
            mod = importlib.import_module("aiocr_api")
    except Exception as err:
        return None, f"błąd importu aiocr_api z {resolved_dir}: {type(err).__name__}: {err}"

    ok, reason = _validate_aiocr_module(mod)
    if not ok:
        return None, reason
    return mod, ""


def normalize_glossary_pairs(glossary: Any) -> list[tuple[str, str]]:
    """Convert glossary path, dict, or sequence into a clean list of (source, target) pairs."""
    if not glossary:
        return []
    if isinstance(glossary, str):
        return load_glossary_pairs(glossary)
    if isinstance(glossary, dict):
        out_d: list[tuple[str, str]] = []
        for k, v in glossary.items():
            sk, sv = str(k or "").strip(), str(v or "").strip()
            if sk and sv:
                out_d.append((sk, sv))
        return out_d
    if isinstance(glossary, (list, tuple)):
        out_l: list[tuple[str, str]] = []
        for item in glossary:
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                sa, sb = str(item[0] or "").strip(), str(item[1] or "").strip()
                if sa and sb:
                    out_l.append((sa, sb))
            elif isinstance(item, dict):
                sa = str(item.get("original") or item.get("src") or "").strip()
                sb = str(
                    item.get("human_edit")
                    or item.get("ai_edit")
                    or item.get("translation")
                    or item.get("dst")
                    or ""
                ).strip()
                if sa and sb:
                    out_l.append((sa, sb))
        return out_l
    return []


def map_book_kind_to_context(book_kind: str | None) -> str:
    """Map PRO book_profile kind to AIOCR context string."""
    key = str(book_kind or "unknown").strip().lower()
    return BOOK_KIND_CONTEXT_MAP.get(key, BOOK_KIND_CONTEXT_MAP["unknown"])


def _clean_llm_engines(chain: Sequence[dict] | None) -> list[dict]:
    out: list[dict] = []
    for eng in chain or []:
        if not isinstance(eng, dict):
            continue
        if _is_google_translate_engine(eng):
            continue
        url = str(eng.get("api_url") or "").strip().rstrip("/")
        model = str(eng.get("model_id") or "").strip()
        if url and model:
            out.append({
                "name": str(eng.get("name") or "Engine").strip(),
                "api_url": url,
                "api_key": str(eng.get("api_key") or "local").strip() or "local",
                "model_id": model,
            })
    return out


def build_aiocr_cfg(
    vision_chain: Sequence[dict] | None = None,
    text_chain: Sequence[dict] | None = None,
    target_lang: str = "pl",
    glossary: Any = None,
    book_kind: str = "unknown",
    cache_dir: str = "",
    timeout: int = 300,
    dry_run: bool = False,
    tryb_modeli: str = "",
    jakosc: str = "",
    detector: str = "",
) -> dict[str, Any]:
    """Build AIOCR API v1 configuration dict from PRO chains, glossary and book kind."""
    v_clean = _clean_llm_engines(vision_chain)
    t_clean = _clean_llm_engines(text_chain)

    v_eng = v_clean[0] if v_clean else None
    t_eng = None
    if v_eng and t_clean:
        # AIOCR API v1 talks to ONE server (api_url): the translation model must live on the same server as
        # the Vision model. A text engine from another server (e.g. deepseek-chat in the cloud while Vision is
        # LM Studio) would be requested from the wrong server -> no translation. Then the fallback below decides.
        v_url_low = v_eng["api_url"].lower()
        t_eng = next((e for e in t_clean if e["api_url"].lower() == v_url_low), None)
    elif t_clean:
        # no Vision engine: only a local text server can also hold the default Vision model
        t_eng = next((e for e in t_clean if e["api_url"].lower().startswith("http://")), None)

    if v_eng:
        api_url = v_eng["api_url"]
        api_key = v_eng["api_key"]
        vision_model = v_eng["model_id"]
    elif t_eng:
        api_url = t_eng["api_url"]
        api_key = t_eng["api_key"]
        vision_model = DEFAULT_AIOCR_VISION_MODEL
    else:
        api_url = DEFAULT_AIOCR_API_URL
        api_key = "local"
        vision_model = DEFAULT_AIOCR_VISION_MODEL

    translate_model = (
        t_eng["model_id"]
        if t_eng
        else (v_eng["model_id"] if v_eng and not api_url.lower().startswith("http://") else DEFAULT_AIOCR_TRANSLATE_MODEL)
    )

    resolved_tryb = (tryb_modeli or os.environ.get("AQUARIUS_AIOCR_TRYB_MODELI", "auto")).strip().lower()
    if resolved_tryb not in ("auto", "razem", "po-kolei"):
        resolved_tryb = "auto"

    resolved_jakosc = (jakosc or os.environ.get("AQUARIUS_AIOCR_JAKOSC", "wylacz")).strip().lower()
    if resolved_jakosc not in ("wylacz", "auto", "zawsze"):
        resolved_jakosc = "wylacz"

    resolved_detector = (detector or os.environ.get("AQUARIUS_AIOCR_DETECTOR", "hybrid")).strip().lower()
    if resolved_detector not in ("hybrid", "pixel"):
        resolved_detector = "hybrid"

    resolved_cache = cache_dir or os.path.join(CACHE_DIR, "aiocr")

    return {
        "api_url": api_url,
        "api_key": api_key,
        "vision_model": vision_model,
        "translate_model": translate_model,
        "target_lang": (target_lang or "pl").strip().lower()[:5] or "pl",
        "context": map_book_kind_to_context(book_kind),
        "timeout": max(30, int(timeout or 300)),
        "dry_run": bool(dry_run),
        "glossary": normalize_glossary_pairs(glossary),
        "tryb_modeli": resolved_tryb,
        "jakosc": resolved_jakosc,
        "detector": resolved_detector,
        "cache_dir": resolved_cache,
    }


def collect_referenced_images(chunk_sections: Sequence[str] | None, images_dir: str) -> list[str]:
    """Collect ordered unique image filenames referenced in chunk_sections (or all images if None)."""
    if not images_dir or not os.path.isdir(images_dir):
        return []
    if chunk_sections is None:
        img_exts = (".png", ".jpg", ".jpeg", ".webp", ".bmp")
        return sorted(
            fn
            for fn in os.listdir(images_dir)
            if fn.lower().endswith(img_exts)
            and "_cover." not in fn.lower()
            and os.path.isfile(os.path.join(images_dir, fn))
        )
    ref_files: list[str] = []
    seen: set[str] = set()
    for sec in chunk_sections:
        for m in re.finditer(r'<img\b[^>]*\bsrc=["\']([^"\']+)["\']', sec or "", flags=re.IGNORECASE):
            fname = os.path.basename(m.group(1).split("?")[0])
            if (
                fname
                and fname not in seen
                and "_cover." not in fname.lower()
                and os.path.isfile(os.path.join(images_dir, fname))
            ):
                seen.add(fname)
                ref_files.append(fname)
    return ref_files


def summarize_images_audit(audits: Sequence[dict]) -> dict[str, Any]:
    """Summarize AIOCR audit_images list for plan generation (Stage 3 recipe)."""
    to_translate = 0
    to_skip = 0
    reasons: dict[str, int] = {}
    skip_recipes = {"pomin", "skip", "brak", "none", "photo_no_text", "empty"}

    for item in audits or []:
        if not isinstance(item, dict):
            continue
        err = str(item.get("blad") or "").strip()
        recipe = str(item.get("receptura") or "").strip().lower()
        item_reasons = item.get("powody") or []
        if err:
            to_skip += 1
            reasons["błąd odczytu"] = reasons.get("błąd odczytu", 0) + 1
        elif recipe in skip_recipes or any(
            tok in recipe for tok in ("pomin", "bez_napisow", "brak_tekstu", "skip")
        ):
            to_skip += 1
            r_lbl = (
                str(item_reasons[0]).strip()
                if isinstance(item_reasons, list) and item_reasons
                else (recipe or str(item.get("typ") or "brak napisów"))
            )
            reasons[r_lbl] = reasons.get(r_lbl, 0) + 1
        else:
            to_translate += 1

    return {
        "total": len(audits or []),
        "to_translate": to_translate,
        "to_skip": to_skip,
        "skip_reasons": reasons,
    }


def audit_book_images_aiocr(
    image_paths: Sequence[str],
    cfg: dict[str, Any] | None = None,
    aiocr_dir: str = "",
    app_dir: str | None = None,
    api_module: Any | None = None,
) -> dict[str, Any]:
    """Run fast model-free AIOCR audit_images (<0.5s/image) and return summary + raw audits."""
    api, err = load_aiocr_api(aiocr_dir=aiocr_dir, app_dir=app_dir, api_module=api_module)
    if api is None:
        return {"ok": False, "error": err, "audits": [], "total": 0, "to_translate": 0, "to_skip": 0, "skip_reasons": {}}
    paths = [os.path.abspath(p) for p in (image_paths or []) if p and os.path.isfile(p)]
    if not paths:
        return {"ok": True, "audits": [], "total": 0, "to_translate": 0, "to_skip": 0, "skip_reasons": {}}
    try:
        audits = list(api.audit_images(paths, cfg or {}) or [])
    except Exception as exc:
        return {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "audits": [],
            "total": len(paths),
            "to_translate": 0,
            "to_skip": 0,
            "skip_reasons": {},
        }
    summary = summarize_images_audit(audits)
    return {"ok": True, "audits": audits, **summary}


def _persist_json_artifact(src_candidates: Sequence[str], dst_path: str, fallback_data: Any) -> str:
    parent = os.path.dirname(dst_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    for cand in src_candidates:
        if cand and os.path.isfile(cand) and os.path.abspath(cand) != os.path.abspath(dst_path):
            shutil.copy2(cand, dst_path)
            return dst_path
        if cand and os.path.isfile(cand) and os.path.abspath(cand) == os.path.abspath(dst_path):
            return dst_path
    with open(dst_path, "w", encoding="utf-8") as fh:
        json.dump(fallback_data, fh, indent=2, ensure_ascii=False)
    return dst_path


def _server_models(api_url: str, api_key: str = "") -> list[str]:
    """Ids the local server can serve (LM Studio lists every installed model and loads it on demand)."""
    import urllib.request

    base = api_url.rstrip("/")
    for suffix in ("/chat/completions", "/completions"):
        if base.lower().endswith(suffix):
            base = base[: -len(suffix)]
            break
    req = urllib.request.Request(base + "/models", headers={"Authorization": f"Bearer {api_key or 'local'}"})
    with urllib.request.urlopen(req, timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    return [str(m.get("id")) for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]


def _lms_loaded_models() -> list[str]:
    """Read currently loaded LM Studio model identifiers via `lms ps --json` (read-only, never unloads)."""
    import subprocess

    lms_exe = shutil.which("lms")
    if not lms_exe:
        return []
    flags = 0x08000000 if sys.platform == "win32" else 0
    try:
        proc = subprocess.run(
            [lms_exe, "ps", "--json"],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=flags,
        )
        if proc.returncode != 0 or not (proc.stdout or "").strip():
            return []
        payload = json.loads(proc.stdout)
        items = payload if isinstance(payload, list) else (payload.get("models") or payload.get("data") or [])
        out: list[str] = []
        for it in items:
            if not isinstance(it, dict):
                continue
            for key in ("identifier", "modelKey", "id", "path"):
                val = str(it.get(key) or "").strip()
                if val and val not in out:
                    out.append(val)
        return out
    except Exception:
        return []


def _norm_model_core(model_id: str) -> str:
    """Normalize provider prefix, case and quantization/tag suffixes for local model matching."""
    s = str(model_id or "").strip().lower()
    s = s.split(":", 1)[0].split("@", 1)[0]
    s = s.rsplit("/", 1)[-1]
    s = re.sub(r"[-_](?:q\d(?:_[a-z0-9_]+)?|qat|gguf|mlx|fp16|bf16|int\d+)$", "", s)
    return s.strip("-_")


def _match_model_id(eyes: str, available: Sequence[str]) -> str:
    eyes_low = eyes.lower()
    eyes_tail = eyes_low.split("/")[-1].split(":", 1)[0].split("@", 1)[0]
    eyes_core = _norm_model_core(eyes)
    for m in available:
        ml = m.lower()
        ml_base = ml.split(":", 1)[0].split("@", 1)[0]
        if (
            m == eyes
            or ml == eyes_low
            or ml.startswith(eyes_low + ":")
            or ml.startswith(eyes_low + "@")
            or ml_base.endswith("/" + eyes_tail)
            or ml_base == eyes_tail
        ):
            return m
    if eyes_core:
        for m in available:
            if _norm_model_core(m) == eyes_core:
                return m
    return ""


def split_eyes_and_translator(cfg: dict[str, Any], api_file: str = "") -> dict[str, Any]:
    """On a local server the pictures are read by AIOCR's own "eyes" (qwen3-vl-4b), the book model only translates.

    The book's local engine (Gemma) used to be sent as both, while the reading model sat loaded and idle.
    The pair comes from aiocr_silniki.json; AQUARIUS_AIOCR_VISION_MODEL overrides it. Nothing changes when the
    server does not have the model or does not answer."""
    if not str(cfg.get("api_url") or "").lower().startswith("http://"):
        return cfg
    eyes = os.environ.get("AQUARIUS_AIOCR_VISION_MODEL", "").strip()
    if not eyes:
        if re.search(r"(?:^|[-_/])(?:vl|ocr|vision)(?:[-_]|$)", str(cfg.get("vision_model") or "").lower()):
            return cfg  # the user already chose a reading model
        eyes = DEFAULT_AIOCR_VISION_MODEL
        try:
            with open(os.path.join(os.path.dirname(api_file), "aiocr_silniki.json"), encoding="utf-8") as fh:
                sets = json.load(fh)
            eyes = str(sets["zestawy"][sets["domyslny"]]["oczy"]).strip() or eyes
        except Exception:
            logger.debug("AIOCR engine sets not readable, using %s", eyes)
    if eyes == cfg.get("vision_model"):
        return cfg
    try:
        available = _server_models(cfg["api_url"], cfg.get("api_key") or "")
        matched = _match_model_id(eyes, available)
        if not matched:
            lms_loaded = _lms_loaded_models()
            matched = _match_model_id(eyes, lms_loaded)
        if not matched:
            print(f"ℹ️ AIOCR: serwer nie ma modelu {eyes} — obrazki czyta {cfg['vision_model']}.", flush=True)
            return cfg
        eyes = matched
    except Exception:
        logger.debug("Model list of %s not available", cfg.get("api_url"), exc_info=True)
        return cfg
    return {**cfg, "vision_model": eyes}


_OTHER_SCRIPT = re.compile(r"[\u0370-\u03ff\u0400-\u052f\u0590-\u06ff\u0900-\u0dff\u0e00-\u0e7f\u3040-\u30ff\uac00-\ud7af]")


def printed_text_gate(source_sample: str) -> Callable[[str], bool] | None:
    """Test "does this picture hold printed text?" or None when the local OCR cannot read the book's script.

    Portraits, photos and handwriting (calligraphy, signatures, dedications) give no confident line, and a Vision
    model asked about them invents captions. The recogniser knows Latin and Chinese print only."""
    letters = re.findall(r"[^\W\d_]", source_sample or "")
    if len(letters) < 200 or len(_OTHER_SCRIPT.findall(source_sample)) > 0.1 * len(letters):
        return None
    from acx_core.builders.image_translate import rapidocr_available, rapidocr_lines

    if not rapidocr_available():
        return None

    def has_print(path: str) -> bool:
        from PIL import Image

        try:
            with Image.open(path) as im:
                img = im.convert("RGB")
            img.thumbnail((1600, 1600))
            small = max(img.size) < 700
            for k in ((1, 2) if small else (1,)):
                pic = img if k == 1 else img.resize((img.width * k, img.height * k), Image.Resampling.LANCZOS)
                lines = rapidocr_lines(pic, use_cls=False)
                if any(ln["score"] >= 0.9 and sum(c.isalnum() for c in ln["text"]) >= 2 for ln in lines):
                    return True
            return False
        except Exception:
            logger.debug("Printed text test failed for %s", path, exc_info=True)
            return True

    return has_print


def translate_book_images_aiocr(
    chunk_sections: Sequence[str] | None,
    images_dir: str,
    target_lang: str,
    target_lang_name: str,
    vision_chain: Sequence[dict],
    progress: dict | None = None,
    progress_file: str = "",
    save_progress_fn: Callable | None = None,
    text_chain: Sequence[dict] | None = None,
    glossary: Any = None,
    book_kind: str = "unknown",
    artifact_dir: str = "",
    aiocr_dir: str = "",
    app_dir: str | None = None,
    api_module: Any | None = None,
    ai_mock: Any | None = None,
    stop_event: Any | None = None,
    source_sample: str = "",
) -> dict[str, Any]:
    """Translate book illustrations through AIOCR API v1 with per-image progress and legacy fallback."""
    api, err_reason = load_aiocr_api(aiocr_dir=aiocr_dir, app_dir=app_dir, api_module=api_module)
    if api is None:
        print(
            f"⚠️ AIOCR (API v1) niedostępny ({err_reason}) — przełączam na tryb zgodności aiocr_v2_legacy.",
            flush=True,
        )
        v_sorted = sort_image_vision_chain(vision_chain)
        if not v_sorted:
            print(
                "ℹ️ Tłumaczenie napisów na ilustracjach (aiocr_v2_legacy) pominięte: brak modelu Vision w aktywnych silnikach.",
                flush=True,
            )
            return {
                "checked": 0,
                "applied": 0,
                "kept_original": 0,
                "cached": 0,
                "no_text": 0,
                "errors": 0,
                "labels": 0,
                "mixed": 0,
                "engine_used": "aiocr_v2_legacy",
                "fallback_reason": err_reason,
                "artifact_files": [],
            }
        legacy_stats = translate_book_images_safe(
            chunk_sections=chunk_sections or [],
            images_dir=images_dir,
            target_lang=target_lang,
            target_lang_name=target_lang_name,
            vision_chain=v_sorted,
            progress=progress,
            progress_file=progress_file,
            save_progress_fn=save_progress_fn,
            text_chain=sort_image_vision_chain(text_chain if text_chain is not None else vision_chain),
            glossary=normalize_glossary_pairs(glossary),
            ocr_engine="aiocr",
        )
        out_legacy = dict(legacy_stats)
        out_legacy["engine_used"] = "aiocr_v2_legacy"
        out_legacy["fallback_reason"] = err_reason
        out_legacy["artifact_files"] = []
        return out_legacy

    stats: dict[str, Any] = {
        "checked": 0,
        "applied": 0,
        "kept_original": 0,
        "cached": 0,
        "no_text": 0,
        "errors": 0,
        "labels": 0,
        "mixed": 0,
        "engine_used": "aiocr",
        "artifact_files": [],
    }
    ref_files = collect_referenced_images(chunk_sections, images_dir)
    if not ref_files:
        return stats

    cfg = build_aiocr_cfg(
        vision_chain=vision_chain,
        text_chain=text_chain,
        target_lang=target_lang,
        glossary=glossary,
        book_kind=book_kind or getattr(runtime, "BOOK_KIND", "unknown"),
    )
    cfg = split_eyes_and_translator(cfg, getattr(api, "__file__", "") or "")
    lang = cfg["target_lang"]
    orig_dir = os.path.join(images_dir, "_orig_img")
    cache = progress.setdefault("translated_images", {}) if isinstance(progress, dict) else {}
    aiocr_map = progress.setdefault("aiocr_images", {}) if isinstance(progress, dict) else {}

    def _save_prog() -> None:
        if progress_file and save_progress_fn and isinstance(progress, dict):
            try:
                save_progress_fn(progress_file, progress)
            except Exception as exc:
                logger.warning("Nie udało się zapisać postępu ilustracji AIOCR: %s", exc)

    todo_files: list[str] = []
    todo_src_paths: list[str] = []
    has_print = printed_text_gate(source_sample)
    n_art = 0
    n_tiny = 0
    for fname in ref_files:
        key = f"{fname}|{lang}|{AIOCR_CACHE_VERSION}|ai"
        cached_entry = cache.get(key)
        cur_p, orig_p = os.path.join(images_dir, fname), os.path.join(orig_dir, fname)
        probe_p = orig_p if os.path.isfile(orig_p) else cur_p
        # Skip inline micro-graphics (< 80x80 px, e.g. dx/dy triangles or tiny icons) before AIOCR
        if not isinstance(cached_entry, dict) or cached_entry.get("status") == "applied":
            try:
                from PIL import Image as _PilImg

                with _PilImg.open(probe_p) as _im:
                    _iw, _ih = _im.size
                if _iw < 80 or _ih < 80:
                    if os.path.isfile(orig_p):
                        shutil.copy2(orig_p, cur_p)
                    cache[key] = {"status": "no_text", "engine": "local", "replaced": 0, "total": 0, "labels": [],
                                  "reasons": [f"mikro-grafika ({_iw}x{_ih} px < 80x80 px)"]}
                    aiocr_map[fname] = {"status": "mikro_grafika", "liczba_napisow": 0}
                    stats["checked"] += 1
                    stats["kept_original"] += 1
                    stats["no_text"] += 1
                    n_tiny += 1
                    continue
            except Exception:
                pass
        if has_print is not None and (not isinstance(cached_entry, dict) or cached_entry.get("status") == "applied"):
            if not has_print(probe_p):
                if os.path.isfile(orig_p):  # an earlier run may have written captions into it
                    shutil.copy2(orig_p, cur_p)
                cache[key] = {"status": "no_text", "engine": "local", "replaced": 0, "total": 0, "labels": [],
                              "reasons": ["bez druku: portret, zdjęcie albo pismo odręczne"]}
                aiocr_map[fname] = {"status": "bez_druku", "liczba_napisow": 0}
                stats["checked"] += 1
                stats["kept_original"] += 1
                stats["no_text"] += 1
                n_art += 1
                continue
        if isinstance(cached_entry, dict):
            stats["cached"] += 1
            if cached_entry.get("status") == "applied":
                stats["applied"] += 1
                stats["labels"] += int(cached_entry.get("replaced") or 0)
            else:
                stats["kept_original"] += 1
                if cached_entry.get("status") == "no_text":
                    stats["no_text"] += 1
            continue

        cur_path = os.path.join(images_dir, fname)
        orig_path = os.path.join(orig_dir, fname)
        os.makedirs(orig_dir, exist_ok=True)
        if not os.path.isfile(orig_path):
            shutil.copy2(cur_path, orig_path)
        todo_files.append(fname)
        todo_src_paths.append(orig_path)

    if n_art:
        print(f"🖌️ AIOCR: {n_art} grafik bez drukowanego tekstu (portrety, zdjęcia, kaligrafia, podpisy) — zostają w oryginale.", flush=True)
    if n_tiny:
        print(f"🔎 AIOCR: {n_tiny} mikro-grafik (< 80×80 px) pominięto — zostają w oryginale.", flush=True)
    if n_art or n_tiny:
        _save_prog()
    if not todo_src_paths:
        print(
            f"🖼️ AIOCR: wszystkie ilustracje ({len(ref_files)} szt.) już w pamięci podręcznej progress.json.",
            flush=True,
        )
        return stats

    print(
        f"🖼️ AIOCR (API v{SUPPORTED_AIOCR_API_VERSION} | Vision: {cfg['vision_model']} | "
        f"Tłumacz: {cfg['translate_model']} | tryb: {cfg['tryb_modeli']}): "
        f"przetwarzam {len(todo_src_paths)}/{len(ref_files)} grafik…",
        flush=True,
    )

    work_dir = os.path.join(images_dir, "_aiocr_work")
    os.makedirs(work_dir, exist_ok=True)

    try:
        audits = list(api.audit_images(todo_src_paths, cfg) or [])
    except Exception as exc:
        logger.warning("AIOCR audit_images zgłosił wyjątek (kontynuuję translate_images): %s", exc)
        audits = []

    audit_by_name: dict[str, dict] = {}
    for a_item in audits:
        if isinstance(a_item, dict):
            a_name = os.path.basename(str(a_item.get("plik") or a_item.get("sciezka") or ""))
            if a_name:
                audit_by_name[a_name] = a_item

    def _log_cb(msg: Any, *extra: Any) -> None:
        text = " ".join(str(x) for x in (msg, *extra) if x is not None).strip()
        if text:
            print(f"   [AIOCR] {text}", flush=True)

    _last_prog_save = [0.0]

    def _prog_cb(*args: Any, **kwargs: Any) -> None:
        if isinstance(progress, dict):
            done_val = kwargs.get("done", args[0] if len(args) >= 1 else None)
            tot_val = kwargs.get("total", args[1] if len(args) >= 2 else len(todo_src_paths))
            cur_file = kwargs.get("file") or kwargs.get("plik") or (args[2] if len(args) >= 3 else "")
            now = time.time()
            progress["aiocr_progress"] = {
                "done": done_val,
                "total": tot_val,
                "current": str(cur_file or ""),
                "updated_at": round(now, 2),
            }
            # progress.json is written at most every ~2 s (AIOCR may report many sub-steps per image)
            if now - _last_prog_save[0] >= 2.0 or (done_val is not None and done_val == tot_val):
                _last_prog_save[0] = now
                _save_prog()

    call_kwargs: dict[str, Any] = {
        "log": _log_cb,
        "progress": _prog_cb,
        "stop": stop_event,
    }
    if ai_mock is not None:
        call_kwargs["ai"] = ai_mock

    try:
        try:
            results = list(api.translate_images(todo_src_paths, work_dir, cfg, **call_kwargs) or [])
        except TypeError:
            if "ai" not in call_kwargs:
                raise  # a real error inside AIOCR, not an older signature without ai=
            call_kwargs.pop("ai", None)
            results = list(api.translate_images(todo_src_paths, work_dir, cfg, **call_kwargs) or [])
    except Exception as exc:
        # AIOCR failed as a whole (LM Studio down, model not loaded, ...): the book must still be exported.
        # All illustrations stay original, nothing is cached -> the next rebuild tries again.
        err_txt = f"{type(exc).__name__}: {str(exc)[:200]}"
        print(f"   ⚠️ AIOCR: błąd przetwarzania ({err_txt}) — {len(todo_files)} grafik zostaje w oryginale "
              f"(bez zapisu w cache, następna przebudowa spróbuje ponownie).", flush=True)
        logger.warning("AIOCR translate_images failed: %s", err_txt, exc_info=True)
        for fname in todo_files:
            orig_p = os.path.join(orig_dir, fname)
            cur_p = os.path.join(images_dir, fname)
            try:
                if os.path.isfile(orig_p):
                    shutil.copy2(orig_p, cur_p)
            except OSError as cp_err:
                logger.warning("Nie udało się przywrócić oryginału %s: %s", fname, cp_err)
            stats["checked"] += 1
            stats["errors"] += 1
            aiocr_map[fname] = {"status": "blad", "bledy": [err_txt]}
        _save_prog()
        shutil.rmtree(work_dir, ignore_errors=True)
        print(f"   ✓ Ilustracje (AIOCR): przetłumaczono {stats['applied']} szt. ({stats['labels']} napisów) | "
              f"w oryginale: {stats['kept_original']} (z cache: {stats['cached']}) | błędy: {stats['errors']}", flush=True)
        return stats

    result_by_name: dict[str, dict] = {}
    report_dirs: list[str] = []
    for idx_r, res in enumerate(results):
        if not isinstance(res, dict):
            continue
        r_name = os.path.basename(str(res.get("plik") or res.get("sciezka") or ""))
        if not r_name and idx_r < len(todo_files):
            r_name = todo_files[idx_r]
        if r_name:
            result_by_name[r_name] = res
        rep_path = str(res.get("raport") or "").strip()
        if rep_path:
            rep_dir = os.path.dirname(os.path.abspath(rep_path))
            if rep_dir and rep_dir not in report_dirs:
                report_dirs.append(rep_dir)

    for fname in todo_files:
        stats["checked"] += 1
        key = f"{fname}|{lang}|{AIOCR_CACHE_VERSION}|ai"
        cur_path = os.path.join(images_dir, fname)
        orig_path = os.path.join(orig_dir, fname)
        res = result_by_name.get(fname)
        if res is None:
            stats["errors"] += 1
            aiocr_map[fname] = {"status": "blad", "bledy": ["brak wyniku z AIOCR"]}
            _save_prog()
            continue

        raw_status = str(res.get("status") or "").strip().lower()
        n_labels = int(res.get("liczba_napisow") or 0)
        n_blocks = int(res.get("liczba_blokow") or 0)
        out_img = str(res.get("sciezka_po") or "").strip()
        errs = [str(e) for e in (res.get("bledy") or []) if e]

        aiocr_map[fname] = {
            "status": raw_status,
            "liczba_napisow": n_labels,
            "liczba_blokow": n_blocks,
            "receptura": res.get("receptura", ""),
            "typ": res.get("typ", ""),
            "bledy": errs,
            "api_version": res.get("api_version", SUPPORTED_AIOCR_API_VERSION),
        }

        if raw_status == "przetlumaczono" and out_img and os.path.isfile(out_img):
            from acx_core import runtime as _rt_aiocr
            if (
                getattr(_rt_aiocr, "SKIP_DENSE_CHARTS", True)
                and n_blocks >= 160
                and n_labels < int(n_blocks * 0.45)
            ):
                # Dense reference chart (e.g. full periodic table with 250+ micro-cells where <45% labels fit/translated):
                # keep crisp original instead of partial overwrite.
                if os.path.isfile(orig_path):
                    shutil.copy2(orig_path, cur_path)
                aiocr_map[fname]["status"] = "pominieto_gesta_tablica"
                stats["kept_original"] += 1
                cache[key] = {"status": "kept_dense_chart", "replaced": 0, "blocks": n_blocks}
                print(
                    f"   🛡️ {fname}: gęsta tablica referencyjna ({n_blocks} bloków, wpisano {n_labels}) — "
                    "zachowano czysty oryginał.",
                    flush=True,
                )
                _save_prog()
                continue
            if os.path.abspath(out_img) != os.path.abspath(cur_path):
                shutil.copy2(out_img, cur_path)
            cache[key] = {
                "status": "applied",
                "engine": cfg["vision_model"],
                "translate_engine": cfg["translate_model"],
                "replaced": n_labels,
                "total": n_labels,
                "blocks": n_blocks,
                "recipe": res.get("receptura", ""),
                "type": res.get("typ", ""),
                "labels": [],
            }
            stats["applied"] += 1
            stats["labels"] += n_labels
            print(f"   🖼️ {fname}: przetłumaczono ({n_labels} napisów, {n_blocks} bloków).", flush=True)
        elif raw_status == "blad":
            if os.path.isfile(orig_path):
                shutil.copy2(orig_path, cur_path)
            stats["errors"] += 1
            err_preview = "; ".join(errs[:2]) if errs else "błąd przetwarzania AIOCR"
            print(f"   ⚠️ {fname}: błąd AIOCR ({err_preview}) — pozostawiono oryginał (nie zapisano w cache).", flush=True)
        else:
            if os.path.isfile(orig_path):
                shutil.copy2(orig_path, cur_path)
            is_no_txt = raw_status == "bez_zmian" and n_labels == 0
            mapped_status = "no_text" if is_no_txt else "kept_original"
            a_info = audit_by_name.get(fname) or {}
            cache[key] = {
                "status": mapped_status,
                "engine": cfg["vision_model"],
                "replaced": 0,
                "total": n_labels,
                "blocks": n_blocks,
                "recipe": res.get("receptura") or a_info.get("receptura", ""),
                "type": res.get("typ") or a_info.get("typ", ""),
                "reasons": a_info.get("powody") or errs,
                "labels": [],
            }
            stats["kept_original"] += 1
            if is_no_txt:
                stats["no_text"] += 1
            print(f"   ↩️ {fname}: oryginał ({raw_status or 'pominięto'}).", flush=True)

        _save_prog()

    target_art_dir = os.path.abspath(artifact_dir or os.path.dirname(os.path.abspath(images_dir)) or images_dir)
    audit_cands = [os.path.join(work_dir, "audyt_obrazkow.json")] + [
        os.path.join(rd, "audyt_obrazkow.json") for rd in report_dirs
    ]
    wyniki_cands = [os.path.join(rd, "wyniki.json") for rd in report_dirs] + [
        os.path.join(work_dir, "wyniki.json")
    ]

    audyt_dst = _persist_json_artifact(
        audit_cands,
        os.path.join(target_art_dir, "audyt_obrazkow.json"),
        audits,
    )
    wyniki_dst = _persist_json_artifact(
        wyniki_cands,
        os.path.join(target_art_dir, "wyniki.json"),
        results,
    )
    stats["artifact_files"] = [audyt_dst, wyniki_dst]

    try:
        shutil.rmtree(work_dir, ignore_errors=True)
    except OSError:
        pass

    print(
        f"   ✓ Ilustracje (AIOCR): przetłumaczono {stats['applied']} szt. ({stats['labels']} napisów) | "
        f"w oryginale: {stats['kept_original']} (bez napisów: {stats['no_text']}, z cache: {stats['cached']}) | "
        f"błędy: {stats['errors']}",
        flush=True,
    )
    return stats
