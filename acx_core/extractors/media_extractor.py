"""Raster & vector PDF media extraction plus Vision captioning helpers."""

from __future__ import annotations

import base64
import hashlib
import io
import logging
import math
import os
import re
from bs4 import Tag
from pypdf import PdfReader

from acx_core.extractors.inline_images import is_blank_image, orient_image, page_image_matrices
from acx_core.llm.client import safe_chat_completion
from acx_core.llm.router import _dedupe_engines, _has_valid_api_key, _is_google_translate_engine

try:
    import pypdfium2 as pdfium
except ImportError:
    pdfium = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

_NON_VISION_ENGINES: set[tuple[str, str]] = set()
_TEXT_ONLY_MODEL_HINTS = (
    # deepseek-flash ma eksperymentalną obsługę obrazów (Vision ✅); deepseek-v4-pro / chat / reasoner — bez Vision ❌
    "deepseek-chat", "deepseek-reasoner", "deepseek-r1", "deepseek-v3", "deepseek-v4-pro",
    "command-a", "command-r", "gpt-oss", "qwen3-coder", "codestral",
    "glm-4.5-flash", "glm-4.5-air", "glm-4-flash", "glm-4-plus", "glm-z1", "llama-3.3", "llama-3.1",
)
_CAPTION_PREFIX_RE = re.compile(
    r"^(?:si-?fu|sifu|mistrz|master|grandmaster|rys\.?|ryc\.?|fig\.?|figure|fot\.?|foto|"
    r"zdj[ęe]cie|ilustracja|obraz|diagram|schemat|tabela|table|meridian|punkty|mapa|"
    r"abb\.?|bild|photo|image|pic\.?|\d+\s*[\.\)]\s+)",
    flags=re.IGNORECASE,
)


def _page_area_pts(page) -> float:
    try:
        mb = page.mediabox
        return max(1.0, float(mb.width) * float(mb.height))
    except Exception:
        return 0.0


def _image_page_coverage(matrix, page_area: float) -> float:
    if not matrix or page_area <= 0.0:
        return 0.0
    try:
        a, b, c, d = (float(matrix[i]) for i in range(4))
        draw_w = math.hypot(a, b)
        draw_h = math.hypot(c, d)
        return (draw_w * draw_h) / page_area
    except Exception:
        return 0.0


def _detect_scanned_book_pages(reader: PdfReader) -> set[int]:
    """Identify pages whose single full-page bitmap (>=82% of page area) is a scanned page carrier, not a figure."""
    candidates: set[int] = set()
    ocr_backed: set[int] = set()
    for idx, page in enumerate(reader.pages):
        p_num = idx + 1
        try:
            imgs = list(page.images)
        except Exception:
            imgs = []
        if len(imgs) != 1:
            continue
        p_area = _page_area_pts(page)
        matrices = page_image_matrices(page, reader)
        img0 = imgs[0]
        m = matrices.get("/" + os.path.splitext(str(img0.name))[0].lstrip("/"))
        cov = _image_page_coverage(m, p_area)
        if cov < 0.82:
            # Fallback when content stream uses nested Form XObject: check large page-proportioned bitmap
            try:
                pil0 = img0.image
                if pil0 is not None and m is None:
                    pw, ph = float(page.mediabox.width), float(page.mediabox.height)
                    iw, ih = pil0.size
                    if max(iw, ih) >= 1000 and min(iw, ih) >= 650 and pw > 0 and ph > 0:
                        ar_img = iw / max(1, ih)
                        ar_pg = pw / ph
                        if 0.72 <= (ar_img / ar_pg) <= 1.38:
                            cov = 0.90
            except Exception:
                pass
        if cov < 0.82:
            continue
        try:
            txt_len = len((page.extract_text() or "").strip())
        except Exception:
            txt_len = 0
        candidates.add(p_num)
        if txt_len >= 80:
            ocr_backed.add(p_num)
    # A book with >=3 full-page scanned pages (or >=50% of multi-page PDF) has scan-carrier bitmaps on those pages.
    # For non-scanned books, only skip a full-page bitmap if it sits underneath real OCR/body text (txt_len >= 80),
    # preserving standalone full-page plates/maps and cover art on page 1.
    total_p = len(reader.pages)
    is_scanned_book = len(candidates) >= 3 or (total_p >= 2 and len(candidates) >= max(2, int(total_p * 0.5)))
    if is_scanned_book:
        return candidates
    return {p for p in ocr_backed if p > 1}


