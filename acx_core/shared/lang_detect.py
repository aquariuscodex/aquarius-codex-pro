"""Shared script/language detection, thresholds and citation heuristics for 29 languages."""

from __future__ import annotations

import re

_SCRIPT_CHAR_RES = {
    "cjk_zh": re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]"),
    "cjk_ja": re.compile(r"[\u3040-\u30ff\u31f0-\u31ff\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]"),
    "cjk_ko": re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f\u4e00-\u9fff]"),
    "cjk": re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]"),
    "cyrillic": re.compile(r"[\u0400-\u052f]"),
    "arabic": re.compile(r"[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufeff]"),
    "hebrew": re.compile(r"[\u0590-\u05ff]"),
    "greek": re.compile(r"[\u0370-\u03ff\u1f00-\u1fff]"),
    "thai": re.compile(r"[\u0e00-\u0e7f]"),
    "devanagari": re.compile(r"[\u0900-\u097f]"),
    "latin": re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż\u0100-\u024f\u1e00-\u1eff]"),
}
_LETTER_ANY_RE = re.compile(r"[^\W\d_]")
_SENT_END_EXT_RE = re.compile(r'[.!?…"”»。！？．」』》】）״।॥؟۔ฯๆ]\s*$')
_CONT_END_EXT_RE = re.compile(r'[.!?…:;,"”»\)\]\-–—。！？．、：；」』》】）״।॥؟؛۔ฯๆ]\s*$')

_LANG_TO_SCRIPT_CODE = {
    "zh": ("zh", "cjk", "cjk_zh", False),
    "zh-cn": ("zh", "cjk", "cjk_zh", False),
    "zh-tw": ("zh", "cjk", "cjk_zh", False),
    "zh-hans": ("zh", "cjk", "cjk_zh", False),
    "zh-hant": ("zh", "cjk", "cjk_zh", False),
    "chinese": ("zh", "cjk", "cjk_zh", False),
    "ja": ("ja", "cjk", "cjk_ja", False),
    "jp": ("ja", "cjk", "cjk_ja", False),
    "japanese": ("ja", "cjk", "cjk_ja", False),
    "ko": ("ko", "cjk", "cjk_ko", False),
    "kr": ("ko", "cjk", "cjk_ko", False),
    "korean": ("ko", "cjk", "cjk_ko", False),
    "ru": ("ru", "cyrillic", "cyrillic", False),
    "russian": ("ru", "cyrillic", "cyrillic", False),
    "uk": ("uk", "cyrillic", "cyrillic", False),
    "ukrainian": ("uk", "cyrillic", "cyrillic", False),
    "bg": ("bg", "cyrillic", "cyrillic", False),
    "bulgarian": ("bg", "cyrillic", "cyrillic", False),
    "sr": ("sr", "cyrillic", "cyrillic", False),
    "serbian": ("sr", "cyrillic", "cyrillic", False),
    "mk": ("mk", "cyrillic", "cyrillic", False),
    "be": ("be", "cyrillic", "cyrillic", False),
    "kk": ("kk", "cyrillic", "cyrillic", False),
    "mn": ("mn", "cyrillic", "cyrillic", False),
    "ar": ("ar", "arabic", "arabic", True),
    "arabic": ("ar", "arabic", "arabic", True),
    "fa": ("fa", "arabic", "arabic", True),
    "persian": ("fa", "arabic", "arabic", True),
    "ur": ("ur", "arabic", "arabic", True),
    "urdu": ("ur", "arabic", "arabic", True),
    "he": ("he", "hebrew", "hebrew", True),
    "iw": ("he", "hebrew", "hebrew", True),
    "hebrew": ("he", "hebrew", "hebrew", True),
    "el": ("el", "greek", "greek", False),
    "greek": ("el", "greek", "greek", False),
    "th": ("th", "thai", "thai", False),
    "thai": ("th", "thai", "thai", False),
    "hi": ("hi", "devanagari", "devanagari", False),
    "hindi": ("hi", "devanagari", "devanagari", False),
}

