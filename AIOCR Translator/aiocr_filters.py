"""AQUARIUS CODEX PRO — AIOCR · FILTRY TEKSTU I WALIDACJE (v2.7.0).

Najniższy warstwa silnika: czyste funkcje tekstowe/regexowe, bez zależności
od detekcji ani renderu. Wyodrebnione 1:1 z monolitu aiocr_translate.py v2.6.0.
"""

from __future__ import annotations

import base64
import difflib
import io
import numpy as np
import os
import re
import unicodedata

# ---------------------------------------------------------------------------
# v2.4.13 (D5): filtr „nie tłumaczyć” (liczby, symbole, wzory, jednostki) jest TERAZ WŁASNOŚCIĄ tego modułu.
#          Wcześniej importowaliśmy go z image_text_probe — to ciągnęło za sobą cały moduł (958 linii,
#          io/base64/requests) do buildu PyInstaller i do każdego importu. Kod jest skopiowany 1:1.
# ---------------------------------------------------------------------------
_GREEK = "αβγδεζηθικλμνξοπρστυφχψωΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ"



_RE_NUMERIC = re.compile(r"^[\s\d.,:;+\-−–±×·/*=<>()\[\]%°′″'\"^_~]+$")



_RE_SHORT_SYMBOL = re.compile(r"^\(?[A-Za-z" + _GREEK + r"][\d'′₀-₉⁰-⁹]*\)?[.:]?$")  # d, θ, x1, (a)



_RE_CHEM = re.compile(r"^(?:\d*(?:[A-Z][a-z]?[\d₀-₉⁰-⁹¹²³]*)+(?:[⁰-⁹¹²³]*[⁺⁻]|\s*[+\-−]|\^?\d*[+\-−])?)+$")  # H2O, NaCl, SO4²⁻



_RE_ISOTOPE = re.compile(r"^[A-Z][a-z]?\s*[-–]\s*\d{1,3}$")  # U-238



_RE_UNIT = re.compile(
    r"^[\d.,\s]*(?:m|cm|mm|km|nm|pm|μm|Å|s|ms|min|h|a|y|yr|kg|g|mg|mol|K|°C|°F|J|kJ|cal|kcal|N|Pa|kPa|atm|"
    r"mmHg|torr|Torr|L|mL|μL|dm|V|A|W|Hz|eV|keV|MeV|GeV|M|Bq|Ci|Gy|Sv|in|ft|lb|mi|oz)\.?"
    r"(?:\s*[/·]\s*(?:m|s|kg|mol|K|L|min|h)|[\d⁻⁰-⁹-]*)*(?:\s*[" + _GREEK + r"])?$"
)



_RE_ISO_NOTATION = re.compile(r"^(?:\d{1,3}\s+\d{1,3}\s*[A-Z][a-z]?|[A-Z][a-z]?\s*\d{1,3}\s+\d{1,3}|\d{1,3}\s*[A-Z][a-z]?\s*\d{0,3})$")



_UNIT_WORDS = {
    "ev", "kev", "mev", "gev", "mol", "kj", "cal", "kcal", "atm", "mmhg", "torr", "pa", "kpa", "hz", "khz", "mhz",
    "min", "yr", "ml", "mg", "kg", "cm", "mm", "km", "nm", "pm", "in", "ft", "lb", "mi", "oz", "bq", "ci", "gy", "sv",
    "ms", "μm", "μl", "dm", "wt", "ppm", "ppb",
}



_RE_ION = re.compile(r"^(?:[A-Z][a-z]?[\d₀-₉]*){1,4}(?:\^?[\d⁰-⁹¹²³]*[+\-−⁺⁻])$")  # Ag+, K^+, Cl^-, SO4^2-



_RE_ELEMENT = re.compile(r"^[A-Z][a-z]$")  # Ag, Co, Ni (pojedyncza wielka litera = symbol)



_RE_STATE_SUFFIX = re.compile(r"\s*\((?:g|l|s|aq|mol|g/mol)\)\s*$")



_RE_CAPS2 = re.compile(r"^[A-Z][A-Z]?$|^[A-Z]{2}$")  # OH, CH, CO



_RE_FORMULA = re.compile(r"[=^_\\]|(?:\b[a-zA-Z]\s*[+\-×/]\s*[a-zA-Z0-9]\b)")



_RE_WORD = re.compile(r"[^\W\d_]{2,}")



def _base_no_translate_reason(text: str) -> str:
    """Bazowy filtr „nie tłumaczyć” (kopia 1:1 z image_text_probe.no_translate_reason)."""
    t = (text or "").strip()
    if not t:
        return "pusty"
    if _RE_NUMERIC.match(t):
        return "liczba"
    if _RE_SHORT_SYMBOL.match(t) or (len(t) <= 2 and not t.isalpha()) or all(c in _GREEK + " ()" for c in t):
        return "symbol"
    if _RE_ISO_NOTATION.match(t):
        return "izotop"
    if re.search(r"[\d%]", t) and all(w.lower() in _UNIT_WORDS for w in _RE_WORD.findall(t)):
        return "jednostka"
    if _RE_ISOTOPE.match(t):
        return "izotop"
    if _RE_UNIT.match(t):
        return "jednostka"
    words = _RE_WORD.findall(t)
    if _RE_ION.match(t) or (len(t) == 2 and _RE_CAPS2.match(t)) or _RE_ELEMENT.match(t):
        return "wzór chemiczny"
    t_core = _RE_STATE_SUFFIX.sub("", t).strip()
    if t_core != t and t_core and " " not in t_core and _RE_CHEM.match(t_core):
        return "wzór chemiczny"  # C₂H₅O₂N (g), NaCl(aq)
    if " " not in t and _RE_CHEM.match(t) and (
            any(ch.isdigit() or ch in "₀₁₂₃₄₅₆₇₈₉⁺⁻¹²³" for ch in t)
            or (sum(ch.isupper() for ch in t) >= 2 and any(ch.islower() for ch in t) and len(t) <= 8)):
        return "wzór chemiczny"  # H2O, SO4²⁻, NaCl (ale nie „DNA”, „Bedrock”)
    if _RE_FORMULA.search(t) and len(words) <= 1:
        return "wzór"
    if not words:
        return "bez słów"
    return ""



_EN_2_WORDS = {"BY", "DR", "IN", "ON", "TO", "OF", "AT", "AS", "IS", "OR", "IF", "NO", "UP", "WE", "HE", "IT", "US",
               "SO", "DO", "GO", "MY", "AN", "BE", "ME"}
# Standalone TitleCase chemical symbol "At" (astatine) should not be translated as English preposition "at" -> "w"
_CHEM_TITLECASE_PROTECTED = {"At"}



def no_translate_reason(text: str) -> str:
    """v2.4.1: pomija diakrytyki łączące (arabski tashkeel) przy teście słów i nie blokuje 2-literowych słów (BY, DR)."""
    t = (text or "").strip()
    if t in _CHEM_TITLECASE_PROTECTED:
        return "wzór chemiczny"
    if t.upper() in _EN_2_WORDS:
        return ""
    stripped = "".join(ch for ch in t if unicodedata.category(ch) != "Mn")
    # v2.4.12: łańcuch wiązań chemicznych z pauzami (H—N—Ag—N—H) oraz wieloczłonowa lista wzorów (H₂O H₂O, CO₂, O₂)
    if re.fullmatch(r"[A-Z][a-z]?(?:\s*[—–-]\s*[A-Z][a-z]?){2,}", stripped):
        return "wzór chemiczny"
    toks = [x for x in re.split(r"[\s,;]+", stripped) if x]
    # v2.4.13a: reguła wieloczłonowa DZIAŁA tylko, gdy tokeny NIE są wyłącznie zwykłymi słowami łacińskimi
    #          (bez cyfr, indeksów, znaków ładunku) i żaden token nie jest krótkim słowem angielskim.
    #          Wcześniej „in a”, „on a”, „to a” wpadały tu jako „wzór chemiczny” (bo _base uznaje je za
    #          „symbol”/„bez słów”) i napis nie był tłumaczony. „H₂O H₂O”, „CO₂, O₂”, „10 cm” dalej działają.
    if (len(toks) >= 2
            and not all(re.fullmatch(r"[A-Za-z]+", x) for x in toks)
            and all(x.upper() not in _EN_2_WORDS and _base_no_translate_reason(x) for x in toks)):
        return "wzór chemiczny"
    return _base_no_translate_reason(stripped)



_RE_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")



_RE_RTL = re.compile(r"[\u0590-\u06ff]")

_VOWELS = set("aeiouyąęóAEIOUYĄĘÓаеёиоуыэюяАЕЁИОУЫЭЮЯ")  # v2.7.0: przeniesione z detect — plausible_text (najniższa warstwa) tego używa


def plausible_text(t: str, n_glyphs: int) -> bool:
    """Czy odczyt wygląda na prawdziwe słowa (a nie odczyt źle obróconego obrazka)?"""
    if _RE_CJK.search(t):
        return len(_RE_CJK.findall(t)) >= 2  # v2.4: chiński/japoński/koreański bez samogłosek łacińskich
    if _RE_RTL.search(t):
        return len(_RE_RTL.findall(t)) >= 3  # v2.4: arabski/hebrajski bez wielkości liter
    letters = [ch for ch in t if ch.isalpha()]
    if len(letters) < 4 or abs(len(t.replace(" ", "")) - n_glyphs) > max(2, int(0.35 * n_glyphs)):
        return False
    v = sum(ch in _VOWELS for ch in letters) / len(letters)
    if not 0.2 <= v <= 0.75:
        return False
    words = [w for w in re.findall(r"[^\W\d_]+", t) if len(w) >= 3]
    if not words:
        return False
    ok = sum(1 for w in words if w.islower() or w.isupper() or (w[0].isupper() and w[1:].islower()))
    return ok / len(words) >= 0.7



_RE_ARABIC = re.compile(r"[\u0600-\u06ff]")



_RE_HARAKAT = re.compile(r"[\u064b-\u0652]")



_RE_PERSIAN = re.compile(r"[\u0679\u067e\u0686\u0688\u0691\u0698\u06a9\u06af\u06ba\u06be\u06cc\u06d2]")  # v2.4.12: + ٹ ڈ ٹ ں ھ ے



_RE_ARABIC_LETTER = re.compile(r"[\u0621-\u064a]")



_PL_CHARS = set("ąćęłńóśźż")



_PL_COMMON = {"i", "w", "z", "na", "do", "nie", "jest", "się", "od", "dla", "jak", "to"}

