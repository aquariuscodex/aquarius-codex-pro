"""PDF export, bookmarks injection, custom cover, image compression, watermark, footer and signature."""

from __future__ import annotations

import base64
import html as html_lib
import io
import logging
import os
import re
import subprocess
import sys
from bs4 import BeautifulSoup
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, TextStringObject

from acx_core.builders.html_builder import (
    FINGERPRINT_TAG,
    FOOTER_OPACITY,
    FOOTER_TEXT,
    GENERATOR_TAG,
    WATERMARK_EVERY_N_PAGES,
    WATERMARK_OPACITY,
)

logger = logging.getLogger(__name__)


def _resolve_annot_target_page(reader: PdfReader, annot_obj) -> int | None:
    dest = annot_obj.get("/Dest")
    if dest is None and "/A" in annot_obj:
        action = annot_obj["/A"].get_object()
        if action.get("/S") == "/GoTo":
            dest = action.get("/D")
    if dest is None:
        return None

    if isinstance(dest, str):
        named = reader.named_destinations.get(dest)
        if named is not None:
            try:
                return reader.get_destination_page_number(named) + 1
            except Exception:
                return None
    elif isinstance(dest, list) and len(dest) > 0:
        try:
            target_ref = dest[0]
            for idx, pg in enumerate(reader.pages):
                if pg.indirect_reference == target_ref:
                    return idx + 1
        except Exception:
            return None
    return None


def _pdf_open_with_bookmarks_panel(writer) -> None:
    """v1.7.7: PDF otwiera się z panelem zakładek po lewej (PageMode /UseOutlines), jeśli ma zakładki."""
    try:
        from pypdf.generic import NameObject
        root = writer._root_object
        if "/Outlines" in root:
            root[NameObject("/PageMode")] = NameObject("/UseOutlines")
    except Exception:
        logger.debug("Could not set PDF PageMode to UseOutlines", exc_info=True)


def inject_pdf_bookmarks(pdf_path: str, toc_meta: list[tuple[int, str, str]], has_cover: bool) -> bool:
    if not toc_meta or not os.path.exists(pdf_path):
        return False

    try:
        reader = PdfReader(pdf_path)
        start_idx = 1 if (has_cover and len(reader.pages) > 1) else 0
        link_targets: list[int] = []

        for p_idx in range(start_idx, len(reader.pages)):
            annots = reader.pages[p_idx].get("/Annots")
            if not annots:
                continue
            for annot_ref in annots:
                annot = annot_ref.get_object()
                if annot.get("/Subtype") == "/Link":
                    target_pg = _resolve_annot_target_page(reader, annot)
                    if target_pg is not None:
                        link_targets.append(target_pg)
                        if len(link_targets) >= len(toc_meta):
                            break
            if len(link_targets) >= len(toc_meta):
                break

        if not link_targets:
            return False

        writer = PdfWriter()
        writer.append(reader)
        writer.add_metadata({
            "/Creator": "Aquarius Codex Pro",
            "/Producer": "Aquarius Codex Pro | Hybrid AI Book Translator",
        })

        parent_stack: dict[int, object] = {}
        prev_lvl = 0
        last_tgt_pg = 0
        for idx, (lvl, title, _) in enumerate(toc_meta):
            if idx >= len(link_targets):
                break
            norm_lvl = max(1, lvl)
            if prev_lvl == 0:
                norm_lvl = 1
            elif norm_lvl > prev_lvl + 1:
                norm_lvl = prev_lvl + 1
            prev_lvl = norm_lvl

            parent = parent_stack.get(norm_lvl - 1) if norm_lvl > 1 else None
            # v1.7.5: strony docelowe zakładek ściśle niemalejące (zabezpieczenie przed cofnięciem w panelu PDF)
            tgt_pg = max(0, link_targets[idx] - 1)
            if tgt_pg < last_tgt_pg:
                tgt_pg = last_tgt_pg
            last_tgt_pg = tgt_pg
            ref = writer.add_outline_item(title=title, page_number=tgt_pg, parent=parent)
            parent_stack[norm_lvl] = ref

        _pdf_open_with_bookmarks_panel(writer)
        temp_pdf = pdf_path + ".toc_tmp.pdf"
        with open(temp_pdf, "wb") as f_out:
            writer.write(f_out)
        os.replace(temp_pdf, pdf_path)
        return True
    except Exception as e:
        print(f"[!] Ostrzeżenie podczas zapisu zakładek PDF: {e}")
        return False


