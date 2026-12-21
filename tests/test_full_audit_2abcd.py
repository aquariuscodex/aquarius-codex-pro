"""Tests for 4-step Full Book Audit (Podetapy 2A, 2B, 2C, 2D)."""

from __future__ import annotations

import io
import json
import zipfile
from PIL import Image
from pypdf import PdfReader, PdfWriter
import pypdfium2 as pdfium

from acx_core.extractors.page_scan import load_page_audit_json, save_page_audit_json, scan_all_pages
from acx_core.extractors.vision_audit import (
    _audit_parse,
    build_book_profile_from_audit,
    build_homogeneous_ranges,
    find_audit_contradictions,
    plan_audit_sheets,
    render_audit_sheet_uri,
    vision_book_audit,
)


def _make_full_image_pdf_page_bytes(color: tuple[int, int, int] = (40, 120, 200), size: tuple[int, int] = (595, 842)) -> bytes:
    img = Image.new("RGB", size, color=color)
    buf = io.BytesIO()
    img.save(buf, format="PDF")
    return buf.getvalue()


class TestPageScan2A:
    def test_scan_pdf_counts_chars_images_scans_and_resumes_from_halfway(self, tmp_path):
        from acx_core.quickstart import ensure_quickstart_sample

        qs_pdf = ensure_quickstart_sample(str(tmp_path / "qs3.pdf"))
        writer = PdfWriter()
        r_qs = PdfReader(qs_pdf)
        for pg in r_qs.pages:
            writer.add_page(pg)
        # Add page 4: full-page raster scan (0 text chars + full-page image)
        r_img = PdfReader(io.BytesIO(_make_full_image_pdf_page_bytes()))
        writer.add_page(r_img.pages[0])

        mixed_pdf = tmp_path / "mixed_4p.pdf"
        with open(mixed_pdf, "wb") as fh:
            writer.write(fh)

        audit_json = tmp_path / "audyt_stron.json"
        seen_cb: list[tuple[int, int]] = []
        rows = scan_all_pages(str(mixed_pdf), progress_cb=lambda i, n: seen_cb.append((i, n)), audit_file=str(audit_json), save_every=2)
        assert len(rows) == 4
        assert seen_cb[-1] == (4, 4)
        # Pages 1..3 have text, page 4 is a raster scan
        assert rows[0]["char_count"] > 20
        assert rows[0]["is_scan"] is False
        assert rows[3]["char_count"] == 0
        assert rows[3]["image_count"] >= 1
        assert rows[3]["image_area_share"] >= 0.70
        assert rows[3]["is_scan"] is True
        assert len(rows[0]["layout_hash"]) == 16

        # Test resume from halfway: keep pages 1 and 2 in audyt_stron.json with a sentinel marker, drop 3 and 4
        saved = load_page_audit_json(str(audit_json))
        saved["pages"]["1"]["_cached_marker"] = True
        saved["pages"]["2"]["_cached_marker"] = True
        saved["pages"].pop("3", None)
        saved["pages"].pop("4", None)
        save_page_audit_json(str(audit_json), saved)

        resumed = scan_all_pages(str(mixed_pdf), audit_file=str(audit_json), save_every=2)
        assert len(resumed) == 4
        assert resumed[0].get("_cached_marker") is True
        assert resumed[1].get("_cached_marker") is True
        assert resumed[3]["is_scan"] is True

    def test_scan_epub_chapters_counts_imgs_tables_and_mathml(self, tmp_path):
        epub_p = tmp_path / "sample.epub"
        with zipfile.ZipFile(epub_p, "w") as zf:
            zf.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="content.opf"/></rootfiles></container>')
            zf.writestr(
                "content.opf",
                '<package><manifest>'
                '<item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
                '<item id="c2" href="ch2.xhtml" media-type="application/xhtml+xml"/>'
                '</manifest><spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>',
            )
            zf.writestr("ch1.xhtml", "<html><body><h1>Intro</h1><p>Plain text chapter with enough words.</p><img src='a.png'/></body></html>")
            zf.writestr(
                "ch2.xhtml",
                "<html><body><table><tr><td>1</td></tr></table><math><mi>x</mi></math><p>∑ x² = 1</p></body></html>",
            )

        audit_json = tmp_path / "epub_audyt.json"
        rows = scan_all_pages(str(epub_p), audit_file=str(audit_json))
        assert len(rows) == 2
        assert rows[0]["image_count"] == 1
        assert rows[0]["table_count"] == 0
        assert rows[1]["table_count"] == 1
        assert rows[1]["has_formula_chars"] is True