# v2.11.1 (5I): lista częstych polskich form >= 3 litery + końcówki fleksyjne polszczyzny do odróżniania
#               prawdziwego tłumaczenia od transliteracji arabskiego („kamarzenzab”, „sztoaz”, „zmaru Szarati…”).
_PL_COMMON_AR = frozenset({
    "nie", "jest", "jak", "dla", "lub", "czy", "czyli", "ale", "ani", "nad", "pod", "przed", "przy", "przez",
    "bez", "oraz", "albo", "tylko", "wiele", "wielu", "tego", "jego", "jej", "ich", "tym", "ten", "tej",
    "tak", "tam", "gdzie", "kiedy", "oni", "one", "ona", "ono", "być", "może", "woda", "wody", "wodzie",
    "brzeg", "brzegu", "statek", "statku", "czas", "czasu", "strona", "strony", "miejsce", "miejscu",
    "koniec", "liczba", "punkt", "punkty", "widok", "góra", "dół", "środek", "rzeka", "morze", "ziemia",
})

_PL_CONSONANTS = frozenset("bcćdfghjklłmnńprsśtwzźż")

_PL_SUFFIXES_AR = (
    "ość", "ości", "anie", "enie", "owy", "owa", "owe", "ego", "emu",
    "ach", "ami", "ych", "ich", "iej", "iem", "ów",
)

_RE_TRANSLIT = re.compile(r"'|-ul\b|un\b|iyy|aa|ii|uu|sh|kh|gh|dh|th|^h[aeiou]")

_RE_TRANSLIT_CHARS = re.compile(
    r"[ūāīēōʿʾḥṣṭḍẓġšḫŪĀĪĒŌ]|(?<=[A-Za-zĄĆĘŁŃÓŚŹŻa-ząćęłńóśźż])['’ʼ](?=[A-Za-zĄĆĘŁŃÓŚŹŻa-ząćęłńóśźż])"
)

_AR_GLOSS_CACHE: tuple[frozenset[str], frozenset[str], frozenset[str]] | None = None


def _get_ar_glossary_sets(glossary: dict | None = None) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
    """Zwraca `(src_keys_low, pl_exact_single_words, pl_all_words_ge3)` z domyślnego glosariusza i `glossary`."""
    global _AR_GLOSS_CACHE
    if _AR_GLOSS_CACHE is None:
        g_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aiocr_glosariusz.txt")
        base_g = load_glossary(g_path) if os.path.isfile(g_path) else {}
        s_keys = frozenset(k.strip().lower() for k in base_g if k.strip())
        exact_1 = frozenset(
            v.strip().lower() for v in base_g.values()
            if len(re.findall(r"[^\W\d_]+", v.strip().lower(), re.UNICODE)) == 1
        )
        all_w = frozenset(
            w for v in base_g.values()
            for w in re.findall(r"[^\W\d_]+", v.lower(), re.UNICODE) if len(w) >= 3
        )
        _AR_GLOSS_CACHE = (s_keys, exact_1, all_w)
    if not glossary:
        return _AR_GLOSS_CACHE
    s0, e0, w0 = _AR_GLOSS_CACHE
    s_extra = {str(k).strip().lower() for k in glossary if str(k).strip()}
    e_extra = {
        str(v).strip().lower() for v in glossary.values()
        if len(re.findall(r"[^\W\d_]+", str(v).strip().lower(), re.UNICODE)) == 1
    }
    w_extra = {
        w for v in glossary.values()
        for w in re.findall(r"[^\W\d_]+", str(v).lower(), re.UNICODE) if len(w) >= 3
    }
    return frozenset(s0 | s_extra), frozenset(e0 | e_extra), frozenset(w0 | w_extra)


def _is_polish_word_ar(w: str, gloss_words: frozenset[str]) -> bool:
    """v2.11.1 (5I): True, gdy wyraz `w` (>= 3 litery, lowercase) wygląda na realne polskie słowo, a nie transliterację."""
    if _RE_TRANSLIT.search(w):
        return False
    if any(ch in _PL_CHARS for ch in w):
        return True
    if w in _PL_COMMON_AR or w in gloss_words:
        return True
    if w.endswith(_PL_SUFFIXES_AR) or (len(w) >= 5 and w.endswith("ie")):
        return True
    if len(w) >= 5 and w[-1] in ("a", "y", "ę") and w[-2] in _PL_CONSONANTS:
        return True
    return False



def _arabic_noise(t: str) -> bool:
    """v2.4.11: qwen3-vl-4b nie czyta arabskiego — zwraca wokalizowany szum z literami perskimi (ک ی).
    Takiego odczytu nie wolno przepuszczać dalej: lepiej zostawić oryginał niż wstawić bzdurę."""
    s = (t or "").strip()
    if not s or not _RE_ARABIC.search(s):
        return False
    plain = _RE_HARAKAT.sub("", s)  # harakat nie liczymy jako litery
    if len(_RE_ARABIC_LETTER.findall(plain)) <= 2:
        return True  # ≤ 2 litery = szum
    # v2.4.12: litery specyficzne dla perskiego/urdu (ٹ پ چ ڈ ھ ی ے) = zmyślony odczyt arabskiego, także bez harakatu.
    if _RE_PERSIAN.search(s):
        return True
    # v2.9.0 (3C): petle powtorzen halucynowane przez Qwen3-VL na rozbitych kropkach RTL (strona_ar.jpg):
    #              ten sam rdzen slowa arabskiego >= 3x albo ta sama sylaba >= 4x w jednym slowie.
    if re.search(r"([\u0621-\u064a]{2,4})\1{3,}", plain):
        return True
    words = [re.sub(r"^و", "", w) for w in re.findall(r"[\u0621-\u064a]+", plain)]
    words = [w for w in words if len(w) >= 2]
    if len(words) >= 3:
        counts: dict[str, int] = {}
        for w in words:
            counts[w] = counts.get(w, 0) + 1
        if max(counts.values()) >= 3:
            return True
    return False



def _arabic_translit_bad(src: str, tr: str, glossary: dict | None = None) -> bool:
    """v2.4.11 / v2.11.1 (5I): źródło arabskie, a „tłumaczenie” to transliteracja zamiast polszczyzny.

    Reguły 5I dla źródła z pismem arabskim:
      1) znaki diakrytyczne transliteracji (ū, ā, ī, ʿ, ʾ, wewnątrzwyrazowy apostrof ') -> odrzuć,
      2) jednowyrazowe tłumaczenie <= 5 liter spoza glosariusza („mora”, „zawa”, „karb”) -> odrzuć,
      3) >= 50% słów (>= 3 litery) jest podejrzanych (brak polskich liter/końcówek i brak na liście częstych
         form oraz w glosariuszu, np. „kamarzenzab”, „sztoaz”, „zmaru Szarati, do Komaru Szarati”) -> odrzuć.
    """
    if not _RE_ARABIC.search(src or ""):
        return False
    t = (tr or "").strip()
    if not t:
        return False
    if _RE_TRANSLIT_CHARS.search(t):
        return True
    low = t.lower()
    words_all = re.findall(r"[^\W\d_]+", low, re.UNICODE)
    if not words_all:
        return False
    if sum(len(w) for w in words_all) < 2:
        return False
    src_keys, pl_exact_1, pl_gloss_w = _get_ar_glossary_sets(glossary)
    src_low = (src or "").strip().lower()
    if src_low in src_keys:
        return False
    if len(words_all) == 1 and len(words_all[0]) <= 5:
        return words_all[0] not in pl_exact_1
    w3 = [w for w in words_all if len(w) >= 3]
    if not w3:
        return bool(_RE_TRANSLIT.search(low))
    susp = sum(1 for w in w3 if not _is_polish_word_ar(w, pl_gloss_w))
    if susp * 2 >= len(w3):
        return True
    return False



_RE_NON_LATIN = re.compile(r"[\u0400-\u04ff\u0590-\u06ff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")



def clean_translation(t: str) -> str:
    t = (t or "").strip().strip('"„”«»').strip()
    t = re.sub(r"^\s*>{2,}\s*|\s*<{2,}\s*$", "", t).strip().strip('"„”«»').strip()
    t = re.sub(r"^\s*(?:\d{1,3}\s*\|\s*)+", "", t)  # przeciekła numeracja „1|…”
    t = re.sub(r"(?<=\s)\d{1,3}\|(?=\S)", "", t)  # „… 3|Wiąż mocno” wewnątrz
    return t.strip()



def _untranslated(src: str, tr: str) -> bool:
    """v2.4.11: czy tłumaczenie to kopia oryginału (Gemma oddała angielski). True = trzeba tłumaczyć osobno."""
    if not src or not tr:
        return False
    if _same_letters(tr, src):
        s = src.strip()
        # źródło ma słowo łacińskie >= 4 litery, albo >= 2 słowa, albo pojedyncze słowo 3-literowe
        words = [w for w in re.findall(r"[A-Za-z]+", s) if len(w) >= 4]
        # v2.4.11: „TOP” na schemacie to angielskie słowo (TOP → GÓRA), a nie skrót — jego kopia musi iść na
        #          ponowną próbę tłumaczenia. Chronimy tylko przyimki/spotnikane skróty (BY, OF, IN, NO…) z _EN_2_WORDS
        #          oraz pojedyncze litery (O, H, A), bo tam oryginał i tłumaczenie bywają identyczne z natury.
        short_word = bool(re.fullmatch(r"[A-Za-z]{3}", s)) and s.upper() not in _EN_2_WORDS
        if not (len(words) >= 1 or len(s.split()) >= 2 or short_word):
            return False
        if no_translate_reason(src):  # glosariusz, same liczby/wzory/jednostki
            return False
        if len(s) <= 3 and (s.upper() in _EN_2_WORDS or len(s) < 3):
            return False
        return True
    # źródło ma >= 5 słów, a > 50% jego słów (>= 4 litery) występuje w tłumaczeniu JAKO CAŁE SŁOWO
    # v2.4.12: wcześniej liczone podłańcuchowo („natural” łapało odmienione „naturalnej”, a nazwiska
    #          „viktor”/„schauberg” są identyczne w obu językach) — odrzucało poprawne tłumaczenia tytułów.
    src_words = [w.lower() for w in re.findall(r"[A-Za-z]+", src) if len(w) >= 4]
    if len(src_words) >= 5:
        tr_words = {w.lower() for w in re.findall(r"[^\W\d_]+", tr) if len(w) >= 4}
        overlap = sum(1 for w in src_words if w in tr_words)
        if overlap > 0.5 * len(src_words):
            return True
    return False



def normalize_pipe_spacing(src: str, tr: str) -> str:
    """Normalize spaces around '|' in batch/row translations to match source separator style."""
    if not src or not tr or "|" not in src or "|" not in tr:
        return tr
    if " | " not in src:
        return re.sub(r"\s*\|\s*", "|", tr).strip()
    return re.sub(r"\s*\|\s*", " | ", tr).strip()


