"""Phase 2b (beta): safe illustration label translation with strict >=85% confidence gate."""

from __future__ import annotations

from dataclasses import dataclass
import os
import shutil
from typing import Sequence

MIN_IMAGE_CONFIDENCE_RATIO = 0.85
MIN_LABEL_CONFIDENCE = 0.85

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


def _sample_border_bg_color(im, bbox: tuple[int, int, int, int]) -> tuple[int, int, int]:
    """Median RGB color from the 1-2px ring just outside the label bounding box."""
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
    if not samples:
        return (255, 255, 255)
    rs = sorted(c[0] for c in samples)
    gs = sorted(c[1] for c in samples)
    bs = sorted(c[2] for c in samples)
    mid = len(samples) // 2
    return (rs[mid], gs[mid], bs[mid])


def _contrast_text_color(bg_rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    lum = 0.299 * bg_rgb[0] + 0.587 * bg_rgb[1] + 0.114 * bg_rgb[2]
    return (20, 20, 20) if lum >= 135 else (245, 245, 245)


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
        # Fit font size into box width/height (min 70% scale, floor 9px)
        font_sz = max(9, int(box_h * 0.78))
        font = _pick_font(font_sz, target_lang=target_lang)
        while font_sz > 9:
            tb = draw.textbbox((0, 0), lb.translation, font=font)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
            if tw <= box_w * 1.15 and th <= box_h * 1.05:
                break
            font_sz = max(9, int(font_sz * 0.88))
            font = _pick_font(font_sz, target_lang=target_lang)

        tb = draw.textbbox((0, 0), lb.translation, font=font)
        th = tb[3] - tb[1]
        ty = y1 + max(0, (box_h - th) // 2)
        draw.text((x1 + 1, ty), lb.translation, fill=fg, font=font)
        replaced += 1

    os.makedirs(os.path.dirname(os.path.abspath(out_image_path)), exist_ok=True)
    im.save(out_image_path)
    return {
        "applied": True,
        "kept_original": False,
        "replaced": replaced,
        **gate,
    }
