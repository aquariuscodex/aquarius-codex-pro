"""Shared mutable runtime configuration flags, env chain parsers and subprocess helpers."""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import time
import markdown

from acx_core.llm.client import configure_client
from acx_core.llm.google_client import configure_google_client
from acx_core.llm.router import (
    _dedupe_engines,
    _has_valid_api_key,
    is_fatal_auth_or_billing_error,
    is_model_not_found_error,
    is_rate_limit_error,
)
from acx_core.quality.response_guard import (
    clean_spurious_latex_quotes as _core_clean_spurious_latex_quotes,
)
from acx_core.shared.latex import _protect_latex_tokens, _restore_latex_tokens

logger = logging.getLogger(__name__)

# ============================================================
# USTAWIENIA FORMATOWANIA
# ============================================================
PRESERVE_SCENE_BREAKS = True          # Odtwarza puste światło między blokami tekstu z oryginalnego PDF
WATERMARK_EVERY_N_PAGES = 10          # Co ile stron w PDF nałożyć logo (do szybkiego testu możesz zmienić np. na 2)
WATERMARK_OPACITY = 0.04              # Przezroczystość logo (0.04 = 4%)
FINGERPRINT_TAG = "AQUARIUS-CODEX-NC" # Ukryty podpis Zero-Width (PDF, EPUB, HTML)
FOOTER_TEXT = "Aquarius Codex Pro · aquariuscodex.com"  # v1.8.0: dyskretna stopka atrybucji na stronach PDF
FOOTER_OPACITY = 0.55                 # Krycie stopki (szary tekst 6 pt na dolnym marginesie)
GENERATOR_TAG = "Aquarius Codex Pro | Hybrid AI Book Translator — aquariuscodex.com"  # v1.8.0: metadane HTML/EPUB/PDF
SHOW_IMAGE_DEBUG_CAPTIONS = os.environ.get("AQUARIUS_DEBUG_IMG_CAPTIONS", "0").strip() == "1"
FIX_DEDUPE = os.environ.get("AQUARIUS_FIX_DEDUPE", "1").strip() != "0"
FIX_TOC = os.environ.get("AQUARIUS_FIX_TOC", "1").strip() != "0"
FIX_SPURIOUS_LATEX = os.environ.get("AQUARIUS_FIX_SPURIOUS_LATEX", "1").strip() != "0"
FIX_STRIP_HEADERS = os.environ.get("AQUARIUS_FIX_STRIP_HEADERS", "1").strip() != "0"
REBUILD_TRANSLATE_TOC = os.environ.get("AQUARIUS_REBUILD_TRANSLATE_TOC", "0").strip() == "1"
# v1.7.9zc: Szybka przebudowa + „🔁 Dotłumacz i napraw” — brakujące paczki tłumaczone, Bramka Jakości naprawia przez AI
REBUILD_HEAL = os.environ.get("AQUARIUS_REBUILD_HEAL", "0").strip() == "1"
SCIENTIFIC_MODE = os.environ.get("AQUARIUS_SCIENTIFIC_MODE", "0").strip() == "1"
# v1.7.9zs: odtwarzanie indeksów górnych/dolnych z położenia znaków PDF (wyłączenie: AQUARIUS_FIX_SCRIPTS=0)
FIX_SCRIPTS = os.environ.get("AQUARIUS_FIX_SCRIPTS", "1").strip() != "0"
PROOFREAD_ONLY = os.environ.get("AQUARIUS_PROOFREAD_ONLY", "0").strip() == "1"
NUMBER_TOC = os.environ.get("AQUARIUS_NUMBER_TOC", "0").strip() == "1"
DISABLE_REASONING = os.environ.get("AQUARIUS_DISABLE_REASONING", "1").strip() == "1"
USE_STREAMING = os.environ.get("AQUARIUS_STREAMING", "1").strip() != "0"
try:
    CLOUD_STREAM_IDLE_TIMEOUT = max(20, min(300, int(os.environ.get("AQUARIUS_CLOUD_TIMEOUT", "60"))))
except (TypeError, ValueError):
    CLOUD_STREAM_IDLE_TIMEOUT = 60
QUALITY_GATE_ENABLED = os.environ.get("AQUARIUS_QUALITY_GATE", "1").strip() != "0"
try:
    QUALITY_GATE_MAX_PASSES = max(0, min(2, int(os.environ.get("AQUARIUS_QUALITY_GATE_PASSES", "1"))))
