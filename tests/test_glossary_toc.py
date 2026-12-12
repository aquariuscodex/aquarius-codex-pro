import json

import aquarius_translator as at


class TestGlossaryPriority:
    def test_parse_4col_txt_line(self):
        parsed = at._parse_glossary_txt_line("quantum leap = skok kwantowy => przeskok kwantowy | AI: skok")
        assert parsed is not None
        assert parsed["original"] == "quantum leap"
        assert parsed["translation"] == "skok kwantowy"
        assert parsed["human_edit"] == "przeskok kwantowy"
        assert parsed["ai_edit"] == "skok"

    def test_load_glossary_dict_respects_priority_col3_over_col4_over_col2(self, tmp_path):
        glossary_file = tmp_path / "book_glossary.json"
        entries = [
            {
                "original": "hydrogen bond",
                "translation": "wiązanie wodorowe (draft)",
                "human_edit": "wiązanie wodorowe",
                "ai_edit": "mostek wodorowy",
            },
            {
                "original": "valence shell",
                "translation": "powłoka walencyjna (draft)",
                "human_edit": "",
                "ai_edit": "powłoka walencyjna",
            },
            {
                "original": "molar mass",
                "translation": "masa molowa",
                "human_edit": "",
                "ai_edit": "",
            },
        ]
        glossary_file.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")

        mapping = at.load_glossary_dict(str(glossary_file))
        assert mapping["hydrogen bond"] == "wiązanie wodorowe"
        assert mapping["valence shell"] == "powłoka walencyjna"
        assert mapping["molar mass"] == "masa molowa"


class TestTocNumberingAndFallback:
    def test_roman_chapters_do_not_get_double_numbering(self):
        toc = [
            [1, "I. Skandal w Bohemii", 5, "I. A Scandal in Bohemia"],
            [1, "II. Związek Rudowłosych", 25, "II. The Red-Headed League"],
            [1, "III. Sprawa tożsamości", 48, "III. A Case of Identity"],
        ]
        res = at.apply_toc_numbering(toc)
        titles = [row[1] for row in res]
        assert titles[0] == "I. Skandal w Bohemii"
        assert titles[1] == "II. Związek Rudowłosych"
        assert not titles[0].startswith("1. I.")
        assert not titles[1].startswith("2. II.")

    def test_front_matter_stays_unnumbered_while_chapters_start_at_one(self):
        toc = [
            [1, "Przedmowa", 2, "Preface"],
            [1, "Wstęp", 4, "Introduction"],
            [1, "Podstawy chemii", 10, "Foundations of Chemistry"],
            [1, "Budowa atomu", 30, "Atomic Structure"],
        ]
        res = at.apply_toc_numbering(toc)
        titles = [row[1] for row in res]
        assert titles[0] == "Przedmowa"
        assert titles[1] == "Wstęp"
        assert titles[2].startswith("1. ")
        assert titles[3].startswith("2. ")

    def test_build_fallback_toc_from_html_extracts_headings(self):
        sections = [
            "<section><h1>Wprowadzenie do fizyki</h1><p>Treść pierwszego rozdziału książki naukowej.</p></section>",
            "<section><h1>Dynamika i zasady Newtona</h1><p>Treść drugiego rozdziału książki naukowej.</p></section>",
        ]
        updated_parts, toc_html, toc_meta = at.build_fallback_toc_from_html(sections, "Spis treści")
        assert len(updated_parts) == 2
        assert len(toc_meta) >= 2
        assert "Wprowadzenie do fizyki" in toc_html
        assert "Dynamika i zasady Newtona" in toc_html