_LANG_STOPWORDS = {
    "pl": {"nie", "się", "jest", "że", "jak", "ale", "tylko", "przez", "jego", "jej", "tym", "tego", "który", "która", "będzie", "może", "już", "gdy", "oraz", "dla"},
    "en": {"the", "and", "that", "with", "for", "this", "from", "have", "were", "their", "which", "would", "there", "about", "into"},
    "pt": {"que", "não", "para", "com", "uma", "por", "mais", "como", "mas", "dos", "das", "pelo", "pela", "seu", "sua", "entre", "ainda"},
}

_CITATION_SIGNAL_RES = [
    re.compile(r"\b(?:1[5-9]|20)\d{2}\b"),
    re.compile(r"\b(?:Press|Publishing|Publications?|Publishers?|Ltd|Inc|Co\.|Company|University|Verlag|Uitgewers|Books|Editora|Edições|Review|Journal|Magazine)\b"),
    re.compile(r"\b(?:op\.?\s?cit|Ibid|ibidem|Tamże|tamże|loc\.?\s?cit|vol\.|tom\.|s\.\s?\d|pp?\.\s?\d|k\.\s?\d|fol\.?\s?\d|rkps\.?\s?\d)", re.IGNORECASE),
    re.compile(r"^\s*(?:\[\d{1,4}\]|\d{1,4}[.)]\s)"),
    re.compile(r"(?:^|[\s,;(])(?:[A-Z]\.\s?){1,3}[A-Z][a-zà-ÿ'’-]+,"),
    re.compile(r"https?://|www\.", re.IGNORECASE),
    re.compile(r"(?:^|[\s,(])(?:red|wyd|ed|eds|tłum|trans|oprac)\.(?=[\s,;)]|$)", re.IGNORECASE),
    re.compile(r"\bCo\.(?=[\s,;)]|$)"),
    re.compile(r"\b1[5-9]\d{2}\s*[-–]\s*(?:1[5-9]|20)?\d{2}\b"),
]


def detect_target_lang_from_folder(folder_name: str) -> str:
    """Extracts 2-letter target language suffix from backup folder name (defaults to 'pl')."""
    m = re.search(r"_([A-Za-z]{2})$", (folder_name or "").strip())
    return m.group(1).lower() if m else "pl"


def get_script_profile(target_lang: str) -> dict:
    """Returns script profile for 29 languages (CJK, Cyrillic, RTL, Thai, Devanagari, Greek, Latin)."""
    raw = (target_lang or "").strip().lower().replace("_", "-")
    hit = _LANG_TO_SCRIPT_CODE.get(raw)
    if hit is None:
        for key, val in _LANG_TO_SCRIPT_CODE.items():
            if len(key) >= 4 and key in raw:
                hit = val
                break
    if hit is None and "-" in raw:
        hit = _LANG_TO_SCRIPT_CODE.get(raw.split("-", 1)[0])
    if hit is None:
        code = "pl" if (raw == "pl" or "polish" in raw) else (raw.split("-", 1)[0] if raw else "latin")
        return {
            "code": code,
            "script": "latin",
            "char_re": _SCRIPT_CHAR_RES["latin"],
            "is_cjk": False,
            "is_non_latin": False,
            "is_rtl": False,
        }
    code, script, re_key, is_rtl = hit
    return {
        "code": code,
        "script": script,
        "char_re": _SCRIPT_CHAR_RES[re_key],
        "is_cjk": script == "cjk",
        "is_non_latin": script != "latin",
        "is_rtl": is_rtl,
    }


def detect_text_script_share(text: str, target_lang: str) -> float:
    """Share (0.0–1.0) of characters belonging to the target language's script among all letters."""
    if not text:
        return 0.0
    total_letters = len(_LETTER_ANY_RE.findall(text))
    if total_letters == 0:
        return 0.0
    prof = get_script_profile(target_lang)
    hits = len(prof["char_re"].findall(text))
    return hits / total_letters


