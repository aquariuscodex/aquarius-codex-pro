"""Raster & vector PDF media extraction plus Vision captioning helpers."""

from __future__ import annotations

import base64
import hashlib
import io
import logging
import os
import re
from bs4 import Tag
from pypdf import PdfReader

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


def extract_pdf_images(pdf_path: str, target_dir: str, min_size: int = 45) -> tuple[int, dict[int, list[str]]]:
    from PIL import Image

    os.makedirs(target_dir, exist_ok=True)
    reader = PdfReader(pdf_path)
    pdf_doc = pdfium.PdfDocument(pdf_path)
    saved_count = 0
    page_images_map: dict[int, list[str]] = {}
    img_hash_occurrences: dict[str, list[tuple[int, str, int, int]]] = {}

    meta = reader.metadata or {}
    is_acx_pdf = (
        bool(meta.get("/ACX_ID"))
        or "aquarius codex" in str(meta.get("/Creator") or "").lower()
        or "aquarius codex" in str(meta.get("/Producer") or "").lower()
    )

    for page_idx, page in enumerate(reader.pages):
        page_num = page_idx + 1
        img_counter = 0

        try:
            images = list(page.images)
        except Exception:
            images = []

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

                if pil_img.mode in ("RGBA", "LA") or (pil_img.mode == "P" and "transparency" in pil_img.info):
                    rgba = pil_img.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[3])
                    rgb_img = bg
                else:
                    rgb_img = pil_img.convert("RGB")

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
                for k, (l, bo, r, t) in enumerate(sorted(boxes, key=lambda bb: (-bb[3], bb[0])), start=1):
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
                    pad = 8
                    side = 36
                    box = (
                        max(0, int((l - side) * scale)),
                        max(0, int((ph - t - pad) * scale)),
                        min(bmp.width, int((r + side) * scale)),
                        min(bmp.height, int((ph - bo + pad) * scale)),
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
                    if crop.width < 40 or crop.height < 40:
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
