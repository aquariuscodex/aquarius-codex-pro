"""EPUB 3 exporter: XHTML sanitization, chapter splitting, MathML preservation and cover packaging."""

from __future__ import annotations

import html as html_lib
import io
import logging
import mimetypes
import os
import re
import uuid
import xml.parsers.expat as xml_expat
import zipfile
from datetime import datetime, timezone
from bs4 import BeautifulSoup, Comment

from acx_core import runtime

logger = logging.getLogger(__name__)


def _optimize_epub_image(
    abs_img: str,
    max_dim: int = 1600,
    jpeg_quality: int = 84,
    min_bytes: int = 80 * 1024,
) -> tuple[bytes, str, str]:
    """Kompresuje duże grafiki do pakietu EPUB 3 (przeskalowanie + JPEG/PNG optimize), zachowując ostrość i kanał alfa."""
    with open(abs_img, "rb") as fh:
        raw = fh.read()
    ext = os.path.splitext(abs_img)[1].lower()
    mtype, _ = mimetypes.guess_type(abs_img)
    mtype = mtype or ("image/jpeg" if ext in (".jpg", ".jpeg") else "image/png")

    if len(raw) < min_bytes or ext in (".svg", ".gif", ".webp"):
        return raw, ext or ".png", mtype

    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as im:
            im.load()
            w, h = im.size
            resized = False
            if max(w, h) > max_dim:
                im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                resized = True

            has_alpha = False
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                alpha = im.convert("RGBA").getchannel("A")
                lo, _ = alpha.getextrema()
                has_alpha = lo < 250

            buf = io.BytesIO()
            if not has_alpha:
                rgb = im.convert("RGB")
                rgb.save(buf, format="JPEG", quality=jpeg_quality, optimize=True, progressive=True)
                cand = buf.getvalue()
                if len(cand) < int(len(raw) * 0.85) or (resized and len(cand) < len(raw)):
                    return cand, ".jpg", "image/jpeg"
            else:
                im.save(buf, format="PNG", optimize=True)
                cand = buf.getvalue()
                if len(cand) < int(len(raw) * 0.90) or (resized and len(cand) < len(raw)):
                    return cand, ".png", "image/png"
    except Exception:
        logger.debug("EPUB image optimization failed; keeping original bytes", exc_info=True)
    return raw, ext or ".png", mtype

from acx_core.builders.html_builder import (
    BOOK_FONT_SIZE_PT,
    BOOK_HEADING_BOLD,
    BOOK_HEADING_FONT_CSS,
    BOOK_HEADING_SIZE_PT,
    BOOK_HEADING_UNDERLINE,
    GENERATOR_TAG,
    RTL_LANGUAGES,
    _lang_body_font_css,
)
from acx_core.builders.toc_builder import _add_heading_class


_XML_INVALID_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]")
_VALID_XML_ATTR_RE = re.compile(r"^(?:(?:xlink|epub|xml|xmlns):)?[A-Za-z_][A-Za-z0-9_.\-]*$")


def _sanitize_soup_for_xhtml(soup: BeautifulSoup) -> None:
    """Removes HTML comments and invalid XML attribute names from BeautifulSoup tree before serialization."""
    for comment in list(soup.find_all(string=lambda s: isinstance(s, Comment))):
        comment.extract()
    for tag in soup.find_all(True):
        if not tag.attrs:
            continue
        bad_attrs = [attr for attr in list(tag.attrs.keys()) if not _VALID_XML_ATTR_RE.match(str(attr))]
        for attr in bad_attrs:
            del tag.attrs[attr]