def extract_pdf_images(pdf_path: str, target_dir: str, min_size: int = 45) -> tuple[int, dict[int, list[str]]]:
    from PIL import Image

    os.makedirs(target_dir, exist_ok=True)
    reader = PdfReader(pdf_path)
    pdf_doc = pdfium.PdfDocument(pdf_path)
    saved_count = 0
    skipped_scan_pages = 0
    page_images_map: dict[int, list[str]] = {}
    img_hash_occurrences: dict[str, list[tuple[int, str, int, int]]] = {}
    scan_carrier_pages = _detect_scanned_book_pages(reader)

    meta = reader.metadata or {}
    is_acx_pdf = (
        bool(meta.get("/ACX_ID"))
        or "aquarius codex" in str(meta.get("/Creator") or "").lower()
        or "aquarius codex" in str(meta.get("/Producer") or "").lower()
    )

    for page_idx, page in enumerate(reader.pages):
        page_num = page_idx + 1
        img_counter = 0
        if page_num in scan_carrier_pages:
            skipped_scan_pages += 1
            continue
        try:
            page_rotate = int(page.rotation or 0)
        except Exception:
            page_rotate = 0

        try:
            images = list(page.images)
        except Exception:
            images = []
        matrices = page_image_matrices(page, reader) if images else {}
        if len(images) > 1 and matrices:
            def _img_reading_order_key(pair):
                orig_i, img_f = pair
                m = matrices.get("/" + os.path.splitext(str(img_f.name))[0].lstrip("/"))
                if not m or len(m) < 6:
                    return (1, 0.0, 0.0, orig_i)
                a, b, c, d, e, f = (float(v) for v in m[:6])
                ys = (f, b + f, d + f, b + d + f)
                xs = (e, a + e, c + e, a + c + e)
                y_top = max(ys)
                x_left = min(xs)
                # Bucket y into 12pt rows so figures side by side sort left-to-right, and top-to-bottom vertically
                return (0, -round(y_top / 12.0), round(x_left, 1), orig_i)

            images = [img_f for _, img_f in sorted(enumerate(images), key=_img_reading_order_key)]

        for img_file in images:
            try:
                pil_img = img_file.image
                if pil_img is None:
                    continue
                w, h = pil_img.size
                if w < min_size and h < min_size:
                    continue
                if w / max(1, h) > 15 or h / max(1, w) > 15:
                    continue
                matrix = matrices.get("/" + os.path.splitext(str(img_file.name))[0].lstrip("/"))
                if matrix and max(abs(matrix[0]), abs(matrix[1])) < 20 and max(abs(matrix[2]), abs(matrix[3])) < 14:
                    continue  # a single character of the text kept as a picture, not an illustration

                if pil_img.mode in ("RGBA", "LA") or (pil_img.mode == "P" and "transparency" in pil_img.info):
                    rgba = pil_img.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[3])
                    rgb_img = bg
                else:
                    rgb_img = pil_img.convert("RGB")
                if is_blank_image(rgb_img):
                    continue
                # the bitmap may be stored mirrored or turned; its placement on the page puts it right
                rgb_img = orient_image(rgb_img, matrix, page_rotate)

                sig_bytes = rgb_img.convert("L").resize((32, 32)).tobytes() + f"|{w}x{h}".encode("ascii")
                img_sig = hashlib.md5(sig_bytes).hexdigest()

                img_counter += 1
                filename = f"strona_{page_num:03d}_img_{img_counter}.png"
                out_path = os.path.join(target_dir, filename)
                rgb_img.save(out_path, format="PNG")
                saved_count += 1
                page_images_map.setdefault(page_num, []).append(filename)
                img_hash_occurrences.setdefault(img_sig, []).append((page_num, filename, w, h))
            except Exception:
                continue

        if img_counter == 0:
            txt_len = len((page.extract_text() or "").strip())
            try:
                contents = page.get_contents()
                stream_len = len(contents.get_data()) if contents else 0
            except Exception:
                stream_len = 0

            if txt_len < 150 and stream_len > 2500:
                try:
                    schemat_name = f"strona_{page_num:03d}_schemat.png"
                    bitmap = pdf_doc[page_idx].render(scale=200 / 72)
                    bitmap.to_pil().save(os.path.join(target_dir, schemat_name), format="PNG")
                    saved_count += 1
                    page_images_map.setdefault(page_num, []).append(schemat_name)
                except Exception as err:
                    logger.warning("Nie udało się zapisać renderu strony jako schematu: %s", err)

    pdf_doc.close()

    min_repeat = 2 if is_acx_pdf else 3
    removed_wm = 0
    for occs in img_hash_occurrences.values():
        distinct_pages = {p for p, _, _, _ in occs}
        max_dim = max(occs[0][2], occs[0][3])
        if len(distinct_pages) >= min_repeat and max_dim >= 220:
            for p_num, fname, _, _ in occs:
                if p_num in page_images_map and fname in page_images_map[p_num]:
                    page_images_map[p_num].remove(fname)
                    if not page_images_map[p_num]:
                        del page_images_map[p_num]
                f_full = os.path.join(target_dir, fname)
                if os.path.exists(f_full):
                    try:
                        os.remove(f_full)
                    except OSError:
                        pass
                saved_count = max(0, saved_count - 1)
                removed_wm += 1

    if skipped_scan_pages:
        print(f"📄 Odfiltrowano pełnostronicowe skany stron ({skipped_scan_pages} szt.) — treść odczyta OCR/Docling, bez wklejania skanu jako ilustracji.")

    if removed_wm:
        print(f"🛡️ Odfiltrowano powtarzający się znak wodny / logo ({removed_wm} szt.) — nie trafi jako grafika do treści.")

    return saved_count, page_images_map


