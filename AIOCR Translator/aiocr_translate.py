"""AQUARIUS CODEX PRO — AIOCR · MODUŁ WEJŚCIOWY (v2.7.0).

Silnik po podziale na 4 moduły: aiocr_filters (tekst/walidacje),
aiocr_render (ramki/typografia), aiocr_detect (detekja pikselowa+ONNX).
Ten moduł trzyma konfiguracje, prompty, klase AI, process_image, run() i CLI
oraz PEŁNY RE-EKSPORT — dzieki niemu `import aiocr_translate as T` dziala
bez zmian (tests/test_pure.py, test_aiocr_run.py, image_text_GUI.py).
"""

from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont
from datetime import datetime
import argparse
import base64
import difflib
import glob
import html
import io
import json
import math
import numpy as np
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request

import aiocr_vram as _vram
from aiocr_vram import VramError

from aiocr_filters import (
    IUPAC_ELEMENTS_EN_PL,
    _ABBR_KEEP,
    _APOS,
    _ARTICLE_ONLY,
    _CHEM_ELEMENTS,
    _CONNECT,
    _DIG_ASCII,
    _EN_2_WORDS,
    _CHEM_ELEMENTS,
    _GENITIVE_PREPS,
    _GREEK,
    _LOWER_KEEP,
    _PLURAL_NOM,
    _PL_CHARS,
    _PL_COMMON,
    _RE_ARABIC,
    _RE_ARABIC_LETTER,
    _RE_BULLET,
    _RE_CAPS2,
    _RE_CHEM,
    _RE_CJK,
    _RE_DIGIT_CONT,
    _RE_ELEMENT,
    _RE_FORMULA,
    _RE_HARAKAT,
    _RE_ION,
    _RE_ISOTOPE,
    _RE_ISO_NOTATION,
    _RE_LIST_ITEM_START,
    _RE_NEW_LABEL,
    _RE_NONNUM_BULLET,
    _RE_NON_LATIN,
    _RE_NUMERAL,
    _RE_NUMERIC,
    _RE_PERSIAN,
    _RE_RTL,
    _RE_SHORT_SYMBOL,
    _RE_STATE_SUFFIX,
    _RE_TRANSLIT,
    _RE_UNIT,
    _RE_WORD,
    _RE_ZN_HALLUC,
    _RE_ZNSO_HALLUC,
    _SUBD,
    _UNIT_WORDS,
    _VOWELS,
    _arabic_noise,
    _arabic_translit_bad,

    _base_no_translate_reason,
    _caps,
    _drop_zn_hallucination,
    _dup_preposition,
    _is_chem_token,
    _is_title_src,
    _join_lines,
    lookup_iupac_fuzzy,
    lookup_iupac_translation,
    normalize_pipe_spacing,
    _new_label,
    _ocr_hallucination,
    _plain,
    _plur_after_numeral,
    _same_letters,
    _untranslated,
    _SENT_TAILS,
    _is_cjk_pinyin_line,
    PolishSpellchecker,
    build_figure_context,
    clean_translation,
    find_unknown_polish_words,
    fix_translation,
    force_title_case,
    format_sentence_lines,
    get_polish_spellchecker,
    is_sentence_continuation,
    load_glossary,
    no_translate_reason,
    normalize_ocr,
    plausible_text,
    restore_missing_polish_diacritics,
    split_sentence_proportional,
    translation_ok,
)

from aiocr_render import (
    INCOMPLETE_INSTR_STATUS,
    SMALL_FONT_STATUS,
    STATUS_COL,
    _FONT_CACHE,
    _SUB,
    _SUP,
    _TITLE_STOP,
    _clean_edge,
    _font,
    _runs,
    _width,
    _wrap,
    angled_bg_of,
    background_of,
    block_align,
    build_mosaic,
    calibrate_size,
    contrast_ratio,
    draw_overlay,
    fill_frame_bg,
    fit_in_frame,
    fit_stack,
    fit_title_chain,
    font_candidates,
    font_mask_iou,
    frame_of,
    grow_frame,
    grow_frame_y,
    is_gradient_bg,
    is_linear_gradient_bg,
    layout_title_chain,
    min_readable_font_size,
    pick_bold,
    reading_fits,
    render_lines,
    rescue_small_font_frame,
    split_title_lines,
    text_color_of,
    title_chain_align,
    upscale,
    write_report,
)

from aiocr_detect import (
    _DBNET,
    _DBNET_TRIED,
    _PIL_from_arr,
    _angle_diff_180,
    _angled_upright_rbox,
    _chain_blocks,
    _consistency_guard,
    _dark_bg_ok,
    _dbnet_angle,
    _dedup_blocks,
    _detect_lines_with_dark,
    _extend_edges,
    _get_dbnet,
    _has_horizontal_rule,
    _has_vertical_rule,
    _hybrid_add_blocks,
    _hybrid_angled,
    _hybrid_drop_angled_slices,
    _hybrid_extend_lines,
    _hybrid_filter_empty,
    _inter,
    _is_fragment_of,
    _merge_broken_lines,
    _merge_overlapping,
    _merge_tracked_lines,
    _poly_of,
    _poly_midline_pts,
    _polys_overlap,
    _rescale_blocks,
    _rot_map,
    _rot_map_inv,
    _shallow_angled_db_pairs,
    _slide,
    _solid_taken,
    _split_bullet_cols,
    _split_title_chain,
    _title_chains,
    detect_angled,
    detect_dbnet_polys,
    detect_lines,
    detect_vertical,
    drop_fragment_blocks,
    drop_horiz_shreds_in_vertical,
    group_adjacent_angled,
    group_blocks,
    ink_mask,
    label_components,
    pick_vertical_reading,
    split_hard_breaks,
    vertical_variants,
)
from aiocr_enhance import (
    AUDIT_THRESHOLDS,
    MAX_CROP_UPSCALE_FACTOR,
    MAX_UPSCALE_SIDE,
    MAX_WHOLE_UPSCALE_FACTOR,
    apply_recipe,
    audit_from_measurements,
    audit_image,
    clahe_l,
    close_gaps,
    color_distance,
    compose_affine_2x3,
    dejpeg,
    estimate_skew_angle,
    filter_additive_blocks,
    format_audit_log,
    gamma,
    identity_affine_2x3,
    invert_affine_2x3,
    map_blocks_with_matrix,
    measure,
    odszum,
    odszum_krawedzie,
    prostuj,
    split_recipe,
    transform_point,
    unsharp,
    upscale as enhance_upscale,
    wyrownaj_tlo,
)

APP_NAME = "Aquarius Codex Pro · AIOCR Translator"



APP_VERSION = "2.13.1"  # v2.13.1: nieudane zwolnienie karty zostaje w spisie i jest ponawiane; v2.13.0 (Plan 8): strażnik karty aiocr_vram.py (bez alex_vram, bez lms unload --all, port 9380), osobny serwer tłumacza + aiocr_silniki.json (gemma12b domyślny, gemma26b opcjonalny w LiteRT), GUI wybór silników i panel karty, pomiar 8D off vs adaptive, porównanie 8E 12B vs 26B; v2.12.1: latka GUI/zawsze (Claude 23.12) — tryb zawsze bez upscale na duzych obrazach i z limitem szumu, dziedzina auto z audytu obrazka, GUI: zawsze = eksperymentalne; v2.12.0: zamkniecie Planu 7 (7A: wzorzec 41 unikalnych obrazkow strojenie/kontrola + arkusze JPG,
#                         7B: miernik jakosci detekcji znalezione/szum/pociete/sklejone/CER, 7C: odszum/odszum_krawedzie/
#                         wyrownaj_tlo/dejpeg/prostuj z macierza powrotna M_inv/gamma i _OP_ORDER w aiocr_enhance,
#                         7D: run_aiocr_lab.ps1 + laboratorium_obrazu.py z uczciwym porownaniem modelu i losowania,
#                         7E: reguly audit_from_measurements + bramkowanie _should_run_auto_pass2 i ocena na kontroli,
#                         7F: pick_vertical_reading dla dlugich pionowych podpisow ze sklejonymi glifami + usuwanie
#                         poziomych strzepow, 7G: instrukcje numerowane wszystko-albo-nic, wciecie wiszace, ochrona
#                         numerow pikselowych, rozszerzanie ucietych wierszy i 1 rozmiar czcionki, 7H: zle_tlumaczenia.json,
#                         offline'owy slownik Hunspell pl_PL z 1 dogrywka bez odrzucania, kontekst ryciny dla pojedynczych
#                         etykiet, laczenie dwuwierszowych WERSALIKOW z glosariusza i propozycje glosariusza).
#                         v2.11.1: zamkniecie Planu 5b (latka po v2.11.0): 5H '--jakosc auto' jako przebieg DODATKOWY
#                         (filter_additive_blocks <30%, oryginal nietkniety, wycinki OCR z kopii tylko dla nowych blokow),
#                         5I filtr transliteracji arabskich (_arabic_translit_bad: znaki ū/ā/ī/ʿ/', <=5 liter spoza glosariusza,
#                         >=50% slow bez polskich koncowek/form), 5J twardy prog czytelnej czcionki 8 px (6 px dla <9 px,
#                         ratunek 2-liniowy i skrot z glosariusza, status 'za mała czcionka — oryginał'), 5K 2-liniowe
#                         etykiety bez powtorzen przez 4C + ochrona skosnego "Avogadro's" przed 1-literowym skrawkiem 's'.
#                        v2.9.0: zamkniecie Planu 3 (3A: audyt B3/B4 + propagacja _consistency_guard, 3B: gradient OLS 8 px
#                        i angled_bg_of rbox, 3C: filtr petli halucynacji RTL w _arabic_noise, 3D: ocena modeli VL CJK,
#                        3E: build_portable.ps1 z twarda kontrola .exe > 25 MB i glosariusza) + fix pustych linii w split_hard_breaks.
#                        v2.8.5: naprawy 4 bledow mix + Plan 3A/3B: is_linear_gradient_bg (OLS 8 px), angled_bg_of (rbox
#                        dla skosnych szarf jak New Edition), _merge_broken_lines (kropki obwodki dymka comics_2),
#                        translation_ok (OF->SZTUKI), AI.translate retry bez listing (USBORNE), _consistency_guard lancuch.
#                        v2.8.0: wdrozenie Planu 2 (patche Gemini 1A-3C: kontrast percentyle, _plur_after_numeral,
#                        _is_chem_token, AI.chat/translate, _consistency_guard, DBNet h=rh/SAT, EXIF/PNG, _fit_layer_to_frame,
#                        atomowy cache, scalanie ostatni_wynik.json) z zachowaniem VRAM 9E-9I, 1A i napraw hybrydy v2.7.7.
#                        v2.7.7: naprawa regresji hybrydy (A1: _hybrid_extend_lines wysokosc+pokrycie+n_seeds>=2,
#                        A2: _hybrid_add_blocks dzielnik min(qarea,barea), A3: _hybrid_drop_angled_slices + SAT dla
#                        rownoleglych skosow, A4: _dedup_nested_todo po OCR, B1: wykrywanie skopiowanego tlumaczenia w batchu).
#                        v2.7.6: domyslny adres LM Studio http://127.0.0.1:1234/v1 + fallback na default_server_urls
#                        z local_models_registry.json (GET /v1/models, timeout 5 s, log ktory zadzialal) + bezpiecznik
#                        wypisuje 'LM Studio nieosiągalne pod <adres>' przy bledzie polaczenia.
#                        v2.7.5: 9I — BEZPIECZNIK VISION (VisionFuse: 2 ilustracje z samymi wyjatkami odczytu => przerwanie
#                        przebiegu komunikatem 'TEST NIEUDANY'), koniec z cichym 'except' w read_one/read_snippets
#                        (PIERWSZY blad Vision na obrazek: typ + 200 znakow do loga) i rzutnik Vision (~1 GB) w wycenie VRAM.
#                        v2.7.3: 9G — tryb "po-kolei" w run: 4 passy (ODCZYT -> swap VRAM -> TLUMACZENIE -> WPIS) z pamieci odczytow.
#                        v2.7.2: 9F — decyzja VRAM (vram_need_gb/choose_mode) + pamięć odczytów (_odczyty.json, zapis atomowy).
#                        v2.7.0: podział monolitu na 4 moduły (filters/render/detect/main) + naprawa hybrydy (1a/1b/1c).
#                        v2.6.0: E3 — hybrydowy detektor tekstu (DBNet ONNX + piksele), --detector,



#                        skaliowany skan obrotow w detect_angled, redukcja pustych ramek na okladkach.
#                        v2.5.0: E2 — akceleracja ink_mask/label_components przez cv2 (fallback numpy),
#          zawezony 'taken' w detect_angled (napisy skosne nie sa wycinane przez scmieci poziome),
#          dogrywkowa mini-mozaika w AI.read_snippets, reciecie sklejonych kolumn '•' po OCR,
#          limit rozdmuchanego duplikatu w translation_ok.
# v2.4.13: D5 — filtr „nie tłumaczyć” jest własnością modułu (koniec z importem z image_text_probe);
#          a) reguła wieloczłonowa nie blokuje już „in a”/„on a”/„to a”; b) B1 — frame_of przycina też margines BOKÓW
#          względem sąsiadów w tym samym pasie, _other_boxes zawiera też ramki już zaplanowane, occ zapisuje PEŁNĄ
#          wysokość ramki; c) B2 — grow_frame_y: pionowe rozszerzanie ciasnych ramek o wolne jednolite tło (ratunek
#          czcionek 6–7 px); cache_key pamięci tłumaczeń zawiera wersję i model tłumacza
# v2.4.12: _same_letters (diakrytyki PL + rozmyte tylko dla wzorow), _untranslated na pelnych slowach, reset batcha
#          bez kopii, twarda regula myslnika, _dup_preposition z pokryciem poziomym, perskie litery w _arabic_noise,
#          tokeny VLM i podkreślniki w normalize_ocr, łańcuchy wiązań w no_translate_reason, _valid_h bez progu dlugosci
# v2.4.11: zdjeta regula o niepowtarzaniu etykiet w prompcie, _untranslated (kopia oryginalu -> ponowna proba),
#          filtr halucynacji ZnSO w blokach pionowych/skosnych, filtr szumu arabskiego i transliteracji

DEFAULT_API_URL = os.environ.get("AQUARIUS_AIOCR_API_URL", "http://127.0.0.1:1234/v1")

# v2.7.6 (1A): kolejnosc adresow zapasowych (uzupelniana o aiocr_local.json, AQUARIUS_AIOCR_EXTRA_URLS i local_models_registry.json)
DEFAULT_SERVER_CANDIDATES = (
    "http://127.0.0.1:1234/v1",
    "http://localhost:1234/v1",
)

SERVER_PROBE_TIMEOUT = 5.0  # v2.7.6: timeout (s) na sprawdzenie GET /v1/models przy starcie



DEFAULT_VISION_MODEL = os.environ.get("AQUARIUS_AIOCR_VISION", "qwen/qwen3-vl-4b")



DEFAULT_TRANSLATE_MODEL = os.environ.get("AQUARIUS_AIOCR_TRANSLATE", "google/gemma-4-12b-qat")



IMG_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")



LANG_NAMES = {"pl": "Polish", "en": "English", "de": "German", "fr": "French", "es": "Spanish",
              "it": "Italian", "cs": "Czech", "uk": "Ukrainian"}



# ===========================================================================
# AI — LM Studio (API zgodne z OpenAI)
# ===========================================================================
def _data_uri(img: Image.Image, max_side: int = 1280, min_side: int = 0) -> str:
    im = img.convert("RGB")
    if min_side and min(im.size) < min_side:
        sc = min_side / min(im.size)
        im = im.resize((int(im.width * sc), int(im.height * sc)), Image.Resampling.LANCZOS)
    im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")



def _normalize_api_url(url: str) -> str:
    """v2.7.6: normalizuje adres LM Studio (usuwa koncowy '/', dopisuje '/v1' dla samego host:port)."""
    u = (url or "").strip().rstrip("/")
    if not u:
        return ""
    if not u.endswith("/v1") and re.match(r"^https?://[^/]+$", u):
        u += "/v1"
    return u


def _models_endpoint(api_url: str) -> str:
    """v2.7.6: buduje pelny adres GET /v1/models dla podanego api_url."""
    u = (api_url or "").strip().rstrip("/")
    if not u:
        return ""
    return u + ("/models" if u.endswith("/v1") else "/v1/models")


def _is_conn_error(e: BaseException) -> bool:
    """v2.7.6: True dla bledow polaczenia/sieci (LM Studio nieosiagalne), False dla HTTP 4xx/5xx."""
    if isinstance(e, urllib.error.HTTPError):
        return False
    return isinstance(e, (urllib.error.URLError, ConnectionError, TimeoutError, OSError))


def load_default_server_urls(registry: dict | None = None, registry_path: str | None = None) -> list[str]:
    """v2.7.6: wczytuje liste default_server_urls z local_models_registry.json (bez duplikatow)."""
    data = registry if isinstance(registry, dict) else None
    if data is None and registry_path and os.path.isfile(registry_path):
        try:
            with open(registry_path, encoding="utf-8-sig") as fh:
                data = json.load(fh)
        except Exception:
            data = None
    if data is None:
        v = _alex_vram()
        if v is not None:
            got = _try_call(v.load_registry, [()], [])
            if isinstance(got, dict):
                data = got
    if data is None:
        _root = os.path.dirname(app_dir())
        for d in filter(None, [os.environ.get("AIOCR_ALEX_DIR"), app_dir(), _root,
                               os.path.join(_root, "AC Alex")]):
            p = os.path.join(d, "local_models_registry.json")
            if os.path.isfile(p):
                try:
                    with open(p, encoding="utf-8-sig") as fh:
                        data = json.load(fh)
                    if isinstance(data, dict):
                        break
                except Exception:
                    continue
    raw = data.get("default_server_urls") if isinstance(data, dict) else None
    out: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            u = _normalize_api_url(str(item)) if isinstance(item, str) else ""
            if u and u not in out:
                out.append(u)
    return out


def probe_lm_studio(api_url: str, timeout: float = SERVER_PROBE_TIMEOUT, api_key: str = "") -> tuple[bool, str]:
    """v2.7.6: sprawdza dostepnosc LM Studio przez GET /v1/models (timeout 5 s). Zwraca (ok, blad)."""
    endpoint = _models_endpoint(api_url)
    if not endpoint:
        return False, "pusty adres serwera"
    req = urllib.request.Request(endpoint, method="GET")
    if api_key:
        req.add_header("Authorization", f"Bearer {api_key}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", errors="replace")
            json.loads(body)
        return True, ""
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:200]}"


def _load_local_extra_server_urls() -> list[str]:
    """Wczytuje opcjonalne adresy zapasowe ze zmiennej AQUARIUS_AIOCR_EXTRA_URLS lub lokalnego pliku aiocr_local.json."""
    raw_urls: list[str] = []
    env_extra = os.environ.get("AQUARIUS_AIOCR_EXTRA_URLS", "").strip()
    if env_extra:
        raw_urls.extend(x.strip() for x in re.split(r"[,;\s]+", env_extra) if x.strip())
    local_cfg = os.path.join(app_dir(), "aiocr_local.json")
    if os.path.isfile(local_cfg):
        try:
            with open(local_cfg, encoding="utf-8-sig") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                vals = data.get("default_server_urls") or data.get("extra_server_urls") or []
                if isinstance(vals, list):
                    raw_urls.extend(str(v) for v in vals if isinstance(v, str))
        except Exception:
            pass
    out: list[str] = []
    for item in raw_urls:
        u = _normalize_api_url(item)
        if u and u not in out:
            out.append(u)
    return out


def _server_candidates(preferred: str, candidates: list[str] | tuple[str, ...] | None = None) -> list[str]:
    """v2.7.6 (1A): buduje zdeduplikowana liste adresow: preferred -> 127.0.0.1 -> localhost -> rejestr -> lokalne/env."""
    ordered: list[str] = []
    if preferred:
        ordered.append(preferred)
    if candidates is not None:
        ordered.extend(candidates)
    else:
        ordered.extend(("http://127.0.0.1:1234/v1", "http://localhost:1234/v1"))
        ordered.extend(load_default_server_urls())
        ordered.extend(_load_local_extra_server_urls())
        ordered.extend(DEFAULT_SERVER_CANDIDATES)
    out: list[str] = []
    for item in ordered:
        u = _normalize_api_url(str(item)) if isinstance(item, str) else ""
        if u and u not in out:
            out.append(u)
    return out


def pick_api_url(preferred: str = DEFAULT_API_URL, candidates: list[str] | tuple[str, ...] | None = None,
                 timeout: float = SERVER_PROBE_TIMEOUT, api_key: str = "", probe=None) -> tuple[str, str]:
    """v2.7.6 (1A): GET <url>/models po kolei dla preferred, 127.0.0.1, localhost, default_server_urls, Tailscale.

    Zwraca (wybrany_url, tekst_logu). Gdy zaden adres nie odpowiada, rzuca VisionUnavailable
    z komunikatem 'LM Studio nieosiągalne pod <preferred> (sprawdzone: ...)' jeszcze przed pierwszym obrazkiem.
    """
    primary = _normalize_api_url(preferred or DEFAULT_API_URL)
    probe_fn = probe or probe_lm_studio
    urls = _server_candidates(primary, candidates)
    checked: list[str] = []
    errors: list[str] = []
    for u in urls:
        ok, err = probe_fn(u, timeout=timeout, api_key=api_key)
        if ok:
            checked.append(f"{u}=OK")
            log_text = f"LM Studio: {u} (sprawdzone: {', '.join(checked)})"
            return u, log_text
        checked.append(f"{u}=BŁĄD")
        errors.append(f"{u} ({err})")
    raise VisionUnavailable(f"LM Studio nieosiągalne pod {primary} (sprawdzone: {'; '.join(errors)})")


def resolve_api_url(api_url: str, log=None, timeout: float = SERVER_PROBE_TIMEOUT, api_key: str = "",
                    fallback_urls: list[str] | None = None, probe=None) -> tuple[str, bool, str]:
    """v2.7.6: sprawdza adres startowy (GET /v1/models, 5 s); przy bledzie polaczenia probuje po kolei
    kandydatow (127.0.0.1, localhost, default_server_urls z local_models_registry.json, Tailscale)
    i zwraca (adres, ok, komunikat_bledu).
    """
    primary = _normalize_api_url(api_url or DEFAULT_API_URL)
    try:
        chosen, log_text = pick_api_url(primary, candidates=fallback_urls, timeout=timeout,
                                        api_key=api_key, probe=probe)
    except VisionUnavailable as e:
        return primary, False, str(e)
    if log is not None:
        log(log_text)
    return chosen, True, ""


class VisionUnavailable(RuntimeError):
    """v2.7.5 (9I): model Vision nie odpowiada — wszystkie odczyty skonczyly sie wyjatkiem.

    Rzucony z run() przy braku polaczenia z LM Studio lub po dwoch pierwszych ilustracjach w pelni
    nieudanych odczytach; test_aiocr_run.py zamienia go na '=== TEST NIEUDANY: ... ===' i kod wyjscia 2.
    """


class VisionFuse:
    """v2.7.5 (9I): BEZPIECZNIK Vision — 2 ilustracje z samymi wyjatkami odczytu => przerwanie przebiegu.

    Uzasadnienie: test 07:21 marnowal ~2,5 s na kazda linie i zwracal puste odczyty, bo model Vision
    zwracal bledy; bez tego bezpiecznika przebieg trwal pelny czas i raport wygladal jak regresja.
    Ilustracja bez zadnych odczytow Vision (brak napisow) NIE liczy sie do bezpiecznika.
    """

    def __init__(self, ai, limit: int = 2):
        self.ai, self.limit, self.bad = ai, limit, 0

    def snapshot(self) -> tuple:
        """Liczby wywolan/bledow Vision przed ilustracja (do porownania po niej)."""
        if self.ai is None:
            return (0, 0)
        return (getattr(self.ai, "vision_calls", 0), getattr(self.ai, "vision_errors", 0))

    def check(self, before: tuple) -> None:
        """Po ilustracji: gdy WSZYSTKIE jej odczyty Vision padly — licznik; 2 takie => VisionUnavailable."""
        if self.ai is None:
            return
        calls = getattr(self.ai, "vision_calls", 0) - before[0]
        errors = getattr(self.ai, "vision_errors", 0) - before[1]
        if calls <= 0:
            return  # ta ilustracja nie miala odczytow Vision — nie liczymy jej do bezpiecznika
        if errors >= calls:
            self.bad += 1
            if self.bad >= self.limit:
                # v2.7.6: przy bledzie polaczenia bezpiecznik wypisuje wprost "LM Studio nieosiągalne pod <adres>".
                raw_err = getattr(self.ai, "vision_error", "") or "brak komunikatu modelu"
                is_conn = bool(getattr(self.ai, "vision_conn_error", False))
                if not is_conn:
                    low = raw_err.lower()
                    is_conn = any(k in low for k in (
                        "urlerror:", "connectionrefusederror:", "connectionerror:",
                        "timeouterror:", "winerror 10061", "nie można nawiązać połączenia",
                        "nie można połączyć się z serwerem",
                    ))
                if is_conn:
                    url = getattr(self.ai, "api_url", "") or DEFAULT_API_URL
                    raise VisionUnavailable(f"LM Studio nieosiągalne pod {url} ({raw_err})")
                raise VisionUnavailable(raw_err)
        else:
            self.bad = 0  # udany odczyt — Vision zyje, licznik zerujemy


