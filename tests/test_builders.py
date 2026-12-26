import zipfile
from pypdf import PdfWriter

from acx_core.builders import epub_builder, html_builder, pdf_builder, toc_builder


class TestHtmlAndEpubBuilders:
    def test_colophon_glossary_and_fingerprint(self):
        col = html_builder.build_colophon_html("pl")
        assert "colophon-box" in col
        assert "Aquarius Codex Pro" in col

        app_html, app_title = html_builder.build_glossary_appendix_html(
            {"enthalpy": "entalpia", "catalyst": "katalizator"}, "pl", has_existing_index=False
        )
        assert "entalpia" in app_html and "katalizator" in app_html
        assert "Glosariusz" in app_title

        long_p = "<p>To jest wystarczająco długi akapit testowy, aby przekroczyć próg czterdziestu znaków.</p>"
        fp_sections = html_builder.inject_zero_width_fingerprint([long_p * 3], tag="TEST-TAG")
        assert "\u200b" in fp_sections[0] or "\u200c" in fp_sections[0]

    def test_convert_chem_mhchem(self):
        out = html_builder._convert_chem_mhchem("H2O -> H+ + OH-")
        assert r"\rightarrow" in out
        assert "_{2}" in out

    def test_export_html_to_epub_smoke(self, tmp_path):
        epub_out = tmp_path / "book.epub"
        sections = [
            '<section id="chunk-1"><h1 id="toc-ch-1">Rozdział 1</h1><p>Pierwszy akapit książki testowej.</p></section>',
            '<section id="chunk-2"><h1 id="toc-ch-2">Rozdział 2</h1><p>Drugi akapit książki testowej.</p></section>',
        ]
        ok = epub_builder.export_html_to_epub(
            epub_path=str(epub_out),
            book_title="Książka testowa",
            target_lang="pl",
            toc_heading="Spis treści",
            has_cover=False,
            cover_png="",
            chunk_sections=sections,
            images_dir=str(tmp_path),
            rel_folder_name="book",
            toc_meta=[(1, "Rozdział 1", "toc-ch-1"), (1, "Rozdział 2", "toc-ch-2")],
        )
        assert ok is True
        assert epub_out.is_file()
        with zipfile.ZipFile(epub_out, "r") as zf:
            names = zf.namelist()
            assert "mimetype" in names
            assert any(n.endswith(".opf") for n in names)
            assert any(n.endswith(".xhtml") for n in names)

    def test_epub_sanitizes_control_chars_comments_and_invalid_attrs_to_valid_xml(self, tmp_path):
        import xml.parsers.expat as expat

        epub_out = tmp_path / "tricky.epub"
        sections = [
            (
                '<section id="chunk-1">'
                '<h1 id="toc-ch-1">Rozdział 1</h1>'
                "<!-- zły -- komentarz -- z OCR -->"
                '<p a"b="1" 1bad="2" class="ok" xml:lang="pl">Tekst\x0b z kontrolnym\x00 znakiem &amp; cytat.</p>'
                "</section>"
            ),
        ]
        ok = epub_builder.export_html_to_epub(
            epub_path=str(epub_out),
            book_title="Test XML",
            target_lang="pl",
            toc_heading="Spis treści",
            has_cover=False,
            cover_png="",
            chunk_sections=sections,
            images_dir=str(tmp_path),
            rel_folder_name="book",
            toc_meta=[(1, "Rozdział 1", "toc-ch-1")],
        )
        assert ok is True
        with zipfile.ZipFile(epub_out, "r") as zf:
            xhtml_files = [n for n in zf.namelist() if n.endswith(".xhtml")]
            assert xhtml_files
            for name in xhtml_files:
                data = zf.read(name)
                parser = expat.ParserCreate()
                parser.Parse(data, True)
            body = zf.read("OEBPS/content.xhtml").decode("utf-8")
            assert 'class="ok"' in body
            assert 'xml:lang="pl"' in body
            assert "\x0b" not in body and "\x00" not in body
            assert "Tekst z kontrolnym znakiem &amp; cytat." in body

    def test_epub_aborted_export_keeps_existing_file_intact(self, tmp_path, monkeypatch):
        epub_out = tmp_path / "existing.epub"
        epub_out.write_bytes(b"PREVIOUS_VALID_EPUB_BYTES")

        orig_writestr = zipfile.ZipFile.writestr
        calls = {"n": 0}

        def fail_midway(self, zinfo_or_arcname, data, *args, **kwargs):
            calls["n"] += 1
            if calls["n"] >= 3:
                raise OSError("Simulated disk full during EPUB export")
            return orig_writestr(self, zinfo_or_arcname, data, *args, **kwargs)

        monkeypatch.setattr(zipfile.ZipFile, "writestr", fail_midway)

        ok = epub_builder.export_html_to_epub(
            epub_path=str(epub_out),
            book_title="Nowa wersja",
            target_lang="pl",
            toc_heading="Spis treści",
            has_cover=False,
            cover_png="",
            chunk_sections=['<section id="c1"><p>Treść</p></section>'],
            images_dir=str(tmp_path),
            rel_folder_name="book",
            toc_meta=[],
        )
        assert ok is False
        assert epub_out.read_bytes() == b"PREVIOUS_VALID_EPUB_BYTES"


class TestPdfAndTocBuilders:
    def test_is_aquarius_output_pdf(self, tmp_path):
        plain = tmp_path / "plain.pdf"
        w = PdfWriter()
        w.add_blank_page(300, 400)
        with open(plain, "wb") as fh:
            w.write(fh)
        assert pdf_builder.is_aquarius_output_pdf(str(plain)) is False

        signed = tmp_path / "signed.pdf"
        w2 = PdfWriter()
        w2.add_blank_page(300, 400)
        w2.add_metadata({"/Creator": "Aquarius Codex Pro"})
        with open(signed, "wb") as fh:
            w2.write(fh)
        assert pdf_builder.is_aquarius_output_pdf(str(signed)) is True

    def test_build_html_toc_links_chapters(self):
        toc_html = toc_builder._render_toc_nav_html(
            [(1, "1. Wstęp", "toc-ch-1"), (2, "1.1. Cel", "toc-ch-2")],
            "Spis treści",
        )
        assert 'href="#toc-ch-1"' in toc_html
        assert 'href="#toc-ch-2"' in toc_html
        assert "Spis treści" in toc_html
