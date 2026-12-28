"""Fast model-free scan of all PDF/EPUB pages for full book audit (Podetap 2A)."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import posixpath
import re
import time
import zipfile
from typing import Any, Callable
from xml.etree import ElementTree as ET

from bs4 import BeautifulSoup

try:
    import pypdfium2 as pdfium
    import pypdfium2.raw as pdfium_raw
except ImportError:
    pdfium = None  # type: ignore[assignment]
    pdfium_raw = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

PAGE_AUDIT_SCHEMA_VERSION = 1

_FORMULA_UNICODES_RE = re.compile(
    r"[∑∫∮∂√∛∞≈≠≤≥±∓×÷∆∇∈∉⊂⊃⊆⊇∪∩∀∃⇒⇔→↔⟶⇌∝∼≡¹²³⁴⁵⁶⁷⁸⁹⁰₀₁₂₃₄₅₆₇₈₉]"
    r"|\\(?:frac|sqrt|sum|int|begin\{(?:equation|align|array|matrix)\})"
    r"|\b[a-zA-Z]\s*=\s*[-+]?(?:\d|[a-zA-Z]\^|\()"
)


def load_page_audit_json(audit_file: str) -> dict[str, Any]:
    """Load audyt_stron.json safely or return empty structure."""
    if audit_file and os.path.isfile(audit_file):
        try:
            with open(audit_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                data.setdefault("version", PAGE_AUDIT_SCHEMA_VERSION)
                data.setdefault("pages", {})
                data.setdefault("vision", {})
                data.setdefault("contradictions", {})
                data.setdefault("reread_attempted", [])
                data.setdefault("reread_fixed_count", 0)
                data.setdefault("zakresy", [])
                return data
        except Exception as exc:
            logger.warning("Nie udało się wczytać audyt_stron.json (%s): %s", audit_file, exc)
    return {
        "version": PAGE_AUDIT_SCHEMA_VERSION,
        "pages": {},
        "vision": {},
        "contradictions": {},
        "reread_attempted": [],
        "reread_fixed_count": 0,
        "zakresy": [],
    }


def save_page_audit_json(audit_file: str, data: dict[str, Any]) -> None:
    """Atomically write audyt_stron.json with Windows file-lock retries."""
    if not audit_file:
        return
    parent = os.path.dirname(os.path.abspath(audit_file))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp_path = audit_file + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    for attempt in range(6):
        try:
            os.replace(tmp_path, audit_file)
            return
        except PermissionError:
            time.sleep(0.25 * (attempt + 1))
    with open(audit_file, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
    try:
        os.remove(tmp_path)
    except OSError:
        pass


def _compute_pil_ahash(pil_gray) -> str:
    """Compute 64-bit average perceptual hash (16 hex chars) from an 8x8 grayscale thumbnail."""
    small = pil_gray.resize((8, 8))
    pixels = list(small.tobytes())
    if not pixels:
        return "0000000000000000"
    mean_val = sum(pixels) / len(pixels)
    bits = 0
    for px in pixels:
        bits = (bits << 1) | (1 if px >= mean_val else 0)
    return f"{bits:016x}"


def layout_hash_distance(hash_a: str, hash_b: str) -> int:
    """Hamming distance (0..64) between two 16-hex-char layout hashes."""
    if not hash_a or not hash_b:
        return 64
    try:
        return bin(int(hash_a, 16) ^ int(hash_b, 16)).count("1")
    except ValueError:
        return 64


def _count_formula_markers(text: str) -> int:
    if not text:
        return 0
    return len(_FORMULA_UNICODES_RE.findall(text))


def _scan_single_pdf_page(page, page_num: int) -> dict[str, Any]:
    pw, ph = page.get_size()
    page_area = max(1.0, float(pw) * float(ph))

    raw_txt = ""
    try:
        tp = page.get_textpage()
        raw_txt = tp.get_text_range() or ""
    except Exception:
        raw_txt = ""

    clean_txt = re.sub(r"\s+", " ", raw_txt).strip()
    char_count = len(clean_txt)
    text_density = round(char_count / (page_area / 10000.0), 3)
    formula_chars = _count_formula_markers(raw_txt)

    image_count = 0
    vector_count = 0
    total_img_area = 0.0
    max_single_img_share = 0.0

    img_type = getattr(pdfium_raw, "FPDF_PAGEOBJ_IMAGE", 3) if pdfium_raw is not None else 3
    path_type = getattr(pdfium_raw, "FPDF_PAGEOBJ_PATH", 1) if pdfium_raw is not None else 1
    form_type = getattr(pdfium_raw, "FPDF_PAGEOBJ_FORM", 5) if pdfium_raw is not None else 5

    try:
        for obj in page.get_objects(max_depth=2):
            otype = getattr(obj, "type", 0)
            if otype not in (img_type, path_type, form_type):
                continue
            try:
                bounds = obj.get_bounds() if hasattr(obj, "get_bounds") else obj.get_pos()
                left, bottom, right, top = (float(v) for v in bounds)
            except Exception:
                continue
            cl_l = max(0.0, min(float(pw), left))
            cl_r = max(0.0, min(float(pw), right))
            cl_b = max(0.0, min(float(ph), bottom))
            cl_t = max(0.0, min(float(ph), top))
            w = max(0.0, cl_r - cl_l)
            h = max(0.0, cl_t - cl_b)
            if otype == img_type:
                if w < 10.0 or h < 10.0:
                    continue
                image_count += 1
                area = w * h
                total_img_area += area
                share = area / page_area
                if share > max_single_img_share:
                    max_single_img_share = share
            elif otype in (path_type, form_type):
                if w >= 6.0 or h >= 6.0:
                    vector_count += 1
    except Exception:
        logger.debug("Nie udało się odczytać obiektów strony PDF nr %d", page_num, exc_info=True)

    image_area_share = round(min(1.0, total_img_area / page_area), 4)
    is_scan = bool(char_count < 40 and (max_single_img_share >= 0.65 or (image_count >= 1 and image_area_share >= 0.70)))

    layout_hash = "0000000000000000"
    try:
        pil_thumb = page.render(scale=0.14).to_pil().convert("L")
        layout_hash = _compute_pil_ahash(pil_thumb)
    except Exception:
        logger.debug("Nie udało się obliczyć odcisku miniatury strony PDF nr %d", page_num, exc_info=True)

    return {
        "page": page_num,
        "char_count": char_count,
        "image_count": image_count,
        "image_area_share": image_area_share,
        "vector_count": vector_count,
        "is_scan": is_scan,
        "text_density": text_density,
        "layout_hash": layout_hash,
        "formula_char_count": formula_chars,
        "has_formula_chars": formula_chars >= 2,
        "table_count": 0,
    }


def _discover_epub_spine_items(zf: zipfile.ZipFile) -> list[str]:
    names = zf.namelist()
    lower_map = {n.lower(): n for n in names}
    opf_path = ""
    if "meta-inf/container.xml" in lower_map:
        try:
            root = ET.fromstring(zf.read(lower_map["meta-inf/container.xml"]))
            for elem in root.iter():
                if elem.tag.lower().endswith("rootfile") and elem.attrib.get("full-path"):
                    cand = elem.attrib["full-path"]
                    opf_path = lower_map.get(cand.lower(), cand)
                    break
        except Exception:
            opf_path = ""
    if not opf_path:
        opf_path = next((n for n in names if n.lower().endswith(".opf")), "")

    if opf_path and opf_path in names:
        try:
            opf_dir = posixpath.dirname(opf_path)
            root = ET.fromstring(zf.read(opf_path))
            manifest: dict[str, str] = {}
            spine_ids: list[str] = []
            for elem in root.iter():
                tag_low = elem.tag.lower()
                if tag_low.endswith("item") and elem.attrib.get("id") and elem.attrib.get("href"):
                    href = elem.attrib["href"].split("#")[0]
                    media = (elem.attrib.get("media-type") or "").lower()
                    if "html" in media or href.lower().endswith((".xhtml", ".html", ".htm")):
                        resolved = posixpath.normpath(posixpath.join(opf_dir, href)) if opf_dir else href
                        actual = lower_map.get(resolved.lower())
                        if actual:
                            manifest[elem.attrib["id"]] = actual
                elif tag_low.endswith("itemref") and elem.attrib.get("idref"):
                    spine_ids.append(elem.attrib["idref"])
            ordered = [manifest[i] for i in spine_ids if i in manifest]
            if ordered:
                return ordered
        except Exception:
            logger.debug("Nie udało się odczytać spine EPUB, używam listy plików HTML", exc_info=True)

    return sorted(
        n for n in names if n.lower().endswith((".xhtml", ".html", ".htm")) and "nav" not in posixpath.basename(n).lower()
    )


def _scan_epub_chapters(
    epub_path: str,
    progress_cb: Callable[[int, int], None] | None,
    audit_file: str,
    save_every: int,
) -> list[dict[str, Any]]:
    audit_data = load_page_audit_json(audit_file) if audit_file else {"pages": {}}
    pages_map: dict[str, dict[str, Any]] = audit_data.setdefault("pages", {})

    with zipfile.ZipFile(epub_path, "r") as zf:
        chapters = _discover_epub_spine_items(zf)
        total = len(chapters)
        audit_data["source_file"] = os.path.basename(epub_path)
        audit_data["format"] = "epub"
        audit_data["total_pages"] = total

        newly_scanned = 0
        results: list[dict[str, Any]] = []
        for idx, item_name in enumerate(chapters, start=1):
            key = str(idx)
            if isinstance(pages_map.get(key), dict) and pages_map[key].get("page") == idx:
                results.append(pages_map[key])
                if progress_cb:
                    progress_cb(idx, total)
                continue

            raw_bytes = zf.read(item_name)
            html_str = raw_bytes.decode("utf-8", errors="replace")
            soup = BeautifulSoup(html_str, "html.parser")
            txt = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
            char_count = len(txt)
            img_count = len(soup.find_all(["img", "image"]))
            table_count = len(soup.find_all("table"))
            svg_count = len(soup.find_all("svg"))
            math_tags = len(soup.find_all("math")) + len(re.findall(r"<m:[a-z]+", html_str, flags=re.I))
            formula_chars = _count_formula_markers(txt) + (math_tags * 3)
            is_scan = bool(char_count < 40 and img_count >= 1)

            tag_seq = "|".join(t.name for t in soup.find_all(["h1", "h2", "h3", "p", "table", "img", "figure", "ul", "ol"])[:64])
            digest = hashlib.md5(f"{img_count}:{table_count}:{bool(math_tags)}:{len(tag_seq)//8}".encode("utf-8")).hexdigest()[:16]
            img_share = round(min(1.0, 0.85 if is_scan else img_count * 0.18), 4)

            entry = {
                "page": idx,
                "chapter_file": item_name,
                "char_count": char_count,
                "image_count": img_count,
                "image_area_share": img_share,
                "vector_count": svg_count,
                "is_scan": is_scan,
                "text_density": round(char_count / 50.0, 3),
                "layout_hash": digest,
                "formula_char_count": formula_chars,
                "has_formula_chars": bool(math_tags > 0 or formula_chars >= 2),
                "table_count": table_count,
            }
            pages_map[key] = entry
            results.append(entry)
            newly_scanned += 1
            if progress_cb:
                progress_cb(idx, total)
            if audit_file and save_every > 0 and newly_scanned % save_every == 0:
                save_page_audit_json(audit_file, audit_data)

        if audit_file and (newly_scanned > 0 or not os.path.isfile(audit_file)):
            save_page_audit_json(audit_file, audit_data)
        return results


def scan_all_pages(
    book_path: str,
    progress_cb: Callable[[int, int], None] | None = None,
    audit_file: str = "",
    save_every: int = 50,
) -> list[dict[str, Any]]:
    """Fast scan of every page in a PDF (pypdfium2) or chapter in an EPUB without AI models.

    Persists resumable checkpoints to audit_file (audyt_stron.json) every `save_every` pages.
    """
    if not book_path or not os.path.isfile(book_path):
        return []
    if book_path.lower().endswith(".epub"):
        return _scan_epub_chapters(book_path, progress_cb=progress_cb, audit_file=audit_file, save_every=save_every)

    if pdfium is None:
        raise RuntimeError("Brak biblioteki pypdfium2 wymaganej do szybkiego skanu PDF.")

    audit_data = load_page_audit_json(audit_file) if audit_file else {"pages": {}}
    pages_map: dict[str, dict[str, Any]] = audit_data.setdefault("pages", {})

    doc = pdfium.PdfDocument(book_path)
    try:
        total = len(doc)
        if audit_data.get("total_pages") and int(audit_data["total_pages"]) != total:
            pages_map.clear()
        audit_data["source_file"] = os.path.basename(book_path)
        audit_data["format"] = "pdf"
        audit_data["total_pages"] = total

        results: list[dict[str, Any]] = []
        newly_scanned = 0

        for idx in range(total):
            p_num = idx + 1
            key = str(p_num)
            existing = pages_map.get(key)
            if isinstance(existing, dict) and existing.get("page") == p_num and "layout_hash" in existing:
                results.append(existing)
                if progress_cb:
                    progress_cb(p_num, total)
                continue

            page = doc[idx]
            entry = _scan_single_pdf_page(page, p_num)
            pages_map[key] = entry
            results.append(entry)
            newly_scanned += 1
            if progress_cb:
                progress_cb(p_num, total)
            if audit_file and save_every > 0 and newly_scanned % save_every == 0:
                save_page_audit_json(audit_file, audit_data)

        if audit_file and (newly_scanned > 0 or not os.path.isfile(audit_file)):
            save_page_audit_json(audit_file, audit_data)
        return results
    finally:
        try:
            doc.close()
        except Exception:
            logger.debug("Zamykanie dokumentu pypdfium2 nie powiodło się", exc_info=True)


def pages_with_images(audit_data: dict, min_share: float = 0.02) -> list[int]:
    """Pages with a real picture according to the no-AI scan of ALL pages. Full-page scans are not pictures inside text."""
    out = []
    for k, v in ((audit_data or {}).get("pages") or {}).items():
        if str(k).isdigit() and isinstance(v, dict) and not v.get("is_scan") and float(v.get("image_area_share") or 0) > min_share:
            out.append(int(k))
    return sorted(out)