except (TypeError, ValueError):
    QUALITY_GATE_MAX_PASSES = 1
try:
    AI_TEMPERATURE = max(0.0, min(1.0, float(os.environ.get("AQUARIUS_TEMPERATURE", "0.2"))))
except (TypeError, ValueError):
    AI_TEMPERATURE = 0.2
TERM_GUARDIAN_ENABLED = os.environ.get("AQUARIUS_TERM_GUARDIAN", "1").strip() != "0"
DYNAMIC_GLOSSARY_AI = os.environ.get("AQUARIUS_DYNAMIC_GLOSSARY_AI", "1").strip() != "0"
AI_IMAGE_CAPTIONING = os.environ.get("AQUARIUS_AI_IMAGE_CAPTIONING", "1").strip() != "0"
# v1.7.9u: profil pracy wybrany przyciskiem PR obok trybu (Lokalny / Hybrydowy / Chmura)
#  eco     — mniej wywołań AI: bez myślenia, bez AI-glosariusza i AI-podpisów obrazów, 1 przebieg naprawy,
#            przy blokadzie darmowego Google dłużej czekamy (do ~12 min), zanim sięgniemy po płatną chmurę
#  std     — ustawienia użytkownika bez zmian
#  premium — 2 przebiegi Auto-Naprawy Bramki Jakości, bez długiego czekania na Google (chmura od razu)
RUN_PROFILE = os.environ.get("AQUARIUS_PROFILE", "std").strip().lower()
if RUN_PROFILE not in ("eco", "std", "premium"):
    RUN_PROFILE = "std"
if RUN_PROFILE == "eco":
    DISABLE_REASONING = True
    DYNAMIC_GLOSSARY_AI = False
    AI_IMAGE_CAPTIONING = False
    QUALITY_GATE_MAX_PASSES = min(QUALITY_GATE_MAX_PASSES, 1)
elif RUN_PROFILE == "premium":
    QUALITY_GATE_MAX_PASSES = max(QUALITY_GATE_MAX_PASSES, 2)
configure_client(
    use_streaming=USE_STREAMING,
    cloud_idle_timeout=CLOUD_STREAM_IDLE_TIMEOUT,
    ai_temperature=AI_TEMPERATURE,
    disable_reasoning=DISABLE_REASONING,
)
configure_google_client(run_profile=RUN_PROFILE, scientific_mode=SCIENTIFIC_MODE)
# v1.7.9w: Tylko lokalny + szkic przez Google Translate (model lokalny robi korektę)
LOCAL_GT_DRAFT = os.environ.get("AQUARIUS_LOCAL_GT_DRAFT", "0").strip() == "1"
# v1.8.1: „Vision 0.5” — szybki wzrokowy audyt książki przed tłumaczeniem (ok. 20 stron, kilka wywołań Vision);
# dobiera ustawienia do rodzaju książki. Wyłączenie: AQUARIUS_VISION_AUDIT=0
VISION_AUDIT = os.environ.get("AQUARIUS_VISION_AUDIT", "1").strip() != "0"
BOOK_KIND = "unknown"  # ustawia audyt: fiction | nonfiction | scientific | manual | unknown
CAREFUL_FILTERS = False  # v1.8.1: ostrożne filtry składu (książki naukowe / instrukcje) — z audytu Vision
# v2.0 (Faza 2b): tłumaczenie napisów na ilustracjach przez Vision (twardy próg >=85% pewności)
TRANSLATE_IMAGE_LABELS = os.environ.get("AQUARIUS_TRANSLATE_IMAGE_LABELS", "0").strip() == "1"
# v2.0 / PRO 6: silnik napisów na ilustracjach — „rapidocr” | „aiocr” (AIOCR API v1) | „aiocr_v2_legacy” | „off”
_IMG_OCR_ENV = os.environ.get("AQUARIUS_IMAGE_OCR", "").strip().lower()
IMAGE_OCR_ENGINE = (
    _IMG_OCR_ENV
    if _IMG_OCR_ENV in ("rapidocr", "aiocr", "aiocr_v2_legacy", "off")
    else ("aiocr" if TRANSLATE_IMAGE_LABELS else "off")
)
if IMAGE_OCR_ENGINE == "off":
    TRANSLATE_IMAGE_LABELS = False
