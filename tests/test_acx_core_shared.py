import subprocess
import sys

import aquarius_translator as at
import analiza_backup as ab
from acx_core.config import AuditReport, BookProfile, ChunkArtifact, EngineSpec
from acx_core.shared import glossary, html_utils, lang_detect, latex, sqlite_store
from acx_core.state import (
    compute_file_fingerprint,
    find_chunk_html,
    load_progress,
    save_progress,
    validate_source_file_lock,
)


class TestZeroDuplicationBetweenTranslatorAndAnalyzer:
    def test_shared_functions_are_exact_same_objects(self):
        assert at.latex_to_unicode is ab.latex_to_unicode is latex.latex_to_unicode
        assert at.latex_to_readable_html is ab.latex_to_readable_html is latex.latex_to_readable_html
        assert at.get_script_profile is ab.get_script_profile is lang_detect.get_script_profile
        assert at.detect_dominant_script is ab.detect_dominant_script is lang_detect.detect_dominant_script
        assert at.detect_text_script_share is ab.detect_text_script_share is lang_detect.detect_text_script_share
        assert at.get_length_thresholds is ab.get_length_thresholds is lang_detect.get_length_thresholds
        assert at._parse_json_glossary_file is ab._parse_glossary_json_file is glossary._parse_json_glossary_file
        assert at.TerminologyVersionStore is sqlite_store.TerminologyVersionStore
        assert ab.audit_sqlite_versions is sqlite_store.audit_sqlite_versions
        assert at.load_progress is load_progress
        assert at.save_progress is save_progress

    def test_acx_core_has_zero_webview_dependency(self):
        code = (
            "import sys; "
            "import acx_core.config, acx_core.state, acx_core.shared.latex, "
            "acx_core.shared.html_utils, acx_core.shared.lang_detect, "
            "acx_core.shared.glossary, acx_core.shared.sqlite_store; "
            "assert 'webview' not in sys.modules"
        )
        res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
        assert res.returncode == 0, res.stderr


class TestSharedHtmlUtils:
    def test_extract_visible_body_soup_strips_chrome_and_styles(self):
        raw = (
            "<html><head><style>body{color:red}</style></head><body>"
            '<div class="acx-reader-bar">Menu</div>'
            "<script>alert(1)</script>"
            "<p>Widoczny tekst\u200b z wzorem $\\frac{1}{2}$.</p>"
            "</body></html>"
        )
        soup = html_utils.extract_visible_body_soup(raw)
        p = soup.find("p")
        assert p is not None
        assert "Menu" not in soup.get_text()
        assert "alert" not in soup.get_text()
        assert html_utils._vis_text(p) == "Widoczny tekst z wzorem 1/2."

    def test_extract_visible_body_text_unwraps_json_leak_with_latex(self):
        raw = r'<body><p>[{"id": 1, "output": "Wzór $\text{H}_2\text{O}$ i $\frac{1}{2}$"}]</p></body>'
        soup = html_utils.extract_visible_body_soup(raw)
        txt = html_utils.extract_visible_body_text(soup)
        assert r"\text{H}_2\text{O}" in txt
        assert r"\frac{1}{2}" in txt


class TestSharedLangDetect:
    def test_profiles_and_thresholds_for_cjk_rtl_thai_and_latin(self):
        assert lang_detect.get_script_profile("zh-CN")["is_cjk"] is True
        assert lang_detect.get_script_profile("ar")["is_rtl"] is True
        assert lang_detect.get_script_profile("th")["script"] == "thai"
        assert lang_detect.get_script_profile("hi")["script"] == "devanagari"
        assert lang_detect.get_script_profile("pl")["script"] == "latin"

        assert lang_detect.detect_dominant_script("这是一个用于测试中文脚本检测的长句子。") == "cjk"
        assert lang_detect.detect_dominant_script("Это тестовый русский текст для проверки кириллицы.") == "cyrillic"
        assert lang_detect.detect_dominant_script("هذا نص عربي لاختبار اكتشاف الكتابة العربية.") == "arabic"

        thr_cjk = lang_detect.get_length_thresholds("English source text " * 20, "zh", 400)
        assert thr_cjk["crit_min"] < 0.20
        assert "sse_mult" in thr_cjk

        assert lang_detect.detect_target_lang_from_folder("HY_Chemistry_PL") == "pl"
        assert lang_detect.detect_target_lang_from_folder("LO_Physics_ZH") == "zh"