# Static IUPAC 118 chemical elements (EN -> PL) for instant, error-free periodic table translation
IUPAC_ELEMENTS_EN_PL: dict[str, str] = {
    "hydrogen": "wodór", "helium": "hel", "lithium": "lit", "beryllium": "beryl",
    "boron": "bor", "carbon": "węgiel", "nitrogen": "azot", "oxygen": "tlen",
    "fluorine": "fluor", "neon": "neon", "sodium": "sód", "magnesium": "magnez",
    "aluminum": "glin", "aluminium": "glin", "silicon": "krzem", "phosphorus": "fosfor",
    "sulfur": "siarka", "sulphur": "siarka", "chlorine": "chlor", "argon": "argon",
    "potassium": "potas", "calcium": "wapń", "scandium": "skand", "titanium": "tytan",
    "vanadium": "wanad", "chromium": "chrom", "manganese": "mangan", "iron": "żelazo",
    "cobalt": "kobalt", "nickel": "nikiel", "copper": "miedź", "zinc": "cynk",
    "gallium": "gal", "germanium": "german", "arsenic": "arsen", "selenium": "selen",
    "bromine": "brom", "krypton": "krypton", "rubidium": "rubid", "strontium": "stront",
    "yttrium": "itr", "zirconium": "cyrkon", "niobium": "niob", "molybdenum": "molibden",
    "technetium": "technet", "ruthenium": "ruten", "rhodium": "rod", "palladium": "pallad",
    "silver": "srebro", "cadmium": "kadm", "indium": "ind", "tin": "cyna",
    "antimony": "antymon", "tellurium": "tellur", "iodine": "jod", "xenon": "ksenon",
    "cesium": "cez", "caesium": "cez", "barium": "bar", "lanthanum": "lantan",
    "cerium": "cer", "praseodymium": "prazeodym", "neodymium": "neodym", "promethium": "promet",
    "samarium": "samar", "europium": "europ", "gadolinium": "gadolin", "terbium": "terb",
    "dysprosium": "dysproz", "holmium": "holm", "erbium": "erb", "thulium": "tul",
    "ytterbium": "iterb", "lutetium": "lutet", "hafnium": "hafn", "tantalum": "tantal",
    "tungsten": "wolfram", "rhenium": "ren", "osmium": "osm", "iridium": "iryd",
    "platinum": "platyna", "gold": "złoto", "mercury": "rtęć", "thallium": "tal",
    "lead": "ołów", "bismuth": "bizmut", "polonium": "polon", "astatine": "astat",
    "radon": "radon", "francium": "frans", "radium": "rad", "actinium": "aktyn",
    "thorium": "tor", "protactinium": "protaktyn", "uranium": "uran", "neptunium": "neptun",
    "plutonium": "pluton", "americium": "ameryk", "curium": "kiur", "berkelium": "berkel",
    "californium": "kaliforn", "einsteinium": "einstein", "fermium": "ferm",
    "mendelevium": "mendelew", "nobelium": "nobel", "lawrencium": "lorens",
    "rutherfordium": "rutherford", "dubnium": "dubn", "seaborgium": "seaborg",
    "bohrium": "bohr", "hassium": "has", "meitnerium": "meitner",
    "darmstadtium": "darmstadt", "roentgenium": "roentgen", "copernicium": "kopernik",
    "nihonium": "nihon", "flerovium": "flerow", "moscovium": "moskow",
    "livermorium": "liwermor", "tennessine": "tenes", "oganesson": "oganeson",
}
_IUPAC_PL_WORDS: set[str] = {v.lower() for v in IUPAC_ELEMENTS_EN_PL.values()}


def _apply_case_like(src_tok: str, dst_tok: str) -> str:
    if src_tok.isupper() and len(src_tok) >= 2:
        return dst_tok.upper()
    if src_tok[:1].isupper() and src_tok[1:].islower():
        return dst_tok[:1].upper() + dst_tok[1:]
    return dst_tok


def lookup_iupac_translation(src: str, lang: str) -> str:
    """Fast static IUPAC translation for chemical element names and periodic-table rows (EN -> PL)."""
    if (lang or "").strip().lower() != "pl":
        return ""
    s = (src or "").strip()
    if not s:
        return ""
    low = s.lower()
    if low in IUPAC_ELEMENTS_EN_PL:
        return _apply_case_like(s, IUPAC_ELEMENTS_EN_PL[low])
    if "|" in s:
        parts = [p.strip() for p in s.split("|")]
        if parts and all(p.lower() in IUPAC_ELEMENTS_EN_PL for p in parts):
            sep = " | " if " | " in s else "|"
            return sep.join(_apply_case_like(p, IUPAC_ELEMENTS_EN_PL[p.lower()]) for p in parts)
    # Periodic-table row containing atomic masses/brackets + element names (e.g. "231.0 protactinium 238.0 uranium")
    words = re.findall(r"[A-Za-z]{3,}", s)
    if len(words) >= 2 and all(w.lower() in IUPAC_ELEMENTS_EN_PL for w in words):
        return re.sub(
            r"\b([A-Za-z]{3,})\b",
            lambda m: _apply_case_like(m.group(1), IUPAC_ELEMENTS_EN_PL[m.group(1).lower()]),
            s,
        )
    return ""


def lookup_iupac_fuzzy(src: str, lang: str) -> str:
    """Fuzzy IUPAC fallback for clipped or OCR-mangled element names (e.g. 'eodymium' -> 'neodym', 'prosium' -> 'dysproz')."""
    if (lang or "").strip().lower() != "pl":
        return ""
    s = (src or "").strip()
    if not s or " " in s or not re.fullmatch(r"[A-Za-z]{5,18}", s):
        return ""
    low = s.lower()
    if low in IUPAC_ELEMENTS_EN_PL:
        return _apply_case_like(s, IUPAC_ELEMENTS_EN_PL[low])
    # Exact prefix or suffix match on IUPAC element names (pick unique closest-length match, e.g. 'eodymium' -> 'neodymium')
    if len(low) >= 6:
        sub_hits = sorted(
            ((len(k) - len(low), k) for k in IUPAC_ELEMENTS_EN_PL if (k.startswith(low) or k.endswith(low)) and len(k) - len(low) <= 4),
            key=lambda x: x[0],
        )
        if len(sub_hits) == 1 or (len(sub_hits) >= 2 and sub_hits[0][0] + 2 <= sub_hits[1][0]):
            return _apply_case_like(s, IUPAC_ELEMENTS_EN_PL[sub_hits[0][1]])
    import difflib as _dl
    scored = sorted(
        ((_dl.SequenceMatcher(None, low, k).ratio(), k) for k in IUPAC_ELEMENTS_EN_PL),
        reverse=True,
    )
    if scored and scored[0][0] >= 0.80:
        if len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.08:
            return _apply_case_like(s, IUPAC_ELEMENTS_EN_PL[scored[0][1]])
    return ""


def translation_ok(src: str, tr: str, lang: str) -> bool:
    """Kontrola pozycji: niepusta, bez obcego pisma (Gemma QAT potrafi wtrącić chiński), liczby z oryginału
    zachowane (Figure 4-3 → Rys. 4-3), długość rozsądna względem oryginału."""
    if not tr or ("|" in tr and "|" not in src):
        return False
    if "|" in src and "|" in tr:
        tr = normalize_pipe_spacing(src, tr)
    # v2.4.12: myślnik (kazda wersja: - / – / —) dopuszczalny WYŁĄCZNIE dla rozdzielenego artykulu/przyimka.
    #          Wcześniej „UNDERSIDE OF” przy ls < 14 mogło wrócić jako „-” i wymazać cały napis.
    if tr.strip() in ("-", "–", "—"):
        return src.strip().upper() in ("THE", "A", "AN", "OF")
    # v2.8.5: samodzielny rodzajnik/przyimek (THE/A/AN/OF) nie moze dostac dlugiego rzeczownika z sasiedniej
    #         linii tytulu (np. Sun Tzu: 'OF' -> 'SZTUKI', cover_banking: 'OF' -> 'WOJNY'); polskie odpowiedniki
    #         ('-', 'z', 'o', 'w', 'na', 'do', 'od', 'ten', 'ta', 'to') maja <= 3 znaki.
    if lang == "pl" and src.strip().upper() in ("THE", "A", "AN", "OF") and len(tr.strip()) > 3:
        return False
    if lang in ("pl", "en", "de", "fr", "es", "it", "cs"):
        for ch in tr:  # v2.1: każde nie-łacińskie pismo (chińskie, syngaleskie…), chyba że było w oryginale (θ, μ)
            if ch.isalpha() and ch not in src and not unicodedata.name(ch, "LATIN").startswith("LATIN"):
                # v2.8.0: znak mikro µ (U+00B5) / greckie μ (U+03BC) przy jednostkach oraz º przy stopniach °
                if ch == "\u00b5" and ("\u03bc" in src or re.search(r"\b\d*\s*u[mMlLgGsS]\b", src)):
                    continue
                if ch == "\u03bc" and "\u00b5" in src:
                    continue
                if ch in ("\u00ba", "\u00aa") and "°" in src:
                    continue
                return False
    nums = re.findall(r"\d+", src)
    if nums and not all(n in re.findall(r"\d+", tr) for n in nums if len(n) <= 4):
        # 1.8 → 1,8 oraz 10^3 → 10³ / H2O → H₂O są w porządku: porównujemy cyfry po normalizacji indeksów
        if sorted(re.findall(r"\d", src.translate(_DIG_ASCII))) != sorted(re.findall(r"\d", tr.translate(_DIG_ASCII))):
            return False
    cjk_n = len(_RE_CJK.findall(src))
    tgt_cjk_n = len(_RE_CJK.findall(tr))
    ls, lt = len(src), len(tr)
    eff_ls = ls + 3 * cjk_n  # v2.4.1: 1 znak CJK odpowiada ~4 znakom łacińskim
    eff_lt = lt + 3 * tgt_cjk_n  # 1 znak CJK/Hangul w celu odpowiada ~4 znakom łacińskim
    if cjk_n == 0 and ls >= 14 and eff_lt < 0.35 * ls:
        return False
    if lt > 3.2 * eff_ls + 14:
        return False
    # v2.5.0 (3d): zduplikowane sasiednie zdanie (strona_103_img_1.png #15: '15 minutes, swallow the food'
    #          28 zn. -> 95 zn. = 3.39x, Gemma dopisala caly akapit obok). Sonda na 1758 poprawnych tlumaczen
    #          latynskich o ls >= 24: p90=1.28x, p99=1.54x, jedynym odstepstwem wlasnie ten duplikat (3.39x).
    #          Prog 2.35*ls+10 odrzuca wylacnie ten duplikat i nie traci zadnego poprawnego tlumaczenia.
    if cjk_n == 0 and not _RE_RTL.search(src) and ls >= 24 and lt > 2.35 * ls + 10:
        return False
    if _untranslated(src, tr):
        return False
    if _arabic_translit_bad(src, tr):  # v2.4.11: transliteracja arabskiego zamiast polskiego tekstu
        return False
    # v2.4.11: źródło arabskie, a odczyt to 1-2-literowy szum z harakatem („حَمَ”) albo wtręt perski —
    #          to nie jest napis; lepiej zostawić oryginał niż wstawić bzdurę (filtr obok _arabic_noise w ścieżkach OCR).
    if _arabic_noise(src):
        return False
    return True