class TestFullVisionAuditSheetsAndResume2B:
    def test_plan_audit_sheets_groups_text_6_to_8_and_complex_by_2(self):
        scans = []
        for p in range(1, 23):
            is_comp = p in (1, 2, 3, 4, 9, 10, 15)
            scans.append({
                "page": p,
                "char_count": 1200,
                "image_count": 1 if p in (9, 15) else 0,
                "image_area_share": 0.25 if p in (9, 15) else 0.0,
                "vector_count": 0,
                "is_scan": False,
                "text_density": 22.0,
                "layout_hash": "0f0f0f0f0f0f0f0f",
                "formula_char_count": 4 if p == 10 else 0,
                "has_formula_chars": p == 10,
                "table_count": 0,
            })

        sheets = plan_audit_sheets(scans)
        comp_sheets = [s for s in sheets if s["mode"] == "complex"]
        text_sheets = [s for s in sheets if s["mode"] == "text"]
        assert all(len(s["pages"]) <= 2 for s in comp_sheets)
        assert any(6 <= len(s["pages"]) <= 8 for s in text_sheets)
        covered = sorted(p for s in sheets for p in s["pages"])
        assert covered == list(range(1, 23))

    def test_parse_out_of_order_pages_and_render_mosaic_sheet(self, tmp_path):
        from acx_core.quickstart import ensure_quickstart_sample

        raw = "P12|body|0|0|0|0|1|0\nP5|body|1|0|2|1|1|0\nP9|toc|0|0|0|0|1|0\nKIND|scientific\nNUMBERING|digits"
        parsed = _audit_parse(raw)
        assert parsed is not None
        by_p = {it["p"]: it for it in parsed["pages"]}
        assert set(by_p.keys()) == {5, 9, 12}
        assert by_p[5]["figures"] == 2
        assert by_p[9]["type"] == "toc"

        qs_pdf = ensure_quickstart_sample(str(tmp_path / "qs_mosaic.pdf"))
        doc = pdfium.PdfDocument(qs_pdf)
        try:
            uri = render_audit_sheet_uri(qs_pdf, {"pages": [1, 2, 3], "mode": "text", "cols": 3, "tile_side": 320}, doc=doc)
        finally:
            doc.close()
        assert uri.startswith("data:image/jpeg;base64,")

    def test_full_vision_audit_resumes_from_saved_progress(self, tmp_path):
        from acx_core.quickstart import ensure_quickstart_sample

        qs_pdf = ensure_quickstart_sample(str(tmp_path / "qs_resume.pdf"))
        audit_file = tmp_path / "audyt_stron.json"
        prog_file = tmp_path / "progress.json"

        # Pre-scan and mark pages 1 and 2 already completed in Vision
        scan_all_pages(qs_pdf, audit_file=str(audit_file))
        ad = load_page_audit_json(str(audit_file))
        ad["vision"]["1"] = {"p": 1, "type": "toc", "formulas": False, "tables": False, "figures": 0, "captions": False, "columns": 1, "numbered_lists": False}
        ad["vision"]["2"] = {"p": 2, "type": "body", "formulas": False, "tables": False, "figures": 0, "captions": False, "columns": 1, "numbered_lists": False}
        save_page_audit_json(str(audit_file), ad)

        progress = {"audit_done_pages": [1, 2]}
        called_batches: list[list[int]] = []

        def _fake_caller(_chain, items):
            pgs = [p for p, _ in items]
            called_batches.append(pgs)
            return {
                "_engine": "mock-vision",
                "kind": "nonfiction",
                "chapter_numbering": "digits",
                "pages": [
                    {"p": p, "type": "body", "formulas": False, "tables": False, "figures": 0, "captions": False, "columns": 1, "numbered_lists": False}
                    for p in pgs
                ],
            }

        prof = vision_book_audit(
            qs_pdf,
            3,
            vision_chain=[{"api_url": "http://127.0.0.1:1234/v1", "api_key": "local", "model_id": "qwen/qwen3-vl-4b"}],
            audit_file=str(audit_file),
            progress=progress,
            progress_file=str(prog_file),
            save_progress_fn=lambda pf, d: open(pf, "w", encoding="utf-8").write(json.dumps(d)),
            mode="full",
            call_batch_fn=_fake_caller,
        )
        # Only page 3 was missing!
        assert called_batches == [[3]]
        assert prof["pages_seen"] == [1, 2, 3]
        assert progress["audit_done_pages"] == [1, 2, 3]