def _prepare_print_clean_html(html_path: str) -> str:
    """Tworzy tymczasową kopię HTML pod druk PDF: fizycznie usuwa pasek czytnika i naprawia łamanie tabeli Glosariusza."""
    with open(html_path, "r", encoding="utf-8", errors="replace") as f:
        raw = f.read()

    soup = BeautifulSoup(raw, "html.parser")
    # 1. Fizyczne usunięcie paska narzędzi czytnika (A- 11.5pt A+ H Georgia Ω) z wersji PDF
    for el in list(soup.find_all(["div", "header", "aside", "nav"])):
        if el.parent is None or el.get("id") == "toc-page":
            continue
        el_id = str(el.get("id") or "").lower()
        el_cls = " ".join(el.get("class") or []).lower()
        txt = el.get_text(" ", strip=True)
        is_toolbar = (
            any(k in el_id or k in el_cls for k in ("reader-bar", "reader-toolbar", "acx-bar", "acx-toolbar", "ui-controls", "font-toolbar"))
            or (len(txt) <= 80 and "A-" in txt and "A+" in txt)
        )
        if is_toolbar:
            el.decompose()

    # 2. Usunięcie ewentualnego uszkodzonego bloku CSS z podwójnymi klamrami {{ }}
    for st in list(soup.find_all("style")):
        if st.string and "ACX_PRINT_FIX_V173" in st.string and "{{" in st.string:
            st.string = re.sub(r"/\*\s*ACX_PRINT_FIX_V173\s*\*/.*", "", st.string, flags=re.DOTALL)

    # 3. Czysty CSS druku z pojedynczymi klamrami (ukrywa paski UI + naprawia łamanie nagłówka tabeli Glosariusza)
    print_style = soup.new_tag("style")
    print_style.string = """
@media print {
    .acx-reader-bar, #acx-reader-bar, .reader-toolbar, .ui-controls { display: none !important; }
    pre, pre code { white-space: pre-wrap !important; overflow-wrap: anywhere !important; word-break: break-word !important; }
    pre { overflow: visible !important; }
    code { overflow-wrap: anywhere !important; }
    table.glossary-table { width: 100% !important; table-layout: fixed !important; border-collapse: collapse !important; }
    table.glossary-table thead { display: table-row-group !important; }
    table.glossary-table th, table.glossary-table td { width: 50% !important; word-break: normal !important; overflow-wrap: break-word !important; }
    table.glossary-table tr { break-inside: avoid !important; page-break-inside: avoid !important; }
}
"""
    if soup.head:
        soup.head.append(print_style)
    elif soup.body:
        soup.body.insert(0, print_style)

    tmp_html = os.path.join(os.path.dirname(os.path.abspath(html_path)), ".acx_print_tmp.html")
    with open(tmp_html, "w", encoding="utf-8") as f_out:
        f_out.write(str(soup))
    return tmp_html


def export_html_to_pdf(html_path, pdf_path):
    browsers = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    browser_exe = next((b for b in browsers if os.path.exists(b)), None)
    if not browser_exe:
        print("[!] Nie znaleziono Edge/Chrome.")
        return False

    tmp_print_html = ""
    try:
        tmp_print_html = _prepare_print_clean_html(html_path)
        target_html = tmp_print_html if (tmp_print_html and os.path.exists(tmp_print_html)) else html_path
        file_url = "file:///" + os.path.abspath(target_html).replace("\\", "/")
        cmd = [
            browser_exe, "--headless=new", "--disable-gpu",
            "--no-pdf-header-footer", "--virtual-time-budget=10000",
            f"--print-to-pdf={os.path.abspath(pdf_path)}", file_url,
        ]
        creation_flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        subprocess.run(cmd, check=True, timeout=1800, creationflags=creation_flags)
        return os.path.exists(pdf_path)
    except Exception as e:
        print(f"[!] Błąd generowania PDF: {e}")
        return False
    finally:
        if tmp_print_html and os.path.exists(tmp_print_html):
            try:
                os.remove(tmp_print_html)
            except OSError:
                pass