def extract_vector_figures(
    pdf_path: str,
    target_dir: str,
    page_images_map: dict[int, list[str]],
    skip_pages: set[int] | None = None,
) -> int:
    try:
        import pypdfium2.raw as pdfium_raw
    except Exception:
        return 0
    if pdfium is None:
        return 0
    os.makedirs(target_dir, exist_ok=True)
    skip = skip_pages or set()
    added = 0
    try:
        doc = pdfium.PdfDocument(pdf_path)
    except Exception:
        return 0
    try:
        for pi in range(len(doc)):
            p_num = pi + 1
            if p_num == 1 or p_num in skip or page_images_map.get(p_num):
                continue
            try:
                page = doc[pi]
                pw, ph = page.get_size()
                boxes = []
                for obj in page.get_objects(max_depth=1):
                    if obj.type != pdfium_raw.FPDF_PAGEOBJ_FORM:
                        continue
                    b = obj.get_bounds() if hasattr(obj, "get_bounds") else obj.get_pos()
                    l, bo, r, t = (float(v) for v in b)
                    w, h = r - l, t - bo
                    if w < 40 or h < 30 or (w > 0.92 * pw and h > 0.85 * ph):
                        continue
                    boxes.append((l, bo, r, t))
                if not boxes:
                    continue
                scale = 2.0
                bmp = page.render(scale=scale).to_pil().convert("RGB")
                try:
                    tp = page.get_textpage()
                except Exception:
                    tp = None
                cap_boxes = []
                prose_lines: list[tuple[float, float, float, float, str]] = []  # (x0, y0, x1, y1, text)
                if tp is not None:
                    try:
                        for word in ("Fig", "FIG", "Rys", "Ryc"):
                            srch = tp.search(word, match_case=True)
                            while True:
                                hit = srch.get_next()
                                if not hit:
                                    break
                                ci = hit[0]
                                cb = tp.get_charbox(ci)
                                cap_boxes.append((float(cb[0]), float(cb[1]), float(cb[2]), float(cb[3])))
                    except Exception:
                        cap_boxes = []
                    # Collect body-text lines on the page so vector crops never swallow surrounding prose paragraphs
                    try:
                        n_ch = tp.count_chars()
                        raw_lines: list[list] = []
                        for ci in range(n_ch):
                            ch = tp.get_text_range(ci, 1)
                            if not ch or ch.isspace():
                                continue
                            cb = tp.get_charbox(ci)
                            cy = 0.5 * (float(cb[1]) + float(cb[3]))
                            if raw_lines and abs(raw_lines[-1][0] - cy) <= 4.0:
                                raw_lines[-1][1] = min(raw_lines[-1][1], float(cb[0]))
                                raw_lines[-1][2] = min(raw_lines[-1][2], float(cb[1]))
                                raw_lines[-1][3] = max(raw_lines[-1][3], float(cb[2]))
                                raw_lines[-1][4] = max(raw_lines[-1][4], float(cb[3]))
                                raw_lines[-1][5] += ch
                            else:
                                raw_lines.append([cy, float(cb[0]), float(cb[1]), float(cb[2]), float(cb[3]), ch])
                        for _cy, lx0, ly0, lx1, ly1, ltxt in raw_lines:
                            lw = lx1 - lx0
                            n_alpha = sum(1 for c in ltxt if c.isalpha())
                            if (lw >= 0.45 * pw and n_alpha >= 12) or (lw >= 110.0 and n_alpha >= 18):
                                prose_lines.append((lx0, ly0, lx1, ly1, ltxt))
                    except Exception:
                        prose_lines = []
                for k, (l, bo, r, t) in enumerate(sorted(boxes, key=lambda bb: (-round(bb[3], 1), bb[0])), start=1):
                    fig_no = ""
                    cap_hit = [cb for cb in cap_boxes if l - 40 <= cb[0] <= r + 10 and bo - 45 <= cb[1] <= t]
                    if cap_hit:
                        cb = max(cap_hit, key=lambda c: c[1])
                        try:
                            cap = tp.get_text_bounded(left=max(0, cb[0] - 2), bottom=cb[1] - 2, right=min(pw, cb[0] + 90), top=cb[3] + 2)
                            m = re.search(r"(?:F\s*IG|Fig|Rys|Ryc)\.?\s*(\d{1,3}[a-z]?)", cap or "")
                            if m:
                                fig_no = m.group(1)
                        except Exception:
                            logger.debug("Reading figure caption text failed", exc_info=True)
                        _cut = cb[3] + 1.1 * max(4.0, cb[3] - cb[1]) + 2
                        if bo <= cb[3] <= t and _cut < t - 20:
                            bo = _cut
                    # Skip tiny inline vector glyphs sitting directly beside a prose line with no caption
                    if not fig_no and (t - bo) < 45.0:
                        side_prose = any(
                            min(ly1, t) - max(ly0, bo) >= 4.0 and (lx1 <= l + 6.0 or lx0 >= r - 6.0)
                            for lx0, ly0, lx1, ly1, _ in prose_lines
                        )
                        if side_prose:
                            continue
                    # Trim top/bottom of oversized Form XObject bbox if full-width prose lines intrude into its margin
                    mid_y = 0.5 * (bo + t)
                    for lx0, ly0, lx1, ly1, _ in prose_lines:
                        if lx1 <= l + 4.0 or lx0 >= r - 4.0:
                            continue
                        # Prose line intruding from above (overlaps top half of Form XObject or extends outside it horizontally)
                        if ly0 < t and ly1 > mid_y and (lx0 < l - 12.0 or lx1 > r + 12.0):
                            if ly0 - 2.0 > bo + 20.0:
                                t = min(t, ly0 - 2.0)
                        # Prose line intruding from below
                        if ly1 > bo and ly0 < mid_y and (lx0 < l - 12.0 or lx1 > r + 12.0):
                            if ly1 + 2.0 < t - 20.0:
                                bo = max(bo, ly1 + 2.0)
                    # Adaptive margins: do not inflate small objects with 36pt side margins, and clamp margins to nearby prose
                    w_cur, h_cur = r - l, t - bo
                    if w_cur < 40.0 or h_cur < 28.0:
                        continue
                    pad_top = 6.0 if h_cur >= 60.0 else 2.5
                    pad_bot = 6.0 if h_cur >= 60.0 else 2.5
                    side_l = 24.0 if w_cur >= 90.0 else 3.0
                    side_r = 24.0 if w_cur >= 90.0 else 3.0
                    cl, cbo, cr, ct = l - side_l, bo - pad_bot, r + side_r, t + pad_top
                    for lx0, ly0, lx1, ly1, _ in prose_lines:
                        if lx1 > cl and lx0 < cr:
                            if ly0 >= t - 1.0 and ly0 < ct:
                                ct = max(t, ly0 - 1.5)
                            if ly1 <= bo + 1.0 and ly1 > cbo:
                                cbo = min(bo, ly1 + 1.5)
                        if ly1 > cbo and ly0 < ct:
                            if lx1 <= l + 1.0 and lx1 > cl:
                                cl = min(l, lx1 + 1.5)
                            if lx0 >= r - 1.0 and lx0 < cr:
                                cr = max(r, lx0 - 1.5)
                    box = (
                        max(0, int(cl * scale)),
                        max(0, int((ph - ct) * scale)),
                        min(bmp.width, int(cr * scale)),
                        min(bmp.height, int((ph - cbo) * scale)),
                    )
                    crop = bmp.crop(box)
                    try:
                        from PIL import ImageOps
                        _bb = ImageOps.invert(crop.convert("L")).point(lambda v: 255 if v > 25 else 0).getbbox()
                        if _bb:
                            m_px = int(6 * scale)
                            crop = crop.crop((
                                max(0, _bb[0] - m_px),
                                max(0, _bb[1] - m_px),
                                min(crop.width, _bb[2] + m_px),
                                min(crop.height, _bb[3] + m_px),
                            ))
                    except Exception:
                        logger.debug("Trimming vector figure crop failed", exc_info=True)
                    if crop.width < 80 or crop.height < 80:
                        continue
                    if crop.convert("L").getextrema()[0] > 235:
                        continue
                    fname = f"strona_{p_num:03d}_rys_{k}" + (f"_fig{fig_no}" if fig_no else "") + ".png"
                    crop.save(os.path.join(target_dir, fname), format="PNG")
                    page_images_map.setdefault(p_num, []).append(fname)
                    added += 1
                if tp is not None:
                    try:
                        tp.close()
                    except Exception:
                        logger.debug("Closing pdfium text page failed", exc_info=True)
            except Exception:
                continue
    finally:
        try:
            doc.close()
        except Exception:
            logger.debug("Closing pdfium document failed", exc_info=True)
    return added


