"""Visual image deduplication, HTML image relocation and AI caption generation."""
from __future__ import annotations

import base64
import html as html_lib
import logging
import math
import os
import re
import shutil
from bs4 import BeautifulSoup

from acx_core import runtime
from acx_core.extractors.docling_reader import _assign_images_to_slots_by_page
from acx_core.extractors.media_extractor import (
    _call_vision_caption_one,
    _encode_image_for_vision,
    _extract_surrounding_context,
    _figure_has_original_caption,
)
from acx_core.shared.html_utils import _normalize_text
from acx_core.state import _PROGRESS_LOCK, save_progress

logger = logging.getLogger(__name__)

def _compute_image_sig(img_path: str) -> tuple[int, int, tuple[float, ...], float] | None:
    """Oblicza podpis wizualny: full dHash + center dHash + siatka jasności 16x16 (do korelacji z przesunięciem ±1 px) + proporcje."""
    if not img_path or not os.path.isfile(img_path):
        return None
    try:
        from PIL import Image, ImageOps

        def _dh(pil_g):
            px = pil_g.resize((9, 8), Image.Resampling.BILINEAR).tobytes()
            bits = 0
            for row in range(8):
                off = row * 9
                for col in range(8):
                    bits = (bits << 1) | (1 if px[off + col] > px[off + col + 1] else 0)
            return bits

        with Image.open(img_path) as im:
            w, h = im.size
            aspect = w / max(1.0, float(h))
            gray = im.convert("L")
            full_h = _dh(gray)
            mx, my = int(w * 0.10), int(h * 0.10)
            cropped = gray.crop((mx, my, max(mx + 4, w - mx), max(my + 4, h - my)))
            center_h = _dh(cropped)
            grid16 = tuple(float(v) for v in cropped.resize((16, 16), Image.Resampling.BILINEAR).tobytes())
            fine = ImageOps.autocontrast(cropped).resize((32, 32), Image.Resampling.BOX).tobytes()
            return (full_h, center_h, grid16, aspect, fine)
    except Exception:
        return None


def _shift_tolerant_corr16(g1: tuple[float, ...], g2: tuple[float, ...]) -> float:
    """Korelacja Pearsona na oknie 14x14 z tolerancją przesunięcia ±1 px (wyłapuje lekko przycięte kopie tej samej fotki)."""
    if len(g1) != 256 or len(g2) != 256:
        return 0.0
    a_vals = [g1[r * 16 + c] for r in range(1, 15) for c in range(1, 15)]
    am = sum(a_vals) / len(a_vals)
    a0 = [v - am for v in a_vals]
    an = math.sqrt(sum(v * v for v in a0))
    if an < 1e-6:
        return 0.0

    best_corr = -1.0
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            b_vals = [g2[(r + dy) * 16 + (c + dx)] for r in range(1, 15) for c in range(1, 15)]
            bm = sum(b_vals) / len(b_vals)
            b0 = [v - bm for v in b_vals]
            bn = math.sqrt(sum(v * v for v in b0))
            if bn < 1e-6:
                continue
            corr = sum(x * y for x, y in zip(a0, b0)) / (an * bn)
            if corr > best_corr:
                best_corr = corr
    return best_corr


def _same_picture(f1: bytes, f2: bytes) -> bool:
    """Second look at a suspected copy: 32x32 detail with a shift of up to 3 px. Two different drawn portraits agree in
    the coarse signature (dark hair, white sheet) but not here; a cropped or recompressed copy still does."""
    if not f1 or not f2:
        return True
    a = [f1[r * 32 + c] for r in range(3, 29) for c in range(3, 29)]
    am = sum(a) / len(a)
    a0 = [v - am for v in a]
    an = math.sqrt(sum(v * v for v in a0))
    for dy in range(-3, 4):
        for dx in range(-3, 4):
            b = [f2[(r + dy) * 32 + c + dx] for r in range(3, 29) for c in range(3, 29)]
            bm = sum(b) / len(b)
            bn = math.sqrt(sum((v - bm) ** 2 for v in b))
            if an < 1e-6 or bn < 1e-6:
                return True
            if sum(x * (y - bm) for x, y in zip(a0, b)) / (an * bn) >= _SAME_PICTURE_CORR:
                return True
    return False


_SAME_PICTURE_CORR = 0.55  # different pictures gave up to 0.40, cropped and recompressed copies at least 0.68