class TestSharedGlossaryAndSqlite:
    def test_ai_update_never_overwrites_human_edit(self, tmp_path):
        g_txt = tmp_path / "book_glossary.txt"
        glossary.save_glossary_entries(
            str(g_txt),
            [
                {"original": "enthalpy", "translation": "entalpia (draft)", "human_edit": "entalpia", "ai_edit": ""},
                {"original": "entropy", "translation": "entropia", "human_edit": "", "ai_edit": ""},
            ],
        )
        changed = glossary.merge_ai_glossary_updates(
            str(g_txt),
            {"enthalpy": "ciepło reakcji", "catalyst": "katalizator"},
        )
        assert ("catalyst", "katalizator") in changed
        assert all(k != "enthalpy" for k, _ in changed)

        active = glossary.load_glossary_dict(str(g_txt))
        assert active["enthalpy"] == "entalpia"
        assert active["catalyst"] == "katalizator"

        entries, used = glossary.load_book_glossary_entries(str(tmp_path))
        assert len(entries) == 3
        assert any(fn.endswith("_glossary.json") for fn in used)

    def test_sqlite_store_records_and_audits_outdated_chunks(self, tmp_path):
        db_path = tmp_path / "book_terminology_history.sqlite"
        store = sqlite_store.TerminologyVersionStore(str(db_path))

        entries_v1 = [{"original": "atom", "translation": "atom", "human_edit": "", "ai_edit": ""}]
        h1 = glossary.compute_glossary_hash(entries_v1)
        entries_v2 = entries_v1 + [{"original": "ion", "translation": "jon", "human_edit": "", "ai_edit": ""}]
        h2 = glossary.compute_glossary_hash(entries_v2)

        store.record(1, "draft", "deepseek-flash", {"bundle_version": "v1", "glossary_hash": h1, "rules_hash": "r1", "prompt_hash": "p1", "glossary_dict": {"atom": "atom"}})
        store.record(2, "draft", "deepseek-flash", {"bundle_version": "v2", "glossary_hash": h2, "rules_hash": "r1", "prompt_hash": "p1", "glossary_dict": {"atom": "atom", "ion": "jon"}})

        outdated = store.find_outdated_chunks({"glossary_hash": h2, "rules_hash": "r1"})
        assert [c["chunk_idx"] for c in outdated] == [1]

        audit = sqlite_store.audit_sqlite_versions(str(tmp_path), entries_v2)
        assert audit["has_db"] is True
        assert audit["tracked_chunks"] == 2
        assert audit["outdated_chunks"] == [1]


class TestConfigAndState:
    def test_dataclasses_roundtrip(self):
        eng = EngineSpec.from_dict({"name": "deepseek", "model": "deepseek-flash", "custom_flag": True})
        assert eng.model == "deepseek-flash"
        assert eng.extra["custom_flag"] is True

        prof = BookProfile.from_dict({"book_type": "science", "has_formulas": True, "unknown_key": 123})
        assert prof.book_type == "science"
        assert prof.has_formulas is True
        assert prof.to_dict()["book_type"] == "science"

        art = ChunkArtifact(chunk_idx=1, page_start=1, page_end=5)
        rep = AuditReport(book_name="Chemistry", score=95, chunk_count=3)
        assert art.chunk_idx == 1 and rep.score == 95

    def test_atomic_progress_and_source_file_lock(self, tmp_path):
        src1 = tmp_path / "book_a.pdf"
        src2 = tmp_path / "book_b.pdf"
        src1.write_bytes(b"%PDF-1.7 book A content")
        src2.write_bytes(b"%PDF-1.7 book B different content")

        fp1 = compute_file_fingerprint(str(src1))
        prog_path = tmp_path / "progress.json"
        save_progress(str(prog_path), {"completed": {"1": "c1.html"}, "failed": [], "source_fingerprint": fp1, "source_filename": "book_a.pdf"})

        loaded = load_progress(str(prog_path))
        assert loaded["completed"]["1"] == "c1.html"

        ok_same, msg_same = validate_source_file_lock(loaded, str(src1))
        assert ok_same is True and msg_same == ""

        ok_diff, msg_diff = validate_source_file_lock(loaded, str(src2))
        assert ok_diff is False and "book_a.pdf" in msg_diff

        chunk_file = tmp_path / "book_PL_chunk_1_final.html"
        chunk_file.write_text("<p>ok</p>", encoding="utf-8")
        assert find_chunk_html(str(tmp_path), "book_PL_chunk_1") == str(chunk_file)