def _is_likely_vision_engine(eng: dict) -> bool:
    if not eng or _is_google_translate_engine(eng):
        return False
    u = (eng.get("api_url") or "").strip().rstrip("/").lower()
    m = (eng.get("model_id") or "").strip().lower()
    k = (eng.get("api_key") or "").strip()
    if not u or not m or not _has_valid_api_key(u, k, m):
        return False
    if (u, m) in _NON_VISION_ENGINES:
        return False
    if any(h in m for h in _TEXT_ONLY_MODEL_HINTS):
        return False
    return True


def build_vision_engine_chain(
    ai_mode: str,
    local_engine: dict | None,
    expert_chain: list[dict],
    cloud_slots: list[dict],
    proofread_chain: list[dict],
) -> list[dict]:
    raw: list[dict] = []
    if ai_mode == "local":
        if local_engine:
            raw.append(local_engine)
        for e in proofread_chain or []:
            if (e.get("api_url") or "").lower().startswith("http://"):
                raw.append(e)
    elif ai_mode == "hybrid":
        if local_engine:
            raw.append(local_engine)
        for chain in (proofread_chain, expert_chain, cloud_slots):
            for e in chain or []:
                if (e.get("api_url") or "").lower().startswith("http://"):
                    raw.append(e)
        for chain in (expert_chain, cloud_slots, proofread_chain):
            for e in chain or []:
                if not (e.get("api_url") or "").lower().startswith("http://"):
                    raw.append(e)
    else:
        for chain in (cloud_slots, expert_chain, proofread_chain):
            for e in chain or []:
                if not (e.get("api_url") or "").lower().startswith("http://"):
                    raw.append(e)

    return [e for e in _dedupe_engines(raw) if _is_likely_vision_engine(e)]