AIOCR_DIR = (os.environ.get("AQUARIUS_AIOCR_DIR") or os.environ.get("AIOCR_DIR") or "").strip()
# PRO 6: tryb audytu Vision („full” = wszystkie strony na arkuszach; „fast” = szybka próbka ~21 stron)
_AUDIT_MODE_ENV = os.environ.get("AQUARIUS_VISION_AUDIT_MODE", "full").strip().lower()
VISION_AUDIT_MODE = "fast" if _AUDIT_MODE_ENV in ("fast", "szybki", "sample") else "full"
try:
    VISION_AUDIT_LARGE_BOOK_PAGES = max(100, int(os.environ.get("AQUARIUS_AUDIT_LARGE_PAGES", "800")))
except (TypeError, ValueError):
    VISION_AUDIT_LARGE_BOOK_PAGES = 800
# PRO 6: Autopilot wykonania planu książki (1 = bez pauz między etapami, 0 = pauza po każdym etapie)
AUTOPILOT = os.environ.get("AQUARIUS_AUTOPILOT", os.environ.get("AUTOPILOT", "1")).strip() != "0"
# GUI pokazuje okno „Profil książki” i odsyła wybór plikiem; bez GUI zalecenia stosowane od razu
VISION_AUDIT_CONFIRM = os.environ.get("AQUARIUS_VISION_AUDIT_CONFIRM", "0").strip() == "1"
VISION_AUDIT_CONFIRM_TIMEOUT = 120
# Audyt Vision 2.0: tryb sterowania narzędziami ("auto" = w 100% autonomiczny dobór i wygaszanie narzędzi,
# "manual" = okno wyboru i ręczne przełączniki ON/OFF dla użytkownika)
VISION_AUDIT_CONTROL = (
    "manual"
    if os.environ.get("AQUARIUS_VISION_AUDIT_CONTROL", "auto").strip().lower() == "manual"
    else "auto"
)
# Flagi narzędzi sterowane dynamicznie przez Reżysera per książka i per etap 2A..2N:
VECTOR_CROP_ENABLED = os.environ.get("AQUARIUS_VECTOR_CROP", "1").strip() != "0"
SKIP_DENSE_CHARTS = os.environ.get("AQUARIUS_SKIP_DENSE_CHARTS", "1").strip() != "0"
STAGE_VISION_DIRECT_LATEX = False  # gdy >=50% stron etapu ma wzory -> od razu Vision+LaTeX (wygasza wolne wzory Doclinga)
STAGE_QG_PROFILE = ""              # "prose" | "scientific_calc" | "manual_steps" | "catalog_citations"


_TOC_NUMBERS_FROM_ORIGINAL = False

def _escape_standalone_ordinals(md_text: str) -> str:
    """Chroni pojedyncze liczebniki (np. '4. Książka...') przed zamianą na listę <ol> startującą od '1.'."""
    if not md_text:
        return md_text
    lines = md_text.splitlines()
    out_lines: list[str] = []
    prev_list_num: int | None = None
    for line in lines:
        m = re.match(r"^(\s*)(\d+)\.(\s+.*)$", line)
        if m:
            indent, num_str, rest = m.group(1), m.group(2), m.group(3)
            num = int(num_str)
            if num == 1 or (prev_list_num is not None and num == prev_list_num + 1):
                out_lines.append(line)
                prev_list_num = num
            else:
                out_lines.append(f"{indent}{num_str}\\.{rest}")
                prev_list_num = None
        else:
            out_lines.append(line)
            if line.strip():
                prev_list_num = None
    return "\n".join(out_lines)


def _markdown_to_html(md_text: str) -> str:
    """Konwertuje Markdown do HTML, chroniąc wzory LaTeX przed zniekształceniem (np. podkreślniki w x_1 + x_2)."""
    if not md_text:
        return ""
    if SCIENTIFIC_MODE:
        protected, math_map = _protect_latex_tokens(md_text, include_inline_dollar=True)
        html_out = markdown.markdown(_escape_standalone_ordinals(protected), extensions=["tables", "fenced_code"])
        return _restore_latex_tokens(html_out, math_map)
    return markdown.markdown(_escape_standalone_ordinals(md_text), extensions=["tables", "fenced_code"])



