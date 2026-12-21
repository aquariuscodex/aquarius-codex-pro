"""Native EPUB parser: OPF/spine/TOC extraction, cover extraction, footnote normalization and chunking."""

from __future__ import annotations

import io
import logging
import os
import posixpath
import re
import zipfile
from urllib.parse import unquote

from bs4 import BeautifulSoup, NavigableString, Tag

from acx_core.shared.html_utils import _clean_toc_title

logger = logging.getLogger(__name__)

_FN_SUP = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")
_FN_HREF_RE = re.compile(r"#(?:link)?(?:note|fn|footnote|endnote|ftn)|noteref|footnote", flags=re.IGNORECASE)


def _zip_lookup(name_map: dict[str, str], target_path: str) -> str | None:
    norm = posixpath.normpath(unquote(target_path or "")).lstrip("./")
    return name_map.get(norm.lower())


def _find_epub_opf_path(zf: zipfile.ZipFile, name_map: dict[str, str]) -> str:
    cont = _zip_lookup(name_map, "META-INF/container.xml")
    if cont:
        try:
            soup = BeautifulSoup(zf.read(cont).decode("utf-8", "replace"), "html.parser")
            rf = soup.find("rootfile")
            if rf and rf.get("full-path"):
                found = _zip_lookup(name_map, rf["full-path"])
                if found:
                    return found
        except Exception:
            logger.debug("Parsing EPUB container.xml failed", exc_info=True)
    for n in zf.namelist():
        if n.lower().endswith(".opf"):
            return n
    return ""


def extract_epub_sample_text(epub_path: str) -> tuple[str, str]:
    try:
        with zipfile.ZipFile(epub_path, "r") as zf:
            name_map = {n.lower(): n for n in zf.namelist()}
            opf_path = _find_epub_opf_path(zf, name_map)
            if not opf_path:
                return "", ""
            opf_dir = posixpath.dirname(opf_path)
            opf_soup = BeautifulSoup(zf.read(opf_path).decode("utf-8", "replace"), "html.parser")
            manifest = {
                it.get("id"): it.get("href", "")
                for it in opf_soup.find_all("item")
                if it.get("id")
            }
            spine_files = []
            for ir in opf_soup.find_all("itemref"):
                href = manifest.get(ir.get("idref"), "")
                if href:
                    zpath = _zip_lookup(name_map, posixpath.join(opf_dir, href))
                    if zpath:
                        spine_files.append(zpath)

            def _read_txt(paths):
                out = []
                for p in paths:
                    soup = BeautifulSoup(zf.read(p).decode("utf-8", "replace"), "html.parser")
                    txt = soup.get_text("\n", strip=True)
                    if txt:
                        out.append(txt)
                return "\n\n".join(out)

            front = _read_txt(spine_files[:6])
            back = _read_txt(spine_files[-4:]) if len(spine_files) > 6 else ""
            return front, back
    except Exception as e:
        print(f"[!] Błąd odczytu EPUB do glosariusza: {e}")
        return "", ""


