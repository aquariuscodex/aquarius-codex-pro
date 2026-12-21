"""Tests for GUI 'Plan książki' panel and HermesAPI endpoints (Podetap 5A)."""

from __future__ import annotations

import json

from acx_core.shared.book_plan import build_book_plan, save_book_plan_pair, update_stage_status
from acx_gui.translator_api import HermesAPI
from acx_gui.ui_loader import load_ui_html


class TestGuiBookPlanPanel5A:
    def test_translator_html_and_js_expose_book_plan_panel_controls_and_score_colors(self):
        rendered = load_ui_html("translator", {"__LOGO_HTML__": "<img/>", "__APP_VERSION__": "2.0.0"})
        for elem_id in (
            "tab-btn-plan",
            "panel-plan",
            "btn-plan-autopilot",
            "btn-plan-continue",
            "btn-plan-retry",
            "btn-plan-open-md",
            "btn-plan-report",
            "plan-stages-list",
        ):
            assert elem_id in rendered, f"Missing element {elem_id} in translator UI"
        for score_cls in ("plan-score-good", "plan-score-mid", "plan-score-low"):
            assert score_cls in rendered, f"Missing CSS score class {score_cls}"
        for status_icon in ("⏳", "▶", "✅", "❌"):
            assert status_icon in rendered

    def test_hermes_api_plan_loading_retry_stage_and_manual_continue(self, tmp_path, monkeypatch):
        import acx_gui.translator_api as tr_mod
        import acx_gui.translator_config as cfg_mod

        fake_script_dir = tmp_path / "app"
        bk_dir = fake_script_dir / "backup" / "HY_TestChem_PL"
        out_dir = fake_script_dir / "pdf_out"
        bk_dir.mkdir(parents=True)
        out_dir.mkdir(parents=True)

        # Isolate config file so real gui_config.json is never touched!
        monkeypatch.setattr(cfg_mod, "CONFIG_FILE", str(tmp_path / "temp_gui_config.json"))
        monkeypatch.setattr(tr_mod, "SCRIPT_DIR", str(fake_script_dir))

        plan = build_book_plan(
            book_profile={"kind": "scientific", "figures": 0, "pages_seen": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]},
            page_audit={"zakresy": []},
            recs=["scientific"],
            toc_meta=[(1, "Rozdz 1", 1, "Ch 1"), (1, "Rozdz 2", 6, "Ch 2")],
            chunk_page_ranges={1: (1, 5), 2: (6, 10)},
            book_title="TestChem",
        )
        update_stage_status(plan, "2A", "x", result_line="ocena 92/100 (A)", extra_fields={"score": 92, "grade": "A"})
        update_stage_status(plan, "2B", "!", result_line="ocena 45/100 (D)", extra_fields={"score": 45, "grade": "D"})
        md_path = str(bk_dir / "plan_ksiazki_etapy.md")
        js_path = str(bk_dir / "plan_ksiazki.json")
        save_book_plan_pair(plan, md_path, js_path)

        # Write chunk HTML & progress.json in backup dir so retry_plan_stage resets only 2B (chunk 2)
        c1_html = bk_dir / "TestChem_PL_chunk_1.html"
        c2_html = bk_dir / "TestChem_PL_chunk_2.html"
        c1_html.write_text("<p>Paczka 1 OK</p>", encoding="utf-8")
        c2_html.write_text("<p>Paczka 2 BAD</p>", encoding="utf-8")
        prog_path = bk_dir / "TestChem_PL_progress.json"
        prog_path.write_text(
            json.dumps({"completed": {"1": str(c1_html), "2": str(c2_html)}, "proofread": {"1": True, "2": True}, "failed": []}),
            encoding="utf-8",
        )

        api = HermesAPI()
        api._last_plan_md_path = md_path

        loaded = api.get_book_plan("pl")
        assert loaded["ok"] is True
        assert loaded["has_plan"] is True
        assert loaded["book_title"] == "TestChem"
        assert len(loaded["stages"]) == 7

        # Toggle autopilot off and back on
        assert api.set_autopilot(False)["autopilot"] is False
        assert api.set_autopilot(True)["autopilot"] is True

        # Retry stage 2B -> resets only chunk 2, leaves chunk 1 intact, resets 2B status to ' '
        retry_res = api.retry_plan_stage("2B", "pl")
        assert retry_res["ok"] is True
        assert retry_res["reset_chunks"] == [2]
        prog_after = json.loads(prog_path.read_text(encoding="utf-8"))
        assert "1" in prog_after["completed"]
        assert "2" not in prog_after["completed"]

        reloaded = api.get_book_plan("pl")
        st_2b = next(s for s in reloaded["stages"] if s["id"] == "2B")
        assert st_2b["status"] == " "

        # Manual continue signal file
        pause_ans = tmp_path / "pause_continue.json"
        api._pause_answer_path = str(pause_ans)
        api._paused_stage_id = "2A"
        cont_res = api.continue_manual_stage("continue")
        assert cont_res["ok"] is True
        assert json.loads(pause_ans.read_text(encoding="utf-8"))["action"] == "continue"
