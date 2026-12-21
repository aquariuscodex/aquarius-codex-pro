"""Tests for Autopilot stage runner, stage quality gate, checkpoint/retry & 0-100 report (Podetapy 4A, 4B, 4C)."""

from __future__ import annotations

import json
import os

from acx_core.shared.book_plan import (
    build_book_plan,
    decide_stage_gate_action,
    execute_translation_plan_stages,
    generate_plan_report_md,
    load_plan_md,
    reset_stage_critical_chunks,
    save_book_plan_pair,
    update_stage_status,
)


def _sample_three_stage_plan() -> dict:
    return build_book_plan(
        book_profile={"kind": "scientific", "figures": 0, "pages_seen": list(range(1, 31))},
        page_audit={"zakresy": []},
        recs=["scientific"],
        toc_meta=[
            (1, "Rozdział 1", 1, "Ch 1"),
            (1, "Rozdział 2", 11, "Ch 2"),
            (1, "Rozdział 3", 21, "Ch 3"),
        ],
        chunk_page_ranges={
            1: (1, 5),
            2: (6, 10),
            3: (11, 15),
            4: (16, 20),
            5: (21, 25),
            6: (26, 30),
        },
        book_title="Chemia Autopilot",
    )


class TestAutopilotExecutionAndResume4A:
    def test_stage_order_statuses_and_resume_from_in_progress_stage(self, tmp_path):
        plan = _sample_three_stage_plan()
        # Simulate resume where 2A was already finished [x] and 2B was interrupted [>]
        update_stage_status(plan, "1", "x", result_line="ok")
        update_stage_status(plan, "2A", "x", result_line="ocena 96/100 (A+) | ponowienia: 0 | czas: 2 s")
        update_stage_status(plan, "2B", ">", result_line="—")

        md_path = str(tmp_path / "plan_ksiazki_etapy.md")
        js_path = str(tmp_path / "plan_ksiazki.json")
        save_book_plan_pair(plan, md_path, js_path)

        html_files: dict[int, str] = {}
        progress: dict = {"completed": {}, "proofread": {}, "failed": []}
        for pre_c in (1, 2):
            p = tmp_path / f"chunk_{pre_c}.html"
            p.write_text("<p>Gotowy polski tekst z poprzedniej sesji.</p>", encoding="utf-8")
            progress["completed"][str(pre_c)] = str(p)

        call_order: list[list[int]] = []

        def _translate_fn(chunks: list[int]) -> None:
            call_order.append(list(chunks))
            for c in chunks:
                p = tmp_path / f"chunk_{c}.html"
                if not p.exists():
                    p.write_text(f"<p>Przetłumaczony rozdział paczki numer {c} po polsku.</p>", encoding="utf-8")
                html_files[c] = str(p)
                progress["completed"][str(c)] = str(p)

        res = execute_translation_plan_stages(
            plan=plan,
            translate_chunks_fn=_translate_fn,
            html_files=html_files,
            progress=progress,
            md_path=md_path,
            json_path=js_path,
            backup_dir=str(tmp_path),
            autopilot=True,
            chunk_auditor_fn=lambda *_a, **_kw: {"crit": [], "warn": []},
        )

        assert res["ok"] is True
        assert res["stopped"] is False
        # 2A hydrated cache, while active stage execution resumed from 2B -> 2C!
        assert res["executed_stages"] == ["2B", "2C"]
        assert call_order == [[1, 2], [3, 4], [5, 6]]

        loaded_md = load_plan_md(md_path)
        by_id = {s["id"]: s for s in loaded_md["stages"]}
        assert by_id["2A"]["status"] == "x"
        assert by_id["2B"]["status"] == "x"
        assert by_id["2C"]["status"] == "x"
        assert "ocena 100/100" in by_id["2B"]["result_line"]

    def test_manual_mode_autopilot_0_pauses_after_stage(self, tmp_path):
        plan = _sample_three_stage_plan()
        md_path = str(tmp_path / "plan_ksiazki_etapy.md")
        html_files: dict[int, str] = {}
        progress: dict = {"completed": {}, "failed": []}
        prompts_seen: list[str] = []

        def _translate_fn(chunks: list[int]) -> None:
            for c in chunks:
                p = tmp_path / f"c_{c}.html"
                p.write_text("<p>Tekst paczki.</p>", encoding="utf-8")
                html_files[c] = str(p)
                progress["completed"][str(c)] = str(p)

        # Confirm continuation after 2A, then stop after 2B
        def _manual_confirm(stage_id: str) -> bool:
            prompts_seen.append(stage_id)
            return stage_id == "2A"

        res = execute_translation_plan_stages(
            plan=plan,
            translate_chunks_fn=_translate_fn,
            html_files=html_files,
            progress=progress,
            md_path=md_path,
            autopilot=False,
            manual_confirm_fn=_manual_confirm,
            chunk_auditor_fn=lambda *_a, **_kw: {"crit": [], "warn": []},
        )
        assert res["paused"] is True
        assert res["paused_after_stage"] == "2B"
        assert prompts_seen == ["2A", "2B"]
        assert 5 not in html_files


