"""LLM response guards: repetition loops, JSON leak unwrapping, language guard and artifact stripping."""

from __future__ import annotations

import difflib
import json
import logging
import re
from collections import Counter
from bs4 import BeautifulSoup, NavigableString

from acx_core.shared.html_utils import _normalize_text
from acx_core.shared.lang_detect import (
    _LANG_STOPWORDS,
    _is_bibliography_block,
    detect_dominant_script,
    detect_text_script_share,
    get_script_profile,
)
from acx_core.shared.latex import _escape_latex_in_json_text

logger = logging.getLogger(__name__)


_SPURIOUS_LATEX_QUOTE_RE = re.compile(
    r"\$\s*[-–—]?\s*([^$\n\\]{1,50}?)\s*\^\s*(?:\{\s*(?:\\prime\s*){1,2}\s*\}|\\prime|\{\s*['\"″”m]\s*\}|'{1,2})\s*\$"
)


def clean_spurious_latex_quotes(
    html_str: str,
    scientific_mode: bool = False,
    fix_spurious_latex: bool = True,
) -> str:
    """Czyści przypadkowe pseudowzory LaTeX wokół słów w cudzysłowach (np. $ja^{\\prime\\prime}$) w trybie nienaukowym."""
    if scientific_mode or not fix_spurious_latex or not html_str or ("$" not in html_str and "\\prime" not in html_str):
        return html_str
    from bs4 import NavigableString

    soup = BeautifulSoup(html_str, "html.parser")
    skip_parents = {"script", "style", "pre", "code", "svg", "math"}
    changed = False

    for node in list(soup.find_all(string=True)):
        if not isinstance(node, NavigableString):
            continue
        if any((p.name or "").lower() in skip_parents for p in node.parents):
            continue
        raw = str(node)
        if "$" not in raw and "\\prime" not in raw:
            continue
        _latex_accents = {
            (r"\hat", "E"): "Ê", (r"\hat", "e"): "ê", (r"\hat", "A"): "Â", (r"\hat", "a"): "â",
            (r"\hat", "O"): "Ô", (r"\hat", "o"): "ô", (r"\acute", "a"): "á", (r"\acute", "e"): "é",
            (r"\acute", "i"): "í", (r"\acute", "o"): "ó", (r"\acute", "u"): "ú",
            (r"\acute", "A"): "Á", (r"\acute", "E"): "É", (r"\tilde", "a"): "ã", (r"\tilde", "o"): "õ",
        }
        fixed = re.sub(
            r"\$\s*(\\hat|\\acute|\\tilde)\s*\{\s*([A-Za-z])\s*\}\s*\$",
            lambda m: _latex_accents.get((m.group(1), m.group(2)), m.group(2)),
            raw,
        )
        fixed = _SPURIOUS_LATEX_QUOTE_RE.sub(lambda m: f'„{m.group(1).strip()}”', fixed)
        fixed = re.sub(r"\^\{\s*(?:\\prime\s*){1,2}\s*\}", "”", fixed)
        if fixed != raw:
            node.replace_with(fixed)
            changed = True

    return str(soup) if changed else html_str


def has_repetition_loop(
    html_path: str,
    source_text: str = "",
    is_google_translate: bool = False,
) -> tuple[bool, str]:
    try:
        with open(html_path, "r", encoding="utf-8", errors="ignore") as f:
            text = BeautifulSoup(f.read(), "html.parser").get_text(" ", strip=True)
    except Exception:
        return False, ""

    cleaned_for_loop = re.sub(r"[._\-=*~•·]{3,}", " ", text)

    if re.search(r"([a-zA-ZąćęłńóśźżĄĆĘŁŃÓŚŹŻ\u0400-\u04FF\u4e00-\u9fff]{2,12})\1{4,}", cleaned_for_loop):
        return True, "zacięcie na powtarzającym się fragmencie wyrazu"

    # Google Translate tłumaczy segment po segmencie i nie wpada w halucynacyjne pętle zdań LLM
    if is_google_translate:
        return False, ""

    sentences = [s.strip() for s in re.split(r"[.!?。！？]\s*", cleaned_for_loop) if len(s.strip()) > 30]
    counts = Counter(sentences)
    if counts:
        top_cnt = counts.most_common(1)[0][1]
        if top_cnt >= 3:
            # Jeśli powtarzające się zdania występują już w samym oryginale (np. indeks tomów/rozdziałów),
            # podnieś próg proporcjonalnie do powtórzeń w źródle, żeby nie odrzucać poprawnego tłumaczenia.
            min_required = 3
            if source_text:
                src_clean = re.sub(r"[._\-=*~•·]{3,}", " ", re.sub(r"\s+", " ", source_text))
                src_sents = [s.strip() for s in re.split(r"[.!?。！？]\s*", src_clean) if len(s.strip()) > 30]
                src_counts = Counter(src_sents)
                if src_counts:
                    src_top = src_counts.most_common(1)[0][1]
                    if src_top >= 2:
                        min_required = max(min_required, src_top + 2)
                # Spisy/linki wielotomowe (np. Project Gutenberg) mają wiele krótkich identycznych fraz rozdzielonych \n
                src_lines = [ln.strip() for ln in source_text.splitlines() if len(ln.strip()) > 20]
                if src_lines:
                    src_ln_top = Counter(src_lines).most_common(1)[0][1]
                    if src_ln_top >= 3:
                        min_required = max(min_required, src_ln_top + 2)
            if top_cnt >= min_required:
                return True, "zapętlenie tego samego zdania/akapitu"

    return False, ""


