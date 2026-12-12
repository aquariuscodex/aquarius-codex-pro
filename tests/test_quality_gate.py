from bs4 import BeautifulSoup

import aquarius_translator as at


class TestQualityGateDuplicates:
    def test_detects_real_multi_paragraph_duplicate(self):
        para1 = (
            "<p>Woda w stanie ciekłym tworzy sieć wiązań wodorowych, które nadają jej wysoką "
            "temperaturę wrzenia oraz wyjątkowe właściwości rozpuszczalnika polarnego.</p>"
        )
        para2 = (
            "<p>Energia kinetyczna cząsteczek rośnie wraz z temperaturą układu, co powoduje "
            "stopniowe zrywanie oddziaływań międzycząsteczkowych podczas parowania.</p>"
        )
        para3 = (
            "<p>Ciśnienie pary nasyconej zależy wykładniczo od temperatury bezwzględnej zgodnie "
            "z równaniem Clausiusa-Clapeyrona dla przemian fazowych.</p>"
        )
        html = f"<div>{para1}{para2}{para3}{para1}{para2}{para3}</div>"
        soup = BeautifulSoup(html, "html.parser")
        dup_paras, max_block, dup_headings = at._qg_detect_duplicate_blocks(soup)
        assert dup_paras >= 3
        assert max_block >= 3
        assert dup_headings == 0

    def test_ignores_latex_formulas_and_distinct_list_items(self):
        html = """
        <div>
          <p>$$\\frac{dy}{dx} = 3x^{2} + 2x + 1$$</p>
          <p>$$\\frac{dy}{dx} = 3x^{2} + 2x + 5$$</p>
          <p>— Lokalizacji jednostek wroga na północnym skrzydle mapy.</p>
          <p>— Lokalizacji jednostek własnych na południowym skrzydle mapy.</p>
          <p>Ćw. 1. Oblicz stężenie molowe roztworu 0,1 M HCl.</p>
          <p>Ćw. 2. Oblicz stężenie molowe roztworu 0,2 M HCl.</p>
        </div>
        """
        soup = BeautifulSoup(html, "html.parser")
        dup_pairs, dup_runs, _ = at._qg_detect_duplicate_blocks(soup)
        assert dup_pairs == 0
        assert dup_runs == 0


class TestBoundaryAndAdjacentDedupe:
    def test_dedupe_boundary_sentences_removes_repeated_sentence(self):
        sections = [
            (
                "<p>Bohater wstał powoli od stołu i spojrzał przez okno. "
                "Następnie spokojnie założył swoje stare skórzane buty przed wyjściem z domu.</p>"
                "<p>Następnie spokojnie założył swoje stare skórzane buty przed wyjściem z domu. "
                "Na zewnątrz padał już gęsty jesienny deszcz.</p>"
            )
        ]
        cleaned, removed = at.dedupe_boundary_sentences(sections)
        assert removed == 1
        assert cleaned[0].count("skórzane buty") == 1
        assert "jesienny deszcz" in cleaned[0]

    def test_dedupe_boundary_keeps_calculation_steps_with_different_numbers(self):
        sections = [
            (
                "<p>Podstawiamy wartość do wzoru i otrzymujemy wynik 12 m/s.</p>"
                "<p>Podstawiamy wartość do wzoru i otrzymujemy wynik 24 m/s.</p>"
            )
        ]
        cleaned, removed = at.dedupe_boundary_sentences(sections)
        assert removed == 0
        assert "12 m/s" in cleaned[0] and "24 m/s" in cleaned[0]

    def test_deduplicate_adjacent_paragraphs_drops_exact_copy(self):
        para = "<p>To jest dokładnie ten sam długi akapit, który model wygenerował podwójnie podczas korekty.</p>"
        cleaned, removed = at.deduplicate_adjacent_paragraphs([para + "\n" + para])
        assert removed == 1
        assert cleaned[0].count("wygenerował podwójnie") == 1

    def test_qg_continuity_ignores_equations_chem_labels_and_figure_captions(self):
        from bs4 import BeautifulSoup
        from acx_core.quality.quality_gate import _qg_check_sentence_continuity

        html_sci = (
            "<p>$$28.35 \\div \\text{glycine} = 0.378 \\, \\text{mol glycine}$$</p>"
            "<p>Wynik ten jest zgodny z przybliżonym oszacowaniem wykonanym wcześniej w rozdziale.</p>"
            "<p>5. Krok 5. Przestaw elektrony, aby uzyskać oktet na każdym atomie: HCN: utwórz dwa kolejne wiązania C-N</p>"
            "<p>HCN: sześć elektronów umieszczonych na N, NH₃: brak atomów końcowych zdolnych do przyjęcia elektronów</p>"
            "<p>W poniższym zadaniu narysuj wzór produktu reakcji po obniżeniu stopnia utlenienia węgla: (a) (b)</p>"
            "<p>RYSUNEK 21.26 Rysunek w (a) przedstawia aparat kobaltowy-60 stosowany w leczeniu raka.</p>"
        )
        orph, trunc = _qg_check_sentence_continuity(BeautifulSoup(html_sci, "html.parser"))
        assert (orph, trunc) == (0, 0)