def _extract_epub_toc(
    zf: zipfile.ZipFile,
    name_map: dict[str, str],
    opf_soup: BeautifulSoup,
    opf_dir: str,
) -> list[tuple[int, str, str]]:
    entries: list[tuple[int, str, str]] = []

    nav_item = None
    for it in opf_soup.find_all("item"):
        props = (it.get("properties") or "").split()
        if "nav" in props:
            nav_item = it
            break

    if nav_item and nav_item.get("href"):
        nav_zpath = _zip_lookup(name_map, posixpath.join(opf_dir, nav_item["href"]))
        if nav_zpath:
            nav_dir = posixpath.dirname(nav_zpath)
            nav_soup = BeautifulSoup(zf.read(nav_zpath).decode("utf-8", "replace"), "html.parser")
            toc_nav = None
            for n in nav_soup.find_all("nav"):
                if "toc" in str(n.get("epub:type", "")).lower() or "toc" in str(n.get("id", "")).lower():
                    toc_nav = n
                    break
            if toc_nav is None:
                toc_nav = nav_soup.find("nav")

            def _walk_ol(ol_tag, level: int):
                for li in ol_tag.find_all("li", recursive=False):
                    a_tag = li.find("a", recursive=False) or li.find("a")
                    if a_tag and a_tag.get("href"):
                        title = _clean_toc_title(a_tag.get_text(" ", strip=True))
                        href_clean = a_tag["href"].split("#", 1)[0]
                        target = _zip_lookup(name_map, posixpath.join(nav_dir, href_clean))
                        if title and target:
                            entries.append((min(level, 4), title, target.lower()))
                    sub_ol = li.find("ol", recursive=False)
                    if sub_ol:
                        _walk_ol(sub_ol, level + 1)

            if toc_nav:
                top_ol = toc_nav.find("ol")
                if top_ol:
                    _walk_ol(top_ol, 1)

    if entries:
        return entries

    ncx_item = opf_soup.find("item", attrs={"media-type": "application/x-dtbncx+xml"})
    if ncx_item and ncx_item.get("href"):
        ncx_zpath = _zip_lookup(name_map, posixpath.join(opf_dir, ncx_item["href"]))
        if ncx_zpath:
            ncx_dir = posixpath.dirname(ncx_zpath)
            ncx_soup = BeautifulSoup(zf.read(ncx_zpath).decode("utf-8", "replace"), "html.parser")
            nav_map = ncx_soup.find("navmap")

            def _walk_np(parent, level: int):
                for np_tag in parent.find_all("navpoint", recursive=False):
                    lbl = np_tag.find("text")
                    cnt = np_tag.find("content")
                    if lbl and cnt and cnt.get("src"):
                        title = _clean_toc_title(lbl.get_text(" ", strip=True))
                        href_clean = cnt["src"].split("#", 1)[0]
                        target = _zip_lookup(name_map, posixpath.join(ncx_dir, href_clean))
                        if title and target:
                            entries.append((min(level, 4), title, target.lower()))
                    _walk_np(np_tag, level + 1)

            if nav_map:
                _walk_np(nav_map, 1)

    return entries


def _epub_normalize_footnotes(body) -> int:
    n = 0
    for a in list(body.find_all("a")):
        href = a.get("href") or ""
        sig = f"{href} {' '.join(a.get('class') or [])} {a.get('epub:type') or ''} {a.get('role') or ''}"
        txt = a.get_text("", strip=True)
        if txt.lower().strip("()[] ") in ("return", "back", "powrót", "wróć", "↩", "↑", "^", "retour", "zurück", "volver", "voltar"):
            a.decompose()
            n += 1
            continue
        if _FN_HREF_RE.search(sig) and re.fullmatch(r"[\[(]?\d{1,3}[\])]?", txt or ""):
            a.replace_with(re.sub(r"\D", "", txt).translate(_FN_SUP))
            n += 1
    for p in body.find_all("p"):
        t = p.get_text(" ", strip=True)
        m = re.match(r"^\s*(\d{1,3})\s*\(\s*\)\s*\[\s*(.*?)\s*\]?\s*$", t, flags=re.DOTALL)
        if m and len(t) > 8:
            p.clear()
            p.append(m.group(1).translate(_FN_SUP) + " " + m.group(2).rstrip("] ").strip())
    return n