def apply_custom_cover(custom_path: str, cover_png: str) -> bool:
    """Konwertuje i zapisuje wybraną przez użytkownika własną okładkę (PNG/JPG/WEBP) jako cover_png."""
    if not custom_path or not os.path.isfile(custom_path):
        return False
    try:
        from PIL import Image, ImageOps

        os.makedirs(os.path.dirname(cover_png), exist_ok=True)
        img = ImageOps.exif_transpose(Image.open(custom_path))
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[3])
            bg.save(cover_png, format="PNG")
        else:
            img.convert("RGB").save(cover_png, format="PNG")
        print(f"🖼️ Zastosowano własną okładkę: {os.path.basename(custom_path)}")
        return True
    except Exception as e:
        print(f"[!] Ostrzeżenie własnej okładki ({e}).")
        return False

def _prepare_watermark_logo_b64(script_dir: str) -> str:
    logo_path = os.path.join(script_dir, "logo.png")
    if not os.path.exists(logo_path):
        return ""
    try:
        import io
        from PIL import Image

        img = Image.open(logo_path).convert("RGBA")
        pixels = img.load()
        w, h = img.size
        bg_r, bg_g, bg_b, _ = pixels[0, 0]

        for y in range(h):
            for x in range(w):
                r, g, b, a = pixels[x, y]
                diff = abs(r - bg_r) + abs(g - bg_g) + abs(b - bg_b)
                if diff < 35:
                    pixels[x, y] = (0, 0, 0, 0)
                else:
                    lum = int(0.299 * r + 0.587 * g + 0.114 * b)
                    ink = max(0, min(140, 255 - lum))
                    new_a = a if diff >= 75 else int(a * (diff - 35) / 40)
                    pixels[x, y] = (ink, ink, ink, new_a)

        bbox = img.getbbox()
        if not bbox:
            return ""
        img = img.crop(bbox)
        img.thumbnail((700, 700), Image.Resampling.LANCZOS)

        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception as e:
        print(f"[!] Ostrzeżenie przygotowania znaku wodnego: {e}")
        return ""


def apply_pdf_logo_watermark(
    pdf_path: str,
    wm_b64: str,
    every_n: int = WATERMARK_EVERY_N_PAGES,
    opacity: float = WATERMARK_OPACITY,
) -> int:
    if not os.path.exists(pdf_path) or every_n < 1:
        return 0

    tmp_html = pdf_path + ".wm_tmp.html"
    tmp_wm_pdf = pdf_path + ".wm_tmp.pdf"
    tmp_out_pdf = pdf_path + ".wm_out.pdf"
    stamped_count = 0

    try:
        wm_body = (
            f'<img src="data:image/png;base64,{wm_b64}" alt="" />'
            if wm_b64
            else f'<div style="transform:rotate(-32deg);font-family:Segoe UI,Arial,sans-serif;font-size:34pt;font-weight:800;color:#000;opacity:{opacity};text-align:center;letter-spacing:3px;">AQUARIUS CODEX PRO<br><span style="font-size:15pt;">NON-COMMERCIAL EDITION</span></div>'
        )

        wm_html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><style>