def _is_duplicate_visual_sig(
    sig: tuple[int, int, tuple[float, ...], float] | None,
    seen_sigs: list[tuple[int, int, tuple[float, ...], float]],
    max_dist: int = 12,
) -> bool:
    """Wykrywa identyczne oraz lekko przycięte/przesunięte kopie tego samego zdjęcia (bez usuwania różnych klatek ruchu)."""
    if sig is None:
        return False
    fh, ch, g16, asp = sig[:4]
    for prev in seen_sigs:
        pfh, pch, pg16, pasp = prev[:4]
        asp_ratio = min(asp, pasp) / max(asp, pasp, 0.01)
        alike = (fh ^ pfh).bit_count() <= max_dist or ((ch ^ pch).bit_count() <= 10 and asp_ratio >= 0.72)
        if not alike and asp_ratio >= 0.72:
            corr = _shift_tolerant_corr16(g16, pg16)
            alike = corr >= 0.935 or (corr >= 0.905 and (ch ^ pch).bit_count() <= 18)
        if alike and _same_picture(sig[4] if len(sig) > 4 else b"", prev[4] if len(prev) > 4 else b""):
            return True
    return False


_OCR_BANNER_LINE_RE = re.compile(r"^[A-Z0-9]{1,8}(?:\s+[A-Z0-9]{1,8}){0,2}$")
_OCR_BANNER_KNOWN_FRAGMENTS = (
    "WING CHUN", "VING CHUN", "ING CHUN", "WING CN", "WING CEN", "WING CIN",
    "KUNG FU", "KUNG CLI", "NG FU", "GFU", "NGHU", "NGCHU", "AWFU", "WII", "HU",
)
_OCR_BANNER_KEEP_WORDS = {
    "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X",
    "KU", "CHI", "YIN", "YANG", "BLOKOWANIE", "PŁYNIĘCIE", "CZYTANIE", "KONTROLOWANIE", "PODSUMOWANIE",
}


def _clean_photo_ocr_noise(soup: BeautifulSoup) -> None:
    """Usuwa jedno- i wieloliniowe śmieci OCR wyczytane z banerów na ścianach w tle zdjęć (np. 'WING CHUN / KUNG FU', 'WII / CHUN / AWFU / WING CEN')."""
    for tag in list(soup.find_all("p")):
        if tag.parent is None or tag.find(["img", "svg", "math"]) or str(tag.get("id") or "").startswith("toc-anchor-"):
            continue
        raw_txt = tag.get_text("\n", strip=True)
        if not raw_txt or len(raw_txt) > 55:
            continue
        flat = re.sub(r"\s+", " ", raw_txt).strip()
        flat_up = flat.upper()
        if flat_up in _OCR_BANNER_KEEP_WORDS:
            continue

        lines = [ln.strip() for ln in raw_txt.splitlines() if ln.strip()]
        all_upper_short = bool(lines) and len(lines) <= 5 and all(_OCR_BANNER_LINE_RE.fullmatch(ln) for ln in lines)
        if not all_upper_short:
            continue

        has_known_junk = any(frag in flat_up for frag in _OCR_BANNER_KNOWN_FRAGMENTS) or flat_up in ("CHUN ANGEL", "CHUN", "ANGEL")
        if has_known_junk:
            tag.decompose()
            continue

        prev_el = tag.find_previous_sibling()
        next_el = tag.find_next_sibling()
        near_img = any(
            el is not None and (el.name in ("figure", "img") or (hasattr(el, "find") and el.find("img")))
            for el in (prev_el, next_el)
        )
        if near_img and len(flat) <= 28:
            tag.decompose()


def compute_figure_y_ratio(bbox: list[float] | None, page_height: float = 792.0) -> float | None:
    """Znormalizowana pozycja pionowa y (0.0=góra strony .. 1.0=dół strony) z ramki Doclinga/PDF."""
    if not bbox or len(bbox) < 4 or page_height <= 0:
        return None
    try:
        _, y1, _, y2 = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
        cy = (y1 + y2) * 0.5
        # Układ PDF (BOTTOMLEFT): y1 > y2 lub wartości w pkt od dołu strony → odwracamy do top-down 0..1
        if y1 > y2:
            ratio = 1.0 - (cy / page_height)
        else:
            ratio = cy / page_height
        return max(0.05, min(0.95, ratio))
    except Exception:
        return None