def clean_spurious_latex_quotes(html_str: str) -> str:
    return _core_clean_spurious_latex_quotes(
        html_str, scientific_mode=SCIENTIFIC_MODE, fix_spurious_latex=FIX_SPURIOUS_LATEX
    )



def run_logged_subprocess(cmd: list[str], timeout: int = 1800, max_md_chunks: int = 25):
    creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=creation_flags,
    )
    start_time = time.time()
    saw_rate_limit = False
    too_many_err_hits = 0
    conn_err_hits = 0
    try:
        assert process.stdout is not None
        for line in process.stdout:
            if (
                "tie_word_embeddings=False" in line
                or "rope_scaling" in line
                or "warnings.warn(" in line
            ):
                continue

            if is_rate_limit_error(line):
                saw_rate_limit = True

            if is_fatal_auth_or_billing_error(line):
                sys.stdout.write(line)
                sys.stdout.flush()
                process.kill()
                process.wait()
                raise ValueError(f"FATAL_AUTH_BILLING: {line.strip()[:180]}")

            if is_model_not_found_error(line):
                sys.stdout.write(line)
                sys.stdout.flush()
                process.kill()
                process.wait()
                raise ValueError(f"FATAL_MODEL_404: {line.strip()[:180]}")

            sys.stdout.write(line)
            sys.stdout.flush()

            if "Too many errors, reached limit" in line:
                too_many_err_hits += 1
            if (
                "RemoteProtocolError" in line
                or "AI request connection error" in line
                or "APITimeoutError" in line
                or "ReadTimeout" in line
            ):
                conn_err_hits += 1
            if too_many_err_hits >= 2 or conn_err_hits >= 6:
                process.kill()
                process.wait()
                raise ValueError(
                    f"FATAL_DOCU_CONN: Serwer AI wielokrotnie zerwał połączenie w DocuTranslate "
                    f"({too_many_err_hits}x limit błędów, {conn_err_hits}x błąd sieci)"
                )

            m_chunks = re.search(r"Markdown split into (\d+) chunks", line)
            if m_chunks and int(m_chunks.group(1)) > max_md_chunks:
                process.kill()
                process.wait()
                raise ValueError(f"Docling wygenerował zbyt wiele kawałków ({m_chunks.group(1)}) — przełączam na Plan B")

            m_err = re.search(r"Unresolved error count:\s*(\d+)", line)
            if m_err and int(m_err.group(1)) > 0:
                process.kill()
                process.wait()
                if saw_rate_limit:
                    raise ValueError("HTTP 429: Przekroczono limit zapytań API")
                raise ValueError(f"Brak odpowiedzi z serwera AI (błędy: {m_err.group(1)})")

            if time.time() - start_time > timeout:
                process.kill()
                raise subprocess.TimeoutExpired(cmd, timeout)
        retcode = process.wait(timeout=max(1, int(timeout - (time.time() - start_time))))
        if retcode != 0:
            if saw_rate_limit:
                raise ValueError("HTTP 429: Przekroczono limit zapytań API")
            raise subprocess.CalledProcessError(retcode, cmd)
    except KeyboardInterrupt:
        process.kill()
        process.wait()
        raise
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        raise