# v2.4.6: tytuły i napisy zaczynające się wielką literą nie mogą wracać małą literą (THE ART OF WAR →
#          „Sztuka wojny”, nie „sztuka wojny”). Nie psujemy skrótów (m.in., tj.), jednostek ani nazw
#          chemicznych, które po polsku z natury zaczynają się małą literą (sód, żelazo…).
_ABBR_KEEP = {"m", "tj", "np", "tzn", "itp", "itd", "ul", "al", "dr", "inż", "mgr", "prof", "hab",
              "kg", "mg", "g", "km", "cm", "mm", "nm", "ml", "l", "mol", "mln", "mld", "tys"}



_LOWER_KEEP = {"sód", "żelazo", "miedź", "tlen", "wodór", "azot", "węgiel", "chlor", "wapń", "magnez",
               "potas", "srebro", "złoto", "ołów", "cyna", "rtęć", "nikiel", "chrom", "glin", "krzem",
               "fosfor", "siarka", "jod", "brom", "fluor", "lit", "titan", "mangan", "kobalt", "cynk",
               "arsen", "selen", "uran", "natrium", "potas", "wapno", "glina", "sód"}



def _is_title_src(src: str, big: bool = False) -> bool:
    """v2.4.6: czy oryginał to tytuł/napis zaczynający się wielką literą (a nie zdanie ani pojedynczy termin)."""
    s = (src or "").strip()
    if not s or s[-1] in ".。!":
        return False
    if _RE_CJK.search(s):
        return bool(big)  # główny tytuł CJK o dużej wysokości czcionki, bez kropki na końcu
    letters = [c for c in s if c.isalpha()]
    if not letters or not s[0].isalpha() or not s[0].isupper():
        return False
    if sum(1 for c in letters if c.isupper()) == len(letters):
        return True  # CAŁYMI WERSALIKAMI (THE ART OF WAR)
    words = s.split()
    return len(words) >= 2 and sum(1 for w in words if w[0].isupper()) >= 2  # Title Case wielowyrazowy



def force_title_case(src: str, tr: str, big: bool = False) -> str:
    """v2.4.6: wymusza wielką pierwszą literę tłumaczenia tytułu; skrótów, jednostek i nazw chemicznych nie rusza."""
    t = (tr or "").strip()
    if not t or not _is_title_src(src, big):
        return tr
    m = re.search(r"[A-Za-z\u00c0-\u024f]", t)
    if not m:
        return tr
    i = m.start()
    j = i
    while j > 0 and (t[j - 1].isalpha() or t[j - 1] in "'-"):
        j -= 1
    k = i + 1
    while k < len(t) and t[k].isalpha():
        k += 1
    word = t[j:k].lower()  # v2.4.7: pełny pierwszy wyraz — bez tego „SÓD METALICZNY” nie poznało „sód” w _LOWER_KEEP
    if word in _LOWER_KEEP or word.rstrip(".") in _ABBR_KEEP:
        return tr
    if t[i].isupper():
        return tr
    return t[:i] + t[i].upper() + t[i + 1:]



# ===========================================================================
# Normalizacja odczytu
# ===========================================================================
_SUBD = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")



_APOS = str.maketrans("\u2018\u2019\u02bc", "'''")  # v2.6.0: apostrofy typograficzne -> ASCII



_DIG_ASCII = str.maketrans("₀₁₂₃₄₅₆₇₈₉⁰¹²³⁴⁵⁶⁷⁸⁹", "01234567890123456789")

_CHEM_ELEMENTS = frozenset({
    "H", "He", "Li", "Be", "B", "C", "N", "O", "F", "Ne", "Na", "Mg", "Al", "Si", "P", "S", "Cl", "Ar",
    "K", "Ca", "Sc", "Ti", "V", "Cr", "Mn", "Fe", "Co", "Ni", "Cu", "Zn", "Ga", "Ge", "As", "Se", "Br", "Kr",
    "Rb", "Sr", "Y", "Zr", "Nb", "Mo", "Tc", "Ru", "Rh", "Pd", "Ag", "Cd", "In", "Sn", "Sb", "Te", "I", "Xe",
    "Cs", "Ba", "La", "Ce", "Pr", "Nd", "Pm", "Sm", "Eu", "Gd", "Tb", "Dy", "Ho", "Er", "Tm", "Yb", "Lu",
    "Hf", "Ta", "W", "Re", "Os", "Ir", "Pt", "Au", "Hg", "Tl", "Pb", "Bi", "Po", "At", "Rn",
    "Fr", "Ra", "Ac", "Th", "Pa", "U", "Np", "Pu", "Am", "Cm", "Bk", "Cf", "Es", "Fm", "Md", "No", "Lr",
    "Rf", "Db", "Sg", "Bh", "Hs", "Mt", "Ds", "Rg", "Cn", "Nh", "Fl", "Mc", "Lv", "Ts", "Og",
})



def _is_chem_token(core: str) -> bool:
    """v2.8.0: odróżnia prawdziwy wzór chemiczny (H2O, C8H18, Ca(OH)2, O2) od oznaczeń typu A4, MP3, U235, B12."""
    if not (re.fullmatch(r"\d*(?:[A-Z][a-z]?\d*|\(|\))+", core)
            and re.search(r"[A-Z]", core) and re.search(r"[A-Za-z)]\d", core)):
        return False
    elems = re.findall(r"[A-Z][a-z]?", core)
    if not elems or not all(e in _CHEM_ELEMENTS for e in elems):
        return False
    if len(elems) == 1 and "(" not in core:
        nums = [int(n) for n in re.findall(r"(?<=[A-Za-z])(\d+)", core)]
        if any(n > 8 and n not in (60, 70) for n in nums):
            return False
    return True



def normalize_ocr(t: str) -> str:
    # v2.6.0: apostrofy typograficzne wewnatrz tekstu -> ASCII ('Sun Tzu’s' -> "Sun Tzu's").
    #         Zamiana PRZED strip — cudzyslowy i apostrofy na samych krawdziach i tak sa potem obcinane.
    raw_t = (t or "").translate(_APOS).strip()
    # v2.8.0: zachowaj końcowy znak stóp/cali/minut kątowych po cyfrze (5' 10", 12', 30′), gdy nie otwierał cudzysłowu
    keep_unit_tail = ""
    if len(raw_t) >= 2 and raw_t[-1] in ("'", '"', "′", "″") and raw_t[-2].isdigit() and raw_t[0] not in ('"', "'", "‘", "“"):
        keep_unit_tail = raw_t[-1]
        raw_t = raw_t[:-1]
    t = raw_t.strip('"\'‘’′″`´.,\u201c\u201d').strip() + keep_unit_tail  # v2.6.0: + cudzyslowy typograficzne
    t = re.sub(r"<\|?image\|?>|<\|[^>]+?\|>", "", t, flags=re.I).strip()  # v2.4.12: specjalne tokeny VLM
    if t.upper() in ("NONE", "N/A", ""):
        return ""
    t = re.sub(r"(?:^|\s)[|¦]+(?=\s|$)", " ", t).strip()  # v2.1: linie tabeli czytane jako „|”
    t = re.sub(r"\s{2,}", " ", t)
    # v2.4.4: rozstrzelone tytuły okładek („D R A G O N”, „G A T E”, „O P E N I N G”) → pełny wyraz
    if re.fullmatch(r"[A-Za-z](?: [A-Za-z]){2,}", t) and len(set(t.replace(" ", "").upper())) >= 3:
        t = t.replace(" ", "")
    t = re.sub(r"_\{?(\d+)\}?", lambda m: m.group(1).translate(_SUBD), t)
    toks = []
    for tok in t.split():
        core = tok.strip("(),.;:")
        if _is_chem_token(core):
            tok = re.sub(r"(?<=[A-Za-z)])(\d+)", lambda m: m.group(1).translate(_SUBD), tok)
        toks.append(tok)
    return " ".join(toks).strip("_").strip()  # v2.4.12: podkreślnik linii odnośnika („_Level 5” → „Level 5”)



def _plain(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch)).replace("ł", "l")
    return re.sub(r"[^\w]+", " ", t).strip()



def _join_lines(texts: list[str]) -> str:
    out = ""
    for t in texts:
        if not t:
            continue
        out = (out[:-1] + t) if out.endswith("-") and t[:1].islower() else (out + " " + t if out else t)
    return out.strip()



def _same_letters(a: str, b: str) -> bool:
    """Wzór „przetłumaczony” na wzór (OSO → OSO₃⁻) = bez zmian."""
    # v2.4.12: polski znak diakrytyczny w TŁUMACZENIU (a), którego nie ma w ORYGINALE (b) = prawdziwy polski
    #          tekst (MATERIAL → MATERIAŁ, SIGNAL → SYGNAŁ), a NIE kopia angielskiego.
    if set(re.findall(r"[ąćęłńóśźż]", (a or "").lower())) - set(re.findall(r"[ąćęłńóśźż]", (b or "").lower())):
        return False
    la, lb = re.sub(r"[^a-z]", "", _plain(a)), re.sub(r"[^a-z]", "", _plain(b))
    if not la or not lb:
        return _plain(a) == _plain(b)  # v2.4: pisma niełacińskie (ZH/AR) nie mogą dawać fałszywego "" == ""
    if la == lb:
        return True
    # v2.4.12: dopasowanie rozmyte TYLKO gdy tłumaczenie ma cyfry/indeksy/znaki ładunku (OSO → OSO₃⁻).
    #          Dla zwykłych słów odrzucało krótkie WERSALIKI przetłumaczone poprawnie (MAT → MATA, LAMP → LAMPA).
    if re.search(r"[\d₀-₉⁰-⁹⁺⁻]", b or ""):
        return (difflib.SequenceMatcher(None, la, lb).ratio() >= 0.8 and len(lb) <= 6
                and not re.search(r"[a-z]{2}", re.sub(r"[A-Z]", "", b)))
    return False