def _figure_has_original_caption(fig_tag) -> bool:
    existing_fc = fig_tag.find("figcaption")
    if existing_fc and existing_fc.get_text(" ", strip=True):
        return True

    def _next_meaningful(node, backward: bool = False):
        cur = node.previous_sibling if backward else node.next_sibling
        steps = 0
        while cur is not None and steps < 5:
            steps += 1
            if isinstance(cur, Tag):
                if cur.name in ("figure", "img", "h1", "h2", "h3", "h4"):
                    return None
                txt = cur.get_text(" ", strip=True)
                if txt:
                    return cur
            cur = cur.previous_sibling if backward else cur.next_sibling
        return None

    for neigh in (_next_meaningful(fig_tag, backward=False), _next_meaningful(fig_tag, backward=True)):
        if neigh is None or neigh.name != "p":
            continue
        txt = re.sub(r"\s+", " ", neigh.get_text(" ", strip=True)).strip()
        if not txt or len(txt) < 6 or len(txt) > 145:
            continue
        if _CAPTION_PREFIX_RE.match(txt):
            return True
        words = txt.split()
        if len(txt) <= 88 and 2 <= len(words) <= 13 and not txt.startswith(("—", "–", "-", "„", '"')) and not txt.endswith("?"):
            if txt.count(".") <= 1:
                return True
    return False


