"""Stage 5: API keys at rest (DPAPI). Only temporary config files with FAKE keys are used here."""

from __future__ import annotations

import json
import logging
import sys

import pytest

from acx_core.shared import secret_store as ss

FAKE = "sk-FAKE-test-key-0123456789abcdef"
FAKE2 = "AIzaFAKE-test-key-9876543210"
win_only = pytest.mark.skipif(sys.platform != "win32", reason="DPAPI is Windows-only")


@win_only
def test_protect_unprotect_round_trip():
    blob = ss.protect(FAKE)
    assert blob.startswith("dpapi:") and FAKE not in blob
    assert ss.unprotect(blob) == FAKE
    assert ss.protect(blob) == blob  # already protected -> unchanged


def test_placeholders_and_plain_text_pass_unchanged():
    for v in ("", "local", "free", "LOCAL"):
        assert ss.protect(v) == v
    assert ss.unprotect("plain-old-key") == "plain-old-key"  # old gui_config.json keeps working
    assert ss.unprotect(None) is None and ss.protect(None) is None


def test_non_windows_interface_without_encryption(monkeypatch):
    monkeypatch.setattr(ss, "dpapi_available", lambda: False)
    assert ss.protect(FAKE) == FAKE
    assert ss.unprotect(FAKE) == FAKE


def test_broken_blob_gives_empty_key_and_warning_without_secret(caplog):
    with caplog.at_level(logging.WARNING, logger=ss.__name__):
        assert ss.unprotect("dpapi:AAAAnot-a-real-blob", "cloud_slot1_key") == ""
        assert ss.unprotect("dpapi:%%%", "gct_api_key") == ""
    assert "ponownego wpisania" in caplog.text and "cloud_slot1_key" in caplog.text


@win_only
def test_tampered_blob_from_other_user_is_rejected(caplog):
    blob = ss.protect(FAKE)
    import base64

    raw = bytearray(base64.b64decode(blob[len("dpapi:"):]))
    raw[-5] ^= 0xFF
    with caplog.at_level(logging.WARNING, logger=ss.__name__):
        assert ss.unprotect("dpapi:" + base64.b64encode(bytes(raw)).decode()) == ""
    assert FAKE not in caplog.text


def test_protect_failure_keeps_text_and_never_logs_the_key(monkeypatch, caplog):
    def boom(data, protect):
        raise ss.SecretStoreError("DPAPI protect failed (winerror 5)")

    monkeypatch.setattr(ss, "_crypt", boom)
    monkeypatch.setattr(ss, "dpapi_available", lambda: True)
    with caplog.at_level(logging.WARNING, logger=ss.__name__):
        assert ss.protect(FAKE) == FAKE
    assert FAKE not in caplog.text


def _cfg():
    return {
        "api_key": "local", "cloud_slot1_key": FAKE, "cloud_slot3_key": "free", "gct_api_key": FAKE2,
        "expert_api_key": "", "model_id": "google/gemma-4-12b", "api_url": "http://127.0.0.1:1234/v1",
        "provider_keys": {"deepseek": FAKE, "groq": ""},
        "pr_only_engines": [{"preset": "custom", "model": "m", "url": "u", "key": FAKE2}],
    }


@win_only
def test_protect_config_encrypts_only_key_fields_and_keeps_input_plain():
    cfg = _cfg()
    enc = ss.protect_config(cfg)
    assert cfg == _cfg()  # the in-memory dict stays plain
    dumped = json.dumps(enc)
    assert FAKE not in dumped and FAKE2 not in dumped
    assert enc["api_key"] == "local" and enc["cloud_slot3_key"] == "free" and enc["expert_api_key"] == ""
    assert enc["model_id"] == cfg["model_id"] and enc["api_url"] == cfg["api_url"]
    assert enc["provider_keys"]["groq"] == "" and enc["provider_keys"]["deepseek"].startswith("dpapi:")
    assert enc["pr_only_engines"][0]["key"].startswith("dpapi:") and enc["pr_only_engines"][0]["model"] == "m"
    assert ss.unprotect_config(enc) == cfg


def test_translator_config_save_load_with_temp_file(tmp_path, monkeypatch):
    from acx_gui import translator_config as tc

    path = tmp_path / "gui_config.json"
    monkeypatch.setattr(tc, "CONFIG_FILE", str(path))
    cfg = {**tc.DEFAULT_CONFIG, **_cfg()}
    tc.save_config(cfg)
    text = path.read_text(encoding="utf-8")
    if sys.platform == "win32":
        assert FAKE not in text and FAKE2 not in text and "dpapi:" in text
    loaded = tc.load_config()
    assert loaded["cloud_slot1_key"] == FAKE and loaded["gct_api_key"] == FAKE2
    assert loaded["provider_keys"]["deepseek"] == FAKE and loaded["pr_only_engines"][0]["key"] == FAKE2
    assert loaded["api_key"] == "local"
    assert cfg["cloud_slot1_key"] == FAKE  # save_config does not encrypt the caller's dict


def test_translator_config_reads_old_plain_file_and_survives_broken_blob(tmp_path, monkeypatch, caplog):
    from acx_gui import translator_config as tc

    path = tmp_path / "gui_config.json"
    monkeypatch.setattr(tc, "CONFIG_FILE", str(path))
    path.write_text(json.dumps({"ai_mode": "cloud", "cloud_slot1_key": FAKE, "gct_api_key": "dpapi:AAAAbroken"}),
                    encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        loaded = tc.load_config()
    assert loaded["ai_mode"] == "cloud"  # the rest of the settings is kept
    assert loaded["cloud_slot1_key"] == FAKE  # old plain text accepted
    assert loaded["gct_api_key"] == ""  # cannot be decrypted -> to be entered again
    assert "ponownego wpisania" in caplog.text and FAKE not in caplog.text