_ACX_WM_INLINE_RE = re.compile(
    r"(?:^|\n|\s)\s*(?:jogin\w*\s+)?AQUARIUS\s+CODEX\s+PRO(?:\s+H[YI][GB]R[I1]D[\sA-Z]{0,30}TRANSLATOR)?\b",
    flags=re.IGNORECASE,
)


def strip_aquarius_artifacts_html(html_str: str) -> str:
    """Usuwa z paczek ślady poprzedniego eksportu Aquarius Codex Pro (stary kolofon, OCR znaku wodnego)."""
    if not html_str:
        return html_str
    low_all = html_str.lower()
    if not any(k in low_all for k in ("aquarius", "jogin", "colophon-box", "non-commercial source-available")):
        return html_str

    from bs4 import NavigableString

    soup = BeautifulSoup(html_str, "html.parser")
    changed = False

    for aside in list(soup.find_all("aside", class_="colophon-box")):
        aside.decompose()
        changed = True

    for tag in list(soup.find_all(["p", "div", "h1", "h2", "h3", "h4", "li"])):
        if tag.parent is None or tag.find("img"):
            continue
        txt = re.sub(r"\s+", " ", tag.get_text(" ", strip=True)).strip()
        if not txt:
            continue
        low = txt.lower()
        is_colophon = (
            "non-commercial source-available license" in low
            or "contact@aquariuscodex.com" in low
            or "dev.jogin87@gmail.com" in low
            or ("aquariuscodex.com" in low and "ko-fi.com/jogin87" in low)
            or ("aquarius codex pro" in low and "hybrid" in low and "translator" in low)
        )
        is_wm_line = (
            len(txt) <= 130
            and (
                re.fullmatch(r"jogin\w*", low)
                or ("aquarius" in low and ("codex" in low or "translator" in low))
                or ("codex pro" in low and "translator" in low)
            )
        )
        if is_colophon or is_wm_line:
            tag.decompose()
            changed = True

    for node in list(soup.find_all(string=True)):
        if not isinstance(node, NavigableString):
            continue
        raw = str(node)
        if "aquarius" not in raw.lower():
            continue
        fixed = _ACX_WM_INLINE_RE.sub(" ", raw)
        if fixed != raw:
            node.replace_with(fixed)
            changed = True

    return str(soup) if changed else html_str


