"""Concurrency, cross-process locking, and corruption backup tests for acx_core.shared.glossary."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

from acx_core.shared.glossary import (
    load_book_glossary_entries,
    load_glossary_dict,
    load_glossary_entries,
    merge_ai_glossary_updates,
    save_glossary_dict,
    save_glossary_entries,
)


def test_20_threads_merge_ai_no_lost_entries(tmp_path):
    glossary_path = str(tmp_path / "book_glossary.txt")
    barrier = threading.Barrier(20)
    errors: list[Exception] = []

    def worker(idx: int) -> None:
        try:
            barrier.wait(timeout=5)
            merge_ai_glossary_updates(glossary_path, {f"Term_{idx:02d}": f"Pojecie_{idx:02d}"})
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)

    assert not errors, f"Worker errors: {errors}"
    got = load_glossary_dict(glossary_path)
    assert len(got) == 20, f"Expected 20 entries, got {len(got)}"


def test_200_rounds_human_and_ai_concurrent_no_lost_edits(tmp_path):
    glossary_path = str(tmp_path / "book_glossary.txt")
    save_glossary_entries(
        glossary_path,
        [{"original": "Anchor", "translation": "Kotwica", "human_edit": "", "ai_edit": ""}],
    )
    lost = 0
    for i in range(200):
        human_val = f"Poprawka_{i}"
        term_ai = f"AiTerm_{i:03d}"
        barrier = threading.Barrier(2)
        errs: list[Exception] = []

        def human_worker() -> None:
            try:
                barrier.wait(timeout=5)
                save_glossary_dict(glossary_path, {"Anchor": "Kotwica"})
                entries = load_glossary_entries(glossary_path)
                for e in entries:
                    if e["original"] == "Anchor":
                        e["human_edit"] = human_val
                save_glossary_entries(glossary_path, entries)
            except Exception as exc:
                errs.append(exc)

        def ai_worker() -> None:
            try:
                barrier.wait(timeout=5)
                merge_ai_glossary_updates(glossary_path, {term_ai: f"AiVal_{i:03d}"})
            except Exception as exc:
                errs.append(exc)

        t1 = threading.Thread(target=human_worker)
        t2 = threading.Thread(target=ai_worker)
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)
        assert not errs, f"Round {i} errors: {errs}"

        cur = load_glossary_dict(glossary_path)
        if cur.get("Anchor") != human_val:
            lost += 1

    assert lost == 0, f"Lost human_edit in {lost}/200 concurrent rounds"


def test_two_processes_20_entries_each_yield_40_entries(tmp_path):
    glossary_path = str(tmp_path / "book_glossary.txt")
    repo_root = str(Path(__file__).resolve().parents[1])
    script = (
        "import sys; sys.path.insert(0, sys.argv[1]); "
        "from acx_core.shared.glossary import merge_ai_glossary_updates; "
        "prefix, path = sys.argv[2], sys.argv[3]; "
        "[merge_ai_glossary_updates(path, {f'{prefix}_{i:02d}': f'Val_{prefix}_{i:02d}'}) for i in range(20)]"
    )
    env = dict(os.environ)
    p1 = subprocess.Popen([sys.executable, "-c", script, repo_root, "ProcA", glossary_path], env=env)
    p2 = subprocess.Popen([sys.executable, "-c", script, repo_root, "ProcB", glossary_path], env=env)
    assert p1.wait(timeout=60) == 0
    assert p2.wait(timeout=60) == 0

    got = load_glossary_dict(glossary_path)
    assert len(got) == 40, f"Expected 40 entries across 2 processes, got {len(got)}"

    _merged, used_files = load_book_glossary_entries(str(tmp_path))
    assert not any(f.endswith(".lock") for f in used_files)


def test_corrupted_file_is_backed_up_before_overwrite(tmp_path):
    txt_path = tmp_path / "book_glossary.txt"
    json_path = tmp_path / "book_glossary.json"
    editor_path = tmp_path / "book_glossary_editor.json"

    save_glossary_entries(
        str(txt_path),
        [{"original": "Signal", "translation": "Sygnał", "human_edit": "Impuls", "ai_edit": ""}],
    )
    # Corrupt main JSON while _editor.json and .txt remain valid
    json_path.write_text("{corrupted json!!!", encoding="utf-8")
    assert editor_path.is_file()

    merge_ai_glossary_updates(str(txt_path), {"Noise": "Szum"})

    backups = list(tmp_path.glob("book_glossary.json.uszkodzony_*"))
    assert len(backups) == 1, f"Expected backup of corrupted json, found: {list(tmp_path.iterdir())}"
    assert backups[0].read_text(encoding="utf-8") == "{corrupted json!!!"

    got = load_glossary_dict(str(txt_path))
    assert got["Signal"] == "Impuls"
    assert got["Noise"] == "Szum"