class TestContradictionsAndHomogeneousRanges2CD:
    def test_find_audit_contradictions_detects_all_four_cases(self):
        scans = [
            {"page": 1, "char_count": 500, "image_count": 1, "image_area_share": 0.28, "is_scan": False, "has_formula_chars": False, "formula_char_count": 0},
            {"page": 2, "char_count": 0, "image_count": 0, "image_area_share": 0.0, "is_scan": False, "has_formula_chars": False, "formula_char_count": 0},
            {"page": 3, "char_count": 700, "image_count": 0, "image_area_share": 0.0, "is_scan": False, "has_formula_chars": True, "formula_char_count": 5},
            {"page": 4, "char_count": 600, "image_count": 0, "image_area_share": 0.0, "is_scan": False, "has_formula_chars": False, "formula_char_count": 0},
        ]
        vision = {
            1: {"p": 1, "type": "body", "figures": 0, "formulas": False},
            2: {"p": 2, "type": "body", "figures": 0, "formulas": False},
            3: {"p": 3, "type": "body", "figures": 0, "formulas": False},
            # Page 4 missing from vision!
        }
        contras = find_audit_contradictions(scans, vision)
        by_p = {c["page"]: c["reasons"] for c in contras}
        assert "image_over_10pct_but_vision_0_figures" in by_p[1]
        assert "vision_body_on_empty_page" in by_p[2]
        assert "formula_chars_in_text_but_vision_0_formulas" in by_p[3]
        assert "missing_vision" in by_p[4]

    def test_homogeneous_ranges_and_full_profile_keys_compatibility(self):
        scans = []
        vision = {}
        # s. 1-4 front matter (cover, imprint, toc)
        for p, tp in ((1, "cover"), (2, "imprint"), (3, "toc"), (4, "toc")):
            scans.append({"page": p, "char_count": 200, "image_count": 1 if p == 1 else 0, "image_area_share": 0.8 if p == 1 else 0.0, "is_scan": False, "has_formula_chars": False, "table_count": 0})
            vision[p] = {"p": p, "type": tp, "formulas": False, "tables": False, "figures": 1 if p == 1 else 0, "captions": False, "columns": 1, "numbered_lists": False}
        # s. 5-14 plain text
        for p in range(5, 15):
            scans.append({"page": p, "char_count": 1800, "image_count": 0, "image_area_share": 0.0, "is_scan": False, "has_formula_chars": False, "table_count": 0})
            vision[p] = {"p": p, "type": "body", "formulas": False, "tables": False, "figures": 0, "captions": False, "columns": 1, "numbered_lists": False}
        # s. 15-22 formulas and tables
        for p in range(15, 23):
            scans.append({"page": p, "char_count": 1400, "image_count": 0, "image_area_share": 0.0, "is_scan": False, "has_formula_chars": True, "table_count": 1})
            vision[p] = {"p": p, "type": "body", "formulas": True, "tables": True, "figures": 0, "captions": False, "columns": 1, "numbered_lists": True}
        # s. 23-26 index
        for p in range(23, 27):
            scans.append({"page": p, "char_count": 1100, "image_count": 0, "image_area_share": 0.0, "is_scan": False, "has_formula_chars": False, "table_count": 0})
            vision[p] = {"p": p, "type": "index", "formulas": False, "tables": False, "figures": 0, "captions": False, "columns": 2, "numbered_lists": False}

        zakresy = build_homogeneous_ranges(scans, vision)
        kinds_seq = [z["kind"] for z in zakresy]
        assert kinds_seq[0] == "front_matter"
        assert "plain_text" in kinds_seq
        assert "formulas_tables" in kinds_seq
        assert kinds_seq[-1] == "index"

        ft_range = next(z for z in zakresy if z["kind"] == "formulas_tables")
        assert ft_range["scientific"] is True
        assert ft_range["careful_filters"] is True

        prof = build_book_profile_from_audit(
            total_pages=26,
            scan_pages=scans,
            vision_pages=vision,
            kinds=["nonfiction"],
            numbering=["digits"],
            engine="mock-vl",
            audit_mode="full",
        )
        expected_legacy_keys = {
            "version", "engine", "pages_seen", "kind", "has_cover", "imprint_pages",
            "toc_pages", "formula_share", "figures", "captioned_pages", "two_column_pages",
            "numbered_list_pages", "scanned_pages", "body_pages_seen", "chapter_numbering", "notes",
        }
        assert expected_legacy_keys.issubset(set(prof.keys()))
        assert prof["has_cover"] is True
        assert prof["toc_pages"] == [3, 4]
        assert prof["imprint_pages"] == [2]
        assert len(prof["zakresy"]) >= 4