def _extract_json_outputs_robust(block: str) -> list[str]:
    """
    Pancerny ekstraktor pól "output" z wycieków JSON DocuTranslate.
    Obsługuje poprawne tablice/obiekty JSON ORAZ uszkodzony JSON z niezescapowanymi cudzysłowami
    wewnątrz treści (np. "output": "On powiedział "cześć"") i surowymi nowymi liniami — bez utraty ani znaku.
    """
    if not block or '"output"' not in block:
        return []

    def _unescape_val(raw_s: str) -> str:
        safe_s = _escape_latex_in_json_text(raw_s)
        try:
            return json.loads(f'"{safe_s}"')
        except Exception:
            s = safe_s.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\t", "\t")
            s = s.replace('\\"', '"').replace("\\\\", "\\")
            return s

    out_items: list[str] = []
    safe_block = _escape_latex_in_json_text(block)
    safe_block = re.sub(r'\\(?!["\\/bfnrtu])', r'\\\\', safe_block)

    # 1. Próba sekwencyjnego raw_decode na blokach JSON [...] i {...}
    pos = 0
    all_decoded_ok = True
    while pos < len(safe_block):
        m_next = re.search(r'\[\s*\{|\{\s*"(?:id|output|input|index|text)"', safe_block[pos:])
        if not m_next:
            break
        st = pos + m_next.start()
        try:
            obj, end_rel = json.JSONDecoder().raw_decode(safe_block[st:])
            items_seq = obj if isinstance(obj, list) else ([obj] if isinstance(obj, dict) else [])
            for item in items_seq:
                if isinstance(item, dict) and "output" in item:
                    out_items.append(str(item["output"]))
            pos = st + max(1, end_rel)
        except Exception:
            all_decoded_ok = False
            break

    # 2. Jeśli któryś blok był uszkodzony (np. niezescapowany cudzysłów w środku), użyj boundary-aware parsera
    if not all_decoded_ok or not out_items:
        boundary_matches = re.findall(
            r'"output"\s*:\s*"(.*?)"(?=\s*(?:,\s*"(?:id|input|text|index|chunk|key|source|original)"\s*:|\}\s*(?:,|\]|\s*$)|$))',
            safe_block,
            flags=re.DOTALL,
        )
        recovered = [_unescape_val(m) for m in boundary_matches if m is not None]
        if not recovered:
            strict_matches = re.findall(r'"output"\s*:\s*"((?:[^"\\]|\\.)*)"', safe_block, flags=re.DOTALL)
            recovered = [_unescape_val(m) for m in strict_matches]
        if sum(len(x) for x in recovered) > sum(len(x) for x in out_items):
            out_items = recovered

    return out_items


def _salvage_json_output(text: str) -> str:
    """v1.8.1: Gemma owija odpowiedź w [{"id":…, "output": "…"}], czasem uciętą limitem tokenów.
    Najpierw pełne rozpakowanie; jeśli JSON jest ucięty — wartości wszystkich pól "output" (ostatnia do końca tekstu)."""
    if not text or '"output"' not in text:
        return text
    truncated = not text.rstrip().endswith(("}", "]"))
    out = _unwrap_llm_json_response(text)
    if '"output"' not in out and not truncated:
        return out
    vals = []
    for m in re.finditer(r'"output"\s*:\s*"((?:[^"\\]|\\.)*)(?:"|$)', text, flags=re.S):
        v = _escape_latex_in_json_text(m.group(1))
        try:
            v = json.loads('"' + v.rstrip("\\") + '"')
        except Exception:
            v = v.replace("\\n", "\n").replace('\\"', '"').replace("\\\\", "\\")
        if v.strip():
            vals.append(v.strip())
    return "\n\n".join(vals) if vals else text


def _unwrap_llm_json_response(text: str) -> str:
    """Rozpakowuje odpowiedź LLM, jeśli model mimo zakazu owinął tekst/HTML w JSON typu {"output": "..."} lub [{"output": "..."}]."""
    if not text or '"output"' not in text:
        return text
    s = text.strip()
    if s.startswith("{") or s.startswith("["):
        try:
            parsed = json.loads(_escape_latex_in_json_text(s))
            if isinstance(parsed, dict) and isinstance(parsed.get("output"), str):
                return parsed["output"].strip()
            if isinstance(parsed, list):
                parts = [str(it["output"]) for it in parsed if isinstance(it, dict) and isinstance(it.get("output"), str)]
                if parts:
                    return "\n\n".join(parts).strip()
        except Exception:
            logger.debug("Failed to parse JSON output", exc_info=True)
    parts = _extract_json_outputs_robust(s)
    if parts:
        # Podmień tylko jeśli odpowiedź jest faktycznie zdominowana przez opakowanie JSON
        non_json_prefix = re.split(r'\[\s*\{|\{\s*"(?:id|output)', s, maxsplit=1)[0].strip()
        if len(non_json_prefix) < 40:
            return "\n\n".join(parts).strip()
    return text