def relocate_html_images(
    html_str,
    html_file_path,
    images_dir,
    rel_folder_name,
    chunk_idx,
    chunk_fallback_imgs,
    pages_range_str,
    page_range: tuple[int, int] = (0, 0),
    global_seen_sigs: list | None = None,
    docling_pics: list[dict] | None = None,
    skipped_pages: set[int] | None = None,
) -> str:
    soup = BeautifulSoup(html_str, "html.parser")
    html_dir = os.path.dirname(html_file_path)
    fallback_queue = list(chunk_fallback_imgs)
    used_files = set()
    seen_sigs = global_seen_sigs if global_seen_sigs is not None else []

    # v1.8.1: Docling często widzi inną liczbę obrazków niż jest w PDF (jeden rysunek = 2 obszary, tabela/wzór jako
    # obrazek). Wypełnianie slotów po kolei przesuwało WSZYSTKIE kolejne grafiki o jedną sekcję wcześniej.
    # Mając mapę obrazków (strona + ramka każdego slotu) przypisujemy grafiki tylko do slotów ich własnej strony.
    _slots = soup.find_all("div", class_="docling-image-slot")
    _p_start = page_range[0] if page_range else 0
    _p_end_cfg = page_range[1] if (page_range and page_range[1] >= _p_start) else _p_start
    _skip_set = set(skipped_pages or ())
    _active_pages = (
        [p for p in range(_p_start, _p_end_cfg + 1) if p not in _skip_set]
        if _p_start > 0 else []
    )

    def _resolve_docling_page(rel_pg: int) -> int:
        if rel_pg <= 0:
            return 0
        if _active_pages and 1 <= rel_pg <= len(_active_pages):
            return _active_pages[rel_pg - 1]
        return _p_start + rel_pg - 1

    if docling_pics and _slots and _p_start > 0:
        n_s, n_d = len(_slots), len(docling_pics)
        if n_s == n_d:
            _map = list(range(n_s))
            _mode = "exact"
        elif n_d > 0 and abs(n_s - n_d) <= max(2, n_d // 5):
            # tłumaczenie zgubiło/dodało slot — indeks proporcjonalny ogranicza błąd do najbliższej okolicy
            _map = [min(n_d - 1, round(i * (n_d - 1) / max(1, n_s - 1))) for i in range(n_s)]
            _mode = "approx"
        else:
            _map = None
            _mode = ""
        if _map is not None:
            s_pages: list[int] = []
            s_asp: list[float | None] = []
            for i in range(n_s):
                d = docling_pics[_map[i]]
                pg = int(d.get("page") or 0)
                s_pages.append(_resolve_docling_page(pg))
                bb = d.get("bbox")
                try:
                    w_b, h_b = abs(float(bb[2]) - float(bb[0])), abs(float(bb[1]) - float(bb[3]))
                    s_asp.append(w_b / h_b if w_b > 0 and h_b > 0 else None)
                except Exception:
                    s_asp.append(None)
            assigned, leftovers = _assign_images_to_slots_by_page(s_pages, s_asp, fallback_queue, images_dir)
            n_ok = 0
            for slot, f in zip(_slots, assigned):
                if f:
                    used_files.add(f)
                    slot.replace_with(soup.new_tag("img", src=f"{rel_folder_name}/{f}"))
                    n_ok += 1
                else:
                    slot.decompose()
            fallback_queue = leftovers
            print(f"  🖼️ Paczka {chunk_idx}: grafiki wg stron ({'dokładnie' if _mode == 'exact' else 'w przybliżeniu'}) — "
                  f"{n_ok} w slotach Doclinga, {n_s - n_ok} pustych slotów usunięto, {len(leftovers)} rozmieszczę wg strony.")
            _slots = []

    for slot in _slots:
        if fallback_queue:
            matched_file = fallback_queue.pop(0)
            used_files.add(matched_file)
            new_img = soup.new_tag("img", src=f"{rel_folder_name}/{matched_file}")
            slot.replace_with(new_img)
        else:
            slot.decompose()

    for img_idx, img in enumerate(list(soup.find_all("img")), start=1):
        src = img.get("src", "")
        if not src:
            continue

        new_name = ""
        if src.startswith(f"{rel_folder_name}/"):
            new_name = src.split("/", 1)[1]
            if new_name in fallback_queue:
                fallback_queue.remove(new_name)
        elif src.startswith("data:image/"):
            if fallback_queue:
                new_name = fallback_queue.pop(0)
            else:
                try:
                    header, b64_data = src.split(",", 1)
                    ext = header.split("/")[1].split(";")[0]
                    image_bytes = base64.b64decode(b64_data)
                    new_name = f"img_paczka_{chunk_idx:02d}_nr_{img_idx:02d}.{ext}"
                    with open(os.path.join(images_dir, new_name), "wb") as f:
                        f.write(image_bytes)
                except Exception as err:
                    logger.warning("Nie udało się zapisać obrazu osadzonego w HTML: %s", err)
        elif not src.startswith(("http://", "https://")):
            if fallback_queue:
                new_name = fallback_queue.pop(0)
            else:
                abs_src = os.path.normpath(os.path.join(html_dir, src))
                if os.path.exists(abs_src):
                    ext = os.path.splitext(abs_src)[1] or ".png"
                    new_name = f"img_paczka_{chunk_idx:02d}_nr_{img_idx:02d}{ext}"
                    shutil.copy2(abs_src, os.path.join(images_dir, new_name))

        if new_name:
            img_full = os.path.join(images_dir, new_name)
            img_sig = _compute_image_sig(img_full) if runtime.FIX_DEDUPE else None
            if runtime.FIX_DEDUPE and _is_duplicate_visual_sig(img_sig, seen_sigs):
                parent_fig = img.find_parent("figure")
                if parent_fig and len(parent_fig.find_all("img")) <= 1:
                    parent_fig.decompose()
                else:
                    img.decompose()
                continue
            if img_sig is not None:
                seen_sigs.append(img_sig)

            used_files.add(new_name)
            img["src"] = f"{rel_folder_name}/{new_name}"
            img["class"] = "scaled-img"
            for attr in ["width", "height", "style"]:
                if attr in img.attrs:
                    del img.attrs[attr]

            parent_figure = img.find_parent("figure")
            if not parent_figure:
                parent_figure = soup.new_tag("figure")
                img.wrap(parent_figure)

            parent_figure["class"] = "image-zone"
            for old_cap in parent_figure.find_all("figcaption"):
                old_cap.decompose()

            if runtime.SHOW_IMAGE_DEBUG_CAPTIONS:
                m_page = re.search(r"strona_(\d+)", new_name)
                p_info = f"p. {int(m_page.group(1))}" if m_page else f"pp. {pages_range_str}"
                caption = soup.new_tag("figcaption")
                caption.string = f"🖼️ [{new_name} | {p_info}]"
                parent_figure.append(caption)

    # Rozmieszczenie pozostałych zdjęć proporcjonalnie wg numeru strony (zamiast zrzutu na sam koniec paczki)
    p_start, p_end = page_range
    body_paras = [p for p in soup.find_all("p") if p.parent is not None and not p.find_parent("figure") and len(p.get_text(strip=True)) > 0]
    last_inserted_after: dict[int, object] = {}
    used_dp_indices: set[int] = set()
    for leftover_file in fallback_queue:
        if leftover_file in used_files:
            continue
        left_full = os.path.join(images_dir, leftover_file)
        # v1.7.9zp: rysunki wektorowe (wykresy liniowe są do siebie podobne — Rys. 2 i 3, 6 i 6a) bez deduplikacji
        left_sig = _compute_image_sig(left_full) if (runtime.FIX_DEDUPE and "_rys_" not in leftover_file) else None
        if runtime.FIX_DEDUPE and _is_duplicate_visual_sig(left_sig, seen_sigs):
            continue
        if left_sig is not None:
            seen_sigs.append(left_sig)

        zone = soup.new_tag("figure", attrs={"class": "image-zone"})
        new_img = soup.new_tag("img", src=f"{rel_folder_name}/{leftover_file}", attrs={"class": "scaled-img"})
        zone.append(new_img)

        m_page = re.search(r"strona_(\d+)", leftover_file)
        if runtime.SHOW_IMAGE_DEBUG_CAPTIONS:
            p_info = f"p. {int(m_page.group(1))}" if m_page else f"chunk {chunk_idx:02d}"
            cap = soup.new_tag("figcaption")
            cap.string = f"🖼️ [{leftover_file} | {p_info}]"
            zone.append(cap)

        inserted = False
        # v1.7.9zp: rysunek z numerem („…_fig6a.png”) → przed podpisem „Rys. 6a.” (podpis trafia do <figcaption>),
        # a gdy podpisu nie ma — za pierwszym akapitem, który się do niego odwołuje
        m_fig = re.search(r"_fig(\d{1,3}[a-z]?)\.", leftover_file)
        if m_fig:
            _fn = re.escape(m_fig.group(1))
            _cap_rx = re.compile(rf"^(?:Rys|Ryc|Rysunek|Fig|Figure|FIG|RYS)\.?\s*{_fn}(?![\da-z])", flags=re.IGNORECASE)
            _ref_rx = re.compile(rf"\b(?:Rys|Ryc|Rysunek|Fig|Figure)\.?\s*{_fn}(?![\da-z])", flags=re.IGNORECASE)
            _all_ps = [p for p in soup.find_all("p") if p.parent is not None and not p.find_parent("figure")]
            cap_p = next((p for p in _all_ps if len(p.get_text(" ", strip=True)) <= 220 and _cap_rx.match(p.get_text(" ", strip=True))), None)
            if cap_p is not None:
                # etykiety osi/rysunku wyciągnięte jako tekst („-3 -2 -1 0 1”, „50”, „x”) tuż nad podpisem — usuwamy
                # WAŻNE: nigdy nie usuwamy prawdziwych wzorów/równań LaTeX (np. $$y = \frac{1}{10}x^2 + C.$$)
                prev = cap_p.find_previous_sibling()
                n_junk = 0
                while prev is not None and getattr(prev, "name", None) == "p" and n_junk < 20:
                    if prev.find(["svg", "math", "img"]):
                        break
                    pt = prev.get_text(" ", strip=True)
                    if (
                        "$$" in pt
                        or "\\[" in pt
                        or "\\(" in pt
                        or "\\frac" in pt
                        or "\\int" in pt
                        or "\\sqrt" in pt
                        or ("$" in pt and "=" in pt)
                        or ("=" in pt and len(pt) >= 8)
                    ):
                        break
                    if pt and len(pt) <= 40 and re.fullmatch(r"[\s\d\-−–.,:;()^_/=+a-zA-Zα-ωΔθ]*", pt) and len(re.findall(r"[^\W\d_]{3,}", pt)) <= 1:
                        nxt = prev.find_previous_sibling()
                        prev.decompose()
                        prev = nxt
                        n_junk += 1
                        continue
                    break
                cap_p.insert_before(zone)
                fc = soup.new_tag("figcaption", attrs={"class": "acx-fig-caption"})
                for ch in list(cap_p.contents):
                    fc.append(ch.extract())
                cap_p.decompose()
                zone.append(fc)
                inserted = True
            else:
                ref_p = next((p for p in _all_ps if _ref_rx.search(p.get_text(" ", strip=True))), None)
                if ref_p is not None:
                    ref_p.insert_after(zone)
                    inserted = True
        if not inserted and m_page and p_start > 0 and p_end >= p_start and len(body_paras) >= 3:
            img_pg = int(m_page.group(1))
            if p_start <= img_pg <= p_end:
                # v2.0: jeśli Docling zapisał współrzędną y grafiki na stronie, kotwiczymy dokładnie po jej pozycji y (0..1)
                y_norm = 0.85
                if docling_pics:
                    for dp_i, dp in enumerate(docling_pics):
                        if dp_i in used_dp_indices:
                            continue
                        dp_pg = int(dp.get("page") or 0)
                        if _resolve_docling_page(dp_pg) == img_pg or dp_pg == img_pg:
                            yr = compute_figure_y_ratio(dp.get("bbox"))
                            if yr is not None:
                                y_norm = yr
                                used_dp_indices.add(dp_i)
                                break
                if _active_pages and img_pg in _active_pages:
                    eff_pos = _active_pages.index(img_pg)
                    eff_span = max(1.0, float(len(_active_pages)))
                    ratio = (eff_pos + y_norm) / eff_span
                else:
                    ratio = (img_pg - p_start + y_norm) / max(1.0, float(p_end - p_start + 1))
                t_idx = max(0, min(len(body_paras) - 1, int(round(ratio * (len(body_paras) - 1)))))
                # Jeśli w pobliżu jest krótki akapit podpisu (np. 'Si-Fu Baker...', 'Mistrz Yang...'), przypnij zdjęcie tuż przed nim
                for cand_i in range(max(0, t_idx - 2), min(len(body_paras), t_idx + 3)):
                    ct = body_paras[cand_i].get_text(" ", strip=True)
                    if 12 <= len(ct) <= 115 and not ct.endswith("?") and re.match(
                        r"^(?:Si-?Fu|Sifu|Mistrz|Master|Grandmaster|Rys\.|Fig\.|Diagram|Schemat|Meridian|Punkty|\d+\)\s+)",
                        ct,
                        flags=re.IGNORECASE,
                    ):
                        body_paras[cand_i].insert_before(zone)
                        inserted = True
                        break
                if not inserted:
                    anchor = last_inserted_after.get(t_idx, body_paras[t_idx])
                    anchor.insert_after(zone)
                    last_inserted_after[t_idx] = zone
                    inserted = True
        if not inserted:
            soup.append(zone)

    _clean_photo_ocr_noise(soup)
    return str(soup)


# Vision engine selection, caption helpers and _encode_image_for_vision imported from acx_core.extractors.media_extractor above.


def generate_ai_image_captions_for_sections(
    chunk_sections: list[str],
    images_dir: str,
    rel_folder_name: str,
    book_title: str,
    target_lang_name: str,
    vision_chain: list[dict],
    progress: dict,
    progress_file: str,
    allow_ai: bool = True,
) -> tuple[list[str], int, int]:
    """
    Dodaje krótkie podpisy AI (<figcaption>) WYŁĄCZNIE pod ilustracjami bez oryginalnego podpisu
    i bez napisów na samym obrazku. Oryginalne podpisy zostają nietknięte 1:1.
    Wyniki są zapisywane w progress.json ('image_captions_cache').
    """
    if not runtime.AI_IMAGE_CAPTIONING or runtime.SHOW_IMAGE_DEBUG_CAPTIONS:
        return chunk_sections, 0, 0

    cap_cache: dict[str, str] = dict(progress.get("image_captions_cache") or {})
    if not allow_ai and not cap_cache:
        return chunk_sections, 0, 0
    if allow_ai and not vision_chain and not cap_cache:
        print("ℹ️ [AI Image Captioning] Brak aktywnego modelu Vision — pomijam generowanie podpisów.")
        return chunk_sections, 0, 0

    updated_sections: list[str] = []
    added_cnt = 0
    kept_orig_cnt = 0
    cache_dirty = False
    ai_calls = 0

    if allow_ai and vision_chain:
        v_desc = " → ".join(f"{e['name']}:{e['model_id']}" for e in vision_chain[:3])
        print(f"🖼️ AI Image Captioning (Vision): aktywny [{v_desc}] (tylko zdjęcia bez oryginalnego podpisu)...")

    for sec in chunk_sections:
        if 'id="glossary-appendix"' in sec or 'class="colophon-box' in sec or "<figure" not in sec:
            updated_sections.append(sec)
            continue

        soup = BeautifulSoup(sec, "html.parser")
        changed = False
        for fig in soup.find_all("figure", class_="image-zone"):
            img = fig.find("img")
            if not img:
                continue
            src = img.get("src", "")
            if not src.startswith(f"{rel_folder_name}/"):
                continue
            img_name = src.split("/", 1)[1]

            # 1. Ochrona oryginału 1:1: jeśli w sąsiedztwie jest już oryginalny podpis autora -> nie dopisujemy nic!
            if _figure_has_original_caption(fig):
                kept_orig_cnt += 1
                continue

            caption_txt = None
            if img_name in cap_cache:
                caption_txt = cap_cache[img_name]
            elif allow_ai and vision_chain:
                img_full = os.path.join(images_dir, img_name)
                enc = _encode_image_for_vision(img_full)
                if enc is None or not enc[0]:
                    cap_cache[img_name] = ""
                    cache_dirty = True
                    continue
                ctx = _extract_surrounding_context(fig)
                res_cap, used_m = _call_vision_caption_one(enc[0], book_title, ctx, target_lang_name, vision_chain)
                if res_cap is None:
                    # Wszystkie silniki Vision odpadły — przerwij dalsze odpytywanie dla pozostałych grafik
                    vision_chain = []
                    continue
                ai_calls += 1
                cap_cache[img_name] = res_cap
                cache_dirty = True
                caption_txt = res_cap
                if res_cap:
                    print(f"  🖼️ [{used_m}] {img_name} → „{res_cap}”", flush=True)

            if caption_txt:
                cap_tag = soup.new_tag("figcaption", attrs={"class": "ai-caption"})
                cap_tag.string = caption_txt
                fig.append(cap_tag)
                added_cnt += 1
                changed = True

        updated_sections.append(str(soup) if changed else sec)

    if cache_dirty:
        with _PROGRESS_LOCK:
            progress["image_captions_cache"] = cap_cache
        save_progress(progress_file, progress)

    if added_cnt or kept_orig_cnt:
        print(f"🖼️ Podpisy ilustracji: dodano AI={added_cnt} (nowych wywołań Vision: {ai_calls}) | zachowano oryginalnych 1:1={kept_orig_cnt}.")
    return updated_sections, added_cnt, kept_orig_cnt