def detect_dominant_script(text: str) -> str:
    """Detects dominant script of source text (cjk / cyrillic / arabic / hebrew / greek / thai / devanagari / latin)."""
    if not text:
        return "latin"
    sample = text[:6000]
    total_letters = len(_LETTER_ANY_RE.findall(sample))
    if total_letters < 10:
        return "latin"
    for name in ("cjk", "cyrillic", "arabic", "hebrew", "greek", "thai", "devanagari"):
        if len(_SCRIPT_CHAR_RES[name].findall(sample)) / total_letters >= 0.30:
            return name
    return "latin"


def get_length_thresholds(src_text: str, target_lang: str, src_len: int) -> dict:
    """Volume and SSE thresholds calibrated for the source<->target script pair."""
    src_script = detect_dominant_script(src_text)
    tgt_prof = get_script_profile(target_lang)
    if tgt_prof["is_cjk"] and src_script != "cjk":
        return {
            "crit_min": 0.14 if src_len < 600 else 0.16,
            "warn_min": 0.20 if src_len < 600 else 0.22,
            "low_vol": 0.24,
            "full_vol": 0.25,
            "warn_max": 1.40,
            "crit_max": 3.0,
            "plan_b_min": 0.06,
            "sse_mult": 2.6,
        }
    if src_script == "cjk" and not tgt_prof["is_cjk"]:
        return {
            "crit_min": 0.55 if src_len < 600 else 0.72,
            "warn_min": 0.68 if src_len < 600 else 0.80,
            "low_vol": 0.88,
            "full_vol": 0.90,
            "warn_max": 5.50,
            "crit_max": 7.5,
            "plan_b_min": 0.20,
            "sse_mult": 6.5,
        }
    if src_script == "cjk" and tgt_prof["is_cjk"]:
        return {
            "crit_min": 0.45 if src_len < 600 else 0.55,
            "warn_min": 0.58 if src_len < 600 else 0.65,
            "low_vol": 0.72,
            "full_vol": 0.75,
            "warn_max": 1.65,
            "crit_max": 3.2,
            "plan_b_min": 0.15,
            "sse_mult": 2.6,
        }
    if tgt_prof["is_rtl"] and src_script != "cjk":
        return {
            "crit_min": 0.45 if src_len < 600 else 0.52,
            "warn_min": 0.56 if src_len < 600 else 0.62,
            "low_vol": 0.68,
            "full_vol": 0.72,
            "warn_max": 1.40,
            "crit_max": 3.0,
            "plan_b_min": 0.16,
            "sse_mult": 2.6,
        }
    if tgt_prof["script"] == "thai" and src_script != "cjk":
        return {
            "crit_min": 0.45 if src_len < 600 else 0.52,
            "warn_min": 0.56 if src_len < 600 else 0.62,
            "low_vol": 0.68,
            "full_vol": 0.72,
            "warn_max": 1.50,
            "crit_max": 3.2,
            "plan_b_min": 0.16,
            "sse_mult": 2.8,
        }
    return {
        "crit_min": 0.55 if src_len < 600 else 0.72,
        "warn_min": 0.68 if src_len < 600 else 0.80,
        "low_vol": 0.88,
        "full_vol": 0.90,
        "warn_max": 1.40,
        "crit_max": 3.0,
        "plan_b_min": 0.20,
        "sse_mult": 2.6,
    }


def _is_citation_text(txt: str) -> bool:
    """Detects bibliographic citations / footnotes where original work titles remain untranslated."""
    t = (txt or "").strip()
    if len(t) < 12:
        return False
    return sum(1 for r in _CITATION_SIGNAL_RES if r.search(t)) >= 2


def _is_bibliography_block(plain: str) -> bool:
    """Detects dense bibliography blocks (years + publishers/op. cit./[n])."""
    t = plain or ""
    if len(t) < 120:
        return False
    years = len(_CITATION_SIGNAL_RES[0].findall(t))
    pubs = (
        len(_CITATION_SIGNAL_RES[1].findall(t))
        + len(_CITATION_SIGNAL_RES[2].findall(t))
        + len(re.findall(r"\[\d{1,4}\]", t))
    )
    return years >= max(3, len(t) // 400) and pubs >= 2