_RE_NUMERAL = re.compile(r"(?<![\w.,])(\d{1,4})(\s+)([A-Za-zĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]*)")



_PLURAL_NOM = {"stron": "strony", "kolumn": "kolumny", "faz": "fazy", "próbek": "próbki",
               "probówek": "probówki", "roztworów": "roztwory", "atomów": "atomy",
               "cząsteczek": "cząsteczki", "jonów": "jony", "lat": "lata", "miesięcy": "miesiące",
               "godzin": "godziny", "minut": "minuty", "sekund": "sekundy", "dni": "dni", "tygodni": "tygodnie"}

_GENITIVE_PREPS = frozenset({"od", "do", "z", "ze", "bez", "ok", "około", "poniżej", "powyżej", "wśród"})



def _plur_after_numeral(tr: str) -> str:
    """v2.4.7 / v2.8.0: po liczebniku z końcówką 2–4 (poza *12–*14, ułamkami i przyimkami dopełniacza)
    polski wymaga mianownika l. mnogiej: „24 godzin” -> „24 godziny”, ale „24 min” i „do 24 godzin” bez zmian."""
    def repl(m: re.Match) -> str:
        num, sp, word = m.group(1), m.group(2), m.group(3)
        n_val = int(num)
        if (n_val % 10) not in (2, 3, 4) or 12 <= (n_val % 100) <= 14:
            return m.group(0)
        prev_m = re.search(r"([A-Za-zĄĆĘŁŃÓŚŹŻa-ząćęłńóśźż.]+)\s*$", tr[:m.start()])
        if prev_m and prev_m.group(1).lower().rstrip(".") in _GENITIVE_PREPS:
            return m.group(0)
        low = word.lower()
        new = _PLURAL_NOM.get(low)
        if not new or new == low:
            return m.group(0)
        if word.isupper():
            new = new.upper()
        elif word[0].isupper():
            new = new.capitalize()
        return num + sp + new

    return _RE_NUMERAL.sub(repl, tr)



_RE_ZN_HALLUC = re.compile(r"Zn\s*[A-Za-z]?\w*|cynku\b|cynkow\w*|cynk\b", re.IGNORECASE)



def _drop_zn_hallucination(src: str, tr: str) -> str:
    """v2.4.7: Gemma wstawia „siarczan cynku / ZnSO₄” z przykładu w prompcie, gdy w oryginale cynku nie ma.
    Lepiej zostawić napis w oryginale (pusty wynik) niż wpisać chemikaliu, którego na obrazku nie ma."""
    s = (src or "").lower()
    if "zn" in s or "zinc" in s or "cynk" in s:
        return tr
    if not re.search(r"cynk|zns", tr, re.IGNORECASE):
        return tr
    out = _RE_ZN_HALLUC.sub(" ", tr)
    out = re.sub(r"\s{2,}", " ", out).strip(" ,;:-")
    return out



_RE_ZNSO_HALLUC = re.compile(r"硫酸锌|Zn\s*SO\s*₄|Zn\s*SO\b", re.IGNORECASE)



def _ocr_hallucination(t: str, h: int, page_txt: str = "") -> bool:
    """v2.4.10 / v2.4.11: qwen3-vl-4b potrafi zwrócić wzór wyciągnięty z pamięci („硫酸锌: ZnSO₄”
    na sherlock_holmes_zh.png #32). Lepiej zostawić napis w oryginale niż wpisać chemikaliu, którego
    na obrazku nie ma. v2.4.11: 硫酸锌 odrzucane ZAWSZE (także na dużym wycinku, h=21/45); samo „ZnSO…”
    odrzucane, gdy wycinek drobny (h <= 22) LUB tekst zawiera CJK LUB cała strona jest głównie CJK."""
    if not t or not _RE_ZNSO_HALLUC.search(t):
        return False
    if "硫酸锌" in t:  # chińska nazwa z halucynowanego przykładu — zawsze fałszywa
        return True
    if (h or 0) <= 22:  # samo „ZnSO…” na drobnym wycinku = nieczytelny artefakt
        return True
    if _RE_CJK.search(t):  # ten sam wzór w otoczeniu znaków CJK = halucynacja
        return True
    if page_txt:
        cjk_n = len(_RE_CJK.findall(page_txt))
        all_n = len(re.sub(r"\s+", "", page_txt))
        if all_n and cjk_n / all_n >= 0.3:  # strona (ilustracja) w większości CJK
            return True
    return False



def fix_translation(src: str, tr: str, lang: str = "pl") -> str:
    """Wielka/mała litera na początku jak w oryginale (Gas → Gaz, ethanol → etanol)."""
    tr = (tr or "").strip()
    if not tr or not src:
        return tr
    tr = _drop_zn_hallucination(src, tr)  # v2.4.7
    if not tr:
        return tr
    if lang == "pl":
        tr = _plur_after_numeral(tr)  # v2.4.7 / v2.8.0: tylko dla języka polskiego
    if _caps(src) and not _caps(tr):
        return tr.upper()  # v2.1: etykieta WERSALIKAMI zostaje wersalikami (TEMPLE → SKROŃ)
    s0 = next((c for c in src if c.isalpha()), "")
    t_i = next((i for i, c in enumerate(tr) if c.isalpha()), None)
    if s0 and t_i is not None:
        c = tr[t_i]
        c = c.upper() if s0.isupper() else (c.lower() if not tr[t_i:t_i + 2].isupper() else c)
        tr = tr[:t_i] + c + tr[t_i + 1:]
    return tr



_ARTICLE_ONLY = {"THE", "A", "AN", "OF"}



def _dup_preposition(b: dict, tr: str, blocks: list[dict]) -> bool:
    """v2.4.7: w wyśrodkowanym pionowym stosie tytułowym (THE / ART / OF / WAR) przyimek nie ma swojego polskiego
    odpowiednika — Gemma oddaje go słowem z sąsiedniego bloku („OF” → „WOJNY” nad „WAR” → „WOJNY”).
    Taki blok zamalowujemy tłem, ale NIE wpisujemy powtórzonego słowa (inaczej tytuł czyta się „WOJNY WOJNY”)."""
    src = (b.get("text") or "").strip().upper()
    if src not in _ARTICLE_ONLY:
        return False
    words = [w for w in re.split(r"[^A-Za-z\u00c0-\u024f]+", _plain(tr or "")) if w]
    if not words:
        return True  # puste tłumaczenie przyimka = nie ma czego wpisywać
    bx0, by0, bx1, by1 = b["box"]
    for o in blocks:
        if o is b or o.get("vertical") or o.get("angled"):
            continue
        ox0, oy0, ox1, oy1 = o["box"]
        if not (oy0 >= by1 - 2 or oy1 <= by0 + 2):
            continue  # tylko bloki pionowo nad/pod — stos tytułowy, nie kolumna obok
        # v2.4.12: stos tytułowy bywa wyrównany do LEWEJ (nie do środka) — wtedy liczymy wspólne
        #          pokrycie poziome, żeby „The”/„Time” nie dublowało „Czas”/„Czas” (comics_2_en.jpg).
        centered = abs((ox0 + ox1) / 2 - (bx0 + bx1) / 2) <= 0.35 * max(bx1 - bx0, ox1 - ox0)
        h_overlap = min(bx1, ox1) - max(bx0, ox0) >= 0.5 * min(bx1 - bx0, ox1 - ox0)
        if not (centered or h_overlap):
            continue
        owords = [w for w in re.split(r"[^a-z\u00c0-\u024f]+", _plain(o.get("translation") or "").lower()) if w]
        if owords and all(w.lower() in owords for w in words):
            return True
    return False



_RE_NEW_LABEL = re.compile(r"^[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]+\b")



_RE_BULLET = re.compile(r"^\s*(?:[•·▪●◦*–-]\s|\d{1,2}[.)]?\s+[A-ZĄĆĘŁŃÓŚŹŻ])")

# v2.11.2 (7G): początek numerowanego punktu instrukcji ('1 Test...', '11 If no burning...')
#               oraz wiersz kontynuacji zaczynający się od liczby z małym słowem ('15 minutes, swallow...', '0.25 cup...')
_RE_LIST_ITEM_START = re.compile(r"^\s*(\d{1,2})(?:[.)])?\s+[A-ZĄĆĘŁŃÓŚŹŻ]")
_RE_NONNUM_BULLET = re.compile(r"^\s*[•·▪●◦*–-]\s")
_RE_DIGIT_CONT = re.compile(r"^\d+(?:[.,/-]\d+)?%?\s+[a-ząćęłńóśźż]")



_CONNECT = {"OF", "TO", "AND", "OR", "THE", "A", "AN", "IN", "ON", "AT", "FOR", "WITH", "FROM", "BY", "INTO", "OVER",
            "UNDER", "IS", "ARE", "AS", "THAN", "NOT", "BUT", "&"}



def _caps(t: str) -> bool:
    letters = [c for c in t if c.isalpha()]
    return len(letters) >= 2 and all(c.isupper() for c in letters)



def _new_label(prev: str, t: str) -> bool:
    """Czy linia t zaczyna nowy napis (a nie kontynuuje poprzedniego)?"""
    if _RE_BULLET.match(t):
        return True  # punkt listy „•”, krok „2 Pass a stick”
    if _RE_NEW_LABEL.match(t):
        return True  # „Captive” pod „Trailing”, „No conductivity” pod „ethanol”
    if _caps(prev) and _caps(t):
        # etykiety WERSALIKAMI jedna pod drugą („TEMPLE” / „SIDE OF JAW”) — osobne, chyba że zdanie się urywa
        last, first = prev.split()[-1].upper(), t.split()[0].upper()
        if prev.rstrip().endswith(("-", ",", "/")) or last in _CONNECT or first in _CONNECT:
            return False
        return True
    return False



def load_glossary(path: str) -> dict:
    g = {}
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    a, b = line.split("=", 1)
                    if a.strip() and b.strip():
                        g[a.strip()] = b.strip()
    return g


# v2.9.3 (4C): zdania/podtytuly rozbite na kilka linii ('The definitive interpretation of / Sun Tzu's...',
#              'A simple lying-down routine for / everyone')
_SENT_TAILS = frozenset({
    "of", "for", "the", "a", "an", "and", "or", "to", "in", "on", "with", "from", "by", "into",
    "at", "as", "that", "which", "who", "over", "under", "between", "through", "without", "within", "about",
})


