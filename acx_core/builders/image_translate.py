"""Phase 2b (beta): illustration label translation on COPIES of book images.

v2 (2026-12-12) — the protocol proven in TEST/image_text_probe.py + TEST/image_text_replace.py:
  1. Detection (Vision): plain lines ``y1|x1|y2|x2|text`` (Gemma) / ``x1|y1|x2|y2|text`` (Qwen-VL), 0..1000 grid;
     Gemma JSON wrappers ({"id","output"}, "box_2d") are understood too. Numbers, symbols, chemical formulas,
     isotopes and units are filtered out without AI.
  2. Verification (Vision): a crop of every candidate box is read again — the label is kept only when the
     crop really contains that text (protects against boxes placed on the wrong spot).
  3. Translation (text only, no image): one short request per illustration with the book glossary
     (Gemma -> DeepSeek -> Gemini -> ... -> Google Translate).
  4. Rendering (Pillow, no image generation): only the letter pixels are erased on a uniform background
     (leader lines and axes are protected), the translation is written with the original size, colour,
     weight and anchor; too long -> smaller font (min. 70%) or 2 lines when there is free room; otherwise
     the label stays original. The written label is read back by the Vision model (mismatch -> original).
A read/parse error is NEVER cached (status "error"), so a later --rebuild retries it. Originals: _orig_img/.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import base64
import difflib
import io
import json
import logging
import os
import re
import shutil
import unicodedata
from typing import Callable, Sequence

logger = logging.getLogger(__name__)

CACHE_VERSION = "v6"  # v6: spaces from pixel gaps, uniform label size, isolated read-back; v5: OCR clean-up (CJK artefacts, leader dashes, row fragments), exact bg colour; v4: engine in the key (…|v4|ocr = RapidOCR, …|v4|ai = AIOCR); v3: box snapping + second look
# RapidOCR results have their own key version: v7 = vertical labels written on a rotated crop, 'untranslated'
# labels keep the original (old …|v6|ocr entries are re-checked locally, 0 Vision tokens; AIOCR keeps …|v6|ai)
OCR_CACHE_VERSION = "v7"
MIN_IMAGE_CONFIDENCE_RATIO = 1.0   # "all or nothing": every word label of an illustration must be replaceable
MIN_LABEL_CONFIDENCE = 0.85        # kept for compatibility (verification similarity threshold below)
MIN_BG_UNIFORM = 0.85              # share of the ring around a label that has the background colour
MIN_VERIFY_SIM = 0.75              # crop read vs. detected text
MIN_RENDER_SIM = 0.80              # read-back of the written translation
MIN_OCR_SCORE = 0.82               # RapidOCR lines below this are noise (waves, lines, tiny marks) and are ignored
MAX_TILT_DEG = 5.0                 # tilted labels (along arrows) are not rewritten yet
MIN_TEXT_PX = 9
MIN_IMAGE_WIDTH = 110
MIN_IMAGE_HEIGHT = 70
MIN_IMAGE_AREA = 12000
MAX_LABELS_PER_IMAGE = 24
READ_SIDE = 1280

# ---------------------------------------------------------------------------------------------- prompts
PROMPT_READ = (
    "Find every piece of readable text in this figure: labels, titles, legends, axis titles, callouts, "
    "numbers and symbols.\n"
    "For EACH text block output ONE line in this exact format:\n"
    "{FMT}|text\n"
    "{CORNERS} of a tight box around that text, as integers normalized to 0-1000 "
    "(y from the top, x from the left edge of the image).\n"
    "A label written on 2-3 lines is ONE block: one box around all its lines, text joined with a space.\n"
    "Copy the text exactly as printed (do not translate, do not correct).\n"
    "Do NOT use JSON, do NOT add ids, do NOT use code blocks. Output only these plain lines, one per text block. "
    "If there is no text at all, output: NONE"
)
PROMPT_VERIFY = (
    "Read the text in this small image crop exactly as printed. Output only that text, nothing else. "
    "If there is no readable text, output: NONE"
)
PROMPT_REFINE = (
    "This image is a zoomed-in crop of a figure. Find the text \"{TEXT}\" in it.\n"
    "Output ONE line in this exact format: {FMT}\n"
    "= a tight box around that text, integers normalized to 0-1000 relative to THIS crop "
    "(y from the top, x from the left).\n"
    "If that text is not visible in this crop, output: NONE\n"
    "Do NOT use JSON. Output only the one line."
)
PROMPT_TRANSLATE = (
    "You translate short text labels taken from ONE illustration in a science/technical book into {lang}.\n"
    "All labels of this illustration (for context):\n{all_labels}\n"
    "{gloss}"
    "Translate the labels with the terms a specialist would use, keep them AS SHORT as the original "
    "(the translation must fit in the same place), keep the capitalisation style, keep chemical formulas, "
    "symbols and numbers unchanged, add no quotes or notes.\n"
    "The labels were read by OCR: spaces between words may be missing (e.g. 'Molarmass' = 'Molar mass', "
    "'Openend' = 'Open end') and 'l'/'I' may be confused ('lonic' = 'Ionic'). Translate the intended words "
    "and ALWAYS write the translation with normal spaces between words.\n"
    "Answer with exactly one line per label in the form: number|translation\n{todo}"
)

# ------------------------------------------------------------------------------- "do not translate" filter
_GREEK = "αβγδεζηθικλμνξοπρστυφχψωΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ"
_RE_NUMERIC = re.compile(r"^[\s\d.,:;+\-−–±×·/*=<>()\[\]%°′″'\"^_~]+$")
_RE_SHORT_SYMBOL = re.compile(r"^\(?[A-Za-z" + _GREEK + r"][\d'′₀-₉⁰-⁹]*\)?[.:]?$")
_RE_CHEM = re.compile(r"^(?:\d*(?:[A-Z][a-z]?[\d₀-₉⁰-⁹¹²³]*)+(?:[⁰-⁹¹²³]*[⁺⁻]|\s*[+\-−]|\^?\d*[+\-−])?)+$")
_RE_ISOTOPE = re.compile(r"^[A-Z][a-z]?\s*[-–]\s*\d{1,3}$")
_RE_UNIT = re.compile(
    r"^[\d.,\s]*(?:m|cm|mm|km|nm|pm|μm|Å|s|ms|min|h|a|y|yr|kg|g|mg|mol|K|°C|°F|J|kJ|cal|kcal|N|Pa|kPa|atm|"
    r"mmHg|torr|Torr|L|mL|μL|dm|V|A|W|Hz|kHz|MHz|GHz|eV|keV|MeV|GeV|M|Bq|Ci|Gy|Sv|in|ft|lb|mi|oz)\.?"
    r"(?:\s*[/·]\s*(?:m|s|kg|mol|K|L|min|h)|[\d⁻⁰-⁹-]*)*(?:\s*[" + _GREEK + r"])?$"
)
_RE_ISO_NOTATION = re.compile(r"^(?:\d{1,3}\s+\d{1,3}\s*[A-Z][a-z]?|[A-Z][a-z]?\s*\d{1,3}\s+\d{1,3}|\d{1,3}\s*[A-Z][a-z]?\s*\d{0,3})$")
_UNIT_WORDS = {
    "ev", "kev", "mev", "gev", "mol", "kj", "cal", "kcal", "atm", "mmhg", "torr", "pa", "kpa", "hz", "khz", "mhz",
    "ghz", "min", "yr", "ml", "mg", "kg", "cm", "mm", "km", "nm", "pm", "in", "ft", "lb", "mi", "oz", "bq", "ci",
    "gy", "sv", "ms", "μm", "μl", "dm", "wt", "ppm", "ppb",
}
_RE_ION = re.compile(r"^(?:[A-Z][a-z]?[\d₀-₉]*){1,4}(?:\^?[\d⁰-⁹¹²³]*[+\-−⁺⁻])$")
_RE_ELEMENT = re.compile(r"^[A-Z][a-z]$")
_RE_STATE_SUFFIX = re.compile(r"\s*\((?:g|l|s|aq|mol|g/mol)\)\s*$")
_RE_CAPS2 = re.compile(r"^[A-Z][A-Z]?$|^[A-Z]{2}$")
_RE_FORMULA = re.compile(r"[=^_\\]|(?:\b[a-zA-Z]\s*[+\-×/]\s*[a-zA-Z0-9]\b)")
_RE_WORD = re.compile(r"[^\W\d_]{2,}")


def no_translate_reason(text: str) -> str:
    """'' when the label holds words worth translating; otherwise the reason (number, symbol, formula…)."""
    t = (text or "").strip()
    if not t:
        return "empty"
    if _RE_NUMERIC.match(t):
        return "number"
    if _RE_SHORT_SYMBOL.match(t) or (len(t) <= 2 and not t.isalpha()) or all(c in _GREEK + " ()" for c in t):
        return "symbol"
    if _RE_ISO_NOTATION.match(t):
        return "isotope"
    if re.search(r"[\d%]", t) and all(w.lower() in _UNIT_WORDS for w in _RE_WORD.findall(t)):
        return "unit"
    if _RE_ISOTOPE.match(t):
        return "isotope"
    if _RE_UNIT.match(t):
        return "unit"
    words = _RE_WORD.findall(t)
    if _RE_ION.match(t) or (len(t) == 2 and _RE_CAPS2.match(t)) or _RE_ELEMENT.match(t):
        return "chemical"
    t_core = _RE_STATE_SUFFIX.sub("", t).strip()
    if t_core != t and t_core and " " not in t_core and _RE_CHEM.match(t_core):
        return "chemical"
    if " " not in t and _RE_CHEM.match(t) and (
            any(ch.isdigit() or ch in "₀₁₂₃₄₅₆₇₈₉⁺⁻¹²³" for ch in t)
            or (sum(ch.isupper() for ch in t) >= 2 and any(ch.islower() for ch in t) and len(t) <= 8)):
        return "chemical"
    if _RE_FORMULA.search(t) and len(words) <= 1:
        return "formula"
    if not words:
        return "no_words"
    toks = t.split()
    if len(toks) >= 2 and all(no_translate_reason(tok) for tok in toks):
        return "chemical"  # "CO2- Na+", "H2O NaCl"
    return ""


def _norm_txt(t: str) -> str:
    return re.sub(r"[^\w]+", " ", (t or "").lower()).strip()


def _strip_acc(s: str) -> str:
    s = (s or "").replace("ł", "l").replace("Ł", "L").replace("ø", "o").replace("đ", "d")
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


# ---------------------------------------------------------------------------------------- data classes
@dataclass
class LabelBox:
    """Single detected text label on an illustration (bbox in pixels: x1, y1, x2, y2)."""

    text: str
    translation: str
    bbox: tuple[int, int, int, int]
    confidence: float = 1.0
    bg_uniform: bool = True
    status: str = ""
    info: dict = field(default_factory=dict)


def _is_label_ready(lb: LabelBox, min_confidence: float = MIN_LABEL_CONFIDENCE) -> bool:
    if lb.confidence < min_confidence or not lb.bg_uniform:
        return False
    if not (lb.text or "").strip() or not (lb.translation or "").strip():
        return False
    x1, y1, x2, y2 = lb.bbox
    return (x2 - x1) >= 8 and (y2 - y1) >= 8


def evaluate_image_labels_gate(
    labels: Sequence[LabelBox],
    min_confidence: float = MIN_LABEL_CONFIDENCE,
    min_ready_ratio: float = MIN_IMAGE_CONFIDENCE_RATIO,
) -> dict:
    """allow=True when at least one label is ready AND the ready share reaches min_ready_ratio."""
    total = len(labels)
    if total == 0:
        return {"allow": False, "total": 0, "ready": 0, "ratio": 0.0, "reason": "no_labels"}
    ready = sum(1 for lb in labels if _is_label_ready(lb, min_confidence=min_confidence))
    ratio = ready / total
    allow = ready > 0 and ratio >= min_ready_ratio
    return {"allow": allow, "total": total, "ready": ready, "ratio": round(ratio, 4),
            "reason": "ok" if allow else (f"below_threshold_{int(round(min_ready_ratio * 100))}pct" if ready else "none_ready")}


# ------------------------------------------------------------------------------------- model responses
_LINE_RE = re.compile(r"^\s*[-*•]?\s*\[?\s*(\d{1,4})\s*[|,]\s*(\d{1,4})\s*[|,]\s*(\d{1,4})\s*[|,]\s*(\d{1,4})\s*\]?\s*[|:]\s*(.+?)\s*$")
_JSON_BOX_RE = re.compile(r'"box_2d"\s*:\s*\[\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\]\s*,\s*"(?:label|text)"\s*:\s*"((?:[^"\\]|\\.)*)"')
_ID_OUT_RE = re.compile(r'\{\s*"id"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"output"\s*:\s*"((?:[^"\\]|\\.)*)"\s*\}')


def box_order_for_model(model_id: str) -> str:
    """'xy' for Qwen-VL (native x1,y1,x2,y2), 'yx' for Gemma and others (y1,x1,y2,x2)."""
    return "xy" if "qwen" in (model_id or "").lower() else "yx"


def read_prompt(order: str) -> str:
    if order == "xy":
        return PROMPT_READ.replace("{FMT}", "x1|y1|x2|y2").replace(
            "{CORNERS}", "x1,y1 = top-left corner, x2,y2 = bottom-right corner")
    return PROMPT_READ.replace("{FMT}", "y1|x1|y2|x2").replace(
        "{CORNERS}", "y1,x1 = top-left corner, y2,x2 = bottom-right corner")


def _clean_model_text(raw: str) -> str:
    raw = re.sub(r"<(?:think|thought)>.*?(?:</(?:think|thought)>|$)", "", raw or "", flags=re.S | re.I)
    return re.sub(r"^\s*```[a-z]*\s*|\s*```\s*$", "", raw.strip())


def parse_read_lines(raw: str, order: str = "yx") -> tuple[list[dict], bool]:
    """→ ([{'box': [y1,x1,y2,x2] (0..1000), 'text'}], understood). understood=False = unknown answer format."""
    txt = _clean_model_text(raw)
    if not txt:
        return [], False
    if re.fullmatch(r"(?i)\W*none\W*", txt) or re.fullmatch(r"\s*(?:\[\s*\]|\{\s*\}|\{\s*\"labels\"\s*:\s*\[\s*\]\s*\})\s*", txt):
        return [], True  # Gemma answers "[]" for a photo without text
    out: list[dict] = []
    for line in txt.splitlines():
        m = _LINE_RE.match(line)
        if m:
            out.append({"box": [int(m.group(i)) for i in range(1, 5)], "text": m.group(5).strip().strip('"'), "o": order})
    if not out:  # Gemma: [{"id": "...", "output": "y1|x1|y2|x2|text"}] or id = box, output = text
        for m in _ID_OUT_RE.finditer(txt):
            try:
                id_s, out_s = json.loads('"' + m.group(1) + '"'), json.loads('"' + m.group(2) + '"')
            except Exception:
                continue
            out_s = re.sub(r"\s*\n\s*", " ", out_s).strip()
            m_out = _LINE_RE.match(out_s)
            m_id = re.match(r"^\s*(\d{1,4})\s*[|,]\s*(\d{1,4})\s*[|,]\s*(\d{1,4})\s*[|,]\s*(\d{1,4})\s*$", id_s)
            if m_out:
                out.append({"box": [int(m_out.group(i)) for i in range(1, 5)], "text": m_out.group(5).strip(), "o": order})
            elif m_id and out_s:
                out.append({"box": [int(m_id.group(i)) for i in range(1, 5)], "text": out_s, "o": order})
    if not out:  # Gemma's own detection JSON: box_2d is always [y1, x1, y2, x2]
        for m in _JSON_BOX_RE.finditer(txt):
            out.append({"box": [int(m.group(i)) for i in range(1, 5)], "text": json.loads('"' + m.group(5) + '"'), "o": "yx"})
    if not out and txt.lstrip().startswith("{") and '"labels"' in txt:
        # legacy v1 JSON {"labels": [{"text", "bbox": [x1,y1,x2,y2]}]} — still understood
        try:
            payload = json.loads(re.search(r"\{.*\}", txt, flags=re.S).group(0))
            for it in payload.get("labels") or []:
                bb = it.get("bbox")
                if isinstance(bb, (list, tuple)) and len(bb) == 4 and it.get("text"):
                    vals = [float(v) for v in bb]
                    if max(vals) <= 1.05:
                        vals = [v * 1000 for v in vals]
                    out.append({"box": [int(vals[0]), int(vals[1]), int(vals[2]), int(vals[3])], "text": str(it["text"]),
                                "o": "xy", "translation": str(it.get("translation") or "")})
        except Exception:
            pass
    clean = []
    for it in out:
        b = it["box"]
        y1, x1, y2, x2 = (b[1], b[0], b[3], b[2]) if it.get("o") == "xy" else tuple(b)
        y1, y2 = min(y1, y2), max(y1, y2)
        x1, x2 = min(x1, x2), max(x1, x2)
        if max(y2, x2) > 1000 or y2 - y1 < 3 or x2 - x1 < 3:
            continue
        clean.append({"box": [y1, x1, y2, x2], "text": re.sub(r"\s+", " ", it["text"]).strip(),
                      "translation": it.get("translation", "")})
    return clean, bool(out)


def _box_px(img_size: tuple[int, int], box_yx: list[int]) -> tuple[int, int, int, int]:
    w, h = img_size
    y1, x1, y2, x2 = box_yx
    return int(x1 / 1000 * w), int(y1 / 1000 * h), int(x2 / 1000 * w), int(y2 / 1000 * h)


# ------------------------------------------------------------------------------------- pixel analysis
def _ring_stats(img, box: tuple[int, int, int, int], ring: int = 4, ignore_lines: bool = True):
    """Strip around the box → (dominant colour, share of pixels close to it)."""
    w, h = img.size
    l, t, r, b = box
    px: list[tuple[int, int, int]] = []
    runs_all: list[list] = []
    for k, sb in enumerate(((l - ring, t - ring, r + ring, t), (l - ring, b, r + ring, b + ring), (l - ring, t, l, b), (r, t, r + ring, b))):
        sl, st, sr, sbm = max(0, sb[0]), max(0, sb[1]), min(w, sb[2]), min(h, sb[3])
        if sr - sl >= 1 and sbm - st >= 1:
            raw = img.crop((sl, st, sr, sbm)).tobytes()
            cp = list(zip(raw[0::3], raw[1::3], raw[2::3]))
            px.extend(cp)
            cw = sr - sl
            # rows of the top/bottom strip, columns of the left/right strip = lines running along the label
            runs_all.extend([cp[i * cw:(i + 1) * cw] for i in range(sbm - st)] if k < 2 else [cp[i::cw] for i in range(cw)])
    if not px:
        return None
    if ignore_lines:
        res0 = _ring_stats(img, box, ring, ignore_lines=False)
        if res0 and res0[1] < MIN_BG_UNIFORM:
            dom0 = res0[0]
            keep: list = []
            dropped = 0
            for run in runs_all:
                far = sum(1 for c in run if max(abs(c[0] - dom0[0]), abs(c[1] - dom0[1]), abs(c[2] - dom0[2])) > 22)
                if len(run) >= 6 and far >= 0.85 * len(run):
                    dropped += len(run)  # a straight line (arrow shaft, box border) along the label
                else:
                    keep.extend(run)
            if keep and dropped <= 0.5 * len(px):
                px = keep
    buckets: dict[tuple[int, int, int], int] = {}
    for c in px:
        k = (c[0] >> 4, c[1] >> 4, c[2] >> 4)
        buckets[k] = buckets.get(k, 0) + 1
    kb = max(buckets, key=buckets.get)
    near = [c for c in px if abs((c[0] >> 4) - kb[0]) <= 1 and abs((c[1] >> 4) - kb[1]) <= 1 and abs((c[2] >> 4) - kb[2]) <= 1]
    # the most frequent exact colour, not an average: an average (254 on a 255 page) leaves a visible
    # letter-shaped "ghost" after erasing, amplified by JPEG compression of the PDF
    cnt: dict[tuple[int, int, int], int] = {}
    for c in near:
        cnt[c] = cnt.get(c, 0) + 1
    mode_c = max(cnt, key=cnt.get)
    dom = mode_c if cnt[mode_c] >= 0.3 * len(near) else tuple(int(sum(c[i] for c in near) / len(near)) for i in range(3))
    close = sum(1 for c in px if max(abs(c[0] - dom[0]), abs(c[1] - dom[1]), abs(c[2] - dom[2])) <= 22) / len(px)
    return dom, close


def _text_mask(img, box, bg, thr: int = 48):
    from PIL import Image, ImageChops

    crop = img.crop(box)
    diff = ImageChops.difference(crop, Image.new("RGB", crop.size, bg)).convert("L")
    return diff.point(lambda v: 255 if v > thr else 0)


def _strip_lines(mask, h: int):
    """Removes thin long lines (leader lines, axes) from a text mask; letters touching a line stay letters."""
    w, hh = mask.size
    px = mask.load()
    out = mask.copy()
    po = out.load()
    lim = max(12, int(1.2 * h))
    for y in range(hh):
        x = 0
        while x < w:
            if not px[x, y]:
                x += 1
                continue
            x0 = x
            while x < w and px[x, y]:
                x += 1
            if x - x0 < lim:
                continue
            for xx in range(x0, x):
                if not any(px[xx, yy] for yy in range(max(0, y - 6), min(hh, y + 7)) if abs(yy - y) > 2):
                    for dy in (-2, -1, 0, 1, 2):
                        if 0 <= y + dy < hh:
                            po[xx, y + dy] = 0
    for x in range(w):
        y = 0
        while y < hh:
            if not px[x, y]:
                y += 1
                continue
            y0 = y
            while y < hh and px[x, y]:
                y += 1
            if y - y0 < max(lim, int(1.6 * h)):
                continue
            for yy in range(y0, y):
                if not any(px[xx, yy] for xx in range(max(0, x - 6), min(w, x + 7)) if abs(xx - x) > 2):
                    for dx in (-2, -1, 0, 1, 2):
                        if 0 <= x + dx < w:
                            po[x + dx, yy] = 0
    return out


def exact_text_box(orig, box, bg, exact: bool = False):
    """Own tight box of the letters around a model box: thin lines removed, cut-off letters pulled in.
    → (tight [l,t,r,b], erase mask, hard mask, erase box) or (None, None, None, None)."""
    from PIL import Image, ImageChops, ImageFilter

    l, t, r, b = box
    W, H = orig.size
    h = max(4, b - t)
    # the model box can be much lower than the letters (Qwen-VL: 8 px for 22 px text) — the letter height
    # decides what counts as a "long thin line", so it is measured from the pixels around the box
    dv = 2 if exact else max(4, int(0.6 * h))
    probe_box = (max(0, l), max(0, t - dv), min(W, r), min(H, b + dv))
    pb = _text_mask(orig, probe_box, bg).getbbox()
    if pb:
        h = max(h, min(2 * h + 2 * dv, pb[3] - pb[1]))
    ex = max(6, h)
    R = (max(0, l - 2 * ex), max(0, t - ex), min(W, r + 2 * ex), min(H, b + ex))
    hx = max(ex, 3 * h)
    RB = (max(0, l - hx), R[1], min(W, r + hx), R[3])
    mraw = _text_mask(orig, RB, bg)
    mb = _strip_lines(mraw, h)
    cropbox = (R[0] - RB[0], 0, R[2] - RB[0], R[3] - R[1])
    m = mb.crop(cropbox)
    lines_px = ImageChops.subtract(mraw, mb).filter(ImageFilter.MaxFilter(3)).crop(cropbox)
    mw, mh = m.size
    cl, ct, cr, cb = l - R[0], t - R[1], r - R[0], b - R[1]
    seed = m.crop((cl, ct, cr, cb)).getbbox()
    if not seed:
        return None, None, None, None
    bl, bt, br, bb = cl + seed[0], ct + seed[1], cl + seed[2], ct + seed[3]
    # exact = OCR box (RapidOCR): only small corrections, never pull in the label printed above/below
    g, gv = (max(2, int(0.15 * h)), 1) if exact else (max(3, int(0.5 * h)), max(2, int(0.25 * h)))
    for _ in range(12):
        ox, oy = max(0, bl - g), max(0, bt - gv)
        sub = m.crop((ox, oy, min(mw, br + g), min(mh, bb + gv))).getbbox()
        if not sub:
            break
        nb = (min(ox + sub[0], bl), min(oy + sub[1], bt), max(ox + sub[2], br), max(oy + sub[3], bb))
        if nb == (bl, bt, br, bb):
            break
        bl, bt, br, bb = nb
    if (br - bl) > 1.8 * max(1, r - l) + 2 * h or (bb - bt) > 1.8 * max(1, b - t):
        return None, None, None, None
    tight = [R[0] + bl, R[1] + bt, R[0] + br, R[1] + bb]
    e = (max(0, bl - 2), max(0, bt - 2), min(mw, br + 2), min(mh, bb + 2))
    ebox = [R[0] + e[0], R[1] + e[1], R[0] + e[2], R[1] + e[3]]
    crop = orig.crop(tuple(ebox))
    soft = ImageChops.difference(crop, Image.new("RGB", crop.size, bg)).convert("L").point(lambda v: 255 if v > 16 else 0)
    emask = ImageChops.subtract(soft.filter(ImageFilter.MaxFilter(3)), lines_px.crop(e))
    return tight, emask, m.crop(e), ebox


def analyse_label(img, box_px, exact: bool = False) -> dict:
    """Background + exact letter box for a candidate label (no AI). The model box is widened step by step
    (up to ~4% of the shorter side) until the ring around it is background and no letter is cut."""
    l0, t0, r0, b0 = box_px
    if r0 - l0 < 2 or b0 - t0 < 2:
        return {"ok": False, "reason": "empty_box"}
    W, H = img.size
    best = None
    pads = ([2, 4] if exact else []) + [max(3, int(min(W, H) * frac)) for frac in (0.006, 0.012, 0.022, 0.04)]
    for pad in pads:  # an OCR box is exact: first look at a narrow ring (a circle / frame close to the text)
        box = (max(0, l0 - pad), max(0, t0 - pad), min(W, r0 + pad), min(H, b0 + pad))
        stats = _ring_stats(img, box)
        if not stats:
            continue
        bg, close = stats
        if close < MIN_BG_UNIFORM:
            if best is None:
                best = {"ok": False, "reason": "busy_bg", "bg_close": round(close, 3)}
            continue
        tight, emask, hmask, ebox = exact_text_box(img, box, bg, exact=exact)
        if not tight:
            best = {"ok": False, "reason": "no_box", "bg_close": round(close, 3)}
            continue
        tw, th = tight[2] - tight[0], tight[3] - tight[1]
        if th < MIN_TEXT_PX:
            return {"ok": False, "reason": "small"}
        if th > 1.6 * max(1, tw) and not exact:
            return {"ok": False, "reason": "vertical"}
        return {"ok": True, "tw": tw, "th": th, "bg": bg, "bg_close": round(close, 3), "tight": tight, "emask": emask, "hmask": hmask,
                "ebox": ebox}
    return best or {"ok": False, "reason": "empty_box"}


# ------------------------------------------------------------------------------------------- fonts
_FONT_CANDIDATES = {
    "latin": (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\calibri.ttf",
              "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    "cjk": (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf", r"C:\Windows\Fonts\msgothic.ttc",
            r"C:\Windows\Fonts\malgun.ttf", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf"),
}
_CJK_LANGS = {"zh", "ja", "ko"}
_BOLD_OF = {"arial.ttf": "arialbd.ttf", "segoeui.ttf": "segoeuib.ttf", "calibri.ttf": "calibrib.ttf",
            "LiberationSans-Regular.ttf": "LiberationSans-Bold.ttf", "DejaVuSans.ttf": "DejaVuSans-Bold.ttf"}


def _font_path(target_lang: str) -> str:
    group = "cjk" if str(target_lang or "").strip().lower()[:2] in _CJK_LANGS else "latin"
    for p in _FONT_CANDIDATES[group] + _FONT_CANDIDATES["latin"]:
        if os.path.isfile(p):
            return p
    return ""


def _bold_variant(path: str) -> str:
    b = _BOLD_OF.get(os.path.basename(path))
    cand = os.path.join(os.path.dirname(path), b) if b else ""
    return cand if cand and os.path.isfile(cand) else path


def _font(path: str, size: int):
    from PIL import ImageFont

    try:
        return ImageFont.truetype(path, max(6, int(size))) if path else ImageFont.load_default()
    except Exception:
        return ImageFont.load_default()


def _fit_size(path: str, text: str, target: int, axis: str) -> int:
    lo, hi, best = 6, 200, 6
    while lo <= hi:
        mid = (lo + hi) // 2
        l, t, r, b = _font(path, mid).getbbox(text)
        if ((b - t) if axis == "h" else (r - l)) <= target:
            best, lo = mid, mid + 1
        else:
            hi = mid - 1
    return best


def _ref_ink(path: str, text: str, h: int) -> float:
    from PIL import Image, ImageDraw

    f = _font(path, _fit_size(path, text, max(4, h), "h"))
    bb = f.getbbox(text)
    ref = Image.new("L", (max(8, bb[2] - bb[0] + 20), max(8, bb[3] - bb[1] + 20)), 0)
    ImageDraw.Draw(ref).text((10 - bb[0], 10 - bb[1]), text, font=f, fill=255)
    return _ink_ratio(ref.point(lambda v: 255 if v > 48 else 0))


def _detect_bold(hmask, orig_lines: Sequence[str], font_path: str) -> bool:
    """Bold or regular: every printed line is compared with the same text rendered regular and bold at its
    height (same threshold as the letter mask) - the closer one wins, majority of lines decides."""
    bold_path = _bold_variant(font_path)
    if bold_path == font_path:
        return False
    bands = _ink_bands(hmask)
    if len(bands) == len(orig_lines) and len(bands) > 1:
        pairs = [(hmask.crop((0, b0, hmask.width, b1)), t, b1 - b0) for (b0, b1), t in zip(bands, orig_lines)]
    else:
        bb = hmask.getbbox()
        if not bb:
            return False
        pairs = [(hmask, " ".join(orig_lines), bb[3] - bb[1])]
    votes = 0
    for m, t, hh in pairs:
        if not t.strip():
            continue
        o = _ink_ratio(m)
        rr, rb = _ref_ink(font_path, t, hh), _ref_ink(bold_path, t, hh)
        votes += 1 if abs(o - rb) < abs(o - rr) else -1
    return votes > 0


def _band_ink_ratio(mask) -> float:
    """Ink share measured per printed line (a 3-line header is not 'thin' because of the gaps between lines)."""
    bands = _ink_bands(mask)
    if len(bands) < 2:
        return _ink_ratio(mask)
    ink = area = 0
    for b0, b1 in bands:
        band = mask.crop((0, b0, mask.width, b1))
        bb = band.getbbox()
        if bb:
            c = band.crop(bb)
            ink += c.histogram()[255]
            area += c.width * c.height
    return ink / max(1, area)


def _ink_ratio(mask) -> float:
    bb = mask.getbbox()
    if not bb:
        return 0.0
    c = mask.crop(bb)
    return c.histogram()[255] / max(1, c.width * c.height)


def _text_color(img, box, bg) -> tuple[int, int, int]:
    raw = img.crop(box).tobytes()
    px = list(zip(raw[0::3], raw[1::3], raw[2::3]))
    far = [c for c in px if max(abs(c[0] - bg[0]), abs(c[1] - bg[1]), abs(c[2] - bg[2])) > 96]
    if not far:
        lum = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
        return (20, 20, 20) if lum >= 135 else (245, 245, 245)
    far.sort(key=lambda c: abs(c[0] - bg[0]) + abs(c[1] - bg[1]) + abs(c[2] - bg[2]), reverse=True)
    core = far[: max(1, len(far) // 2)]
    return tuple(int(sum(c[i] for c in core) / len(core)) for i in range(3))


def _region_free(orig, rect, bg, allow_rect) -> bool:
    from PIL import Image, ImageChops, ImageDraw

    W, H = orig.size
    l, t, r, b = rect
    if l < 0 or t < 0 or r > W or b > H or r <= l or b <= t:
        return False
    diff = ImageChops.difference(orig.crop(rect), Image.new("RGB", (r - l, b - t), bg)).convert("L").point(
        lambda v: 255 if v > 48 else 0)
    al, at, ar, ab = allow_rect
    ImageDraw.Draw(diff).rectangle((al - l, at - t, ar - l - 1, ab - t - 1), fill=0)
    return diff.histogram()[255] <= max(3, 0.002 * (r - l) * (b - t))


def _overlaps(a, b) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def box_matches_text(text: str, tw: int, th: int, font_path: str) -> bool:
    """The letters found in the box must be able to be this text: written in one line (or two) at the box
    height it would be about as wide as the box. A box on axis numbers or on a drawing fails (e.g. a model
    box for "Energy (kJ)" lying on the 40/35/30 tick labels)."""
    def _w(s: str, hh: int) -> int:
        size = _fit_size(font_path, s, hh, "h")
        bb = _font(font_path, size).getbbox(s)
        return max(1, bb[2] - bb[0])

    one = _w(text, th)
    if 0.55 * one <= tw <= 1.8 * one:
        return True
    words = text.split()
    if len(words) >= 2:
        k = min(range(1, len(words)), key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))))
        two = max(_w(" ".join(words[:k]), int(th / 2.25)), _w(" ".join(words[k:]), int(th / 2.25)))
        if 0.6 * two <= tw <= 1.6 * two:
            return True
    return False


def _ink_bands(mask) -> list[tuple[int, int]]:
    """Horizontal bands of ink rows (printed lines) in a letter mask: [(top, bottom), …]."""
    w, h = mask.size
    px = mask.load()
    rows = [any(px[x, y] for x in range(w)) for y in range(h)]
    bands, y = [], 0
    while y < h:
        if not rows[y]:
            y += 1
            continue
        y0 = y
        while y < h and (rows[y] or (y + 1 < h and rows[y + 1])):
            y += 1
        if y - y0 >= 3:
            bands.append((y0, y))
    return bands


def _split_lines(words: list[str], k: int) -> list[str] | None:
    """Splits words into k lines of similar length (greedy by target length)."""
    if k <= 1 or len(words) < k:
        return None
    total = sum(len(w) for w in words) + len(words) - 1
    target = total / k
    lines, cur = [], []
    for i, w in enumerate(words):
        left_words, left_lines = len(words) - i, k - len(lines)
        if cur and (len(" ".join(cur + [w])) > target * 1.15 or left_words < left_lines) and len(lines) < k - 1:
            lines.append(" ".join(cur))
            cur = []
        cur.append(w)
    lines.append(" ".join(cur))
    return lines if len(lines) == k else None


_SUB_CHARS = "₀₁₂₃₄₅₆₇₈₉"


def _sub_font(f):
    try:
        return f.font_variant(size=max(5, int(f.size * 0.68)))
    except Exception:
        return f


def _rich_runs(text: str) -> list[tuple[str, bool]]:
    runs: list[tuple[str, bool]] = []
    for ch in text:
        sub = ch in _SUB_CHARS
        c = str(_SUB_CHARS.index(ch)) if sub else ch
        if runs and runs[-1][1] == sub:
            runs[-1] = (runs[-1][0] + c, sub)
        else:
            runs.append((c, sub))
    return runs


def _rich_bbox(f, text: str):
    """getbbox() for text with subscript digits (drawn by us with a smaller font, so the font needs no '₂')."""
    if not any(ch in _SUB_CHARS for ch in text):
        return f.getbbox(text)
    fs = _sub_font(f)
    x, x0, y0, x1, y1 = 0, None, None, None, None
    dy = int(f.size * 0.40)
    for run, sub in _rich_runs(text):
        ff = fs if sub else f
        bb = ff.getbbox(run)
        off = dy if sub else 0
        x0 = bb[0] + x if x0 is None else min(x0, bb[0] + x)
        y0 = bb[1] + off if y0 is None else min(y0, bb[1] + off)
        x1 = bb[2] + x if x1 is None else max(x1, bb[2] + x)
        y1 = bb[3] + off if y1 is None else max(y1, bb[3] + off)
        x += ff.getlength(run)
    return (int(x0), int(y0), int(round(x1)), int(y1))


def _fit_size_rich(path: str, text: str, target: int, axis: str) -> int:
    lo, hi = 5, 200
    while lo < hi:
        mid = (lo + hi + 1) // 2
        bb = _rich_bbox(_font(path, mid), text)
        if (bb[3] - bb[1] if axis == "h" else bb[2] - bb[0]) <= target:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _rich_draw(d, xy, text: str, f, fill) -> None:
    if not any(ch in _SUB_CHARS for ch in text):
        d.text(xy, text, font=f, fill=fill)
        return
    fs = _sub_font(f)
    x, y = xy
    dy = int(f.size * 0.40)
    for run, sub in _rich_runs(text):
        ff = fs if sub else f
        d.text((x, y + (dy if sub else 0)), run, font=ff, fill=fill)
        x += ff.getlength(run)


def _split_like(words: list[str], orig_lines: Sequence[str]) -> list[str] | None:
    """Splits the translation into as many lines as the original, with line lengths in the same proportion
    ('ethanol' / 'No conductivity' -> 'etanol' / 'Brak przewodnictwa', not 'etanol Brak' / 'przewodnictwa')."""
    k = len(orig_lines)
    if k <= 1 or len(words) < k:
        return None
    if k > 4 or len(words) > 14:
        return _split_lines(words, k)
    import itertools

    ol = [max(1, len(x)) for x in orig_lines]
    ot = sum(ol)
    best, best_cost = None, None
    for cuts in itertools.combinations(range(1, len(words)), k - 1):
        parts = [" ".join(words[a:b]) for a, b in zip((0,) + cuts, cuts + (len(words),))]
        tl = sum(len(x) for x in parts)
        cost = sum(abs(len(x) / tl - o / ot) for x, o in zip(parts, ol)) + 0.3 * max(len(x) for x in parts) / tl
        if best_cost is None or cost < best_cost:
            best, best_cost = parts, cost
    return best


def render_label(img, orig, text: str, translation: str, an: dict, font_path: str, taken: list,
                 line_texts: Sequence[str] | None = None, check_box: bool = True,
                 max_size: int | None = None) -> tuple[str, dict]:
    """Writes one translated label on img (orig = untouched reference). → (status, info)."""
    from PIL import Image, ImageDraw

    l, t, r, b = an["tight"]
    h = b - t
    bg, emask, hmask, ebox = an["bg"], an["emask"], an["hmask"], tuple(an["ebox"])
    orig_lines = [x for x in (line_texts or []) if x.strip()] or [text]
    n_orig = len(orig_lines)
    if n_orig == 1 and check_box and not box_matches_text(text, r - l, h, font_path):
        return "box_mismatch", {"bg_close": an.get("bg_close")}
    # letter height of ONE printed line and the original line pitch, measured from the ink rows
    h_line, pitch = h, 0
    if n_orig > 1:
        bands = _ink_bands(hmask)
        if len(bands) >= 2:
            hs = sorted(b1 - b0 for b0, b1 in bands)
            h_line = hs[len(hs) // 2]
            tops = [b0 for b0, _ in bands]
            pitch = sorted(tops[i + 1] - tops[i] for i in range(len(tops) - 1))[(len(tops) - 1) // 2]
        else:
            h_line = int(h / (n_orig + 0.25 * (n_orig - 1)))
    longest = max(orig_lines, key=len)
    size_h = _fit_size(font_path, longest, h_line, "h")
    if n_orig > 1:
        bands = _ink_bands(hmask)
        if len(bands) == n_orig:  # each printed line measured against its own text (descenders differ)
            size_h = min(_fit_size(font_path, ln, b1 - b0, "h") for ln, (b0, b1) in zip(orig_lines, bands))
    elif subscript_formulas(longest) != longest:
        # 'Mass of O2': the printed subscript hangs below the baseline -> measure with our own subscripts
        size_h = _fit_size_rich(font_path, subscript_formulas(longest), h_line, "h")
    size_w = int(_fit_size(font_path, longest, r - l, "w") * 1.1)
    size0 = size_w if size_w < 0.75 * size_h else size_h
    if not check_box:
        # OCR text is exact: the printed width of the original line is a second, independent measure of the
        # font size (the letter-height box also contains anti-aliased edge rows -> slightly too big letters)
        size0 = min(size0, max(6, int(_fit_size_rich(font_path, subscript_formulas(longest), r - l, "w") * 1.04)))
    is_bold = _detect_bold(hmask, orig_lines, font_path)
    fpath = _bold_variant(font_path) if is_bold else font_path
    color = _text_color(orig, ebox, bg)
    W, H = orig.width, orig.height

    # centred multi-line original ("Stoichiometric / factor", table headers): lines keep being centred
    centred = False
    if n_orig >= 2:
        exts = []
        for b0, b1 in _ink_bands(hmask):
            bb = hmask.crop((0, b0, hmask.width, b1)).getbbox()
            if bb:
                exts.append((bb[0], bb[2]))
        if len(exts) >= 2:
            lefts = [a for a, _ in exts]
            cents = [(a + c) / 2 for a, c in exts]
            centred = (max(cents) - min(cents)) + 2 < (max(lefts) - min(lefts)) * 0.6

    words = translation.split()
    one = [translation]
    two = _split_lines(words, 2)
    same_n = _split_like(words, orig_lines) if n_orig >= 2 else None
    order: list = []
    if n_orig >= 2:  # a label printed in N lines is first written in N lines, from the same top
        first = same_n or two
        if first:
            order += [(sc, first) for sc in (1.0, 0.92, 0.85, 0.78)]
    order += [(sc, one) for sc in (1.0, 0.92, 0.85, 0.78)]
    if two:  # a one-line label written in two lines must not become twice as tall
        order += [(sc, two) for sc in ((1.0, 0.92, 0.85) if n_orig >= 2 else (0.85, 0.78))]
    more = _split_lines(words, n_orig + 1) if n_orig >= 2 else None
    if more:  # e.g. a 3-line table header whose translation is longer
        order += [(sc, more) for sc in (1.0, 0.92, 0.85)]
    order += [(0.70, one)] + ([(sc, two) for sc in (0.78, 0.70)] if two else [])

    chosen = None
    for scale, lines in order:
        size = max(6, int(size0 * scale))
        if max_size:  # uniform size of the labels of one illustration (second pass)
            size = min(size, max_size)
        f = _font(fpath, size)
        bbs = [_rich_bbox(f, ln) for ln in lines]
        tw = max(bb[2] - bb[0] for bb in bbs)
        lh = max(bb[3] - bb[1] for bb in bbs)
        gap = max(1, int(lh * 0.25))
        step_c = pitch if (pitch and len(lines) == n_orig and pitch >= lh) else lh + gap
        th = lh + step_c * (len(lines) - 1)
        # one-line original: centred on it (also when written in two lines); N-line original: same top
        top = int(round((t + b) / 2 - th / 2)) if (len(lines) == 1 or n_orig == 1) else t
        xs = (l, r - tw, int(round((l + r) / 2 - tw / 2)))
        for x0 in (xs[2], xs[0], xs[1]) if centred else xs:
            rect = (int(x0) - 1, top - 1, int(x0) + tw + 1, top + th + 1)
            if rect[0] < 0 or rect[1] < 0 or rect[2] > W or rect[3] > H or any(_overlaps(rect, o) for o in taken):
                continue
            mx, my = max(3, int(0.3 * h)), max(2, int(0.3 * h))
            # the text itself must fit in the image; the safety margin around it is clipped at the image edge
            # (a label touching the border was rejected as "skip_space" before). Inside the text rect only the
            # own letters may be there; in the margin also what was already that close to the original label
            # (an arrow 4 px above "Multiply by molar mass" does not block the translation)
            mrect = (max(0, rect[0] - mx), max(0, rect[1] - my), min(W, rect[2] + mx), min(H, rect[3] + my))
            near = (ebox[0] - mx, ebox[1] - my, ebox[2] + mx, ebox[3] + my)
            if _region_free(orig, rect, bg, ebox) and _region_free(orig, mrect, bg, near):
                chosen = (size, lines, int(x0), top, rect, f, bbs, lh, gap)
                break
        if chosen:
            break
    if not chosen:
        return "skip_space", {"bg_close": an.get("bg_close")}
    size, lines, x0, top, rect, f, bbs, lh, gap = chosen
    img.paste(Image.new("RGB", emask.size, bg), (ebox[0], ebox[1]), emask)
    d = ImageDraw.Draw(img)
    step = pitch if (pitch and len(lines) == n_orig and pitch >= lh) else lh + gap
    y = top
    bw = max(bb[2] - bb[0] for bb in bbs)
    for ln, bb in zip(lines, bbs):
        xo = int(round((bw - (bb[2] - bb[0])) / 2)) if centred else 0
        _rich_draw(d, (x0 + xo - bb[0], y - bb[1]), ln, f, color)
        y += step
    taken.append(rect)
    return "replaced", {"size": size, "size0": size0, "lines": len(lines), "bold": is_bold, "rect": list(rect),
                        "erase_box": list(ebox), "bg_close": an.get("bg_close")}


_SUB = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
_ELEMENTS = set("""H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr
Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re
Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr""".split())


def subscript_formulas(text: str) -> str:
    """'Masa O2' -> 'Masa O₂': digits inside a chemical formula token are printed as subscripts in figures."""
    def fix(m):
        tok = m.group(0)
        if re.fullmatch(r"\d*(?:[A-Z][a-z]?\d*)+", tok) and re.search(r"[A-Za-z]\d", tok) \
                and all(e in _ELEMENTS for e in re.findall(r"[A-Z][a-z]?", tok)):
            return re.sub(r"(?<=[A-Za-z)])(\d+)", lambda d: d.group(1).translate(_SUB), tok)
        return tok
    return re.sub(r"[A-Za-z0-9]+", fix, text or "")


def same_text_allowed(text: str) -> bool:
    """True when a label may legitimately stay identical in the translation: formulas / symbols ('KCl'),
    one proper name or acronym ('Tucson', 'NASA') and one short word of up to 4 letters ('Gas').
    Any other label returned unchanged by the translator ('Molar mass' -> 'Molar mass') is 'untranslated',
    which keeps the whole illustration original (all or nothing)."""
    t = (text or "").strip()
    if not t or _formula_like(t):
        return True
    toks = t.split()
    words = re.findall(r"[^\W\d_]+", t)
    if len(toks) != 1 or len(words) != 1:
        return False
    w = words[0]
    if len(w) <= 4:
        return True
    # proper name / acronym; a long capitalised "word" is more likely OCR-glued words ('Molarmass')
    return (w.isupper() or w[0].isupper()) and len(w) <= 14


def replace_image_labels_safe(
    src_image_path: str,
    out_image_path: str,
    labels: Sequence[LabelBox],
    target_lang: str = "pl",
    min_confidence: float = MIN_LABEL_CONFIDENCE,
    min_ready_ratio: float = MIN_IMAGE_CONFIDENCE_RATIO,
    verify_fn: Callable | None = None,
    require_all: bool | None = None,
) -> dict:
    """Writes translations of ready labels on a copy (letter pixels only). Gate not met / nothing written →
    the original is copied unchanged. verify_fn(img, rect, translation) -> bool reads a written label back.
    require_all (default: min_ready_ratio >= 1): "all or nothing" — when any label cannot be written,
    the whole illustration stays original (no half-translated diagrams)."""
    if require_all is None:
        require_all = min_ready_ratio >= 0.999
    gate = evaluate_image_labels_gate(labels, min_confidence=min_confidence, min_ready_ratio=min_ready_ratio)

    def _keep(extra: dict) -> dict:
        if os.path.abspath(src_image_path) != os.path.abspath(out_image_path) and os.path.isfile(src_image_path):
            os.makedirs(os.path.dirname(os.path.abspath(out_image_path)), exist_ok=True)
            shutil.copy2(src_image_path, out_image_path)
        return {"applied": False, "kept_original": True, "replaced": 0, **gate, **extra}

    if not gate["allow"]:
        return _keep({})
    from PIL import Image

    with Image.open(src_image_path) as im_in:
        orig = im_in.convert("RGB")
    font_path = _font_path(target_lang)

    def _pass(max_sizes: dict):
        img = orig.copy()
        taken: list = []
        replaced = 0
        for lb in sorted(labels, key=lambda x: (x.bbox[1], x.bbox[0])):
            if lb.status in ("replaced", "verify_failed", "skip_space", "box_mismatch", "rolled_back", "untranslated"):
                lb.status = ""  # a second pass starts again from the same labels
            if not _is_label_ready(lb, min_confidence=min_confidence):
                lb.status = lb.status or "not_ready"
                continue
            if _norm_txt(lb.translation) == _norm_txt(lb.text):
                # 'same' only for texts identical in both languages; anything else was not translated
                lb.status = "same" if same_text_allowed(lb.text) else "untranslated"
                continue
            lb.translation = subscript_formulas(lb.translation)
            if re.search(r"\S{25,}", lb.translation or ""):
                lb.status = "glued"  # words glued together (OCR without spaces copied by the translator)
                continue
            if lb.info.get("rotate") in (90, 270):  # vertical label (RapidOCR): written on a rotated crop
                keep_info = {k: v for k, v in lb.info.items()
                             if k in ("source", "line_texts", "score", "ocr_text", "vertical", "rotate")}
                lb.status, lb.info = _render_rotated(img, orig, lb, lb.info["rotate"], font_path, taken,
                                                     max_sizes.get(id(lb)), verify_fn, keep_info)
                if lb.status == "replaced":
                    replaced += 1
                continue
            an = analyse_label(orig, lb.bbox, exact=lb.info.get("source") == "ocr")
            if not an.get("ok"):
                lb.status = an.get("reason", "skip")
                continue
            before = img.copy()
            keep_info = {k: v for k, v in lb.info.items() if k in ("source", "line_texts", "score", "ocr_text")}
            st, info = render_label(img, orig, lb.text, lb.translation, an, font_path, taken,
                                    line_texts=keep_info.get("line_texts"), check_box=keep_info.get("source") != "ocr",
                                    max_size=max_sizes.get(id(lb)))
            lb.status, lb.info = st, {**keep_info, **info}
            if st == "replaced" and verify_fn is not None:
                try:
                    ok = bool(verify_fn(img, info["rect"], lb.translation))
                except Exception:
                    ok = False
                if not ok:
                    img = before
                    taken.pop()
                    lb.status = "verify_failed"
                    continue
            if lb.status == "replaced":
                replaced += 1
        return img, replaced

    img, replaced = _pass({})
    # one illustration, one letter size: labels printed at (about) the same size in the original get the same
    # size in the translation - the smallest one that fitted in the group ("Pierwsza niezerowa cyfra" x4)
    done = [lb for lb in labels if lb.status == "replaced" and lb.info.get("size0")]
    if len(done) >= 2 and all(lb.status in ("replaced", "same") for lb in labels):
        done.sort(key=lambda x: x.info["size0"])
        groups: list[list] = []
        for lb in done:
            if groups and lb.info["size0"] <= 1.12 * groups[-1][0].info["size0"]:
                groups[-1].append(lb)
            else:
                groups.append([lb])
        max_sizes = {}
        for g in groups:
            if len(g) < 2:
                continue
            sizes = sorted(lb.info["size"] for lb in g)
            med = sizes[len(sizes) // 2]
            # a label squeezed into a very narrow place (a table column) does not shrink all the others
            target = min(x for x in sizes if x >= 0.7 * med)
            if any(lb.info["size"] > 1.08 * target for lb in g):
                for lb in g:
                    max_sizes[id(lb)] = target
        if max_sizes:
            snap = [(lb, lb.status, dict(lb.info), lb.translation) for lb in labels]
            img2, replaced2 = _pass(max_sizes)
            if all(lb.status in ("replaced", "same") for lb in labels):
                img, replaced = img2, replaced2
            else:  # the uniform pass did not fit: keep the first (also complete) result
                for lb, st0, info0, tr0 in snap:
                    lb.status, lb.info, lb.translation = st0, info0, tr0
    failed = [lb for lb in labels if lb.status not in ("replaced", "same")]
    if require_all and failed:
        for lb in labels:
            if lb.status == "replaced":
                lb.status = "rolled_back"
        return _keep({"reason": "not_all_labels", "failed": [f"{lb.text}: {lb.status}" for lb in failed][:8]})
    if not replaced:
        return _keep({"reason": "nothing_written"})
    os.makedirs(os.path.dirname(os.path.abspath(out_image_path)), exist_ok=True)
    img.save(out_image_path)
    return {"applied": True, "kept_original": False, "replaced": replaced, **gate}


# ------------------------------------------------------------------------------------- engines / calls
_REFUSING_ENGINES: set[tuple[str, str]] = set()


def sort_image_vision_chain(vision_chain: Sequence[dict]) -> list[dict]:
    """Gemma / local -> Qwen-VL -> DeepSeek -> Gemini -> others."""
    def _rank(eng: dict) -> int:
        u = (eng.get("api_url") or "").strip().lower()
        m = (eng.get("model_id") or "").strip().lower()
        is_local = u.startswith("http://")
        if "gemma" in m and is_local:
            return 0
        if is_local:
            return 1
        if "gemma" in m:
            return 2
        if "deepseek" in m:
            return 3
        if "gemini" in m:
            return 4
        return 5

    return sorted(list(vision_chain or []), key=_rank)


def _engine_key(eng: dict) -> tuple[str, str]:
    return ((eng.get("api_url") or "").strip().rstrip("/").lower(), (eng.get("model_id") or "").strip().lower())


def _encode(img, max_side: int) -> str:
    rgb = img.convert("RGB").copy()
    rgb.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _vision_call(eng: dict, prompt: str, img, max_side: int, max_tokens: int, call_vision: Callable | None) -> str:
    messages = [{"role": "user", "content": [{"type": "text", "text": prompt},
                                             {"type": "image_url", "image_url": {"url": _encode(img, max_side)}}]}]
    if call_vision is not None:
        return call_vision(eng, messages) or ""
    from acx_core.llm import client as _client

    u = (eng.get("api_url") or "").strip().rstrip("/")
    is_local = u.lower().startswith("http://")
    payload = {"model": eng.get("model_id"), "messages": messages, "max_tokens": max_tokens, "temperature": 0.0}
    return _client.safe_chat_completion(
        u, (eng.get("api_key") or "").strip() or "local", payload,
        idle_timeout=180 if is_local else 60, total_timeout=300 if is_local else 120,
        max_retries=1, use_stream=False, apply_controls=True, apply_temperature=False,
    ) or ""


def _note_engine_error(eng: dict, err: Exception) -> None:
    from acx_core.extractors.media_extractor import _NON_VISION_ENGINES

    low = str(err).lower()
    if any(h in low for h in ("image_url", "vision", "multimodal", "does not support image", "invalid content type",
                              "content must be a string", "unsupported")):
        _NON_VISION_ENGINES.add(_engine_key(eng))
    if any(h in low for h in ("content safety", "safety screening", "content_filter", "content policy")):
        _REFUSING_ENGINES.add(_engine_key(eng))


def _usable(eng: dict) -> bool:
    from acx_core.extractors.media_extractor import _NON_VISION_ENGINES

    k = _engine_key(eng)
    return bool(k[0] and k[1]) and k not in _NON_VISION_ENGINES and k not in _REFUSING_ENGINES


def _read_crop(img, rect, eng, call_vision) -> str:
    from PIL import Image

    l, t, r, b = rect
    pad_x, pad_y = max(8, int((r - l) * 0.15)), max(6, int((b - t) * 0.30))
    crop = img.crop((max(0, l - pad_x), max(0, t - pad_y), min(img.width, r + pad_x), min(img.height, b + pad_y)))
    sc = max(1.0, 512 / max(1, max(crop.size)))
    if sc > 1.0:
        crop = crop.resize((int(crop.width * sc), int(crop.height * sc)), Image.Resampling.LANCZOS)
    raw = _clean_model_text(_vision_call(eng, PROMPT_VERIFY, crop, 768, 100, call_vision))
    outs = re.findall(r'"output"\s*:\s*"((?:[^"\\]|\\.)*)"', raw)
    if outs:
        raw = " ".join(outs)
    return raw.strip()


def _similar(got: str, exp: str) -> tuple[float, float]:
    g, e = _strip_acc(_norm_txt(got)), _strip_acc(_norm_txt(exp))
    if not g or g == "none" or not e:
        return 0.0, 0.0
    sim = difflib.SequenceMatcher(None, g, e).ratio()
    if (e in g or g in e) and min(len(g), len(e)) / max(1, max(len(g), len(e))) >= 0.85:
        sim = max(sim, 0.9)
    return sim, len(g) / max(1, len(e))


_RE_CJK = re.compile(r"[\u2E80-\u9FFF\uF900-\uFAFF\uFF00-\uFFEF\u3000-\u303F]")


def _compact(s: str, drop_cjk: bool = True) -> str:
    s = _strip_acc((s or "").lower())
    if drop_cjk:
        s = _RE_CJK.sub("", s)
    return re.sub(r"[\W_]+", "", s)


def _similar_compact(got: str, exp: str) -> tuple[float, float]:
    """OCR read-back vs. written text, ignoring spaces, punctuation and accents (RapidOCR glues words and does
    not know Polish letters: 'Masamolowa' == 'Masa molowa')."""
    g, e = _compact(got, drop_cjk=not _RE_CJK.search(exp or "")), _compact(exp, drop_cjk=False)
    if not g or not e:
        return 0.0, 0.0
    sim = difflib.SequenceMatcher(None, g, e).ratio()
    if (e in g or g in e) and min(len(g), len(e)) / max(1, max(len(g), len(e))) >= 0.85:
        sim = max(sim, 0.9)
    return sim, len(g) / max(1, len(e))


def refine_box(img, bbox, text: str, eng: dict, call_vision: Callable | None):
    """Second, zoomed-in look (probe v1.2): a crop with a wide margin around the preliminary box is sent with
    "where is the text X here?". → new pixel box or None."""
    from PIL import Image

    W, H = img.size
    l, t, r, b = bbox
    bw, bh = max(8, r - l), max(8, b - t)
    order = box_order_for_model(eng.get("model_id") or "")
    fmt = "x1|y1|x2|y2" if order == "xy" else "y1|x1|y2|x2"
    for frac, mult in ((0.15, 1.5), (0.35, 3.0)):
        mx = max(int(bw * mult), int(W * frac), 60)
        my = max(int(bh * mult * 1.5), int(H * frac), 60)
        cl, ct, cr, cb = max(0, l - mx), max(0, t - my), min(W, r + mx), min(H, b + my)
        if cr - cl < 16 or cb - ct < 16:
            continue
        crop = img.crop((cl, ct, cr, cb))
        sc = max(1.0, 768 / max(crop.size))
        if sc > 1.0:
            crop = crop.resize((int(crop.width * sc), int(crop.height * sc)), Image.Resampling.LANCZOS)
        prompt = PROMPT_REFINE.replace("{TEXT}", text.replace('"', "'")[:120]).replace("{FMT}", fmt)
        raw = _clean_model_text(_vision_call(eng, prompt, crop, 1024, 200, call_vision))
        m = re.search(r"(\d{1,4})\s*[|,]\s*(\d{1,4})\s*[|,]\s*(\d{1,4})\s*[|,]\s*(\d{1,4})", raw)
        if not m or raw.strip().upper().startswith("NONE"):
            continue
        v = [int(m.group(i)) for i in range(1, 5)]
        y1, x1, y2, x2 = (v[1], v[0], v[3], v[2]) if order == "xy" else tuple(v)
        y1, y2, x1, x2 = min(y1, y2), max(y1, y2), min(x1, x2), max(x1, x2)
        if max(y2, x2) > 1000 or y2 - y1 < 2 or x2 - x1 < 2:
            continue
        cw, ch = cr - cl, cb - ct
        return (int(cl + x1 / 1000 * cw), int(ct + y1 / 1000 * ch), int(cl + x2 / 1000 * cw), int(ct + y2 / 1000 * ch))
    return None


def _check_box(img, bbox, text, eng, call_vision) -> tuple[bool, tuple, float, str]:
    """Snap the model box to the letters (pixels) and read that crop. → (ok, box, similarity, read)."""
    an = analyse_label(img, bbox)
    box = tuple(an["tight"]) if an.get("ok") else tuple(bbox)
    try:
        got = _read_crop(img, box, eng, call_vision)
    except Exception as err:
        _note_engine_error(eng, err)
        return False, box, 0.0, ""
    sim, cov = _similar(got, text)
    return (sim >= MIN_VERIFY_SIM and cov >= 0.85), box, round(sim, 3), got


def detect_image_labels(img, vision_chain: Sequence[dict], call_vision: Callable | None = None,
                        verify: bool = True) -> tuple[list[LabelBox], str, str]:
    """→ (labels with pixel boxes, model used, status: ok | none | error:<detail>). Translations are empty."""
    last_err = ""
    for eng in vision_chain:
        if not _usable(eng):
            continue
        model = eng.get("model_id") or "?"
        order = box_order_for_model(model)
        try:
            raw = _vision_call(eng, read_prompt(order), img, READ_SIDE, 3000, call_vision)
        except Exception as err:
            _note_engine_error(eng, err)
            last_err = f"{model}: {str(err)[:160]}"
            continue
        items, understood = parse_read_lines(raw, order)
        if not understood:
            last_err = f"{model}: nieznany format odpowiedzi ({_clean_model_text(raw)[:80]!r})"
            continue  # unknown answer format = error, never "no text"
        labels: list[LabelBox] = []
        seen: set[str] = set()
        for it in items:
            txt = it["text"]
            if no_translate_reason(txt) or _norm_txt(txt) in seen:
                continue
            bbox = _box_px(img.size, it["box"])
            if (bbox[2] - bbox[0]) > img.width * 0.96 or (bbox[3] - bbox[1]) > img.height * 0.55:
                continue
            lb = LabelBox(text=txt, translation=it.get("translation", ""), bbox=bbox, confidence=1.0)
            if verify:
                ok, box, sim, got = _check_box(img, bbox, txt, eng, call_vision)
                if not ok:
                    try:
                        nb = refine_box(img, bbox, txt, eng, call_vision)
                    except Exception as err:
                        _note_engine_error(eng, err)
                        nb = None
                    if nb:
                        ok2, box2, sim2, got2 = _check_box(img, nb, txt, eng, call_vision)
                        if ok2 or sim2 > sim:
                            ok, box, sim, got = ok2, box2, sim2, got2
                            lb.info["refined"] = True
                lb.bbox = box
                lb.confidence = sim if ok else min(sim, MIN_LABEL_CONFIDENCE - 0.01)
                lb.info["verify_read"] = got[:80]
                if not ok:
                    lb.status = "unverified"
                elif lb.confidence < MIN_LABEL_CONFIDENCE:
                    lb.confidence = MIN_LABEL_CONFIDENCE  # verified (sim >= 0.75, full coverage) = ready
            seen.add(_norm_txt(txt))
            labels.append(lb)
            if len(labels) >= MAX_LABELS_PER_IMAGE:
                break
        return labels, model, ("ok" if items else "none")
    return [], "", f"error:{last_err or 'brak działającego modelu Vision'}"


# ------------------------------------------------------------------------------------- RapidOCR (local)
_LAST_OCR_LINES: list = []  # raw lines of the last OCR read (stored in the cache for diagnostics)
_RAPID_ENGINE = None
_RAPID_ERR = ""


def rapidocr_available() -> bool:
    """True when RapidOCR (package `rapidocr_onnxruntime` or `rapidocr`) can be imported."""
    return _get_rapidocr() is not None


def _get_rapidocr():
    global _RAPID_ENGINE, _RAPID_ERR
    if _RAPID_ENGINE is not None or _RAPID_ERR:
        return _RAPID_ENGINE
    try:
        try:
            from rapidocr_onnxruntime import RapidOCR  # 1.x
        except ImportError:
            from rapidocr import RapidOCR  # 2.x / 3.x
        _RAPID_ENGINE = RapidOCR()
    except Exception as err:  # not installed / broken onnxruntime
        _RAPID_ERR = f"{type(err).__name__}: {str(err)[:160]}"
        _RAPID_ENGINE = None
    return _RAPID_ENGINE


def _poly_to_line(poly, text, score) -> dict | None:
    try:
        pts = [(float(p[0]), float(p[1])) for p in poly]
    except Exception:
        return None
    if len(pts) < 4:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    import math
    (x0, y0), (x1, y1) = pts[0], pts[1]  # top edge: top-left -> top-right
    angle = math.degrees(math.atan2(y1 - y0, x1 - x0)) if (x1 - x0) or (y1 - y0) else 0.0
    return {"box": (int(min(xs)), int(min(ys)), int(math.ceil(max(xs))), int(math.ceil(max(ys)))),
            "text": re.sub(r"\s+", " ", str(text or "")).strip(), "score": float(score or 0.0), "angle": angle}


def rapidocr_lines(img, engine=None, use_cls: bool | None = None) -> list[dict]:
    """Runs RapidOCR on a PIL image → [{'box': (l,t,r,b), 'text', 'score', 'angle'}] (one entry per printed line).
    Works with rapidocr_onnxruntime 1.x (returns (result, elapse)) and rapidocr 2.x/3.x (RapidOCROutput).
    use_cls=False switches off the 180° text classifier (needed to tell upside-down text from upright text)."""
    eng = engine if engine is not None else _get_rapidocr()
    if eng is None:
        raise RuntimeError(f"RapidOCR niedostępny ({_RAPID_ERR or 'brak pakietu'})")
    import numpy as np

    arr = np.asarray(img.convert("RGB"))[:, :, ::-1].copy()  # BGR, like cv2.imread
    if use_cls is None:
        out = eng(arr)
    else:
        try:
            out = eng(arr, use_cls=use_cls)
        except TypeError:  # engine without the option (old package / test double)
            out = eng(arr)
    lines: list[dict] = []
    if isinstance(out, tuple):  # 1.x: (result, elapse)
        out = out[0]
    if out is None:
        return lines
    if hasattr(out, "boxes"):  # 2.x / 3.x
        boxes, txts, scores = getattr(out, "boxes", None), getattr(out, "txts", None), getattr(out, "scores", None)
        if boxes is None or txts is None:
            return lines
        for poly, txt, sc in zip(list(boxes), list(txts), list(scores if scores is not None else [1.0] * len(txts))):
            ln = _poly_to_line(poly, txt, sc)
            if ln:
                lines.append(ln)
        return lines
    for item in out:  # 1.x: [[poly, text, score], ...]
        try:
            ln = _poly_to_line(item[0], item[1], item[2])
        except Exception:
            ln = None
        if ln:
            lines.append(ln)
    return lines


def _has_leader(img, box) -> bool:
    """A thin horizontal line touching the text line on the left or right (a leader line of its own label)."""
    l, t, r, b = box
    h = max(4, b - t)
    W, H = img.size
    yc = (t + b) // 2
    gray = img.convert("L")
    for xa, xb in ((max(0, l - int(1.6 * h)), max(0, l - 2)), (min(W, r + 2), min(W, r + int(1.6 * h)))):
        if xb - xa < 6:
            continue
        for y in range(max(0, yc - 3), min(H, yc + 4)):
            row = [gray.getpixel((x, y)) for x in range(xa, xb)]
            dark = sum(1 for v in row if v < 140)
            if dark >= 0.7 * len(row):
                return True
    return False


_DASHES = "-–—―_~=‐‑‒−"


def _trim_line_ends(img, box, left: bool, right: bool):
    """A leader line read by OCR as '-' at the start/end of the text: move the box edge past the straight
    line (columns whose dark pixels are one thin run), so the line itself is not erased."""
    l, t, r, b = box
    h = max(4, b - t)
    gray = img.convert("L").crop((l, t, r, b))
    gw, gh = gray.size
    px = gray.load()
    thin = max(3, int(0.2 * h))

    def line_like(x: int) -> bool:
        ys = [y for y in range(gh) if px[x, y] < 140]
        if not ys:
            return True
        return len(ys) <= thin and ys[-1] - ys[0] < thin + 1
    nl, nr = 0, gw
    if left:
        x = 0
        while x < gw and line_like(x):
            x += 1
        nl = max(0, x - 1)
    if right:
        x = gw - 1
        while x > nl and line_like(x):
            x -= 1
        nr = min(gw, x + 2)
    if nr - nl < 0.4 * gw:
        return box
    return (l + nl, t, l + nr, b)


def _formula_like(text: str) -> bool:
    """Formula / symbol / number line that must keep its original pixels and is never glued to a word label
    ('C8H18', 'KCl' read as 'KCI', 'CH2', '1300', 'AM')."""
    t = (text or "").strip()
    if not t or no_translate_reason(t):
        return True
    c = re.sub(r"[\s" + re.escape(_DASHES) + r"()\[\]{}]+", "", t)  # 'CH2—(' -> 'CH2'
    if c and no_translate_reason(c):
        return True
    if len(c) <= 6 and sum(1 for ch in c if ch.islower()) <= 1 and any(ch.isupper() for ch in c) \
            and re.fullmatch(r"[A-Za-z0-9()\[\]+\-−⁺⁻₀-₉⁰-⁹.,]+", c):
        return True
    return not re.search(r"[^\W\d_]{2,}", t)  # no word of 2+ letters at all


def respace_ocr_text(img, box, text: str) -> str:
    """RapidOCR often drops spaces ('Molarmass', 'Firstnonzerofigureontheleft'). The gaps between words in the
    pixels are 2-3x wider than between letters: the text is cut into as many words as there are wide gaps,
    matching the printed widths of the words (dynamic programming). Existing spaces are kept."""
    letters = (text or "").replace(" ", "")
    if len(letters) < 5 or not re.search(r"[^\W\d_]{5,}", text):
        return text
    st = _ring_stats(img, box, ignore_lines=False)
    bg = st[0] if st else (255, 255, 255)
    m = _text_mask(img, box, bg, thr=80)
    w, h = m.size
    if w < 8 or h < 4:
        return text
    px = m.load()
    cols = [any(px[x, y] for y in range(h)) for x in range(w)]
    ink = [x for x in range(w) if cols[x]]
    if not ink:
        return text
    x0, x1 = ink[0], ink[-1]
    rows = [y for y in range(h) if any(px[x, y] for x in range(x0, x1 + 1))]
    hi = rows[-1] - rows[0] + 1
    runs, x = [], x0
    while x <= x1:
        if not cols[x]:
            g0 = x
            while x <= x1 and not cols[x]:
                x += 1
            runs.append((g0, x))
        else:
            x += 1
    if not runs:
        return text
    small = sorted(b - a for a, b in runs)
    thr = max(5, int(round(0.28 * hi)), int(1.8 * small[len(small) // 2]) + 1)
    gaps = [(a, b) for a, b in runs if b - a >= thr]
    segs, s0 = [], x0
    for a, b in gaps:
        segs.append(a - s0)
        s0 = b
    segs.append(x1 + 1 - s0)
    k, n = len(segs), len(letters)
    orig_cuts, c = set(), 0
    for ch in text.strip():
        if ch == " ":
            orig_cuts.add(c)
        else:
            c += 1
    if k <= 1 or k > n or k > 16 or n > 120:
        return text
    f = _font(_font_path("en"), 40)
    wcache: dict = {}

    def wd(i: int, j: int) -> float:
        if (i, j) not in wcache:
            bb = f.getbbox(letters[i:j])
            wcache[(i, j)] = bb[2] - bb[0]
        return wcache[(i, j)]
    sc = sum(segs) / max(1, wd(0, n))
    inf = float("inf")
    best = [[inf] * (n + 1) for _ in range(k + 1)]
    arg = [[0] * (n + 1) for _ in range(k + 1)]
    best[0][0] = 0.0
    for j in range(1, k + 1):
        for e in range(j, n - (k - j) + 1):
            for s in range(j - 1, e):
                if best[j - 1][s] == inf:
                    continue
                cost = best[j - 1][s] + abs(wd(s, e) * sc - segs[j - 1])
                if cost < best[j][e]:
                    best[j][e], arg[j][e] = cost, s
    if best[k][n] == inf:
        return text
    cuts, e = [], n
    for j in range(k, 0, -1):
        s = arg[j][e]
        cuts.append(s)
        e = s
    cut_set = {c for c in cuts if 0 < c < n} | orig_cuts
    return "".join((" " if i in cut_set else "") + ch for i, ch in enumerate(letters)).strip()


def clean_ocr_lines(img, lines: list[dict]) -> tuple[list[dict], list[dict]]:
    """→ (word lines, kept lines). Lines with CJK glyphs inside Latin text are OCR artefacts of arrows and bonds
    ('个个', 'H一C三N：') and are dropped; dashes of leader lines are cut off the text and the box."""
    words, kept = [], []
    n_cjk = sum(len(_RE_CJK.findall(ln["text"])) for ln in lines)
    n_lat = sum(len(re.findall(r"[A-Za-z]", ln["text"])) for ln in lines)
    latin_figure = n_lat > n_cjk  # a figure of a Latin-script book: CJK glyphs there are arrows / bonds
    for ln in lines:
        t = ln["text"]
        cjk = len(_RE_CJK.findall(t))
        if cjk and (latin_figure or cjk < 0.5 * len(t.replace(" ", ""))):
            continue  # artefact; its pixels stay untouched
        s0 = t.lstrip(_DASHES + " ")
        s1 = s0.rstrip(_DASHES + " ")
        if not s1:
            continue
        if s0 != t or s1 != s0:
            ln = dict(ln, text=s1, box=_trim_line_ends(img, ln["box"], s0 != t, s1 != s0))
        if _formula_like(ln["text"]):
            kept.append(ln)
            continue
        try:
            spaced = respace_ocr_text(img, ln["box"], ln["text"])
        except Exception:
            spaced = ln["text"]
        if spaced != ln["text"]:
            ln = dict(ln, text=spaced, ocr_text=ln["text"])
        words.append(ln)
    return words, kept


def merge_row_fragments(lines: list[dict]) -> list[dict]:
    """RapidOCR sometimes cuts one printed line into two boxes ('…could be significan t' + 't(measured), …'),
    which then overlap. Pieces on the same row that touch or overlap are joined; a letter read twice at the
    seam is dropped."""
    rest = sorted(lines, key=lambda d: (d["box"][0], d["box"][1]))
    out: list[dict] = []
    for ln in rest:
        merged = False
        for o in out:
            a, b = o["box"], ln["box"]
            ha, hb = a[3] - a[1], b[3] - b[1]
            vo = min(a[3], b[3]) - max(a[1], b[1])
            # 'mass' (no tall letters) next to '(g/mol)' (brackets): boxes of different height on one row
            if vo < 0.7 * min(ha, hb) or max(ha, hb) > 2.0 * max(1, min(ha, hb)):
                continue
            gap = b[0] - a[2]
            if gap > 0.45 * max(ha, hb) or b[0] < a[0]:
                continue
            ta, tb = o["text"], ln["text"]
            if gap < 0:
                cw = (a[2] - a[0]) / max(1, len(ta))
                k = max(1, int(round(-gap / max(1.0, cw))))
                for kk in range(min(k + 1, len(ta), len(tb)), 0, -1):
                    if ta[-kk:].lower() == tb[:kk].lower():
                        tb = tb[kk:]
                        break
                joined = ta + tb
            else:
                joined = ta + " " + tb
            o.update(text=joined.strip(), box=(a[0], min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])),
                     score=min(o["score"], ln["score"]), angle=max(abs(o["angle"]), abs(ln["angle"])))
            merged = True
            break
        if not merged:
            out.append(dict(ln))
    return out


def group_ocr_lines(img, lines: list[dict]) -> list[dict]:
    """Joins printed lines of ONE label ("Volume" / "of pure" / "substance A") into a phrase, so it is translated
    naturally. Lines are joined when they are directly under each other (gap ≤ 0.75 line height), of similar
    height, aligned left / centred / overlapping, and NOT each pointed at by its own leader line."""
    rest = sorted(lines, key=lambda d: (d["box"][1], d["box"][0]))
    groups: list[dict] = []
    used = [False] * len(rest)
    for i, a in enumerate(rest):
        if used[i]:
            continue
        used[i] = True
        g = {"lines": [a]}
        cur = a
        while True:
            best = None
            ca = cur["box"]
            ha = ca[3] - ca[1]
            for j in range(len(rest)):
                if used[j]:
                    continue
                cb = rest[j]["box"]
                hb = cb[3] - cb[1]
                gap = cb[1] - ca[3]
                if gap < -0.3 * ha or gap > 0.75 * max(ha, hb):
                    continue
                if max(ha, hb) > 1.5 * max(1, min(ha, hb)):
                    continue
                ov = min(ca[2], cb[2]) - max(ca[0], cb[0])
                aligned = (abs(ca[0] - cb[0]) <= 0.8 * ha or abs((ca[0] + ca[2]) - (cb[0] + cb[2])) / 2 <= 0.8 * ha
                           or ov >= 0.3 * min(ca[2] - ca[0], cb[2] - cb[0]))
                if not aligned:
                    continue
                if _has_leader(img, ca) and _has_leader(img, cb):
                    continue  # two stacked labels, each with its own leader line ("Trailing" / "Captive")
                if best is None or cb[1] < rest[best]["box"][1]:
                    best = j
            if best is None:
                break
            used[best] = True
            g["lines"].append(rest[best])
            cur = rest[best]
        boxes = [ln["box"] for ln in g["lines"]]
        g["box"] = (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))
        g["text"] = " ".join(ln["text"] for ln in g["lines"]).strip()
        g["line_texts"] = [ln["text"] for ln in g["lines"]]
        g["score"] = min(ln["score"] for ln in g["lines"])
        g["angle"] = max((abs(ln["angle"]) for ln in g["lines"]), default=0.0)
        groups.append(g)
    return groups


def _rot_box(box, w: int, h: int, rot: int) -> tuple[int, int, int, int]:
    """Box of a w x h image -> the same box after transpose ROTATE_90 (rot=90, counter-clockwise) or
    ROTATE_270 (rot=270, clockwise). The inverse of rot on the rotated (h x w) image is 360 - rot."""
    l, t, r, b = box
    if rot == 90:
        pts = ((t, w - l), (b, w - r))
    else:
        pts = ((h - t, l), (h - b, r))
    (x1, y1), (x2, y2) = pts
    return (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))


def _transpose_for(rot: int):
    from PIL import Image

    return Image.Transpose.ROTATE_90 if rot == 90 else Image.Transpose.ROTATE_270


def _vertical_rotation(img, box, text: str, engine=None) -> int:
    """Vertical label (rotated axis title): 270 = turn the crop clockwise (text read bottom-to-top, the usual axis
    title) or 90 = counter-clockwise (top-to-bottom) to make it horizontal. RapidOCR reads both rotated crops and
    the better read (score x similarity to the detected text) wins; a tie keeps 270. 0 = neither read is usable."""
    l, t, r, b = box
    pad = max(4, (r - l) // 3)
    crop = img.crop((max(0, l - pad), max(0, t - pad), min(img.width, r + pad), min(img.height, b + pad)))
    best_val, best_rot = 0.0, 0
    for rot in (270, 90):
        try:
            lines = rapidocr_lines(crop.transpose(_transpose_for(rot)), engine, use_cls=False)
        except Exception:
            logger.debug("RapidOCR read of a rotated label crop failed", exc_info=True)
            continue
        lines.sort(key=lambda d: (d["box"][1], d["box"][0]))
        got = " ".join(ln["text"] for ln in lines)
        sim, _cov = _similar_compact(got, text)
        val = max((ln["score"] for ln in lines), default=0.0) * sim
        if val > best_val + 1e-9:
            best_val, best_rot = val, rot
    return best_rot if best_val >= 0.3 else 0


def _render_rotated(img, orig, lb: LabelBox, rot: int, font_path: str, taken: list, max_size, verify_fn,
                    keep_info: dict) -> tuple[str, dict]:
    """Vertical label: the region around it is turned horizontal (lossless transpose), the translation is written
    like any horizontal label (same erase / fit / read-back rules) and the region is turned back and pasted.
    → (status, info); info['rect'] / info['erase_box'] are in coordinates of the whole illustration."""
    W, H = orig.size
    l, t, r, b = lb.bbox
    along, across = b - t, r - l
    ext, m = int(0.6 * along) + 4, max(6, across)  # room for a longer translation along the text direction
    cb = (max(0, l - m), max(0, t - ext), min(W, r + m), min(H, b + ext))
    cw, ch = cb[2] - cb[0], cb[3] - cb[1]

    def to_local(box):
        return _rot_box((box[0] - cb[0], box[1] - cb[1], box[2] - cb[0], box[3] - cb[1]), cw, ch, rot)

    def to_global(box):
        x1, y1, x2, y2 = _rot_box(tuple(box), ch, cw, 360 - rot)
        return [x1 + cb[0], y1 + cb[1], x2 + cb[0], y2 + cb[1]]

    tp = _transpose_for(rot)
    sub_o = orig.crop(cb).transpose(tp)
    sub = img.crop(cb).transpose(tp)
    an = analyse_label(sub_o, to_local(lb.bbox), exact=True)
    if not an.get("ok"):
        return an.get("reason", "skip"), dict(keep_info)
    local_taken = [to_local(o) for o in taken if _overlaps(tuple(o), cb)]
    st, info = render_label(sub, sub_o, lb.text, lb.translation, an, font_path, local_taken,
                            line_texts=keep_info.get("line_texts"), check_box=False, max_size=max_size)
    info = {**keep_info, **info}
    if st != "replaced":
        return st, info
    if verify_fn is not None:  # read back on the horizontal crop (OCR reads horizontal text best)
        try:
            ok = bool(verify_fn(sub, info["rect"], lb.translation))
        except Exception:
            ok = False
        if not ok:
            return "verify_failed", {**info, "rect": to_global(info["rect"]), "erase_box": to_global(info["erase_box"])}
    img.paste(sub.transpose(_transpose_for(360 - rot)), (cb[0], cb[1]))
    info["rect"], info["erase_box"] = to_global(info["rect"]), to_global(info["erase_box"])
    taken.append(tuple(info["rect"]))
    return "replaced", info


def detect_image_labels_ocr(img, engine=None) -> tuple[list[LabelBox], str, str]:
    """RapidOCR detection (0 tokens): exact line boxes → grouped labels → filters. → (labels, 'rapidocr', status)."""
    try:
        lines = rapidocr_lines(img, engine)
    except Exception as err:
        return [], "rapidocr", f"error:{str(err)[:200]}"
    global _LAST_OCR_LINES
    _LAST_OCR_LINES = [{"text": ln["text"], "box": list(ln["box"]), "score": round(ln["score"], 3)} for ln in lines]
    lines = [ln for ln in lines if ln["text"] and ln["score"] >= MIN_OCR_SCORE]
    lines, _kept = clean_ocr_lines(img, lines)
    lines = merge_row_fragments(lines)
    if not lines:
        return [], "rapidocr", "none"
    labels: list[LabelBox] = []
    seen: set[str] = set()
    for g in group_ocr_lines(img, lines):
        txt = g["text"]
        if no_translate_reason(txt):
            continue
        l, t, r, b = g["box"]
        if (r - l) > img.width * 0.96 or (b - t) > img.height * 0.55:
            continue
        lb = LabelBox(text=txt, translation="", bbox=(l, t, r, b), confidence=max(MIN_LABEL_CONFIDENCE, g["score"]))
        lb.info.update({"source": "ocr", "line_texts": g["line_texts"], "score": round(g["score"], 3)})
        # text running vertically (rotated axis title "Energy (kJ)"): one "line" much taller than wide
        vertical = (b - t) / max(1, len(g["line_texts"])) > 1.5 * max(1, r - l) and len(txt.replace(" ", "")) >= 3
        skewed = g["angle"] > MAX_TILT_DEG and abs(g["angle"] - 180) > MAX_TILT_DEG
        rot = 0
        if vertical and not skewed and len(g["line_texts"]) == 1:
            try:  # direction from OCR of both rotated crops; 0 = neither reads the label -> keep the original
                rot = _vertical_rotation(img, (l, t, r, b), txt, engine)
            except Exception:
                logger.debug("Vertical label direction check failed", exc_info=True)
                rot = 0
        if rot:
            lb.info.update({"vertical": True, "rotate": rot})  # written horizontally on a rotated crop
        elif vertical or skewed:
            lb.status = "tilted"
            lb.confidence = 0.0  # all-or-nothing: a tilted word label keeps the whole illustration original
        key = _norm_txt(txt) + f"@{l // 20},{t // 20}"
        if key in seen:
            continue
        seen.add(key)
        labels.append(lb)
        if len(labels) >= MAX_LABELS_PER_IMAGE:
            break
    for i in range(len(labels)):  # two labels sharing pixels cannot be rewritten safely -> keep the original
        for j in range(i + 1, len(labels)):
            if _overlaps(labels[i].bbox, labels[j].bbox):
                for lb in (labels[i], labels[j]):
                    lb.status, lb.confidence = "overlap", 0.0
    return labels, "rapidocr", ("ok" if labels else "none")


def _ocr_read_crop(img, rect, engine=None, isolate: bool = False) -> str:
    l, t, r, b = rect
    pad_x, pad_y = max(8, int((r - l) * 0.15)), max(6, int((b - t) * 0.30))
    cb = (max(0, l - pad_x), max(0, t - pad_y), min(img.width, r + pad_x), min(img.height, b + pad_y))
    crop = img.crop(cb)
    if isolate:
        # only the written label: arrows, leader lines and frames around it are painted over with the
        # background, so OCR reads our text and not its neighbourhood
        from PIL import Image

        st = _ring_stats(img, (max(0, l), max(0, t), min(img.width, r), min(img.height, b)), ring=2, ignore_lines=False)
        bg = st[0] if st else (255, 255, 255)
        iso = Image.new("RGB", crop.size, bg)
        iso.paste(img.crop((max(0, l), max(0, t), min(img.width, r), min(img.height, b))), (max(0, l) - cb[0], max(0, t) - cb[1]))
        crop = iso
    try:
        lines = rapidocr_lines(crop, engine)
    except Exception:
        return ""
    lines.sort(key=lambda d: (d["box"][1], d["box"][0]))
    return " ".join(ln["text"] for ln in lines)


# ------------------------------------------------------------------------------------------ translation
def load_glossary_pairs(path: str) -> list[tuple[str, str]]:
    if not path or not os.path.isfile(path):
        return []
    out: list[tuple[str, str]] = []
    try:
        if path.lower().endswith(".json"):
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
            for e in (d.get("entries") if isinstance(d, dict) else d) or []:
                tr = e.get("human_edit") or e.get("ai_edit") or e.get("translation") or ""
                if e.get("original") and tr:
                    out.append((e["original"], tr))
        else:
            with open(path, "r", encoding="utf-8") as f:
                for ln in f:
                    if "=" in ln and not ln.lstrip().startswith("#"):
                        a, b = ln.split("=", 1)
                        if a.strip() and b.strip():
                            out.append((a.strip(), b.strip()))
    except Exception:
        return []
    return out


def _glossary_hits(texts: Sequence[str], gloss: Sequence[tuple[str, str]]) -> list[tuple[str, str]]:
    words = {w.lower() for t in texts for w in re.findall(r"[^\W\d_]{3,}", t)}
    return [(a, b) for a, b in gloss if words & {w.lower() for w in re.findall(r"[^\W\d_]{3,}", a)}][:25]


def translate_label_texts(
    texts: Sequence[str],
    target_lang: str,
    target_lang_name: str,
    text_chain: Sequence[dict] | None = None,
    glossary: Sequence[tuple[str, str]] | None = None,
    call_text: Callable | None = None,
    google_fn: Callable | None = None,
) -> tuple[list[str], str]:
    """One text request per illustration (no image). → (translations aligned with texts, engine used)."""
    texts = list(texts)
    res = [""] * len(texts)
    if not texts:
        return res, ""
    gh = _glossary_hits(texts, glossary or [])
    gl = ("Book glossary (use these terms):\n" + "\n".join(f"- {a} = {b}" for a, b in gh) + "\n") if gh else ""
    prompt = PROMPT_TRANSLATE.format(lang=target_lang_name or target_lang, all_labels="\n".join(f"- {t}" for t in texts),
                                     gloss=gl, todo="\n".join(f"{i + 1}|{t}" for i, t in enumerate(texts)))
    used = ""
    for eng in text_chain or []:
        k = _engine_key(eng)
        if not (k[0] and k[1]) or k in _REFUSING_ENGINES:
            continue
        messages = [{"role": "user", "content": prompt}]
        try:
            if call_text is not None:
                raw = call_text(eng, messages) or ""
            else:
                from acx_core.llm import client as _client

                is_local = k[0].startswith("http://")
                raw = _client.safe_chat_completion(
                    (eng.get("api_url") or "").strip().rstrip("/"), (eng.get("api_key") or "").strip() or "local",
                    {"model": eng.get("model_id"), "messages": messages, "max_tokens": 800, "temperature": 0.0},
                    idle_timeout=120 if is_local else 60, total_timeout=240 if is_local else 120,
                    max_retries=1, use_stream=False, apply_controls=True, apply_temperature=False,
                ) or ""
        except Exception as err:
            _note_engine_error(eng, err)
            continue
        for ln in _clean_model_text(raw).splitlines():
            m = re.match(r"^\s*(\d{1,3})\s*[|:.)]\s*(.+?)\s*$", ln)
            if m and 1 <= int(m.group(1)) <= len(texts) and not res[int(m.group(1)) - 1]:
                res[int(m.group(1)) - 1] = m.group(2).strip().strip('"„”«»')
        if any(res):
            used = eng.get("model_id") or "?"
            break
    if not all(res):
        if google_fn is None:
            try:
                from acx_core.llm.google_client import translate_text_google_free as google_fn  # noqa: N813
            except Exception:
                google_fn = None
        if google_fn is not None:
            for i, t in enumerate(texts):
                if res[i]:
                    continue
                try:
                    res[i] = (google_fn(t, target_lang) or "").strip()
                    used = used or "google-translate"
                except Exception:
                    logger.debug("Google Translate fallback failed for an image label", exc_info=True)
    return res, used


# ------------------------------------------------------------------------------------------ book runner
def translate_book_images_safe(
    chunk_sections: Sequence[str],
    images_dir: str,
    target_lang: str,
    target_lang_name: str,
    vision_chain: Sequence[dict],
    progress: dict | None = None,
    progress_file: str = "",
    save_progress_fn: Callable | None = None,
    min_confidence: float = MIN_LABEL_CONFIDENCE,
    min_ready_ratio: float = MIN_IMAGE_CONFIDENCE_RATIO,
    call_vision: Callable | None = None,
    text_chain: Sequence[dict] | None = None,
    glossary: Sequence[tuple[str, str]] | None = None,
    call_text: Callable | None = None,
    google_fn: Callable | None = None,
    verify: bool = True,
    ocr_engine: str = "aiocr",
    rapid_engine=None,
    aiocr_detector: Callable | None = None,
) -> dict:
    """Phase 2b runner over the illustrations referenced in chunk_sections.
    ocr_engine: 'rapidocr' (local OCR boxes, 0 tokens, model only translates) or 'aiocr' (Vision model reads).
    Results are cached in progress['translated_images'] under '<file>|<lang>|v7|ocr' (RapidOCR, OCR_CACHE_VERSION)
    or '<file>|<lang>|v6|ai' (AIOCR, CACHE_VERSION); read errors are not cached.

    AIOCR plug-in point (ocr_engine='aiocr'): aiocr_detector replaces the built-in detect_image_labels.
    Contract of the detector:
        detector(img: PIL.Image.Image, vision_chain, call_vision=None, verify=True)
            -> (labels: list[LabelBox], model_id: str, status: "ok" | "none" | "error:<detail>")
      - LabelBox.bbox in pixels of img: (x1, y1, x2, y2);
      - LabelBox.translation empty (the runner translates all labels in one text request);
      - LabelBox.info["source"] == "ai" (set by the runner when missing), optional info["line_texts"]
        = the printed lines of a multi-line label (keeps the line layout when rendering);
      - status "none" = no text (cached as no_text), "error:..." = read error (NOT cached, counted in errors;
        3 errors in a row stop the AIOCR pass). An exception raised by the detector counts as a read error.
    aiocr_detector=None -> detect_image_labels (unchanged behaviour). The cache key is '<file>|<lang>|v6|ai'."""
    use_ocr = str(ocr_engine or "").lower() == "rapidocr"
    stats = {"checked": 0, "applied": 0, "kept_original": 0, "cached": 0, "no_text": 0, "errors": 0, "labels": 0,
             "mixed": 0}
    if not images_dir or not os.path.isdir(images_dir) or (not vision_chain and not use_ocr and aiocr_detector is None):
        return stats
    if use_ocr and rapid_engine is None and not rapidocr_available():
        print(f"ℹ️ Napisy na ilustracjach (RapidOCR): pakiet niedostępny ({_RAPID_ERR or 'brak'}) — pomijam. "
              "Instalacja: pip install rapidocr_onnxruntime", flush=True)
        return stats
    ref_files: list[str] = []
    seen: set[str] = set()
    for sec in chunk_sections or []:
        for m in re.finditer(r'<img\b[^>]*\bsrc=["\']([^"\']+)["\']', sec or "", flags=re.IGNORECASE):
            fname = os.path.basename(m.group(1).split("?")[0])
            if fname and fname not in seen and "_cover." not in fname.lower() and os.path.isfile(os.path.join(images_dir, fname)):
                seen.add(fname)
                ref_files.append(fname)
    if not ref_files:
        return stats

    from PIL import Image

    v_chain = [e for e in sort_image_vision_chain(vision_chain)]
    t_chain = sort_image_vision_chain(text_chain if text_chain is not None else vision_chain)
    orig_dir = os.path.join(images_dir, "_orig_img")
    cache = progress.setdefault("translated_images", {}) if isinstance(progress, dict) else {}
    lang = str(target_lang or "pl").strip().lower()[:5]
    font_path = _font_path(lang)
    consec_err = 0
    dirty = False
    reader = "RapidOCR (lokalnie, 0 tokenów)" if use_ocr else "AIOCR " + " → ".join(e.get("model_id") or "?" for e in v_chain[:2])
    print(f"🖼️ Napisy na ilustracjach (beta | odczyt: {reader} | "
          f"tłumaczenie: {' → '.join(e.get('model_id') or '?' for e in t_chain[:3])} → Google): sprawdzam {len(ref_files)} grafik…",
          flush=True)

    for fname in ref_files:
        key = f"{fname}|{lang}|{OCR_CACHE_VERSION}|ocr" if use_ocr else f"{fname}|{lang}|{CACHE_VERSION}|ai"
        cur_path = os.path.join(images_dir, fname)
        orig_path = os.path.join(orig_dir, fname)
        if isinstance(cache.get(key), dict):
            stats["cached"] += 1
            if cache[key].get("status") == "applied":
                stats["applied"] += 1
                # a rebuild may have restored the original file: re-apply is not possible offline → keep the copy
            else:
                stats["kept_original"] += 1
            continue
        src = orig_path if os.path.isfile(orig_path) else cur_path
        try:
            with Image.open(src) as im_in:
                img = im_in.convert("RGB")
        except Exception:
            stats["errors"] += 1
            continue
        if img.width < MIN_IMAGE_WIDTH or img.height < MIN_IMAGE_HEIGHT or img.width * img.height < MIN_IMAGE_AREA:
            cache[key] = {"status": "skip_small"}
            stats["kept_original"] += 1
            dirty = True
            continue
        stats["checked"] += 1
        if use_ocr:
            labels, model, status = detect_image_labels_ocr(img, rapid_engine)
        else:
            detector = aiocr_detector if aiocr_detector is not None else detect_image_labels
            try:
                labels, model, status = detector(img, v_chain, call_vision=call_vision, verify=verify)
            except Exception as err:  # a plug-in detector that raises = read error (never cached)
                labels, model, status = [], "", f"error:{type(err).__name__}: {str(err)[:160]}"
            labels, status = list(labels or []), str(status or "error:empty status")
            for lb in labels:
                lb.info.setdefault("source", "ai")
        if status.startswith("error"):
            stats["errors"] += 1
            consec_err += 1
            if consec_err == 1:
                print(f"   ⚠️ {fname}: {status[6:][:200]}", flush=True)
            if consec_err >= 3 and not use_ocr:
                print("   ⚠️ 3 kolejne błędy odczytu — przerywam; pozostałe ilustracje zostają w oryginale "
                      "(bez zapisu w cache, następna przebudowa spróbuje ponownie).", flush=True)
                break
            continue  # NOT cached
        consec_err = 0
        word_labels = [lb for lb in labels]
        if not word_labels:
            cache[key] = {"status": "no_text", "engine": model}
            stats["no_text"] += 1
            stats["kept_original"] += 1
            dirty = True
            continue
        todo = [lb for lb in word_labels if not lb.translation]
        if todo:
            trs, t_used = translate_label_texts([lb.text for lb in todo], lang, target_lang_name, t_chain, glossary,
                                                call_text=call_text, google_fn=google_fn)
            for lb, tr in zip(todo, trs):
                lb.translation = tr

        verify_fn = None
        readbacks: dict = {}
        if verify and use_ocr:
            def verify_fn(im, rect, translation, _rb=readbacks):  # noqa: E306 — RapidOCR reads the written label back
                got = _ocr_read_crop(im, rect, rapid_engine, isolate=True)
                _rb[translation] = got
                sim, cov = _similar_compact(got, translation)
                return sim >= 0.75 and cov >= 0.7
        elif verify:
            eng_v = next((e for e in v_chain if (e.get("model_id") or "") == model), None)
            if eng_v is not None:
                def verify_fn(im, rect, translation, _e=eng_v):  # noqa: E306
                    sim, cov = _similar(_read_crop(im, rect, _e, call_vision), translation)
                    return sim >= MIN_RENDER_SIM and cov >= 0.8

        os.makedirs(orig_dir, exist_ok=True)
        if not os.path.isfile(orig_path):
            shutil.copy2(cur_path, orig_path)
        res = replace_image_labels_safe(orig_path, cur_path, word_labels, target_lang=lang, min_confidence=min_confidence,
                                        min_ready_ratio=min_ready_ratio, verify_fn=verify_fn)
        left = [lb.text for lb in word_labels if lb.status not in ("replaced", "same")]
        entry = {"status": "applied" if res.get("applied") else "kept_original", "engine": model,
                 "replaced": res.get("replaced", 0), "total": len(word_labels),
                 "labels": [{"text": lb.text, "translation": lb.translation, "status": lb.status,
                             "box": list(lb.bbox), **({"readback": readbacks[lb.translation]}
                                                      if lb.translation in readbacks else {})} for lb in word_labels]}
        if use_ocr:
            entry["ocr_lines"] = list(_LAST_OCR_LINES)[:40]
        cache[key] = entry
        dirty = True
        if res.get("applied"):
            stats["applied"] += 1
            stats["labels"] += res.get("replaced", 0)
            if left:
                stats["mixed"] += 1
            print(f"   🖼️ {fname}: wpisano {res.get('replaced', 0)}/{len(word_labels)}"
                  + (f" (w oryginale: {', '.join(left[:4])})" if left else ""), flush=True)
        else:
            stats["kept_original"] += 1
            if res.get("reason") == "not_all_labels":
                print(f"   ↩️ {fname}: oryginał (zasada „wszystko albo nic”: {'; '.join(res.get('failed', [])[:3])})", flush=True)
            else:
                why = [f"{lb.text}: {lb.status}" for lb in word_labels if lb.status not in ("", "replaced", "same", "rolled_back")]
                if why:  # rejected before writing (vertical / tilted / overlapping labels)
                    print(f"   ↩️ {fname}: oryginał (zasada „wszystko albo nic”: {'; '.join(why[:3])})", flush=True)
        if progress_file and save_progress_fn and isinstance(progress, dict) and stats["checked"] % 5 == 0:
            try:
                save_progress_fn(progress_file, progress)
                dirty = False
            except Exception as err:
                logger.warning("Nie udało się zapisać postępu tłumaczenia ilustracji: %s", err)

    if dirty and progress_file and save_progress_fn and isinstance(progress, dict):
        try:
            save_progress_fn(progress_file, progress)
        except Exception as err:
            logger.warning("Nie udało się zapisać postępu tłumaczenia ilustracji: %s", err)
    print(f"   ✓ Ilustracje: przetłumaczono {stats['applied']} szt. ({stats['labels']} napisów; mieszane: {stats['mixed']}) | "
          f"w oryginale: {stats['kept_original']} (bez napisów: {stats['no_text']}, z cache: {stats['cached']}) | "
          f"błędy odczytu: {stats['errors']} (nie zapisane w cache)", flush=True)
    return stats


# backward-compatible name used by older callers/tests
def detect_and_translate_image_labels(img_path: str, target_lang_name: str, vision_chain: Sequence[dict],
                                      call_vision: Callable | None = None) -> tuple[list[LabelBox], str]:
    """v1 API: detection (+ verification) and translation of one image. → (labels, model or status)."""
    from PIL import Image

    if not img_path or not os.path.isfile(img_path) or not vision_chain:
        return [], ""
    with Image.open(img_path) as im_in:
        img = im_in.convert("RGB")
    if img.width < MIN_IMAGE_WIDTH or img.height < MIN_IMAGE_HEIGHT or img.width * img.height < MIN_IMAGE_AREA:
        return [], "skip_small"
    labels, model, status = detect_image_labels(img, vision_chain, call_vision=call_vision, verify=False)
    if status.startswith("error"):
        return [], "vision_error:" + status[6:]
    todo = [lb for lb in labels if not lb.translation]
    if todo:
        trs, _ = translate_label_texts([lb.text for lb in todo], "", target_lang_name, vision_chain, None,
                                       call_text=call_vision)
        for lb, tr in zip(todo, trs):
            lb.translation = tr
    return labels, model
