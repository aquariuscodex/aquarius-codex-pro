"""Tests for Director book stage plan generator & stage_prepare integration (Podetapy 3A & 3B)."""

from __future__ import annotations

from acx_core.shared.book_plan import (
    build_book_plan,
    get_chunk_translator_notes,
    get_translation_stages,
    load_book_plan_pair,
    load_plan_md,
    save_book_plan_pair,
    update_stage_status,
    write_plan_md,
)


class TestBookPlanGenerator3A:
    def test_three_chapters_produce_2a_2b_2c_with_homogeneous_recipes_and_notes(self):
        profile = {
            "kind": "nonfiction",
            "has_cover": True,
            "formula_share": 0.30,
            "figures": 5,
            "pages_seen": list(range(1, 32)),
            "accepted": ["careful_filters", "translate_image_labels"],
        }
        page_audit = {
            "zakresy": [
                {"start_page": 2, "end_page": 11, "kind": "plain_text", "description": "tekst", "formulas_pages": 0, "tables_pages": 0, "figures": 0, "scanned_pages": 0, "scientific": False, "careful_filters": False},
                {"start_page": 12, "end_page": 21, "kind": "formulas_tables", "description": "tabele i wzory", "formulas_pages": 8, "tables_pages": 5, "figures": 0, "scanned_pages": 0, "scientific": True, "careful_filters": True},
                {"start_page": 22, "end_page": 31, "kind": "illustrated_text", "description": "tekst z ilustracjami", "formulas_pages": 0, "tables_pages": 0, "figures": 5, "scanned_pages": 0, "scientific": False, "careful_filters": False},
            ],
        }
        toc = [
            (1, "Rozdział 1. Wprowadzenie", 2, "Chapter 1"),
            (1, "Rozdział 2. Równania i tabele", 12, "Chapter 2"),
            (1, "Rozdział 3. Schematy aparatury", 22, "Chapter 3"),
        ]
        cpr = {
            1: (2, 6),
            2: (7, 11),
            3: (12, 16),
            4: (17, 21),
            5: (22, 26),
            6: (27, 31),
        }
        images_audit = {
            "total": 5,
            "to_translate": 4,
            "to_skip": 1,
            "skip_reasons": {"zdjęcie bez napisów": 1},
        }

        plan = build_book_plan(
            book_profile=profile,
            page_audit=page_audit,
            recs=["careful_filters", "translate_image_labels"],
            toc_meta=toc,
            chunk_page_ranges=cpr,
            images_audit=images_audit,
            book_title="Podręcznik Testowy",
        )

        ids = [s["id"] for s in plan["stages"]]
        assert ids == ["0", "1", "2A", "2B", "2C", "3", "4", "5"]

        tr_stages = get_translation_stages(plan)
        assert [s["id"] for s in tr_stages] == ["2A", "2B", "2C"]
        assert tr_stages[0]["chunks"] == [1, 2]
        assert tr_stages[1]["chunks"] == [3, 4]
        assert tr_stages[2]["chunks"] == [5, 6]

        # 2B overlaps formulas_tables -> scientific recipe & cell warning note <= 300 chars
        assert tr_stages[1]["recipe"]["scientific"] is True
        assert "nie łącz komórek" in tr_stages[1]["translator_note"]
        assert all(len(s["translator_note"]) <= 300 for s in tr_stages)

        # Stage 3 summarizes AIOCR audit_images
        st3 = next(s for s in plan["stages"] if s["id"] == "3")
        assert st3["skipped"] is False
        assert "do tłumaczenia: 4" in st3["recipe_text"]
        assert "zdjęcie bez napisów: 1" in st3["recipe_text"]

        notes_map = get_chunk_translator_notes(plan)
        assert set(notes_map.keys()) == {1, 2, 3, 4, 5, 6}
        assert "nie łącz komórek" in notes_map[3]

    def test_book_without_images_marks_stage_3_skipped_and_md_roundtrip_preserves_statuses(self, tmp_path):
        profile = {"kind": "fiction", "figures": 0, "pages_seen": list(range(1, 16))}
        cpr = {1: (1, 5), 2: (6, 10), 3: (11, 15)}

        plan = build_book_plan(
            book_profile=profile,
            page_audit={"zakresy": []},
            recs=[],
            toc_meta=[],
            chunk_page_ranges=cpr,
            book_title="Powieść Bez Obrazków",
        )

        st3 = next(s for s in plan["stages"] if s["id"] == "3")
        assert st3["skipped"] is True
        assert st3["status"] == "x"
        assert "pominięty" in st3["title"].lower()
        assert "pominięty" in st3["recipe_text"].lower()

        # Mutate statuses to test syringe MD read/write round-trip
        update_stage_status(plan, "1", "x", result_line="gotowe")
        update_stage_status(plan, "2A", ">", result_line="w toku")
        md_file = tmp_path / "plan_ksiazki_etapy.md"
        write_plan_md(plan, str(md_file))

        md_txt = md_file.read_text(encoding="utf-8")
        assert "## [x] 0 | wysoka |" in md_txt
        assert "## [x] 1 | wysoka |" in md_txt
        assert "## [>] 2A | wysoka |" in md_txt
        assert "\r\n" not in md_txt

        loaded = load_plan_md(str(md_file))
        by_id = {s["id"]: s for s in loaded["stages"]}
        assert by_id["0"]["status"] == "x"
        assert by_id["1"]["status"] == "x"
        assert by_id["2A"]["status"] == ">"
        assert by_id["2A"]["chunks"] == [1, 2, 3]
        assert by_id["3"]["skipped"] is True


class TestPlanResumePersistence3B:
    def test_resume_loads_existing_plan_without_overwriting_statuses(self, tmp_path):
        md_path = str(tmp_path / "plan_ksiazki_etapy.md")
        js_path = str(tmp_path / "plan_ksiazki.json")

        plan = build_book_plan(
            book_profile={"kind": "manual", "figures": 2, "pages_seen": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]},
            page_audit={"zakresy": []},
            recs=["careful_filters"],
            toc_meta=[(1, "Część I", 1, "Part I"), (1, "Część II", 6, "Part II")],
            chunk_page_ranges={1: (1, 5), 2: (6, 10)},
            book_title="Instrukcja",
        )
        update_stage_status(plan, "1", "x", result_line="spis ok")
        update_stage_status(plan, "2A", "x", result_line="ocena 92/100")
        update_stage_status(plan, "2B", ">", result_line="w trakcie")
        save_book_plan_pair(plan, md_path, js_path)

        # Simulate manual/Alex syringe edit on disk changing 2B to [!]
        raw_md = (tmp_path / "plan_ksiazki_etapy.md").read_text(encoding="utf-8")
        (tmp_path / "plan_ksiazki_etapy.md").write_text(
            raw_md.replace("## [>] 2B |", "## [!] 2B |"),
            encoding="utf-8",
        )

        resumed = load_book_plan_pair(md_path, js_path)
        assert resumed is not None
        by_id = {s["id"]: s for s in resumed["stages"]}
        assert by_id["2A"]["status"] == "x"
        assert by_id["2A"]["result_line"] == "ocena 92/100"
        assert by_id["2B"]["status"] == "!"
