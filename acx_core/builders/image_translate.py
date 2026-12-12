"""Phase 2b (beta): safe illustration label translation with strict >=85% confidence gate."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
import re
import shutil
from typing import Callable, Sequence

MIN_IMAGE_CONFIDENCE_RATIO = 0.85
MIN_LABEL_CONFIDENCE = 0.85
MAX_BG_CHANNEL_STD = 42.0
MIN_IMAGE_WIDTH = 110
MIN_IMAGE_HEIGHT = 70
MIN_IMAGE_AREA = 12000

_IMG_LABEL_PROMPT = (
    "You are inspecting a scientific diagram, chart, or textbook illustration being translated into {target_lang_name}.\n"
    "Identify ALL human-language text labels or annotations drawn inside the image that should be translated into {target_lang_name}.\n"
    "Rules:\n"
    "1. SKIP pure numbers, single letters (a, b, x, y, N, C, H, O), chemical formulas (H2O, CO2, HCN, Fe2O3, C6H8O6), math symbols, and standalone SI units (g, mol, cm, nm, °C, K, kHz, GHz).\n"
    "2. Include words, phrases, axis titles, diagram callouts, arrows' text labels, and legends.\n"
    "3. Keep chemical formulas or symbols inside a phrase untouched (e.g. 'Mass of CO2' -> 'Masa CO2').\n"
    "4. bbox must be [x1, y1, x2, y2] as integers on a 0..1000 normalized coordinate grid (0=left/top, 1000=right/bottom) tightly enclosing each label.\n"
    "5. Set confidence (0.0 to 1.0) honestly: >=0.90 only if text is crisp, clearly readable, and sits on a clean uniform background; <0.75 if rotated, curved, overlapping artwork/lines, or uncertain.\n"
    "6. If this is a pure photo, decorative graphic, or has only formulas/numbers/letters with NO translatable words, return: {{\"has_translatable_text\": false, \"labels\": []}}.\n"
    "Return ONLY valid JSON with no markdown or explanation:\n"
    "{{\"has_translatable_text\": true, \"labels\": [{{\"text\": \"...\", \"translation\": \"...\", \"bbox\": [x1, y1, x2, y2], \"confidence\": 0.95}}]}}"
)

_NON_TRANSLATABLE_TOKEN_RE = re.compile(
    r"^(?:[\d.,+\-–—=×÷·/()%\s°^_₀-₉⁰-⁹]+|"
    r"[A-Za-z]|"
    r"(?:[A-Z][a-z]?\d*){1,6}[+\-]?|"
    r"(?:mol|g|kg|mg|mL|L|cm|mm|nm|pm|m|km|kJ|J|Pa|kPa|atm|Hz|kHz|MHz|GHz|eV|amu|°C|°F|K))$",
)

_FONT_CANDIDATES = {
    "latin": (
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\calibri.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ),
    "cjk": (
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    ),
}
_CJK_LANGS = {"zh", "ja", "ko"}


@dataclass
class LabelBox:
    """Single detected text label on an illustration."""

    text: str
    translation: str
    bbox: tuple[int, int, int, int]  # (x1, y1, x2, y2) in pixels
    confidence: float = 1.0
    bg_uniform: bool = True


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
    """Hard gate: returns allow=True ONLY when >= min_ready_ratio (default 85%) of labels are high-confidence and ready."""
    total = len(labels)
    if total == 0:
        return {"allow": False, "total": 0, "ready": 0, "ratio": 0.0, "reason": "no_labels"}
    ready_labels = [lb for lb in labels if _is_label_ready(lb, min_confidence=min_confidence)]
    ratio = len(ready_labels) / total
    allow = ratio >= min_ready_ratio
    return {
        "allow": allow,
        "total": total,
        "ready": len(ready_labels),
        "ratio": round(ratio, 4),
        "reason": "ok" if allow else f"below_threshold_{int(round(min_ready_ratio * 100))}pct",
    }


def _pick_font(size_px: int, target_lang: str = "pl"):
    from PIL import ImageFont

    group = "cjk" if str(target_lang or "").strip().lower()[:2] in _CJK_LANGS else "latin"
    for path in _FONT_CANDIDATES[group]:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, max(9, int(size_px)))
            except Exception:
                continue
    return ImageFont.load_default()


def _sample_border_pixels(im, bbox: tuple[int, int, int, int]) -> list[tuple[int, int, int]]:
    w, h = im.size
    x1, y1, x2, y2 = bbox
    samples: list[tuple[int, int, int]] = []
    px = im.load()
    for x in range(max(0, x1 - 2), min(w, x2 + 2)):
        for y in (max(0, y1 - 2), min(h - 1, y2 + 1)):
            samples.append(px[x, y][:3])
    for y in range(max(0, y1), min(h, y2)):
        for x in (max(0, x1 - 2), min(w - 1, x2 + 1)):
            samples.append(px[x, y][:3])
    return samples


def _sample_border_bg_color(im, bbox: tuple[int, int, int, int]) -> tuple[int, int, int]:
    """Median RGB color from the 1-2px ring just outside the label bounding box."""
    samples = _sample_border_pixels(im, bbox)
    if not samples:
        return (255, 255, 255)
    rs = sorted(c[0] for c in samples)
    gs = sorted(c[1] for c in samples)
    bs = sorted(c[2] for c in samples)
    mid = len(samples) // 2
    return (rs[mid], gs[mid], bs[mid])


def _is_region_bg_uniform(
    im,
    bbox: tuple[int, int, int, int],
    max_channel_std: float = MAX_BG_CHANNEL_STD,
) -> bool:
    """Checks whether the 2px ring around a label bbox has a uniform background (safe for clean overlay)."""
    samples = _sample_border_pixels(im, bbox)
    if len(samples) < 8:
        return False
    n = len(samples)
    for ch in range(3):
        mean = sum(c[ch] for c in samples) / n
        var = sum((c[ch] - mean) ** 2 for c in samples) / n
        if math.sqrt(var) > max_channel_std:
            return False
    return True


def _contrast_text_color(bg_rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    lum = 0.299 * bg_rgb[0] + 0.587 * bg_rgb[1] + 0.114 * bg_rgb[2]
    return (20, 20, 20) if lum >= 135 else (245, 245, 245)


def _wrap_label_lines(draw, text: str, font, max_w: int) -> list[str]:
    words = text.split()
    if len(words) <= 1:
        return [text]
    lines: list[str] = []
    cur = words[0]
    for wd in words[1:]:
        cand = cur + " " + wd
        tb = draw.textbbox((0, 0), cand, font=font)
        if (tb[2] - tb[0]) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = wd
    lines.append(cur)
    return lines


def replace_image_labels_safe(
    src_image_path: str,
    out_image_path: str,
    labels: Sequence[LabelBox],
    target_lang: str = "pl",
    min_confidence: float = MIN_LABEL_CONFIDENCE,
    min_ready_ratio: float = MIN_IMAGE_CONFIDENCE_RATIO,
) -> dict:
    """
    Translates illustration text labels onto a copy ONLY if >= 85% of detected labels pass the confidence gate.
    Otherwise leaves the original untouched (copies original if out_image_path differs).
    """
    gate = evaluate_image_labels_gate(labels, min_confidence=min_confidence, min_ready_ratio=min_ready_ratio)
    if not gate["allow"]:
        if os.path.abspath(src_image_path) != os.path.abspath(out_image_path) and os.path.isfile(src_image_path):
            os.makedirs(os.path.dirname(os.path.abspath(out_image_path)), exist_ok=True)
            shutil.copy2(src_image_path, out_image_path)
        return {
            "applied": False,
            "kept_original": True,
            "replaced": 0,
            **gate,
        }

    from PIL import Image, ImageDraw

    with Image.open(src_image_path) as im_in:
        im = im_in.convert("RGB")

    draw = ImageDraw.Draw(im)
    w, h = im.size
    replaced = 0

    for lb in labels:
        if not _is_label_ready(lb, min_confidence=min_confidence):
            continue
        x1 = max(0, min(w - 1, int(lb.bbox[0])))
        y1 = max(0, min(h - 1, int(lb.bbox[1])))
        x2 = max(x1 + 1, min(w, int(lb.bbox[2])))
        y2 = max(y1 + 1, min(h, int(lb.bbox[3])))
        bg = _sample_border_bg_color(im, (x1, y1, x2, y2))
        fg = _contrast_text_color(bg)

        draw.rectangle([x1, y1, x2, y2], fill=bg)
        box_w = max(8, x2 - x1)
        box_h = max(8, y2 - y1)
        font_sz = max(9, min(32, int(box_h * 0.78)))
        font = _pick_font(font_sz, target_lang=target_lang)
        lines = [lb.translation]
        while font_sz > 9:
            lines = _wrap_label_lines(draw, lb.translation, font, int(box_w * 1.12))
            max_lw = max((draw.textbbox((0, 0), ln, font=font)[2] - draw.textbbox((0, 0), ln, font=font)[0]) for ln in lines)
            line_h = max(10, int(font_sz * 1.15))
            total_h = line_h * len(lines)
            if max_lw <= box_w * 1.15 and total_h <= box_h * 1.12:
                break
            font_sz = max(9, int(font_sz * 0.88))
            font = _pick_font(font_sz, target_lang=target_lang)

        lines = _wrap_label_lines(draw, lb.translation, font, int(box_w * 1.12))
        line_h = max(10, int(font_sz * 1.15))
        total_h = line_h * len(lines)
        ty = y1 + max(0, (box_h - total_h) // 2)
        for ln in lines:
            tb = draw.textbbox((0, 0), ln, font=font)
            tw = tb[2] - tb[0]
            tx = x1 + max(1, (box_w - tw) // 2)
            draw.text((tx, ty), ln, fill=fg, font=font)
            ty += line_h
        replaced += 1

    os.makedirs(os.path.dirname(os.path.abspath(out_image_path)), exist_ok=True)
    im.save(out_image_path)
    return {
        "applied": True,
        "kept_original": False,
        "replaced": replaced,
        **gate,
    }


def _parse_vision_labels_json(
    raw: str,
    img_w: int,
    img_h: int,
    im=None,
) -> list[LabelBox]:
    """Parses Vision JSON response (0..1000 normalized bboxes) into pixel-space LabelBox objects."""
    cleaned = re.sub(r"<(?:think|thought)>.*?(?:</(?:think|thought)>|$)", "", raw or "", flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned.strip(), flags=re.IGNORECASE).strip()
    m = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if not m:
        return []
    try:
        payload = json.loads(m.group(0))
    except Exception:
        return []
    if not isinstance(payload, dict) or not payload.get("has_translatable_text"):
        return []
    raw_labels = payload.get("labels")
    if not isinstance(raw_labels, list):
        return []

    out: list[LabelBox] = []
    for item in raw_labels:
        if not isinstance(item, dict):
            continue
        src_txt = re.sub(r"\s+", " ", str(item.get("text") or "")).strip()
        tr_txt = re.sub(r"\s+", " ", str(item.get("translation") or "")).strip()
        if not src_txt or not tr_txt:
            continue
        if _NON_TRANSLATABLE_TOKEN_RE.match(src_txt):
            continue
        bbox_raw = item.get("bbox")
        if not isinstance(bbox_raw, (list, tuple)) or len(bbox_raw) != 4:
            continue
        try:
            nx1, ny1, nx2, ny2 = [float(v) for v in bbox_raw]
        except (TypeError, ValueError):
            continue
        if max(nx1, ny1, nx2, ny2) <= 1.05:
            nx1, ny1, nx2, ny2 = nx1 * 1000.0, ny1 * 1000.0, nx2 * 1000.0, ny2 * 1000.0
        x1 = max(0, min(img_w - 1, int(round(nx1 * img_w / 1000.0))))
        y1 = max(0, min(img_h - 1, int(round(ny1 * img_h / 1000.0))))
        x2 = max(x1 + 1, min(img_w, int(round(nx2 * img_w / 1000.0))))
        y2 = max(y1 + 1, min(img_h, int(round(ny2 * img_h / 1000.0))))
        if (x2 - x1) < 8 or (y2 - y1) < 8 or (x2 - x1) > img_w * 0.96 or (y2 - y1) > img_h * 0.55:
            continue
        try:
            conf = float(item.get("confidence", 0.0))
        except (TypeError, ValueError):
            conf = 0.0
        bg_ok = _is_region_bg_uniform(im, (x1, y1, x2, y2)) if im is not None else True
        out.append(LabelBox(text=src_txt, translation=tr_txt, bbox=(x1, y1, x2, y2), confidence=conf, bg_uniform=bg_ok))
    return out


def sort_image_vision_chain(vision_chain: Sequence[dict]) -> list[dict]:
    """Orders Vision engines for illustration label translation: Gemma / Local -> DeepSeek -> Gemini -> others."""
    def _rank(eng: dict) -> tuple[int, int]:
        u = (eng.get("api_url") or "").strip().lower()
        m = (eng.get("model_id") or "").strip().lower()
        is_local = u.startswith("http://")
        if "gemma" in m and is_local:
            return (0, 0)
        if is_local:
            return (1, 0)
        if "gemma" in m:
            return (2, 0)
        if "deepseek" in m:
            return (3, 0)
        if "gemini" in m:
            return (4, 0)
        return (5, 0)

    return sorted(list(vision_chain or []), key=_rank)


def detect_and_translate_image_labels(
    img_path: str,
    target_lang_name: str,
    vision_chain: Sequence[dict],
    call_vision: Callable | None = None,
) -> tuple[list[LabelBox], str]:
    """Calls the first working Vision engine in vision_chain to locate & translate labels in an illustration."""
    if not img_path or not os.path.isfile(img_path) or not vision_chain:
        return [], ""

    from PIL import Image
    from acx_core.extractors.media_extractor import _NON_VISION_ENGINES, _encode_image_for_vision
    from acx_core.llm.client import safe_chat_completion

    with Image.open(img_path) as im_in:
        im_rgb = im_in.convert("RGB")
        orig_w, orig_h = im_rgb.size

    if orig_w < MIN_IMAGE_WIDTH or orig_h < MIN_IMAGE_HEIGHT or (orig_w * orig_h) < MIN_IMAGE_AREA:
        return [], "skip_small"

    encoded = _encode_image_for_vision(img_path, max_side=1024)
    if not encoded:
        return [], "encode_error"
    data_url, _, _ = encoded
    prompt = _IMG_LABEL_PROMPT.format(target_lang_name=target_lang_name or "Polish")
    messages = [{
        "role": "user",
        "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": data_url}},
        ],
    }]

    last_err = ""
    for eng in vision_chain:
        u = (eng.get("api_url") or "").strip().rstrip("/")
        m = (eng.get("model_id") or "").strip()
        k = (eng.get("api_key") or "").strip()
        if not u or not m or (u.lower(), m.lower()) in _NON_VISION_ENGINES:
            continue
        is_local = u.lower().startswith("http://")
        payload = {"model": m, "messages": messages, "max_tokens": 1400, "temperature": 0.1}
        try:
            if call_vision is not None:
                raw = call_vision(eng, messages)
            else:
                raw = safe_chat_completion(
                    u, k, payload,
                    idle_timeout=120 if is_local else 60,
                    total_timeout=240 if is_local else 120,
                    max_retries=1,
                    use_stream=False,
                    apply_controls=True,
                    apply_temperature=False,
                )
            labels = _parse_vision_labels_json(raw or "", orig_w, orig_h, im=im_rgb)
            return labels, m
        except Exception as err:
            last_err = f"{m}: {str(err)[:160]}"
            err_l = str(err).lower()
            if any(h in err_l for h in ("image_url", "vision", "multimodal", "does not support image", "invalid content type", "content must be a string", "unsupported")):
                _NON_VISION_ENGINES.add((u.lower(), m.lower()))
            continue
    return [], (f"vision_error:{last_err}" if last_err else "vision_error")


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
) -> dict:
    """
    Phase 2b pipeline runner: inspects book illustrations referenced in chunk_sections,
    detects translatable text labels via Vision, and overlays translations ONLY when >=85%
    of detected labels pass confidence + uniform-background checks. Caches decisions in progress.json
    and keeps untouched originals in <images_dir>/_orig_img/ so rebuilds are idempotent.
    """
    stats = {"checked": 0, "applied": 0, "kept_original": 0, "cached": 0, "no_text": 0, "errors": 0}
    if not images_dir or not os.path.isdir(images_dir) or not vision_chain:
        return stats

    # Collect unique image filenames actually referenced in HTML sections (in reading order)
    ref_files: list[str] = []
    seen: set[str] = set()
    img_src_re = re.compile(r'<img\b[^>]*\bsrc=["\']([^"\']+)["\']', flags=re.IGNORECASE)
    for sec in chunk_sections or []:
        for m in img_src_re.finditer(sec or ""):
            fname = os.path.basename(m.group(1).split("?")[0])
            if not fname or fname in seen or "_cover." in fname.lower():
                continue
            full_p = os.path.join(images_dir, fname)
            if os.path.isfile(full_p):
                seen.add(fname)
                ref_files.append(fname)

    if not ref_files:
        return stats

    ordered_chain = sort_image_vision_chain(vision_chain)
    orig_backup_dir = os.path.join(images_dir, "_orig_img")
    cache = progress.setdefault("translated_images", {}) if isinstance(progress, dict) else {}
    lang_code = str(target_lang or "pl").strip().lower()[:5]
    consec_errors = 0
    dirty = False
    chain_desc = " → ".join(e.get("model_id") or "?" for e in ordered_chain[:3])

    print(
        f"🖼️ Tłumaczenie napisów na ilustracjach (Vision beta, próg ≥{int(round(min_ready_ratio * 100))}% | {chain_desc}): "
        f"sprawdzam {len(ref_files)} grafik…",
        flush=True,
    )

    for fname in ref_files:
        cache_key = f"{fname}|{lang_code}"
        if cache_key in cache and isinstance(cache[cache_key], dict):
            stats["cached"] += 1
            if cache[cache_key].get("status") == "applied":
                stats["applied"] += 1
            else:
                stats["kept_original"] += 1
            continue

        cur_path = os.path.join(images_dir, fname)
        orig_path = os.path.join(orig_backup_dir, fname)
        src_for_vision = orig_path if os.path.isfile(orig_path) else cur_path

        stats["checked"] += 1
        labels, engine_used = detect_and_translate_image_labels(
            src_for_vision,
            target_lang_name=target_lang_name,
            vision_chain=ordered_chain,
            call_vision=call_vision,
        )
        if engine_used == "skip_small":
            cache[cache_key] = {"status": "skip_small"}
            stats["kept_original"] += 1
            dirty = True
            continue
        if engine_used.startswith("vision_error") or engine_used == "encode_error":
            stats["errors"] += 1
            consec_errors += 1
            err_detail = engine_used.split(":", 1)[1] if ":" in engine_used else engine_used
            if consec_errors == 1 and err_detail:
                print(f"   ⚠️ Błąd Vision ({fname}): {err_detail}", flush=True)
            if consec_errors >= 3:
                print("   ⚠️ Przerwano tłumaczenie grafik po 3 kolejnych błędach Vision — pozostałe w oryginale.", flush=True)
                break
            continue

        consec_errors = 0
        # Keep only labels whose translation actually differs from source text
        changed_labels = [lb for lb in labels if lb.text.strip().lower() != lb.translation.strip().lower()]
        if not changed_labels:
            cache[cache_key] = {"status": "no_text", "engine": engine_used}
            stats["no_text"] += 1
            stats["kept_original"] += 1
            dirty = True
            continue

        gate = evaluate_image_labels_gate(changed_labels, min_confidence=min_confidence, min_ready_ratio=min_ready_ratio)
        if gate["allow"]:
            os.makedirs(orig_backup_dir, exist_ok=True)
            if not os.path.isfile(orig_path):
                shutil.copy2(cur_path, orig_path)
            res = replace_image_labels_safe(
                orig_path,
                cur_path,
                changed_labels,
                target_lang=lang_code,
                min_confidence=min_confidence,
                min_ready_ratio=min_ready_ratio,
            )
            if res.get("applied"):
                stats["applied"] += 1
                cache[cache_key] = {
                    "status": "applied",
                    "replaced": res.get("replaced", 0),
                    "ratio": res.get("ratio", 1.0),
                    "engine": engine_used,
                }
            else:
                stats["kept_original"] += 1
                cache[cache_key] = {"status": "kept_original", "reason": res.get("reason", ""), "engine": engine_used}
        else:
            stats["kept_original"] += 1
            cache[cache_key] = {
                "status": "kept_original",
                "reason": gate.get("reason", ""),
                "ratio": gate.get("ratio", 0.0),
                "total": gate.get("total", 0),
                "engine": engine_used,
            }
        dirty = True

        if dirty and progress_file and save_progress_fn and isinstance(progress, dict) and (stats["checked"] % 5 == 0):
            try:
                save_progress_fn(progress_file, progress)
                dirty = False
            except Exception:
                pass

    if dirty and progress_file and save_progress_fn and isinstance(progress, dict):
        try:
            save_progress_fn(progress_file, progress)
        except Exception:
            pass

    print(
        f"   ✓ Ilustracje (Vision beta): przetłumaczono {stats['applied']} szt. | "
        f"pozostawiono oryginał: {stats['kept_original']} szt. "
        f"(bez napisów: {stats['no_text']}, z cache: {stats['cached']})",
        flush=True,
    )
    return stats