class TestStageGateCheckpointRetryAndStop4B:
    def test_pure_decision_function_retry_stop_ok(self):
        assert decide_stage_gate_action([], retries_done=0, max_retries=1) == "ok"
        assert decide_stage_gate_action([3], retries_done=0, max_retries=1) == "retry"
        assert decide_stage_gate_action([3], retries_done=1, max_retries=1) == "stop"

    def test_reset_touches_only_critical_chunks_of_target_stage(self, tmp_path):
        html_files: dict[int, str] = {}
        progress: dict = {"completed": {}, "proofread": {}, "failed": []}
        for c in (1, 2, 3, 4, 5):
            p = tmp_path / f"chunk_{c}.html"
            p.write_text(f"<p>Paczka {c}</p>", encoding="utf-8")
            html_files[c] = str(p)
            progress["completed"][str(c)] = str(p)
            progress["proofread"][str(c)] = True

        stage_2b = {"id": "2B", "chunks": [3, 4]}
        # Even if critical_chunks accidentally passes chunk 1 or 5 from other stages, ONLY chunk 3 in 2B may be reset!
        out = reset_stage_critical_chunks(
            stage=stage_2b,
            critical_chunks=[1, 3, 5],
            html_files=html_files,
            progress=progress,
            backup_dir=str(tmp_path),
        )
        assert out["reset_chunks"] == [3]
        assert 3 not in html_files
        assert "3" not in progress["completed"]
        assert "3" not in progress["proofread"]
        # Chunks 1, 2, 4, 5 untouched!
        for untouched in (1, 2, 4, 5):
            assert untouched in html_files
            assert str(untouched) in progress["completed"]
            assert os.path.isfile(html_files[untouched])

    def test_single_retry_recovers_and_second_critical_failure_triggers_stop_and_notification(self, tmp_path):
        # Case 1: Retry recovers on 2nd pass
        plan_ok = _sample_three_stage_plan()
        html_ok: dict[int, str] = {}
        prog_ok: dict = {"completed": {}, "proofread": {}, "failed": []}
        attempt_counts: dict[int, int] = {}

        def _tr_recover(chunks: list[int]) -> None:
            for c in chunks:
                attempt_counts[c] = attempt_counts.get(c, 0) + 1
                p = tmp_path / f"rec_{c}.html"
                p.write_text(f"<p>Tekst {c} próba {attempt_counts[c]}</p>", encoding="utf-8")
                html_ok[c] = str(p)
                prog_ok["completed"][str(c)] = str(p)

        def _audit_recover(h_path: str, *_a, **_kw) -> dict:
            # Fail chunk 3 on attempt 1, pass on attempt 2
            if h_path.endswith("rec_3.html") and attempt_counts.get(3, 0) == 1:
                return {"crit": ["WYCIEK JĘZYKA ORYGINAŁU"], "warn": []}
            return {"crit": [], "warn": []}

        res_ok = execute_translation_plan_stages(
            plan=plan_ok,
            translate_chunks_fn=_tr_recover,
            html_files=html_ok,
            progress=prog_ok,
            backup_dir=str(tmp_path / "bk_ok"),
            chunk_auditor_fn=_audit_recover,
        )
        assert res_ok["ok"] is True
        assert attempt_counts[3] == 2
        assert attempt_counts[4] == 1  # healthy sibling chunk in 2B was NOT re-translated!

        # Case 2: Persistent critical error -> retry once -> [!] + STOP + notification
        plan_fail = _sample_three_stage_plan()
        md_fail = str(tmp_path / "bk_fail" / "plan_ksiazki_etapy.md")
        html_fail: dict[int, str] = {}
        prog_fail: dict = {"completed": {}, "proofread": {}, "failed": []}
        notifications: list[dict] = []

        def _tr_fail(chunks: list[int]) -> None:
            for c in chunks:
                p = tmp_path / f"fail_{c}.html"
                p.write_text("<p>Broken</p>", encoding="utf-8")
                html_fail[c] = str(p)
                prog_fail["completed"][str(c)] = str(p)

        res_fail = execute_translation_plan_stages(
            plan=plan_fail,
            translate_chunks_fn=_tr_fail,
            html_files=html_fail,
            progress=prog_fail,
            md_path=md_fail,
            backup_dir=str(tmp_path / "bk_fail"),
            chunk_auditor_fn=lambda h_p, *_a, **_kw: (
                {"crit": ["UCIĘCIE TEKSTU"], "warn": []} if h_p.endswith("fail_4.html") else {"crit": [], "warn": []}
            ),
            notify_fn=lambda **kw: notifications.append(kw),
            book_name="TestBook",
        )
        assert res_fail["ok"] is False
        assert res_fail["stopped"] is True
        assert res_fail["stopped_stage"] == "2B"
        assert 5 not in html_fail  # 2C never ran after STOP
        assert len(notifications) == 1
        assert notifications[0]["category"] == "utknelo"
        assert notifications[0]["stage_id"] == "2B"

        loaded = load_plan_md(md_fail)
        st_2b = next(s for s in loaded["stages"] if s["id"] == "2B")
        assert st_2b["status"] == "!"


class TestStageScoringAndPlanReport4C:
    def test_plan_report_md_lists_scores_book_average_and_reset_bad_for_stages_under_60(self, tmp_path):
        plan = _sample_three_stage_plan()
        update_stage_status(plan, "2A", "x", result_line="ocena 96/100 (A+)", extra_fields={"score": 96, "grade": "A+", "retries": 0, "duration_sec": 12.0})
        update_stage_status(plan, "2B", "!", result_line="ocena 48/100 (D)", extra_fields={"score": 48, "grade": "D", "retries": 1, "duration_sec": 25.0, "critical_chunks": [3, 4]})
        update_stage_status(plan, "2C", "x", result_line="ocena 84/100 (B)", extra_fields={"score": 84, "grade": "B", "retries": 0, "duration_sec": 14.0})

        bk_dir = str(tmp_path / "HY_Chemia_PL")
        rep = generate_plan_report_md(plan, book_backup_dir=bk_dir)
        # Average of (96, 48, 84) = 76
        assert "**76/100**" in rep
        assert "| **2A**" in rep
        assert "| **2B**" in rep
        assert "--reset-bad" in rep
        assert "--reset-chunks 3,4" in rep