def _is_catalog_name_register(plain: str) -> bool:
    """Rejestr nazwisk, miejscowości i numerów folii/stron (np. katalog rękopisów) bez polskich znaków diakrytycznych."""
    if plain.count(";") < 5 or len(re.findall(r"\b\d{1,4}\b", plain)) < 5:
        return False
    words = re.findall(r"[^\W\d_]{2,}", plain)
    if len(words) < 10:
        return False
    en_hits = sum(1 for w in words if w.lower() in _LANG_STOPWORDS["en"])
    if en_hits > max(2, len(words) // 15):
        return False
    long_w = [w for w in words if len(w) >= 3 and w.lower() not in ("pan", "sir", "von", "van", "del", "der", "den", "des", "und", "the", "and", "for")]
    if not long_w or sum(1 for w in long_w if w[0].isupper()) / len(long_w) < 0.55:
        return False
    return len(re.findall(r"\b(?:f|ff|fol|k|ur|zm|str|p|pp|nr|ms|mss|dr|mr|pan|vol|tom)\b\.?", plain, re.I)) >= 4


def _passes_language_guard(text: str, target_lang_name: str, src_text: str = "") -> tuple[bool, str]:
    """Odrzuca blok, jeśli korektor przełączył się na angielski lub oddał oryginał — z pełnym wsparciem CJK/cyrylicy/RTL."""
    plain = re.sub(r"\s+", " ", (text or "")).strip()
    tgt_prof = get_script_profile(target_lang_name)
    min_plain_len = 40 if tgt_prof["is_cjk"] else 90
    if len(plain) < min_plain_len:
        return True, ""
    if _is_bibliography_block(plain) or _is_catalog_name_register(plain):
        return True, ""  # v1.7.6 (T5): bibliografia/przypisy/rejestry nazwisk — to nie wyciek języka ani brak PL

    if tgt_prof["is_non_latin"]:
        tgt_share = detect_text_script_share(plain, target_lang_name)
        if tgt_share >= 0.35:
            return True, ""
        src_dom = detect_dominant_script(src_text) if src_text else ""
        if len(plain) >= 120 and tgt_share < 0.08 and src_dom != tgt_prof["script"]:
            return False, f"brak znaków skryptu docelowego ({tgt_prof['script']}: {tgt_share:.0%})"

    words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż]+", plain.lower())
    # v1.7.9z: liczby rzymskie (CXXXIX, CXL…) to nie słowa — lista numerów rozdziałów nie jest „bez polskich znaków”
    words = [w for w in words if not re.fullmatch(r"[ivxlcdm]+", w)]
    if len(words) < 15:
        return True, ""

    if src_text and len(src_text) >= 90:
        src_words = set(re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]{4,}", src_text.lower()))
        # v1.8.1: bez adresów www/e-mail i wyrazów z wielkiej litery (nazwy własne, sponsorzy, autorzy)
        _ovp = re.sub(r"\S+@\S+|(?:https?://|www\.)\S+|\b[\w.-]+\.(?:org|com|net|edu|gov)(?:/\S*)?", " ", plain)
        out_words = {w.lower() for w in re.findall(r"(?<![\w])[a-zà-öø-ÿąćęłńóśźż][A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż]{3,}", _ovp)}
        if src_words and len(out_words) >= 10:
            overlap = len(src_words & out_words) / max(1, len(out_words))
            if overlap >= 0.45:
                return False, f"wyciek języka źródłowego (zbieżność ze źródłem: {overlap:.0%})"

    if tgt_prof["code"] == "pl" or "polish" in (target_lang_name or "").lower():
        # Exclude URLs, emails, quoted foreign citations, acronyms and capitalized proper nouns (OpenStax, PhET, TED)
        # from foreign-stopword counting so title/front-matter pages are not falsely rejected.
        _clean_for_foreign = re.sub(
            r"\S+@\S+|(?:https?://|www\.)\S+|\b[\w.-]+\.(?:org|com|net|edu|gov)(?:/\S*)?|\"[^\"]{1,160}\"|„[^”]{1,160}”|“[^”]{1,160}”",
            " ",
            plain,
        )
        _raw_toks = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿĄĆĘŁŃÓŚŹŻąćęłńóśźż]+", _clean_for_foreign)
        _lower_toks = [
            w for w in _raw_toks
            if w[0].islower() and not re.fullmatch(r"[ivxlcdm]+", w)
        ]
        pl_hits = sum(1 for w in words if w in _LANG_STOPWORDS["pl"])
        en_hits = sum(1 for w in _lower_toks if w in _LANG_STOPWORDS["en"])
        pt_hits = sum(1 for w in _lower_toks if w in _LANG_STOPWORDS["pt"])
        pl_diacritics = len(re.findall(r"[ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]", plain))

        if (en_hits >= 4 and en_hits > pl_hits * 1.5) or (pt_hits >= 4 and pt_hits > pl_hits * 1.5):
            return False, f"wyciek obcego języka (PL={pl_hits}, EN={en_hits}, PT={pt_hits})"
        if len(plain) >= 300 and pl_diacritics == 0 and pl_hits < 3:
            return False, "brak polskich znaków i słów funkcyjnych"

    return True, ""