def detect_doctranslate_prompt_flag(doctranslate_exe: str) -> str | None:
    try:
        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        res = subprocess.run(
            [doctranslate_exe, "translate", "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=creation_flags,
        )
        help_text = (res.stdout or "") + "\n" + (res.stderr or "")
        for candidate in ("--custom-prompt", "--prompt", "--system-prompt"):
            if candidate in help_text:
                return candidate
    except Exception:
        logger.debug("Failed to detect doctranslate prompt flag", exc_info=True)
    return None

def detect_doctranslate_thinking_args(doctranslate_exe: str) -> list[str]:
    """v1.7.9: przełącznik wyłączający myślenie (reasoning) w DocuTranslate CLI — jeśli ta wersja go ma."""
    try:
        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        res = subprocess.run(
            [doctranslate_exe, "translate", "--help"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=15, creationflags=creation_flags,
        )
        help_text = (res.stdout or "") + "\n" + (res.stderr or "")
        for flag in ("--disable-thinking", "--no-thinking", "--no-reasoning"):
            if flag in help_text:
                return [flag]
        for flag in ("--thinking-mode", "--thinking", "--reasoning-effort", "--reasoning"):
            pos = help_text.find(flag)
            if pos < 0:
                continue
            seg = help_text[pos: pos + 400]
            for val in ("disable", "disabled", "off", "none", "false"):
                if re.search(rf"\b{val}\b", seg, flags=re.IGNORECASE):
                    return [flag, val]
    except Exception:
        logger.debug("Failed to detect doctranslate thinking args", exc_info=True)
    return []


def _is_local_reasoning_model(api_url: str, model_id: str) -> bool:
    """Lokalny model z ukrytym myśleniem (Gemma 4, Qwen3, gpt-oss…) — ta sama lista co w _apply_llm_controls."""
    u_low = (api_url or "").lower()
    m_low = (model_id or "").lower()
    return u_low.startswith("http://") and any(
        k in m_low for k in ("gemma-4", "qwen3", "gpt-oss", "thinking", "reasoner", "-r1", "qwq")
    )


def detect_doctranslate_temp_flag(doctranslate_exe: str) -> str | None:
    try:
        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        res = subprocess.run(
            [doctranslate_exe, "translate", "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=creation_flags,
        )
        help_text = (res.stdout or "") + "\n" + (res.stderr or "")
        for candidate in ("--temperature", "--temp"):
            if candidate in help_text:
                return candidate
    except Exception:
        logger.debug("Failed to detect doctranslate temperature flag", exc_info=True)
    return None



def sanitize_filename_part(text: str, max_len: int = 52) -> str:
    if not text:
        return ""
    s = str(text).strip().strip('"\'«»„”')
    s = re.sub(r'[\\/*?:"<>|!¡¿,;()\[\]{}]+', " ", s)
    s = re.sub(r"[\s\-–—]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("._ ")
    if len(s) > max_len:
        cut = s[:max_len]
        if "_" in cut and cut.rfind("_") > max_len // 2:
            cut = cut[:cut.rfind("_")]
        s = cut.strip("._ ")
    return s



def _parse_cloud_slots_from_env() -> list[dict]:
    raw_json = os.environ.get("AQUARIUS_CLOUD_SLOTS_JSON", "").strip()
    slots: list[dict] = []
    if raw_json:
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, list):
                for idx, item in enumerate(parsed, start=1):
                    if not isinstance(item, dict):
                        continue
                    m = (item.get("model_id") or "").strip()
                    u = (item.get("api_url") or "").strip()
                    k = (item.get("api_key") or "").strip()
                    if not m or not u:
                        continue
                    is_gt = "translate.googleapis.com" in u.lower() or m.lower() in ("google-translate", "google_translate", "gtranslate")
                    if not is_gt and not _has_valid_api_key(u, k):
                        continue
                    slots.append({
                        "name": f"Cloud #{idx}" + (" (Google Translate)" if is_gt else ""),
                        "model_id": m,
                        "api_url": u,
                        "api_key": k or "free",
                    })
        except Exception:
            logger.debug("Failed to build cloud engine slots", exc_info=True)
    return slots

def _parse_engine_chain_env(env_var: str) -> list[dict] | None:
    if env_var not in os.environ:
        return None
    raw = os.environ.get(env_var, "").strip()
    if not raw:
        return []
    out: list[dict] = []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            for idx, item in enumerate(parsed, start=1):
                if not isinstance(item, dict):
                    continue
                m = (item.get("model_id") or "").strip()
                u = (item.get("api_url") or "").strip()
                k = (item.get("api_key") or "").strip()
                name = (item.get("name") or f"Engine #{idx}").strip()
                if not m or not u:
                    continue
                is_gt = "translate.googleapis.com" in u.lower() or m.lower() in ("google-translate", "google_translate", "gtranslate")
                if not is_gt and not _has_valid_api_key(u, k, m):
                    continue
                out.append({
                    "name": name,
                    "model_id": m,
                    "api_url": u,
                    "api_key": k or ("free" if is_gt else "local"),
                })
    except Exception:
        return None
    return _dedupe_engines(out)



def sync_runtime_clients() -> None:
    """Propagate current runtime flags to LLM and Google clients."""
    configure_client(
        use_streaming=USE_STREAMING,
        cloud_idle_timeout=CLOUD_STREAM_IDLE_TIMEOUT,
        ai_temperature=AI_TEMPERATURE,
        disable_reasoning=DISABLE_REASONING,
    )
    configure_google_client(run_profile=RUN_PROFILE, scientific_mode=SCIENTIFIC_MODE)