def _to_xhtml_safe(fragment: str) -> str:
    fragment = _XML_INVALID_CTRL_RE.sub("", fragment)
    fragment = fragment.replace("&nbsp;", "&#160;").replace("\u00a0", "&#160;")
    fragment = re.sub(r"<(img|br|hr|meta|link)([^>]*?)(?<!/)>", r"<\1\2 />", fragment, flags=re.IGNORECASE)
    fragment = re.sub(r"\bviewbox=", "viewBox=", fragment)
    fragment = re.sub(r"\bpreserveaspectratio=", "preserveAspectRatio=", fragment)
    fragment = re.sub(
        r"<svg(?![^>]*\bxmlns=)",
        '<svg xmlns="http://www.w3.org/2000/svg"',
        fragment,
        flags=re.IGNORECASE,
    )
    if "xlink:" in fragment:
        fragment = re.sub(
            r"<svg(?![^>]*\bxmlns:xlink=)",
            '<svg xmlns:xlink="http://www.w3.org/1999/xlink"',
            fragment,
            flags=re.IGNORECASE,
        )
    fragment = re.sub(
        r"<math(?![^>]*\bxmlns=)",
        '<math xmlns="http://www.w3.org/1998/Math/MathML"',
        fragment,
        flags=re.IGNORECASE,
    )
    return fragment

CHAPTER_START_MAX = 150


def mark_chapter_starts(
    chunk_sections: list[str],
    toc_meta: list[tuple[int, str, str]],
    max_chapters: int | None = None,
) -> tuple[list[str], int]:
    """
    v1.7.6: oznacza początki rozdziałów (wpisy TOC poziomu 1) klasą 'chapter-start' →
    w PDF każdy rozdział zaczyna się od nowej strony, a EPUB dzieli się na osobne pliki rozdziałów.
    """
    limit = CHAPTER_START_MAX if max_chapters is None else max(1, int(max_chapters))
    targets = {t for lvl, _ti, t in toc_meta if int(lvl) == 1 and t not in ("cover-page", "glossary-appendix")}
    if not targets:
        return chunk_sections, 0
    if len(targets) > limit:
        # v1.7.8: bezpiecznik — setki „rozdziałów” na poziomie 1 (płaski spis, listy, wiersze) dałyby setki pustych stron
        print(f"ℹ️ Rozdziały od nowej strony: pominięto — {len(targets)} wpisów na najwyższym poziomie spisu (limit {limit}); skład ciągły.")
        return chunk_sections, 0
    out = list(chunk_sections)
    marked = 0
    for i, sec in enumerate(out):
        if "id=" not in sec:
            continue
        sp = BeautifulSoup(sec, "html.parser")
        changed = False
        for el in sp.find_all(id=True):
            if el.get("id") not in targets:
                continue
            blk = el
            if blk.name in ("span", "a", "b", "i", "em", "strong"):
                par = blk.find_parent(["p", "h1", "h2", "h3", "h4", "div", "li"])
                if par is not None:
                    blk = par
                else:
                    nxt = blk.find_next_sibling()
                    if nxt is not None:
                        blk = nxt
            _add_heading_class(blk, "chapter-start")
            marked += 1
            changed = True
        if changed:
            out[i] = str(sp)
    return out, marked


def _split_epub_chapters(soup: BeautifulSoup) -> list[str]:
    """v1.7.6: dzieli treść EPUB na fragmenty: nowy plik przed każdym rozdziałem ('chapter-start') i przed Glosariuszem."""
    for sec in list(soup.find_all("section")):
        cls = " ".join(sec.get("class") or [])
        if "glossary-appendix" in cls:
            continue
        sec_id = sec.get("id")
        if sec_id:
            keep = soup.new_tag("span", id=sec_id)
            sec.insert(0, keep)
        sec.unwrap()
    split_nodes: set[int] = set()
    for el in soup.find_all(class_="chapter-start"):
        top = el
        while top.parent is not None and top.parent is not soup:
            top = top.parent
        split_nodes.add(id(top))
    for el in soup.find_all("section", class_="glossary-appendix"):
        split_nodes.add(id(el))
    parts: list[list] = [[]]
    for node in list(soup.contents):
        if id(node) in split_nodes and any(str(x).strip() for x in parts[-1]):
            parts.append([])
        parts[-1].append(node)
    out = ["".join(str(n) for n in grp) for grp in parts]
    return [frag for frag in out if frag.strip()]