class AI:
    def __init__(self, api_url: str = DEFAULT_API_URL, vision_model: str = DEFAULT_VISION_MODEL,
                 translate_model: str = DEFAULT_TRANSLATE_MODEL, api_key: str = "", timeout: int = 300,
                 translate_api_url: str = "", translate_send_image: bool = True,
                 translate_first_timeout: int = 180, translate_use_max_completion_tokens: bool = False):
        self.api_url = _normalize_api_url(api_url or DEFAULT_API_URL)
        self.translate_api_url = _normalize_api_url(translate_api_url) if translate_api_url else ""
        self.vision_model, self.translate_model = vision_model, translate_model
        self.api_key, self.timeout = api_key, timeout
        self.translate_send_image = bool(translate_send_image)
        self.translate_first_timeout = int(translate_first_timeout or 180)
        self.translate_use_max_completion_tokens = bool(translate_use_max_completion_tokens)
        self.translate_calls = 0
        self.min_free_vram_mib: int | None = None
        # v2.7.5 (9I): liczniki odczytow Vision + PIERWSZY blad (typ + 200 znakow) — koniec z cichym 'except'.
        self.vision_calls = 0
        self.vision_errors = 0
        self.vision_error = ""
        self.vision_conn_error = False  # v2.7.6: czy blad Vision to brak polaczenia z LM Studio
        self.vision_img_calls = 0
        self.vision_img_errors = 0
        self.vision_img_error = ""
        self.log = None  # v2.7.5 (9I): callback loga z run() — bez niego blad nie trafi do pliku raportu

    def resolve_server(self, log=None, timeout: float = SERVER_PROBE_TIMEOUT,
                       fallback_urls: list[str] | None = None, probe=None) -> str:
        """v2.7.6: przy starcie sprawdz api_url (GET /v1/models, 5 s); w razie bledu przejdz po default_server_urls."""
        resolved, ok, err = resolve_api_url(
            self.api_url, log=log or self.log, timeout=timeout, api_key=self.api_key,
            fallback_urls=fallback_urls, probe=probe,
        )
        if not ok:
            self.vision_conn_error = True
            self.vision_error = err
            raise VisionUnavailable(err)
        self.api_url = resolved
        return resolved

    def begin_image(self) -> None:
        """v2.7.5 (9I): nowy obrazek — zerujemy licznik bledow PRZED odczytami (log 'pierwszy blad na obrazek')."""
        self.vision_img_calls = 0
        self.vision_img_errors = 0
        self.vision_img_error = ""

    def _note_vision_error(self, e: Exception) -> str:
        """v2.7.5 (9I): koniec z cichym 'except' — PIERWSZY blad Vision na obrazek trafia do logu.

        Zapisuje typ + 200 znakow tresci (globalnie i per obrazek) oraz zwraca komunikat do wypisania.
        """
        msg = f"{type(e).__name__}: {str(e)[:200]}"
        self.vision_errors += 1
        self.vision_img_errors += 1
        if _is_conn_error(e):
            self.vision_conn_error = True
        if not self.vision_error:
            self.vision_error = msg
        if not self.vision_img_error:
            self.vision_img_error = msg
            if self.log is not None:
                try:
                    self.log(f"      ⚠️ Vision (pierwszy blad na obrazek): {msg}")
                except Exception:
                    pass
        return msg

    def chat(self, model: str, prompt: str, image: Image.Image | None = None, max_tokens: int = 1500,
             max_side: int = 1280, temperature: float = 0.0,
             api_url_override: str = "", use_max_completion_tokens: bool = False,
             timeout_override: int | None = None) -> str:
        target_url = _normalize_api_url(api_url_override) if api_url_override else self.api_url
        req_timeout = int(timeout_override) if timeout_override is not None else self.timeout
        content: list = [{"type": "text", "text": prompt}]
        if image is not None:
            content.append({"type": "image_url", "image_url": {"url": _data_uri(image, max_side)}})
        tok_field = "max_completion_tokens" if use_max_completion_tokens else "max_tokens"
        payload = {"model": model, "messages": [{"role": "user", "content": content}], tok_field: max_tokens,
                   "temperature": float(temperature), "stream": False}
        if target_url.startswith("http://"):
            payload["reasoning_effort"] = "none"  # Gemma 4 / Qwen3 bez „myślenia” (jak w probe v1.1.0)
        def _send(pl: dict) -> dict:
            req = urllib.request.Request(target_url + "/chat/completions", data=json.dumps(pl).encode("utf-8"),
                                         method="POST")
            req.add_header("Content-Type", "application/json")
            if self.api_key:
                req.add_header("Authorization", f"Bearer {self.api_key}")
            with urllib.request.urlopen(req, timeout=req_timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))

        try:
            data = _send(payload)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:240]
            # v2.8.0: serwery odrzucające pole reasoning_effort dostają ponowną próbę bez tego parametru
            if e.code == 400 and "reasoning_effort" in payload and "reasoning" in body.lower():
                pl2 = dict(payload)
                pl2.pop("reasoning_effort", None)
                try:
                    data = _send(pl2)
                except Exception as e2:
                    raise RuntimeError(f"HTTP {e.code} ({model}): {e2}")
            elif "terminated" in body.lower() or e.code in (429, 500, 502, 503, 504):
                # v2.12.0 (7I): chwilowe przeładowanie JIT w LM Studio ('{"error":"terminated"}') -> 1 ponowna próba
                time.sleep(1.5)
                try:
                    data = _send(payload)
                except Exception as e2:
                    raise RuntimeError(f"HTTP {e.code} ({model}): {e2}")
            else:
                raise RuntimeError(f"HTTP {e.code} ({model}): {body}")
        except Exception as e:
            if _is_conn_error(e):
                raise  # v2.7.6/v2.8.0: zachowaj oryginalny blad polaczenia dla bezpiecznika VisionFuse
            raise RuntimeError(f"{type(e).__name__} ({model}): {e}")
        msg = ((data.get("choices") or [{}])[0].get("message") or {})
        # v2.8.0: nie podstawiamy reasoning_content za pusty content (chroni przed wpisaniem monologu myślowego)
        txt = msg.get("content") or ""
        txt = re.sub(r"<(?:think|thought)>.*?</(?:think|thought)>", "", str(txt), flags=re.S | re.I)
        return re.sub(r"^\s*```[a-z]*\s*|\s*```\s*$", "", txt.strip()).strip()

    def list_models(self) -> list[str]:
        req = urllib.request.Request(_models_endpoint(self.api_url), method="GET")
        if self.api_key:
            req.add_header("Authorization", f"Bearer {self.api_key}")
        with urllib.request.urlopen(req, timeout=10) as r:
            return [m.get("id", "") for m in json.loads(r.read().decode("utf-8")).get("data", [])]

    # --- KROK 1b: odczyt linii (jedno wywołanie na kilkanaście linii: „mozaika” ponumerowanych wycinków) ---
    def read_one(self, crop: Image.Image) -> str:
        self.vision_calls += 1  # v2.7.5 (9I): kazde wywolanie Vision liczone (bezpiecznik VisionFuse)
        try:
            return (self.chat(self.vision_model, PROMPT_OCR_ONE, upscale(crop), max_tokens=120).splitlines() or [""])[0]
        except Exception as e:
            self._note_vision_error(e)  # v2.7.5 (9I): koniec z cichym 'except' — blad widoczny w logu
            return "NONE"

    def read_snippets(self, crops: list[Image.Image]) -> list[str]:
        out = [""] * len(crops)
        for start in range(0, len(crops), 12):
            part = crops[start:start + 12]
            mosaic = build_mosaic(part, start)
            self.vision_calls += 1  # v2.7.5 (9I)
            try:
                raw = self.chat(self.vision_model, PROMPT_OCR, mosaic, max_tokens=80 + 50 * len(part), max_side=1600)
            except Exception as e:
                self._note_vision_error(e)  # v2.7.5 (9I): PIERWSZY blad na obrazek trafia do logu
                raw = ""
            for m in re.finditer(r"^\s*\[?(\d{1,3})\]?\s*[|:.)]\s*(.*?)\s*$", raw, re.M):
                i = int(m.group(1)) - 1
                if start <= i < start + len(part) and not out[i]:
                    out[i] = m.group(2)
        # v2.5.0 (3b): gdy Qwen pominie wiersze — zamiast dziesiątek pojedynczych read_one (na okładkach
        #              i strona_ar.jpg to dziesiątki zbędnych zapytań HTTP) zbieramy je w mini-mozaiki po 8.
        retry = [i for i, t in enumerate(out)
                 if not t.strip() or re.search(r"\[\d{1,3}\]", t) or re.match(r"^\s*\d{1,3}\s*\|", t)]
        if len(retry) >= 3:
            for s in range(0, len(retry), 8):
                part = [crops[i] for i in retry[s:s + 8]]
                self.vision_calls += 1  # v2.7.5 (9I)
                try:
                    raw = self.chat(self.vision_model, PROMPT_OCR, build_mosaic(part, 0),
                                    max_tokens=80 + 50 * len(part), max_side=1600)
                except Exception as e:
                    self._note_vision_error(e)  # v2.7.5 (9I)
                    raw = ""
                for m in re.finditer(r"^\s*\[?(\d{1,3})\]?\s*[|:.)]\s*(.*?)\s*$", raw, re.M):
                    j = int(m.group(1)) - 1
                    if 0 <= j < len(part):
                        gi = retry[s + j]
                        if not out[gi].strip() or re.search(r"\[\d{1,3}\]", out[gi]) \
                                or re.match(r"^\s*\d{1,3}\s*\|", out[gi]):
                            out[gi] = m.group(2)
            # pojedynczo tylko to, co nadal nie ma treści (albo gdy brakujących jest <= 2)
            for i in retry:
                t = out[i]
                if not t.strip() or re.search(r"\[\d{1,3}\]", t) or re.match(r"^\s*\d{1,3}\s*\|", t):
                    out[i] = self.read_one(crops[i])
        else:
            for i in retry:  # v2.1: model czasem „przeskakuje” wiersz i wkleja numer sąsiada („[2]|”)
                out[i] = self.read_one(crops[i])
        return out

    # --- KROK 3: tłumaczenie wszystkich napisów ilustracji naraz, potem kontrola każdej pozycji ---
    def _gloss(self, items: list[str], glossary: dict) -> str:
        gl = [f"- {s} = {t}" for s, t in glossary.items() if any(s.lower() in it.lower() for it in items)]
        return ("Use these established translations:\n" + "\n".join(gl[:40]) + "\n") if gl else ""

    def _ask(self, prompt: str, img, n: int, temperature: float = 0.0) -> str:
        use_img = img if self.translate_send_image else None
        t_url = self.translate_api_url
        use_mct = self.translate_use_max_completion_tokens
        req_to = max(self.timeout, self.translate_first_timeout) if (t_url and self.translate_calls == 0) else None
        if use_img is None:
            out = self.chat(
                self.translate_model, prompt, None, max_tokens=150 + 80 * n, temperature=temperature,
                api_url_override=t_url, use_max_completion_tokens=use_mct, timeout_override=req_to,
            )
        else:
            try:
                out = self.chat(
                    self.translate_model, prompt, use_img, max_tokens=150 + 80 * n, max_side=1024,
                    temperature=temperature, api_url_override=t_url, use_max_completion_tokens=use_mct,
                    timeout_override=req_to,
                )
            except RuntimeError:
                out = self.chat(
                    self.translate_model, prompt, None, max_tokens=150 + 80 * n, temperature=temperature,
                    api_url_override=t_url, use_max_completion_tokens=use_mct, timeout_override=req_to,
                )  # model bez Vision
        self.translate_calls += 1
        if t_url and self.translate_calls == 1:
            free_mib = _vram.sprawdz_po_odpowiedzi(log=self.log or (lambda *_: None))
            if free_mib is not None:
                self.min_free_vram_mib = free_mib if self.min_free_vram_mib is None else min(self.min_free_vram_mib, free_mib)
        return out

    def translate(self, items: list[str], img: Image.Image, lang: str, context: str, glossary: dict,
                  log=None, all_page_texts: list[str] | None = None) -> list[str]:
        L = LANG_NAMES.get(lang, lang)
        g_low = {k.strip().lower(): v for k, v in (glossary or {}).items()}
        page_texts = list(dict.fromkeys(
            [t for t in (all_page_texts if all_page_texts is not None else items) if (t or "").strip()]
            + [t for t in items if (t or "").strip()]
        ))
        page_has_cjk = any(_RE_CJK.search(x or "") for x in page_texts)
        # v2.12.0 (7H.3): wyznacz pełny kontekst ryciny (typ książki + podpis rysunku 'Figure X-Y...')
        #                 przekazywany ZARÓWNO do batcha, JAK I do pojedynczych etykiet i dogrywek.
        fig_ctx = build_figure_context(page_texts, base_context=context)
        cjk_gloss = (
            (
                "- Never translate Chinese/CJK personal names into English common words.\n"
                f"- On Chinese/CJK covers, space-separated uppercase Hanyu Pinyin lines that romanize a Chinese title on the page must be translated into {L} by meaning, not left unchanged in Pinyin.\n"
            )
            if page_has_cjk else ""
        )
        # v2.4.6 + v2.12.0: pełna lista napisów całego obrazka (wraz z podpisem i pozycjami z glosariusza)
        listing = "\n".join(f"- {t}" for t in page_texts[:60])
        prompt = PROMPT_TRANSLATE.format(context=fig_ctx, lang=L,
                                         glossary=cjk_gloss + self._gloss(items, glossary),
                                         listing=listing,
                                         items="\n".join(f"{i + 1}|{t}" for i, t in enumerate(items)))
        raw = self._ask(prompt, img, len(items))
        out = [""] * len(items)
        n_lines = 0
        for m in re.finditer(r"^\s*(\d{1,3})\s*[|:.)]\s*(.*?)\s*$", raw, re.M):
            n_lines += 1
            i = int(m.group(1)) - 1
            if 0 <= i < len(items) and not out[i]:
                out[i] = normalize_pipe_spacing(items[i], clean_translation(m.group(2)))
        bad = [i for i, (s_, t_) in enumerate(zip(items, out))
               if not translation_ok(s_, t_, lang) or _is_logo_hallucination(s_, t_, g_low)]
        # v2.7.7 (B1) + v2.9.1 (4A): wykryj skopiowane/przesuniete tlumaczenie miedzy niepodobnymi zrodlami (difflib < 0.5)
        _dup_bad = _find_dup_suspects(items, out)
        if _dup_bad:
            for _di in _dup_bad:
                out[_di] = ""
            bad = sorted(set(bad) | _dup_bad)
        # v2.1: model rozbił napis na kilka linii albo przesunął numerację → zła pozycja = osobne tłumaczenie;
        # gdy podejrzanych jest dużo (przesunięcie całej listy) — każdą pozycję tłumaczymy osobno
        # v2.4.12: pozycji odrzuconych WYŁĄCZNIE jako „kopia oryginału” (nazwiska autorów) nie wliczamy do
        #          resetu całego batcha — inaczej okładka z nazwiskiem kasuje spójne tłumaczenie tytułu grupowego.
        shifted = [i for i in bad if not (out[i] and _untranslated(items[i], out[i]))]
        if n_lines > len(items) or len(shifted) > max(1, len(items) // 4):
            bad = list(range(len(items)))
            out = [""] * len(items)  # v2.8.0: wyczyść przesunięty batch — nie zostawiaj cudzej etykiety przy błędzie dogrywki
        if bad and log:
            log(f"      kontrola tłumaczenia: {len(bad)}/{len(items)} pozycji tłumaczę osobno")
        for i in bad:
            is_pinyin = _is_cjk_pinyin_line(items[i], page_has_cjk)
            # v2.8.5 / v2.9.1 (4A): pozycja z _dup_bad lub logo dostaje puste listing i brak obrazka calosci,
            #         zeby VLM nie skopiowal sasiedniego napisu ani z listy kontekstu, ani z okladki;
            #         jednak podpis rysunku i typ książki w `fig_ctx` (7H.3) pozostają ZAWSZE obecne.
            isolated = (not is_pinyin) and ((i in _dup_bad) or _is_logo_hallucination(items[i], out[i], g_low))
            ctx_list = "(none)" if isolated else "\n".join(f"- {t}" for t in page_texts[:60] if t != items[i]) or "(none)"
            fig_ctx_one = build_figure_context([t for t in page_texts if t != items[i]] or page_texts, base_context=context)
            item_q = (
                f"{items[i]}\n(Note: this uppercase syllable line on a Chinese cover is Hanyu Pinyin romanizing a Chinese title on this page — translate its meaning into {L}, do NOT repeat the Pinyin syllables.)"
                if is_pinyin else items[i]
            )
            p1 = PROMPT_TRANSLATE_ONE.format(context=fig_ctx_one, lang=L, listing=ctx_list,
                                             glossary=cjk_gloss + self._gloss([items[i]], glossary), item=item_q)
            t = ""
            same_t = (
                out[i]
                if (not is_pinyin and out[i] and _same_letters(out[i], items[i]) and "|" not in out[i])
                else ""
            )
            im_seq = (None,) if isolated else (img, None)
            last_cand = out[i]
            for im_ in im_seq:
                try:
                    cand = normalize_pipe_spacing(
                        items[i],
                        clean_translation((self._ask(p1, im_, 1).strip().splitlines() or [""])[0]),
                    )
                except Exception:
                    cand = ""
                if cand:
                    last_cand = cand
                if translation_ok(items[i], cand, lang) and not _is_logo_hallucination(items[i], cand, g_low):
                    t = cand
                    break
                if _is_logo_hallucination(items[i], cand, g_low):
                    same_t = items[i]
                elif not is_pinyin and cand and _same_letters(cand, items[i]) and "|" not in cand:
                    same_t = cand
            # v2.12.0 (7I): gdy Gemma QAT wtrąciła pojedynczy obcy znak nie-łaciński (np. 'Sz七-osobowa tratwa'),
            #               wykonaj 1 czysto tekstową poprawkę z temp=0.2 i wymogiem wyłącznie liter alfabetu docelowego.
            if (
                not t
                and last_cand
                and lang in ("pl", "en", "de", "fr", "es", "it", "cs")
                and any(
                    ch.isalpha() and ch not in items[i] and not unicodedata.name(ch, "LATIN").startswith("LATIN")
                    for ch in last_cand
                )
            ):
                p_lat = (
                    p1
                    + f"\n(IMPORTANT: Your previous draft '{last_cand}' contained a foreign non-Latin character. "
                    f"Rewrite the complete {L} translation cleanly using ONLY standard {L} Latin alphabet letters "
                    f"and keeping all digits/numbers from '{items[i]}' intact!)"
                )
                try:
                    try:
                        cand_lat = clean_translation((self._ask(p_lat, None, 1, temperature=0.2).strip().splitlines() or [""])[0])
                    except TypeError:
                        cand_lat = clean_translation((self._ask(p_lat, None, 1).strip().splitlines() or [""])[0])
                except Exception:
                    cand_lat = ""
                if cand_lat:
                    last_cand = cand_lat
                if translation_ok(items[i], cand_lat, lang) and not _is_logo_hallucination(items[i], cand_lat, g_low):
                    t = cand_lat
            if t:
                out[i] = t
            elif same_t and not _arabic_noise(items[i]) and not _arabic_translit_bad(items[i], same_t):
                # v2.8.0: wszystkie próby zwróciły oryginał (np. nazwisko autora / logo) -> status "bez zmian"
                out[i] = same_t
            else:
                if callable(log):
                    log(f"      ⚠️ odrzucono tłumaczenie dla {items[i]!r} (kandydat: {last_cand!r})")
                out[i] = ""  # lepiej zostawić oryginał niż wstawić złe tłumaczenie
        # v2.9.1 (4A) + v2.12.0 (7H.2): wspolna walidacja przeciekow + JEDNA dogrywka slownikowa pl_PL
        return validate_image_translations(
            items, out, ai=self, img=img, lang=lang, context=fig_ctx,
            glossary=glossary, log=log, already_retried=_dup_bad,
            all_page_texts=page_texts,
        )


# v2.9.1 (4A): wspolna walidacja przeciekow tlumaczen i marek/logo (dla trybu 'razem' i 'po-kolei')
_LOGO_COMPOUND_TAILS = (
    "fish", "worm", "bird", "weed", "wood", "root", "burn", "bite", "ache", "drift", "craft",
    "light", "water", "stone", "grass", "berry", "fly", "bug", "shell", "wort", "bush", "tree",
    "leaf", "seed", "bark", "skin", "bone", "horn", "tail", "wing", "claw", "tooth",
)


def _is_logo_hallucination(src: str, tr: str, g_low: dict | None = None) -> bool:
    """v2.9.1 (4A.3): pojedyncze slowo WERSALIKAMI (marka/logo: USBORNE, TUTTLE), ktorego tlumaczenie
    jest > 2x dluzsze i zawiera spacje -> halucynacja/przeciek (powinno zostac 'bez zmian')."""
    s, t = (src or "").strip(), (tr or "").strip()
    if not s or not t or t in ("-", "–", "—") or _same_letters(t, s):
        return False
    if not re.fullmatch(r"[A-Z]{3,}", s) or s in _ARTICLE_ONLY or s in _EN_2_WORDS:
        return False
    if g_low and s.lower() in g_low:
        return False
    low = s.lower()
    if any(low.endswith(tail) and len(low) > len(tail) + 1 for tail in _LOGO_COMPOUND_TAILS):
        return False
    return (" " in t) and (len(t) > 2 * len(s))


def _sources_similar(a: str, b: str) -> bool:
    """v2.9.1 (4A.2): podobienstwo dwoch zrodel (difflib >= 0.5, np. 'Gentleman 1' vs 'Gentleman 2')."""
    sa = re.sub(r"\s+", " ", (a or "").strip()).lower()
    sb = re.sub(r"\s+", " ", (b or "").strip()).lower()
    if not sa or not sb:
        return False
    if sa == sb:
        return True
    return difflib.SequenceMatcher(None, sa, sb).ratio() >= 0.5


def _find_dup_suspects(sources: list[str], translations: list[str]) -> set[int]:
    """v2.9.1 (4A.2): w obrebie jednego obrazka wskazuje indeksy KROTSZYCH zrodel, ktore dostaly
    to samo tlumaczenie (po normalizacji) co dluzsze niepodobne zrodlo (difflib < 0.5)."""
    by_tr: dict[str, list[int]] = {}
    for i, (s_, t_) in enumerate(zip(sources, translations)):
        ts = (t_ or "").strip()
        if not ts or ts in ("-", "–", "—") or _same_letters(ts, s_):
            continue
        key = _plain(ts)
        if key:
            by_tr.setdefault(key, []).append(i)
    suspects: set[int] = set()
    for idxs in by_tr.values():
        if len(idxs) < 2:
            continue
        for a_i in range(len(idxs)):
            for b_i in range(a_i + 1, len(idxs)):
                ia, ib = idxs[a_i], idxs[b_i]
                sa, sb = (sources[ia] or "").strip(), (sources[ib] or "").strip()
                if not sa or not sb or sa.lower() == sb.lower():
                    continue
                if _sources_similar(sa, sb):
                    continue
                if len(sa) < len(sb):
                    suspects.add(ia)
                elif len(sb) < len(sa):
                    suspects.add(ib)
                else:
                    suspects.add(ia)
                    suspects.add(ib)
    return suspects


def validate_image_translations(sources: list[str], translations: list[str], ai: AI | None = None,
                                img: Image.Image | None = None, lang: str = "pl", context: str = "",
                                glossary: dict | None = None, log=None,
                                already_retried: set[int] | None = None,
                                already_spell_checked: set[str] | None = None,
                                all_page_texts: list[str] | None = None) -> list[str]:
    """v2.9.1 (4A) + v2.12.0 (7H.2 / 7H.3): JEDNA wspólna walidacja tłumaczeń obrazka ('razem' i 'po-kolei').

    1) Marka/logo WERSALIKAMI (USBORNE, TUTTLE) z tłumaczeniem > 2x dłuższym i ze spacją -> oryginał ('bez zmian').
    2) Dwa różne niepodobne źródła (difflib < 0.5) z tym samym tłumaczeniem -> krótsze tłumacz ponownie osobno
       (z podpisem ryciny i typem książki w `fig_ctx`, lecz bez listy sąsiadów); jeśli nadal to samo -> oryginał.
    3) v2.12.0 (7H.2): kontrola słownikowa Hunspell `pl_PL` — nieznane słowo wywołuje DOKŁADNIE JEDNĄ ponowną
       próbę tłumaczenia ze wskazaniem tego słowa i NIGDY nie powoduje odrzucenia tłumaczenia.
    """
    out = list(translations)
    glossary = glossary or {}
    g_low = {k.strip().lower(): v for k, v in glossary.items()}
    retried = set(already_retried or ())
    spell_done = set(already_spell_checked or ())
    page_texts = list(dict.fromkeys([t for t in (all_page_texts if all_page_texts is not None else sources) if (t or "").strip()]))
    fig_ctx = build_figure_context(page_texts, base_context=context)
    L = LANG_NAMES.get(lang, lang)

    for i, (s_, t_) in enumerate(zip(sources, out)):
        if _is_logo_hallucination(s_, t_, g_low):
            out[i] = s_
    suspects = sorted(_find_dup_suspects(sources, out))
    if suspects:
        to_retry = [i for i in suspects if ai is not None and i not in retried]
        if to_retry:
            if log:
                log(f"      walidacja przecieków: {len(to_retry)} pozycji tłumaczę osobno")
            for i in to_retry:
                s_ = sources[i]
                p1 = PROMPT_TRANSLATE_ONE.format(context=fig_ctx, lang=L, listing="(none)",
                                                 glossary=ai._gloss([s_], glossary), item=s_)
                cand = ""
                try:
                    cand = clean_translation((ai._ask(p1, None, 1).strip().splitlines() or [""])[0])
                except Exception:
                    cand = ""
                if cand and translation_ok(s_, cand, lang) and not _is_logo_hallucination(s_, cand, g_low):
                    out[i] = cand
                else:
                    out[i] = s_
        for i in suspects:
            if _is_logo_hallucination(sources[i], out[i], g_low):
                out[i] = sources[i]
        for i in _find_dup_suspects(sources, out):
            out[i] = sources[i]

    # v2.12.0 (7H.2): słownik polski pl_PL — JEDNA ponowna próba ze wskazaniem nieznanych słów, NIGDY odrzucenie
    if lang == "pl" and ai is not None and hasattr(ai, "_ask"):
        spell = get_polish_spellchecker()
        if spell.available:
            listing_ctx = "\n".join(f"- {t}" for t in page_texts[:60]) or "(none)"
            for i, (s_, t_) in enumerate(zip(sources, out)):
                if not s_ or not t_ or s_ in spell_done or s_.strip().lower() in g_low:
                    continue
                if t_.strip() in ("-", "–", "—") or _same_letters(t_, s_):
                    continue
                unk_words = find_unknown_polish_words(s_, t_, glossary=glossary, spell=spell)
                if not unk_words:
                    continue
                spell_done.add(s_)
                # Fast exact/fuzzy IUPAC recovery for clipped/mangled chemical element names before calling LLM
                _iupac_fix = lookup_iupac_fuzzy(s_, lang)
                if _iupac_fix:
                    out[i] = _iupac_fix
                    continue
                bad_parts = []
                for uw in unk_words:
                    sugs = spell.suggest(uw, limit=4)
                    bad_parts.append(f"{uw} (dictionary suggestions: {', '.join(sugs)})" if sugs else uw)
                bad_list = "; ".join(bad_parts)
                if callable(log):
                    log(f"      [7H.2] słownik pl_PL: ponowna próba dla {s_!r} (nieznane słowa: {', '.join(unk_words)})")
                p_sp = PROMPT_TRANSLATE_SPELL_RETRY.format(
                    context=fig_ctx,
                    lang=L,
                    listing=listing_ctx,
                    glossary=ai._gloss([s_], glossary) if hasattr(ai, "_gloss") else "",
                    item=s_,
                    prev_tr=t_,
                    bad_words=bad_list,
                )
                cand_sp = ""
                try:
                    # Slight temperature (0.25) avoids deterministically repeating the same nonexistent neologism
                    try:
                        _raw_sp = ai._ask(p_sp, None, 1, temperature=0.25)
                    except TypeError:
                        _raw_sp = ai._ask(p_sp, None, 1)
                    cand_sp = clean_translation((_raw_sp.strip().splitlines() or [""])[0])
                except Exception:
                    cand_sp = ""
                is_single_latin_word = (
                    len(s_.split()) == 1
                    and "-" not in s_
                    and "/" not in s_
                    and not _RE_CJK.search(s_)
                    and not _RE_RTL.search(s_)
                )
                too_verbose_1w = is_single_latin_word and len(cand_sp.split()) >= 3
                cand_unk = (
                    find_unknown_polish_words(s_, cand_sp, glossary=glossary, spell=spell)
                    if cand_sp else unk_words
                )
                if (
                    cand_sp
                    and not too_verbose_1w
                    and len(cand_unk) < len(unk_words)
                    and translation_ok(s_, cand_sp, lang)
                    and not _is_logo_hallucination(s_, cand_sp, g_low)
                ):
                    out[i] = cand_sp
                    # Ponownie sprawdź przeciek po dogrywce słownikowej
                    if i in _find_dup_suspects(sources, out):
                        out[i] = t_
                # Uzupełnij wyłącznie jednoznaczne brakujące polskie znaki diakrytyczne (np. OSOB -> OSÓB, SNIEGOWY -> ŚNIEGOWY)
                out[i] = restore_missing_polish_diacritics(s_, out[i], glossary=glossary, spell=spell)
                # Jeśli dogrywka zwróciła puste/niepoprawne -> ZOSTAWIAMY `t_` (NIGDY samo odrzucenie!)
    return out



PROMPT_OCR = (
    "This image is a list of numbered text snippets cut out of a figure. Each row starts with a number tag [n] "
    "followed by one snippet.\nFor EACH row output one line: n|text\n"
    "text = the snippet copied exactly as printed (do not translate, do not correct). Write chemical subscripts and "
    "superscripts with Unicode characters (H₂O, C₈H₁₈, Na⁺). If a snippet has no readable text, output n|NONE.\n"
    "Output only these lines.")



PROMPT_OCR_ONE = ("Read the text in this image exactly as printed. Output only that text on one line. Use Unicode "
                  "subscripts for chemical formulas (H₂O). If there is no readable text, output: NONE")



PROMPT_TRANSLATE = (
    "You translate the text labels of ONE figure from a {context} into {lang}. The figure is attached for context.\n"
    "Rules:\n- Output exactly one line per label: n|translation\n"
    "- Use the standard terminology of {lang} textbooks. Be concise: the label must fit in the same place.\n"
    "- Always interpret polysemous words strictly according to the figure caption, book type, and any parenthetical "
    "definition in the label itself (e.g. zoological/fish species on an animal figure, exact tree/wood/tinder terms "
    "on a bushcraft/fire figure — distinguish elm=wiąz vs. ash=jesion and rotten wood/punk=próchno vs. charcoal — "
    "weapons/stone clubs=maczugi/pałki, raft divider=przegroda, and canonical {lang} names of classic literary or "
    "fairy-tale characters in a story).\n"
    "- Write pure, grammatically correct {lang} with full diacritical marks (even in ALL-CAPS, keep Ś, Ć, Ó, Ł, Ż, "
    "Ź, Ą, Ę, Ń); never invent non-existent inflections or merge words, and never leave untranslated English words "
    "next to {lang} words.\n"
    "- Keep chemical formulas, symbols, units, numbers and letters such as A, B, (a) unchanged; keep "
    "subscripts/superscripts as Unicode (H₂O).\n- Keep the capitalization style (lowercase stays lowercase).\n"
    "- Translate only what is in the label: do not add letters, words or symbols that are not there.\n"
    "- Each numbered item is ONE label even if it is long; answer with exactly the same numbers, one line each.\n"
    "- Consecutive items can be pieces of one phrase split over lines: translate each piece so that, read in order, "
    "they form a correct phrase.\n"
    "- Translate full book or cover titles naturally as one grammatically coherent phrase (e.g. OPENING THE DRAGON "
    "GATE -> OTWARCIE SMOCZEJ BRAMY, THE ART OF WAR -> SZTUKA WOJNY), without slashes or placeholder hyphens.\n"
    "- If a standalone item is only an article or preposition (THE, A, AN, OF) from a split title and has no "
    "separate word in {lang} (because the neighboring words carry the full phrase), output a single hyphen: n|-\n"
    "- The list below is the COMPLETE text of this figure, given for context only. Translate ONLY the numbered "
    "labels; never copy, repeat or append a neighbouring label into another one, and never merge two labels into "
    "one answer.\n"
    "- Translate publisher names, imprints and bracketed tags into {lang} as well (never leave English words "
    "like \"Publishing House\" or \"Co., Ltd.\" when {lang} is not English).\n"
    "- No explanations, no quotes, no notes.\n{glossary}All labels of this figure (context only):\n{listing}\n"
    "Labels to translate:\n{items}")



PROMPT_TRANSLATE_ONE = (
    "You translate ONE text label of a figure into {lang}.\n"
    "Book & figure context: {context}\n"
    "All labels of this figure (for context only):\n{listing}\n{glossary}"
    "Translate ONLY this label into {lang}, very concisely so it fits in a tight diagram box, keeping all numbers "
    "(if the label itself begins with 'Figure X-Y.' or 'Table X-Y.', ALWAYS start your answer with 'Rys. X-Y.' or "
    "'Tab. X-Y.' keeping X-Y intact!), symbols and formulas unchanged and keeping its capitalization style "
    "(with full {lang} diacritics such as Ś, Ó, Ł, Ż, Ź, Ą, Ę, Ć, Ń even in ALL-CAPS). Interpret polysemous words "
    "strictly according to the book & figure context above and any parenthetical definition (e.g. fish/animal "
    "species on a zoology figure, exact tree/material terms on a craft figure, canonical {lang} names of classic "
    "fairy-tale characters in an Oz story — never output English "
    "words when {lang} is not English). The label may be a fragment of a longer phrase: translate exactly this "
    "fragment and do NOT repeat words that belong to neighbouring labels.\n"
    "If the label is ONLY an article or preposition (THE, A, AN, OF) from a split title and has no separate word "
    "in {lang}, output a single hyphen: -\n"
    "Label to translate into {lang}:\n>>> {item} <<<\n"
    "Output ONLY the {lang} translation of the text between >>> and <<< on one line (without >>> or <<<):")


PROMPT_TRANSLATE_SPELL_RETRY = (
    "Popraw błędy słownikowe w polskim tłumaczeniu JEDNEGO napisu z ilustracji ({context}).\n"
    "Wszystkie napisy na tej ilustracji (tylko dla kontekstu):\n{listing}\n{glossary}"
    "Oryginalny napis:\n{item}\n"
    "Odrzucone słowa NIEISTNIEJĄCE w słowniku języka polskiego (BEZWZGLĘDNY ZAKAZ ich ponownego użycia!):\n{bad_words}\n"
    "Zasady poprawy:\n"
    "- Przetłumacz oryginalny napis od nowa na czystą, poprawną polszczyznę — NIE WOLNO powtórzyć żadnego z błędnych "
    "słów powyżej! Rozdziel spacją ewentualne dwa sklejone rzeczowniki (np. 'life raft sails' -> 'żagli tratw'), "
    "zastosuj właściwą polską odmianę (biernik r. męskiego '-a', np. 'Stracha', nigdy żeńskie '-ę') oraz pełne znaki "
    "diakrytyczne Ą, Ć, Ę, Ł, Ń, Ó, Ś, Ź, Ż także w WERSALIKACH (np. 'OSÓB', 'ŚNIEGOWY').\n"
    "- Zachowaj ścisłą terminologię kontekstu ilustracji (np. elm = wiąz, nigdy jesion; punk / rotted wood = próchno, "
    "nigdy węgiel drzewny; forked = rozwidlony, split = rozszczepiony, wrapped = owinięty, handle = rękojeść; "
    "snowdrift = zaspa, sheet = płachta/arkusz, divider = przegroda; "
    "postacie z Krainy Oz: Strach na Wróble / Blaszany Drwal / Tchórzliwy Lew — bez rusycyzmów "
    "i bez gubienia rzeczowników).\n"
    "- Tłumaczenie musi być bardzo zwięzłe (pojedynczy krótki wyraz z etykiety schematu tłumacz na 1 krótkie słowo, "
    "nigdy na wielowyrazowy opis!) i zachować wszystkie liczby, symbole oraz styl wielkości liter oryginału.\n"
    "Wypisz WYŁĄCZNIE poprawione polskie tłumaczenie w jednej linii, bez żadnych wyjaśnień:")



# ===========================================================================
# Jedna ilustracja
# ===========================================================================
def _unrot_box(box: list[int], rot_mode: str, W: int, H: int) -> list[int]:
    """v2.4: współrzędne z obrazka obróconego o 90° (cw=ROTATE_270, ccw=ROTATE_90) → oryginał (W×H)."""
    u0, v0, u1, v1 = box
    if rot_mode == "cw":
        return [v0, H - u1, v1, H - u0]
    return [W - v1, u0, W - v0, u1]



def _dedup_nested_todo(todo: list[dict]) -> list[dict]:
    """v2.7.7 (A4): usuwa zagniezdzone duplikaty POSROD ZAKWALIFIKOWANYCH blokow poziomych (po OCR).

    Gdy dwa poziome bloki A i B maja status 'do tłumaczenia' i nakladaja sie >= 60% mniejszego pola:
    - ten sam tekst (np. rozdety blok wchlaniajacy rysunek vs ciasna etykieta) -> zostaje CIASNY,
    - mniejszy jest podfragmentem wiekszego (np. linia/slowo wewnatrz akapitu/tytulu) -> zostaje PELNY.
    Blok nadrzedny odrzucony wczesniej (np. 'tło niejednolite') NIE jest w `todo`, wiec nie kasuje dzieci.
    """
    def _words(txt: str) -> set[str]:
        return set(re.findall(r"[^\W_]+", (txt or "").lower(), re.UNICODE))

    dropped: set[int] = set()
    horiz = [i for i, b in enumerate(todo) if not (b.get("vertical") or b.get("angled"))]
    for ai_pos in range(len(horiz)):
        i = horiz[ai_pos]
        if i in dropped:
            continue
        for bi_pos in range(ai_pos + 1, len(horiz)):
            j = horiz[bi_pos]
            if j in dropped or i in dropped:
                continue
            ba, bb = todo[i], todo[j]
            xa0, ya0, xa1, ya1 = ba["box"]
            xb0, yb0, xb1, yb1 = bb["box"]
            aa = max(1, (xa1 - xa0) * (ya1 - ya0))
            ab = max(1, (xb1 - xb0) * (yb1 - yb0))
            if _inter(ba["box"], bb["box"]) < 0.60 * min(aa, ab):
                continue
            wa, wb = _words(ba.get("text", "")), _words(bb.get("text", ""))
            if not wa or not wb:
                continue
            small_i, big_i = (i, j) if aa <= ab else (j, i)
            ws, wbig = (wa, wb) if aa <= ab else (wb, wa)
            common = len(ws & wbig)
            if common >= 0.80 * max(len(ws), len(wbig)):
                todo[big_i]["status"] = "duplikat ramki"
                dropped.add(big_i)
            elif common >= 0.60 * len(ws) and len(wbig) > len(ws):
                todo[small_i]["status"] = "duplikat ramki"
                dropped.add(small_i)
    return [b for idx, b in enumerate(todo) if idx not in dropped]


def _open_rgb(path: str) -> Image.Image:
    """v2.8.0: otwiera obraz z orientacją EXIF i spłaszcza przezroczystość PNG na białe tło."""
    from PIL import ImageOps
    with Image.open(path) as raw_im:
        im = ImageOps.exif_transpose(raw_im)
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            bg.alpha_composite(rgba)
            return bg.convert("RGB")
        return im.convert("RGB")


def _fit_layer_to_frame(lay: Image.Image, fw: int, fh: int) -> Image.Image:
    """v2.8.0: awaryjne doskalowanie warstwy tekstu, gdy przy 5 px słowo przekracza wymiary ramki."""
    if fw <= 0 or fh <= 0 or (lay.width <= fw and lay.height <= fh):
        return lay
    sc = min(fw / max(1, lay.width), fh / max(1, lay.height))
    return lay.resize((max(1, int(lay.width * sc)), max(1, int(lay.height * sc))), Image.Resampling.LANCZOS)


_SKIP_CHAIN_STATUS = frozenset({
    "liczba", "symbol", "izotop", "jednostka", "wzór chemiczny", "wzór", "bez słów", "pusty",
    "brak tekstu", "duplikat ramki",
})
_BAD_CHAIN_STATUS = frozenset({
    "tło niejednolite", "odczyt nie pasuje do pikseli", "brak tłumaczenia",
    "część nieprzetłumaczonego tytułu",
})


def find_title_chains(blocks: list[dict], W_img: int = 0) -> list[list[dict]]:
    """v2.9.2 (4B): wykrywa wieloliniowe lancuchy duzych tytulow WERSALIKAMI (THE / ART / OF / WAR,
    OPENING / THE / DRAGON / GATE, LIVING / WATER) o wspolnej osi/wyrownaniu i spojnym tle."""
    cands: list[dict] = []
    for b in blocks:
        if b.get("vertical") or b.get("angled") or len(b.get("lines", [])) != 1:
            continue
        txt = (b.get("text") or "").strip()
        if not txt or _RE_CJK.search(txt) or _RE_RTL.search(txt):
            continue
        up = txt.upper()
        st = b.get("status", "")
        if st in _SKIP_CHAIN_STATUS and not (up == "A" and st == "symbol"):
            continue
        if not (_caps(txt) or up == "A"):
            continue
        if len(txt.split()) > 3 or txt[-1] in ".:;":
            continue
        bh = max((l["box"][3] - l["box"][1] for l in b["lines"]), default=b["box"][3] - b["box"][1])
        if (b["box"][2] - b["box"][0]) < 0.8 * max(1, bh):
            continue
        fh = (b["frame"][3] - b["frame"][1]) if b.get("frame") else bh
        if up in _TITLE_STOP:
            if bh < 12:
                continue
        elif bh < 28 and fh < 30:
            continue
        cands.append(b)
    if len(cands) < 2:
        return []
    cands.sort(key=lambda b: (b["box"][1], b["box"][0]))

    def _bh(b: dict) -> int:
        return max((l["box"][3] - l["box"][1] for l in b.get("lines", [])), default=b["box"][3] - b["box"][1])

    def _bg_compat(a: dict, b: dict) -> bool:
        if a.get("bg_gradient") and b.get("bg_gradient"):
            return True
        if bool(a.get("dark")) != bool(b.get("dark")):
            return False
        bga, bgb = a.get("bg"), b.get("bg")
        if not bga or not bgb:
            return True
        return max(abs(int(ca) - int(cb)) for ca, cb in zip(bga, bgb)) <= 65

    def _can_join(ch: list[dict], nb: dict) -> bool:
        pb = ch[-1]
        if nb["box"][1] < pb["box"][3] - 6:
            return False
        if not _bg_compat(pb, nb):
            return False
        seq = ch + [nb]
        content_hs = [_bh(x) for x in seq if (x.get("text") or "").strip().upper() not in _TITLE_STOP]
        conn_hs = [_bh(x) for x in seq if (x.get("text") or "").strip().upper() in _TITLE_STOP]
        if content_hs:
            if max(content_hs) > 1.35 * min(content_hs):
                return False
            h_ref = max(content_hs)
            if any(ch_h < 0.35 * h_ref or ch_h > 1.25 * h_ref for ch_h in conn_hs):
                return False
        else:
            h_ref = max(_bh(pb), _bh(nb))
        gap_y = nb["box"][1] - pb["box"][3]
        if gap_y > 2.5 * h_ref:
            return False
        ux0 = min(x["box"][0] for x in seq)
        ux1 = max(x["box"][2] for x in seq)
        seq_ids = {id(x) for x in seq}
        for m in blocks:
            if id(m) in seq_ids or m.get("vertical") or m.get("angled"):
                continue
            mt = (m.get("text") or "").strip()
            if not mt or m.get("status") in ("brak tekstu", "duplikat ramki"):
                continue
            mx0, my0, mx1, my1 = m["box"]
            if my0 >= pb["box"][3] - 2 and my1 <= nb["box"][1] + 2 and min(mx1, ux1) - max(mx0, ux0) > 0:
                return False
        al = title_chain_align(seq, W_img)
        if al != "staggered":
            return True
        if len(seq) == 2 and len(content_hs) == 2 and min(content_hs) >= 60 and gap_y <= 0.35 * h_ref:
            w0, w1 = seq[0]["box"][2] - seq[0]["box"][0], seq[1]["box"][2] - seq[1]["box"][0]
            if min(seq[0]["box"][2], seq[1]["box"][2]) - max(seq[0]["box"][0], seq[1]["box"][0]) >= 0.35 * min(w0, w1):
                return True
        return False

    used: set[int] = set()
    chains: list[list[dict]] = []
    for i, start_b in enumerate(cands):
        if id(start_b) in used:
            continue
        ch = [start_b]
        for cand_b in cands[i + 1:]:
            if id(cand_b) in used:
                continue
            if _can_join(ch, cand_b):
                ch.append(cand_b)
        has_content = any((x.get("text") or "").strip().upper() not in _TITLE_STOP for x in ch)
        if len(ch) >= 2 and has_content:
            chains.append(ch)
            for x in ch:
                used.add(id(x))
    return chains


def prepare_title_chains(blocks: list[dict], todo: list[dict], W_img: int = 0) -> tuple[list[tuple[str, list[dict]]], list[dict]]:
    """v2.9.2 (4B.1 + 4B.3): weryfikuje zasade 'wszystko albo nic' dla lancuchow tytulowych i przygotowuje
    wspolne zapytanie tekstowe ('THE ART OF WAR') dla kazdego poprawnego lancucha."""
    chains = find_title_chains(blocks, W_img)
    if not chains:
        return [], todo
    todo_ids = {id(b) for b in todo}
    valid_chains: list[tuple[str, list[dict]]] = []
    for ch in chains:
        has_bad = any(b.get("status") in _BAD_CHAIN_STATUS for b in ch)
        if not has_bad:
            for b in ch:
                if (b.get("text") or "").strip().upper() == "A" and b.get("status") == "symbol":
                    b["status"] = "do tłumaczenia"
                    if id(b) not in todo_ids:
                        todo.append(b)
                        todo_ids.add(id(b))
            if not all(id(b) in todo_ids and b.get("status") == "do tłumaczenia" for b in ch):
                has_bad = True
        if has_bad:
            for b in ch:
                if b.get("status") == "do tłumaczenia":
                    b["status"] = "część nieprzetłumaczonego tytułu"
            continue
        full_src = _join_lines([b["text"] for b in ch])
        for b in ch:
            b["_title_chain_src"] = full_src
        valid_chains.append((full_src, ch))
    new_todo = [b for b in todo if b.get("status") == "do tłumaczenia"]
    return valid_chains, new_todo


def find_sentence_chains(blocks: list[dict], W_img: int = 0,
                         exclude_ids: set[int] | None = None,
                         g_low: dict | None = None) -> list[list[dict]]:
    """v2.9.3 (4C): wykrywa wieloliniowe zdania/podtytuly (ten sam rozmiar czcionki, wspolna os,
    pierwsza linia nie konczy sie kropka / konczy na 'of/for/the/and...'), bez ruszania pojedynczych etykiet."""
    excl = set(exclude_ids or ())
    gl = g_low or {}
    cands = [
        b for b in blocks
        if id(b) not in excl
        and not b.get("vertical") and not b.get("angled")
        and (b.get("text") or "").strip()
        and b.get("status") not in _SKIP_CHAIN_STATUS
    ]
    if len(cands) < 2:
        return []
    cands.sort(key=lambda b: (b["box"][1], b["box"][0]))

    def _med_lh(b: dict) -> float:
        hs = [l["box"][3] - l["box"][1] for l in b.get("lines", []) if l["box"][3] > l["box"][1]]
        return float(np.median(hs)) if hs else float(max(1, b["box"][3] - b["box"][1]))

    def _bg_ok(a: dict, b: dict) -> bool:
        if a.get("bg_gradient") and b.get("bg_gradient"):
            return True
        if bool(a.get("dark")) != bool(b.get("dark")):
            return False
        bga, bgb = a.get("bg"), b.get("bg")
        if not bga or not bgb:
            return True
        return max(abs(int(ca) - int(cb)) for ca, cb in zip(bga, bgb)) <= 65

    def _can_append(ch: list[dict], nb: dict) -> bool:
        pb = ch[-1]
        if nb["box"][1] < pb["box"][3] - 4:
            return False
        if not _bg_ok(pb, nb):
            return False
        nt = (nb.get("text") or "").strip()
        pt = (pb.get("text") or "").strip()
        joined_pair_low = _join_lines([pt, nt]).strip().lower() if len(ch) == 1 else ""
        two_line_gloss_caps = bool(
            len(ch) == 1
            and joined_pair_low
            and joined_pair_low in gl
            and _caps(pt)
            and _caps(nt)
        )
        if not two_line_gloss_caps and nt.lower() in gl and (pt.split()[-1].lower().rstrip(",;:-") if pt.split() else "") not in _SENT_TAILS:
            return False
        ha, hb = _med_lh(pb), _med_lh(nb)
        if max(ha, hb) > 1.42 * max(1.0, min(ha, hb)):
            return False
        all_hs = [_med_lh(x) for x in ch + [nb]]
        if max(all_hs) > 1.45 * max(1.0, min(all_hs)):
            return False
        h_ref = max(ha, hb)
        gap_y = nb["box"][1] - pb["box"][3]
        if gap_y > 1.15 * h_ref:
            return False
        ax0, _, ax1, _ = pb["box"]
        bx0, _, bx1, _ = nb["box"]
        if min(ax1, bx1) - max(ax0, bx0) <= 0:
            return False
        cxa, cxb = (ax0 + ax1) / 2.0, (bx0 + bx1) / 2.0
        same_center = abs(cxa - cxb) <= max(0.05 * max(1, W_img), 1.0 * h_ref)
        same_left = abs(ax0 - bx0) <= 1.5 * h_ref
        same_right = abs(ax1 - bx1) <= 1.2 * h_ref
        # v2.11.2 (7G.1): wcięcie wiszące punktu numerowanego (pierwszy wiersz z numerem np. '11 If...',
        #                 drugi wiersz wcięty o ~10..32 px w prawo pod początkiem tekstu)
        start_txt = (ch[0].get("text") or "").strip()
        is_num_start = bool(_RE_LIST_ITEM_START.match(start_txt) or ch[0].get("_has_pixel_num"))
        num_anchor_x0 = int(ch[0]["box"][0])
        hanging_indent = (
            is_num_start
            and (-0.5 * h_ref <= (bx0 - num_anchor_x0) <= max(38.0, 3.6 * h_ref))
            and (len(ch) == 1 or abs(bx0 - ch[1]["box"][0]) <= 1.5 * h_ref)
        )
        if not (same_center or same_left or same_right or hanging_indent):
            return False
        # v2.12.0 (7H.4): dwuwierszowe etykiety WERSALIKAMI obecne po złączeniu w glosariuszu
        #                 (np. 'FRONT' + 'VIEW' -> 'front view' = 'widok z przodu') tłumaczymy razem.
        # v2.11.1 (5K): 2-liniowa etykieta (ten sam rozmiar, wyrownanie, odstep <= 0.6 * wysokosci, 1. linia bez kropki,
        #               np. "Avogadro's" + "number") idzie wspolnym mechanizmem 4C bez laczenia osobnych etykiet schematu.
        two_line_label = two_line_gloss_caps
        if (not two_line_label and len(ch) == 1 and gap_y <= 0.6 * h_ref and pt and nt
                and not _RE_CJK.search(pt) and not _RE_RTL.search(pt)
                and not _RE_CJK.search(nt) and not _RE_RTL.search(nt)
                and not _caps(pt) and not _caps(nt)
                and not _RE_BULLET.match(pt) and not _RE_BULLET.match(nt)
                and pt[-1] not in ".!?:;" and pt[0].isalpha() and pt[0].isupper()):
            last_pw = re.sub(r"[^\w'-]+$", "", pt.split()[-1]).lower()
            if (nt[0].isalpha() and nt[0].islower()) or last_pw in _SENT_TAILS or last_pw.endswith("'s"):
                two_line_label = True
        if not two_line_label and not is_sentence_continuation(pt, nt, is_chain_start=(len(ch) == 1)):
            return False
        ux0 = min(x["box"][0] for x in ch + [nb])
        ux1 = max(x["box"][2] for x in ch + [nb])
        seq_ids = {id(x) for x in ch + [nb]}
        for m in blocks:
            if id(m) in seq_ids or m.get("vertical") or m.get("angled"):
                continue
            mt = (m.get("text") or "").strip()
            if not mt or m.get("status") in ("brak tekstu", "duplikat ramki"):
                continue
            mx0, my0, mx1, my1 = m["box"]
            if my0 >= pb["box"][3] - 2 and my1 <= nb["box"][1] + 2 and min(mx1, ux1) - max(mx0, ux0) > 0:
                return False
        return True

    used: set[int] = set()
    chains: list[list[dict]] = []
    for i, sb in enumerate(cands):
        if id(sb) in used:
            continue
        ch = [sb]
        for nb in cands[i + 1:]:
            if id(nb) in used:
                continue
            if _can_append(ch, nb):
                ch.append(nb)
        if len(ch) >= 2:
            chains.append(ch)
            for x in ch:
                used.add(id(x))
    return chains


def prepare_sentence_chains(blocks: list[dict], todo: list[dict], W_img: int = 0,
                            exclude_ids: set[int] | None = None,
                            g_low: dict | None = None) -> tuple[list[tuple[str, list[dict]]], list[dict]]:
    """v2.9.3 (4C): przygotowuje wspolne zapytanie dla zdan rozbitych na kilka blokow (wszystko albo nic)."""
    chains = find_sentence_chains(blocks, W_img=W_img, exclude_ids=exclude_ids, g_low=g_low)
    if not chains:
        return [], todo
    todo_ids = {id(b) for b in todo}
    valid: list[tuple[str, list[dict]]] = []
    for ch in chains:
        if any(b.get("status") in _BAD_CHAIN_STATUS for b in ch):
            for b in ch:
                if b.get("status") == "do tłumaczenia":
                    b["status"] = "część nieprzetłumaczonego tytułu"
            continue
        if not all(id(b) in todo_ids and b.get("status") == "do tłumaczenia" for b in ch):
            continue
        full_src = _join_lines([b["text"] for b in ch])
        is_gloss_caps = (
            len(ch) == 2
            and bool(g_low)
            and full_src.strip().lower() in g_low
            and all(_caps(b.get("text") or "") for b in ch)
        )
        gloss_gid = id(ch[0]) if is_gloss_caps else None
        for b in ch:
            b["_sent_chain_src"] = full_src
            if gloss_gid is not None:
                b["_two_line_gloss_id"] = gloss_gid
        valid.append((full_src, ch))
    return valid, [b for b in todo if b.get("status") == "do tłumaczenia"]


def split_glued_two_col_caps(
    blocks: list[dict],
    ink: np.ndarray | None,
    g_low: dict | None,
) -> list[dict]:
    """v2.12.0 (7H.4): rozdziela 1-liniowy dwuwyrazowy blok WERSALIKAMI (np. sklejone przez morfologię 'FRONT SIDE'),
    gdy bezpośrednio pod jego lewą i prawą połową leżą dwa osobne bloki dolnego wiersza (np. 'VIEW' i 'VIEW'),
    między obiema kolumnami w atramencie górnego bloku jest wyraźna biała przerwa >= 1.0*h, a oba złączone
    napisy pionowe ('front view', 'side view') należą do glosariusza `g_low`."""
    if not blocks or not g_low or ink is None or ink.size == 0:
        return blocks
    H_i, W_i = ink.shape[:2]
    out_blocks: list[dict] = []
    for tb in blocks:
        if tb.get("vertical") or tb.get("angled") or len(tb.get("lines") or []) != 1:
            out_blocks.append(tb)
            continue
        ttxt = (tb.get("text") or "").strip()
        words = ttxt.split()
        if len(words) != 2 or not _caps(ttxt):
            out_blocks.append(tb)
            continue
        tx0, ty0, tx1, ty1 = [int(v) for v in tb["box"]]
        th = max(4, ty1 - ty0)
        # Znajdź bloki bezpośrednio pod `tb` w obrębie jego szerokości
        below = []
        for bb in blocks:
            if bb is tb or bb.get("vertical") or bb.get("angled"):
                continue
            btxt = (bb.get("text") or "").strip()
            if not btxt or not _caps(btxt):
                continue
            bx0, by0, bx1, by1 = [int(v) for v in bb["box"]]
            dy = by0 - ty1
            if -2 <= dy <= int(1.3 * th) and min(tx1, bx1) - max(tx0, bx0) >= int(0.5 * max(4, bx1 - bx0)):
                below.append(bb)
        if len(below) != 2:
            out_blocks.append(tb)
            continue
        below.sort(key=lambda b: b["box"][0])
        bl, br = below[0], below[1]
        if abs(int(bl["box"][1]) - int(br["box"][1])) > max(4, th // 2):
            out_blocks.append(tb)
            continue
        if int(br["box"][0]) <= int(bl["box"][2]) + max(4, th // 2):
            out_blocks.append(tb)
            continue
        k_left = f"{words[0]} {(bl.get('text') or '').strip()}".lower()
        k_right = f"{words[1]} {(br.get('text') or '').strip()}".lower()
        if k_left not in g_low or k_right not in g_low:
            out_blocks.append(tb)
            continue
        # Znajdź białą przerwę w atramencie `tb` pomiędzy środkami `bl` i `br`
        c_l = max(tx0 + 2, (int(bl["box"][0]) + int(bl["box"][2])) // 2)
        c_r = min(tx1 - 2, (int(br["box"][0]) + int(br["box"][2])) // 2)
        if c_r <= c_l + 4:
            out_blocks.append(tb)
            continue
        band = ink[max(0, ty0):min(H_i, ty1), c_l:c_r]
        if band.size == 0:
            out_blocks.append(tb)
            continue
        empty_cols = ~band.any(axis=0)
        best_gap = (0, 0, 0)  # (len, g0, g1)
        gs = -1
        for ci, emp in enumerate(empty_cols):
            if emp and gs < 0:
                gs = ci
            elif not emp and gs >= 0:
                if ci - gs > best_gap[0]:
                    best_gap = (ci - gs, c_l + gs, c_l + ci)
                gs = -1
        if gs >= 0 and len(empty_cols) - gs > best_gap[0]:
            best_gap = (len(empty_cols) - gs, c_l + gs, c_l + len(empty_cols))
        if best_gap[0] < max(6, int(0.9 * th)):
            out_blocks.append(tb)
            continue
        _, gx0, gx1 = best_gap
        ln0 = tb["lines"][0]
        comps0 = ln0.get("comps") or []
        l_box = [tx0, ty0, gx0, ty1]
        r_box = [gx1, ty0, tx1, ty1]
        ln_l = dict(ln0, box=list(l_box), text=words[0],
                    comps=[c for c in comps0 if int(c.get("x1", gx0)) <= gx0 + 1] or [{"x0": tx0, "y0": ty0, "x1": gx0, "y1": ty1, "w": gx0 - tx0, "h": th, "n": 10}])
        ln_r = dict(ln0, box=list(r_box), text=words[1],
                    comps=[c for c in comps0 if int(c.get("x0", gx1)) >= gx1 - 1] or [{"x0": gx1, "y0": ty0, "x1": tx1, "y1": ty1, "w": tx1 - gx1, "h": th, "n": 10}])
        b_l = dict(tb, box=list(l_box), lines=[ln_l], text=words[0])
        b_r = dict(tb, box=list(r_box), lines=[ln_r], text=words[1])
        out_blocks.extend([b_l, b_r])
    return out_blocks


# ===========================================================================
# 7G — INSTRUKCJE NUMEROWANE: rozszerzenie uciętych wierszy, ochrona numerów,
#      grupowanie wszystkich wierszy punktu (wcięcie wiszące + wiersz od cyfry)
#      oraz zasada „wszystko albo nic” (`niepełna instrukcja — oryginał`)
# ===========================================================================
def extend_clipped_text_lines(
    blocks: list[dict],
    img: Image.Image,
    ink: np.ndarray,
    ai: AI | None = None,
    log=None,
) -> int:
    """v2.11.2 (7G.4): gdy wiersz tekstu w pikselach sięga w bok dalej niż wyznaczona ramka/box linii
    (np. ucięta końcówka 'the sam[e]' na strona_103), rozszerza box linii do końca atramentu wiersza
    (zatrzymując się przed pionowymi liniami tabeli i sąsiednimi napisami) i ponownie odczytuje wycinek."""
    if not blocks or ink is None or ink.size == 0:
        return 0
    W, H = img.size
    gray = np.asarray(img.convert("L"), dtype=np.float32)
    all_hlines = [
        l for b in blocks if not b.get("vertical") and not b.get("angled")
        for l in b.get("lines", [])
    ]
    if not all_hlines:
        return 0

    expanded: list[tuple[dict, dict]] = []
    for b in blocks:
        if b.get("vertical") or b.get("angled"):
            continue
        for l in b.get("lines", []):
            txt = (l.get("text") or "").strip()
            if not txt or l.get("dark") or l.get("rotated"):
                continue
            # v2.12.0 (7G.4): rozszerzaj wyłącznie wielowyrazowe wiersze łacińskie z małymi literami (proza / instrukcje)
            #                 z faktycznie przeciętą literą na krawędzi boxa — pomijaj CJK/RTL oraz etykiety WERSALIKAMI
            #                 na schematach z liniami odnośników (np. '— TWISTING STICK', 'COOKING —', 'HANDHOLDS').
            if _RE_CJK.search(txt) or _RE_RTL.search(txt) or _caps(txt):
                continue
            lx0, ly0, lx1, ly1 = [int(v) for v in l["box"]]
            lw, lh = lx1 - lx0, ly1 - ly0
            if lw < 3 * max(4, lh) or lh < 5:
                continue
            # Tło pierścienia (rozszerzamy tylko ciemny druk na jasnym tle >= 165)
            rx0, ry0 = max(0, lx0 - 4), max(0, ly0 - 3)
            rx1, ry1 = min(W, lx1 + 4), min(H, ly1 + 3)
            ring_mask = np.ones((ry1 - ry0, rx1 - rx0), dtype=bool)
            ring_mask[ly0 - ry0:ly1 - ry0, lx0 - rx0:lx1 - rx0] = False
            ring_px = gray[ry0:ry1, rx0:rx1][ring_mask]
            if ring_px.size == 0:
                continue
            bg_med = float(np.median(ring_px))
            if bg_med < 165.0:
                continue

            y_band0, y_band1 = max(0, ly0), min(H, ly1)
            if y_band1 <= y_band0:
                continue
            y_tall0, y_tall1 = max(0, ly0 - lh), min(H, ly1 + lh)

            def _is_vert_obstacle(col_x: int) -> bool:
                cx0, cx1 = max(0, col_x - 1), min(W, col_x + 2)
                col_1d = (ink[y_tall0:y_tall1, cx0:cx1] | ((bg_med - gray[y_tall0:y_tall1, cx0:cx1]) >= 34.0)).any(axis=1)
                ys = np.where(col_1d)[0]
                if ys.size == 0:
                    return False
                # v2.11.2 (7G.4): mierz CIĄGŁE pasmo pionowe (z mostkowaniem <= 1 px), które przecina pas wiersza,
                #                 aby pozioma linia tabeli nad wierszem + tekst pod wierszem nie udawały ramki pionowej.
                runs_y: list[tuple[int, int]] = []
                rs = int(ys[0])
                rp = rs
                for yv in ys[1:]:
                    yi = int(yv)
                    if yi - rp > 2:
                        runs_y.append((y_tall0 + rs, y_tall0 + rp + 1))
                        rs = yi
                    rp = yi
                runs_y.append((y_tall0 + rs, y_tall0 + rp + 1))
                for ry_a, ry_b in runs_y:
                    if ry_b <= ly0 - 1 or ry_a >= ly1 + 1:
                        continue
                    span = ry_b - ry_a
                    if span > int(1.65 * lh) and (ry_a < ly0 - 2 or ry_b > ly1 + 2):
                        return True
                return False

            def _hits_other_line(col_x: int) -> bool:
                for ol in all_hlines:
                    if ol is l:
                        continue
                    ox0, oy0, ox1, oy1 = ol["box"]
                    if min(ly1, oy1) - max(ly0, oy0) >= 0.4 * min(lh, max(1, oy1 - oy0)):
                        if ox0 - 2 <= col_x <= ox1 + 1:
                            return True
                return False

            # Skan w prawo od lx1 — TYLKO gdy atrament faktycznie dochodzi do samej prawej krawędzi [lx1-2..lx1]
            # i od razu za nią [lx1..lx1+2] leży ciąg dalszy uciętego wyrazu (przerwa <= 2 px wewnątrz słowa).
            new_x1 = lx1
            right_inside = (ink[y_band0:y_band1, max(0, lx1 - 2):lx1] | ((bg_med - gray[y_band0:y_band1, max(0, lx1 - 2):lx1]) >= 32.0)).any()
            right_outside = (ink[y_band0:y_band1, lx1:min(W, lx1 + 2)] | ((bg_med - gray[y_band0:y_band1, lx1:min(W, lx1 + 2)]) >= 32.0)).any()
            if right_inside and right_outside:
                max_reach_r = min(W - 2, lx1 + max(18, int(2.2 * lh)))
                max_gap_r = 2
                gap = 0
                for cx in range(lx1, max_reach_r):
                    if _is_vert_obstacle(cx) or _hits_other_line(cx):
                        break
                    col_ink = ink[y_band0:y_band1, cx] | ((bg_med - gray[y_band0:y_band1, cx]) >= 32.0)
                    if col_ink.any():
                        new_x1 = cx + 1
                        gap = 0
                    else:
                        gap += 1
                        if gap > max_gap_r:
                            break

            # Skan w lewo od lx0 — TYLKO gdy litera jest faktycznie przecięta na lewej krawędzi [lx0-2..lx0+2]
            new_x0 = lx0
            left_inside = (ink[y_band0:y_band1, lx0:min(W, lx0 + 2)] | ((bg_med - gray[y_band0:y_band1, lx0:min(W, lx0 + 2)]) >= 32.0)).any()
            left_outside = (ink[y_band0:y_band1, max(0, lx0 - 2):lx0] | ((bg_med - gray[y_band0:y_band1, max(0, lx0 - 2):lx0]) >= 32.0)).any()
            if left_inside and left_outside:
                max_reach_l = max(1, lx0 - max(12, int(1.5 * lh)))
                max_gap_l = 2
                gap = 0
                for cx in range(lx0 - 1, max_reach_l - 1, -1):
                    if _is_vert_obstacle(cx) or _hits_other_line(cx):
                        break
                    col_ink = ink[y_band0:y_band1, cx] | ((bg_med - gray[y_band0:y_band1, cx]) >= 32.0)
                    if col_ink.any():
                        new_x0 = cx
                        gap = 0
                    else:
                        gap += 1
                        if gap > max_gap_l:
                            break

            if (new_x1 - lx1) >= 2 or (lx0 - new_x0) >= 2:
                if new_x1 > lx1:
                    n_px = max(1, int(ink[y_band0:y_band1, lx1:new_x1].sum()))
                    l.setdefault("comps", []).append({
                        "x0": lx1, "y0": ly0, "x1": new_x1, "y1": ly1,
                        "w": new_x1 - lx1, "h": lh, "n": n_px,
                    })
                if new_x0 < lx0:
                    n_px = max(1, int(ink[y_band0:y_band1, new_x0:lx0].sum()))
                    l.setdefault("comps", []).append({
                        "x0": new_x0, "y0": ly0, "x1": lx0, "y1": ly1,
                        "w": lx0 - new_x0, "h": lh, "n": n_px,
                    })
                l["box"] = [new_x0, ly0, new_x1, ly1]
                expanded.append((b, l))

    if not expanded:
        return 0

    for b, _ in expanded:
        b["box"] = [
            min(ln["box"][0] for ln in b["lines"]),
            min(ln["box"][1] for ln in b["lines"]),
            max(ln["box"][2] for ln in b["lines"]),
            max(ln["box"][3] for ln in b["lines"]),
        ]

    if ai is not None:
        reread_crops = []
        for _, l in expanded:
            ex0, ey0, ex1, ey1 = l["box"]
            eh = max(4, int(l.get("h") or (ey1 - ey0)))
            p = max(3, int(0.3 * eh))
            reread_crops.append(img.crop((max(0, ex0 - p), max(0, ey0 - p), min(W, ex1 + p), min(H, ey1 + p))))
        new_txts = ai.read_snippets(reread_crops)
        for (_, l), raw_nt in zip(expanded, new_txts):
            nt = normalize_ocr(raw_nt)
            old_txt = (l.get("text") or "").strip()
            if not nt or _arabic_noise(nt):
                continue
            # [7G.4] Reject script switches (Latin -> Arabic/CJK hallucinations) and severe truncations (e.g. -> '4' / '2')
            if _RE_RTL.search(nt) or _RE_CJK.search(nt):
                continue
            old_ns = old_txt.replace(" ", "")
            nt_ns = nt.replace(" ", "")
            if len(old_ns) >= 4 and len(nt_ns) < max(3, int(len(old_ns) * 0.85)):
                continue
            if len(old_ns) >= 5 and old_txt.lower() not in nt.lower():
                if difflib.SequenceMatcher(None, old_txt.lower(), nt.lower()).ratio() < 0.35:
                    continue
            if callable(log) and nt != old_txt:
                log(f"      [7G.4] rozszerzono ucięty wiersz {l['box']}: {old_txt!r} -> {nt!r}")
            l["text"] = nt
    return len(expanded)


def preserve_unread_pixel_numbers(
    hblocks: list[dict],
    other_blocks: list[dict],
    ink: np.ndarray,
    W: int,
    H: int,
) -> list[list[int]]:
    """v2.11.2 (7G.3): wykrywa numery punktów listy obecne w pikselach po lewej stronie pierwszego wiersza,
    ale nieobecne w odczycie OCR (np. '1' w 'Test only...' na strona_103 albo '1' odczytane jako '†' na strona_121,
    oraz osobne 1-glifowe cyfry '2','3','7','8','9' na marginesie). Przycina `box` tekstu poza numer i zwraca
    listę prostokątów chronionych `[x0, y0, x1, y1]`, których nie wolno zamalować ramką."""
    if not hblocks or ink is None or ink.size == 0:
        return []
    protected: list[list[int]] = []
    all_existing = list(hblocks) + list(other_blocks or [])

    # Zbierz znane pozycje X początków bloków (do potwierdzenia kolumny listy numerowanej)
    num_starts_x0 = [
        int(b["box"][0]) for b in hblocks
        if _RE_LIST_ITEM_START.match((b.get("text") or _join_lines([l.get("text", "") for l in b.get("lines", [])])).strip())
    ]
    all_x0s = [int(b["box"][0]) for b in hblocks if b.get("lines")]

    # Krok A: numer wciągnięty do wnętrza l0["box"], ale pominięty przez OCR (lub odczytany jako '†'/'|')
    for hb in hblocks:
        if not hb.get("lines") or hb.get("dark"):
            continue
        l0 = hb["lines"][0]
        t0 = (l0.get("text") or "").strip()
        if not t0 or re.match(r"^\s*\d{1,2}(?:[.)]|\s)", t0):
            continue
        lx0, ly0, lx1, ly1 = [int(v) for v in l0["box"]]
        lw, lh = lx1 - lx0, max(4, ly1 - ly0)
        if lw < 4 * lh:
            continue
        band = ink[max(0, ly0):min(H, ly1), max(0, lx0):min(W, lx1)]
        if band.size == 0:
            continue
        cols = band.any(axis=0)
        runs: list[tuple[int, int]] = []
        in_r = False
        r0 = 0
        for ci, val in enumerate(cols):
            if val and not in_r:
                r0 = ci
                in_r = True
            elif not val and in_r:
                runs.append((lx0 + r0, lx0 + ci))
                in_r = False
        if in_r:
            runs.append((lx0 + r0, lx0 + len(cols)))
        if len(runs) < 2:
            continue

        # Sprawdź 1 lub 2 wąskie składowe cyfrowe na samym początku przed wyraźną przerwą >= max(7, 0.75*lh)
        cand_split = None
        for k_take in (1, 2):
            if len(runs) <= k_take:
                continue
            nx0, nx1 = runs[0][0], runs[k_take - 1][1]
            tx0 = runs[k_take][0]
            num_w = nx1 - nx0
            gap_w = tx0 - nx1
            if 1 <= num_w <= int(2.2 * lh) and gap_w >= max(7, int(0.75 * lh)) and (lx1 - tx0) >= 3 * lh:
                sub_num = ink[max(0, ly0):min(H, ly1), max(0, nx0):min(W, nx1)]
                ys_n = np.where(sub_num.any(axis=1))[0]
                if ys_n.size > 0 and (int(ys_n.max()) - int(ys_n.min()) + 1) >= int(0.50 * lh):
                    cand_split = (nx0, nx1, tx0)
                    break
        if cand_split is None:
            continue
        nx0, nx1, tx0 = cand_split
        misread_sym = bool(re.match(r"^[†‡|¦]\s+[A-ZĄĆĘŁŃÓŚŹŻ]", t0))
        aligned_with_list = (
            any(abs(nx0 - ox) <= 10 for ox in num_starts_x0)
            or sum(1 for ox in all_x0s if abs(tx0 - ox) <= 6) >= 1
        )
        if not (misread_sym or aligned_with_list):
            continue

        if misread_sym:
            l0["text"] = re.sub(r"^[†‡|¦]\s+", "", t0).strip()
        l0["box"] = [tx0, ly0, lx1, ly1]
        if l0.get("comps"):
            kept_c = [c for c in l0["comps"] if int(c.get("x1", tx0)) > nx1 + 1]
            if kept_c:
                l0["comps"] = kept_c
        hb["box"] = [
            min(ln["box"][0] for ln in hb["lines"]),
            min(ln["box"][1] for ln in hb["lines"]),
            max(ln["box"][2] for ln in hb["lines"]),
            max(ln["box"][3] for ln in hb["lines"]),
        ]
        pbox = [nx0, ly0, nx1, ly1]
        protected.append(pbox)
        hb["_has_pixel_num"] = True
        hb["_pixel_num_box"] = pbox

    # Krok B: osobny 1–2-cyfrowy numer na lewym marginesie poza l0["box"] (np. '2', '3', '7', '8', '9' na strona_103)
    margin_cands: list[tuple[dict, list[int]]] = []
    for hb in hblocks:
        if hb.get("_has_pixel_num") or not hb.get("lines") or hb.get("dark"):
            continue
        l0 = hb["lines"][0]
        t0 = (l0.get("text") or "").strip()
        if not t0 or re.match(r"^\s*\d{1,2}(?:[.)]|\s)", t0):
            continue
        lx0, ly0, lx1, ly1 = [int(v) for v in l0["box"]]
        lh = max(4, ly1 - ly0)
        sx0 = max(1, lx0 - max(28, int(3.6 * lh)))
        sx1 = max(sx0, lx0 - 3)
        sy0, sy1 = max(0, ly0 - 2), min(H, ly1 + 2)
        if sx1 <= sx0 or sy1 <= sy0:
            continue
        sub = ink[sy0:sy1, sx0:sx1]
        if not sub.any():
            continue
        cols = np.where(sub.any(axis=0))[0]
        # weź skrajny prawy klaster przed tekstem (najbliższy lx0, nie ramkę tabeli daleko z lewej)
        runs_m: list[tuple[int, int]] = []
        r0 = int(cols[0])
        prev_c = r0
        for ci in cols[1:]:
            ci_i = int(ci)
            if ci_i - prev_c > max(3, int(0.45 * lh)):
                runs_m.append((sx0 + r0, sx0 + prev_c + 1))
                r0 = ci_i
            prev_c = ci_i
        runs_m.append((sx0 + r0, sx0 + prev_c + 1))
        nx0, nx1 = runs_m[-1]
        nw = nx1 - nx0
        gap_x = lx0 - nx1
        if not (2 <= nw <= int(2.3 * lh) and 4 <= gap_x <= max(24, int(2.8 * lh))):
            continue
        # Wyklucz pionową linię tabeli (sprawdź ciągłe pasmo w wyższym oknie [ly0-lh .. ly1+lh], nie poziomą linię nad wierszem)
        ty0, ty1 = max(0, ly0 - lh), min(H, ly1 + lh)
        tall_ys = np.where(ink[ty0:ty1, nx0:nx1].any(axis=1))[0]
        if tall_ys.size == 0:
            continue
        runs_ty: list[tuple[int, int]] = []
        trs = int(tall_ys[0])
        trp = trs
        for yv in tall_ys[1:]:
            yi = int(yv)
            if yi - trp > 2:
                runs_ty.append((ty0 + trs, ty0 + trp + 1))
                trs = yi
            trp = yi
        runs_ty.append((ty0 + trs, ty0 + trp + 1))
        ov_runs = [(ra, rb) for ra, rb in runs_ty if rb > ly0 - 1 and ra < ly1 + 1]
        if not ov_runs:
            continue
        ny0 = min(ra for ra, _ in ov_runs)
        ny1 = max(rb for _, rb in ov_runs)
        tspan = ny1 - ny0
        if not (int(0.50 * lh) <= tspan <= int(1.40 * lh)):
            continue
        pbox = [nx0, ny0, nx1, ny1]
        if any(_inter(pbox, ob["box"]) > 0 for ob in all_existing if ob is not hb and ob.get("box")):
            continue
        margin_cands.append((hb, pbox))

    for hb, pbox in margin_cands:
        nx0 = pbox[0]
        same_num_col = (
            any(abs(nx0 - ox) <= 12 for ox in num_starts_x0)
            or sum(1 for _, pb2 in margin_cands if abs(pb2[0] - nx0) <= 8) >= 2
        )
        if same_num_col:
            protected.append(pbox)
            hb["_has_pixel_num"] = True
            hb["_pixel_num_box"] = pbox

    return protected


def find_list_item_chains(
    blocks: list[dict],
    ink: np.ndarray | None = None,
    W_img: int = 0,
    exclude_ids: set[int] | None = None,
) -> list[list[dict]]:
    """v2.11.2 (7G.1): grupuje każdy numerowany punkt instrukcji = wiersz z numerem + wszystkie kolejne
    wiersze w tej samej kolumnie aż do następnego numeru (obsługuje wcięcie wiszące ~10..35 px, wiersze
    zaczynające się cyfrą z małym słowem '15 minutes, swallow...' oraz wielozdaniowe punkty listy)."""
    excl = set(exclude_ids or ())
    horiz = [
        b for b in blocks
        if id(b) not in excl
        and not b.get("vertical") and not b.get("angled")
        and b.get("status") != "duplikat ramki"
        and b.get("lines")
    ]
    if not horiz:
        return []
    horiz.sort(key=lambda b: (b["box"][1], b["box"][0]))

    def _med_lh(b: dict) -> float:
        hs = [l["box"][3] - l["box"][1] for l in b.get("lines", []) if l["box"][3] > l["box"][1]]
        return float(np.median(hs)) if hs else float(max(1, b["box"][3] - b["box"][1]))

    def _num_anchor_x0(b: dict) -> int:
        if b.get("_pixel_num_box"):
            return int(b["_pixel_num_box"][0])
        return int(b["box"][0])

    def _is_item_head(b: dict, ref_num_x0: int | None = None, h_ref: float = 12.0) -> bool:
        if b.get("_has_pixel_num"):
            return True
        t = (b.get("text") or "").strip()
        if not t:
            return False
        if _RE_LIST_ITEM_START.match(t):
            # Wiersz zaczynający się od liczby z WIELKĄ literą ('12 Wait 8 hours...') to nowy punkt
            return True
        # Wiersz '15 minutes...' (mała litera po liczbie) NIE jest nowym punktem, gdy ma wcięcie wiszące
        if re.match(r"^\s*\d{1,2}[.)]\s+\S", t):
            if ref_num_x0 is not None and (int(b["box"][0]) - ref_num_x0) >= max(8.0, 0.75 * h_ref):
                return False
            return True
        return False

    used: set[int] = set()
    items: list[list[dict]] = []
    for idx, sb in enumerate(horiz):
        if id(sb) in used or not _is_item_head(sb):
            continue
        st = (sb.get("text") or "").strip()
        if not st or _caps(st) or st.lower().startswith(("figure ", "fig.", "table ", "rys.")):
            continue
        ch = [sb]
        num_x0 = _num_anchor_x0(sb)
        h0 = _med_lh(sb)

        for nb in horiz[idx + 1:]:
            if id(nb) in used:
                continue
            pb = ch[-1]
            if nb["box"][1] < pb["box"][3] - 3:
                continue
            # Ta sama kolumna w poziomie (wyklucza drugą kolumnę obok, np. punkt 2 obok punktu 1 na strona_045)
            ux0 = min(num_x0, min(x["box"][0] for x in ch))
            ux1 = max(x["box"][2] for x in ch)
            nx0, ny0, nx1, ny1 = nb["box"]
            if min(ux1, nx1) - max(ux0, nx0) <= 0:
                continue

            hn = _med_lh(nb)
            h_ref = max(h0, hn)
            gap_y = ny0 - pb["box"][3]
            if gap_y > 1.30 * h_ref:
                break
            if ink is not None and gap_y >= 0:
                ox0_r, ox1_r = max(ux0, nx0), min(ux1, nx1)
                if ox1_r > ox0_r and _has_horizontal_rule(ink, pb["box"][3], ny0 + 2, ox0_r, ox1_r):
                    break
            if _is_item_head(nb, ref_num_x0=num_x0, h_ref=h_ref):
                break
            nt = (nb.get("text") or "").strip()
            if nt:
                if _RE_NONNUM_BULLET.match(nt) or nt.startswith("*") or _caps(nt):
                    break
                if nt.lower().startswith(("figure ", "fig.", "table ", "rys.", "caution", "warning", "note:")):
                    break
            if max(h0, hn) > 1.45 * max(1.0, min(h0, hn)):
                break
            if bool(pb.get("dark")) != bool(nb.get("dark")):
                break

            # Sprawdź wcięcie wiszące / wyrównanie do lewej krawędzi punktu
            dx_from_num = nx0 - num_x0
            if not (-0.5 * h_ref <= dx_from_num <= max(38.0, 3.6 * h_ref)):
                continue
            if len(ch) >= 2 and abs(nx0 - ch[1]["box"][0]) > 1.5 * h_ref and abs(nx0 - num_x0) > 1.2 * h_ref:
                continue

            # Sprawdź, czy między pb a nb w tej kolumnie nie ma innego bloku przerywającego
            ch.append(nb)

        for x in ch:
            used.add(id(x))
        items.append(ch)
    return items


def prepare_list_item_chains(
    blocks: list[dict],
    todo: list[dict],
    ink: np.ndarray | None = None,
    W_img: int = 0,
    exclude_ids: set[int] | None = None,
) -> tuple[list[tuple[str, list[dict]]], list[dict], dict[int, list[dict]]]:
    """v2.11.2 (7G.1 + 7G.2): przygotowuje numerowane punkty instrukcji w trybie 'wszystko albo nic'.
    Jeśli którakolwiek część wieloblokowego punktu nie kwalifikuje się do tłumaczenia, CAŁY punkt zostaje
    w oryginale ze statusem `niepełna instrukcja — oryginał`."""
    items = find_list_item_chains(blocks, ink=ink, W_img=W_img, exclude_ids=exclude_ids)
    if not items:
        return [], todo, {}
    todo_ids = {id(b) for b in todo}
    valid_multi: list[tuple[str, list[dict]]] = []
    item_groups: dict[int, list[dict]] = {}

    for item_idx, ch in enumerate(items, 1):
        col_x1 = max(int(b["box"][2]) for b in ch)
        all_ok = all(id(b) in todo_ids and b.get("status") == "do tłumaczenia" for b in ch)
        if not all_ok:
            if len(ch) >= 2:
                for b in ch:
                    b["status"] = INCOMPLETE_INSTR_STATUS
                    b.pop("_sent_chain_src", None)
            continue
        for b in ch:
            b["_list_item_id"] = item_idx
            b["_list_col_x1"] = col_x1
        item_groups[item_idx] = ch
        if len(ch) >= 2:
            full_src = _join_lines([b["text"] for b in ch])
            for b in ch:
                b["_sent_chain_src"] = full_src
            valid_multi.append((full_src, ch))

    new_todo = [b for b in todo if b.get("status") == "do tłumaczenia"]
    return valid_multi, new_todo, item_groups


def _detect_full_pass(work_img: Image.Image, detector_cfg: str,
                      det_scale: float = 1.0, use_cd: bool = False,
                      bg_rgb_cd: list | tuple | None = None) -> dict:
    """v2.11.1 (5H): pełny przebieg detekcji (poziomy + ciemny + opcjonalny color_distance + DBNet + pion + skos)
    na zadanym obrazie `work_img` (oryginał dla Pass 1 lub ulepszona kopia dla Pass 2)."""
    from PIL import ImageOps
    Wd, Hd = work_img.size
    arr_w = np.asarray(work_img)
    k_norm = 15 if det_scale <= 1.05 else min(25, max(15, int(round(15 * det_scale)) | 1))
    lines, ink_w = detect_lines(work_img, k=k_norm)
    inv_w = ImageOps.invert(work_img)
    k_dark = min(65, max(19, int(min(Wd, Hd) * 0.055))) | 1
    lines_d, ink_d = detect_lines(inv_w, k=k_dark)
    lines_d_filtered = []
    arr_gray_w = np.asarray(work_img.convert("L"))
    for l in lines_d:
        x0, y0, x1, y1 = l["box"]
        if not _dark_bg_ok(arr_gray_w, x0, y0, x1, y1):
            continue
        l["dark"] = True
        lines_d_filtered.append(l)
    if lines_d_filtered:
        clean_norm = []
        for ln in lines:
            nx0, ny0, nx1, ny1 = ln["box"]
            narea = max(1, (nx1 - nx0) * (ny1 - ny0))
            if _dark_bg_ok(arr_gray_w, nx0, ny0, nx1, ny1) and any(_inter(ln["box"], ld["box"]) >= 0.25 * narea for ld in lines_d_filtered):
                continue
            clean_norm.append(ln)
        lines = clean_norm
    keep_d = []
    for l in lines_d_filtered:
        x0, y0, x1, y1 = l["box"]
        area = max(1, (x1 - x0) * (y1 - y0))
        if any(_inter(l["box"], ln["box"]) >= 0.6 * area for ln in lines):
            continue
        ink_w[y0:y1, x0:x1] |= ink_d[y0:y1, x0:x1]
        keep_d.append(l)
    lines += keep_d
    cd_inv = None
    ink_cd = None
    if use_cd:
        cd_gray = color_distance(work_img, bg_rgb=bg_rgb_cd)
        cd_inv = ImageOps.invert(cd_gray).convert("RGB")
        lines_cd, ink_cd = detect_lines(cd_inv, k=k_dark)
        keep_cd = []
        for l in lines_cd:
            x0, y0, x1, y1 = l["box"]
            area = max(1, (x1 - x0) * (y1 - y0))
            if any(_inter(l["box"], ln["box"]) >= 0.6 * area for ln in lines):
                continue
            l["color_dist"] = True
            ink_w[y0:y1, x0:x1] |= ink_cd[y0:y1, x0:x1]
            keep_cd.append(l)
        lines += keep_cd
    if keep_d:
        lines = _merge_tracked_lines(lines, ink_w, ink_d)
    blocks = [b for b in group_blocks(lines, ink_w) if not b["single_glyph"]]

    detector = detector_cfg
    dbpolys = detect_dbnet_polys(work_img) if detector == "hybrid" else []
    if detector == "hybrid" and not dbpolys:
        detector = "pixel"
    shallow_db = []
    if detector == "hybrid":
        n_ext = _hybrid_extend_lines(lines, dbpolys, ink_w, ink_w, Wd, Hd)
        if n_ext:
            lines = _merge_overlapping(lines)
            blocks = [b for b in group_blocks(lines, ink_w) if not b["single_glyph"]]
        shallow_db = _shallow_angled_db_pairs(dbpolys, blocks)
        blocks = _hybrid_add_blocks(blocks, dbpolys, ink_w, arr_w, Wd, Hd)
        blocks = _dedup_blocks(blocks)
        blocks = _hybrid_filter_empty(blocks, dbpolys, arr_w, ink_w, Wd, Hd)
        blocks = _hybrid_drop_angled_slices(blocks, dbpolys)
    vblocks = detect_vertical(work_img, blocks)
    shallow_taken = [{"box": sq["box"], "lines": [{"box": sq["box"], "n_seeds": 5}]} for sq in shallow_db]
    ablocks = detect_angled(work_img, blocks + vblocks + shallow_taken)
    if detector == "hybrid":
        for ab in _hybrid_angled(dbpolys, blocks, vblocks, work_img, Wd, Hd, shallow_db=shallow_db):
            if len(ablocks) >= 12:
                break
            ax0, ay0, ax1, ay1 = ab["box"]
            aarea = max(1, (ax1 - ax0) * (ay1 - ay0))
            acx, acy = (ax0 + ax1) / 2.0, (ay0 + ay1) / 2.0
            clash = False
            for t in ablocks:
                if _angle_diff_180(ab["angle"], t["angle"]) <= 15.0 and ab.get("poly") and t.get("poly"):
                    sh_f = 0.28 if (ab.get("dbnet") and t.get("dbnet")) else 0.12
                    if _polys_overlap(ab["poly"], t["poly"], shrink=sh_f):
                        clash = True
                        break
                    continue
                tx0, ty0, tx1, ty1 = t["box"]
                tarea = max(1, (tx1 - tx0) * (ty1 - ty0))
                if _inter(ab["box"], t["box"]) > 0.15 * min(aarea, tarea):
                    clash = True
                    break
                tcx, tcy = (tx0 + tx1) / 2.0, (ty0 + ty1) / 2.0
                if math.hypot(acx - tcx, acy - tcy) < 0.6 * max(ax1 - ax0, ay1 - ay0):
                    clash = True
                    break
            if clash:
                continue
            ablocks.append(ab)
    if (arr_gray_w < 115).mean() >= 0.03:
        for ab in detect_angled(inv_w, blocks + vblocks + shallow_taken):
            if not _dark_bg_ok(arr_gray_w, *ab["box"]):
                continue
            ab["inv"], ab["dark"] = True, True
            ax0, ay0, ax1, ay1 = ab["box"]
            aarea = max(1, (ax1 - ax0) * (ay1 - ay0))
            dup = False
            for t in ablocks:
                if _angle_diff_180(ab["angle"], t["angle"]) <= 15.0 and ab.get("poly") and t.get("poly"):
                    if _polys_overlap(ab["poly"], t["poly"]):
                        dup = True
                        break
                    continue
                tx0, ty0, tx1, ty1 = t["box"]
                tarea = max(1, (tx1 - tx0) * (ty1 - ty0))
                if _inter(ab["box"], t["box"]) > 0.3 * min(aarea, tarea):
                    dup = True
                    break
            if not dup:
                ablocks.append(ab)
    if use_cd and cd_inv is not None:
        for ab in detect_angled(cd_inv, blocks + vblocks + shallow_taken):
            ab["color_dist"] = True
            ax0, ay0, ax1, ay1 = ab["box"]
            aarea = max(1, (ax1 - ax0) * (ay1 - ay0))
            dup = False
            for t in ablocks:
                if _angle_diff_180(ab["angle"], t["angle"]) <= 15.0 and ab.get("poly") and t.get("poly"):
                    if _polys_overlap(ab["poly"], t["poly"]):
                        dup = True
                        break
                    continue
                tx0, ty0, tx1, ty1 = t["box"]
                tarea = max(1, (tx1 - tx0) * (ty1 - ty0))
                if _inter(ab["box"], t["box"]) > 0.3 * min(aarea, tarea):
                    dup = True
                    break
            if not dup:
                ablocks.append(ab)
    for b in vblocks + ablocks:
        if b.get("dark"):
            x0, y0, x1, y1 = b["box"]
            ink_w[y0:y1, x0:x1] |= ink_d[y0:y1, x0:x1]
        elif b.get("color_dist") and ink_cd is not None:
            x0, y0, x1, y1 = b["box"]
            ink_w[y0:y1, x0:x1] |= ink_cd[y0:y1, x0:x1]
    return {
        "lines": lines,
        "blocks": blocks,
        "vblocks": vblocks,
        "ablocks": ablocks,
        "dbpolys": dbpolys,
        "ink": ink_w,
        "inv": inv_w,
        "ink_d": ink_d,
        "arr": arr_w,
    }


def _count_uncovered_dbnet(base_det: dict | None) -> int:
    """v2.11.2 (7E): liczba pewnych wielokątów DBNet z 1. przebiegu, które nie mają odpowiadającego bloku."""
    if not base_det:
        return 0
    dbpolys = base_det.get("dbpolys") or []
    if not dbpolys:
        return 0
    all_b = (base_det.get("blocks") or []) + (base_det.get("vblocks") or []) + (base_det.get("ablocks") or [])
    uncov = 0
    for q in dbpolys:
        box = q.get("box")
        if not box or len(box) < 4:
            continue
        qw, qh = int(box[2]) - int(box[0]), int(box[3]) - int(box[1])
        if qw < 14 or qh < 6:
            continue
        qarea = max(1, qw * qh)
        covered = any(
            _inter(box, b["box"]) >= 0.25 * min(
                qarea, max(1, (int(b["box"][2]) - int(b["box"][0])) * (int(b["box"][3]) - int(b["box"][1])))
            )
            for b in all_b if b.get("box")
        )
        if not covered:
            uncov += 1
    return uncov


def _should_run_auto_pass2(base_det: dict | None, audit_info: dict | None,
                           img: Image.Image | None = None) -> bool:
    """v2.11.2 (7E pkt 3): bramkowanie drugiego przebiegu w trybie `auto`.

    Drugi przebieg uruchamia się TYLKO wtedy, gdy jest po co:
      - pewne ramki DBNet bez odpowiadającego bloku z 1. przebiegu, LUB
      - drobne litery (< 10 px), LUB
      - słaby pomiar jakości / trudne kolorowe lub ciemne tło.
    Czysty schemat (oraz ostry, kontrastowy tekst na białym tle bez luk DBNet) -> bez drugiego przebiegu.
    """
    rec = list((audit_info or {}).get("receptura") or [])
    if not rec:
        return False
    m = (audit_info or {}).get("pomiary") or {}
    typ = str((audit_info or {}).get("typ") or "schemat").strip().lower()
    lh = float(m.get("letter_h_med", 0.0))
    contrast = float(m.get("contrast", 50.0))
    sharpness = float(m.get("sharpness", 200.0))
    sat = float(m.get("saturation", 0.0))
    bg = m.get("bg_rgb") or [255, 255, 255]
    bg_luma = 0.299 * float(bg[0]) + 0.587 * float(bg[1]) + 0.114 * float(bg[2])
    bg_sat = float(m.get("bg_saturation", 0.0))
    short_side = int(m.get("short_side", 1000))

    uncov_db = _count_uncovered_dbnet(base_det)
    is_soft_small = 0 < short_side < 610 and sharpness < 600.0 and (0.0 < lh < 14.0)

    # Czysty schemat bez niepokrytych ramek DBNet = bez drugiego przebiegu
    if (
        typ == "schemat"
        and uncov_db == 0
        and bg_luma >= 220.0
        and bg_sat < 0.12
        and sat < 0.20
        and contrast >= 35.0
        and sharpness >= 80.0
        and (lh >= 10.0 or lh <= 0.0)
        and not is_soft_small
    ):
        return False

    # Ostry, kontrastowy tekst na czystym białym tle bez luk DBNet nie zyskuje na 2. przebiegu
    if (
        typ == "tekst"
        and uncov_db == 0
        and bg_luma >= 225.0
        and contrast >= 50.0
        and sharpness >= 500.0
        and lh >= 8.5
    ):
        return False

    if uncov_db > 0:
        return True
    if 0.0 < lh < 10.0:
        return True

    rec_ops = {
        (str(s).strip().lower() if isinstance(s, str) else str(s.get("op", "")).strip().lower())
        for s in rec
    }
    if (
        contrast < 42.0
        or sharpness < 110.0
        or bg_sat >= 0.20
        or sat >= 0.30
        or "color_distance" in rec_ops
        or (typ in ("zdjecie", "komiks", "okladka") and bg_luma < 215.0)
        or is_soft_small
    ):
        return True
    return False


# ===========================================================================
# v2.12.1: latka GUI / tryb "zawsze" / dziedzina auto
# ===========================================================================
ZAWSZE_UPSCALE_MAX_SHORT = 1200      # upscale x2 w trybie "zawsze" tylko gdy krotszy bok < 1200 px
ZAWSZE_MIN_ADDED = 8                 # limit dodatkowych blokow: max(8, liczba blokow z oryginalu)

_AUTO_CONTEXTS = {
    "okladka": "book cover (title, subtitle, author, publisher)",
    "komiks": "comic book (speech balloons, captions, sound effects)",
    "schemat": "illustrated book: diagram labels",
    "zdjecie": "illustrated book: photo captions",
    "tekst": "illustrated book",
}


def effective_context(user_context, audit_info) -> str:
    """Dziedzina dla tlumacza: wpisana przez czlowieka wygrywa; puste pole albo "auto" -> z typu audytu obrazka."""
    u = (user_context or "").strip()
    if u and u.lower() not in ("auto", "automatycznie", "auto (z audytu)"):
        return u
    typ = str((audit_info or {}).get("typ") or "").strip().lower()
    return _AUTO_CONTEXTS.get(typ, "illustrated book")


def _blk_chars(b: dict) -> int:
    return max((int(l.get("n_chars") or 0) for l in (b.get("lines") or [])), default=0)


def cap_zawsze_added(added: list, base_blocks: list, log=print) -> list:
    """Tryb "zawsze": dodatkowe bloki z ulepszonej kopii przechodza tylko, gdy wygladaja na tekst.

    - co najmniej 3 znaki (n_chars),
    - bloki poziome: wysokosc linii w zakresie 0.4-3.0 x mediana wysokosci linii z oryginalu (jesli jest),
    - najwyzej max(ZAWSZE_MIN_ADDED, liczba blokow z oryginalu); przy nadmiarze zostaja te z najwieksza liczba znakow.
    Pionowe/skosne bez filtra wysokosci (ich "h" to inna os).
    """
    hs = sorted(int(l.get("h") or 0) for b in base_blocks if not (b.get("vertical") or b.get("angled"))
                for l in (b.get("lines") or []) if l.get("h"))
    med = hs[len(hs) // 2] if hs else 0
    keep = []
    for b in added:
        if _blk_chars(b) < 3:
            continue
        if med and not (b.get("vertical") or b.get("angled")):
            h = max((int(l.get("h") or 0) for l in (b.get("lines") or [])), default=0)
            if not (0.4 * med <= h <= 3.0 * med):
                continue
        keep.append(b)
    lim = max(ZAWSZE_MIN_ADDED, len(base_blocks))
    if len(keep) > lim:
        keep = sorted(keep, key=lambda b: -_blk_chars(b))[:lim]
    if len(keep) < len(added):
        log(f"   Jakość (zawsze): odrzucono {len(added) - len(keep)} z {len(added)} dodatkowych blokow (szum)")
    return keep



def process_image(path: str, ai: AI | None, cfg, fonts: dict, glossary: dict, cache: dict, log=print,
                  img_override: Image.Image | None = None, phase: str = "all",
                  rcache: dict | None = None, audit_override: dict | None = None) -> dict:
    # v2.7.3 (9G): phase = "all" (dzisiejszy przebieg) | "read" | "translate" | "write".
    #              W passach "translate"/"write" model Vision jest NIEDOSTEPNY — teksty wracaja z pamieci odczytow.
    from PIL import ImageOps
    ent0 = (rcache or {}).get(path) if phase in ("translate", "write") else None
    img = img_override if img_override is not None else _open_rgb(path)
    W, H = img.size
    arr = np.asarray(img)
    rec = {"file": os.path.basename(path), "size": [W, H], "blocks": [], "error": "", "out": ""}
    # v2.10.1 (5B) + v2.11.1 (5H): audyt obrazka i DODATKOWY przebieg poprawy jakości (jak przebieg „ciemny tekst”).
    if img_override is None:
        if audit_override is not None:
            audit_info = audit_override
        else:
            audit_info = audit_image(img, path)
            log(format_audit_log(audit_info))
        rec["audit"] = audit_info
    else:
        audit_info = audit_override
    jakosc = str(getattr(cfg, "jakosc", "wylacz") or "wylacz").strip().lower()
    if jakosc not in ("wylacz", "auto", "zawsze"):
        jakosc = "wylacz"

    detector_cfg = getattr(cfg, "detector", "hybrid")
    # v2.4: cała obrócona strona / tabela (np. FM 21-76) — sprawdzamy na oryginale PRZED drugim przebiegiem
    if img_override is None:
        lines0, ink0 = detect_lines(img)
        inv0 = ImageOps.invert(img)
        kd0 = min(65, max(19, int(min(W, H) * 0.055))) | 1
        ld0, id0 = detect_lines(inv0, k=kd0)
        ag0 = np.asarray(img.convert("L"))
        ld0_f = [dict(l, dark=True) for l in ld0 if _dark_bg_ok(ag0, *l["box"])]
        if ld0_f:
            lines0 = [ln for ln in lines0 if not (_dark_bg_ok(ag0, *ln["box"]) and any(
                _inter(ln["box"], ld["box"]) >= 0.25 * max(1, (ln["box"][2] - ln["box"][0]) * (ln["box"][3] - ln["box"][1]))
                for ld in ld0_f))]
        keep_d0 = []
        for l in ld0_f:
            x0, y0, x1, y1 = l["box"]
            area = max(1, (x1 - x0) * (y1 - y0))
            if any(_inter(l["box"], ln["box"]) >= 0.6 * area for ln in lines0):
                continue
            ink0[y0:y1, x0:x1] |= id0[y0:y1, x0:x1]
            keep_d0.append(l)
        lines0 += keep_d0
        if keep_d0:
            lines0 = _merge_tracked_lines(lines0, ink0, id0)
        blocks0 = [b for b in group_blocks(lines0, ink0) if not b["single_glyph"]]
        h_chars = sum(l["n_chars"] for b in blocks0 for l in b["lines"])
        rl_90 = _detect_lines_with_dark(img.transpose(Image.Transpose.ROTATE_270))
        v_blocks_90 = [b for b in group_blocks(rl_90) if not b["single_glyph"]]
        v_chars = sum(l["n_chars"] for b in v_blocks_90 for l in b["lines"])
        if v_chars >= 40 and v_chars >= 2.5 * max(1, h_chars):
            rot_mode = "cw"
            if ent0 and ent0.get("rot_mode"):
                rot_mode = str(ent0["rot_mode"])
            elif ai is not None and v_blocks_90 and phase != "write":
                sample = sorted([l for b in v_blocks_90 for l in b["lines"]], key=lambda l: -l["n_chars"])[:2]
                im_cw = img.transpose(Image.Transpose.ROTATE_270)
                scrops = []
                for sl in sample:
                    u0, v0, u1, v1 = sl["box"]
                    p = max(3, int(0.3 * sl["h"]))
                    c = im_cw.crop((max(0, u0 - p), max(0, v0 - p), min(im_cw.width, u1 + p), min(im_cw.height, v1 + p)))
                    scrops += [c, c.rotate(180)]
                stxts = ai.read_snippets(scrops)
                cw_ok = sum(plausible_text(normalize_ocr(stxts[2 * k]), sample[k]["n_chars"]) for k in range(len(sample)))
                ccw_ok = sum(plausible_text(normalize_ocr(stxts[2 * k + 1]), sample[k]["n_chars"]) for k in range(len(sample)))
                if ccw_ok > cw_ok:
                    rot_mode = "ccw"
            log(f"   ↻ obrócona strona/tabela ({rot_mode}, pion. {v_chars} vs poz. {h_chars} zn.) — tłumaczę po obrocie")
            im_up = img.transpose(Image.Transpose.ROTATE_270 if rot_mode == "cw" else Image.Transpose.ROTATE_90)
            rec_up, out_up = process_image(path, ai, cfg, fonts, glossary, cache, log, img_override=im_up,
                                           phase=phase, rcache=rcache, audit_override=audit_info)
            out_back = out_up.transpose(Image.Transpose.ROTATE_90 if rot_mode == "cw" else Image.Transpose.ROTATE_270)
            rec_up["size"] = [W, H]
            rec_up["audit"] = audit_info
            for b in rec_up["blocks"]:
                b["box"] = _unrot_box(b["box"], rot_mode, W, H)
                if b.get("frame"):
                    b["frame"] = _unrot_box(b["frame"], rot_mode, W, H)
                if b.get("frame_out"):
                    b["frame_out"] = _unrot_box(b["frame_out"], rot_mode, W, H)
                b.pop("poly", None)
                for l in b.get("lines", []):
                    l["box"] = _unrot_box(l["box"], rot_mode, W, H)
            rec_up["rot_mode"] = rot_mode
            return rec_up, out_back

    # PASS 1 (v2.11.1 / 5H): ZWYKŁA detekcja na ORYGINALE — 100% identyczna jak dla `--jakosc wylacz`.
    base_det = _detect_full_pass(img, detector_cfg, det_scale=1.0, use_cd=False)
    lines = base_det["lines"]
    blocks = base_det["blocks"]
    vblocks = base_det["vblocks"]
    ablocks = base_det["ablocks"]
    ink = base_det["ink"]
    inv = base_det["inv"]

    # PASS 2 (v2.11.1 / 5H + v2.11.2 / 7E): DRUGI, DODATKOWY przebieg na ulepszonej kopii.
    main_recipe: list = []
    use_cd = False
    if jakosc == "auto":
        cand_rec = (audit_info or {}).get("receptura") or []
        if cand_rec and _should_run_auto_pass2(base_det, audit_info, img):
            main_recipe, use_cd = split_recipe(cand_rec)
        elif cand_rec:
            log("   Jakość: pominięto 2. przebieg (brak luk DBNet i wystarczająca jakość oryginału)")
    elif jakosc == "zawsze":
        main_recipe, use_cd = split_recipe((audit_info or {}).get("receptura") or [])
        low_ops = {str(s).lower() if isinstance(s, str) else str(s.get("op", "")).lower() for s in main_recipe}
        if "clahe" not in low_ops:
            main_recipe.append("clahe")
        if "unsharp" not in low_ops:
            main_recipe.append("unsharp")
        # v2.12.1: upscale x2 tylko dla malych obrazow (krotszy bok < 1200 px) — na okladkach 1000x1400+
        #          detekcja na kopii 2x trwala 9-11 min/obrazek i dawala setki falszywych blokow.
        if not any(op.startswith("upscale") for op in low_ops) and min(W, H) < ZAWSZE_UPSCALE_MAX_SHORT:
            main_recipe.append("upscale_2x")
        pom_ = (audit_info or {}).get("pomiary") or {}
        if not use_cd and (float(pom_.get("saturation", 0.0)) >= 0.12 or float(pom_.get("bg_saturation", 0.0)) >= 0.12):
            use_cd = True

    eff_recipe = list(main_recipe) + (["color_distance"] if use_cd else [])
    enh_img = None
    inv_enh = None
    arr_enh = None
    enh_scale = 1.0
    enh_m_inv = identity_affine_2x3()
    bg_rgb_cd = ((audit_info or {}).get("pomiary") or {}).get("bg_rgb")
    if eff_recipe:
        if main_recipe:
            enh_img, enh_scale, enh_m_inv = apply_recipe(
                img,
                main_recipe,
                log=log,
                typ=str((audit_info or {}).get("typ") or ""),
                path=path,
                is_crop=False,
                return_matrix=True,
            )
            if enh_img.mode != "RGB":
                enh_img = enh_img.convert("RGB")
        else:
            enh_img, enh_scale, enh_m_inv = img, 1.0, identity_affine_2x3()
        enh_det = _detect_full_pass(enh_img, detector_cfg, det_scale=enh_scale, use_cd=use_cd, bg_rgb_cd=bg_rgb_cd)
        inv_enh = enh_det["inv"]
        arr_enh = enh_det["arr"]
        enh_h = enh_det["blocks"]
        enh_v = enh_det["vblocks"]
        enh_a = enh_det["ablocks"]
        # Zapamiętaj współrzędne na ulepszonej kopii PRZED przeliczeniem do oryginału — wycinki OCR nowych bloków
        # wytniemy bezpośrednio z ostrzejszej `enh_img`.
        for eb in enh_h:
            for el in eb.get("lines", []):
                el["_enh_box"] = list(el["box"])
                el["_enh_h"] = el["h"]
        for ev in enh_v:
            ev["_enh_box"] = list(ev["box"])
            ev["_enh_glyphs"] = [list(g) for g in ev["lines"][0].get("glyphs", [])]
        for ea in enh_a:
            ea["_enh_rbox"] = list(ea["rbox"])
        has_rot = abs(float(enh_m_inv[0, 1])) > 1e-6 or abs(float(enh_m_inv[1, 0])) > 1e-6
        if has_rot:
            map_blocks_with_matrix(enh_h, enh_m_inv, W, H)
            map_blocks_with_matrix(enh_v, enh_m_inv, W, H)
            map_blocks_with_matrix(enh_a, enh_m_inv, W, H)
        elif abs(enh_scale - 1.0) >= 1e-6:
            _rescale_blocks(enh_h, enh_scale, W, H)
            _rescale_blocks(enh_v, enh_scale, W, H)
            _rescale_blocks(enh_a, enh_scale, W, H)
        added_all = filter_additive_blocks(
            blocks + vblocks + ablocks,
            enh_h + enh_v + enh_a,
            arr_orig=arr,
            ink_orig=ink,
            img_orig=img,
            max_overlap=0.30,
        )
        if jakosc == "zawsze" and added_all:
            added_all = cap_zawsze_added(added_all, blocks + vblocks + ablocks, log=log)
        if added_all:
            has_new_dark = any(b.get("dark") or any(l.get("dark") for l in b.get("lines", [])) for b in added_all)
            if has_new_dark:
                ink_d_orig = base_det["ink_d"]
                for b in added_all:
                    if b.get("dark") or any(l.get("dark") for l in b.get("lines", [])):
                        x0, y0, x1, y1 = b["box"]
                        ink[y0:y1, x0:x1] |= ink_d_orig[y0:y1, x0:x1]
            has_new_cd = use_cd and any(b.get("color_dist") or any(l.get("color_dist") for l in b.get("lines", [])) for b in added_all)
            if has_new_cd:
                k_cd_orig = min(65, max(19, int(min(W, H) * 0.055))) | 1
                cd_orig_inv = ImageOps.invert(color_distance(img, bg_rgb=bg_rgb_cd)).convert("RGB")
                ink_cd_orig = ink_mask(cd_orig_inv, k=k_cd_orig)
                for b in added_all:
                    if b.get("color_dist") or any(l.get("color_dist") for l in b.get("lines", [])):
                        x0, y0, x1, y1 = b["box"]
                        ink[y0:y1, x0:x1] |= ink_cd_orig[y0:y1, x0:x1]
            for nb in added_all:
                if nb.get("vertical"):
                    vblocks.append(nb)
                elif nb.get("angled"):
                    ablocks.append(nb)
                else:
                    blocks.append(nb)
        rec_lbl = ", ".join(
            str(x) if isinstance(x, str) else f"{x.get('op', '?')}" for x in eff_recipe
        )
        log(f"   Jakość: +{len(added_all)} nowych bloków z receptury {rec_lbl}")

    rec["jakosc"] = jakosc
    rec["enhance_scale"] = round(float(enh_scale), 4)
    rec["n_rotated"] = sum(1 for l in lines if l["rotated"])
    log(f"   1) wykryto linii: {len(lines)}, napisów: {len(blocks)}"
        + (f", pionowych: {len(vblocks)}" if vblocks else "")
        + (f", skośnych: {len(ablocks)}" if ablocks else "")
        + (f" (skośnych pominiętych: {rec['n_rotated']})" if rec["n_rotated"] else ""))
    if not blocks and not vblocks and not ablocks:
        return rec, img

    # 1b — odczyt (v2.11.1 / 5H: dla NOWYCH bloków wycinki z ulepszonej kopii `enh_img`, dla starych z oryginału `img`)
    all_lines = [l for b in blocks for l in b["lines"]]
    crops = []
    We, He = enh_img.size if enh_img is not None else (W, H)
    for l in all_lines:
        if l.get("_from_enhance") and enh_img is not None and l.get("_enh_box"):
            ex0, ey0, ex1, ey1 = l["_enh_box"]
            eh = l.get("_enh_h") or (ey1 - ey0)
            p = max(3, int(0.3 * eh))
            crops.append(enh_img.crop((max(0, ex0 - p), max(0, ey0 - p), min(We, ex1 + p), min(He, ey1 + p))))
        else:
            x0, y0, x1, y1 = l["box"]; p = max(3, int(0.3 * l["h"]))
            crops.append(img.crop((max(0, x0 - p), max(0, y0 - p), min(W, x1 + p), min(H, y1 + p))))
    n_norm = len(crops)
    for vb in vblocks:
        if vb.get("_from_enhance") and enh_img is not None and vb.get("_enh_box"):
            vb_proxy = {"box": vb["_enh_box"], "lines": [{"glyphs": vb.get("_enh_glyphs") or []}]}
            crops += vertical_variants(enh_img, vb_proxy)
        else:
            crops += vertical_variants(img, vb)
    n_ang0 = len(crops)
    bgc = tuple(int(v) for v in np.median(arr.reshape(-1, 3), axis=0))
    bgc_enh = tuple(int(v) for v in np.median(arr_enh.reshape(-1, 3), axis=0)) if arr_enh is not None else bgc
    for ab in ablocks:
        if ab.get("_from_enhance") and enh_img is not None and ab.get("_enh_rbox"):
            src = inv_enh if (ab.get("inv") and inv_enh is not None) else enh_img
            r = src.rotate(ab["angle"], expand=True, fillcolor=bgc_enh)
            u0, v0, u1, v1 = ab["_enh_rbox"]
        else:
            src = inv if ab.get("inv") else img
            r = src.rotate(ab["angle"], expand=True, fillcolor=bgc)
            u0, v0, u1, v1 = ab["rbox"]
        p = 3 if ab.get("dbnet") else max(3, int(0.3 * (v1 - v0)))
        c = r.crop((max(0, u0 - p), max(0, v0 - p), min(r.width, u1 + p), min(r.height, v1 + p)))
        crops += [c, c.rotate(180)]
    if ent0 and len(ent0.get("texts") or []) == len(crops):
        texts = list(ent0["texts"])
        log(f"      odczyt z pamieci: {len(texts)} linii (passa '{phase}')")
    elif ent0 is not None:
        texts = [""] * len(crops)
        log(f"      ⚠️ pamiec odczytow ({len(ent0.get('texts') or [])}) nie pasuje do {len(crops)} wycinkow")
    elif ai is None:
        texts = [""] * len(crops)
    else:
        t0 = time.time()
        texts = ai.read_snippets(crops)
        log(f"      odczyt {len(crops)} linii: {time.time() - t0:.1f} s")
    rec["_texts"], rec["_n_norm"], rec["_n_ang0"] = list(texts), n_norm, n_ang0  # v2.7.3 (9G)
    page_txt = " ".join(texts)
    norm_h_texts = [normalize_ocr(t) for t in texts[:n_norm]]
    ar_counts: dict[str, int] = {}
    for ht_ in norm_h_texts:
        if ht_ and len(ht_) >= 5 and _RE_ARABIC.search(ht_):
            ar_counts[ht_] = ar_counts.get(ht_, 0) + 1
    for l, ht in zip(all_lines, norm_h_texts):
        lh_orig = int(l.get("h") or (l["box"][3] - l["box"][1]))
        if (_ocr_hallucination(ht, lh_orig, page_txt)
                or _arabic_noise(ht) or ar_counts.get(ht, 0) >= 3):
            ht = ""
        l["text"] = ht

    # v2.11.2 (7G.4): gdy wiersz tekstu w pikselach sięga dalej niż wykryty box (np. 'the sam[e]' w punkcie 13),
    #                 rozszerz box do końca atramentu wiersza i odczytaj wycinek ponownie (w passach bez Vision
    #                 rozszerza sam box deterministycznie, a tekst pochodzi z pamięci odczytów `_texts`).
    n_ext_7g = extend_clipped_text_lines(
        blocks, img, ink, ai=(ai if phase in ("all", "read") else None), log=log
    )
    if n_ext_7g and phase in ("all", "read") and len(rec.get("_texts") or []) >= n_norm:
        for idx_l, ln_u in enumerate(all_lines):
            if idx_l < n_norm and ln_u.get("text"):
                rec["_texts"][idx_l] = ln_u["text"]

    # v2.5.0 (3c) + v2.11.1 (5H): rozcinanie dwóch kolumn wypunktowania osobno dla bloków oryginalnych
    #             i dodanych z ulepszenia — nowe linie nigdy nie sklejają się ze starymi blokami.
    orig_lines = [l for b in blocks if not b.get("_from_enhance") for l in b["lines"]]
    enh_lines = [l for b in blocks if b.get("_from_enhance") for l in b["lines"]]
    exp_orig = [sl for l in orig_lines for sl in _split_bullet_cols(l)]
    exp_enh = [sl for l in enh_lines for sl in _split_bullet_cols(l)]
    if len(exp_orig) != len(orig_lines) or len(exp_enh) != len(enh_lines):
        new_orig_b = [b for b in group_blocks(exp_orig, ink) if not b["single_glyph"]] if exp_orig else []
        new_enh_b = []
        if exp_enh:
            for nb in group_blocks(exp_enh, ink):
                if not nb["single_glyph"]:
                    nb["_from_enhance"] = True
                    new_enh_b.append(nb)
        blocks = new_orig_b + new_enh_b
        all_lines = [l for b in blocks for l in b["lines"]]

    for k, vb in enumerate(vblocks):
        t, mode = pick_vertical_reading(
            texts[n_norm + 3 * k:n_norm + 3 * k + 3],
            vb["lines"][0]["glyphs"],
            log=log,
            box=vb.get("box"),
            n_chars=vb["lines"][0].get("n_chars"),
        )
        vh_orig = int(vb["lines"][0].get("h") or 0)
        if _ocr_hallucination(t, vh_orig, page_txt) or _arabic_noise(t):
            t, mode = "", ""
        # Guard against short false-positive vertical readings inside dense horizontal tables (e.g. 'Ac [227]' -> 'unit 271')
        if t and mode in ("cw", "ccw") and vb.get("box"):
            vx0, vy0, vx1, vy1 = vb["box"]
            vw, vh_b = max(1, vx1 - vx0), max(1, vy1 - vy0)
            n_gl = len(vb["lines"][0].get("glyphs") or [])
            if vh_b < 3.0 * vw and n_gl <= 6:
                v_area = float(vw * vh_b)
                h_overlap = 0.0
                for hb in blocks:
                    if not (hb.get("text") or "").strip():
                        continue
                    hx0, hy0, hx1, hy1 = hb["box"]
                    ix = max(0, min(vx1, hx1) - max(vx0, hx0))
                    iy = max(0, min(vy1, hy1) - max(vy0, hy0))
                    h_overlap += ix * iy
                if h_overlap >= 0.15 * v_area:
                    t, mode = "", ""
        vb["lines"][0]["text"], vb["vmode"] = t, mode
    for k, ab in enumerate(ablocks):
        t0_ = normalize_ocr(texts[n_ang0 + 2 * k])
        t1_ = normalize_ocr(texts[n_ang0 + 2 * k + 1])
        nc = ab["lines"][0]["n_chars"]
        order = ((t1_, 180), (t0_, 0)) if ab["angle"] > 90 else ((t0_, 0), (t1_, 180))
        ab["lines"][0]["text"] = ""
        ah_orig = int(ab["lines"][0].get("h") or 0)
        for cand_t, da in order:
            if _ocr_hallucination(cand_t, ah_orig, page_txt) or _arabic_noise(cand_t):
                continue
            nc_check = max(4, len(cand_t.replace(" ", ""))) if ab.get("dbnet") else nc
            if plausible_text(cand_t, nc_check):
                ab["lines"][0]["text"] = cand_t
                ab["angle"] = (ab["angle"] + da) % 360
                break

    for b in blocks:  # v2.1: ta sama linia wykryta dwa razy („as indicated” ×2) — zostaje większa
        keep = []
        for l in sorted(b["lines"], key=lambda l: -(l["box"][2] - l["box"][0]) * (l["box"][3] - l["box"][1])):
            x0, y0, x1, y1 = l["box"]
            area = max(1, (x1 - x0) * (y1 - y0))
            if any(max(0, min(x1, k["box"][2]) - max(x0, k["box"][0])) * max(0, min(y1, k["box"][3]) - max(y0, k["box"][1]))
                   >= 0.6 * area for k in keep):
                continue
            keep.append(l)
        b["lines"] = sorted(keep, key=lambda l: (l["box"][1], l["box"][0]))
    hblocks = split_hard_breaks(blocks)
    for hb in hblocks:
        if any(l.get("_from_enhance") for l in hb.get("lines", [])):
            hb["_from_enhance"] = True
    # v2.11.2 (7F): usuń poziome strzępy ('S I', 'i', 'y') leżące w całości wewnątrz długiego bloku pionowego
    #               z poprawnym odczytem (zanim przytną jego ramkę w frame_of lub trafią do raportu).
    hblocks = drop_horiz_shreds_in_vertical(hblocks, vblocks)
    # v2.11.2 (7G.3): chroń numery punktów wykryte w pikselach, a nieobecne w odczycie (nie zamalowuj ich ramką).
    protected_num_boxes = preserve_unread_pixel_numbers(hblocks, vblocks + ablocks, ink, W, H)
    # v2.4.4: skośny blok usuwa tylko śmieciowy artefakt (np. „Al nu”), a nigdy poprawny poziomy napis („watch”, CJK)
    def _valid_h(hb):
        ht = _join_lines([l.get("text", "") for l in hb["lines"]])
        # v2.4.12: bez progu „len >= 5” — 5-znakowy śmieć („Al nu”) wykasowałby poprawny napis skośny
        #          („Avogadro's number”) i tworzył ducha „num → liczba” na strona_003_img_2.png.
        # v2.9.6 (4F.1): wielki blok ilustracji (np. zamek 889x237 z halucynacja '24 Hours'), ktory odpada na
        #          reading_fits, nie jest poprawnym poziomym napisem i nie moze wykasowac sasiedniego skosu DBNet.
        if not ht or not reading_fits(hb, fonts["regular"]):
            return False
        return (plausible_text(ht, max(4, len(ht.replace(" ", ""))))
                or bool(no_translate_reason(ht)) or bool(_RE_CJK.search(ht)) or bool(_RE_RTL.search(ht)))

    good_h = [hb for hb in hblocks if _valid_h(hb)]
    def _tiny_slice_of_angled(hb: dict, ab: dict, aarea: int) -> bool:
        """v2.11.1 (5K): 1-2-znakowy skrawek poziomy (np. 's' z koncowki skosnego \"Avogadro's\")
        nie jest osobnym poziomym napisem i nie moze wykasowac wieloliterowego bloku skosnego."""
        ht_s = _join_lines([l.get("text", "") for l in hb.get("lines", [])]).strip()
        at_s = (ab.get("lines") or [{}])[0].get("text", "").strip()
        if len(re.sub(r"\W+", "", ht_s)) > 2 or len(re.sub(r"\W+", "", at_s)) < 4:
            return False
        harea_s = max(1, (hb["box"][2] - hb["box"][0]) * (hb["box"][3] - hb["box"][1]))
        return harea_s < 0.15 * aarea

    clean_a = []
    for ab in ablocks:
        ax0, ay0, ax1, ay1 = ab["box"]
        aarea = max(1, (ax1 - ax0) * (ay1 - ay0))
        # v2.9.6 (4F.2): jesli skosny blok jest fragmentem tekstowym dluzszej linii poziomej (np. 'a Reyes'
        #                w 'Illustrated by Alicia Reyes'), zachowaj go do jawnego oznaczenia 'duplikat ramki'
        #                przez drop_fragment_blocks (zamiast cichego porzucenia).
        if any(_is_fragment_of(ab, hb) for hb in good_h):
            clean_a.append(ab)
            continue
        if ab.get("dbnet") and ab.get("poly"):
            pts_ab = _poly_midline_pts(ab)
            hit_gh = any(
                (not _tiny_slice_of_angled(hb, ab, aarea)) and (
                    sum(hb["box"][0] - 2 <= px <= hb["box"][2] + 2 and hb["box"][1] - 2 <= py <= hb["box"][3] + 2
                        for px, py in pts_ab) >= 2
                    or _inter(ab["box"], hb["box"]) > 0.55 * aarea
                )
                for hb in good_h
            )
            if hit_gh:
                continue
        elif any((not _tiny_slice_of_angled(hb, ab, aarea))
                 and _inter(ab["box"], hb["box"]) > 0.25 * min(aarea, max(1, (hb["box"][2] - hb["box"][0]) * (hb["box"][3] - hb["box"][1])))
                 for hb in good_h):
            continue
        clean_a.append(ab)
    ablocks = clean_a
    good_ang = [ab for ab in ablocks if ab["lines"][0].get("text") and not any(_is_fragment_of(ab, hb) for hb in good_h)]
    if good_ang:
        clean_h = []
        for hb in hblocks:
            hx0, hy0, hx1, hy1 = hb["box"]
            harea = max(1, (hx1 - hx0) * (hy1 - hy0))
            rel_ang = good_ang if hb.get("_from_enhance") else [ab for ab in good_ang if not ab.get("_from_enhance")]
            if hb in good_h:
                if any(_tiny_slice_of_angled(hb, ab, max(1, (ab["box"][2] - ab["box"][0]) * (ab["box"][3] - ab["box"][1])))
                       and _inter(hb["box"], ab["box"]) > 0.5 * harea for ab in rel_ang):
                    continue
                clean_h.append(hb)
                continue
            if any(_inter(hb["box"], ab["box"]) > 0.35 * harea for ab in rel_ang):
                continue
            clean_h.append(hb)
        hblocks = clean_h
    # v2.4.5: częściowe poziome bloki (np. „New Edition”) mocno nachodzące na blok skośny — odfiltruj
    if good_ang:
        clean_h2 = []
        for hb in hblocks:
            hx0, hy0, hx1, hy1 = hb["box"]
            harea = max(1, (hx1 - hx0) * (hy1 - hy0))
            rel_ang = good_ang if hb.get("_from_enhance") else [ab for ab in good_ang if not ab.get("_from_enhance")]
            if any(_inter(hb["box"], ab["box"]) > 0.5 * harea for ab in rel_ang):
                continue
            clean_h2.append(hb)
        hblocks = clean_h2
    blocks = hblocks + vblocks + ablocks
    # v2.4.4: mikrobloki tła (poziome, bez odczytu, h <= 12 px) nie są napisami —
    #         nie liczymy ich jako „brak tekstu” (poprawia mix: cover_banking, cover_scgauverger).
    # v2.11.1 (5H): w dry-run (ai is None) drobne napisy wykryte dzięki ulepszeniu (h >= 6 px) zostają widoczne.
    blocks = [b for b in blocks
              if b.get("vertical") or b.get("angled")
              or _join_lines([l.get("text", "") for l in b["lines"]]).strip()
              or max(l["box"][3] - l["box"][1] for l in b["lines"]) > 12
              or (ai is None and b.get("_from_enhance") and max(l["box"][3] - l["box"][1] for l in b["lines"]) >= 6)]
    for b in blocks:
        b["text"] = _join_lines([l.get("text", "") for l in b["lines"]])
    g_low_pre = {k.strip().lower(): v for k, v in (glossary or {}).items()}
    # v2.12.0 (7H.4): rozklej dwukolumnowe etykiety WERSALIKAMI ('FRONT SIDE') nad dwoma osobnymi 'VIEW'
    blocks = split_glued_two_col_caps(blocks, ink, g_low_pre)
    # v2.9.6 (4F.2): fragment wewnatrz dluzszej linii (np. 'a Reyes' w 'Illustrated by Alicia Reyes') -> duplikat
    drop_fragment_blocks(blocks)
    non_dup_blocks = [o for o in blocks if o.get("status") != "duplikat ramki"]
    protected_num_objs = [{"box": pb} for pb in protected_num_boxes]
    todo = []
    for b in blocks:
        # v2.4.8 + v2.11.2 (7G.3): ramka nie może wejść na box sąsiedniego bloku ani na chroniony numer punktu w pikselach
        b["frame"] = frame_of(b, W, H, others=[o for o in non_dup_blocks if o is not b] + protected_num_objs)
        if b.get("status") == "duplikat ramki":
            b["bg"] = (255, 255, 255)
            b["bg_close"] = 0.0
            b["bg_gradient"] = False
            continue
        is_dark = bool(b.get("dark") or any(l.get("dark") for l in b.get("lines", [])))
        b["dark"] = is_dark
        if b.get("angled") and b.get("rbox"):
            # v2.8.5 / v2.9.0: dla skosnych szarf (np. New Edition pod 40° na czerwonej wstędze) tlo i jasnosc
            #         liczymy w ukladzie obroconym rbox. Dla nie-DBNet skosow na zlozonym tle (np. bruk na
            #         cover_comics_mix: 'Illustr'/'a Reyes') wymagamy rowniez spojnosci pierścienia.
            b["bg"], b["bg_close"], b["dark"], b["_angled_color"] = angled_bg_of(img, b)
            is_dark = b["dark"]
        else:
            b["bg"], b["bg_close"] = background_of(arr, ink, b["frame"], dark=is_dark)
        b["bg_gradient"] = False
        # v2.7.3 (9G): pusty filtr tylko dla dzisiejszego przebiegu "all" (dry-run); w passie "write"
        #              (bez modelow) filtr MUSI liczyc to samo co w trybie "razem".
        reason = "" if (ai is None and phase == "all") else (no_translate_reason(b["text"]) if b["text"] else "brak tekstu")
        bg_min = 0.84 if (b.get("angled") and not b.get("dbnet") and not is_dark) else 0.75
        if not reason and b["bg_close"] < bg_min:
            # v2.4.8: allow_soft dla kazdego duzego tytulu h>=36 — jasne tlo (MERIDIAN) rowniez przechodzi
            big_title = max(l["h"] for l in b["lines"]) >= 36
            # v2.4.10: fioletowa szarfa z lekkim gradientem („Characters”, comics_en.jpg) nie może odpadać
            allow_soft = big_title or (is_dark and (b.get("angled") or b.get("vertical")))
            if not (b.get("angled") and not b.get("dbnet") and not is_dark) and is_gradient_bg(arr, ink, b["frame"], allow_soft=allow_soft):
                b["bg_gradient"] = True
            else:
                reason = "tło niejednolite"
        if not reason and not b.get("vertical") and not b.get("angled") and not reading_fits(b, fonts["regular"]):
            reason = "odczyt nie pasuje do pikseli"
        b["status"] = reason or "do tłumaczenia"
        if not reason:
            todo.append(b)
    # Periodic-table / chemistry context guard: when >=6 distinct chemical element symbols appear on the figure,
    # protect colliding 2-letter symbols (At, He, Be, As, In, No) from being translated as English words.
    _elem_syms_on_fig = {
        (b.get("text") or "").strip()
        for b in blocks
        if (b.get("text") or "").strip() in _CHEM_ELEMENTS
    }
    if len(_elem_syms_on_fig) >= 6:
        for b in todo:
            if (b.get("text") or "").strip() in _CHEM_ELEMENTS:
                b["status"] = "wzór chemiczny"
        todo = [b for b in todo if b["status"] == "do tłumaczenia"]
    # v2.4.9: strażnik spójności — urywany fragment tytułu zostaje w oryginale całościowo
    _consistency_guard(blocks)
    todo = [b for b in todo if b["status"] == "do tłumaczenia"]
    # v2.7.7 (A4): usun zagniezdzone duplikaty POSROD ZAKWALIFIKOWANYCH blokow poziomych (po OCR!).
    #              W przeciwienstwie do _dedup_blocks przed OCR tu znamy juz status i tekst: blok
    #              nadrzedny z 'tło niejednolite' (CASTLE) nie jest w todo, wiec 'in a' przezywa,
    #              a podfragment wewnatrz aktywnego akapitu/tytulu (OF/CENTRAL/BANKING w #7, #6 w #5,
    #              lub rozdety duplikat 'Solvated cation') jest czysto usuwany przed tlumaczeniem.
    todo = _dedup_nested_todo(todo)
    g_low = {k.strip().lower(): v for k, v in glossary.items()}  # v2.4: dopasowanie bez względu na wielkość liter
    # v2.9.2 (4B): polacz wieloliniowe tytuly WERSALIKAMI (THE / ART / OF / WAR, OPENING / THE / DRAGON / GATE)
    #              w JEDNO zapytanie o caly tytul z zasada 'wszystko albo nic'.
    title_chains, todo = prepare_title_chains(blocks, todo, W)
    tchain_ids = {id(b) for _, ch in title_chains for b in ch}
    # v2.11.2 (7G.1 + 7G.2): najpierw zgrupuj numerowane punkty instrukcji ('wszystko albo nic', wcięcie wiszące, cyfra)
    list_item_chains, todo, list_item_groups = prepare_list_item_chains(
        blocks, todo, ink=ink, W_img=W, exclude_ids=tchain_ids
    )
    lchain_ids = {id(b) for grp in list_item_groups.values() for b in grp}
    # v2.9.3 (4C): polacz pozostale zdania/podtytuly rozbite na kilka linii w jedno zapytanie i rozloz proporcjonalnie.
    other_sent_chains, todo = prepare_sentence_chains(blocks, todo, W, exclude_ids=(tchain_ids | lchain_ids), g_low=g_low)
    sent_chains = list_item_chains + other_sent_chains
    # v2.9.6 (4F.1): sasiednie skosne linie o tym samym kacie -> jeden blok (tlumaczony i wpisywany razem).
    angled_groups = group_adjacent_angled([b for b in todo if b.get("angled")], W, H)
    angled_chains: list[tuple[str, list[dict]]] = []
    for agrp in angled_groups:
        full_asrc = _join_lines([ab["text"] for ab in agrp])
        for ab in agrp:
            ab["_angled_chain_src"] = full_asrc
        angled_chains.append((full_asrc, agrp))
    rec["blocks"] = blocks
    if phase == "read":
        # v2.7.3 (9G): PASSA 1 (ODCZYT) — konczymy na tekstach; tlumaczenie i wpisywanie to pozniejsze passy.
        return rec, img
    if (ai is None and phase != "write") or not todo:  # v2.7.3 (9G): "write" nie wolaj zadnych modelow
        return rec, img

    # 3 — tłumaczenie (pamięć tłumaczeń: ten sam napis = to samo tłumaczenie w całej książce)
    def _qsrc(b: dict) -> str:
        return b.get("_title_chain_src") or b.get("_sent_chain_src") or b.get("_angled_chain_src") or b["text"]

    # v2.12.0 (7H.3): wszystkie odczytane napisy z bieżącego obrazka (w tym podpis ryciny i pozycje z glosariusza)
    #                 jako pełny kontekst tematyczny przekazywany także dla pojedynczej etykiety.
    all_fig_texts = list(dict.fromkeys(
        (b.get("text") or "").strip()
        for b in blocks
        if (b.get("text") or "").strip()
        and b.get("status") not in ("brak tekstu", "duplikat ramki", "odczyt nie pasuje do pikseli")
    ))
    need = [_qsrc(b) for b in todo if _qsrc(b) not in cache and _qsrc(b).strip().lower() not in g_low]
    need = list(dict.fromkeys(need))
    # Static IUPAC 118-element lookup (EN -> PL): instant, exact periodic-table translations without LLM calls
    # (never override an explicit term from the book's glossary g_low, e.g. 'aluminum = aluminium')
    if need and cfg.target_lang == "pl":
        _rem_need: list[str] = []
        for _s_iupac in need:
            if _s_iupac.strip().lower() in g_low:
                _rem_need.append(_s_iupac)
                continue
            _iupac_tr = lookup_iupac_translation(_s_iupac, cfg.target_lang)
            if _iupac_tr:
                cache[_s_iupac] = _iupac_tr
            else:
                _rem_need.append(_s_iupac)
        need = _rem_need
    need_set = set(need)
    # v2.12.1: dziedzina „auto” (puste pole / "auto") — dobierana z audytu obrazka (okladka, komiks, schemat...)
    eff_context = effective_context(getattr(cfg, "context", ""), rec.get("audit"))
    if need and eff_context != (getattr(cfg, "context", "") or "").strip():
        log(f"      dziedzina (auto z audytu): {eff_context}")
    if need and phase == "write":
        # v2.7.3 (9G): PASSA 4 (WPIS) — zero zapytan do modelow; tlumaczenia sa juz w pamieci z passy 3.
        log(f"      passa '{phase}': {len(need)} napisow z pamieci tlumaczen, bez modelow")
        need = []
    if need:
        t0 = time.time()
        try:
            tr = ai.translate(need, img, cfg.target_lang, eff_context, glossary, log=log, all_page_texts=all_fig_texts)
        except TypeError:
            tr = ai.translate(need, img, cfg.target_lang, eff_context, glossary, log=log)
        for s, t in zip(need, tr):
            if t:
                cache[s] = t
        log(f"   3) przetłumaczono {len(need)} napisów: {time.time() - t0:.1f} s")
    # v2.9.1 (4A) + v2.12.0 (7H.2 / 7H.3): JEDNA wspolna walidacja na poziomie calego obrazka w OBU sciezkach
    #              ('razem' i 'po-kolei', lacznie z passa 'translate' oraz bez-modelowa passa 'write' z cache).
    img_sources = list(dict.fromkeys(_qsrc(b) for b in todo if _qsrc(b)))
    img_trs0 = [g_low.get(s.strip().lower()) or cache.get(s, "") for s in img_sources]
    img_trs = validate_image_translations(
        img_sources, img_trs0, ai=(None if phase == "write" else ai),
        img=img, lang=cfg.target_lang, context=eff_context, glossary=glossary, log=log,
        already_spell_checked=need_set, all_page_texts=all_fig_texts,
    )
    img_tr_map = dict(zip(img_sources, img_trs))
    for s, t_new, t_old in zip(img_sources, img_trs, img_trs0):
        if s.strip().lower() in g_low or not t_new:
            continue
        if s in need_set or not _same_letters(t_new, s) or _is_logo_hallucination(s, t_old, g_low):
            cache[s] = t_new
    if phase == "translate":
        # v2.7.3 (9G): PASSA 3 (TLUMACZENIE) — konczymy na pamieci tlumaczen; wpisywanie to passa 4.
        return rec, img
    out = img.copy()
    d = ImageDraw.Draw(out)
    # zajętość: atrament + ramki wszystkich wykrytych napisów + chronione numery punktów (7G.3)
    occ = ink.copy()
    for pnb in protected_num_boxes:
        occ[max(0, pnb[1]):min(H, pnb[3]), max(0, pnb[0]):min(W, pnb[2])] = True
    for b in blocks:
        if b.get("status") == "duplikat ramki":
            continue
        x0, y0, x1, y1 = b["box"]  # same litery napisu (nie ramka z marginesem — ramki sąsiadów nachodzą na siebie)
        occ[y0:y1, x0:x1] = True
    plans, vplans, aplans, cplans, agplans = [], [], [], [], []
    chain_block_ids = {id(b) for _, ch in title_chains for b in ch}
    angled_chain_ids = {id(ab) for _, agrp in angled_chains for ab in agrp}
    for full_asrc, agrp in angled_chains:
        raw_a = img_tr_map.get(full_asrc, "")
        tr_a = fix_translation(full_asrc, raw_a, lang=cfg.target_lang)
        big_a = max((l.get("h", 0) for ab in agrp for l in ab.get("lines", [])), default=0) >= 30
        tr_a = force_title_case(full_asrc, tr_a, big=big_a)
        if not tr_a or _same_letters(tr_a, full_asrc):
            st_a = "bez zmian" if tr_a else "brak tłumaczenia"
            for ab in agrp:
                ab["translation"] = ab["text"] if tr_a else ""
                ab["status"] = st_a
            continue
        agplans.append({"full_src": full_asrc, "tr": tr_a, "grp": agrp})
    for full_src, ch in title_chains:
        tr_c = fix_translation(full_src, img_tr_map.get(full_src, ""), lang=cfg.target_lang)
        tr_c = force_title_case(full_src, tr_c, big=True)
        if not tr_c or _same_letters(tr_c, full_src):
            st_c = "bez zmian" if tr_c else "brak tłumaczenia"
            for cb in ch:
                cb["translation"] = cb["text"] if tr_c else ""
                cb["status"] = st_c
            continue
        content_ch = [cb for cb in ch if (cb.get("text") or "").strip().upper() not in _TITLE_STOP] or list(ch)
        longest_cb = max(content_ch, key=lambda cb: cb["box"][2] - cb["box"][0])
        longest_ln = max(longest_cb["lines"], key=lambda l: l["box"][2] - l["box"][0])
        sizes_c: dict = {}
        fpath_c = pick_bold(longest_ln.get("text") or longest_cb["text"], longest_ln, fonts, sizes_c, ink_arr=ink)
        ch_ids = {id(cb) for cb in ch}
        occ_c = occ.copy()
        for cb in ch:
            cf = cb["frame"]
            occ_c[cf[1]:cf[3], cf[0]:cf[2]] = False
        other_fr = [
            o["frame"] for o in blocks
            if id(o) not in ch_ids and o.get("frame")
            and (o.get("text") or "").strip()
            and o.get("status") not in ("brak tekstu", "duplikat ramki")
        ]
        lay_info = layout_title_chain(tr_c, ch, fpath_c, W_img=W, other_frames=other_fr, occ=occ_c, arr=arr)
        for cb in ch:
            cf = cb["frame"]
            occ[cf[1]:cf[3], cf[0]:cf[2]] = True
        for plc in lay_info["placements"]:
            lw_, lh_ = render_lines([plc["text"]], fpath_c, lay_info["size"], "center", (0, 0, 0)).size
            occ[max(0, plc["py"]):min(H, plc["py"] + lh_), max(0, plc["px"]):min(W, plc["px"] + lw_)] = True
        cplans.append({"full_src": full_src, "tr": tr_c, "ch": ch, "font": fpath_c, "layout": lay_info})
    # v2.9.3 (4C): proporcjonalny rozklad wieloliniowych zdan/podtytulow (wielka litera tylko w 1. linii zdania)
    sent_tr_override: dict[int, tuple[str, str]] = {}
    for full_src_s, sch in sent_chains:
        raw_s = img_tr_map.get(full_src_s, "")
        if not raw_s or _same_letters(raw_s, full_src_s):
            for sb in sch:
                sent_tr_override[id(sb)] = (sb["text"] if raw_s else "", full_src_s)
            continue
        big_s = max((l.get("h", 0) for l in sch[0].get("lines", [])), default=0) >= 30
        long_sb = max(sch, key=lambda sb: sb["box"][2] - sb["box"][0])
        long_sln = max(long_sb["lines"], key=lambda l: l["box"][2] - l["box"][0])
        fpath_s = pick_bold(long_sln.get("text") or long_sb["text"], long_sln, fonts, {}, ink_arr=ink)
        orig_ws = [float(sum(max(1, l["box"][2] - l["box"][0]) for l in sb["lines"])) for sb in sch]
        parts_s = format_sentence_lines(
            full_src_s, raw_s, orig_ws, lang=cfg.target_lang, big_first=big_s,
            measure_fn=lambda s, fp=fpath_s: _width(s, fp, 32),
        )
        full_fmt = " ".join(p for p in parts_s if p).strip()
        for sb, part_tr in zip(sch, parts_s):
            sent_tr_override[id(sb)] = (part_tr if part_tr else "-", full_fmt)
    for b in todo:
        if id(b) in chain_block_ids or id(b) in angled_chain_ids:
            continue
        if id(b) in sent_tr_override:
            tr, full_sent_tr = sent_tr_override[id(b)]
            if full_sent_tr and tr != b["text"]:
                b["sentence_translation"] = full_sent_tr
        else:
            tr = fix_translation(b["text"], img_tr_map.get(b["text"], ""),
                                 lang=cfg.target_lang)
            # v2.4.6: tytuł zaczynający się wielką literą (lub duży tytuł CJK) nie może wrócić małą literą
            big_title = max((l.get("h", 0) for l in b.get("lines", [])), default=0) >= 30
            tr = force_title_case(b["text"], tr, big=big_title)
        b["translation"] = tr
        if not tr or _same_letters(tr, b["text"]):
            b["status"] = "bez zmian" if tr else "brak tłumaczenia"
            continue
        if b.get("vertical"):
            vplans.append({"b": b, "tr": tr})
            continue
        if b.get("angled"):
            aplans.append({"b": b, "tr": tr})
            continue
        longest = max(b["lines"], key=lambda l: l["box"][2] - l["box"][0])
        sizes: dict = {}
        fpath = pick_bold(longest.get("text") or b["text"], longest, fonts, sizes, ink_arr=ink)
        orig_size = int(np.median([calibrate_size(l["text"], l["box"][3] - l["box"][1], fpath)
                                   for l in b["lines"] if l.get("text")] or [sizes[fpath]]))
        _li_grp = list_item_groups.get(b.get("_list_item_id")) if b.get("_list_item_id") is not None else None
        align = "left" if (_li_grp is not None and len(_li_grp) >= 2) else block_align(b, ink)
        # v2.4.6: prostokąty WSZYSTKICH bloków tekstu (nie tylko tłumaczonych) — chronią czubki liter
        #         przed nachodzeniem ramki także na napisy zostawione w oryginale (CASTLE, wzory, liczby)
        # v2.4.13 (B1): _other_boxes to RAMKI (nie boxy atramentu) innych bloków ORAZ ramki już zaplanowane
        #          w tej pętli — rosnąca ramka nie wejdzie ani na napis zostawiony w oryginale, ani na
        #          gotową ramkę sąsiada rozliczanego wcześniej w kolejce `todo`.
        b["_other_boxes"] = ([o["frame"] for o in blocks if o is not b and o.get("frame")
                              and o.get("status") != "duplikat ramki"]
                             + [pl["frame"] for pl in plans]
                             + list(protected_num_boxes))
        frame = grow_frame(b, occ, arr, align)
        fx0, fy0, fx1, fy1 = frame
        _, fit = fit_in_frame(tr, fx1 - fx0, fy1 - fy0, fpath, orig_size, align)
        # v2.4.13 (B2): długie polskie tłumaczenie łamie się na >= 2 wiersze i wpada do ramki o wysokości
        #          krótkiego angielskiego oryginału — zamiast odrzucać czcionki 6–7 px pozwalamy ramce
        #          urosnąć w PIONIE przez wolne, jednolite tło (grow_frame pomaga tylko w bok).
        if not b.get("bg_gradient") and len(tr.split()) >= 2 and fit < max(9, int(0.75 * orig_size)):
            frame_y = grow_frame_y(frame, b, occ, arr)
            if frame_y != frame:
                frame = frame_y
                fx0, fy0, fx1, fy1 = frame
                _, fit = fit_in_frame(tr, fx1 - fx0, fy1 - fy0, fpath, orig_size, align)
        # v2.11.1 (5J): twardy próg 8 px (6 px gdy oryginał < 9 px) — ratunek (a) 2 linie w poszerzonej ramce,
        #               (b) skrót z glosariusza; dalej poniżej progu -> zostaw oryginał bez wpisywania.
        min_sz = min_readable_font_size(b, orig_size)
        if fit < min_sz:
            tr, frame, _, fit = rescue_small_font_frame(
                frame, b, tr, fpath, orig_size, align, occ=occ, arr=arr, g_low=g_low
            )
            b["translation"] = tr
            fx0, fy0, fx1, fy1 = frame
        # v2.12.0 (7I): gdy krój pogrubiony/szeryfowy nie zmieścił pełnego tłumaczenia w >= 8 px o 1 px
        #               (np. '2 Rozszczepiony koniec do wiązania': bold=7 px vs regular=8 px w tej samej ramce),
        #               spróbuj węższego kroju podstawowego 'regular' zanim odrzucisz napis jako za mały.
        if fit < min_sz and fpath != fonts["regular"]:
            reg_fp = fonts["regular"]
            tr_r, frame_r, _, fit_r = rescue_small_font_frame(
                frame, b, tr, reg_fp, orig_size, align, occ=occ, arr=arr, g_low=g_low
            )
            if fit_r >= min_sz:
                fpath, tr, frame, fit = reg_fp, tr_r, frame_r, fit_r
                b["translation"] = tr
                fx0, fy0, fx1, fy1 = frame
        if fit < min_sz:
            b["status"] = SMALL_FONT_STATUS
            continue
        # v2.4.13 (B1): zajętość = PEŁNA wysokość wyznaczonej ramki (wcześniej tylko box atramentu
        #          b["box"][1]:b["box"][3], więc margines ramki nie blokował sąsiadów)
        occ[fy0:fy1, fx0:fx1] = True
        plans.append({"b": b, "tr": tr, "font": fpath, "orig": orig_size, "align": align,
                      "frame": frame, "fit": fit, "min_sz": min_sz})
    # v2.4.9b: DRUGI przebieg strażnika spójności — po ustaleniu tłumaczeń, zanim cokolwiek trafi na `out`.
    #          Wycofane bloki (również odrzucone wcześniej jako „tło niejednolite”) znikają z renderowania.
    _consistency_guard(blocks)
    # v2.4.10: wycofujemy WYŁĄCZNIE bloki wygaszone przez strażnika. Poprzedni warunek (!= "do tłumaczenia")
    #          wycinał z plans/vplans/aplans też bloki o statusie roboczym ("bez zmian", "brak tłumaczenia"),
    #          zerując np. strona_ar.jpg z 14 napisów do 0.
    _withdrawn = {id(b) for b in blocks if b.get("status") == "część nieprzetłumaczonego tytułu"}
    # v2.11.2 (7G.2): zasada 'wszystko albo nic' dla numerowanych punktów instrukcji po etapie tłumaczenia/dopasowania
    _planned_ids_7g = {id(p["b"]) for p in plans if id(p["b"]) not in _withdrawn}
    for _item_id, _igrp in list_item_groups.items():
        if len(_igrp) >= 2 and not all(id(ib) in _planned_ids_7g for ib in _igrp):
            for ib in _igrp:
                ib["status"] = INCOMPLETE_INSTR_STATUS
                ib["translation"] = ""
                _withdrawn.add(id(ib))
    plans = [p for p in plans if id(p["b"]) not in _withdrawn]
    vplans = [p for p in vplans if id(p["b"]) not in _withdrawn]
    aplans = [p for p in aplans if id(p["b"]) not in _withdrawn]
    cplans = [cp for cp in cplans if not any(id(cb) in _withdrawn for cb in cp["ch"])]
    agplans = [ag for ag in agplans if not any(id(ab) in _withdrawn for ab in ag["grp"])]
    # Dense schematic all-or-nothing coverage guard: if a dense diagram (>=20 labels) translated <75%, keep original clean
    _audit_typ = str((rec.get("audit") or {}).get("typ") or "").strip().lower()
    if _audit_typ in ("schemat", "") and len(todo) >= 20:
        _planned_blk_ids = (
            {id(p["b"]) for p in plans}
            | {id(p["b"]) for p in vplans}
            | {id(p["b"]) for p in aplans}
            | {id(cb) for cp in cplans for cb in cp["ch"]}
            | {id(ab) for ag in agplans for ab in ag["grp"]}
        )
        _cov_ratio = len(_planned_blk_ids) / max(1, len(todo))
        if 0 < _cov_ratio < 0.75:
            log(f"      ⚠️ pokrycie schematu zbyt niskie ({len(_planned_blk_ids)}/{len(todo)} = {_cov_ratio:.0%} < 75%) — zachowuję oryginał")
            for _tb in todo:
                if id(_tb) in _planned_blk_ids:
                    _tb["status"] = "częściowe tłumaczenie schematu — zachowano oryginał"
                    _tb["translation"] = ""
            plans, vplans, aplans, cplans, agplans = [], [], [], [], []
    # v2.9.2 (4B): renderowanie wieloliniowych lancuchow tytulowych (wypelnienie wszystkich ramek lacznie z THE/OF,
    #              rozmieszczenie linii rowno w pionie w SUMIE obszaru, wspolna czcionka i wyrownanie)
    for cp in cplans:
        ch = cp["ch"]
        fpath_c = cp["font"]
        lay_info = cp["layout"]
        size_c = lay_info["size"]
        orig_c = lay_info["orig_size"]
        align_c = lay_info["align"]
        content_ch = lay_info["content_blocks"]
        for cb in ch:
            cf = cb["frame"]
            fill_frame_bg(out, arr, ink, [cf[0], cf[1], cf[2], cf[3]], cb["bg"], cb.get("bg_gradient", False))
        for k, plc in enumerate(lay_info["placements"]):
            ref_cb = content_ch[min(k, len(content_ch) - 1)]
            col_c = text_color_of(arr, ink, ref_cb, ref_cb["bg"])
            sx0, sx1 = plc["slot"]
            slot_h = max(1, (lay_info["union_frame"][3] - lay_info["union_frame"][1]) // max(1, len(lay_info["placements"])))
            lay_c = _fit_layer_to_frame(render_lines([plc["text"]], fpath_c, size_c, "center", col_c),
                                        max(1, sx1 - sx0), slot_h)
            out.paste(lay_c, (int(plc["px"]), int(plc["py"])), lay_c)
        content_map = {id(cb): i for i, cb in enumerate(content_ch)}
        for cb in ch:
            cf = cb["frame"]
            col_cb = text_color_of(arr, ink, cb, cb["bg"])
            ci = content_map.get(id(cb))
            if ci is not None and ci < len(lay_info["lines"]):
                line_tr = lay_info["lines"][ci]
                out_l = [line_tr]
            else:
                line_tr = "-"
                out_l = []
            cb.update({
                "status": "przetłumaczono",
                "translation": line_tr,
                "chain_translation": cp["tr"],
                "size": size_c,
                "orig_size": orig_c,
                "align": align_c,
                "font": os.path.basename(fpath_c),
                "out_lines": out_l,
                "color": col_cb,
                "frame_out": [cf[0], cf[1], cf[2], cf[3]],
            })
    # v2.1: jednolity wygląd — napisy tej samej wielkości w oryginale dostają tę samą wielkość po tłumaczeniu
    #       (mediana dopasowań w grupie, nigdy większa niż mieści się w danej ramce)
    for pl in plans:
        grp = [q for q in plans if abs(q["orig"] - pl["orig"]) <= 0.15 * pl["orig"]]
        fonts_g = [q["font"] for q in grp]
        pl["font_final"] = max(set(fonts_g), key=fonts_g.count)  # to samo pogrubienie w grupie
        min_sz = pl.get("min_sz", 8)
        pl["size"] = max(min_sz, min(pl["fit"], int(np.median([q["fit"] for q in grp]))))
    for pl in plans:
        if pl["font_final"] != pl["font"]:
            fx0, fy0, fx1, fy1 = pl["frame"]
            cand_fit = fit_in_frame(pl["tr"], fx1 - fx0, fy1 - fy0, pl["font_final"], pl["orig"], pl["align"])[1]
            if cand_fit >= pl.get("min_sz", 8):
                pl["size"] = min(pl["size"], cand_fit)
                pl["font"] = pl["font_final"]
    # v2.11.2 (7G.5 + 7G.2): jeden wspólny rozmiar czcionki i krój w całym punkcie listy numerowanej
    _by_item_plans: dict[int, list[dict]] = {}
    for pl in plans:
        _lid = pl["b"].get("_list_item_id")
        if _lid is not None:
            _by_item_plans.setdefault(int(_lid), []).append(pl)
    _bad_item_ids: set[int] = set()
    for _lid, _ipls in _by_item_plans.items():
        if len(_ipls) < 2:
            continue
        _cfont = _ipls[0]["font"]
        _csz = min(p["size"] for p in _ipls)
        for p in _ipls:
            if (p["tr"] or "").strip() in ("-", "–", "—"):
                continue
            _fx0, _fy0, _fx1, _fy1 = p["frame"]
            _, _cf = fit_in_frame(p["tr"], _fx1 - _fx0, _fy1 - _fy0, _cfont, _csz, p["align"])
            _csz = min(_csz, _cf)
        if any(_csz < p.get("min_sz", 8) for p in _ipls if (p["tr"] or "").strip() not in ("-", "–", "—")):
            for p in _ipls:
                p["b"]["status"] = INCOMPLETE_INSTR_STATUS
                p["b"]["translation"] = ""
                _bad_item_ids.add(id(p["b"]))
        else:
            for p in _ipls:
                p["font"] = _cfont
                p["size"] = _csz
    if _bad_item_ids:
        plans = [p for p in plans if id(p["b"]) not in _bad_item_ids]
    # v2.12.0 (7H.4): jeden wspólny rozmiar czcionki dla dwuwierszowych etykiet WERSALIKAMI z glosariusza ('WIDOK / Z PRZODU')
    _by_gloss2: dict[int, list[dict]] = {}
    for pl in plans:
        _gid = pl["b"].get("_two_line_gloss_id")
        if _gid is not None:
            _by_gloss2.setdefault(int(_gid), []).append(pl)
    for _gid, _gpls in _by_gloss2.items():
        if len(_gpls) == 2:
            _gsz = min(p["size"] for p in _gpls)
            for p in _gpls:
                p["size"] = _gsz
    for pl in plans:
        b, align = pl["b"], pl["align"]
        fx0, fy0, fx1, fy1 = pl["frame"]
        lines_txt, size = fit_in_frame(pl["tr"], fx1 - fx0, fy1 - fy0, pl["font"], pl["size"], align)
        if size < pl.get("min_sz", min_readable_font_size(b, pl["orig"])):
            b["status"] = SMALL_FONT_STATUS
            continue
        color = text_color_of(arr, ink, b, b["bg"])
        # 2 — ramka w kolorze tła lub gradientu, 4 — napis w ramce
        fill_frame_bg(out, arr, ink, [fx0, fy0, fx1, fy1], b["bg"], b.get("bg_gradient", False))
        # v2.4.7: zduplikowany przyimek stosu tytułowego — ramka tłem, bez wpisywania powtórzonego słowa
        if _dup_preposition(b, pl["tr"], blocks):
            # v2.4.10: "translation": "-" — bez tego raport.html pokazywał stare powtórzone słowo ("WOJNY" nad "WOJNY")
            b.update({"status": "przetłumaczono", "size": pl["orig"], "orig_size": pl["orig"], "align": align,
                      "font": os.path.basename(pl["font"]), "out_lines": [], "color": color,
                      "translation": "-", "frame_out": [fx0, fy0, fx1, fy1]})
            continue
        if pl["tr"].strip() in ("-", "–", "—") and (b["text"].strip().upper() in ("THE", "A", "AN", "OF")
                                                     or bool(b.get("sentence_translation"))):
            b.update({"status": "przetłumaczono", "size": pl["orig"], "orig_size": pl["orig"], "align": align,
                      "font": os.path.basename(pl["font"]), "out_lines": [], "color": color,
                      "frame_out": [fx0, fy0, fx1, fy1]})
            continue
        lay = _fit_layer_to_frame(render_lines(lines_txt, pl["font"], size, align, color), fx1 - fx0, fy1 - fy0)
        bx0, by0, bx1, by1 = b["box"]
        if align == "left":
            px = bx0
        elif align == "right":
            px = bx1 - lay.width
        else:
            px = (bx0 + bx1 - lay.width) // 2
        px = max(fx0, min(px, fx1 - lay.width))
        py = max(fy0, min((by0 + by1 - lay.height) // 2, fy1 - lay.height))
        out.paste(lay, (int(px), int(py)), lay)
        b.update({"status": "przetłumaczono", "size": size, "orig_size": pl["orig"], "align": align,
                  "font": os.path.basename(pl["font"]), "out_lines": lines_txt, "color": color,
                  "frame_out": [fx0, fy0, fx1, fy1]})
    # v2.2: napisy pionowe — ramka w kolorze tła, tekst obrócony z powrotem albo litera pod literą
    for pl in vplans:
        b, tr = pl["b"], pl["tr"]
        fx0, fy0, fx1, fy1 = b["frame"]
        fw, fh = fx1 - fx0, fy1 - fy0
        color = text_color_of(arr, ink, b, b["bg"])
        fpath = fonts["regular"]
        bx0, by0, bx1, by1 = b["box"]
        ink_d = ink[by0:by1, bx0:bx1].mean() if by1 > by0 and bx1 > bx0 else 0
        if b["text"]:  # pogrubienie: gęstość atramentu jak w pick_bold
            if b["vmode"] == "stack":
                gl = b["lines"][0]["glyphs"]
                ink_d = sum(ink[g[1]:g[3], g[0]:g[2]].sum() for g in gl) / max(1, sum((g[3] - g[1]) * (g[2] - g[0]) for g in gl))
                ref = render_lines([c for c in b["text"] if not c.isspace()], fpath,
                                   max(6, int(np.median([g[3] - g[1] for g in gl]) / 0.72)), "center", (0, 0, 0))
            else:
                ref = render_lines([b["text"]], fpath, calibrate_size(b["text"], bx1 - bx0, fpath), "left", (0, 0, 0))
            ref_d = (np.asarray(ref.getchannel("A")) > 45).mean()
            if ref_d and ink_d > 1.15 * ref_d:
                fpath = fonts["bold"]
        if b["vmode"] == "stack":
            gl = b["lines"][0]["glyphs"]
            orig = max(6, int(np.median([g[3] - g[1] for g in gl]) / 0.72)) if gl else 12
            chars, size = fit_stack(tr, fw, fh, fpath, orig)
            lay = render_lines(chars, fpath, size, "center", color)
        else:
            orig = calibrate_size(b["text"], fw, fpath)
            lines_txt, size = fit_in_frame(tr, fh, fw, fpath, orig, "center")
            lay = render_lines(lines_txt, fpath, size, "center", color)
            lay = lay.transpose(Image.Transpose.ROTATE_90 if b["vmode"] == "cw" else Image.Transpose.ROTATE_270)
        if size < (6 if orig < 9 else 8):
            b["status"] = SMALL_FONT_STATUS
            continue
        fill_frame_bg(out, arr, ink, [fx0, fy0, fx1, fy1], b["bg"], b.get("bg_gradient", False))
        if tr.strip() in ("-", "–", "—") and b["text"].strip().upper() in ("THE", "A", "AN", "OF"):
            b.update({"status": "przetłumaczono", "size": orig, "orig_size": orig, "align": b["vmode"],
                      "font": os.path.basename(fpath), "frame_out": [fx0, fy0, fx1, fy1]})
            continue
        lay = _fit_layer_to_frame(lay, fw, fh)
        px = max(fx0, min((fx0 + fx1 - lay.width) // 2, fx1 - lay.width))
        py = max(fy0, min((fy0 + fy1 - lay.height) // 2, fy1 - lay.height))
        out.paste(lay, (int(px), int(py)), lay)
        b.update({"status": "przetłumaczono", "size": size, "orig_size": orig, "align": b["vmode"],
                  "font": os.path.basename(fpath), "frame_out": [fx0, fy0, fx1, fy1]})
    # v2.3: napisy skośne (koło 360°) — wielokąt w kolorze tła + obrócony napis
    for pl in aplans:
        b, tr = pl["b"], pl["tr"]
        u0, v0, u1, v1 = b["rbox"]
        rw, rh = max(1, u1 - u0), max(1, v1 - v0)
        color = b.get("_angled_color") or text_color_of(arr, ink, b, b["bg"])
        fpath = fonts["regular"]
        orig = calibrate_size(b["text"], rh, fpath)
        if tr.strip() in ("-", "–", "—") and b["text"].strip().upper() in ("THE", "A", "AN", "OF"):
            fill_frame_bg(out, arr, ink, b["frame"], b["bg"], b.get("bg_gradient", False), poly=b["poly"])
            b.update({"status": "przetłumaczono", "size": orig, "orig_size": orig, "align": f"{b['angle']}°",
                      "font": os.path.basename(fpath), "frame_out": b["frame"]})
            continue
        lines_txt, size = fit_in_frame(tr, rw, rh, fpath, orig, "center")
        if size < (6 if orig < 9 else 8):
            b["status"] = SMALL_FONT_STATUS
            continue
        fill_frame_bg(out, arr, ink, b["frame"], b["bg"], b.get("bg_gradient", False), poly=b["poly"])
        lay = _fit_layer_to_frame(render_lines(lines_txt, fpath, size, "center", color), rw, rh)
        lay = lay.rotate(-b["angle"], expand=True, resample=Image.Resampling.BICUBIC)
        cx = int(round(sum(p[0] for p in b["poly"]) / len(b["poly"])))
        cy = int(round(sum(p[1] for p in b["poly"]) / len(b["poly"])))
        px = max(0, min(cx - lay.width // 2, max(0, W - lay.width)))
        py = max(0, min(cy - lay.height // 2, max(0, H - lay.height)))
        out.paste(lay, (int(px), int(py)), lay)
        b.update({"status": "przetłumaczono", "size": size, "orig_size": orig, "align": f"{b['angle']}°",
                  "font": os.path.basename(fpath), "frame_out": b["frame"]})
    # v2.9.6 (4F.1): grupy sasiednich skosnych linii o wspolnym kacie — wspolne wypelnienie, jeden rozmiar
    #                i proporcjonalny rozklad na wiersze (brak mieszanki EN/PL).
    for ag in agplans:
        agrp = ag["grp"]
        tr_a = ag["tr"]
        sx = sum(math.cos(math.radians(float(ab["angle"]))) for ab in agrp)
        sy = sum(math.sin(math.radians(float(ab["angle"]))) for ab in agrp)
        mean_ang = math.degrees(math.atan2(sy, sx)) % 360.0
        Wr_a, Hr_a = Image.new("1", (W, H)).rotate(mean_ang, expand=True).size
        rboxes = [_angled_upright_rbox(ab, mean_ang, W, H, Wr_a, Hr_a) for ab in agrp]
        for ab in agrp:
            fill_frame_bg(out, arr, ink, ab["frame"], ab["bg"], ab.get("bg_gradient", False), poly=ab["poly"])
        fpath_a = fonts["bold"] if max((rb[3] - rb[1]) for rb in rboxes) >= 42 else fonts["regular"]
        orig_ws_a = [max(1.0, float(rb[2] - rb[0])) for rb in rboxes]
        lines_a = split_sentence_proportional(
            tr_a, orig_ws_a, measure_fn=lambda s, fp=fpath_a: _width(s, fp, 32)
        )
        render_lines_a = [ln for ln in lines_a if ln.strip()] or [tr_a]
        u_min = min(rb[0] for rb in rboxes)
        v_min = min(rb[1] for rb in rboxes)
        u_max = max(rb[2] for rb in rboxes)
        v_max = max(rb[3] for rb in rboxes)
        u_rw = max(8, int(round(u_max - u_min)))
        u_rh = max(8, int(round(v_max - v_min)))
        orig_a = int(round(float(np.median([
            calibrate_size(ab["text"], max(6, int(round(rb[3] - rb[1]))), fpath_a)
            for ab, rb in zip(agrp, rboxes)
        ]))))
        size_a = 6
        for sz in range(max(6, orig_a), 5, -1):
            test_lay = render_lines(render_lines_a, fpath_a, sz, "center", (0, 0, 0))
            if test_lay.width <= u_rw and test_lay.height <= u_rh:
                size_a = sz
                break
        ref_ab = agrp[0]
        color_a = ref_ab.get("_angled_color") or text_color_of(arr, ink, ref_ab, ref_ab["bg"])
        if contrast_ratio(color_a, ref_ab["bg"]) < 3.0:
            color_a = text_color_of(arr, ink, ref_ab, ref_ab["bg"])
        lay_a = _fit_layer_to_frame(render_lines(render_lines_a, fpath_a, size_a, "center", color_a), u_rw, u_rh)
        lay_a = lay_a.rotate(-mean_ang, expand=True, resample=Image.Resampling.BICUBIC)
        cx_f, cy_f = _rot_map((u_min + u_max) / 2.0, (v_min + v_max) / 2.0, mean_ang, W, H, Wr_a, Hr_a)
        px_a = max(0, min(int(round(cx_f)) - lay_a.width // 2, max(0, W - lay_a.width)))
        py_a = max(0, min(int(round(cy_f)) - lay_a.height // 2, max(0, H - lay_a.height)))
        out.paste(lay_a, (int(px_a), int(py_a)), lay_a)
        u_frame = [
            min(ab["frame"][0] for ab in agrp),
            min(ab["frame"][1] for ab in agrp),
            max(ab["frame"][2] for ab in agrp),
            max(ab["frame"][3] for ab in agrp),
        ]
        ang_lbl = f"{round(mean_ang, 1)}°"
        for idx_a, ab in enumerate(agrp):
            part_a = lines_a[idx_a] if idx_a < len(lines_a) and lines_a[idx_a] else "-"
            col_ab = ab.get("_angled_color") or color_a
            ab.update({
                "status": "przetłumaczono",
                "translation": part_a,
                "chain_translation": tr_a,
                "size": size_a,
                "orig_size": orig_a,
                "align": ang_lbl,
                "font": os.path.basename(fpath_a),
                "out_lines": [part_a] if part_a != "-" else [],
                "color": col_ab,
                "frame_out": u_frame if idx_a == 0 else None,
            })
    return rec, out



# ===========================================================================
# Główna pętla (CLI i GUI)
# ===========================================================================
def app_dir() -> str:
    return os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))



# ===========================================================================
# 9F: DECYZJA VRAM (tryb "razem" vs "po-kolei") — funkcje CZYSTE, bez I/O
# ===========================================================================
# Konteksty dokladnie jak w run_aiocr_test.ps1 ($TestCtx): Vision 8192, tlumacz 16384.
VISION_CTX = 8192
TEXT_CTX = 16384
# local_models_registry.json: "vram_budget_gb": 15 — wartosc zapasowa, gdy rejestr niedostepny.
VRAM_BUDGET_FALLBACK_GB = 15.0
# v2.7.5 (9I): RZUTNIK Vision (mmproj / enkoder obrazow) laduje sie OBOK wag modelu i alex_vram go nie liczy.
#              Bez tego para AIOCR wydawala sie 'fits=True', a w praktyce brakowalo VRAM (test 07:21).
VISION_OVERHEAD_GB = 1.0
VISION_OVERHEAD_MODELS = ("qwen3-vl",)


def _vision_overhead_gb(vision_id: str) -> float:
    """v2.7.5 (9I): ile VRAM zajmuje sam rzutnik danego modelu Vision (0.0 gdy nie dotyczy)."""
    low = (vision_id or "").lower()
    return VISION_OVERHEAD_GB if any(m in low for m in VISION_OVERHEAD_MODELS) else 0.0


_ALEX_VRAM_ERR = ""  # v2.12.1: powod, dla ktorego alex_vram jest niedostepny (do logu VRAM)


def _alex_vram():
    """Modul alex_vram z AC Alex (poza tym projektem) — import defensywny.

    Zwraca None, gdy modulu/bibliotek nie ma albo nie da sie go zaimportowac: wtedy wywolujacy
    traktuja to jako "brak danych" i zostaje dzisiejsza sciezka (tryb "razem").
    v2.12.1: powod zapisywany w _ALEX_VRAM_ERR i pokazywany w logu (np. start z AC AIOCR.vbs innym Pythonem).
    """
    global _ALEX_VRAM_ERR
    _root = os.path.dirname(app_dir())
    dirs = [d for d in [os.environ.get("AIOCR_ALEX_DIR"), app_dir(), _root,
                        os.path.join(_root, "AC Alex")] if d]
    for d in dirs:
        if not os.path.isfile(os.path.join(d, "alex_vram.py")):
            continue
        if d not in sys.path:
            sys.path.insert(0, d)
        try:
            import alex_vram
            _ALEX_VRAM_ERR = ""
            return alex_vram
        except Exception as e:
            _ALEX_VRAM_ERR = f"import z {d}: {type(e).__name__}: {e}"[:200]
            return None
    _ALEX_VRAM_ERR = "nie znaleziono alex_vram.py (ustaw AIOCR_ALEX_DIR na folder AC Alex)"
    return None


def _try_call(fn, variants: list, kwvariants: list | None = None):
    """Pierwsze wywolanie, ktore nie rzuci wyjatkiem (sygnatury alex_vram moga sie roznic)."""
    for args in variants:
        try:
            return fn(*args)
        except Exception:
            continue
    for kw in (kwvariants or []):
        try:
            return fn(**kw)
        except Exception:
            continue
    return None


def vram_budget_gb(registry: dict | None = None) -> float:
    """Budzet VRAM z rejestru (alex_vram.budget_from_registry), zapasowo 15 GB."""
    v = _alex_vram()
    if v is None:
        return VRAM_BUDGET_FALLBACK_GB
    reg = registry if registry is not None else _try_call(v.load_registry, [()], [])
    got = _try_call(v.budget_from_registry, [(reg,), ()], [{"registry": reg}])
    try:
        return float(got) if got else VRAM_BUDGET_FALLBACK_GB
    except Exception:
        return VRAM_BUDGET_FALLBACK_GB


def vram_need_gb(vision_id: str, text_id: str, registry: dict | None = None) -> tuple[float, float]:
    """(vision_need_gb, text_need_gb) przez alex_vram.model_size_gb + estimate_need_gb.

    Konteksty: Vision 8192, tlumacz 16384 (jak run_aiocr_test.ps1). Brak modulu, brak modelu
    w rejestrze lub nieznana sygnatura -> (0.0, 0.0), czyli "nie wiadomo".
    """
    v = _alex_vram()
    if v is None or not vision_id or not text_id:
        return 0.0, 0.0
    try:
        reg = registry if registry is not None else v.load_registry()
        sizes = _try_call(v.sizes_from_ls, [(v.installed_models()), ()], []) or {}
        out = []
        for mid, ctx in ((vision_id, VISION_CTX), (text_id, TEXT_CTX)):
            size_gb = _try_call(v.model_size_gb, [(mid, sizes, reg), (mid, sizes), (mid,)],
                                [{"model_id": mid, "sizes": sizes, "registry": reg}])
            need = _try_call(v.estimate_need_gb, [(size_gb, ctx), (size_gb, ctx, None)],
                             [{"size_gb": size_gb, "context_length": ctx}])
            out.append(float(need) if need else 0.0)
        # v2.7.5 (9I): doliczamy rzutnik Vision — bez tego para AIOCR minala 'fits=True' przy braku VRAM.
        if out[0] > 0.0:
            out[0] += _vision_overhead_gb(vision_id)
        return out[0], out[1]
    except Exception:
        return 0.0, 0.0


def choose_mode(vision_need: float, text_need: float, budget_gb: float, tryb: str = "auto") -> str:
    """Decyzja o ukladzie modeli: "razem" (oba w VRAM) albo "po-kolei" (passy z przeladowaniem).

    "auto": razem, gdy oba modele zmieszcza sie w budzecie; w przeciwnym razie po-kolei.
    "razem"/"po-kolei": wymuszaja swoja wartosc. Brak danych (0.0) -> "razem" (dzisiejsza sciezka).
    """
    t = (tryb or "auto").strip().lower().replace("_", "-")
    if t == "razem":
        return "razem"
    if t == "po-kolei":
        return "po-kolei"
    try:
        vn, tn, bg = float(vision_need), float(text_need), float(budget_gb)
    except Exception:
        return "razem"
    if vn <= 0.0 or tn <= 0.0 or bg <= 0.0:
        return "razem"
    return "razem" if vn + tn <= bg else "po-kolei"


def _gb(x) -> str:
    """v2.7.4 (9H): liczba GB do tekstu uzasadnienia; brak danych -> '?'."""
    try:
        return f"{float(x):.1f}"
    except Exception:
        return "?"


def vram_justify(vision_id: str, text_id: str, budget_gb: float = 0.0) -> str:
    """v2.13.0 (8A): UZASADNIENIE wyboru trybu modeli — stan karty z aiocr_vram.stan() (bez alex_vram)."""
    st = _vram.stan()
    parts: list[str] = []
    if st.get("gpu_ok"):
        parts.append(
            f"GPU wolne {st['gpu_free_mib']} MiB / zajęte {st['gpu_used_mib']} MiB / "
            f"całość {st['gpu_total_mib']} MiB"
        )
    else:
        parts.append("GPU: nie wiadomo (brak nvidia-smi)")
    lms_m = st.get("lms_models")
    if lms_m is not None:
        parts.append("LM Studio: " + (", ".join(lms_m) if lms_m else "brak załadowanych"))
    else:
        parts.append("LM Studio: nie wiadomo")
    if st.get("litert_nasz"):
        parts.append(f"LiteRT (9380): aktywny (PID {st.get('litert_nasz_pid') or '?'})")
    if st.get("litert_obcy_9379"):
        parts.append("UWAGA: obcy serwer LiteRT na 9379 (AC Alex)")
    return "; ".join(parts)


# ===========================================================================
# 8B: ZESTAWY SILNIKÓW (aiocr_silniki.json)
# ===========================================================================
def engines_config_path() -> str:
    return os.path.join(app_dir(), "aiocr_silniki.json")


def load_engines_config(path: str | None = None) -> dict:
    """Wczytuje `aiocr_silniki.json`; w razie braku zwraca wbudowane wartości domyślne."""
    default = {
        "domyslny": "gemma12b",
        "zestawy": {
            "gemma12b": {
                "nazwa": "Qwen-VL + Gemma 12B (jak dotąd)",
                "oczy": DEFAULT_VISION_MODEL,
                "oczy_serwer": "lmstudio",
                "oczy_ctx": VISION_CTX,
                "tlumacz": DEFAULT_TRANSLATE_MODEL,
                "tlumacz_serwer": "lmstudio",
                "tlumacz_ctx": TEXT_CTX,
                "tlumacz_api_url": "",
                "obrazek": True,
                "tryb_modeli": "auto",
            },
            "gemma26b": {
                "nazwa": "Qwen-VL + Gemma 26B (szybki, po kolei)",
                "oczy": DEFAULT_VISION_MODEL,
                "oczy_serwer": "lmstudio",
                "oczy_ctx": VISION_CTX,
                "tlumacz": "gemma4-26b",
                "tlumacz_serwer": "litert",
                "tlumacz_api_url": "http://127.0.0.1:9380/v1",
                "port": 9380,
                "backend": "npu",
                "okno": 8192,
                "speculative": "off",
                "thinking": False,
                "min_free_mib": 13500,
                "first_timeout": 180,
                "obrazek": False,
                "tryb_modeli": "po-kolei",
            },
        },
    }
    p = path or engines_config_path()
    if not os.path.isfile(p):
        return default
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict) and isinstance(data.get("zestawy"), dict):
            return data
    except Exception:
        pass
    return default


def get_engine_profile(name: str | None = None, path: str | None = None) -> tuple[str, dict]:
    """Zwraca (nazwa_zestawu, słownik_ustawień) z `aiocr_silniki.json`."""
    data = load_engines_config(path)
    zestawy = data.get("zestawy") or {}
    key = str(name or data.get("domyslny") or "gemma12b").strip().lower()
    if key not in zestawy:
        key = str(data.get("domyslny") or "gemma12b")
    return key, dict(zestawy.get(key) or {})


def apply_engine_profile(cfg, path: str | None = None) -> tuple[str, dict]:
    """Stosuje wybrany zestaw silników (`cfg.silniki`) do obiektu konfiguracji `cfg`.

    Dla `gemma12b` zachowuje dotychczasowe zachowanie co do bajtu.
    Dla `gemma26b` wymusza tryb `po-kolei`, ustawia adres tłumacza na LiteRT (9380)
    oraz przekazuje profil sprzętowy do strażnika karty.
    """
    raw_name = getattr(cfg, "silniki", None)
    key, prof = get_engine_profile(raw_name, path=path)
    try:
        cfg.silniki = key
    except Exception:
        pass
    if key == "gemma26b" or str(prof.get("tlumacz_serwer", "")).lower() == "litert":
        if not getattr(cfg, "translate_model", "") or cfg.translate_model == DEFAULT_TRANSLATE_MODEL:
            cfg.translate_model = str(prof.get("tlumacz") or "gemma4-26b")
        if not getattr(cfg, "vision_model", ""):
            cfg.vision_model = str(prof.get("oczy") or DEFAULT_VISION_MODEL)
        cfg.translate_api_url = str(prof.get("tlumacz_api_url") or "http://127.0.0.1:9380/v1")
        cfg.tryb_modeli = "po-kolei"
        if not hasattr(cfg, "translate_send_image") or getattr(cfg, "translate_send_image", None) is None:
            cfg.translate_send_image = bool(prof.get("obrazek", False))
        cfg.translate_first_timeout = int(prof.get("first_timeout") or 180)
        cfg.translate_use_max_completion_tokens = True
        cfg._tlumacz_profil = {
            "serwer": "litert",
            "model": cfg.translate_model,
            "port": int(prof.get("port") or 9380),
            "backend": str(prof.get("backend") or "npu"),
            "ctx": int(prof.get("okno") or 8192),
            "speculative": str(getattr(cfg, "speculative", "") or prof.get("speculative") or "off"),
            "thinking": bool(prof.get("thinking", False)),
            "min_free_mib": int(prof.get("min_free_mib") or _vram.LITERT_26B_MIN_FREE_MIB),
        }
    else:
        if not hasattr(cfg, "translate_api_url"):
            cfg.translate_api_url = str(prof.get("tlumacz_api_url") or "")
        if not hasattr(cfg, "translate_send_image") or getattr(cfg, "translate_send_image", None) is None:
            cfg.translate_send_image = bool(prof.get("obrazek", True))
        if not hasattr(cfg, "translate_first_timeout"):
            cfg.translate_first_timeout = 180
        if not hasattr(cfg, "translate_use_max_completion_tokens"):
            cfg.translate_use_max_completion_tokens = False
        if not hasattr(cfg, "_tlumacz_profil"):
            cfg._tlumacz_profil = {
                "serwer": "lmstudio",
                "model": getattr(cfg, "translate_model", DEFAULT_TRANSLATE_MODEL),
                "ctx": int(prof.get("tlumacz_ctx") or TEXT_CTX),
            }
    return key, prof


# ===========================================================================
# 9F: PAMIEC ODCZYTOW — sciezka_obrazka -> {"lines": [...], "blocks": [...]}
# ===========================================================================
def read_cache_path(out_dir: str) -> str:
    return os.path.join(out_dir, "_odczyty.json")


def _file_sig(path: str) -> tuple[int | None, float | None]:
    if not path or not os.path.isfile(path):
        return None, None
    try:
        st = os.stat(path)
        return int(st.st_size), round(float(st.st_mtime), 3)
    except OSError:
        return None, None


def read_cache_entry(rec: dict, path: str = "", vision_model: str = "") -> dict:
    """Wpis passy ODCZYTU dla jednego obrazka (same teksty, boxy i metadane wznawiania — zero pikseli)."""
    lines: list = []
    blocks: list = []
    for b in rec.get("blocks") or []:
        bl = [{"box": list(l["box"]), "text": l.get("text", "")} for l in b.get("lines") or []]
        lines += bl
        blocks.append({"box": list(b.get("box") or []), "text": b.get("text", ""),
                       "vertical": bool(b.get("vertical")), "angled": bool(b.get("angled"))})
    # v2.7.3 (9G): surowe odczyty Vision w kolejnosci wycinkow (poziome, potem pionowe po 3, skosne po 2) —
    #              bez nich passy TLUMACZENIE/WPIS nie odtworza pick_vertical_reading ani wariantu 180 stopni.
    ent = {"lines": lines, "blocks": blocks, "texts": [str(t) for t in (rec.get("_texts") or [])],
           "n_norm": int(rec.get("_n_norm") or 0), "n_ang0": int(rec.get("_n_ang0") or 0),
           "rot_mode": str(rec.get("rot_mode") or "")}
    fsize, fmtime = _file_sig(path)
    if fsize is not None:
        ent["file_size"] = fsize
        ent["file_mtime"] = fmtime
    if vision_model:
        ent["vision_model"] = str(vision_model)
    return ent


def load_read_cache(path: str, files: list, vision_model: str = "", force_fresh: bool = False) -> dict:
    """Wczytaj pamiec odczytow i zwroc tylko aktualne wpisy dla plikow z listy `files`.

    v2.13.0 (8B pkt 6): wznawianie sprawdza plik, rozmiar, date zmiany i model Vision;
    `force_fresh=True` (`--od-nowa`) wymusza ponowny odczyt.
    """
    if force_fresh or not os.path.isfile(path):
        return {}
    try:
        data = json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    entries = data.get("entries") if isinstance(data.get("entries"), dict) else data
    out = {}
    for f in files:
        ent = entries.get(f) or entries.get(os.path.normcase(os.path.abspath(f))) or entries.get(os.path.basename(f))
        if not (isinstance(ent, dict) and isinstance(ent.get("lines"), list) and isinstance(ent.get("blocks"), list)):
            continue
        fsize, fmtime = _file_sig(f)
        if fsize is not None and ent.get("file_size") is not None and int(ent["file_size"]) != fsize:
            continue
        if fmtime is not None and ent.get("file_mtime") is not None and abs(float(ent["file_mtime"]) - fmtime) > 1.0:
            continue
        if vision_model and ent.get("vision_model") and str(ent["vision_model"]) != str(vision_model):
            continue
        out[f] = ent
    return out


def save_read_cache(path: str, entries: dict) -> bool:
    """Zapis atomowy: .tmp -> os.replace (przerwanie testu nie zostawia polowitego pliku)."""
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        payload = {"version": APP_VERSION, "saved": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                   "count": len(entries), "entries": entries}
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
        return True
    except Exception:
        return False


# ===========================================================================
# 9G: PASSA 2 — PRZEŁADOWANIE VRAM (Vision -> tlumacz) przez alex_vram.plan_load
# ===========================================================================
def _lms(args: list, timeout: int = 900) -> tuple[bool, str]:
    """Wywolanie `lms ...` dokladnie jak run_aiocr_test.ps1. Zwraca (ok, tresc)."""
    exe = shutil.which("lms")
    try:
        p = subprocess.run([exe] + args if exe else "lms " + " ".join(args),
                           capture_output=True, text=True, timeout=timeout, shell=exe is None)
        return p.returncode == 0, (p.stdout or p.stderr or "").strip()[:300]
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"


def vram_plan_text(text_id: str, registry: dict | None = None) -> dict | None:
    """Plan alex_vram dla targets=[text_id]: {unload, load, fits, need_gb, budget_gb} albo None.

    Dokladnie jak Get-VramPlan w run_aiocr_test.ps1 — bez recnego `lms unload --all`.
    """
    v = _alex_vram()
    if v is None or not text_id:
        return None
    try:
        reg = registry if registry is not None else v.load_registry()
        loaded = _try_call(v.loaded_models, [()], []) or []
        sizes = _try_call(v.sizes_from_ls, [(v.installed_models()), ()], []) or {}
        return _try_call(v.plan_load, [([text_id], loaded, sizes, reg), ([text_id], loaded, sizes)],
                         [{"targets": [text_id], "loaded": loaded, "sizes": sizes, "registry": reg}])
    except Exception:
        return None


def swap_to_text_model(text_id: str, ctx: int = TEXT_CTX, log=print,
                       vision_id: str = "", profil: dict | None = None) -> tuple[bool, str]:
    """v2.13.0 (8A): Passa 2 — zwolnij WYŁĄCZNIE oczy (Vision) i załaduj tłumacza przez aiocr_vram.

    Nie korzysta z `alex_vram`, nigdy nie używa `lms unload --all`, nie dotyka portu 9379.
    """
    # Jeśli model oczu nie był wcześniej zarejestrowany w _vram_nasze.json, ale jest podany i działa w LM Studio,
    # rejestrujemy go jako nasze oczy, żeby zwolnij("oczy") wyładowało wyłącznie ten konkretny model.
    nasze = _vram.wczytaj_nasze()
    if vision_id and not nasze.get("oczy"):
        loaded = _vram.lms_loaded_models()
        if loaded is not None:
            exact = next((m for m in loaded if _vram._model_matches(m, vision_id)), "")
            if exact:
                nasze["oczy"] = exact
                _vram.zapisz_nasze(nasze)
    res_free = _vram.zwolnij("oczy", log=log)
    if not res_free.get("ok"):
        return False, "nie udało się zwolnić modelu oczu: " + "; ".join(res_free.get("errors") or [])

    prof = dict(profil) if isinstance(profil, dict) else {"serwer": "lmstudio", "model": text_id, "ctx": ctx}
    if not prof.get("model"):
        prof["model"] = text_id
    if prof.get("serwer", "lmstudio") == "lmstudio" and not prof.get("ctx"):
        prof["ctx"] = ctx
    ok_load, msg_load = _vram.zaladuj_tlumacza(prof, log=log)
    if not ok_load:
        return False, msg_load
    free_txt = res_free.get("message") or ""
    return True, f"{free_txt} | {msg_load}".strip(" |")


def _save_trans_cache(cache_path: str, cache_key: str, cache: dict) -> None:
    """Zapis pamieci tlumaczen (jak w run, bez wyjatkow na zewnatrz)."""
    try:
        allc = {}
        if os.path.isfile(cache_path):
            allc = json.load(open(cache_path, encoding="utf-8"))
        allc[cache_key] = cache
        json.dump(allc, open(cache_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception:
        pass


def _run_po_kolei(files: list, cfg, ai, fonts: dict, glossary: dict, cache: dict, out_dir: str,
                  cache_path: str, cache_key: str, rcache_path: str, rcache: dict, rep_dir: str,
                  log=print, progress=None, stop=None, warn: list | None = None,
                  phase_stats: dict | None = None) -> list | None:
    """v2.7.3 (9G) + v2.13.0 (8A/8B): tryb "po-kolei" — 4 passy z wznawianiem i strażnikiem karty.

    (1) ODCZYT obrazków brakujących w `_odczyty.json` modelem Vision;
    (2) wyładowanie Vision i załadowanie tłumacza przez `aiocr_vram`;
    (3) tłumaczenie WSZYSTKIEGO z pamięci odczytów (Vision w tej passie niedostępny);
    (4) wpisywanie napisów w ramki (bez modeli).
    """
    tlumacz_profil = getattr(cfg, "_tlumacz_profil", None)
    is_litert = isinstance(tlumacz_profil, dict) and str(tlumacz_profil.get("serwer", "")).lower() == "litert"
    min_free: list[int] = []

    def _sample_vram() -> None:
        fm = _vram.gpu_memory_mib()[0]
        if fm is not None:
            min_free.append(fm)
        if ai is not None and getattr(ai, "min_free_vram_mib", None) is not None:
            min_free.append(int(ai.min_free_vram_mib))

    # --- PASSA 1/4: ODCZYT (Vision) ---
    t_read_0 = time.time()
    to_read = [p for p in files if p not in rcache]
    log(f"\n=== PASSA 1/4 ODCZYT — {len(to_read)} do odczytu ({len(files) - len(to_read)} z pamięci odczytów) ===")
    if to_read and (is_litert or getattr(cfg, "auto_manage_vram", False)):
        ok_eye, msg_eye = _vram.zaladuj_oczy(getattr(cfg, "vision_model", DEFAULT_VISION_MODEL), VISION_CTX, log=log)
        if not ok_eye:
            log(f"⚠️ VRAM (oczy): {msg_eye}")
    fuse_pk = VisionFuse(ai)
    audits_map: dict[str, dict] = {}
    for n, path in enumerate(files, 1):
        if stop is not None and stop.is_set():
            log("⏹ Zatrzymano w passie ODCZYT.")
            break
        if path in rcache:
            log(f"[{n}/{len(files)}] {os.path.basename(path)} — z pamięci odczytów")
            if progress:
                progress(int(25 * n / max(1, len(files))))
            continue
        log(f"[{n}/{len(files)}] {os.path.basename(path)}")
        before_vision = fuse_pk.snapshot()
        if ai is not None:
            ai.begin_image()
        try:
            rec, _ = process_image(path, ai, cfg, fonts, glossary, cache, log, phase="read")
            if rec.get("audit"):
                audits_map[path] = rec["audit"]
            rcache[path] = read_cache_entry(rec, path=path, vision_model=getattr(cfg, "vision_model", ""))
            save_read_cache(rcache_path, rcache)
        except Exception as e:
            log(f"   ❌ {type(e).__name__}: {e}")
        fuse_pk.check(before_vision)
        if progress:
            progress(int(25 * n / max(1, len(files))))
    t_read_s = time.time() - t_read_0
    _sample_vram()
    log(f"=== PASSA 1/4 KONIEC: {len(rcache)}/{len(files)} obrazkow, "
        f"{sum(len(e.get('texts') or []) for e in rcache.values())} odczytow, {t_read_s:.1f} s ===")
    if stop is not None and stop.is_set():
        return []

    # --- PASSA 2/4: PRZEŁADOWANIE VRAM (Vision -> tlumacz) ---
    t_swap_0 = time.time()
    log(f"\n=== PASSA 2/4 PRZEŁADOWANIE VRAM — Vision -> {cfg.translate_model} ===")
    ok, why = swap_to_text_model(
        cfg.translate_model,
        TEXT_CTX,
        log=log,
        vision_id=getattr(cfg, "vision_model", ""),
        profil=tlumacz_profil,
    )
    t_swap_s = time.time() - t_swap_0
    _sample_vram()
    if not ok:
        if is_litert:
            # v2.13.0 (8A pkt 5): przy 26B (LiteRT) NIE wracamy do trybu 'razem' — oba modele nie zmieszczą się naraz.
            # Odczyty są już bezpiecznie zapisane w _odczyty.json.
            msg = f"Nie udało się uruchomić tłumacza ({cfg.translate_model}): {why}. Odczyty zapisano w {rcache_path}."
            log(f"❌ {msg}")
            raise VramError(msg)
        if warn is not None:
            warn.append(f"tryb 'po-kolei' niemozliwy ({why}) — powrot do trybu 'razem'")
        log(f"⚠️ VRAM: {why} — wracam do trybu 'razem' (test nie jest przerywany)")
        return None
    log(f"=== PASSA 2/4 KONIEC: {why}, {t_swap_s:.1f} s ===")

    # --- PASSA 3/4: TLUMACZENIE (z pamieci odczytow, Vision niedostepny) ---
    t_trans_0 = time.time()
    log(f"\n=== PASSA 3/4 TLUMACZENIE — {len(files)} obrazkow, pamiec odczytow ===")
    for n, path in enumerate(files, 1):
        if stop is not None and stop.is_set():
            log("⏹ Zatrzymano w passie TLUMACZENIE.")
            break
        log(f"[{n}/{len(files)}] {os.path.basename(path)}")
        try:
            process_image(path, ai, cfg, fonts, glossary, cache, log, phase="translate",
                          rcache=rcache, audit_override=audits_map.get(path))
        except Exception as e:
            log(f"   ❌ {type(e).__name__}: {e}")
        _save_trans_cache(cache_path, cache_key, cache)
        _sample_vram()
        if progress:
            progress(int(25 + 25 * n / max(1, len(files))))
    t_trans_s = time.time() - t_trans_0
    log(f"=== PASSA 3/4 KONIEC: {len(files)} obrazkow, {len(cache)} napisow w pamieci tlumaczen, "
        f"{t_trans_s:.1f} s ===")

    # --- PASSA 4/4: WPIS (bez modelow) ---
    t_write_0 = time.time()
    log(f"\n=== PASSA 4/4 WPIS — {len(files)} obrazkow, bez modelow ===")
    results: list = []
    for n, path in enumerate(files, 1):
        if stop is not None and stop.is_set():
            log("⏹ Zatrzymano w passie WPIS.")
            break
        log(f"[{n}/{len(files)}] {os.path.basename(path)}")
        try:
            rec, out_img = process_image(path, None, cfg, fonts, glossary, cache, log,
                                         phase="write", rcache=rcache, audit_override=audits_map.get(path))
        except Exception as e:
            rec, out_img = {"file": os.path.basename(path), "blocks": [],
                            "error": f"{type(e).__name__}: {e}", "out": ""}, None
            log(f"   ❌ {rec['error']}")
        base = os.path.splitext(rec["file"])[0]
        if out_img is not None:
            src_img = _open_rgb(path)
            draw_overlay(src_img, rec, os.path.join(rep_dir, base + "_ramki.jpg"))
            rec["thumb_in"] = base + "_ramki.jpg"
            changed = any(b["status"] == "przetłumaczono" for b in rec["blocks"])
            if changed:
                dest = os.path.join(out_dir, rec["file"])
                fmt_img = out_img
                if dest.lower().endswith((".jpg", ".jpeg")):
                    fmt_img.save(dest, quality=95)
                else:
                    fmt_img.save(dest)
                rec["out"] = dest
                th = out_img.copy(); th.thumbnail((1400, 1400))
                th.save(os.path.join(rep_dir, base + "_po.jpg"), quality=88)
                rec["thumb_out"] = base + "_po.jpg"
                okc = sum(1 for b in rec["blocks"] if b["status"] == "przetłumaczono")
                log(f"   4) ✅ wpisano {okc} napisów → {rec['file']}")
            else:
                log("   ℹ️ brak napisów do tłumaczenia — plik bez zmian")
        for b in rec["blocks"]:
            b["lines"] = [{"box": l["box"], "text": l.get("text", "")} for l in b["lines"]]
        results.append(rec)
        if progress:
            progress(int(50 + 50 * n / max(1, len(files))))
    t_write_s = time.time() - t_write_0
    log(f"=== PASSA 4/4 KONIEC: {len(results)}/{len(files)} obrazkow, "
        f"{sum(1 for r in results for b in r['blocks'] if b['status'] == 'przetłumaczono')} napisow, "
        f"{t_write_s:.1f} s ===")
    if isinstance(phase_stats, dict):
        phase_stats.update({
            "odczyt_s": round(t_read_s, 2),
            "przelaczenie_s": round(t_swap_s, 2),
            "tlumaczenie_s": round(t_trans_s, 2),
            "wpis_s": round(t_write_s, 2),
            "min_free_vram_mib": min(min_free) if min_free else None,
        })
    return results


def run(cfg, ai: AI | None = None, log=print, progress=None, stop=None) -> dict:
    started = datetime.now()
    log_cb, log_files = log, []

    def log(msg: str = "") -> None:  # v2.1: każdy wpis także do pliku (logs\ i folder raportu), jak w Aquarius Codex Pro
        log_cb(msg)
        stamp = datetime.now().strftime("%H:%M:%S")
        for lf in log_files:
            try:
                with open(lf, "a", encoding="utf-8") as f:
                    for line in str(msg).splitlines() or [""]:
                        f.write(f"[{stamp}] {line}\n")
            except Exception:
                pass

    files = []
    for src in cfg.input:
        if os.path.isdir(src):
            files += sorted(f for f in glob.glob(os.path.join(src, "*")) if f.lower().endswith(IMG_EXT))
        elif src.lower().endswith(IMG_EXT) and os.path.isfile(src):
            files.append(src)
    if cfg.limit:
        files = files[:cfg.limit]
    out_dir = cfg.out or os.path.join(os.path.dirname(files[0]) if files else ".", "_aiocr_" + cfg.target_lang)
    rep_dir = os.path.join(out_dir, "_raport_" + started.strftime("%Y-%m-%d_%H-%M-%S"))
    os.makedirs(rep_dir, exist_ok=True)
    src_name = os.path.basename(os.path.normpath(cfg.input[0])) if cfg.input else "obrazki"
    try:
        os.makedirs(os.path.join(app_dir(), "logs"), exist_ok=True)
        safe = re.sub(r"[^\w .-]+", "_", src_name)[:80]
        log_files.append(os.path.join(app_dir(), "logs", f"{started.strftime('%Y-%m-%d_%H-%M-%S')}_AIOCR_"
                                      f"{safe}_{cfg.target_lang.upper()}.txt"))
    except Exception:
        pass
    log_files.append(os.path.join(rep_dir, "aiocr_log.txt"))
    silniki_key, _silniki_prof = apply_engine_profile(cfg)
    rcache_path = read_cache_path(out_dir)
    rcache = load_read_cache(
        rcache_path,
        files,
        vision_model=getattr(cfg, "vision_model", ""),
        force_fresh=bool(getattr(cfg, "od_nowa", False)),
    )
    if ai is None and not cfg.dry_run:
        ai = AI(
            cfg.api_url,
            cfg.vision_model,
            cfg.translate_model,
            cfg.api_key,
            cfg.timeout,
            translate_api_url=str(getattr(cfg, "translate_api_url", "") or ""),
            translate_send_image=bool(getattr(cfg, "translate_send_image", True)),
            translate_first_timeout=int(getattr(cfg, "translate_first_timeout", 180) or 180),
            translate_use_max_completion_tokens=bool(getattr(cfg, "translate_use_max_completion_tokens", False)),
        )
    # v2.7.5 (9I): BEZPIECZNIK VISION — model nie odpowiadajacy nie moze 'zjesc' calego przebiegu.
    #              Pierwszy blad Vision na ilustracje idzie do logu (ai.log), dwa takie obrazki => przerwanie.
    _skip_vision_probe = (
        bool(getattr(cfg, "translate_api_url", ""))
        and str(getattr(cfg, "tryb_modeli", "")).lower() == "po-kolei"
        and len(files) > 0
        and all(p in rcache for p in files)
    )
    if ai is not None:
        ai.log = log
        # v2.7.6: przy starcie sprawdz polaczenie (GET /v1/models, 5 s) i w razie bledu przejdz po default_server_urls.
        if not cfg.dry_run and not _skip_vision_probe and hasattr(ai, "resolve_server"):
            try:
                resolved_url = ai.resolve_server(log=log)
                try:
                    cfg.api_url = resolved_url
                except Exception:
                    pass
            except VisionUnavailable as e:
                log(f"❌ {e}")
                raise
    fuse = VisionFuse(ai)
    fonts = font_candidates()
    glossary = load_glossary(cfg.glossary)
    cache_path = os.path.join(out_dir, "aiocr_pamiec_tlumaczen.json")
    # v2.4.13 (D4): klucz zawiera WERSJĘ i MODEL tłumacza — wcześniej „pl@2.1” na stałe, więc pamięć
    #               po zmianie modelu/wersji milczała i raporty myliły przyczynę różnic między przebiegami.
    cache_key = f"{cfg.target_lang}@{APP_VERSION}:{cfg.translate_model}"
    cache = {}
    if os.path.isfile(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as f:
                cache = json.load(f).get(cache_key, {})
        except Exception:
            cache = {}
    # v2.7.2 (9F): DECYZJA VRAM — same liczby do logu; rozgałęzienie pętli przyjdzie w 9G.
    tryb_modeli = str(getattr(cfg, "tryb_modeli", "auto") or "auto")
    v_need, t_need = vram_need_gb(cfg.vision_model, cfg.translate_model)
    budget = vram_budget_gb()
    mode = choose_mode(v_need, t_need, budget, tryb_modeli)
    why = vram_justify(cfg.vision_model, cfg.translate_model, budget)  # v2.7.4 (9H)
    log(f"VRAM: tryb '{mode}' (zadany '{tryb_modeli}', silniki '{silniki_key}')")
    log(f"VRAM: stan — {why}")
    t_url_lbl = getattr(cfg, "translate_api_url", "") or cfg.api_url
    log(f"{APP_NAME} v{APP_VERSION}\nOdczyt: {cfg.vision_model} @ {cfg.api_url} · "
        f"tłumacz: {cfg.translate_model} @ {t_url_lbl}\n"
        f"Ilustracji: {len(files)} → {out_dir}" + ("  [TYLKO WYKRYWANIE]" if cfg.dry_run else ""))
    # v2.7.3 (9G): tryb "po-kolei" = 4 passy; gdy passy 2 nie da sie wykonac -> dzisiejsza sciezka "razem".
    results: list = []
    warnings: list = []
    phase_stats: dict = {}
    done_po_kolei = False
    _run_failed = False
    try:
        if mode == "po-kolei" and not cfg.dry_run:
            got = _run_po_kolei(files, cfg, ai, fonts, glossary, cache, out_dir, cache_path, cache_key,
                                rcache_path, rcache, rep_dir, log, progress, stop, warn=warnings,
                                phase_stats=phase_stats)
            if got is None:
                if not warnings:
                    warnings.append("tryb 'po-kolei' przerwany — powrot do trybu 'razem'")
                mode = "razem"
            else:
                results = got
                done_po_kolei = True
        for w in warnings:
            log(f"⚠️ {w}")
        seen_stems: dict[str, int] = {}
        seen_files: dict[str, int] = {}
        for n, path in enumerate([] if done_po_kolei else files, 1):
            if stop is not None and stop.is_set():
                log("⏹ Zatrzymano.")
                break
            log(f"[{n}/{len(files)}] {os.path.basename(path)}")
            # v2.7.5 (9I): BEZPIECZNIK VISION — stan licznikow przed ilustracja, kontrola PO niej.
            #              fuse.check() jest poza try/except ponizej, wiec VisionUnavailable przebiega do testu.
            before_vision = fuse.snapshot()
            if ai is not None:
                ai.begin_image()
            try:
                rec, out_img = process_image(path, None if cfg.dry_run else ai, cfg, fonts, glossary, cache, log)
            except Exception as e:
                rec, out_img = {"file": os.path.basename(path), "blocks": [], "error": f"{type(e).__name__}: {e}", "out": ""}, None
                log(f"   ❌ {rec['error']}")
            fuse.check(before_vision)  # v2.7.5 (9I): 2 ilustracje z samymi wyjatkami Vision => przerwanie przebiegu
            # v2.7.2 (9F): PAMIEC ODCZYTU — wpis dla tego obrazka, zapis atomowy po kazdym pliku,
            #              zeby przerwanie testu nie skasowalo juz zrobionej passy ODCZYTU.
            if not cfg.dry_run:
                rcache[path] = read_cache_entry(rec, path=path, vision_model=getattr(cfg, "vision_model", ""))
                save_read_cache(rcache_path, rcache)
            # v2.8.0: unikalna nazwa pliku i miniatur, gdy w kilku źródłach --input powtarza się rdzeń nazwy
            orig_fname = rec["file"]
            stem0, ext0 = os.path.splitext(orig_fname)
            f_cnt = seen_files.get(orig_fname.lower(), 0)
            seen_files[orig_fname.lower()] = f_cnt + 1
            out_fname = f"{stem0}_{f_cnt + 1}{ext0}" if f_cnt else orig_fname
            s_cnt = seen_stems.get(stem0.lower(), 0)
            seen_stems[stem0.lower()] = s_cnt + 1
            base = f"{stem0}_{s_cnt + 1}" if s_cnt else stem0
            if out_img is not None:
                src_img = _open_rgb(path)
                draw_overlay(src_img, rec, os.path.join(rep_dir, base + "_ramki.jpg"))
                rec["thumb_in"] = base + "_ramki.jpg"
                changed = any(b["status"] == "przetłumaczono" for b in rec["blocks"])
                if changed and not cfg.dry_run:
                    dest = os.path.join(out_dir, out_fname)
                    fmt_img = out_img
                    if dest.lower().endswith((".jpg", ".jpeg")):
                        fmt_img.save(dest, quality=95)
                    else:
                        fmt_img.save(dest)
                    rec["out"] = dest
                    th = out_img.copy(); th.thumbnail((1400, 1400)); th.save(os.path.join(rep_dir, base + "_po.jpg"), quality=88)
                    rec["thumb_out"] = base + "_po.jpg"
                    ok = sum(1 for b in rec["blocks"] if b["status"] == "przetłumaczono")
                    log(f"   4) ✅ wpisano {ok} napisów → {out_fname}")
                elif not cfg.dry_run:
                    log("   ℹ️ brak napisów do tłumaczenia — plik bez zmian")
            for b in rec["blocks"]:  # do JSON bez składowych pikselowych
                b["lines"] = [{"box": l["box"], "text": l.get("text", "")} for l in b["lines"]]
            results.append(rec)
            if progress:
                progress(int(100 * n / max(1, len(files))))
            if not cfg.dry_run:
                try:
                    allc = {}
                    if os.path.isfile(cache_path):
                        with open(cache_path, encoding="utf-8") as f:
                            allc = json.load(f)
                    allc[cache_key] = cache
                    tmp_cache = cache_path + ".tmp"
                    with open(tmp_cache, "w", encoding="utf-8") as f:
                        json.dump(allc, f, ensure_ascii=False, indent=1)
                    os.replace(tmp_cache, cache_path)
                except Exception:
                    pass
    except BaseException:
        _run_failed = True
        raise
    finally:
        # v2.13.0 (8A): każdy przebieg zwalnia NASZE modele z karty w finally (także po błędzie/przerwaniu).
        if not cfg.dry_run:
            _should_free = _run_failed or (stop is not None and stop.is_set()) or bool(getattr(cfg, "zwolnij_po", True))
            if _should_free:
                _nasze = _vram.wczytaj_nasze()
                if _nasze.get("oczy") or _nasze.get("tlumacz_lms") or _nasze.get("litert"):
                    try:
                        _vram.zwolnij("wszystko", log=log)
                    except Exception:
                        pass
    # v2.10.1 (5B): zapis wszystkich audytów przebiegu do <katalog wyników>\audyt_obrazkow.json
    audits = [r["audit"] for r in results if r.get("audit")]
    audit_path = os.path.join(out_dir, "audyt_obrazkow.json")
    try:
        with open(audit_path, "w", encoding="utf-8") as af:
            json.dump({
                "version": APP_VERSION,
                "jakosc": str(getattr(cfg, "jakosc", "wylacz") or "wylacz"),
                "saved": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "obrazki": audits,
            }, af, ensure_ascii=False, indent=2)
    except Exception:
        pass
    summary = {"images": len(results), "changed": sum(1 for r in results if r.get("out")),
               "blocks": sum(len(r["blocks"]) for r in results),
               "translated": sum(1 for r in results for b in r["blocks"] if b["status"] == "przetłumaczono"),
               "seconds": (datetime.now() - started).total_seconds(),
               # v2.7.3 (9G): uklad modelow i ostrzezenia — trafiaja do podsumowania testu przez test_aiocr_run.py
               "tryb_modeli": mode, "tryb_uzasadnienie": why, "warnings": list(warnings),
               "silniki": silniki_key,
               "jakosc": str(getattr(cfg, "jakosc", "wylacz") or "wylacz"),
               "audit_path": audit_path,
               "fazy": dict(phase_stats)}
    meta = {"app": APP_NAME, "version": APP_VERSION, "vision_model": cfg.vision_model,
            "translate_model": cfg.translate_model, "target_lang": cfg.target_lang,
            "silniki": silniki_key,
            "started": started.strftime("%Y-%m-%d %H:%M:%S"), "summary": summary,
            "warnings": list(warnings)}
    with open(os.path.join(rep_dir, "wyniki.json"), "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "results": results}, f, ensure_ascii=False, indent=1, default=str)
    rep = write_report(rep_dir, results, meta)
    fazy_txt = ""
    if phase_stats:
        mf = phase_stats.get("min_free_vram_mib")
        mf_s = f"{mf} MiB" if mf is not None else "nie wiadomo"
        fazy_txt = (
            f"\nCzasy faz: odczyt {phase_stats.get('odczyt_s', 0):.1f} s · "
            f"przełączenie {phase_stats.get('przelaczenie_s', 0):.1f} s · "
            f"tłumaczenie {phase_stats.get('tlumaczenie_s', 0):.1f} s · "
            f"wpis {phase_stats.get('wpis_s', 0):.1f} s · najmniej wolnego VRAM: {mf_s}"
        )
    log(f"\n✅ Zakończono: zmienionych ilustracji {summary['changed']}/{summary['images']}, "
        f"napisów {summary['translated']}/{summary['blocks']} ({summary['seconds']:.0f} s){fazy_txt}\nRaport: {rep}")
    return {"out_dir": out_dir, "report": rep, "summary": summary, "audit": audit_path}



def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=f"{APP_NAME} — tłumaczenie napisów na ilustracjach.")
    ap.add_argument("--input", action="append", default=[], help="Folder z obrazkami albo plik (można kilka razy).")
    ap.add_argument("--out", default="", help="Folder wynikowy (domyślnie <folder>/_aiocr_<język>).")
    ap.add_argument("--api-url", default=DEFAULT_API_URL)
    ap.add_argument("--vision-model", default=DEFAULT_VISION_MODEL, help="Model do odczytu napisów (Qwen3-VL).")
    ap.add_argument("--translate-model", default=DEFAULT_TRANSLATE_MODEL, help="Model tłumacza (Gemma 4).")
    ap.add_argument("--api-key", default=os.environ.get("AQUARIUS_AIOCR_API_KEY", ""))
    ap.add_argument("--target-lang", default="pl")
    ap.add_argument("--context", default="chemistry textbook", help="Dziedzina książki (kontekst dla tłumacza).")
    ap.add_argument("--glossary", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "aiocr_glosariusz.txt"))
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--limit", type=int, default=0, help="Tylko N pierwszych obrazków.")
    ap.add_argument("--dry-run", action="store_true", help="Tylko wykrywanie ramek (bez AI) — raport z ramkami.")
    ap.add_argument("--detector", choices=("hybrid", "pixel"), default="hybrid",
                    help="Detektor tekstu: hybrid = DBNet ONNX + piksele (domyślnie), pixel = tylko piksele.")
    ap.add_argument("--silniki", choices=("gemma12b", "gemma26b"), default="gemma12b",
                    help="Zestaw silników z aiocr_silniki.json: gemma12b (domyślny) albo gemma26b (LiteRT 9380).")
    ap.add_argument("--od-nowa", action="store_true",
                    help="Wymuś ponowny odczyt Vision (pomiń zapisane odczyty w _odczyty.json).")
    # v2.7.3 (9G): uklad modelow w VRAM — auto = decyzja z vram_need_gb/choose_mode.
    ap.add_argument("--tryb-modeli", choices=("auto", "razem", "po-kolei"), default="auto",
                    help="Układ modeli: auto (decyzja z VRAM), razem (dzisiejsza ścieżka), po-kolei (4 passy).")
    # v2.10.1 (5B): poprawa jakości przed detekcją (domyślnie wylacz — tylko zapis audytu obrazków).
    ap.add_argument("--jakosc", choices=("wylacz", "auto", "zawsze"), default="wylacz",
                    help="Poprawa jakości przed detekcją: wylacz (domyślnie, tylko audyt), auto (wg audytu), zawsze.")
    return ap





if __name__ == "__main__":
    a = build_parser().parse_args()
    if not a.input:
        print("Podaj --input (folder z obrazkami).")
        sys.exit(2)
    try:
        run(a)
    except (VisionUnavailable, VramError) as e:
        print(f"❌ {e}")
        sys.exit(2)
