"""Built-in 3-page Quick Start sample PDF generator (zero external dependencies)."""

from __future__ import annotations

import os
from acx_core.paths import APP_DIR

DEFAULT_QUICKSTART_PDF = os.path.join(APP_DIR, "samples", "quickstart_sample_3p.pdf")


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_page_stream(lines: list[tuple[int, int, int, str]]) -> bytes:
    """Build a valid PDF content stream using standard Type1 Helvetica (y from bottom)."""
    cmds = ["BT"]
    for font_size, x, y, txt in lines:
        cmds.append(f"/F1 {font_size} Tf")
        cmds.append(f"1 0 0 1 {x} {y} Tm")
        cmds.append(f"({_pdf_escape(txt)}) Tj")
    cmds.append("ET")
    return ("\n".join(cmds) + "\n").encode("latin-1", errors="replace")


def _write_minimal_pdf(pages_streams: list[bytes], out_path: str) -> None:
    """Writes a clean, standards-compliant multi-page PDF 1.4 file with Helvetica font."""
    objects: list[bytes] = []

    def add_obj(body: bytes) -> int:
        objects.append(body)
        return len(objects)

    font_id = add_obj(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    page_ids: list[int] = []
    # Reserve Pages object placeholder at index 2 (obj_id = 2)
    pages_id = add_obj(b"")

    for stream in pages_streams:
        content_body = (
            f"<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"endstream"
        )
        content_id = add_obj(content_body)
        page_body = (
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("ascii")
        page_ids.append(add_obj(page_body))

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objects[pages_id - 1] = f"<< /Type /Pages /Count {len(page_ids)} /Kids [{kids}] >>".encode("ascii")
    catalog_id = add_obj(f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii"))

    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = [0]
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{idx} 0 obj\n".encode("ascii"))
        buf.extend(body)
        buf.extend(b"\nendobj\n")

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root {catalog_id} 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as fh:
        fh.write(buf)


def ensure_quickstart_sample(out_path: str | None = None) -> str:
    """Ensures the built-in 3-page Quick Start PDF sample exists and returns its absolute path."""
    target = os.path.abspath(out_path or DEFAULT_QUICKSTART_PDF)
    if os.path.isfile(target) and os.path.getsize(target) > 500:
        return target

    page1 = _build_page_stream([
        (22, 72, 740, "Aquarius Codex PRO v2.0"),
        (16, 72, 708, "Quick Start Sample Book (3 Pages)"),
        (11, 72, 665, "This built-in sample lets you test the full translation pipeline"),
        (11, 72, 648, "in under two minutes: text layout, terminology, formulas, and output"),
        (11, 72, 631, "export to HTML, EPUB 3, and PDF with clickable bookmarks."),
        (14, 72, 575, "Table of Contents"),
        (11, 72, 550, "Chapter 1. Principles of Thermal Energy .......................... 2"),
        (11, 72, 532, "Chapter 2. Mass-Energy Equivalence and Practice .................. 3"),
    ])

    page2 = _build_page_stream([
        (16, 72, 760, "Chapter 1. Principles of Thermal Energy"),
        (11, 72, 725, "Thermodynamics studies how heat and work transform energy inside"),
        (11, 72, 708, "physical and chemical systems. When water absorbs thermal energy,"),
        (11, 72, 691, "its molecules move faster and temperature rises proportionally."),
        (11, 72, 660, "Key laboratory measurements use standard SI units:"),
        (11, 88, 638, "1. Sample mass: 250 g (0.25 kg) of distilled water."),
        (11, 88, 621, "2. Initial temperature: 20 C at atmospheric pressure 101 kPa."),
        (11, 88, 604, "3. Specific heat capacity: 4.184 J/(g K) under constant pressure."),
        (11, 72, 570, "Consistent terminology across chapters prevents confusion between"),
        (11, 72, 553, "enthalpy, entropy, and internal energy in scientific textbooks."),
    ])

    page3 = _build_page_stream([
        (16, 72, 760, "Chapter 2. Mass-Energy Equivalence and Practice"),
        (11, 72, 725, "In modern physics, mass and energy are linked by the famous"),
        (11, 72, 708, "relation E = m * c^2, where c is the speed of light in vacuum."),
        (11, 72, 675, "Practical verification steps for your first translation run:"),
        (11, 88, 653, "1. Click Start Translation to process all three pages."),
        (11, 88, 636, "2. Inspect the generated HTML, EPUB 3, and PDF files in pdf_out."),
        (11, 88, 619, "3. Verify that chapter headings match the clickable Table of Contents."),
        (11, 72, 580, "Thank you for trying Aquarius Codex PRO v2.0!"),
    ])

    _write_minimal_pdf([page1, page2, page3], target)
    return target