@page {{ size: A4; margin: 0; }}
html, body {{
    margin: 0; padding: 0; width: 100%; height: 100%;
    background: transparent !important;
    display: flex; align-items: center; justify-content: center;
}}
img {{ width: 58%; height: auto; opacity: {opacity}; }}
</style></head>
<body>{wm_body}</body></html>"""

        with open(tmp_html, "w", encoding="utf-8") as f:
            f.write(wm_html)

        if not export_html_to_pdf(tmp_html, tmp_wm_pdf):
            return 0

        wm_reader = PdfReader(tmp_wm_pdf)
        if not wm_reader.pages:
            return 0
        wm_page = wm_reader.pages[0]

        reader = PdfReader(pdf_path)
        writer = PdfWriter()
        writer.append(reader)

        for idx, page in enumerate(writer.pages):
            if (idx + 1) % every_n == 0:
                page.merge_page(wm_page, over=False)
                stamped_count += 1

        if stamped_count > 0:
            _pdf_open_with_bookmarks_panel(writer)
            with open(tmp_out_pdf, "wb") as f_out:
                writer.write(f_out)
            os.replace(tmp_out_pdf, pdf_path)

        return stamped_count
    except Exception as e:
        print(f"[!] Ostrzeżenie znaku wodnego PDF: {e}")
        return 0
    finally:
        for tmp_f in (tmp_html, tmp_wm_pdf, tmp_out_pdf):
            if os.path.exists(tmp_f):
                try:
                    os.remove(tmp_f)
                except Exception:  # intentionally silent: best-effort temp file cleanup
                    pass


def is_aquarius_output_pdf(pdf_path: str) -> bool:
    """v1.7.7: PDF zapisany przez Aquarius Codex Pro (metadane Creator/Producer lub ukryty podpis /ACX_ID)."""
    try:
        meta = PdfReader(pdf_path).metadata or {}
    except Exception:
        return False
    return (
        bool(meta.get("/ACX_ID"))
        or "aquarius codex" in str(meta.get("/Creator") or "").lower()
        or "aquarius codex" in str(meta.get("/Producer") or "").lower()
    )


PDF_IMAGE_JPEG_QUALITY = 82  # v1.8.1: kompresja grafik w gotowym PDF (Chrome zapisuje PNG bez strat → 10× większy plik)


def compress_pdf_images(pdf_path: str, quality: int = PDF_IMAGE_JPEG_QUALITY, min_bytes: int = 60_000) -> tuple[int, int, int]:
    """v1.8.1: duże grafiki zapisane przez Chrome bezstratnie (Flate, RGB) → JPEG; szare ilustracje → skala szarości.
    Pomija grafiki z przezroczystością (znak wodny, logo), już skompresowane JPEG i małe. Plik podmieniany tylko,
    gdy wynik jest mniejszy. Zwraca (liczba grafik, rozmiar przed, rozmiar po)."""
    if not os.path.exists(pdf_path):
        return 0, 0, 0
    before = os.path.getsize(pdf_path)
    tmp_out = pdf_path + ".img_tmp.pdf"
    try:
        from PIL import Image, ImageChops
        from pypdf import PdfWriter
        writer = PdfWriter(clone_from=pdf_path)
        seen: set = set()
        n = 0
        for page in writer.pages:
            try:
                imgs = list(page.images)
            except Exception:
                continue
            for img in imgs:
                if not hasattr(img, "replace"):
                    return 0, before, before  # pypdf bez ImageFile.replace — zostaw PDF bez zmian
                ref = getattr(img, "indirect_reference", None)
                key = (ref.idnum, ref.generation) if ref is not None else None
                if key is not None:
                    if key in seen:
                        continue
                    seen.add(key)
                try:
                    obj = ref.get_object() if ref is not None else None
                    if obj is None or "/SMask" in obj or "/Mask" in obj:
                        continue
                    flt = obj.get("/Filter")
                    flt_s = str(flt) if flt is not None else ""
                    if "DCTDecode" in flt_s or "JPXDecode" in flt_s:
                        continue
                    raw = getattr(obj, "_data", b"") or b""
                    if len(raw) < min_bytes:
                        continue
                    pil = img.image
                    if pil.mode not in ("RGB", "L"):
                        pil = pil.convert("RGB")
                    if pil.mode == "RGB":
                        th = pil.copy()
                        th.thumbnail((96, 96))
                        r_c, g_c, b_c = th.split()
                        spread = max(ImageChops.difference(r_c, g_c).getextrema()[1],
                                     ImageChops.difference(g_c, b_c).getextrema()[1])
                        if spread <= 14:
                            pil = pil.convert("L")
                    img.replace(pil, quality=quality)
                    n += 1
                except Exception:
                    continue
        # strumienie treści stron po nałożeniu znaku wodnego/stopki zostają nieskompresowane (~60 KB/str.)
        for page in writer.pages:
            try:
                page.compress_content_streams()
            except Exception:
                logger.debug("Compressing PDF page content stream failed", exc_info=True)
        # podmienione grafiki i stare strumienie zostają w pliku jako „sieroty” — usuń je przed zapisem
        import io
        buf = io.BytesIO()
        writer.write(buf)
        buf.seek(0)
        writer = PdfWriter(clone_from=buf)  # kopia tylko obiektów osiągalnych ze strony głównej
        with open(tmp_out, "wb") as fh:
            writer.write(fh)
        after = os.path.getsize(tmp_out)
        if after < before:
            os.replace(tmp_out, pdf_path)
            return n, before, after
        os.remove(tmp_out)
        return 0, before, before
    except Exception as e:
        print(f"[!] Ostrzeżenie: kompresja grafik PDF pominięta: {e}")
        try:
            if os.path.exists(tmp_out):
                os.remove(tmp_out)
        except Exception:  # intentionally silent: best-effort temp file cleanup
            pass
        return 0, before, before


def apply_pdf_visible_footer(pdf_path: str, skip_first_page: bool = False, text: str = FOOTER_TEXT) -> int:
    """v1.8.0: dyskretna stopka atrybucji (6 pt, szara) na dolnym marginesie każdej strony PDF.
    Nakładka jest renderowana tym samym silnikiem co znak wodny i podkładana pod treść (over=False),
    więc nigdy nie zasłania tekstu. Okładka (pierwsza strona) może być pominięta."""
    if not os.path.exists(pdf_path) or not text:
        return 0
    tmp_html = pdf_path + ".ft_tmp.html"
    tmp_ft_pdf = pdf_path + ".ft_tmp.pdf"
    tmp_out_pdf = pdf_path + ".ft_out.pdf"
    stamped = 0
    try:
        ft_html = f"""<!DOCTYPE html>
