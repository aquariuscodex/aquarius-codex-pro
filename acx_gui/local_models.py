"""Local AI models in the Translator window: what holds the graphics card, which models a run needs, loading and unloading.

Reading never changes anything. Models are loaded and unloaded in LM Studio by name (never `unload --all`);
other programs on the card are only listed."""

from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

_FLAGS = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
DEFAULT_URL = "http://127.0.0.1:1234/v1"
DEFAULT_EYES, EYES_CTX, TEXT_CTX = "qwen/qwen3-vl-4b", 8192, 16384
AI_PROGRAMS = {"ollama": "Ollama", "llama-server": "llama.cpp", "koboldcpp": "KoboldCpp", "comfyui": "ComfyUI",
               "text-generation": "Text Generation WebUI", "vllm": "vLLM", "litert": "LiteRT"}


# ---------- reading ----------
def _run(cmd: list[str], timeout: float) -> tuple[bool, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=_FLAGS)
        return p.returncode == 0, ((p.stdout or "") + ("" if p.returncode == 0 else " " + (p.stderr or ""))).strip()
    except (OSError, subprocess.SubprocessError) as err:
        return False, str(err)


def parse_gpu(text: str) -> dict | None:
    """nvidia-smi line "name, used, free, total" -> MiB; None = unknown."""
    for line in (text or "").splitlines():
        parts = [x.strip() for x in line.rsplit(",", 3)]
        try:
            return {"name": re.sub(r"^NVIDIA (GeForce )?", "", parts[0]), "used": int(float(parts[1])),
                    "free": int(float(parts[2])), "total": int(float(parts[3]))}
        except (IndexError, ValueError):
            continue
    return None


def gpu() -> dict | None:
    ok, out = _run(["nvidia-smi", "--query-gpu=name,memory.used,memory.free,memory.total", "--format=csv,noheader,nounits"], 8)
    return parse_gpu(out) if ok else None


def other_programs() -> list[str]:
    ok, out = _run(["nvidia-smi", "--query-compute-apps=process_name", "--format=csv,noheader"], 8)
    names = [os.path.basename(x.strip().replace("\\", "/")).lower() for x in out.splitlines()] if ok else []
    return sorted({nice for n in names for key, nice in AI_PROGRAMS.items() if key in n})


def ram() -> dict | None:
    """Computer memory in MiB."""
    try:
        if sys.platform == "win32":
            class _M(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in (
                    "ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile", "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")]
            m = _M(dwLength=ctypes.sizeof(_M))
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return None
            total, free = m.ullTotalPhys, m.ullAvailPhys
        else:
            with open("/proc/meminfo", encoding="ascii") as fh:
                d = {k: int(v.split()[0]) * 1024 for k, _, v in (x.partition(":") for x in fh) if v.strip()}
            total, free = d["MemTotal"], d["MemAvailable"]
        return {"used": (total - free) >> 20, "free": free >> 20, "total": total >> 20}
    except Exception:
        return None


def _get_json(url: str, timeout: float = 4.0):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer local"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def server_root(api_url: str) -> str:
    p = urlsplit(api_url if "://" in (api_url or "") else DEFAULT_URL)
    return f"{p.scheme}://{p.netloc}"


def is_this_computer(api_url: str) -> bool:
    return (urlsplit(api_url or DEFAULT_URL).hostname or "").lower() in ("127.0.0.1", "localhost", "::1", "0.0.0.0")


def server_models(api_url: str) -> dict:
    """{'up', 'installed': [...], 'loaded': [...] or None}. `loaded` is None when the server does not tell (not LM Studio)."""
    root = server_root(api_url)
    try:
        data = _get_json(root + "/api/v0/models").get("data")
        rows = [m for m in data if isinstance(m, dict) and m.get("id")] if isinstance(data, list) else []
        if rows and any("state" in m for m in rows):
            rows = [m for m in rows if str(m.get("type") or "") != "embeddings"]
            return {"up": True, "installed": [str(m["id"]) for m in rows],
                    "loaded": [str(m["id"]) for m in rows if str(m.get("state")).lower() == "loaded"],
                    "vision": [str(m["id"]) for m in rows if str(m.get("type") or "") == "vlm"]}
    except Exception:
        logger.debug("LM Studio REST list not available at %s", root)
    try:
        data = _get_json(root + "/v1/models").get("data") or []
        ids = [str(m.get("id")) for m in data if isinstance(m, dict) and m.get("id")]
        return {"up": True, "installed": ids, "loaded": None, "vision": []}
    except Exception:
        return {"up": False, "installed": [], "loaded": [], "vision": []}


def same_model(a: str, b: str) -> bool:
    a, b = (re.sub(r":\d+$", "", str(x or "").strip().lower()) for x in (a, b))
    return bool(a and b) and (a == b or a.endswith("/" + b) or b.endswith("/" + a))