def _extract_surrounding_context(fig_tag, max_chars: int = 260) -> str:
    parts: list[str] = []
    for backward in (True, False):
        cur = fig_tag.previous_sibling if backward else fig_tag.next_sibling
        steps = 0
        while cur is not None and steps < 6:
            steps += 1
            if isinstance(cur, Tag):
                txt = re.sub(r"\s+", " ", cur.get_text(" ", strip=True)).strip()
                if len(txt) >= 25:
                    parts.append(txt[: max_chars // 2])
                    break
            cur = cur.previous_sibling if backward else cur.next_sibling
    return " | ".join(parts)[:max_chars]


def _encode_image_for_vision(img_path: str, max_side: int = 768) -> tuple[str, int, int] | None:
    if not img_path or not os.path.isfile(img_path):
        return None
    try:
        from PIL import Image
        with Image.open(img_path) as im:
            ow, oh = im.size
            if ow < 120 or oh < 120:
                return ("", ow, oh)
            rgb = im.convert("RGB")
            rgb.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=78)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            return (f"data:image/jpeg;base64,{b64}", ow, oh)
    except Exception:
        return None


def _call_vision_caption_one(
    data_uri: str,
    book_title: str,
    context_text: str,
    target_lang_name: str,
    vision_chain: list[dict],
) -> tuple[str | None, str]:
    prompt = (
        f"You are adding an optional short caption in {target_lang_name} for a book illustration.\n"
        f"Book title: {book_title}\n"
        + (f"Nearby book text (for context): {context_text}\n" if context_text else "")
        + "STRICT RULES:\n"
        "1. First inspect the image: if it ALREADY contains readable labels/captions/titles explaining it, "
        "or is a text-heavy diagram/chart/table, decorative ornament, page border, or logo — reply EXACTLY: NONE\n"
        "2. Otherwise, write ONE concise, natural caption (4 to 10 words max) in "
        f"{target_lang_name}, with NO quotes, NO leading 'Figure 1:'/'Rys. 1:' numbering, and NO trailing explanation.\n"
        "3. Do NOT guess specialized martial-arts stances, anatomical names, or proper names unless clearly supported by the nearby context — describe visually and neutrally."
    )

    for eng in vision_chain:
        if not _is_likely_vision_engine(eng):
            continue
        u = eng["api_url"]
        k = eng["api_key"]
        m = eng["model_id"]
        is_local = u.lower().startswith("http://")
        payload = {
            "model": m,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_uri}},
                    ],
                }
            ],
            "max_tokens": 60,
            "temperature": 0.15,
        }
        try:
            raw = safe_chat_completion(
                u, k, payload,
                idle_timeout=90 if is_local else 45,
                total_timeout=180 if is_local else 90,
                max_retries=1,
                use_stream=False,
                apply_controls=True,
                apply_temperature=False,
            ).strip()
            raw = re.sub(r"<(?:think|thought)>.*?</(?:think|thought)>", "", raw, flags=re.DOTALL | re.IGNORECASE).strip()
            first_ln = raw.splitlines()[0].strip().strip('"\'«»„”*# ') if raw else ""
            if not first_ln or first_ln.upper() == "NONE" or first_ln.upper().startswith("NONE "):
                return "", m
            if 3 <= len(first_ln) <= 130:
                return first_ln, m
            return "", m
        except Exception as e:
            low_e = str(e).lower()
            if any(tok in low_e for tok in ("image", "vision", "multimodal", "content must be a string", "400", "422", "unsupported")):
                _NON_VISION_ENGINES.add((u.rstrip("/").lower(), m.lower()))
                print(f"  ℹ️ [Vision] Model '{m}' nie obsługuje obrazów — pomijam go w opisywaniu zdjęć.", flush=True)
            elif is_local and ("refused" in low_e or "10061" in low_e or "failed to establish" in low_e):
                _NON_VISION_ENGINES.add((u.rstrip("/").lower(), m.lower()))
                print(f"  ℹ️ [Vision] Lokalny serwer ({m}) niedostępny — sprawdzam zapas Vision.", flush=True)
            else:
                print(f"  [!] [Vision] Błąd ({m}): {str(e)[:120]}", flush=True)
            continue
    return None, ""