def is_sentence_continuation(prev_txt: str, next_txt: str, is_chain_start: bool = True) -> bool:
    """v2.9.3 (4C) / v2.11.2 (7G): True, gdy dwie sąsiednie linie tworzą jedno rozbite zdanie lub punkt instrukcji
    (pierwsza nie kończy się kropką, zaczyna wielką literą lub numerem punktu '11 If...', ma >= 3 słowa i kończy
    na przyimku/spójniku albo następna zaczyna małą literą lub liczbą z małym słowem jak '15 minutes, swallow...').
    Nowy punkt listy ('12 Wait...') i wypunktowanie ('• ...') w `next_txt` zawsze zwracają False."""
    p, n = (prev_txt or "").strip(), (next_txt or "").strip()
    if not p or not n:
        return False
    if _RE_CJK.search(p) or _RE_RTL.search(p) or _RE_CJK.search(n) or _RE_RTL.search(n):
        return False
    if _caps(p) or _caps(n) or _RE_NONNUM_BULLET.match(p) or _RE_BULLET.match(n):
        return False
    if p[-1] in ".!?:;":
        return False
    if is_chain_start:
        p_body = re.sub(r"^\s*\d{1,2}[.)]?\s+", "", p)
        if not p_body or not (p_body[0].isalpha() and p_body[0].isupper()) or len(p_body.split()) < 3:
            return False
    last_w = re.sub(r"[^\w'-]+$", "", p.split()[-1]).lower()
    if last_w in _SENT_TAILS:
        return True
    if _RE_DIGIT_CONT.match(n):
        return True
    return bool(n[0].isalpha() and n[0].islower())


def split_sentence_proportional(tr_text: str, orig_widths: list[float], measure_fn=None) -> list[str]:
    """v2.9.3 (4C.1): rozklada przetlumaczone zdanie na tyle samo linii co oryginal, proporcjonalnie
    do szerokosci linii oryginalu; granica podzialu WYLACZNIE na spacji."""
    n = max(1, len(orig_widths))
    words = [w for w in (tr_text or "").strip().split() if w]
    if not words:
        return [""] * n
    if n == 1:
        return [" ".join(words)]
    if len(words) <= n:
        return words + [""] * (n - len(words))
    m_fn = measure_fn or (lambda s: float(len(s)))
    w_arr = [max(1.0, float(m_fn(w))) for w in words]
    sp = max(0.5, float(m_fn(" ")))

    def wid(i: int, j: int) -> float:
        return sum(w_arr[i:j]) + sp * max(0, j - i - 1)

    orig_pos = [max(1.0, float(x)) for x in orig_widths]
    tot_orig = sum(orig_pos)
    tot_tr = sum(w_arr) + sp * max(0, len(words) - n)
    targets = [tot_tr * (ow / tot_orig) for ow in orig_pos]

    m = len(words)
    INF = 1e30
    best = [[INF] * (m + 1) for _ in range(n + 1)]
    cut = [[0] * (m + 1) for _ in range(n + 1)]
    best[0][0] = 0.0
    for k in range(1, n + 1):
        tgt = targets[k - 1]
        for j in range(k, m - (n - k) + 1):
            for i in range(k - 1, j):
                prev_cost = best[k - 1][i]
                if prev_cost >= INF:
                    continue
                seg_w = wid(i, j)
                cost = prev_cost + (seg_w - tgt) ** 2
                if cost < best[k][j]:
                    best[k][j] = cost
                    cut[k][j] = i
    res: list[str] = []
    j = m
    for k in range(n, 0, -1):
        i = cut[k][j]
        res.append(" ".join(words[i:j]))
        j = i
    return res[::-1]


def format_sentence_lines(full_src: str, full_tr: str, orig_widths: list[float],
                          lang: str = "pl", big_first: bool = False, measure_fn=None) -> list[str]:
    """v2.9.3 (4C.2) / v2.11.1 (5K): wielka litera / force_title_case TYLKO na poczatku pierwszej linii
    calego zdania lub 2-liniowej etykiety; usuwa zduplikowane sasiednie slowa (np. 'Liczba liczba Avogadra'
    -> 'Liczba Avogadra'), zeby to samo slowo nie powtorzylo sie w obu liniach."""
    tr = fix_translation(full_src, full_tr, lang=lang)
    tr = force_title_case(full_src, tr, big=big_first)
    n_lines = max(1, len(orig_widths))
    if not tr:
        return [""] * n_lines
    raw_words = [w for w in tr.split() if w]
    dedup_words: list[str] = []
    for w in raw_words:
        w_norm = re.sub(r"[^\w]+", "", w, flags=re.UNICODE).lower()
        prev_norm = re.sub(r"[^\w]+", "", dedup_words[-1], flags=re.UNICODE).lower() if dedup_words else ""
        if w_norm and w_norm == prev_norm:
            continue
        dedup_words.append(w)
    lines = split_sentence_proportional(" ".join(dedup_words), orig_widths, measure_fn=measure_fn)
    # v2.11.2 (7G): usuwanie powtórzonego wyrazu między 1. i 2. linią TYLKO dla krótkich 2-liniowych etykiet
    #               (<= 4 słowa, bez kropek/przecinków, np. "Avogadro's / number" -> "Liczba / Avogadra").
    #               W wielowyrazowych zdaniach instrukcji ('...trzymaj przez 15 minut. Nie połykaj') wycinało 'Nie'!
    if (len(lines) == 2 and lines[0] and lines[1]
            and len(dedup_words) <= 4 and not any(ch in tr for ch in ".!?;,")):
        seen0 = {
            re.sub(r"[^\w]+", "", tok, flags=re.UNICODE).lower()
            for tok in lines[0].split()
            if len(re.sub(r"[^\w]+", "", tok, flags=re.UNICODE)) >= 3
        }
        kept1 = [
            tok for tok in lines[1].split()
            if re.sub(r"[^\w]+", "", tok, flags=re.UNICODE).lower() not in seen0
        ]
        if kept1 and len(kept1) != len(lines[1].split()):
            lines[1] = " ".join(kept1)
    return lines


# ===========================================================================
# v2.12.0 (7H.2 + 7H.3): SŁOWNIK POLSKI HUNSPELL (pl_PL offline: spylls lub
#                        czysty evaluator PFX/SFX sjp.pl) + KONTEKST RYCINY
# ===========================================================================
_SPELL_ABBR_SKIP = frozenset({
    "rys", "fig", "tab", "red", "wyd", "wlk", "usa", "ok", "np", "itp", "itd", "pkt", "str", "ust", "poz",
    "min", "max", "mol", "cal", "kcal", "ltd", "inc", "prof", "dr", "mgr", "inż", "hab", "ul", "al", "tzn",
    "tj", "wg", "tzw", "ang", "łac", "chiń", "arab", "jap", "niem", "franc", "hiszp", "ros", "bryt", "amer",
    "płd", "płn", "wsch", "zach", "śr", "wew", "zew", "św", "rozdz", "cz", "art", "par", "lit", "nr",
})

_RE_ROMAN_NUM = re.compile(r"^[IVXLCDM]{2,7}$")
_RE_FIG_CAPTION = re.compile(
    r"^\s*(?:Figure|Fig\.?|Table|Tab\.?|Chart|Plate|Rys\.?|Rysunek|Tabela)\s*[\dA-Za-z.-]*\s*[:.\-–—]?\s+\S+",
    re.IGNORECASE,
)
_RE_PINYIN_SYLLABLES = re.compile(r"^[A-Z]{1,6}(?:\s+[A-Z]{1,6}){3,}$")


def _default_pl_dict_candidates() -> list[str]:
    """Zwraca listę ścieżek bazowych (bez rozszerzenia .aff/.dic) do lokalnego słownika Hunspell pl_PL."""
    here = os.path.dirname(os.path.abspath(__file__))
    cands: list[str] = []
    env_d = (os.environ.get("AIOCR_PL_DICT_DIR") or "").strip()
    if env_d:
        cands.append(os.path.join(env_d, "pl_PL"))
    import sys as _sys
    if getattr(_sys, "frozen", False):
        exe_dir = os.path.dirname(_sys.executable)
        cands.append(os.path.join(exe_dir, "slownik_pl", "pl_PL"))
        meipass = getattr(_sys, "_MEIPASS", "")
        if meipass:
            cands.append(os.path.join(meipass, "slownik_pl", "pl_PL"))
    cands.append(os.path.join(here, "slownik_pl", "pl_PL"))
    cands.append(r"C:\Program Files\LibreOffice\share\extensions\dict-pl\pl_PL")
    cands.append(r"C:\Program Files (x86)\LibreOffice\share\extensions\dict-pl\pl_PL")
    cands.append("/usr/share/hunspell/pl_PL")
    cands.append("/usr/share/myspell/dicts/pl_PL")
    return cands