def parse_epub_book(
    epub_path: str,
    images_dir: str,
    cover_png: str,
    chunk_size: int = 5,
    translate_from_p1: bool = False,
) -> dict:
    os.makedirs(images_dir, exist_ok=True)
    result = {
        "title": "",
        "chunks": [],
        "raw_toc": [],
        "img_count": 0,
        "has_cover": False,
    }

    with zipfile.ZipFile(epub_path, "r") as zf:
        name_map = {n.lower(): n for n in zf.namelist()}
        opf_path = _find_epub_opf_path(zf, name_map)
        if not opf_path:
            raise ValueError("Nieprawidłowy plik EPUB: brak pliku content.opf.")

        opf_dir = posixpath.dirname(opf_path)
        opf_soup = BeautifulSoup(zf.read(opf_path).decode("utf-8", "replace"), "html.parser")

        title_tag = opf_soup.find("dc:title") or opf_soup.find("title")
        if title_tag:
            result["title"] = title_tag.get_text(" ", strip=True)

        manifest = {}
        nav_ids = set()
        cover_item_id = ""
        for it in opf_soup.find_all("item"):
            iid = it.get("id", "")
            if not iid:
                continue
            props = (it.get("properties") or "").split()
            manifest[iid] = {
                "href": it.get("href", ""),
                "media_type": (it.get("media-type") or "").lower(),
                "properties": props,
            }
            if "nav" in props:
                nav_ids.add(iid)
            if "cover-image" in props:
                cover_item_id = iid

        if not cover_item_id:
            meta_cov = opf_soup.find("meta", attrs={"name": "cover"})
            if meta_cov and meta_cov.get("content") in manifest:
                cover_item_id = meta_cov["content"]
        if not cover_item_id:
            for iid, info in manifest.items():
                if info["media_type"].startswith("image/") and "cover" in (iid + info["href"]).lower():
                    cover_item_id = iid
                    break

        if cover_item_id and cover_item_id in manifest:
            cov_zpath = _zip_lookup(name_map, posixpath.join(opf_dir, manifest[cover_item_id]["href"]))
            if cov_zpath:
                try:
                    from PIL import Image
                    pil_cov = Image.open(io.BytesIO(zf.read(cov_zpath)))
                    pil_cov.convert("RGB").save(cover_png, format="PNG")
                    result["has_cover"] = True
                except Exception as e:
                    print(f"[!] Ostrzeżenie okładki EPUB: {e}")

        raw_toc_files = _extract_epub_toc(zf, name_map, opf_soup, opf_dir)

        extracted_imgs: dict[str, str] = {}
        img_counter = 0

        def _extract_img_file(chap_dir: str, src: str) -> str:
            nonlocal img_counter
            if not src or src.startswith(("http://", "https://", "data:")):
                return ""
            img_zpath = _zip_lookup(name_map, posixpath.join(chap_dir, src.split("#", 1)[0]))
            if not img_zpath:
                return ""
            key = img_zpath.lower()
            if key in extracted_imgs:
                return extracted_imgs[key]
            ext = os.path.splitext(img_zpath)[1].lower()
            if ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"):
                ext = ".png"
            img_counter += 1
            out_name = f"epub_img_{img_counter:03d}{ext}"
            out_path = os.path.join(images_dir, out_name)
            try:
                with open(out_path, "wb") as f_out:
                    f_out.write(zf.read(img_zpath))
                extracted_imgs[key] = out_name
                return out_name
            except Exception:
                return ""

        def _collect_blocks(tag, chap_dir: str, blocks: list[str]):
            for child in tag.children:
                if isinstance(child, NavigableString):
                    txt = re.sub(r"\s+", " ", str(child)).strip()
                    if len(txt) >= 2:
                        blocks.append(txt)
                    continue
                if not isinstance(child, Tag):
                    continue
                name = (child.name or "").lower()
                if name in ("script", "style", "head", "nav"):
                    continue
                if name in ("h1", "h2", "h3", "h4", "h5", "h6"):
                    lvl = min(int(name[1]), 4)
                    txt = re.sub(r"\s+", " ", child.get_text(" ", strip=True)).strip()
                    if txt:
                        blocks.append(f"{'#' * lvl} {txt}")
                elif name == "hr":
                    blocks.append("---")
                elif name == "img":
                    fname = _extract_img_file(chap_dir, child.get("src", ""))
                    if fname:
                        blocks.append(f"[[IMG:{fname}]]")
                elif name == "svg":
                    for im in child.find_all(["image", "img"]):
                        src = im.get("xlink:href") or im.get("href") or im.get("src") or ""
                        fname = _extract_img_file(chap_dir, src)
                        if fname:
                            blocks.append(f"[[IMG:{fname}]]")
                elif name == "p":
                    for im in child.find_all("img"):
                        fname = _extract_img_file(chap_dir, im.get("src", ""))
                        if fname:
                            blocks.append(f"[[IMG:{fname}]]")
                    txt = re.sub(r"\s+", " ", child.get_text(" ", strip=True)).strip()
                    if txt:
                        blocks.append(txt)
                elif name == "blockquote":
                    txt = re.sub(r"\s+", " ", child.get_text(" ", strip=True)).strip()
                    if txt:
                        blocks.append("> " + txt)
                elif name in ("ul", "ol"):
                    items = []
                    for i_li, li in enumerate(child.find_all("li", recursive=False), start=1):
                        t_li = re.sub(r"\s+", " ", li.get_text(" ", strip=True)).strip()
                        if t_li:
                            prefix = f"{i_li}. " if name == "ol" else "- "
                            items.append(prefix + t_li)
                    if items:
                        blocks.append("\n".join(items))
                elif name == "table":
                    rows = []
                    for tr in child.find_all("tr"):
                        cells = [re.sub(r"\s+", " ", td.get_text(" ", strip=True)).replace("|", "/") for td in tr.find_all(["th", "td"])]
                        if cells:
                            rows.append("| " + " | ".join(cells) + " |")
                    if rows:
                        if len(rows) > 1:
                            col_cnt = rows[0].count("|") - 1
                            rows.insert(1, "| " + " | ".join(["---"] * max(1, col_cnt)) + " |")
                        blocks.append("\n".join(rows))
                else:
                    _collect_blocks(child, chap_dir, blocks)

        spine_entries = []
        for idx_s, ir in enumerate(opf_soup.find_all("itemref")):
            iid = ir.get("idref", "")
            if not iid or iid in nav_ids or iid not in manifest:
                continue
            zpath = _zip_lookup(name_map, posixpath.join(opf_dir, manifest[iid]["href"]))
            if not zpath:
                continue
            chap_dir = posixpath.dirname(zpath)
            chap_soup = BeautifulSoup(zf.read(zpath).decode("utf-8", "replace"), "html.parser")
            body = chap_soup.body or chap_soup
            try:
                _epub_normalize_footnotes(body)
            except Exception:
                logger.debug("EPUB footnote normalization failed", exc_info=True)
            blocks: list[str] = []
            _collect_blocks(body, chap_dir, blocks)
            if not blocks:
                continue

            text_only = " ".join(b for b in blocks if not b.startswith("[[IMG:"))
            if idx_s == 0 and result["has_cover"] and not translate_from_p1 and len(text_only.strip()) < 60:
                continue

            spine_entries.append((zpath.lower(), blocks))

        target_chars = max(1500, chunk_size * 1500)
        chunks: list[str] = []
        file_to_chunk: dict[str, int] = {}
        cur_blocks: list[str] = []
        cur_len = 0

        for chap_key, blocks in spine_entries:
            if cur_blocks and cur_len >= int(target_chars * 0.65):
                chunks.append("\n\n".join(cur_blocks))
                cur_blocks = []
                cur_len = 0

            file_to_chunk[chap_key] = len(chunks) + 1

            for blk in blocks:
                if cur_blocks and (cur_len + len(blk) > target_chars):
                    chunks.append("\n\n".join(cur_blocks))
                    cur_blocks = []
                    cur_len = 0
                cur_blocks.append(blk)
                cur_len += len(blk) + 2

        if cur_blocks:
            chunks.append("\n\n".join(cur_blocks))

        raw_toc_mapped = []
        for lvl, title, chap_key in raw_toc_files:
            if chap_key in file_to_chunk:
                raw_toc_mapped.append([lvl, title, file_to_chunk[chap_key]])

        result["chunks"] = chunks
        result["raw_toc"] = raw_toc_mapped
        result["img_count"] = len(extracted_imgs)

    return result
