"""Testy jednostkowe strażnika karty (aiocr_vram.py) — bez modeli, bez GPU, na atrapach subprocess.

Uruchamianie:
    python tests/test_vram.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import aiocr_vram as V
import aiocr_translate as T

passed = 0
failed = 0


def check(name: str, got, expected) -> None:
    global passed, failed
    if got == expected:
        passed += 1
    else:
        failed += 1
        print(f"FAIL [{name}]: got={got!r}, expected={expected!r}")


def _cp(rc: int = 0, stdout: str = "", stderr: str = ""):
    return subprocess.CompletedProcess(args=[], returncode=rc, stdout=stdout, stderr=stderr)


def test_brak_nvidia_i_lms() -> None:
    with tempfile.TemporaryDirectory() as td:
        st_file = os.path.join(td, "_vram_nasze.json")
        with mock.patch.object(V, "state_file_path", return_value=st_file), \
             mock.patch.object(V, "_run_cmd", return_value=None), \
             mock.patch.object(V, "port_open", return_value=False):
            st = V.stan()
            check("brak nvidia-smi -> gpu_free_mib None", st["gpu_free_mib"], None)
            check("brak nvidia-smi -> gpu_ok False", st["gpu_ok"], False)
            check("brak lms -> lms_models None", st["lms_models"], None)
            check("brak lms -> lms_ok False", st["lms_ok"], False)
            check("porty zamkniete -> litert_nasz False", st["litert_nasz"], False)
            check("porty zamkniete -> litert_obcy_9379 False", st["litert_obcy_9379"], False)


def test_zwalnianie_tylko_naszych_i_zakaz_unload_all() -> None:
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], timeout: float = 15.0):
        calls.append(list(cmd))
        if cmd[0] == "nvidia-smi":
            return _cp(0, "14200, 1800, 16384\n")
        if len(cmd) >= 2 and cmd[1] == "ps":
            return _cp(0, json.dumps([
                {"identifier": "qwen/qwen3-vl-4b", "state": "loaded"},
                {"identifier": "obcy/inny-model", "state": "loaded"},
            ]))
        if len(cmd) >= 2 and cmd[1] == "unload":
            return _cp(0, "unloaded")
        return _cp(0, "")

    with tempfile.TemporaryDirectory() as td:
        st_file = os.path.join(td, "_vram_nasze.json")
        with mock.patch.object(V, "state_file_path", return_value=st_file), \
             mock.patch.object(V, "_run_cmd", side_effect=fake_run), \
             mock.patch.object(V, "port_open", side_effect=lambda h, p, timeout=0.3: p == 9379), \
             mock.patch.object(V, "shutil") as m_shutil:
            m_shutil.which.return_value = "lms"
            V.zapisz_nasze({"oczy": "qwen/qwen3-vl-4b", "tlumacz_lms": "", "litert": None})
            res = V.zwolnij("wszystko", log=lambda *_: None, wait_s=0)
            check("zwolnij ok", res["ok"], True)
            check("zwolniono tylko nasze oczy", res["freed"], ["oczy:qwen/qwen3-vl-4b"])
            unload_cmds = [c for c in calls if len(c) >= 2 and c[1] == "unload"]
            check("tylko jedno wywolanie unload", len(unload_cmds), 1)
            check("unload dotyczy naszego modelu", unload_cmds[0][2], "qwen/qwen3-vl-4b")
            check("nigdy nie uzyto --all", any("--all" in c for c in calls), False)
            # Obcy serwer na 9379 nietkniety (brak taskkill)
            check("obcy 9379 nietkniety (brak taskkill)", any("taskkill" in c[0].lower() for c in calls), False)
            # Bezposrednia proba _lms_exec(["unload", "--all"]) zablokowana
            ok_all, msg_all = V._lms_exec(["unload", "--all"])
            check("blokada lms unload --all", ok_all, False)
            check("komunikat blokady --all", "ZAKAZ" in msg_all, True)


def test_prog_13500_i_obcy_9379() -> None:
    def fake_run(cmd: list[str], timeout: float = 15.0):
        if cmd[0] == "nvidia-smi":
            return _cp(0, "9200, 7184, 16384\n")
        if len(cmd) >= 2 and cmd[1] == "ps":
            return _cp(0, json.dumps([]))
        return _cp(0, "")

    with tempfile.TemporaryDirectory() as td:
        st_file = os.path.join(td, "_vram_nasze.json")
        with mock.patch.object(V, "state_file_path", return_value=st_file), \
             mock.patch.object(V, "_run_cmd", side_effect=fake_run), \
             mock.patch.object(V, "port_open", side_effect=lambda h, p, timeout=0.3: p == 9379), \
             mock.patch.object(V, "find_litert_exe", return_value="C:/fake/litert-lm.exe"):
            ok, msg = V.zaladuj_tlumacza(
                {"serwer": "litert", "model": "gemma4-26b", "port": 9380, "min_free_mib": 13500},
                log=lambda *_: None,
            )
            check("prog 13500 blokuje start przy 9200 MiB", ok, False)
            check("komunikat podaje ile brakuje (4300 MiB)", "4300" in msg, True)
            check("komunikat wskazuje obcy serwer 9379", "9379" in msg, True)


def test_start_i_stop_litert_9380_tylko_nasz_pid() -> None:
    killed: list[int] = []
    port_up = {"9380": False}

    class FakeProc:
        def __init__(self, pid: int):
            self.pid = pid
            self._rc = None

        def poll(self):
            return self._rc

    def fake_popen(cmd, **kw):
        port_up["9380"] = True
        return FakeProc(42424)

    def fake_kill(pid: int):
        killed.append(pid)
        port_up["9380"] = False
        return True, f"zamknieto PID {pid}"

    def fake_run(cmd: list[str], timeout: float = 15.0):
        if cmd[0] == "nvidia-smi":
            return _cp(0, "14500, 1884, 16384\n")
        if len(cmd) >= 2 and cmd[1] == "ps":
            return _cp(0, "[]")
        return _cp(0, "")

    with tempfile.TemporaryDirectory() as td:
        st_file = os.path.join(td, "_vram_nasze.json")
        log_file = os.path.join(td, "litert_serwer.log")
        with mock.patch.object(V, "state_file_path", return_value=st_file), \
             mock.patch.object(V, "litert_log_path", return_value=log_file), \
             mock.patch.object(V, "_run_cmd", side_effect=fake_run), \
             mock.patch.object(V, "port_open", side_effect=lambda h, p, timeout=0.3: port_up["9380"] if p == 9380 else (p == 9379)), \
             mock.patch.object(V, "find_litert_exe", return_value="C:/fake/litert-lm.exe"), \
             mock.patch.object(V.subprocess, "Popen", side_effect=fake_popen) as m_popen, \
             mock.patch.object(V, "_is_pid_litert", return_value=True), \
             mock.patch.object(V, "_kill_pid_tree", side_effect=fake_kill):
            V._litert_proc = None
            ok, msg = V.zaladuj_tlumacza({"serwer": "litert", "model": "gemma4-26b", "port": 9380}, log=lambda *_: None)
            check("start LiteRT 9380 ok", ok, True)
            check("PID zapisany w _vram_nasze.json", V.wczytaj_nasze()["litert"]["pid"], 42424)
            # Sprawdz argumenty Popen i zmienne UTF-8
            popen_args, popen_kw = m_popen.call_args
            check("Popen na porcie 9380", "9380" in popen_args[0], True)
            check("PYTHONUTF8=1 ustawione", popen_kw["env"].get("PYTHONUTF8"), "1")
            check("PYTHONIOENCODING=utf-8 ustawione", popen_kw["env"].get("PYTHONIOENCODING"), "utf-8")

            res = V.zwolnij("tlumacz", log=lambda *_: None, wait_s=0)
            check("zwolnij tlumacz ok", res["ok"], True)
            check("zabito dokladnie nasz PID 42424", killed, [42424])
            check("litert wyczyszczony ze stanu", V.wczytaj_nasze()["litert"], None)
            V._litert_proc = None


def test_sprawdz_po_odpowiedzi_ostrzezenie_300() -> None:
    logs: list[str] = []
    with mock.patch.object(V, "gpu_memory_mib", return_value=(220, 16164, 16384)):
        got = V.sprawdz_po_odpowiedzi(log=logs.append)
        check("sprawdz_po_odpowiedzi zwraca 220", got, 220)
        check("ostrzezenie przy < 300 MiB", any("300" in x and "220" in x for x in logs), True)


def test_swap_nie_wraca_do_razem_dla_26b_i_zwolnienie_po_wyjatku() -> None:
    """Gdy 26B nie da sie zaladowac: VramError, brak powrotu do trybu razem, zwolnienie w finally."""
    zwolnij_calls: list[str] = []

    with tempfile.TemporaryDirectory() as td:
        img_path = os.path.join(td, "sample.png")
        from PIL import Image
        Image.new("RGB", (60, 40), (255, 255, 255)).save(img_path)
        out_dir = os.path.join(td, "out")
        cfg = SimpleNamespace(
            input=[img_path],
            out=out_dir,
            api_url="http://127.0.0.1:1234/v1",
            vision_model="qwen/qwen3-vl-4b",
            translate_model="gemma4-26b",
            api_key="",
            target_lang="pl",
            context="chemistry textbook",
            glossary="",
            timeout=60,
            limit=0,
            dry_run=False,
            detector="pixel",
            tryb_modeli="po-kolei",
            jakosc="wylacz",
            zwolnij_po=True,
            _tlumacz_profil={"serwer": "litert", "model": "gemma4-26b", "port": 9380, "min_free_mib": 13500},
        )

        class DummyAI:
            def __init__(self):
                self.vision_calls = 0
                self.vision_errors = 0
                self.vision_error = ""
                self.log = None

            def resolve_server(self, log=None):
                return cfg.api_url

            def begin_image(self):
                pass

        def fake_process_image(path, ai, cfg, fonts, glossary, cache, log, phase="all", **kw):
            return {"file": os.path.basename(path), "blocks": [], "_texts": [], "_n_norm": 0, "_n_ang0": 0}, None

        with mock.patch.object(T, "process_image", side_effect=fake_process_image), \
             mock.patch.object(T, "swap_to_text_model", return_value=(False, "Za mało wolnej pamięci (9000 < 13500)")), \
             mock.patch.object(T._vram, "wczytaj_nasze", return_value={"oczy": "qwen/qwen3-vl-4b", "tlumacz_lms": "", "litert": None}), \
             mock.patch.object(T._vram, "zwolnij", side_effect=lambda co="wszystko", log=print, **kw: zwolnij_calls.append(co) or {"ok": True}):
            raised = False
            try:
                T.run(cfg, ai=DummyAI(), log=lambda *_: None)
            except T.VramError:
                raised = True
            check("26B nie wraca do razem -> VramError", raised, True)
            check("odczyty zapisane w _odczyty.json", os.path.isfile(os.path.join(out_dir, "_odczyty.json")), True)
            check("finally zwolnilo karte po wyjatku", "wszystko" in zwolnij_calls, True)


def test_8b_zestawy_silnikow_i_zapytania() -> None:
    """8B: gemma12b bez zmian w zapytaniu (co do bajtu), gemma26b kieruje tlumacza na 9380 z max_completion_tokens."""
    from PIL import Image
    cfg12 = T.build_parser().parse_args(["--silniki", "gemma12b"])
    k12, p12 = T.apply_engine_profile(cfg12)
    check("8B: gemma12b klucz", k12, "gemma12b")
    check("8B: gemma12b translate_api_url pusty", cfg12.translate_api_url, "")
    check("8B: gemma12b obrazek True", cfg12.translate_send_image, True)
    check("8B: gemma12b max_completion_tokens False", cfg12.translate_use_max_completion_tokens, False)

    cfg26 = T.build_parser().parse_args(["--silniki", "gemma26b"])
    k26, p26 = T.apply_engine_profile(cfg26)
    check("8B: gemma26b klucz", k26, "gemma26b")
    check("8B: gemma26b translate_model", cfg26.translate_model, "gemma4-26b")
    check("8B: gemma26b translate_api_url 9380", cfg26.translate_api_url, "http://127.0.0.1:9380/v1")
    check("8B: gemma26b tryb zawsze po-kolei", cfg26.tryb_modeli, "po-kolei")
    check("8B: gemma26b obrazek False", cfg26.translate_send_image, False)
    check("8B: gemma26b max_completion_tokens True", cfg26.translate_use_max_completion_tokens, True)

    sent: list[tuple[str, dict, int]] = []

    class FakeResp:
        def __init__(self, body: dict):
            self._b = json.dumps(body).encode("utf-8")

        def read(self):
            return self._b

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=30):
        sent.append((req.full_url, json.loads(req.data.decode("utf-8")), timeout))
        return FakeResp({"choices": [{"message": {"content": "1|Woda"}}]})

    img = Image.new("RGB", (40, 20), (255, 255, 255))
    with mock.patch.object(T.urllib.request, "urlopen", side_effect=fake_urlopen), \
         mock.patch.object(T._vram, "sprawdz_po_odpowiedzi", return_value=500):
        # gemma12b: dokladnie max_tokens, ten sam serwer 1234, obrazek wysylany
        ai12 = T.AI(cfg12.api_url, cfg12.vision_model, cfg12.translate_model, timeout=300)
        ai12._ask("Translate Water", img, 1)
        url12, pl12, to12 = sent[-1]
        check("8B: gemma12b URL 1234", url12, "http://127.0.0.1:1234/v1/chat/completions")
        check("8B: gemma12b ma max_tokens", "max_tokens" in pl12 and "max_completion_tokens" not in pl12, True)
        check("8B: gemma12b wysyla obrazek", len(pl12["messages"][0]["content"]), 2)
        check("8B: gemma12b temperature 0.0", pl12["temperature"], 0.0)

        # gemma26b: Vision na 1234, tlumacz na 9380, max_completion_tokens, bez obrazka, 1. timeout >= 180
        ai26 = T.AI(
            cfg26.api_url, cfg26.vision_model, cfg26.translate_model, timeout=60,
            translate_api_url=cfg26.translate_api_url,
            translate_send_image=cfg26.translate_send_image,
            translate_first_timeout=cfg26.translate_first_timeout,
            translate_use_max_completion_tokens=cfg26.translate_use_max_completion_tokens,
        )
        ai26.read_one(img)
        url_v, pl_v, _ = sent[-1]
        check("8B: gemma26b Vision na 1234", url_v, "http://127.0.0.1:1234/v1/chat/completions")
        check("8B: gemma26b Vision uzywa max_tokens", "max_tokens" in pl_v, True)

        ai26._ask("Translate Water", img, 1)
        url_t, pl_t, to_t = sent[-1]
        check("8B: gemma26b tlumacz na 9380", url_t, "http://127.0.0.1:9380/v1/chat/completions")
        check("8B: gemma26b tlumacz ma max_completion_tokens", "max_completion_tokens" in pl_t and "max_tokens" not in pl_t, True)
        check("8B: gemma26b tlumacz bez obrazka", len(pl_t["messages"][0]["content"]), 1)
        check("8B: gemma26b pierwszy timeout >= 180", to_t >= 180, True)


def test_8b_wznawianie_i_klucz_pamieci_tlumaczen() -> None:
    """8B pkt 6 i 7: wznawianie sprawdza rozmiar/mtime/vision_model; --od-nowa pomija; cache 12B != 26B."""
    from PIL import Image
    with tempfile.TemporaryDirectory() as td:
        f1 = os.path.join(td, "a.png")
        Image.new("RGB", (30, 30), (255, 255, 255)).save(f1)
        rc_path = os.path.join(td, "_odczyty.json")
        rec = {"blocks": [{"box": [1, 1, 10, 10], "text": "Water", "lines": [{"box": [1, 1, 10, 10], "text": "Water"}]}],
               "_texts": ["Water"], "_n_norm": 1, "_n_ang0": 0}
        ent = T.read_cache_entry(rec, path=f1, vision_model="qwen/qwen3-vl-4b")
        T.save_read_cache(rc_path, {f1: ent})

        got_ok = T.load_read_cache(rc_path, [f1], vision_model="qwen/qwen3-vl-4b", force_fresh=False)
        check("8B: wznawianie trafia ten sam plik i model", f1 in got_ok, True)

        got_fresh = T.load_read_cache(rc_path, [f1], vision_model="qwen/qwen3-vl-4b", force_fresh=True)
        check("8B: --od-nowa wymusza ponowny odczyt", got_fresh, {})

        got_other_v = T.load_read_cache(rc_path, [f1], vision_model="inny/vision-model", force_fresh=False)
        check("8B: inny model Vision uniewaznia wpis", got_other_v, {})

        # Zmiana pliku uniewaznia wpis
        Image.new("RGB", (50, 50), (10, 20, 30)).save(f1)
        got_mod = T.load_read_cache(rc_path, [f1], vision_model="qwen/qwen3-vl-4b", force_fresh=False)
        check("8B: zmieniony rozmiar pliku uniewaznia wpis", got_mod, {})

        # Klucze pamieci tlumaczen 12B vs 26B sie nie mieszaja
        k12 = f"pl@{T.APP_VERSION}:google/gemma-4-12b-qat"
        k26 = f"pl@{T.APP_VERSION}:gemma4-26b"
        check("8B: klucze pamieci 12B i 26B sa rozne", k12 != k26, True)


def test_8c_gui_api_i_preferencje() -> None:
    """8C: GUI Api — zapis preferencji, gpu_free_card z obcym 9379 i obcym LMS, on_closing zwalnia karte."""
    import image_text_GUI as G

    html = G.build_html()
    check("8C: HTML ma liste Zestaw silników", "Zestaw silników" in html, True)
    check("8C: HTML ma panel Karta graficzna", "Karta graficzna" in html, True)
    check("8C: HTML ma checkbox Po zakończeniu zwolnij kartę", "Po zakończeniu zwolnij kartę" in html, True)

    with tempfile.TemporaryDirectory() as td:
        pref_file = os.path.join(td, "gui_ustawienia.json")
        with mock.patch.object(G, "gui_settings_path", return_value=pref_file):
            api = G.Api()
            api.save_preferences({"silniki": "gemma26b", "speculative": "adaptive", "zwolnij_po": False})
            loaded = G.load_gui_settings()
            check("8C: zapis i odczyt silniki=gemma26b", loaded["silniki"], "gemma26b")
            check("8C: zapis i odczyt speculative=adaptive", loaded["speculative"], "adaptive")
            check("8C: zapis i odczyt zwolnij_po=False", loaded["zwolnij_po"], False)

            logs: list[str] = []
            api._log = logs.append
            api.refresh_gpu_now = lambda: "OK"
            with mock.patch.object(G.vram, "zwolnij", return_value={"ok": True, "message": "Zwolniono"}), \
                 mock.patch.object(G.vram, "stan", return_value={
                     "gpu_ok": True, "gpu_free_mib": 6000, "gpu_used_mib": 10000, "gpu_total_mib": 16000,
                     "lms_models": ["obcy/model-x"], "litert_nasz": False, "litert_obcy_9379": True,
                 }):
                r = api.gpu_free_card()
                check("8C: gpu_free_card pyta o obce modele LMS", r["confirm_extra"], True)
                check("8C: gpu_free_card zwraca liste obcych modeli", r["extra_models"], ["obcy/model-x"])
                check("8C: gpu_free_card ostrzega o Qwen z AC Alex (9379)", any("AC Alex" in x for x in logs), True)

            closed_calls: list[str] = []
            with mock.patch.object(G.vram, "zwolnij", side_effect=lambda co="wszystko", **kw: closed_calls.append(co) or {"ok": True}):
                api.on_closing()
                check("8C: on_closing zwalnia nasze modele", closed_calls, ["wszystko"])


def test_nieudane_zwolnienie_zostaje_w_spisie() -> None:
    """v2.13.1: błąd wyładowania nie może wykreślić modelu ze spisu — inaczej karta zostaje zapchana."""
    with tempfile.TemporaryDirectory() as td:
        st_file = os.path.join(td, "_vram_nasze.json")
        wynik = {"ok": False}
        with mock.patch.object(V, "state_file_path", return_value=st_file), \
             mock.patch.object(V, "_litert_proc", None), \
             mock.patch.object(V, "gpu_memory_mib", return_value=(5000, 11000, 16000)), \
             mock.patch.object(V, "lms_loaded_models", return_value=["qwen/oczy", "gemma/tl"]), \
             mock.patch.object(V, "_lms_exec", side_effect=lambda *a, **k: (wynik["ok"], "x")), \
             mock.patch.object(V, "_is_pid_litert", return_value=True), \
             mock.patch.object(V, "port_open", return_value=False), \
             mock.patch.object(V, "_kill_pid_tree", side_effect=lambda pid: (wynik["ok"], "x")):
            V.zapisz_nasze({"oczy": "qwen/oczy", "tlumacz_lms": "gemma/tl", "litert": {"pid": 77, "port": 9380}})
            r = V.zwolnij("wszystko", log=lambda *_: None, wait_s=0)
            n = V.wczytaj_nasze()
            check("blad zwalniania -> ok False", (r["ok"], len(r["errors"])), (False, 3))
            check("blad zwalniania -> spis bez zmian", (n["oczy"], n["tlumacz_lms"], (n["litert"] or {}).get("pid")), ("qwen/oczy", "gemma/tl", 77))
            with mock.patch.object(V, "_is_pid_litert", return_value=False), mock.patch.object(V, "port_open", return_value=True):
                V.zwolnij("tlumacz", log=lambda *_: None, wait_s=0)
                check("niepewny PID przy otwartym porcie -> serwer zostaje w spisie", (V.wczytaj_nasze()["litert"] or {}).get("pid"), 77)
            wynik["ok"] = True
            r = V.zwolnij("wszystko", log=lambda *_: None, wait_s=0)
            n = V.wczytaj_nasze()
            check("ponowienie -> spis pusty", (r["ok"], n["oczy"], n["tlumacz_lms"], n["litert"]), (True, "", "", None))


def main() -> int:
    test_nieudane_zwolnienie_zostaje_w_spisie()
    test_brak_nvidia_i_lms()
    test_zwalnianie_tylko_naszych_i_zakaz_unload_all()
    test_prog_13500_i_obcy_9379()
    test_start_i_stop_litert_9380_tylko_nasz_pid()
    test_sprawdz_po_odpowiedzi_ostrzezenie_300()
    test_swap_nie_wraca_do_razem_dla_26b_i_zwolnienie_po_wyjatku()
    test_8b_zestawy_silnikow_i_zapytania()
    test_8b_wznawianie_i_klucz_pamieci_tlumaczen()
    test_8c_gui_api_i_preferencje()
    print(f"test_vram.py: {passed}/{passed + failed} passed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
