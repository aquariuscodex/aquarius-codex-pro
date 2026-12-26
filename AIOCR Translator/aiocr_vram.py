"""AQUARIUS CODEX AIOCR — Strażnik karty graficznej (VRAM) i serwera LiteRT (v2.13.0, Plan 8A).

Jeden samodzielny moduł (wyłącznie biblioteka standardowa Pythona, zero importów z AC Alex),
który:
- odczytuje stan karty (`nvidia-smi`), załadowane modele LM Studio (`lms ps --json`),
  nasz serwer LiteRT (port 9380) oraz wykrywa obcy serwer na porcie 9379 (AC Alex),
- ładuje i zwalnia WYŁĄCZNIE modele/serwery należące do AIOCR (spis w `logs/_vram_nasze.json`),
- nigdy nie używa `lms unload --all` i nigdy nie zamyka procesów po samej nazwie,
- pilnuje progu wolnej pamięci (13 500 MiB przed uruchomieniem Gemmy 26B) i ostrzega przy < 300 MiB.
"""

from __future__ import annotations

import atexit
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime

LITERT_HOST = "127.0.0.1"
LITERT_PORT = 9380
ALEX_LITERT_PORT = 9379
LITERT_26B_MIN_FREE_MIB = 13500
LOW_VRAM_WARN_MIB = 300
VISION_CTX = 8192
TEXT_CTX = 16384
UNLOAD_WAIT_S = 20.0
LITERT_START_WAIT_S = 40.0

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
_lock = threading.RLock()
_litert_proc: subprocess.Popen | None = None


def app_dir() -> str:
    return os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))


def state_file_path() -> str:
    return os.path.join(app_dir(), "logs", "_vram_nasze.json")


def litert_log_path() -> str:
    return os.path.join(app_dir(), "logs", "litert_serwer.log")


def litert_config_path() -> str:
    return os.path.join(app_dir(), "logs", "_litert_aiocr_config.json")


def write_litert_config(model: str, profil: dict, path: str | None = None) -> str:
    """Tworzy dedykowany plik konfiguracyjny LiteRT (UTF-8 bez BOM), nie ruszając ~/.litert-lm/config.json."""
    cfg_path = path or litert_config_path()
    os.makedirs(os.path.dirname(cfg_path) or ".", exist_ok=True)
    mcfg: dict = {}
    if profil.get("backend"):
        mcfg["backend"] = str(profil["backend"])
    ctx = profil.get("max_num_tokens") or profil.get("ctx") or profil.get("okno")
    if ctx:
        mcfg["max_num_tokens"] = int(ctx)
    spec = profil.get("speculative_decoding")
    if spec is None:
        spec = profil.get("speculative")
    if spec is not None:
        mcfg["speculative_decoding"] = str(spec)
    if "thinking" in profil:
        mcfg["thinking"] = bool(profil["thinking"])
    else:
        mcfg["thinking"] = False
    if profil.get("vision_backend"):
        mcfg["vision_backend"] = str(profil["vision_backend"])
    payload = {"models": {str(model): mcfg}}
    tmp = cfg_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, cfg_path)
    return cfg_path


class VramError(RuntimeError):
    """Błąd ładowania lub braku pamięci VRAM (np. za mało MiB dla Gemmy 26B)."""


# ---------------------------------------------------------------------------
# Spis „co załadowaliśmy my” — logs/_vram_nasze.json (zapis atomowy)
# ---------------------------------------------------------------------------
def _empty_state() -> dict:
    return {"oczy": "", "tlumacz_lms": "", "litert": None}


def wczytaj_nasze(path: str | None = None) -> dict:
    p = path or state_file_path()
    out = _empty_state()
    if not os.path.isfile(p):
        return out
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            out["oczy"] = str(data.get("oczy") or "")
            out["tlumacz_lms"] = str(data.get("tlumacz_lms") or "")
            lt = data.get("litert")
            out["litert"] = lt if isinstance(lt, dict) and lt.get("pid") else None
    except Exception:
        pass
    return out


