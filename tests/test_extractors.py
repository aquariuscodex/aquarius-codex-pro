from bs4 import BeautifulSoup
from pypdf import PdfReader, PdfWriter

from acx_core.extractors import epub_reader, media_extractor, pdf_splitter, pypdf_fallback, vision_audit


class TestPdfPageCacheAndSplitter:
    def test_page_hash_and_cache_roundtrip(self, tmp_path):
        pdf_path = tmp_path / "sample.pdf"
        w = PdfWriter()
        w.add_blank_page(width=400, height=600)
        with open(pdf_path, "wb") as fh:
            w.write(fh)

        r = PdfReader(str(pdf_path))
        h = pdf_splitter.compute_pdf_page_hash(r.pages[0])
        assert len(h) == 24
        assert pdf_splitter.load_page_cache(h, kind="docling", base_dir=str(tmp_path)) is None

        pdf_splitter.save_page_cache(h, {"md": "# Chapter 1", "pics": []}, kind="docling", base_dir=str(tmp_path))
        loaded = pdf_splitter.load_page_cache(h, kind="docling", base_dir=str(tmp_path))
        assert loaded == {"md": "# Chapter 1", "pics": []}


class TestPypdfScriptsAndEpubHelpers:
    def test_restore_scripts_in_text(self):
        out, n = pypdf_fallback.restore_scripts_in_text(
            "Konfiguracja 1s22s22p6 oraz woda H2O w 2026 roku.",
            {"1s22s22p6": "1s²2s²2p⁶", "H2O": "H₂O", "2026": "²⁰²⁶"},
        )
        assert n == 2
        assert "1s²2s²2p⁶" in out and "H₂O" in out
        assert "2026" in out

    def test_epub_normalize_footnotes(self):
        soup = BeautifulSoup(
            '<body><p>Zdanie z przypisem <a href="#fn1" class="noteref">[1]</a>.</p>'
            '<p>1 () [Treść przypisu. <a href="#back">return</a>]</p></body>',
            "html.parser",
        )
        changed = epub_reader._epub_normalize_footnotes(soup.body)
        assert changed >= 2
        txt = soup.get_text(" ", strip=True)
        assert "¹" in txt
        assert "return" not in txt


class TestVisionAuditAndLoops:
    def test_audit_parse_plain_lines(self):
        raw = "P1|cover|0|0|1|0|1|0\nP2|toc|0|0|0|0|1|0\nP3|body|1|1|2|1|1|0\nKIND|scientific\nNUMBERING|digits"
        data = vision_audit._audit_parse(raw)
        assert data is not None
        assert data["kind"] == "scientific"
        assert data["chapter_numbering"] == "digits"
        assert len(data["pages"]) == 3
        assert data["pages"][2]["formulas"] is True

    def test_vision_strip_structure_arrays_and_collapse_loops(self):
        md_struct = (
            "Woda to $\\text{H}_2\\text{O}$.\n\n"
            "$$\\begin{array}{ccc} \\text{H} & | & \\text{H} \\\\ \\text{C} & - & \\text{C} \\\\ \\text{H} & | & \\text{H} \\end{array}$$\n\n"
            "Dalszy tekst."
        )
        cleaned, removed = vision_audit._vision_strip_structure_arrays(md_struct)
        assert removed == 1
        assert r"\text{H}_2\text{O}" in cleaned
        assert r"\begin{array}" not in cleaned

        loop_md = "\n".join(["To jest zapętlona linia modelu Vision podczas odczytu."] * 8)
        collapsed, n_rem = vision_audit._vision_collapse_loops(loop_md)
        assert n_rem >= 6
        assert collapsed.count("zapętlona linia") == 1

    def test_vision_engine_filtering(self):
        assert media_extractor._is_likely_vision_engine(
            {"api_url": "https://api.deepseek.com/v1", "api_key": "sk-123456", "model_id": "deepseek-flash"}
        ) is False
        assert media_extractor._is_likely_vision_engine(
            {"api_url": "http://127.0.0.1:1234/v1", "api_key": "local", "model_id": "gemma-4-12b"}
        ) is True