<html><head><meta charset="UTF-8"><style>
@page {{ size: A4; margin: 0; }}
html, body {{ margin: 0; padding: 0; width: 100%; height: 100%; background: transparent !important; position: relative; }}
.acx-ft {{ position: absolute; left: 0; right: 0; bottom: 5mm; text-align: center;
  font-family: "Segoe UI", Arial, sans-serif; font-size: 6pt; letter-spacing: .3px;
  color: #7a7a7a; opacity: {FOOTER_OPACITY}; }}
</style></head>
<body><div class="acx-ft">{html_lib.escape(text)}</div></body></html>"""
        with open(tmp_html, "w", encoding="utf-8") as f:
            f.write(ft_html)
        if not export_html_to_pdf(tmp_html, tmp_ft_pdf):
            return 0
        ft_reader = PdfReader(tmp_ft_pdf)
        if not ft_reader.pages:
            return 0
        ft_page = ft_reader.pages[0]

        reader = PdfReader(pdf_path)
        writer = PdfWriter()
        writer.append(reader)
        for idx, page in enumerate(writer.pages):
            if skip_first_page and idx == 0:
                continue
            page.merge_page(ft_page, over=False)
            stamped += 1
        if stamped:
            _pdf_open_with_bookmarks_panel(writer)
            with open(tmp_out_pdf, "wb") as f_out:
                writer.write(f_out)
            os.replace(tmp_out_pdf, pdf_path)
        return stamped
    except Exception as e:
        print(f"[!] Ostrzeżenie stopki PDF: {e}")
        return 0
    finally:
        for tmp_f in (tmp_html, tmp_ft_pdf, tmp_out_pdf):
            if os.path.exists(tmp_f):
                try:
                    os.remove(tmp_f)
                except Exception:  # intentionally silent: best-effort temp file cleanup
                    pass


def apply_pdf_invisible_signature(pdf_path: str, tag: str = FINGERPRINT_TAG) -> int:
    if not os.path.exists(pdf_path):
        return 0
    tmp_out = pdf_path + ".sig_tmp.pdf"
    try:
        from pypdf.generic import NameObject, TextStringObject

        sig_b64 = base64.b64encode(tag.encode("utf-8")).decode("ascii")
        reader = PdfReader(pdf_path)
        writer = PdfWriter()
        writer.append(reader)

        meta = {
            k: str(v)
            for k, v in (reader.metadata or {}).items()
            if isinstance(k, str) and k.startswith("/")
        }
        meta["/ACX_ID"] = sig_b64
        meta["/Creator"] = "Aquarius Codex Pro"  # v1.8.0: zawsze, także gdy PDF nie ma zakładek
        meta["/Producer"] = GENERATOR_TAG
        writer.add_metadata(meta)

        for page in writer.pages:
            page[NameObject("/ACX_ID")] = TextStringObject(sig_b64)

        _pdf_open_with_bookmarks_panel(writer)
        with open(tmp_out, "wb") as f_out:
            writer.write(f_out)
        os.replace(tmp_out, pdf_path)
        return len(writer.pages)
    except Exception:
        return 0
    finally:
        if os.path.exists(tmp_out):
            try:
                os.remove(tmp_out)
            except Exception:  # intentionally silent: best-effort temp file cleanup
                pass
