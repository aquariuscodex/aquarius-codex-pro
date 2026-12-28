"""26.12: adres LM Studio bez /v1. Test w oknie był zielony, a audyt 33 razy zwrócił „Unexpected endpoint”."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from acx_core.extractors import vision_audit as va
from acx_core.llm.client import normalize_api_url, safe_chat_completion
from acx_gui import translator_config as tc

ODP = "KIND|novel\nP1|cover|0|0|0|Tytul\nP2|body|0|0|0|"


@pytest.fixture
def lm(monkeypatch):
    """Serwer jak LM Studio: zły adres to kod 200 z polem error."""
    log = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            log.append(self.path)
            ok = self.path == "/v1/chat/completions"
            d = {"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]} if ok else {"error": "Unexpected endpoint or method. (POST %s)" % self.path}
            b = json.dumps(d).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a):
            pass
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(va, "_AUDIT_FAILS", {})
    yield "http://127.0.0.1:%d" % s.server_port, log
    s.shutdown()


def test_normalizacja_adresu():
    assert normalize_api_url("http://127.0.0.1:1234") == normalize_api_url("http://127.0.0.1:1234/") == "http://127.0.0.1:1234/v1"
    for u in ("http://127.0.0.1:1234/v1", "https://api.deepseek.com", "http://host:8080/api/v3", ""):
        assert normalize_api_url(u) == u


def test_zapytanie_i_test_w_oknie_trafiaja_pod_v1(lm):
    url, log = lm
    pl = {"model": "gemma", "messages": [{"role": "user", "content": "x"}]}
    assert safe_chat_completion(url, "local", pl, use_stream=False) == "OK"
    assert tc.test_engine_chat(url, "local", "gemma", is_local=True)["ok"] is True
    assert set(log) == {"/v1/chat/completions"}


def test_blad_z_kodem_200_nie_jest_zielony(lm):
    url, _log = lm
    r = tc.test_engine_chat(url + "/zly", "local", "gemma", is_local=True)
    assert r["ok"] is False and "Unexpected endpoint" in r["detail"]


def test_audyt_nie_powtarza_beznadziejnego_zapytania(lm, monkeypatch, capsys):
    url, log = lm
    monkeypatch.setattr(va, "scan_all_pages", lambda *a, **k: [{"page": i, "char_count": 500} for i in range(1, 41)], raising=False)
    monkeypatch.setattr(va, "render_audit_sheet_uri", lambda *a, **k: "data:image/jpeg;base64,AA==")
    chain = [{"api_url": url + "/zly", "api_key": "local", "model_id": "gemma"}]
    assert va._audit_call_sheet(chain, [1], "data:image/jpeg;base64,AA==") is None
    assert not va._audit_chain_usable(chain) and va._audit_call_sheet(chain, [2], "x") is None
    assert len(log) == 1 and "Sprawdź adres" in capsys.readouterr().out


def test_zwykly_blad_ma_trzy_proby(monkeypatch):
    monkeypatch.setattr(va, "_AUDIT_FAILS", {})
    n = []

    def zle(*a, **k):
        n.append(1)
        raise RuntimeError("timed out")
    monkeypatch.setattr(va, "safe_chat_completion", zle)
    ch = [{"api_url": "http://a/v1", "api_key": "", "model_id": "m-test"}]
    for i in range(6):
        va._audit_call_sheet(ch, [i], "x")
    assert len(n) == 3


def test_obrazek_w_srodku_ksiazki_nie_zalezy_od_vision():
    from acx_core.extractors.page_scan import pages_with_images
    ad = {"pages": {"1": {"image_area_share": 0.9, "is_scan": True}, "96": {"image_area_share": 0.12}, "97": {"image_area_share": 0.0}, "5": {"image_area_share": 0.03}}, "vision": {}}
    assert pages_with_images(ad) == [5, 96] and pages_with_images({}) == []