def zapisz_nasze(data: dict, path: str | None = None) -> bool:
    p = path or state_file_path()
    try:
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        payload = {
            "oczy": str(data.get("oczy") or ""),
            "tlumacz_lms": str(data.get("tlumacz_lms") or ""),
            "litert": data.get("litert") if isinstance(data.get("litert"), dict) else None,
            "updated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Pomocnicze: nvidia-smi, lms, porty, weryfikacja PID LiteRT
# ---------------------------------------------------------------------------
def _run_cmd(cmd: list[str], timeout: float = 15.0) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
        )
    except Exception:
        return None


def gpu_memory_mib() -> tuple[int | None, int | None, int | None]:
    """Zwraca (free_mib, used_mib, total_mib) z `nvidia-smi` lub (None, None, None)."""
    cp = _run_cmd(
        ["nvidia-smi", "--query-gpu=memory.free,memory.used,memory.total", "--format=csv,noheader,nounits"],
        timeout=8.0,
    )
    if cp is None or cp.returncode != 0 or not (cp.stdout or "").strip():
        return None, None, None
    try:
        line = cp.stdout.strip().splitlines()[0]
        parts = [int(float(x.strip())) for x in line.split(",")[:3]]
        if len(parts) == 3:
            return parts[0], parts[1], parts[2]
    except Exception:
        pass
    return None, None, None


def _parse_lms_ps_json(raw: str) -> list[str]:
    data = json.loads(raw)
    items = data if isinstance(data, list) else (data.get("models") or data.get("data") or [])
    out: list[str] = []
    for item in items:
        if isinstance(item, str):
            val = item.strip()
            if val:
                out.append(val)
        elif isinstance(item, dict):
            state = str(item.get("state") or "").lower()
            if state and state not in ("loaded", "ready", "active"):
                continue
            val = str(
                item.get("identifier")
                or item.get("modelKey")
                or item.get("id")
                or item.get("path")
                or ""
            ).strip()
            if val:
                out.append(val)
    return out


def lms_loaded_models() -> list[str] | None:
    """Lista załadowanych modeli z `lms ps --json`; None gdy brak `lms` lub błąd."""
    exe = shutil.which("lms") or "lms"
    cp = _run_cmd([exe, "ps", "--json"], timeout=10.0)
    if cp is None or cp.returncode != 0:
        return None
    raw = (cp.stdout or "").strip()
    if not raw:
        return []
    try:
        return _parse_lms_ps_json(raw)
    except Exception:
        return None


def _lms_exec(args: list[str], timeout: float = 300.0) -> tuple[bool, str]:
    """Wykonuje pojedyncze polecenie `lms ...` (nigdy `unload --all`)."""
    if len(args) >= 2 and args[0] == "unload" and "--all" in args:
        return False, "ZAKAZ: lms unload --all jest zabronione"
    exe = shutil.which("lms") or "lms"
    cp = _run_cmd([exe] + list(args), timeout=timeout)
    if cp is None:
        return False, "nie znaleziono programu lms lub błąd uruchomienia"
    out = ((cp.stdout or "") + " " + (cp.stderr or "")).strip()[:300]
    return cp.returncode == 0, out