def export_html_to_epub(
    epub_path: str,
    book_title: str,
    target_lang: str,
    toc_heading: str,
    has_cover: bool,
    cover_png: str,
    chunk_sections: list[str],
    images_dir: str,
    rel_folder_name: str,
    toc_meta: list[tuple[int, str, str]],
) -> bool:
    try:
        book_uuid = f"urn:uuid:{uuid.uuid4()}"
        modified_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        safe_title = html_lib.escape(book_title)
        is_rtl = target_lang in RTL_LANGUAGES
        dir_attr = ' dir="rtl"' if is_rtl else ""
        page_dir_attr = ' page-progression-direction="rtl"' if is_rtl else ""

        _h_weight = "700" if BOOK_HEADING_BOLD else "600"
        _h_under = "border-bottom: 1.5px solid #2b4c7e; padding-bottom: 3px;" if BOOK_HEADING_UNDERLINE else ""
        _ep_h1_em = round(max(1.15, (BOOK_HEADING_SIZE_PT + 2.5) / max(8.5, BOOK_FONT_SIZE_PT)), 2)
        _ep_h2_em = round(max(1.05, BOOK_HEADING_SIZE_PT / max(8.5, BOOK_FONT_SIZE_PT)), 2)
        _ep_h3_em = round(max(1.00, (BOOK_HEADING_SIZE_PT - 1.5) / max(8.5, BOOK_FONT_SIZE_PT)), 2)
        _ep_body_em = round(BOOK_FONT_SIZE_PT / 11.5, 2)
        _ep_sci_num = " font-variant-numeric: lining-nums tabular-nums;" if runtime.SCIENTIFIC_MODE else ""
        epub_css = f"""
body {{ font-family: {_lang_body_font_css(target_lang)}; font-size: {_ep_body_em}em; line-height: 1.55; margin: 1em; text-align: justify;{_ep_sci_num} }}
h1, h2, h3, h4 {{ font-family: {BOOK_HEADING_FONT_CSS}; font-weight: {_h_weight} !important; text-align: left; page-break-after: avoid; margin-top: 1.2em; margin-bottom: 0.45em; }}
h1 {{ font-size: {_ep_h1_em}em; {_h_under} }}
h2 {{ font-size: {_ep_h2_em}em; {_h_under} }}
h3, h4 {{ font-size: {_ep_h3_em}em; }}
.toc-synced-heading {{ font-weight: {_h_weight} !important; {_h_under} }}
p {{ margin-top: 0; margin-bottom: 0.7em; text-indent: 1.2em; }}
p.math-block {{ text-align: center; text-indent: 0; margin: 0.35em 0 0.65em 0; }}
p.acx-subhead {{ text-indent: 0; font-style: italic; margin: 0.8em 0 0.35em 0; }}
table.acx-md-table {{ width: auto; margin: 0.8em auto; }}
a.acx-pageref {{ color: inherit; text-decoration: none; border-bottom: 1px dotted #7a8ca8; }}
p.acx-footnote {{ text-indent: 0; font-size: 0.86em; margin: 0.2em 0 0.8em 0; padding-left: 0.8em; border-left: 2px solid #d5dbe5; }}
div.scene-break {{ height: 1.8em; line-height: 1.8em; font-size: 1pt; color: transparent; margin: 0; padding: 0; }}
div.index-note {{ background-color: #f4f7fb; border-left: 3px solid #0078D7; padding: 8px 12px; margin: 1em 0; font-family: sans-serif; font-size: 0.9em; text-align: left; }}
p.index-entry {{ text-indent: 0; margin-bottom: 0.35em; text-align: left; }}
figure.image-zone {{ text-align: center; margin: 1em auto; page-break-inside: avoid; }}
figure.image-zone img {{ max-width: 100%; height: auto; }}
figure.image-zone figcaption {{ font-size: 0.85em; color: #555; margin-top: 0.4em; }}
section.glossary-appendix {{ page-break-before: always; margin-top: 1.5em; }}
.chapter-start {{ page-break-before: always; break-before: page; margin-top: 1.5em; }}
table, table.glossary-table {{ width: 100%; border-collapse: collapse; margin: 1em 0; font-size: 0.9em; table-layout: fixed; }}
table.glossary-table th, table.glossary-table td {{ width: 50%; word-break: normal; overflow-wrap: break-word; }}
th, td {{ border: 1px solid #bbb; padding: 6px 8px; text-align: left; }}
th {{ background-color: #eef4fa; font-family: sans-serif; }}
ol.epub-toc {{ list-style: none; padding-left: 0; }}
ol.epub-toc li.toc-lvl-1 {{ font-weight: bold; margin-top: 0.6em; border-bottom: 1px solid #e2e8f0; padding-bottom: 0.2em; }}
ol.epub-toc li.toc-lvl-2 {{ padding-left: 1.2em; font-weight: normal; margin-top: 0.25em; }}
ol.epub-toc li.toc-lvl-3 {{ padding-left: 2.2em; font-size: 0.92em; color: #444; }}
ol.epub-toc li.toc-lvl-4 {{ padding-left: 3.2em; font-size: 0.88em; color: #666; }}
aside.colophon-box {{ margin: 1.2em 0; padding: 10px 14px; border: 1px solid #cbd5e1; border-left: 4px solid #2b4c7e; background-color: #f8fafc; font-family: sans-serif; font-size: 0.85em; text-align: left; page-break-inside: avoid; }}
aside.colophon-start {{ page-break-after: always; break-after: page; }}
aside.colophon-end {{ page-break-before: always; break-before: page; }}
aside.colophon-box p {{ text-indent: 0; margin: 0.4em 0; text-align: left; }}
aside.colophon-box a {{ color: #1d4ed8; text-decoration: none; }}
aside.colophon-box .colophon-license {{ font-size: 0.85em; color: #555; border-top: 1px solid #e2e8f0; padding-top: 6px; }}
div.math-block {{ display: block; text-align: center; margin: 0.9em auto; page-break-inside: avoid; }}
span.math-inline {{ display: inline-block; vertical-align: middle; line-height: 1; margin: 0 0.08em; }}
div.math-block svg, span.math-inline svg {{ max-width: 100%; height: auto; vertical-align: middle; }}
.math-fallback {{ font-family: 'Cambria Math', 'STIX Two Math', Georgia, serif; font-style: italic; }}
"""

        combined_sections = "\n".join(chunk_sections)
        soup = BeautifulSoup(combined_sections, "html.parser")
        embedded_images: list[tuple[str, bytes, str]] = []
        seen_img_map: dict[str, str] = {}

        for img in soup.find_all("img"):
            src = img.get("src", "")
            if src.startswith(f"{rel_folder_name}/"):
                img_name = src.split("/", 1)[1]
                abs_img = os.path.join(images_dir, img_name)
                if os.path.exists(abs_img):
                    if img_name not in seen_img_map:
                        opt_bytes, opt_ext, opt_mtype = _optimize_epub_image(abs_img)
                        stem, orig_ext = os.path.splitext(img_name)
                        zip_name = f"{stem}{opt_ext}" if (opt_ext and opt_ext != orig_ext.lower()) else img_name
                        zip_rel = f"images/{zip_name}"
                        seen_img_map[img_name] = zip_rel
                        embedded_images.append((zip_rel, opt_bytes, opt_mtype))
                    img["src"] = seen_img_map[img_name]

        # v1.7.6: osobny plik XHTML na każdy rozdział — czytniki zawsze zaczynają rozdział od nowej strony
        _sanitize_soup_for_xhtml(soup)
        try:
            epub_parts = _split_epub_chapters(soup)
        except Exception:
            epub_parts = [str(soup)]
        if not epub_parts:
            epub_parts = [str(soup)]
        part_files = ["content.xhtml"] if len(epub_parts) == 1 else [f"chapter_{n:03d}.xhtml" for n in range(1, len(epub_parts) + 1)]
        id_to_file: dict[str, str] = {}
        content_docs: list[tuple[str, str]] = []
        for fname, frag in zip(part_files, epub_parts):
            for el_id in re.findall(r'\sid="([^"]+)"', frag):
                id_to_file.setdefault(el_id, fname)
        # v1.7.9zo: linki wewnętrzne („str. 27” → #chunk-5) między plikami rozdziałów EPUB
        if len(part_files) > 1:
            _fixed_parts = []
            for fname, frag in zip(part_files, epub_parts):
                _fixed_parts.append(re.sub(
                    r'href="#([^"]+)"',
                    lambda m, _f=fname: f'href="{id_to_file[m.group(1)]}#{m.group(1)}"' if id_to_file.get(m.group(1), _f) != _f else m.group(0),
                    frag,
                ))
            epub_parts = _fixed_parts
        for fname, frag in zip(part_files, epub_parts):
            content_docs.append((fname, f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{target_lang}" lang="{target_lang}"{dir_attr}>
<head>
  <title>{safe_title}</title>
  <link rel="stylesheet" type="text/css" href="style.css" />
</head>
<body>
{_to_xhtml_safe(frag)}
</body>
</html>
"""))
        first_file = part_files[0]

        nav_items = []
        if toc_meta:
            for lvl, title, target_id in toc_meta:
                href = "cover.xhtml" if (target_id == "cover-page" and has_cover) else f"{id_to_file.get(target_id, first_file)}#{target_id}"
                lvl_c = max(1, min(int(lvl), 4))
                prefix = "– " if lvl_c >= 2 else ""
                nav_items.append(f'      <li class="toc-lvl-{lvl_c}"><a href="{href}">{prefix}{html_lib.escape(title)}</a></li>')
        else:
            nav_items.append(f'      <li class="toc-lvl-1"><a href="{first_file}">{safe_title}</a></li>')

        nav_xhtml = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{target_lang}" lang="{target_lang}"{dir_attr}>
<head>
  <title>{html_lib.escape(toc_heading)}</title>
  <link rel="stylesheet" type="text/css" href="style.css" />
</head>
<body>
  <nav epub:type="toc" id="toc">
    <h1>{html_lib.escape(toc_heading)}</h1>
    <ol class="epub-toc">
{chr(10).join(nav_items)}
    </ol>
  </nav>
</body>
</html>
"""

        ncx_points = []
        if toc_meta:
            for p_order, (_, title, target_id) in enumerate(toc_meta, start=1):
                href = "cover.xhtml" if (target_id == "cover-page" and has_cover) else f"{id_to_file.get(target_id, first_file)}#{target_id}"
                ncx_points.append(
                    f'    <navPoint id="navPoint-{p_order}" playOrder="{p_order}">\n'
                    f'      <navLabel><text>{html_lib.escape(title)}</text></navLabel>\n'
                    f'      <content src="{href}" />\n'
                    '    </navPoint>'
                )
        else:
            ncx_points.append(
                '    <navPoint id="navPoint-1" playOrder="1">\n'
                f'      <navLabel><text>{safe_title}</text></navLabel>\n'
                f'      <content src="{first_file}" />\n'
                '    </navPoint>'
            )

        toc_ncx = f"""<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head>
    <meta name="dtb:uid" content="{book_uuid}" />
    <meta name="dtb:depth" content="2" />
    <meta name="dtb:totalPageCount" content="0" />
    <meta name="dtb:maxPageNumber" content="0" />
  </head>
  <docTitle><text>{safe_title}</text></docTitle>
  <navMap>
{chr(10).join(ncx_points)}
  </navMap>
</ncx>
"""

        manifest_items = [
            '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav" />',
            '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml" />',
            '    <item id="css" href="style.css" media-type="text/css" />',
        ]
        for n_doc, (fname, _doc) in enumerate(content_docs, start=1):
            manifest_items.append(f'    <item id="content{n_doc}" href="{fname}" media-type="application/xhtml+xml" />')
        spine_items = []

        if has_cover and os.path.exists(cover_png):
            manifest_items.append('    <item id="cover-image" href="images/cover.png" media-type="image/png" properties="cover-image" />')
            manifest_items.append('    <item id="cover" href="cover.xhtml" media-type="application/xhtml+xml" />')
            spine_items.append('    <itemref idref="cover" />')

        spine_items.append('    <itemref idref="nav" />')
        for n_doc in range(1, len(content_docs) + 1):
            spine_items.append(f'    <itemref idref="content{n_doc}" />')

        for idx_img, (zip_rel, _, mtype) in enumerate(embedded_images, start=1):
            manifest_items.append(f'    <item id="img_{idx_img}" href="{zip_rel}" media-type="{mtype}" />')

        content_opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">{book_uuid}</dc:identifier>
    <dc:title>{safe_title}</dc:title>
    <dc:language>{target_lang}</dc:language>
    <dc:creator>Aquarius Codex Pro</dc:creator>
    <dc:contributor id="acx-tool">Aquarius Codex Pro (aquariuscodex.com)</dc:contributor>
    <meta refines="#acx-tool" property="role" scheme="marc:relators">trl</meta>
    <meta name="generator" content="{html_lib.escape(GENERATOR_TAG)}" />
    <meta property="dcterms:modified">{modified_iso}</meta>
  </metadata>
  <manifest>
{chr(10).join(manifest_items)}
  </manifest>
  <spine toc="ncx"{page_dir_attr}>
{chr(10).join(spine_items)}
  </spine>
</package>
"""

        container_xml = """<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml" />
  </rootfiles>
</container>
"""

        for n_ch, (fname, doc) in enumerate(content_docs, start=1):
            try:
                parser = xml_expat.ParserCreate()
                parser.Parse(doc.encode("utf-8"), True)
            except xml_expat.ExpatError as xml_err:
                print(f"⚠️ Ostrzeżenie EPUB: rozdział {n_ch} ({fname}) nie jest poprawnym XML: {xml_err}", flush=True)

        tmp_epub = epub_path + ".tmp"
        try:
            with zipfile.ZipFile(tmp_epub, "w") as zf:
                zf.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
                zf.writestr("META-INF/container.xml", container_xml, compress_type=zipfile.ZIP_DEFLATED)
                zf.writestr("OEBPS/content.opf", content_opf, compress_type=zipfile.ZIP_DEFLATED)
                zf.writestr("OEBPS/style.css", epub_css, compress_type=zipfile.ZIP_DEFLATED)
                zf.writestr("OEBPS/nav.xhtml", nav_xhtml, compress_type=zipfile.ZIP_DEFLATED)
                zf.writestr("OEBPS/toc.ncx", toc_ncx, compress_type=zipfile.ZIP_DEFLATED)
                for fname, doc in content_docs:
                    zf.writestr(f"OEBPS/{fname}", doc, compress_type=zipfile.ZIP_DEFLATED)

                if has_cover and os.path.exists(cover_png):
                    cover_xhtml = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{target_lang}" lang="{target_lang}"{dir_attr}>
<head><title>Cover</title></head>
<body style="margin:0;padding:0;text-align:center;">
  <img src="images/cover.png" alt="Cover" style="max-width:100%;max-height:100%;" />
</body>
</html>
"""
                    zf.writestr("OEBPS/cover.xhtml", cover_xhtml, compress_type=zipfile.ZIP_DEFLATED)
                    zf.write(cover_png, "OEBPS/images/cover.png", compress_type=zipfile.ZIP_DEFLATED)

                for zip_rel, img_bytes, _ in embedded_images:
                    zf.writestr(f"OEBPS/{zip_rel}", img_bytes, compress_type=zipfile.ZIP_DEFLATED)

            os.replace(tmp_epub, epub_path)
        except Exception:
            try:
                if os.path.exists(tmp_epub):
                    os.remove(tmp_epub)
            except OSError:
                pass
            raise

        return os.path.exists(epub_path)
    except Exception as e:
        print(f"[!] Błąd generowania EPUB: {e}")
        return False