class PolishSpellchecker:
    """v2.12.0 (7H.2): offline'owy korektor pisowni polskiej oparty o Hunspell `pl_PL` (licencja GPL/LGPL/MPL).

    Kolejność prób:
      1) `spylls.hunspell.Dictionary.from_files(...)`, jeśli pakiet `spylls` jest zainstalowany,
      2) wbudowany czysty evaluator reguł `PFX`/`SFX` Hunspell bezpośrednio na plikach `pl_PL.aff` + `pl_PL.dic`,
      3) bezpieczny fallback (`available = False`) — gdy brak plików słownika, silnik działa jak dotychczas.
    """

    def __init__(self, dict_base: str | None = None):
        self.available = False
        self.backend = "none"
        self.dict_base = ""
        self._spylls_dict = None
        self._stems: dict[str, str] = {}
        self._sfx_by_end: dict[str, list[tuple[str, bool, str, re.Pattern | None]]] = {}
        self._pfx_list: list[tuple[str, bool, str, str, re.Pattern | None]] = []
        self._max_sfx = 0
        self._cache: dict[str, bool] = {}

        bases = [dict_base] if dict_base is not None else _default_pl_dict_candidates()
        chosen = ""
        for b in bases:
            if b and os.path.isfile(b + ".aff") and os.path.isfile(b + ".dic"):
                chosen = b
                break
        if not chosen:
            return
        self.dict_base = chosen

        # 1) Spróbuj spylls, jeśli jest dostępny w środowisku
        try:
            from spylls.hunspell import Dictionary as _SpyllsDict  # type: ignore
            self._spylls_dict = _SpyllsDict.from_files(chosen)
            self.available = True
            self.backend = "spylls"
            return
        except Exception:
            self._spylls_dict = None

        # 2) Wbudowany czysty czytnik Hunspell PFX/SFX dla pl_PL.aff / pl_PL.dic
        try:
            self._load_hunspell_files(chosen + ".aff", chosen + ".dic")
            self.available = bool(self._stems)
            if self.available:
                self.backend = "hunspell_native"
        except Exception:
            self.available = False
            self.backend = "none"

    def _load_hunspell_files(self, aff_path: str, dic_path: str) -> None:
        enc = "iso-8859-2"
        with open(aff_path, "rb") as fb:
            head = fb.read(512).decode("ascii", errors="ignore")
        m_enc = re.search(r"^\s*SET\s+([A-Za-z0-9_-]+)", head, re.M)
        if m_enc:
            raw_e = m_enc.group(1).strip().upper()
            enc = "iso-8859-2" if raw_e in ("ISO8859-2", "ISO-8859-2") else raw_e.lower()

        pfx_rules: dict[str, tuple[bool, list[tuple[str, str, re.Pattern | None]]]] = {}
        sfx_by_end: dict[str, list[tuple[str, bool, str, re.Pattern | None]]] = {}
        cur: tuple[str, str, bool] | None = None
        with open(aff_path, encoding=enc, errors="replace") as f:
            for ln in f:
                parts = ln.strip().split()
                if (
                    len(parts) == 4
                    and parts[0] in ("PFX", "SFX")
                    and parts[2] in ("Y", "N")
                    and parts[3].isdigit()
                ):
                    cur = (parts[0], parts[1], parts[2] == "Y")
                    if parts[0] == "PFX":
                        pfx_rules[parts[1]] = (parts[2] == "Y", [])
                elif len(parts) >= 5 and parts[0] in ("PFX", "SFX") and cur and parts[1] == cur[1]:
                    kind, flg, cross = cur
                    strip = "" if parts[2] == "0" else parts[2]
                    add = "" if parts[3] == "0" else parts[3]
                    cond = parts[4]
                    if kind == "PFX":
                        rx = None if cond == "." else re.compile("^" + cond)
                        pfx_rules[flg][1].append((strip, add, rx))
                    else:
                        rx = None if cond == "." else re.compile(cond + "$")
                        sfx_by_end.setdefault(add, []).append((flg, cross, strip, rx))

        stems: dict[str, str] = {}
        with open(dic_path, encoding=enc, errors="replace") as f:
            first = f.readline()
            if first and not first.strip().isdigit():
                s0 = first.rstrip("\r\n")
                if s0:
                    w0, fl0 = s0.split("/", 1) if "/" in s0 else (s0, "")
                    stems[w0] = fl0
            for ln in f:
                s = ln.rstrip("\r\n")
                if not s:
                    continue
                w, fl = s.split("/", 1) if "/" in s else (s, "")
                prev = stems.get(w)
                stems[w] = (prev + fl) if prev is not None else fl

        self._stems = stems
        self._sfx_by_end = sfx_by_end
        self._max_sfx = max((len(k) for k in sfx_by_end), default=0)
        self._pfx_list = [
            (flg, cross, strip, add, rx)
            for flg, (cross, rules) in pfx_rules.items()
            for (strip, add, rx) in rules
        ]

    def _check_exact_native(self, word: str) -> bool:
        stems = self._stems
        if word in stems:
            return True
        wl = len(word)
        sfx_by_end = self._sfx_by_end
        max_sfx = self._max_sfx
        for k in range(min(max_sfx, wl) + 1):
            end = word[wl - k:] if k else ""
            for flg, _cross, strip, rx in sfx_by_end.get(end, ()):
                stem = word[:wl - k] + strip
                fl = stems.get(stem)
                if fl is not None and flg in fl and (rx is None or rx.search(stem)):
                    return True
        for pflg, pcross, pstrip, padd, prx in self._pfx_list:
            if padd and not word.startswith(padd):
                continue
            rem = pstrip + word[len(padd):]
            fl = stems.get(rem)
            if fl is not None and pflg in fl and (prx is None or prx.match(rem)):
                return True
            if pcross:
                rl = len(rem)
                for k in range(min(max_sfx, rl) + 1):
                    end = rem[rl - k:] if k else ""
                    for sflg, scross, sstrip, srx in sfx_by_end.get(end, ()):
                        if not scross:
                            continue
                        stem = rem[:rl - k] + sstrip
                        fl2 = stems.get(stem)
                        if fl2 is not None and pflg in fl2 and sflg in fl2:
                            if (prx is None or prx.match(stem)) and (srx is None or srx.search(stem)):
                                return True
        return False

    def check(self, word: str) -> bool:
        if not self.available:
            return True
        w = (word or "").strip()
        if not w:
            return True
        cached = self._cache.get(w)
        if cached is not None:
            return cached
        if self._spylls_dict is not None:
            ok = bool(
                self._spylls_dict.lookup(w)
                or self._spylls_dict.lookup(w.lower())
                or self._spylls_dict.lookup(w.lower().capitalize())
            )
        else:
            wl = w.lower()
            wc = wl.capitalize()
            ok = (
                self._check_exact_native(w)
                or (wl != w and self._check_exact_native(wl))
                or (wc != w and wc != wl and self._check_exact_native(wc))
            )
        if len(self._cache) < 30000:
            self._cache[w] = ok
        return ok

    def suggest(self, word: str, limit: int = 4) -> list[str]:
        """v2.12.0 (7H.2): szybkie podpowiedzi słownikowe (brakujące/nadmiarowe polskie znaki diakrytyczne + 1 edycja)."""
        if not self.available:
            return []
        w = (word or "").strip()
        if not w:
            return []
        is_up = w.isupper()
        is_cap = w[0].isupper() and not is_up
        if self._spylls_dict is not None:
            try:
                out_s = []
                for s in self._spylls_dict.suggest(w):
                    f = s.upper() if is_up else (s.capitalize() if is_cap else s)
                    if f not in out_s:
                        out_s.append(f)
                    if len(out_s) >= limit:
                        break
                return out_s
            except Exception:
                return []

        import itertools as _it
        diac_map = {
            "a": ("a", "ą"), "ą": ("ą", "a"),
            "c": ("c", "ć"), "ć": ("ć", "c"),
            "e": ("e", "ę"), "ę": ("ę", "e"),
            "l": ("l", "ł"), "ł": ("ł", "l"),
            "n": ("n", "ń"), "ń": ("ń", "n"),
            "o": ("o", "ó"), "ó": ("ó", "o"),
            "s": ("s", "ś"), "ś": ("ś", "s"),
            "z": ("z", "ż", "ź"), "ż": ("ż", "z", "ź"), "ź": ("ź", "z", "ż"),
        }
        wl = w.lower()
        out: list[str] = []

        def _fmt(c: str) -> str:
            return c.upper() if is_up else (c.capitalize() if is_cap else c)

        # 1) Korekta polskich znaków diakrytycznych (OSOB -> OSÓB, SNIEGOWY -> ŚNIEGOWY, sprawdźaj -> sprawdzaj)
        pos_idxs = [idx for idx, ch in enumerate(wl) if ch in diac_map]
        if 1 <= len(pos_idxs) <= 5:
            opts = [diac_map.get(ch, (ch,)) for ch in wl]
            for tup in _it.product(*opts):
                cand = "".join(tup)
                if cand != wl and self.check(cand):
                    fc = _fmt(cand)
                    if fc not in out:
                        out.append(fc)
                    if len(out) >= limit:
                        return out
        elif len(pos_idxs) > 5:
            # Pojedyncza podmiana diakrytyka na każdej pozycji
            for idx in pos_idxs:
                for alt in diac_map[wl[idx]]:
                    if alt == wl[idx]:
                        continue
                    cand = wl[:idx] + alt + wl[idx + 1:]
                    if self.check(cand):
                        fc = _fmt(cand)
                        if fc not in out:
                            out.append(fc)
                        if len(out) >= limit:
                            return out

        # 2) Odległość 1 edycji: NAJPIERW podmiana 1 litery tej samej długości (Strachę -> Stracha, PRZEGRADA -> PRZEGRODA),
        #    potem usunięcie 1 litery (aby 'Stachę' nie wyprzedzało 'Stracha').
        if len(wl) <= 16:
            alpha = "aąbcćdeęfghijklłmnńoóprsśtuwyzźż"
            for i in range(len(wl)):
                orig_ch = wl[i]
                for ch in alpha:
                    if ch == orig_ch:
                        continue
                    cand_rep = wl[:i] + ch + wl[i + 1:]
                    if self.check(cand_rep):
                        fc = _fmt(cand_rep)
                        if fc not in out:
                            out.append(fc)
                        if len(out) >= limit:
                            return out
            for i in range(len(wl)):
                cand_del = wl[:i] + wl[i + 1:]
                if len(cand_del) >= 3 and self.check(cand_del):
                    fc = _fmt(cand_del)
                    if fc not in out:
                        out.append(fc)
                    if len(out) >= limit:
                        return out
        # 3) Podpowiedź rozdzielenia dwóch sklejonych polskich słów (np. 'żaglitratów' -> człon 'żagli ...')
        if len(wl) >= 8 and len(out) < limit:
            for k_sp in range(4, len(wl) - 3):
                left_w, right_w = wl[:k_sp], wl[k_sp:]
                if self.check(left_w) and self.check(right_w):
                    fc = _fmt(left_w) + " " + (right_w.upper() if is_up else right_w)
                    if fc not in out:
                        out.append(fc)
                    if len(out) >= limit:
                        return out
        return out[:limit]

    def unique_diacritic_fix(self, word: str) -> str:
        """v2.12.0 (7H.2): jeśli słowo nie należy do słownika pl_PL, a istnieje DOKŁADNIE JEDNA jego forma
        w słowniku różniąca się wyłącznie polskimi znakami diakrytycznymi (np. OSOB -> OSÓB, SNIEGOWY -> ŚNIEGOWY,
        sprawdźaj -> sprawdzaj), zwraca tę jednoznaczną formę; w przeciwnym razie zwraca `""`."""
        if not self.available:
            return ""
        w = (word or "").strip()
        if len(w) < 3 or self.check(w):
            return ""
        import itertools as _it
        diac_map = {
            "a": ("a", "ą"), "ą": ("ą", "a"),
            "c": ("c", "ć"), "ć": ("ć", "c"),
            "e": ("e", "ę"), "ę": ("ę", "e"),
            "l": ("l", "ł"), "ł": ("ł", "l"),
            "n": ("n", "ń"), "ń": ("ń", "n"),
            "o": ("o", "ó"), "ó": ("ó", "o"),
            "s": ("s", "ś"), "ś": ("ś", "s"),
            "z": ("z", "ż", "ź"), "ż": ("ż", "z", "ź"), "ź": ("ź", "z", "ż"),
        }
        wl = w.lower()
        pos_idxs = [idx for idx, ch in enumerate(wl) if ch in diac_map]
        if not (1 <= len(pos_idxs) <= 5):
            return ""
        is_up = w.isupper()
        is_cap = w[0].isupper() and not is_up
        matches: set[str] = set()
        opts = [diac_map.get(ch, (ch,)) for ch in wl]
        for tup in _it.product(*opts):
            cand = "".join(tup)
            if cand != wl and self.check(cand):
                matches.add(cand)
                if len(matches) > 1:
                    return ""
        if len(matches) == 1:
            only = next(iter(matches))
            return only.upper() if is_up else (only.capitalize() if is_cap else only)
        return ""