def port_open(host: str = LITERT_HOST, port: int = LITERT_PORT, timeout: float = 0.3) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def find_litert_exe() -> str:
    exe = shutil.which("litert-lm")
    if exe:
        return exe
    home = os.path.expanduser("~")
    name = "litert-lm.exe" if sys.platform == "win32" else "litert-lm"
    candidates = [
        os.path.join(home, ".local", "bin", name),
        os.path.join(os.environ.get("APPDATA") or home, "uv", "tools", "litert-lm", "Scripts", name),
        os.path.join(os.environ.get("LOCALAPPDATA") or home, "uv", "tools", "litert-lm", "Scripts", name),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return ""


def _is_pid_litert(pid: int) -> bool:
    """Sprawdza, czy proces o podanym PID nadal istnieje i jest serwerem litert-lm."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if _litert_proc is not None and _litert_proc.pid == pid and _litert_proc.poll() is None:
        return True
    if sys.platform == "win32":
        cp = _run_cmd(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"$p = Get-CimInstance Win32_Process -Filter 'ProcessId={pid}' -ErrorAction SilentlyContinue; "
                f"if ($p) {{ ($p.Name + ' ' + $p.CommandLine) }}",
            ],
            timeout=6.0,
        )
        if cp is not None and cp.returncode == 0:
            txt = (cp.stdout or "").lower()
            return "litert" in txt or "litert_lm" in txt
        return False
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            txt = fh.read().decode("utf-8", errors="replace").lower()
        return "litert" in txt or "litert_lm" in txt
    except OSError:
        return False


def _kill_pid_tree(pid: int) -> tuple[bool, str]:
    """Zamyka wyłącznie zweryfikowany PID serwera LiteRT razem z procesami potomnymi."""
    if not isinstance(pid, int) or pid <= 0:
        return False, "nieprawidłowy PID"
    if not _is_pid_litert(pid):
        return False, f"proces PID {pid} nie istnieje lub nie jest serwerem litert-lm (nie ruszam)"
    if sys.platform == "win32":
        cp = _run_cmd(["taskkill", "/PID", str(pid), "/T", "/F"], timeout=15.0)
        if cp is not None and cp.returncode == 0:
            return True, f"zamknięto drzewo PID {pid}"
        err = (cp.stderr or cp.stdout or "").strip()[:200] if cp else "błąd taskkill"
        return False, f"nie udało się zamknąć PID {pid}: {err}"
    try:
        os.kill(pid, 15)
        time.sleep(0.5)
        if _is_pid_litert(pid):
            os.kill(pid, 9)
        return True, f"zamknięto PID {pid}"
    except OSError as e:
        return False, str(e)


def _tail_file(path: str, n: int = 300) -> str:
    try:
        with open(path, "rb") as fh:
            fh.seek(max(0, os.path.getsize(path) - 2000))
            return " ".join(fh.read().decode("utf-8", errors="replace").split())[-n:]
    except OSError:
        return ""


def _model_matches(loaded_id: str, target_id: str) -> bool:
    a = (loaded_id or "").strip().lower()
    b = (target_id or "").strip().lower()
    if not a or not b:
        return False
    if a == b:
        return True
    # LM Studio potrafi zwracać sufiksy typu ":2" albo pełną ścieżkę kończącą się nazwą modelu
    a_base = a.split(":")[0]
    b_base = b.split(":")[0]
    return a_base == b_base or a.endswith("/" + b) or b.endswith("/" + a)


# ---------------------------------------------------------------------------
# Publiczne API strażnika karty
# ---------------------------------------------------------------------------
def stan(port: int = LITERT_PORT) -> dict:
    """Stan karty i serwerów. Brak narzędzia lub błąd = None („nie wiadomo”), nigdy wyjątek."""
    free_mib, used_mib, total_mib = gpu_memory_mib()
    lms_models = lms_loaded_models()
    nasze = wczytaj_nasze()
    litert_nasz = port_open(LITERT_HOST, port)
    litert_obcy = port_open(LITERT_HOST, ALEX_LITERT_PORT)
    lt_info = nasze.get("litert") if isinstance(nasze.get("litert"), dict) else None
    lt_pid = int(lt_info["pid"]) if lt_info and lt_info.get("pid") else None
    return {
        "gpu_free_mib": free_mib,
        "gpu_used_mib": used_mib,
        "gpu_total_mib": total_mib,
        "gpu_ok": free_mib is not None,
        "lms_models": lms_models,
        "lms_ok": lms_models is not None,
        "litert_nasz": litert_nasz,
        "litert_nasz_port": int(port),
        "litert_nasz_pid": lt_pid,
        "litert_obcy_9379": litert_obcy,
        "nasze": nasze,
    }


def co_zajmuje_karte(st: dict | None = None) -> str:
    """Czytelny opis po polsku, co aktualnie zajmuje kartę graficzną."""
    s = st if isinstance(st, dict) else stan()
    parts: list[str] = []
    if s.get("litert_obcy_9379"):
        parts.append("serwer LiteRT na porcie 9379 (prawdopodobnie Qwen z AC Alex — wyłącz go w Alexie)")
    if s.get("litert_nasz"):
        parts.append(f"nasz serwer LiteRT na porcie {s.get('litert_nasz_port', LITERT_PORT)}")
    lms_m = s.get("lms_models")
    if lms_m:
        parts.append("LM Studio: " + ", ".join(lms_m))
    if not parts:
        if s.get("gpu_used_mib") is not None:
            parts.append(f"inne programy w systemie (zajęte {s['gpu_used_mib']} MiB)")
        else:
            parts.append("nie wiadomo (brak nvidia-smi i lms)")
    return "; ".join(parts)


def zaladuj_oczy(model: str, ctx: int = VISION_CTX, log=print) -> tuple[bool, str]:
    """Ładuje model Vision (oczy) przez `lms load` z kontekstem 8192 i zapisuje go w naszych."""
    model = str(model or "").strip()
    if not model:
        return False, "nie podano nazwy modelu oczu"
    with _lock:
        loaded = lms_loaded_models()
        nasze = wczytaj_nasze()
        if loaded is not None:
            existing = next((m for m in loaded if _model_matches(m, model)), None)
            if existing:
                nasze["oczy"] = existing
                zapisz_nasze(nasze)
                msg = f"Oczy już załadowane w LM Studio: {existing}"
                log(f"   VRAM: {msg}")
                return True, msg
        args = ["load", model, "--gpu", "max", "--context-length", str(int(ctx or VISION_CTX)), "--yes"]
        log(f"   VRAM: ładuję oczy {model} (kontekst {int(ctx or VISION_CTX)})…")
        ok, out = _lms_exec(args, timeout=300.0)
        if not ok:
            msg = f"nie udało się załadować oczu ({model}): {out}"
            log(f"   ❌ VRAM: {msg}")
            return False, msg
        # Sprawdź dokładny identyfikator w lms ps, żeby późniejszy unload trafił w punkt
        loaded_after = lms_loaded_models() or []
        exact = next((m for m in loaded_after if _model_matches(m, model)), model)
        nasze["oczy"] = exact
        zapisz_nasze(nasze)
        msg = f"załadowano oczy {exact}"
        log(f"   VRAM: {msg}")
        return True, msg


def _start_litert_server(port: int, model: str, min_free_mib: int, profil: dict | None = None, log=print) -> tuple[bool, str]:
    global _litert_proc
    port = int(port or LITERT_PORT)
    if port == ALEX_LITERT_PORT:
        return False, "ZAKAZ: port 9379 należy do AC Alex — AIOCR używa wyłącznie portu 9380"

    st = stan(port=port)
    nasze = st["nasze"]
    if st["litert_nasz"]:
        lt_info = nasze.get("litert") or {}
        pid = lt_info.get("pid")
        if pid and _is_pid_litert(int(pid)):
            msg = f"Nasz serwer LiteRT na porcie {port} już działa (PID {pid})"
            log(f"   VRAM: {msg}")
            return True, msg
        if _litert_proc is not None and _litert_proc.poll() is None:
            msg = f"Nasz serwer LiteRT na porcie {port} już działa (PID {_litert_proc.pid})"
            log(f"   VRAM: {msg}")
            return True, msg
        return False, f"Port {port} jest już zajęty przez nieznany proces — nie uruchamiam LiteRT."

    free_mib = st["gpu_free_mib"]
    if min_free_mib > 0 and free_mib is not None and free_mib < min_free_mib:
        brakuje = min_free_mib - free_mib
        zajmuje = co_zajmuje_karte(st)
        msg = (
            f"Za mało wolnej pamięci na karcie dla {model}: wolne {free_mib} MiB, "
            f"wymagane co najmniej {min_free_mib} MiB (brakuje {brakuje} MiB). "
            f"Kartę zajmuje: {zajmuje}."
        )
        log(f"   ❌ VRAM: {msg}")
        return False, msg

    exe = find_litert_exe()
    if not exe:
        msg = "Nie znaleziono programu litert-lm na tym komputerze."
        log(f"   ❌ VRAM: {msg}")
        return False, msg

    cmd = [exe, "serve", "--host", LITERT_HOST, "--port", str(port)]
    if isinstance(profil, dict) and any(
        k in profil for k in ("backend", "ctx", "okno", "max_num_tokens", "speculative", "speculative_decoding", "thinking", "vision_backend")
    ):
        cfg_file = write_litert_config(model, profil)
        cmd += ["--config", cfg_file]

    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV")}
    env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    log_path = litert_log_path()
    os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True)
    log(f"   VRAM: uruchamiam serwer LiteRT na porcie {port} dla {model} (wolne: {free_mib} MiB)…")
    try:
        log_fh = open(log_path, "wb")
    except OSError as e:
        return False, f"Nie można otworzyć logu {log_path}: {e}"
    try:
        _litert_proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=os.path.expanduser("~"),
            creationflags=_CREATE_NO_WINDOW,
        )
    except OSError as e:
        log_fh.close()
        return False, f"Nie udało się uruchomić litert-lm: {e}"
    finally:
        try:
            log_fh.close()
        except Exception:
            pass

    nasze["litert"] = {
        "pid": _litert_proc.pid,
        "port": port,
        "model": model,
        "started": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    zapisz_nasze(nasze)

    t0 = time.monotonic()
    while time.monotonic() - t0 < LITERT_START_WAIT_S:
        if port_open(LITERT_HOST, port, timeout=0.3):
            msg = f"Serwer LiteRT włączony na porcie {port} (PID {_litert_proc.pid})"
            log(f"   VRAM: {msg}")
            return True, msg
        if _litert_proc.poll() is not None:
            nasze["litert"] = None
            zapisz_nasze(nasze)
            tail = _tail_file(log_path)
            msg = f"Serwer LiteRT od razu się zamknął: {tail or 'brak szczegółów w logu'}"
            log(f"   ❌ VRAM: {msg}")
            return False, msg
        time.sleep(0.25)

    _kill_pid_tree(_litert_proc.pid)
    _litert_proc = None
    nasze["litert"] = None
    zapisz_nasze(nasze)
    msg = f"Serwer LiteRT nie wstał w {int(LITERT_START_WAIT_S)} s. Szczegóły: logs\\litert_serwer.log"
    log(f"   ❌ VRAM: {msg}")
    return False, msg


def zaladuj_tlumacza(profil: dict | str, log=print) -> tuple[bool, str]:
    """Ładuje tłumacza wg profilu (LM Studio albo LiteRT na porcie 9380)."""
    if isinstance(profil, str):
        prof = {"serwer": "lmstudio", "model": profil, "ctx": TEXT_CTX}
    elif isinstance(profil, dict):
        prof = dict(profil)
    else:
        return False, "nieprawidłowy profil tłumacza"

    serwer = str(prof.get("serwer") or "lmstudio").strip().lower()
    model = str(prof.get("model") or prof.get("tlumacz") or "").strip()
    if not model:
        return False, "nie podano nazwy modelu tłumacza"

    with _lock:
        if serwer == "litert":
            port = int(prof.get("port") or LITERT_PORT)
            min_free = int(prof.get("min_free_mib") if prof.get("min_free_mib") is not None else LITERT_26B_MIN_FREE_MIB)
            return _start_litert_server(port=port, model=model, min_free_mib=min_free, profil=prof, log=log)

        # LM Studio
        ctx = int(prof.get("ctx") or TEXT_CTX)
        loaded = lms_loaded_models()
        nasze = wczytaj_nasze()
        if loaded is not None:
            existing = next((m for m in loaded if _model_matches(m, model)), None)
            if existing:
                nasze["tlumacz_lms"] = existing
                zapisz_nasze(nasze)
                msg = f"Tłumacz już załadowany w LM Studio: {existing}"
                log(f"   VRAM: {msg}")
                return True, msg
        args = ["load", model, "--gpu", "max", "--context-length", str(ctx), "--yes"] if ctx > 0 else [
            "load", model, "--gpu", "max", "--yes"
        ]
        log(f"   VRAM: ładuję tłumacza {model} w LM Studio (kontekst {ctx})…")
        ok, out = _lms_exec(args, timeout=300.0)
        if not ok:
            msg = f"nie udało się załadować tłumacza ({model}): {out}"
            log(f"   ❌ VRAM: {msg}")
            return False, msg
        loaded_after = lms_loaded_models() or []
        exact = next((m for m in loaded_after if _model_matches(m, model)), model)
        nasze["tlumacz_lms"] = exact
        zapisz_nasze(nasze)
        msg = f"załadowano tłumacza {exact}"
        log(f"   VRAM: {msg}")
        return True, msg


def _wait_for_vram_release(free_before: int | None, port_closed: int | None, wait_s: float) -> int | None:
    """Czeka do `wait_s` sekund, aż pamięć naprawdę wróci i port 9380 się zamknie."""
    if wait_s <= 0:
        return gpu_memory_mib()[0]
    t0 = time.monotonic()
    last_free = gpu_memory_mib()[0]
    stable_ticks = 0
    while time.monotonic() - t0 < wait_s:
        port_done = True if port_closed is None else (not port_open(LITERT_HOST, port_closed, timeout=0.2))
        cur_free = gpu_memory_mib()[0]
        if cur_free is None:
            if port_done:
                return None
            time.sleep(0.25)
            continue
        if port_done:
            if free_before is None or cur_free >= free_before + 200:
                if last_free is not None and abs(cur_free - last_free) < 50:
                    stable_ticks += 1
                    if stable_ticks >= 2:
                        return cur_free
                else:
                    stable_ticks = 0
            elif time.monotonic() - t0 >= 2.0 and last_free is not None and abs(cur_free - last_free) < 30:
                # Pamięć się nie zmienia (np. model był już wyładowany albo mały)
                return cur_free
        last_free = cur_free
        time.sleep(0.5)
    return gpu_memory_mib()[0]


def zwolnij(co: str = "wszystko", log=print, wait_s: float = UNLOAD_WAIT_S) -> dict:
    """Zwalnia wyłącznie nasze modele/serwery: `oczy`, `tlumacz` albo `wszystko`.

    Nigdy nie wywołuje `lms unload --all` i nigdy nie dotyka portu 9379 (AC Alex).
    """
    global _litert_proc
    target = str(co or "wszystko").strip().lower()
    if target not in ("oczy", "tlumacz", "wszystko"):
        target = "wszystko"

    with _lock:
        free_before = gpu_memory_mib()[0]
        nasze = wczytaj_nasze()
        freed: list[str] = []
        errors: list[str] = []
        closed_port: int | None = None

        # 1. Oczy (LM Studio)
        if target in ("oczy", "wszystko") and nasze.get("oczy"):
            m = nasze["oczy"]
            loaded = lms_loaded_models()
            nadal = False  # v2.13.1: nieudane wyładowanie zostaje w spisie, żeby dało się je ponowić
            if loaded is None or any(_model_matches(x, m) for x in loaded):
                ok, out = _lms_exec(["unload", m], timeout=60.0)
                if ok:
                    freed.append(f"oczy:{m}")
                else:
                    errors.append(f"unload {m}: {out}")
                    nadal = True
            if not nadal:
                nasze["oczy"] = ""

        # 2. Tłumacz (LM Studio)
        if target in ("tlumacz", "wszystko") and nasze.get("tlumacz_lms"):
            m = nasze["tlumacz_lms"]
            loaded = lms_loaded_models()
            nadal = False  # v2.13.1: nieudane wyładowanie zostaje w spisie, żeby dało się je ponowić
            if loaded is None or any(_model_matches(x, m) for x in loaded):
                ok, out = _lms_exec(["unload", m], timeout=60.0)
                if ok:
                    freed.append(f"tlumacz:{m}")
                else:
                    errors.append(f"unload {m}: {out}")
                    nadal = True
            if not nadal:
                nasze["tlumacz_lms"] = ""

        # 3. Tłumacz (nasz serwer LiteRT na 9380)
        if target in ("tlumacz", "wszystko"):
            lt_info = nasze.get("litert") if isinstance(nasze.get("litert"), dict) else None
            pid = int(lt_info["pid"]) if lt_info and lt_info.get("pid") else (
                _litert_proc.pid if _litert_proc is not None and _litert_proc.poll() is None else None
            )
            port = int(lt_info.get("port") or LITERT_PORT) if lt_info else LITERT_PORT
            nadal = False  # v2.13.1: serwer, którego nie udało się zamknąć, zostaje w spisie
            if pid and port != ALEX_LITERT_PORT:
                if _is_pid_litert(pid):
                    ok, out = _kill_pid_tree(pid)
                    if ok:
                        freed.append(f"litert:{port}(PID {pid})")
                        closed_port = port
                    else:
                        errors.append(out)
                        nadal = True
                elif port_open(LITERT_HOST, port):
                    errors.append(f"port {port} nadal działa, ale nie udało się potwierdzić, że to nasz serwer (PID {pid})")
                    nadal = True
                if not nadal:
                    _litert_proc = None
            if not nadal:
                nasze["litert"] = None

        zapisz_nasze(nasze)

        if freed:
            free_after = _wait_for_vram_release(free_before, closed_port, wait_s=wait_s)
        else:
            free_after = gpu_memory_mib()[0]

        delta = (free_after - free_before) if (free_before is not None and free_after is not None) else None
        if errors and freed:
            log("   ⚠️ VRAM: nie wszystko udało się zwolnić: " + "; ".join(errors))
        if freed:
            mem_txt = (
                f"wolne {free_before} → {free_after} MiB ({delta:+d} MiB)"
                if delta is not None
                else "pamięć GPU: nie wiadomo"
            )
            msg = f"Zwolniono ({', '.join(freed)}); {mem_txt}"
            log(f"   VRAM: {msg}")
        elif errors:
            msg = "Błędy zwalniania: " + "; ".join(errors)
            log(f"   ⚠️ VRAM: {msg}")
        else:
            msg = "Brak naszych modeli do zwolnienia."

        return {
            "ok": len(errors) == 0,
            "freed": freed,
            "errors": errors,
            "free_before_mib": free_before,
            "free_after_mib": free_after,
            "delta_mib": delta,
            "message": msg,
        }


def zwolnij_obce_lms(models: list[str], log=print, wait_s: float = UNLOAD_WAIT_S) -> dict:
    """Wyładowuje wskazane jawnie modele z LM Studio (po potwierdzeniu przez użytkownika w GUI).

    Nadal nigdy nie używa `lms unload --all` i nie dotyka portu 9379.
    """
    with _lock:
        free_before = gpu_memory_mib()[0]
        freed: list[str] = []
        errors: list[str] = []
        for m in models or []:
            ms = str(m or "").strip()
            if not ms:
                continue
            ok, out = _lms_exec(["unload", ms], timeout=60.0)
            if ok:
                freed.append(ms)
            else:
                errors.append(f"unload {ms}: {out}")
        free_after = _wait_for_vram_release(free_before, None, wait_s=wait_s) if freed else gpu_memory_mib()[0]
        delta = (free_after - free_before) if (free_before is not None and free_after is not None) else None
        msg = (
            f"Wyładowano z LM Studio: {', '.join(freed)}"
            + (f" (wolne {free_before} → {free_after} MiB)" if delta is not None else "")
            if freed
            else ("Błędy: " + "; ".join(errors) if errors else "Brak modeli do wyładowania.")
        )
        if freed or errors:
            log(f"   VRAM: {msg}")
        return {
            "ok": len(errors) == 0,
            "freed": freed,
            "errors": errors,
            "free_before_mib": free_before,
            "free_after_mib": free_after,
            "delta_mib": delta,
            "message": msg,
        }


def posprzataj_po_awarii(log=print) -> dict:
    """Jeśli po poprzednim uruchomieniu zostały wpisy w `_vram_nasze.json`, zwalnia je."""
    nasze = wczytaj_nasze()
    if not (nasze.get("oczy") or nasze.get("tlumacz_lms") or nasze.get("litert")):
        return {"ok": True, "freed": [], "errors": [], "message": "Czysto — brak pozostałości po awarii."}
    log("   VRAM: wykryto pozostałości z poprzedniego uruchomienia — sprzątam…")
    return zwolnij("wszystko", log=log)


def sprawdz_po_odpowiedzi(log=print) -> int | None:
    """Zapisuje w logu ile wolnej pamięci zostało po pierwszej odpowiedzi; < 300 MiB = ostrzeżenie."""
    free_mib = gpu_memory_mib()[0]
    if free_mib is None:
        log("   VRAM (po odpowiedzi): nie wiadomo (brak nvidia-smi)")
        return None
    if free_mib < LOW_VRAM_WARN_MIB:
        log(f"   ⚠️ VRAM (po odpowiedzi): zostało tylko {free_mib} MiB (< {LOW_VRAM_WARN_MIB} MiB)!")
    else:
        log(f"   VRAM (po odpowiedzi): zostało wolne {free_mib} MiB")
    return free_mib


def _on_exit() -> None:
    global _litert_proc
    try:
        if _litert_proc is not None and _litert_proc.poll() is None:
            _kill_pid_tree(_litert_proc.pid)
            _litert_proc = None
            nasze = wczytaj_nasze()
            if nasze.get("litert"):
                nasze["litert"] = None
                zapisz_nasze(nasze)
    except Exception:
        pass


atexit.register(_on_exit)
