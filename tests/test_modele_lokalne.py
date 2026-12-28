"""Local models in the window: which ones a run needs, their state, loading and unloading (fake LM Studio, no network)."""
from __future__ import annotations

import json
import pathlib
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from acx_gui import local_models as lm

ROOT = pathlib.Path(__file__).resolve().parent.parent
GEMMA, QWEN = "google/gemma-4-12b-qat", "qwen/qwen3-vl-4b"


@pytest.fixture
def studio(monkeypatch):
    models = {GEMMA: "loaded", QWEN: "not-loaded"}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"data": [{"id": k, "state": v, "type": "vlm"} for k, v in models.items()]
                               + [{"id": "embed", "state": "loaded", "type": "embeddings"}]}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    calls = []

    def run(cmd, timeout):
        calls.append(cmd)
        if cmd[1] == "load":
            models[cmd[2]] = "loaded"
        if cmd[1] == "unload":
            models[cmd[2]] = "not-loaded"
        return True, ""

    monkeypatch.setattr(lm, "_run", run)
    monkeypatch.setattr(lm, "find_lms", lambda: "lms")
    monkeypatch.setattr(lm, "gpu", lambda: None)
    yield {"url": f"http://127.0.0.1:{srv.server_port}/v1", "models": models, "calls": calls}
    srv.shutdown()


def _pay(url, **k):
    return {"ai_mode": "hybrid", "api_url": url, "model_id": GEMMA, "image_ocr_engine": "aiocr", **k}


def test_ktore_modele_sa_potrzebne():
    u = "http://127.0.0.1:1234/v1"
    need = lambda **k: [(n["role"], n["optional"]) for n in lm.needed_models(_pay(u, **k), {}, str(ROOT))]
    assert need() == [("eyes", False), ("text", False)]
    assert need(image_ocr_engine="off") == [("text", False)]
    assert need(ai_mode="cloud") == []
    assert need(rebuild_only=True) == [("eyes", True), ("text", True)]
    assert need(rebuild_only=True, image_ocr_engine="off") == []
    assert need(rebuild_only=True, rebuild_heal=True) == [("eyes", False), ("text", False)]
    assert need(proofread_only=True, pr_only_mode="local", pr_only_engines=[{"url": u, "model": GEMMA}, {"url": "https://x/v1", "model": "c"}]) == [("proof", False)]
    assert lm.needed_models(_pay(u), {}, str(ROOT))[0]["model"] == QWEN
    assert lm.needed_models(_pay(u), {"aiocr_vision_model": "moj/vl"}, str(ROOT))[0]["model"] == "moj/vl"


def test_stan_ladowanie_i_zwolnienie(studio):
    u = studio["url"]
    assert [r["state"] for r in lm.with_state(lm.needed_models(_pay(u), {}, str(ROOT)))] == ["installed", "loaded"]
    assert lm.load_model(QWEN, u, 8192)["code"] == "loaded"
    assert studio["calls"][-1][:3] == ["lms", "load", QWEN] and "8192" in studio["calls"][-1]
    assert lm.load_model(QWEN, u)["code"] == "already"
    assert lm.load_model("nie/ma", u)["code"] == "missing"
    assert lm.unload_models([QWEN], u)["code"] == "freed"
    assert studio["models"] == {GEMMA: "loaded", QWEN: "not-loaded"}
    assert not any("--all" in c for c in studio["calls"])


def test_serwer_wylaczony_i_obcy_komputer(monkeypatch):
    monkeypatch.setattr(lm, "find_lms", lambda: "")
    off = "http://127.0.0.1:9/v1"
    assert {r["state"] for r in lm.with_state(lm.needed_models(_pay(off), {}, str(ROOT)))} == {"server_off"}
    assert lm.load_model(GEMMA, off)["code"] == "no_lms"
    assert lm.load_model(GEMMA, "http://192.168.1.50:1234/v1")["code"] == "remote"
    assert lm.load_model("--all", off)["code"] == "bad_name"


def test_okno_pyta_przed_zdjeciem_modeli(studio):
    class Api(lm.LocalModelsMixin):
        _cfg = {"api_url": studio["url"], "model_id": GEMMA}

    api = Api()
    assert api.models_free()["code"] == "confirm" and studio["models"][GEMMA] == "loaded"
    chk = api.models_check(_pay(studio["url"]))
    assert (chk["lacking"], chk["soft"]) == (1, False)
    assert api.models_check(_pay(studio["url"], rebuild_only=True))["soft"] is True
    assert api.models_free("", True)["ok"] and studio["models"][GEMMA] == "not-loaded"
    st = api.models_status()
    assert st["ok"] and st["eyes"] == QWEN and st["loaded"] == []


def test_odczyt_nvidia_smi():
    assert lm.parse_gpu("NVIDIA GeForce RTX 5080, 14848, 1126, 16282") == {"name": "RTX 5080", "used": 14848, "free": 1126, "total": 16282}
    assert lm.parse_gpu("blad") is None


def test_teksty_w_czterech_jezykach():
    from acx_gui.translator_config import _parse_lang_file

    keys = {c: {k: v for k, v in _parse_lang_file(str(ROOT / f"lang/int_{c}.txt")).items() if k.startswith("mdl_")} for c in ("pl", "en", "ru", "zh")}
    js = (ROOT / "acx_gui/ui/translator/app.js").read_text(encoding="utf-8")
    assert len({frozenset(v) for v in keys.values()}) == 1 and all(all(v.values()) for v in keys.values())
    used = set(re.findall(r"mdlT\('(\w+)'", js)) | set(re.findall(r"set\('[\w-]+', '(\w+)'\)", js))
    assert {"mdl_" + k for k in used if not k.endswith("_")} <= set(keys["pl"])
    for k, v in keys["pl"].items():
        assert all(sorted(re.findall(r"\{\w+\}", keys[c][k])) == sorted(re.findall(r"\{\w+\}", v)) for c in keys), k


def test_silnik_lm_studio_nie_jest_obcym_programem(studio, monkeypatch):
    monkeypatch.setattr(lm, "gpu", lambda: {"name": "x", "used": 1, "free": 2, "total": 3})
    monkeypatch.setattr(lm, "other_programs", lambda: ["Ollama", "llama.cpp"])
    assert lm.status(studio["url"])["others"] == ["Ollama"]
    studio["models"][GEMMA] = "not-loaded"
    assert lm.status(studio["url"])["others"] == ["Ollama", "llama.cpp"]