def aiocr_eyes(cfg: dict, app_dir: str) -> str:
    """The model that reads pictures: the user's choice, else AIOCR's default set."""
    if str(cfg.get("aiocr_vision_model") or "").strip():
        return str(cfg["aiocr_vision_model"]).strip()
    try:
        with open(os.path.join(str(cfg.get("aiocr_dir") or "") or os.path.join(app_dir, "AIOCR Translator"), "aiocr_silniki.json"), encoding="utf-8") as fh:
            sets = json.load(fh)
        return str(sets["zestawy"][sets["domyslny"]]["oczy"]).strip() or DEFAULT_EYES
    except Exception:
        return DEFAULT_EYES


def needed_models(payload: dict, cfg: dict, app_dir: str) -> list[dict]:
    """[{'role': 'text'|'eyes'|'proof', 'model', 'url', 'ctx', 'optional'}] that this run would ask a local server for."""
    val = lambda k, d="": payload.get(k) if payload.get(k) is not None else cfg.get(k, d)
    mode = str(val("ai_mode", "hybrid") or "hybrid")
    url, model = str(val("api_url") or "").strip(), str(val("model_id") or "").strip()
    local = bool(url.lower().startswith("http://") and model)
    rebuild, heal = bool(payload.get("rebuild_only")), bool(payload.get("rebuild_heal"))
    out: list[dict] = []

    def add(role, m, u, ctx, optional=False):
        if m and not any(same_model(x["model"], m) and x["url"] == u for x in out):
            out.append({"role": role, "model": m, "url": u, "ctx": ctx, "optional": optional})

    if payload.get("proofread_only"):
        if str(payload.get("pr_only_mode") or "cloud") != "cloud":
            for e in payload.get("pr_only_engines") or []:
                if isinstance(e, dict) and str(e.get("url") or "").lower().startswith("http://"):
                    add("proof", str(e.get("model") or "").strip(), str(e["url"]).strip(), TEXT_CTX)
        return out
    only_pictures = rebuild and not heal  # finished chunks are put together; AI is used at most for new pictures
    if local and mode in ("local", "hybrid"):
        pictures = str(val("image_ocr_engine", "off")) == "aiocr"
        if pictures:
            add("eyes", aiocr_eyes(cfg, app_dir), url, EYES_CTX, optional=only_pictures)
        if pictures or not only_pictures:
            add("text", model, url, TEXT_CTX, optional=only_pictures)
    return out


def with_state(needed: list[dict]) -> list[dict]:
    """Adds 'state': loaded | served | installed | missing | server_off."""
    seen: dict[str, dict] = {}
    for n in needed:
        srv = seen.setdefault(server_root(n["url"]), None) or server_models(n["url"])
        seen[server_root(n["url"])] = srv
        have = any(same_model(n["model"], m) for m in srv["installed"])
        if not srv["up"]:
            n["state"] = "server_off"
        elif srv["loaded"] is None:
            n["state"] = "served" if have else "missing"
        elif any(same_model(n["model"], m) for m in srv["loaded"]):
            n["state"] = "loaded"
        else:
            n["state"] = "installed" if have else "missing"
        n["can_load"] = is_this_computer(n["url"])
    return needed


def status(api_url: str) -> dict:
    srv = server_models(api_url or DEFAULT_URL)
    g = gpu()
    others = other_programs() if g else []
    if srv["loaded"]:  # llama-server is LM Studio's own engine then, not another program
        others = [x for x in others if x != "llama.cpp"]
    return {"ok": True, "gpu": g, "ram": ram(), "server": srv["up"], "here": is_this_computer(api_url), "loaded": srv["loaded"] or [],
            "installed": srv["installed"], "vision": srv["vision"], "others": others}


# ---------- changing ----------
def find_lms() -> str:
    exe = shutil.which("lms")
    if exe:
        return exe
    name = "lms.exe" if sys.platform == "win32" else "lms"
    for path in (os.path.join(os.path.expanduser("~"), ".lmstudio", "bin", name),
                 os.path.join(os.path.expanduser("~"), ".cache", "lm-studio", "bin", name)):
        if os.path.isfile(path):
            return path
    return ""