_PL_SPELL_SINGLETON: PolishSpellchecker | None = None
_SPELL_GLOSS_WORDS_CACHE: frozenset[str] | None = None


def get_polish_spellchecker() -> PolishSpellchecker:
    """v2.12.0 (7H.2): leniwie inicjalizowany singleton słownika polskiego Hunspell `pl_PL`."""
    global _PL_SPELL_SINGLETON
    if _PL_SPELL_SINGLETON is None:
        _PL_SPELL_SINGLETON = PolishSpellchecker()
    return _PL_SPELL_SINGLETON


def _get_spell_glossary_words(glossary: dict | None = None) -> frozenset[str]:
    global _SPELL_GLOSS_WORDS_CACHE
    if _SPELL_GLOSS_WORDS_CACHE is None:
        g_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aiocr_glosariusz.txt")
        base_g = load_glossary(g_path) if os.path.isfile(g_path) else {}
        base_w = {
            w.lower()
            for kv in list(base_g.keys()) + list(base_g.values())
            for w in re.findall(r"[^\W\d_]+", kv, re.UNICODE)
            if len(w) >= 2
        }
        _SPELL_GLOSS_WORDS_CACHE = frozenset(base_w)
    if not glossary:
        return _SPELL_GLOSS_WORDS_CACHE
    extra_w = {
        w.lower()
        for kv in [str(k) for k in glossary.keys()] + [str(v) for v in glossary.values()]
        for w in re.findall(r"[^\W\d_]+", kv, re.UNICODE)
        if len(w) >= 2
    }
    return frozenset(_SPELL_GLOSS_WORDS_CACHE | extra_w)


def find_unknown_polish_words(
    src: str,
    tr: str,
    glossary: dict | None = None,
    spell: PolishSpellchecker | None = None,
) -> list[str]:
    """v2.12.0 (7H.2): zwraca listę nieznanych/błędnych słów w polskim tłumaczeniu `tr` (do JEDNEJ ponownej próby).

    Pomija słowa z glosariusza, słowa ze źródła `src`, skróty/jednostki/wzory oraz odmienione nazwy własne ze źródła.
    Brak słownika (`spell.available == False`) -> zawsze zwraca `[]` ('Brak słownika = działa jak dziś').
    """
    t = (tr or "").strip()
    if not t:
        return []
    checker = spell if spell is not None else get_polish_spellchecker()
    if not checker.available:
        return []

    s = (src or "").strip()
    gloss_words = _get_spell_glossary_words(glossary)
    src_words = {w.lower() for w in re.findall(r"[^\W\d_]+", s, re.UNICODE) if len(w) >= 2}
    # Rdzenie nazw własnych zapisanych wielką literą (MixedCase) w oryginale (np. Morlocks -> morlock -> Morlocków,
    # Bella -> bell -> Belli, Atabrine -> atabr -> Atabryna). Nie bierzemy słów CAŁYMI WERSALIKAMI (np. ORIGINAL),
    # żeby kalki typu ORIGINALNEGO nadal były wykrywane.
    src_proper_stems: set[str] = set()
    for pw in re.findall(r"\b[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźż]{2,}\b", s):
        pl = pw.lower()
        stem_len = max(4, len(pl) - 2) if len(pl) >= 5 else len(pl)
        src_proper_stems.add(pl[:stem_len])
        src_proper_stems.add(pl[:stem_len].replace("i", "y"))

    src_non_latin = bool(_RE_NON_LATIN.search(s))
    unknown: list[str] = []
    seen_low: set[str] = set()

    for idx_m, m in enumerate(re.finditer(r"[^\W\d_]{3,}", t, re.UNICODE)):
        w = m.group(0)
        wl = w.lower()
        if wl in seen_low:
            continue
        if wl in _SPELL_ABBR_SKIP or wl in _UNIT_WORDS or wl in _IUPAC_PL_WORDS or wl in gloss_words or wl in src_words:
            continue
        if _RE_ROMAN_NUM.match(w) or _is_chem_token(w):
            continue
        if any(wl.startswith(st) or wl.replace("y", "i").startswith(st) for st in src_proper_stems if len(st) >= 4):
            continue
        # Proper nouns / capitalized names in mid-sentence (MixedCase, e.g. Tübingenie, Schönbartu, Frankfurta,
        # Bartholomäusa, Wen Zhong) should not trigger expensive pl_PL spellcheck retries.
        prefix_before = t[:m.start()].rstrip()
        at_clause_start = (
            idx_m == 0
            or not prefix_before
            or prefix_before[-1] in ".!?:;•*–—([\"„«"
            or bool(re.fullmatch(r"\d{1,2}[.)]?", prefix_before))
        )
        if w[0].isupper() and w[1:].islower():
            if not at_clause_start or (src_non_latin and len(s) <= 5 and len(t.split()) == 1):
                continue

        # Dodatkowy test wycieku angielskiej l. pojedynczej obok polskiego słowa w etykiecie WERSALIKAMI
        # (np. 'PERSONS' w src -> 'OSOB PERSON' w tr, gdzie 'person' formalnie istnieje jako D. lm. od 'persona')
        is_en_singular_leak = (
            w.isupper()
            and len(wl) >= 5
            and wl not in src_words
            and ((wl + "s") in src_words or (wl + "es") in src_words)
        )

        if is_en_singular_leak or not checker.check(w):
            seen_low.add(wl)
            unknown.append(w)

    return unknown


def restore_missing_polish_diacritics(
    src: str,
    tr: str,
    glossary: dict | None = None,
    spell: PolishSpellchecker | None = None,
) -> str:
    """v2.12.0 (7H.2): po dogrywce słownikowej uzupełnia wyłącznie JEDNOZNACZNE brakujące/błędne polskie
    znaki diakrytyczne w słowach nadal nieznanych słownikowi pl_PL (np. OSOB -> OSÓB, SNIEGOWY -> ŚNIEGOWY,
    sprawdźaj -> sprawdzaj), z zachowaniem wszystkich wykluczeń (glosariusz, źródło, nazwy własne)."""
    t = (tr or "").strip()
    if not t:
        return tr
    checker = spell if spell is not None else get_polish_spellchecker()
    if not checker.available:
        return tr
    unk = set(find_unknown_polish_words(src, t, glossary=glossary, spell=checker))
    if not unk:
        return tr
    repl_map: dict[str, str] = {}
    for uw in unk:
        fixed = checker.unique_diacritic_fix(uw)
        if fixed and fixed != uw:
            repl_map[uw] = fixed
    if not repl_map:
        return tr

    def _sub_tok(m: re.Match) -> str:
        tok = m.group(0)
        return repl_map.get(tok, tok)

    return re.sub(r"[^\W\d_]{3,}", _sub_tok, t, flags=re.UNICODE)


def _is_cjk_pinyin_line(text: str, page_has_cjk: bool) -> bool:
    """v2.12.0 (7H.1 / 7H.3): czy napis na okładce/stronie z pismem CJK to wielosylabowy zapis Hanyu Pinyin
    (np. 'FU ER MO SI TAN AN JI'), który powinien zostać przetłumaczony znaczeniowo zamiast zostać 'bez zmian'."""
    if not page_has_cjk:
        return False
    s = re.sub(r"\s+", " ", (text or "").strip())
    if not _RE_PINYIN_SYLLABLES.match(s):
        return False
    toks = s.split()
    return len(toks) >= 4 and sum(len(x) <= 4 for x in toks) >= len(toks) - 1


def build_figure_context(all_texts: list[str] | None, base_context: str = "") -> str:
    """v2.12.0 (7H.3): wyznacza pełny kontekst ilustracji (typ książki/ryciny + podpis rysunku / temat strony)
    przekazywany do modelu tłumaczącego ZARÓWNO w zapytaniu zbiorczym, JAK I dla pojedynczej etykiety."""
    base = (base_context or "illustrated book").strip()
    texts = [re.sub(r"\s+", " ", (t or "").strip()) for t in (all_texts or []) if (t or "").strip()]
    if not texts:
        return base

    joined = " ".join(texts)
    low_j = joined.lower()

    # 1) Podpis rysunku / tabeli ('Figure 8-2. Fish with poisonous flesh', 'Figure 12-1. Lashing clubs'...)
    captions: list[str] = []
    for t in texts:
        if _RE_FIG_CAPTION.match(t) and len(t) <= 140 and t not in captions:
            captions.append(t)

    # 2) Rozpoznanie domeny / typu książki po słownictwie na stronie
    has_cjk = bool(_RE_CJK.search(joined))
    has_rtl = bool(_RE_RTL.search(joined))
    domain = base
    if captions or any(k in low_j for k in (
        "shelter", "lashing", "edibility", "splint", "deadfall", "poisonous flesh",
        "tinder", "kindling", "raft", "signal mirror", "parachute", "victim", "frostbite", "chill temperature",
    )):
        domain = "survival / field manual (technical, botanical or zoological illustration)"
    elif any(k in low_j for k in (
        "molar mass", "molarity", "conductivity", "cation", "lewis acid", "avogadro", "stoichiometric",
    )):
        domain = "chemistry textbook diagram"
    elif has_cjk:
        domain = "Chinese illustrated book / book cover"
    elif has_rtl:
        domain = "Arabic illustrated book page"
    elif any(k in low_j for k in ("land of oz", "wizard", "morlocks", "sneak away", "time traveler", "gentleman 1")):
        domain = "illustrated comic / story page (use canonical target-language names for classic fairy-tale and literary characters)"
    elif any(k in low_j for k in ("translated from", "edition", "central banking", "secrets of natural energy")):
        domain = "book cover"

    parts = [domain]
    if base and base.lower() not in domain.lower() and base.lower() not in ("illustrated book", "textbook"):
        parts.insert(0, base)

    if captions:
        parts.append("Figure caption: " + "; ".join(captions[:2]))
    elif has_cjk:
        cjk_titles = [t for t in texts if len(_RE_CJK.findall(t)) >= 3 and len(t) <= 40]
        if cjk_titles:
            parts.append("Book / page title context: " + " | ".join(cjk_titles[:3]))
    else:
        # Na stronie komiksowej lub okładce bez 'Figure X-Y' dołącz pierwsze zdanie narracyjne / tytuł główny
        lead_sents = [
            t for t in texts
            if 18 <= len(t) <= 110 and len(t.split()) >= 4
            and not _RE_NUMERIC.match(t)
        ]
        if lead_sents:
            parts.append("Page subject context: " + lead_sents[0])

    return " | ".join(parts)
