"""Tests for acx_core.state.load_progress: backup corrupted file, .tmp recovery, lock retry/raise."""
from __future__ import annotations

import builtins
import json

import pytest

import acx_core.state as state_mod


def test_missing_progress_returns_empty_state(tmp_path):
    assert state_mod.load_progress(str(tmp_path / "progress.json")) == {"completed": {}, "failed": []}


def test_corrupted_progress_is_backed_up_and_prints_notice(tmp_path, capsys):
    progress_file = tmp_path / "progress.json"
    progress_file.write_text("{broken json!!!", encoding="utf-8")

    got = state_mod.load_progress(str(progress_file))

    assert got == {"completed": {}, "failed": []}
    backups = list(tmp_path.glob("progress.json.uszkodzony_*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{broken json!!!"
    out = capsys.readouterr().out
    assert "uszkodzony" in out.lower() or "progress.json" in out


def test_corrupted_progress_recovers_from_valid_tmp_file(tmp_path, capsys):
    progress_file = tmp_path / "progress.json"
    tmp_file = tmp_path / "progress.json.tmp"
    progress_file.write_text("{corrupted", encoding="utf-8")
    recovered = {"completed": {"chunk_001": "chunk_001.html"}, "failed": []}
    tmp_file.write_text(json.dumps(recovered), encoding="utf-8")

    got = state_mod.load_progress(str(progress_file))

    assert got == recovered
    backups = list(tmp_path.glob("progress.json.uszkodzony_*"))
    assert len(backups) == 1
    out = capsys.readouterr().out
    assert ".tmp" in out


def test_locked_progress_retries_and_raises_instead_of_returning_empty(tmp_path, monkeypatch):
    progress_file = tmp_path / "progress.json"
    progress_file.write_text(json.dumps({"completed": {"c1": "ok"}, "failed": []}), encoding="utf-8")

    orig_open = builtins.open
    attempts = {"n": 0}

    def always_locked(file, *args, **kwargs):
        if str(file) == str(progress_file):
            attempts["n"] += 1
            raise PermissionError("File is locked by another process")
        return orig_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", always_locked)
    monkeypatch.setattr(state_mod.time, "sleep", lambda _s: None)

    with pytest.raises(PermissionError):
        state_mod.load_progress(str(progress_file))
    assert attempts["n"] >= 3


def test_transient_lock_recovers_on_retry(tmp_path, monkeypatch):
    progress_file = tmp_path / "progress.json"
    expected = {"completed": {"c1": "c1.html"}, "failed": []}
    progress_file.write_text(json.dumps(expected), encoding="utf-8")

    orig_open = builtins.open
    attempts = {"n": 0}

    def locked_twice(file, *args, **kwargs):
        if str(file) == str(progress_file) and attempts["n"] < 2:
            attempts["n"] += 1
            raise PermissionError("Transient lock")
        return orig_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", locked_twice)
    monkeypatch.setattr(state_mod.time, "sleep", lambda _s: None)

    assert state_mod.load_progress(str(progress_file)) == expected
    assert attempts["n"] == 2