def load_model(model: str, api_url: str, ctx: int = TEXT_CTX) -> dict:
    """Starts the LM Studio server when it is off and loads the model. {'ok', 'code', 'detail'}"""
    model = str(model or "").strip()
    if not re.fullmatch(r"[\w./@:+-]{2,200}", model) or model.startswith("-"):
        return {"ok": False, "code": "bad_name", "detail": model[:80]}
    if not is_this_computer(api_url):
        return {"ok": False, "code": "remote", "detail": server_root(api_url)}
    lms, srv = find_lms(), server_models(api_url)
    if not srv["up"]:
        if not lms:
            return {"ok": False, "code": "no_lms", "detail": ""}
        port = urlsplit(server_root(api_url)).port or 1234
        _run([lms, "server", "start", "--port", str(port)], 60)
        for _ in range(20):
            srv = server_models(api_url)
            if srv["up"]:
                break
            time.sleep(1)
        else:
            return {"ok": False, "code": "server_off", "detail": server_root(api_url)}
    if any(same_model(model, m) for m in srv["loaded"] or []):
        return {"ok": True, "code": "already", "detail": model}
    if srv["installed"] and not any(same_model(model, m) for m in srv["installed"]):
        return {"ok": False, "code": "missing", "detail": model}
    if not lms:
        return {"ok": False, "code": "no_lms", "detail": ""}
    ok, out = _run([lms, "load", model, "--gpu", "max", "--context-length", str(max(2048, min(131072, int(ctx or TEXT_CTX)))), "--yes"], 300)
    if ok and (server_models(api_url)["loaded"] is None or any(same_model(model, m) for m in server_models(api_url)["loaded"] or [])):
        return {"ok": True, "code": "loaded", "detail": model, "free": (gpu() or {}).get("free")}
    return {"ok": False, "code": "failed", "detail": re.sub(r"\x1b\[[0-9;?]*[A-Za-z]|\s+", " ", out).strip()[-300:]}


def unload_models(models: list[str], api_url: str) -> dict:
    """Takes the named models off the card and waits until the driver gives the memory back."""
    lms = find_lms()
    if not lms:
        return {"ok": False, "code": "no_lms", "detail": ""}
    before = (gpu() or {}).get("free")
    for m in models:
        if re.fullmatch(r"[\w./@:+-]{2,200}", m) and not m.startswith("-"):
            _run([lms, "unload", m], 60)
    left: list[str] = []
    for _ in range(12):
        left = [m for m in server_models(api_url)["loaded"] or [] if m in models]
        free = (gpu() or {}).get("free")
        if not left and (before is None or free is None or free > before + 300):
            break
        time.sleep(0.5)
    after = (gpu() or {}).get("free")
    return {"ok": not left, "code": "left" if left else "freed", "detail": ", ".join(left), "free": after,
            "gained": max(0, after - before) if after is not None and before is not None else None}


class LocalModelsMixin:
    """Methods for the window (pywebview.api.models_*)."""

    def _models_url(self) -> str:
        url = str(self._cfg.get("api_url") or "").strip()
        return url if url.lower().startswith("http://") else DEFAULT_URL

    def models_status(self, api_url: str = "", model_id: str = "") -> dict:
        from acx_gui.translator_config import SCRIPT_DIR

        try:
            url = api_url if str(api_url or "").lower().startswith("http://") else self._models_url()
            st = status(url)
            st["url"], st["busy"] = url, bool(getattr(self, "_is_running", False))
            st["eyes"], st["eyes_auto"] = aiocr_eyes(self._cfg, SCRIPT_DIR), not str(self._cfg.get("aiocr_vision_model") or "").strip()
            st["text"] = str(model_id or self._cfg.get("model_id") or "").strip()
            return st
        except Exception as err:
            logger.warning("Nie udało się odczytać stanu karty i modeli: %s", err)
            return {"ok": False, "detail": str(err)}

    def models_check(self, payload: dict) -> dict:
        """Before a run: local models it needs that are not on the card."""
        from acx_gui.translator_config import SCRIPT_DIR

        try:
            rows = with_state(needed_models(payload or {}, self._cfg, SCRIPT_DIR))
        except Exception as err:
            logger.warning("Sprawdzenie modeli lokalnych pominięte: %s", err)
            rows = []
        lacking = [r for r in rows if r["state"] not in ("loaded", "served")]
        return {"rows": rows, "lacking": len(lacking), "soft": bool(lacking) and all(r["optional"] for r in lacking)}

    def models_load(self, model: str, api_url: str = "", ctx: int = TEXT_CTX) -> dict:
        try:
            return load_model(model, api_url or self._models_url(), ctx)
        except Exception as err:
            return {"ok": False, "code": "failed", "detail": str(err)[:300]}

    def models_free(self, api_url: str = "", force: bool = False) -> dict:
        """Without `force` it only says what would disappear."""
        url = api_url or self._models_url()
        if not is_this_computer(url):
            return {"ok": False, "code": "remote", "detail": server_root(url)}
        loaded = server_models(url)["loaded"] or []
        if not loaded:
            return {"ok": True, "code": "empty", "detail": ""}
        if force is not True:
            return {"ok": False, "code": "confirm", "models": loaded, "busy": bool(getattr(self, "_is_running", False))}
        return unload_models(loaded, url)

    def models_set_eyes(self, model: str) -> dict:
        from acx_gui.translator_config import save_config

        self._cfg["aiocr_vision_model"] = str(model or "").strip()[:200]
        save_config(self._cfg)
        return {"ok": True}
