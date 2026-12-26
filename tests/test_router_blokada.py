"""Układanie silników według kondycji nie może czekać samo na siebie (blokada brana dwa razy w jednym wątku)."""
import threading


def test_order_engines_nie_wisi():
    from acx_core.llm.router import _order_engines_by_health

    chain = [{"api_url": "http://127.0.0.1:1/v1", "api_key": "x", "model_id": "model-testowy-blokady"}]
    out = []
    t = threading.Thread(target=lambda: out.append(_order_engines_by_health(chain)), daemon=True)
    t.start()
    t.join(5)
    assert not t.is_alive() and [e["model_id"] for e in out[0]] == ["model-testowy-blokady"]
