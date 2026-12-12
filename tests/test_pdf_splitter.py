import os
import pytest
from pypdf import PdfReader, PdfWriter

import aquarius_translator as at


K7_SAMPLE_PDF = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "TEST",
    "paczki_testowe",
    "_probki_bazowe",
    "K7_chemistry-2e_-_WEB_15str.pdf",
)


def test_write_clean_pdf_slice_synthetic(tmp_path):
    src = tmp_path / "src.pdf"
    w = PdfWriter()
    for _ in range(6):
        w.add_blank_page(width=400, height=600)
    with open(src, "wb") as fh:
        w.write(fh)

    reader = PdfReader(str(src))
    out = tmp_path / "slice.pdf"
    at.write_clean_pdf_slice(reader, [1, 2, 4], str(out))

    sliced = PdfReader(str(out))
    assert len(sliced.pages) == 3
    assert out.stat().st_size > 0


@pytest.mark.skipif(not os.path.isfile(K7_SAMPLE_PDF), reason="K7 chemistry sample PDF not present")
def test_write_clean_pdf_slice_eliminates_60mb_bloat_on_k7_chemistry(tmp_path):
    reader = PdfReader(K7_SAMPLE_PDF)
    assert len(reader.pages) >= 15

    # Pages 11-15 (0-based 10..14) previously bloated to 57.88 MB per 5-page chunk
    indices = [10, 11, 12, 13, 14]
    had_annots_before = ["/Annots" in reader.pages[i] for i in indices]
    orig_text_lens = [len(reader.pages[i].extract_text() or "") for i in indices]
    orig_img_counts = [len(list(reader.pages[i].images)) for i in indices]

    out_pdf = tmp_path / "k7_chunk_3.pdf"
    at.write_clean_pdf_slice(reader, indices, str(out_pdf))

    size_mb = out_pdf.stat().st_size / (1024 * 1024)
    assert size_mb < 4.0, f"5-page chunk should be < 4 MB, got {size_mb:.2f} MB"

    sliced = PdfReader(str(out_pdf))
    assert len(sliced.pages) == 5
    assert [len(pg.extract_text() or "") for pg in sliced.pages] == orig_text_lens
    assert [len(list(pg.images)) for pg in sliced.pages] == orig_img_counts

    # Source reader pages must stay unmutated after slicing
    assert ["/Annots" in reader.pages[i] for i in indices] == had_annots_before
