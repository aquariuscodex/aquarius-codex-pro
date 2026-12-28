"""
AQUARIUS CODEX PRO — AIOCR · GUI  v2.13.0 (Plan 8C) + wygląd v2.2.0 PRO
v2.2.0 (PRO): wygląd jak Hybrid AI Book Translator (pasek menu, nagłówek z logo i wersją), interfejs w 4 językach
         (i18n/aiocr_{pl,en,ru,zh}.json, wybór zapamiętywany), menu „Wsparcie ❤️” (Ko-fi, strona, GitHub, TikTok)
         oraz wbudowany poradnik „📘 Jak korzystać”. Silnik i jego wersja (APP_VERSION) bez zmian.
v2.13.0: wybór zestawu silników (Gemma 12B / Gemma 26B po kolei), panel „Karta graficzna” z paskiem VRAM
         odświeżanym co 5 s w tle, ręczne ładowanie/zwalnianie karty z ochroną portu 9379 (AC Alex),
         zapamiętywanie ustawień, zwalnianie naszych modeli przy ZATRZYMAJ i zamknięciu okna.
v2.1.1: przycisk ⏹ ZATRZYMAJ — miękkie przerwanie po bieżącej ilustracji (threading.Event -> engine.run(stop=...)).
"""
import base64
import json
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import webbrowser

import webview

import aiocr_translate as engine
import aiocr_vram as vram


def app_dir():
    return os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))


GUI_LANGS = ("pl", "en", "ru", "zh")
SUPPORT_URLS = {
    "kofi": "https://ko-fi.com/jogin87",
    "www": "https://www.aquariuscodex.com",
    "github": "https://github.com/aquariuscodex/aquarius-codex-pro",
    "tiktok": "https://www.tiktok.com/@jogin87",
}


def load_i18n(lang: str) -> dict:
    """Teksty okna z i18n/aiocr_<lang>.json; brak pliku/klucza = polski tekst wpisany w HTML."""
    lang = lang if lang in GUI_LANGS else "pl"
    p = os.path.join(app_dir(), "i18n", f"aiocr_{lang}.json")
    try:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def logo_html() -> str:
    p = os.path.join(app_dir(), "assets", "aiocr_logo.png")
    try:
        with open(p, "rb") as fh:
            b64 = base64.b64encode(fh.read()).decode("ascii")
        return f'<img class="logo-img" src="data:image/png;base64,{b64}" alt="Aquarius Codex Pro">'
    except Exception:
        return ""


def gui_settings_path():
    return os.path.join(app_dir(), "logs", "gui_ustawienia.json")


def load_gui_settings() -> dict:
    p = gui_settings_path()
    out = {"silniki": "gemma12b", "speculative": "off", "zwolnij_po": True, "tryb_modeli": "auto", "jakosc": "wylacz", "gui_lang": "pl"}
    if not os.path.isfile(p):
        return out
    try:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict):
            if d.get("silniki") in ("gemma12b", "gemma26b"):
                out["silniki"] = d["silniki"]
            if d.get("speculative") in ("off", "adaptive"):
                out["speculative"] = d["speculative"]
            if isinstance(d.get("zwolnij_po"), bool):
                out["zwolnij_po"] = d["zwolnij_po"]
            if d.get("tryb_modeli") in ("auto", "razem", "po-kolei"):
                out["tryb_modeli"] = d["tryb_modeli"]
            if d.get("jakosc") in ("wylacz", "auto", "zawsze"):
                out["jakosc"] = d["jakosc"]
            if d.get("gui_lang") in GUI_LANGS:
                out["gui_lang"] = d["gui_lang"]
    except Exception:
        pass
    return out


def save_gui_settings(data: dict) -> None:
    p = gui_settings_path()
    try:
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
    except Exception:
        pass


HTML_CONTENT = """
<!DOCTYPE html>
<html lang="pl"><head><meta charset="UTF-8"><style>
:root{--bg-input:#060f1d;--panel:rgba(13,34,57,.88);--border:rgba(56,189,248,.32);--accent:#38bdf8;--gold:#f5c754;--text-main:#e2f1ff;--muted:#9bc0e0;--warn:#fbbf24;--err:#f87171;--ok:#4ade80}
*{box-sizing:border-box}
html,body{margin:0;padding:0;height:100%;color:var(--text-main);font-family:'Segoe UI',system-ui,sans-serif}
html{background:#061221}
body{background:radial-gradient(circle at 18% 12%,#133252 0%,#091a2e 55%,#061221 100%);display:flex;flex-direction:column;min-height:100vh;overflow-y:auto}
.topbar{display:flex;justify-content:space-between;align-items:center;background:rgba(5,15,28,.85);border-bottom:1px solid rgba(56,189,248,.25);padding:5px 16px;font-size:13px;flex-shrink:0;position:sticky;top:0;z-index:50}
.menu-left{display:flex;gap:12px;align-items:center}
.menu-item{position:relative;cursor:pointer;color:#cde4f7;padding:4px 8px;border-radius:6px}
.menu-item:hover{background:rgba(56,189,248,.15);color:#fff}
.dropdown{display:none;position:absolute;top:100%;left:0;min-width:230px;background:#0d2239;border:1px solid var(--accent);border-radius:10px;box-shadow:0 10px 28px rgba(0,0,0,.6);padding:6px 0;z-index:100}
.menu-item:hover .dropdown{display:block}
.dropdown div{padding:8px 14px;color:#e2f1ff;cursor:pointer;white-space:nowrap}
.dropdown div:hover{background:#16426b;color:#fff}
.dropdown div.active{color:var(--gold);font-weight:700}
.dropdown hr{border:none;border-top:1px solid rgba(56,189,248,.2);margin:4px 0}
.topbar-right{color:#8ec5e8;font-weight:600;font-size:12.5px}
.container{flex:1;display:flex;flex-direction:column;padding:10px 18px 12px;gap:10px;min-height:0}
.header{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-shrink:0}
.header-title{font-size:24px;font-weight:800;letter-spacing:.6px;color:#fff;display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.ver-pill{font-size:12px;font-weight:700;letter-spacing:.3px;color:#bae6fd;border:1px solid rgba(56,189,248,.55);background:rgba(56,189,248,.12);border-radius:999px;padding:2px 9px}
.header-sub{font-size:13px;color:var(--muted);margin-top:3px}
.logo-img{height:58px;width:auto;object-fit:contain}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:12px;flex-shrink:0}
.panel{background:linear-gradient(145deg,rgba(16,44,74,.85),rgba(9,28,49,.9));border:1px solid var(--border);border-radius:14px;padding:11px 14px;min-width:0}
.panel h3{margin:0 0 9px 0;font-size:12px;color:var(--gold);text-transform:uppercase;letter-spacing:1px;display:flex;justify-content:space-between;align-items:center;gap:8px}
button{background:rgba(6,19,34,.85);color:var(--text-main);border:1px solid var(--border);padding:7px 9px;border-radius:8px;cursor:pointer;font-weight:600;width:100%;margin-bottom:6px;font-size:12.5px;font-family:inherit}
button:hover:not(:disabled){border-color:var(--gold);background:#16426b}
button:disabled{opacity:.45;cursor:not-allowed}
.path-label{font-size:11.5px;color:var(--accent);margin:0 0 8px 2px;word-break:break-all;min-height:14px;font-weight:600}
.row2{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.btn-row{display:flex;gap:10px;flex-shrink:0}
.btn-row button{margin-bottom:0}
#btn-start{flex:3;background:linear-gradient(180deg,#1680c2 0%,#0c588c 100%);border:2px solid #5ee2ff;color:#fff;font-size:15px;font-weight:800;letter-spacing:.5px;padding:11px}
#btn-start:hover:not(:disabled){border-color:var(--gold)}
#btn-start:disabled{background:#1b2a3a;border-color:#2c4258;color:#7d8fa3}
#btn-stop{flex:1;background:linear-gradient(180deg,#8b1a2b,#5c0f1c);color:#fff;font-size:14px;font-weight:800;padding:11px;border:2px solid #f87171}
#btn-stop:disabled{background:#1b2a3a;color:#7d8fa3;border-color:#2c4258}
label{display:block;font-size:11.5px;color:var(--muted);margin-bottom:3px}
select,input[type=text]{width:100%;padding:6px 8px;background:var(--bg-input);color:var(--text-main);border:1px solid rgba(56,189,248,.45);border-radius:7px;margin-bottom:7px;font-size:12.5px;font-family:inherit}
select:focus,input[type=text]:focus{outline:none;border-color:var(--gold)}
select option{background:#081728}
select:disabled{opacity:.65;cursor:not-allowed}
.gpu-panel{flex-shrink:0}
.gpu-top{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:7px}
.gpu-bar-wrap{flex:1 1 220px;min-width:180px}
.gpu-bar-label{display:flex;justify-content:space-between;font-size:11.5px;color:#b8d4e8;margin-bottom:3px}
.gpu-bar{width:100%;height:10px;background:var(--bg-input);border:1px solid var(--border);border-radius:5px;overflow:hidden}
.gpu-bar-fill{height:100%;width:0%;background:linear-gradient(90deg,#22c55e,#38bdf8);transition:width .3s}
.gpu-bar-fill.warn{background:linear-gradient(90deg,#f59e0b,#f97316)}
.gpu-bar-fill.full{background:linear-gradient(90deg,#ef4444,#f43f5e)}
.gpu-loaded{flex:1 1 260px;font-size:11.5px;color:#9cc2db;background:var(--bg-input);border:1px solid var(--border);border-radius:7px;padding:5px 8px;min-height:24px;word-break:break-word}
.gpu-actions{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.gpu-actions button{width:auto;margin-bottom:0;flex:0 0 auto;padding:6px 10px}
.gpu-mode-wrap{display:flex;align-items:center;gap:6px;margin-left:auto;flex-wrap:wrap}
.gpu-mode-wrap label{margin:0;white-space:nowrap}
.gpu-mode-wrap select{width:auto;margin:0;min-width:165px}
.chk-inline{display:flex;align-items:center;gap:5px;font-size:11.5px;color:#b8d4e8;cursor:pointer;user-select:none;text-transform:none;letter-spacing:0;margin:0}
.chk-inline input{margin:0}
.progress-container{width:100%;background:var(--bg-input);border-radius:6px;height:10px;border:1px solid var(--border);flex-shrink:0;overflow:hidden}
.progress-bar{height:100%;background:linear-gradient(90deg,#38bdf8,#f5c754);width:0%;transition:width .3s}
*{user-select:none}input,select{user-select:text}
.log-wrap{flex:1 1 120px;display:flex;flex-direction:column;min-height:110px;background:rgba(6,15,29,.92);border:1px solid var(--border);border-radius:12px;overflow:hidden}
.log-head{display:flex;justify-content:space-between;align-items:center;padding:5px 10px;border-bottom:1px solid var(--border);font-size:12.5px;color:var(--muted);font-weight:600}
.log-head button{width:auto;margin:0 0 0 6px;padding:3px 8px;font-size:12px}
.log-line{margin-bottom:2px}.log-time{color:#5f86a8;margin-right:6px}
.log-box,.log-box *{user-select:text !important;cursor:text}
.log-box{flex-grow:1;padding:8px 10px;overflow-y:auto;font-family:Consolas,monospace;font-size:12px;color:#a0c0d0;white-space:pre-wrap}
.log-error{color:var(--err)}.log-success{color:var(--ok)}.log-warn{color:var(--warn)}
.footer{display:flex;justify-content:space-between;align-items:center;font-size:11.5px;color:#6f93b3;flex-shrink:0;padding:0 2px}
.footer a{color:#8ec5e8;cursor:pointer;text-decoration:none;margin-left:10px}
.footer a:hover{color:var(--gold)}
.modal-overlay{display:none;position:fixed;inset:0;padding:12px;background:rgba(3,10,18,.78);backdrop-filter:blur(4px);align-items:center;justify-content:center;z-index:200}
.modal-overlay.open{display:flex}
.modal-card{width:700px;max-width:calc(100% - 20px);max-height:calc(100% - 20px);background:#0d2239;border:1.5px solid var(--accent);border-radius:16px;display:flex;flex-direction:column;overflow:hidden}
.modal-head{flex-shrink:0;padding:13px 20px;background:#081728;border-bottom:1px solid rgba(56,189,248,.25);font-size:16px;font-weight:700;color:var(--gold)}
.modal-body{flex:1;min-height:0;padding:14px 22px;overflow-y:auto;font-size:13.5px;line-height:1.55;color:#e2f1ff;user-select:text}
.modal-body *{user-select:text}
.modal-body h4{color:var(--accent);margin:14px 0 4px;font-size:14px}
.modal-body h4:first-child{margin-top:2px}
.modal-body ol,.modal-body ul{margin:4px 0 6px 20px;padding:0}
.modal-body li{margin-bottom:3px}
.modal-body code{background:#081728;border:1px solid rgba(56,189,248,.25);border-radius:4px;padding:0 4px;font-size:12.5px}
.modal-body .note{border-left:3px solid var(--gold);background:rgba(245,199,84,.08);padding:7px 10px;border-radius:6px;margin:8px 0}
.modal-foot{flex-shrink:0;padding:10px 20px;display:flex;justify-content:flex-end;gap:10px;background:#081728;border-top:1px solid rgba(56,189,248,.2)}
.modal-foot button{width:auto;margin:0;padding:7px 18px}
@media (max-width:820px){
 .container{padding:8px 10px;gap:8px}
 .header-title{font-size:19px}
 .logo-img{height:44px}
 .grid{grid-template-columns:1fr;gap:8px}
 .panel{padding:8px 10px}
 .gpu-mode-wrap{margin-left:0}
}
</style></head><body>
<div class="topbar">
 <div class="menu-left">
  <div class="menu-item"><span data-i18n="m_info">Informacje</span>
   <div class="dropdown">
    <div onclick="openModal('guide')" data-i18n="m_guide">📘 Jak korzystać</div>
    <div onclick="openModal('about')" data-i18n="m_about">ℹ️ O programie i wersja</div>
    <hr>
    <div onclick="openLogs()" data-i18n="m_logs">📂 Folder z logami</div>
   </div>
  </div>
  <div class="menu-item"><span data-i18n="m_lang">Język 🌐</span>
   <div class="dropdown" id="lang-dropdown">
    <div data-gl="pl" onclick="setGuiLang('pl')">🇵🇱 Polski</div>
    <div data-gl="en" onclick="setGuiLang('en')">🇬🇧 English</div>
    <div data-gl="ru" onclick="setGuiLang('ru')">🇷🇺 Русский</div>
    <div data-gl="zh" onclick="setGuiLang('zh')">🇨🇳 中文</div>
   </div>
  </div>
  <div class="menu-item"><span data-i18n="m_support">Wsparcie ❤️</span>
   <div class="dropdown">
    <div onclick="openUrl('kofi')" data-i18n="m_kofi">☕ Postaw kawę (Ko-fi)</div>
    <div onclick="openUrl('www')" data-i18n="m_www">🌐 Strona aquariuscodex.com</div>
    <div onclick="openUrl('github')" data-i18n="m_github">📂 GitHub</div>
    <div onclick="openUrl('tiktok')" data-i18n="m_tiktok">🎵 TikTok (@jogin87)</div>
   </div>
  </div>
 </div>
 <div class="topbar-right">AIOCR Translator v__VERSION__ · Aquarius Codex Pro</div>
</div>

<div class="container">
<div class="header">
 <div>
  <div class="header-title">AIOCR TRANSLATOR <span class="ver-pill">v__VERSION__</span></div>
  <div class="header-sub" data-i18n="hdr_sub">Aquarius Codex Pro · tłumaczenie napisów na ilustracjach, wykresach i schematach</div>
 </div>
 __LOGO__
</div>

<div class="grid">
 <div class="panel"><h3 data-i18n="p_folders">Foldery i język</h3>
  <button onclick="selectFolder('input')" data-i18n="btn_input">📁 Folder z ilustracjami</button><div id="input-path" class="path-label" data-i18n="not_selected">Nie wybrano</div>
  <button onclick="selectFolder('output')" data-i18n="btn_output">📁 Folder docelowy</button><div id="output-path" class="path-label" data-i18n="out_default">Nie wybrano (domyślnie: _aiocr_[kod języka] obok ilustracji, np. _aiocr_pl)</div>
  <label for="context" data-i18n="lbl_context">Dziedzina (kontekst dla tłumacza):</label><input id="context" type="text" value="" placeholder="auto — dobierana z audytu obrazka (np. chemistry textbook)" data-i18n-ph="ph_context">
  <div class="row2">
   <div><label for="lang-select" data-i18n="lbl_target">Język docelowy:</label>
    <select id="lang-select"><option value="pl" data-i18n="tl_pl">Polski</option><option value="en" data-i18n="tl_en">Angielski</option><option value="de" data-i18n="tl_de">Niemiecki</option><option value="fr" data-i18n="tl_fr">Francuski</option><option value="es" data-i18n="tl_es">Hiszpański</option><option value="it" data-i18n="tl_it">Włoski</option><option value="cs" data-i18n="tl_cs">Czeski</option><option value="uk" data-i18n="tl_uk">Ukraiński</option></select>
   </div>
   <div><label for="jakosc" data-i18n="lbl_quality">Poprawa jakości przed detekcją:</label>
    <select id="jakosc"><option value="wylacz" selected data-i18n="q_off">Wyłącz (zalecane)</option><option value="auto" data-i18n="q_auto">Auto (wg audytu)</option><option value="zawsze" data-i18n="q_always">Zawsze (eksperymentalne)</option></select>
   </div>
  </div>
 </div>
 <div class="panel"><h3 data-i18n="p_models">Modele</h3>
  <label for="silniki" data-i18n="lbl_engines">Zestaw silników:</label>
  <select id="silniki" onchange="onEngineChange()">
   <option value="gemma12b" data-i18n="eng_12b">Qwen-VL + Gemma 12B (jak dotąd)</option>
   <option value="gemma26b" data-i18n="eng_26b">Qwen-VL + Gemma 26B (szybki, po kolei)</option>
  </select>
  <div class="row2">
   <div><label for="api-url" data-i18n="lbl_api">Adres API (LM Studio):</label><input id="api-url" type="text" value="__API__"></div>
   <div><label for="detector" data-i18n="lbl_detector">Detektor tekstu:</label>
    <select id="detector"><option value="hybrid" data-i18n="det_hybrid">Hybrydowy (DBNet + Piksele)</option><option value="pixel" data-i18n="det_pixel">Klasyczny (Tylko piksele)</option></select>
   </div>
  </div>
  <div class="row2">
   <div><label for="vision" data-i18n="lbl_vision">Odczyt napisów (Vision):</label><input id="vision" type="text" value="__VISION__"></div>
   <div><label for="translator" data-i18n="lbl_translator">Tłumacz:</label><input id="translator" type="text" value="__TRANSLATE__"></div>
  </div>
  <div class="row2">
   <div><label for="tryb-modeli" data-i18n="lbl_vram_mode">Tryb modelów VRAM:</label>
    <select id="tryb-modeli" onchange="savePrefs()"><option value="auto" data-i18n="vm_auto">Auto (decyzja z VRAM)</option><option value="razem" data-i18n="vm_together">Razem (oba w VRAM)</option><option value="po-kolei" data-i18n="vm_seq">Po kolei (4 passy)</option></select>
   </div>
   <div style="display:flex;align-items:flex-end"><button id="btn-check" onclick="checkModels()" data-i18n="btn_check">🔌 Sprawdź połączenie</button></div>
  </div>
 </div>
</div>

<div class="panel gpu-panel">
 <h3><span data-i18n="p_gpu">Karta graficzna (VRAM)</span>
  <label class="chk-inline"><input type="checkbox" id="chk-free-after" checked onchange="savePrefs()"> <span data-i18n="chk_free">Po zakończeniu zwolnij kartę</span></label>
 </h3>
 <div class="gpu-top">
  <div class="gpu-bar-wrap">
   <div class="gpu-bar-label"><span id="gpu-bar-text" data-i18n="gpu_checking">Sprawdzanie karty…</span><span id="gpu-free-text"></span></div>
   <div class="gpu-bar"><div id="gpu-bar-fill" class="gpu-bar-fill"></div></div>
  </div>
  <div id="gpu-loaded" class="gpu-loaded" data-i18n="gpu_loaded_checking">Załadowane: sprawdzanie…</div>
 </div>
 <div class="gpu-actions">
  <button class="gpu-btn" id="btn-load-eyes" onclick="gpuLoadEyes()" data-i18n="btn_eyes">👁 Załaduj oczy</button>
  <button class="gpu-btn" id="btn-load-trans" onclick="gpuLoadTranslator()" data-i18n="btn_trans">🌐 Załaduj tłumacza</button>
  <button class="gpu-btn" id="btn-free-gpu" onclick="gpuFreeCard()" data-i18n="btn_free">🧹 Zwolnij kartę</button>
  <button class="gpu-btn" id="btn-bench-26b" onclick="gpuMeasure26b()" data-i18n="btn_bench">⏱ Zmierz szybkość</button>
  <div class="gpu-mode-wrap">
   <label for="speculative" data-i18n="lbl_spec">Tryb Gemmy 26B:</label>
   <select id="speculative" onchange="savePrefs()">
    <option value="off" data-i18n="spec_off">off (najszybszy w pomiarach)</option>
    <option value="adaptive">adaptive</option>
   </select>
  </div>
 </div>
</div>

<div class="btn-row">
 <button id="btn-start" onclick="startProcessing()">▶ TŁUMACZ ILUSTRACJE</button>
 <button id="btn-stop" onclick="stopProcessing()" disabled>⏹ ZATRZYMAJ</button>
</div>
<div class="progress-container"><div id="progress-bar" class="progress-bar"></div></div>
<div class="log-wrap">
 <div class="log-head"><span data-i18n="log_title">📋 Postęp (logi na żywo)</span><span>
  <button id="btn-copy-logs" onclick="copyLogs()" title="Kopiuj logi do schowka" data-i18n-title="t_copy">📋</button>
  <button onclick="openLogs()" title="Otwórz folder z logami" data-i18n-title="t_logs">📂</button>
  <button onclick="clearLogs()" title="Wyczyść okno logów" data-i18n-title="t_clear">🗑</button></span></div>
 <div class="log-box" id="log-box"></div>
</div>
<div class="footer"><span>© Michał Chałupczak (@jogin87) · Non-Commercial License</span><span><a onclick="openModal('guide')" data-i18n="m_guide">📘 Jak korzystać</a><a onclick="openUrl('kofi')" data-i18n="f_kofi">☕ Ko-fi</a></span></div>
</div>

<div class="modal-overlay" id="modal" onclick="if(event.target===this)closeModal()">
 <div class="modal-card">
  <div class="modal-head" id="modal-title"></div>
  <div class="modal-body" id="modal-body"></div>
  <div class="modal-foot"><button onclick="closeModal()" data-i18n="btn_close">Zamknij</button></div>
 </div>
</div>

<script>
const ENGINES = __ENGINES_JSON__;
const APP_VERSION = "__VERSION__";
let I18N = {};
let GUI_LANG = 'pl';
function T(k, d){ return (I18N && I18N[k] !== undefined) ? I18N[k] : d; }
function fmt(s, o){ return String(s).replace(/\\{(\\w+)\\}/g, (m, k) => (o && o[k] !== undefined) ? o[k] : m); }
function applyI18n(){
 document.querySelectorAll('[data-i18n]').forEach(el => {
  const k = el.getAttribute('data-i18n');
  if(el.dataset.def === undefined) el.dataset.def = el.textContent;
  el.textContent = T(k, el.dataset.def);
 });
 document.querySelectorAll('[data-i18n-ph]').forEach(el => {
  if(el.dataset.defPh === undefined) el.dataset.defPh = el.getAttribute('placeholder') || '';
  el.setAttribute('placeholder', T(el.getAttribute('data-i18n-ph'), el.dataset.defPh));
 });
 document.querySelectorAll('[data-i18n-title]').forEach(el => {
  if(el.dataset.defTitle === undefined) el.dataset.defTitle = el.getAttribute('title') || '';
  el.setAttribute('title', T(el.getAttribute('data-i18n-title'), el.dataset.defTitle));
 });
 document.querySelectorAll('#lang-dropdown [data-gl]').forEach(el => el.classList.toggle('active', el.dataset.gl === GUI_LANG));
 document.documentElement.lang = GUI_LANG;
 const b = document.getElementById('btn-start'); if(b && !b.disabled) b.textContent = T('btn_start', '▶ TŁUMACZ ILUSTRACJE');
 const s = document.getElementById('btn-stop'); if(s && s.disabled) s.textContent = T('btn_stop', '⏹ ZATRZYMAJ');
 ['input','output'].forEach(t => { const el = document.getElementById(t + '-path'); if(el && el.dataset.picked) el.textContent = el.dataset.picked; });
}
async function setGuiLang(lang){
 try{
  const d = await window.pywebview.api.set_gui_lang(lang);
  if(d && d.strings){ I18N = d.strings; GUI_LANG = d.lang || lang; applyI18n(); }
 }catch(e){}
}
function openUrl(k){ try{ window.pywebview.api.open_url(k); }catch(e){} }
function openModal(kind){
 const title = document.getElementById('modal-title'), body = document.getElementById('modal-body');
 if(kind === 'guide'){ title.textContent = T('guide_title', '📘 Jak korzystać z AIOCR Translator'); body.innerHTML = T('guide_html', ''); }
 else { title.textContent = T('about_title', 'ℹ️ O programie'); body.innerHTML = fmt(T('about_html', ''), {v: APP_VERSION}); }
 document.getElementById('modal').classList.add('open');
}
function closeModal(){ document.getElementById('modal').classList.remove('open'); }
document.addEventListener('keydown', e => { if(e.key === 'Escape') closeModal(); });
function addLog(t){const b=document.getElementById('log-box');const e=document.createElement('div');
 e.className='log-line'+((t.includes('❌')||t.includes('Błąd'))?' log-error':t.includes('✅')?' log-success':t.includes('⚠')?' log-warn':'');
 const ts=document.createElement('span');ts.className='log-time';ts.textContent=new Date().toLocaleTimeString();
 const m=document.createElement('span');m.className='log-msg';m.textContent=t;e.appendChild(ts);e.appendChild(m);
 b.appendChild(e);b.scrollTop=b.scrollHeight}
function clearLogs(){document.getElementById('log-box').innerHTML=''}
async function openLogs(){await window.pywebview.api.open_logs_folder()}
async function copyLogs(){
 const rows=document.querySelectorAll('#log-box .log-line');
 const text=Array.from(rows).map(r=>(r.querySelector('.log-time')?.textContent||'')+' '+(r.querySelector('.log-msg')?.textContent||'')).join('\\n');
 if(!text.trim())return;let ok=false;
 try{const r=await window.pywebview.api.copy_to_clipboard(text);ok=!!(r&&r.ok)}catch(e){}
 if(!ok){try{const ta=document.createElement('textarea');ta.value=text;document.body.appendChild(ta);ta.select();document.execCommand('copy');document.body.removeChild(ta)}catch(e){}}
 const btn=document.getElementById('btn-copy-logs');btn.textContent='✓';setTimeout(()=>btn.textContent='📋',1200)}
function setProgress(v){document.getElementById('progress-bar').style.width=v+'%'}
function v(id){return document.getElementById(id).value.trim()}
function setGpuButtonsDisabled(dis){
 document.querySelectorAll('.gpu-btn').forEach(b=>b.disabled=!!dis);
 const sp=document.getElementById('speculative');if(sp)sp.disabled=!!dis;
 const sl=document.getElementById('silniki');if(sl)sl.disabled=!!dis;
}
function applyEngineUi(key, updateModels){
 const z=(ENGINES.zestawy||{})[key]||{};
 const tryb=document.getElementById('tryb-modeli');
 if(updateModels){
  if(z.oczy)document.getElementById('vision').value=z.oczy;
  if(z.tlumacz)document.getElementById('translator').value=z.tlumacz;
 }
 if(key==='gemma26b'){
  tryb.value='po-kolei';
  tryb.disabled=true;
 }else{
  tryb.disabled=false;
 }
}
function onEngineChange(){
 const key=v('silniki');
 applyEngineUi(key, true);
 savePrefs();
}
function savePrefs(){
 try{
  window.pywebview.api.save_preferences({
   silniki:v('silniki'),
   speculative:v('speculative'),
   zwolnij_po:document.getElementById('chk-free-after').checked,
   tryb_modeli:v('tryb-modeli'),
   jakosc:v('jakosc')
  });
 }catch(e){}
}
function updateGpuPanel(st){
 if(!st)return;
 const barTxt=document.getElementById('gpu-bar-text');
 const freeTxt=document.getElementById('gpu-free-text');
 const fill=document.getElementById('gpu-bar-fill');
 const loadedEl=document.getElementById('gpu-loaded');
 barTxt.removeAttribute('data-i18n');loadedEl.removeAttribute('data-i18n');
 if(st.gpu_ok&&st.gpu_total_mib){
  const usedGb=(st.gpu_used_mib/1024).toFixed(1);
  const totGb=(st.gpu_total_mib/1024).toFixed(1);
  const freeGb=(st.gpu_free_mib/1024).toFixed(1);
  const pct=Math.min(100,Math.max(0,Math.round(100*st.gpu_used_mib/st.gpu_total_mib)));
  barTxt.textContent=fmt(T('gpu_used','Zajęte {used} z {total} GB ({pct}%)'),{used:usedGb,total:totGb,pct:pct});
  freeTxt.textContent=fmt(T('gpu_free','wolne: {free} GB ({mib} MiB)'),{free:freeGb,mib:st.gpu_free_mib});
  fill.style.width=pct+'%';
  fill.className='gpu-bar-fill'+(pct>=90?' full':pct>=70?' warn':'');
 }else{
  barTxt.textContent=T('gpu_unknown','Karta: nie wiadomo (brak nvidia-smi)');
  freeTxt.textContent='';
  fill.style.width='0%';
 }
 const items=[];
 if(st.lms_models&&st.lms_models.length)items.push('LM Studio: '+st.lms_models.join(', '));
 if(st.litert_nasz)items.push(T('gpu_litert','Nasz LiteRT (9380): aktywny'));
 if(st.litert_obcy_9379)items.push(T('gpu_9379','⚠ Port 9379 (prawdopodobnie Qwen z AC Alex)'));
 loadedEl.textContent=T('gpu_loaded','Załadowane: ')+(items.length?items.join(' · '):T('gpu_none','nic nie załadowane'));
}
async function selectFolder(type){const p=await window.pywebview.api.select_folder(type);
 if(p&&p.startsWith('ERROR:'))addLog('❌ '+p);else if(p){const el=document.getElementById(type+'-path');el.dataset.picked=p;el.textContent=p}}
async function checkModels(){
 addLog(T('log_checking','Sprawdzam połączenie i modele…'));
 await window.pywebview.api.check_models_async(v('api-url'),v('vision'),v('translator'),v('silniki'));
}
async function gpuLoadEyes(){
 await window.pywebview.api.gpu_load_eyes(v('vision'));
}
async function gpuLoadTranslator(){
 await window.pywebview.api.gpu_load_translator(v('silniki'),v('translator'),v('speculative'));
}
async function gpuFreeCard(){
 const r=await window.pywebview.api.gpu_free_card();
 if(r&&r.confirm_extra&&r.extra_models&&r.extra_models.length){
  const ok=window.confirm(fmt(T('confirm_extra','W LM Studio są jeszcze załadowane inne modele:\\n{list}\\n\\nWyładować także te modele?'),{list:r.extra_models.join('\\n')}));
  if(ok){await window.pywebview.api.gpu_free_extra_lms(r.extra_models);}
 }
}
async function gpuMeasure26b(){
 await window.pywebview.api.gpu_measure_26b(v('speculative'));
}
async function startProcessing(){const b=document.getElementById('btn-start');b.disabled=true;b.textContent=T('btn_working','⏳ PRZETWARZANIE...');setProgress(0);
 setGpuButtonsDisabled(true);
 const r=await window.pywebview.api.start_processing(
  v('api-url'),v('vision'),v('translator'),v('lang-select'),v('context'),
  v('detector'),v('tryb-modeli'),v('jakosc'),v('silniki'),v('speculative'),
  document.getElementById('chk-free-after').checked
 );
 addLog(r);
 if(r!=='Rozpoczęto.')resetButton();else document.getElementById('btn-stop').disabled=false}
async function stopProcessing(){const s=document.getElementById('btn-stop');s.disabled=true;s.textContent=T('btn_stopping','⏳ ZATRZYMYWANIE...');
 addLog(await window.pywebview.api.stop_processing())}
function resetButton(){const b=document.getElementById('btn-start');b.disabled=false;b.textContent=T('btn_start','▶ TŁUMACZ ILUSTRACJE');
 const s=document.getElementById('btn-stop');s.disabled=true;s.textContent=T('btn_stop','⏹ ZATRZYMAJ');
 setGpuButtonsDisabled(false)}
window.addEventListener('pywebviewready',async()=>{
 try{
  const d=await window.pywebview.api.get_i18n();
  if(d&&d.strings){I18N=d.strings;GUI_LANG=d.lang||'pl';}
 }catch(e){}
 applyI18n();
 addLog(T('log_ready','System gotowy.'));
 try{
  const prefs=await window.pywebview.api.get_preferences();
  if(prefs){
   if(prefs.silniki)document.getElementById('silniki').value=prefs.silniki;
   if(prefs.speculative)document.getElementById('speculative').value=prefs.speculative;
   if(typeof prefs.zwolnij_po==='boolean')document.getElementById('chk-free-after').checked=prefs.zwolnij_po;
   if(prefs.tryb_modeli)document.getElementById('tryb-modeli').value=prefs.tryb_modeli;
   if(prefs.jakosc)document.getElementById('jakosc').value=prefs.jakosc;
   applyEngineUi(prefs.silniki||'gemma12b', true);
  }
  window.pywebview.api.refresh_gpu_now();
 }catch(e){}
});
</script></body></html>
"""


def build_html() -> str:
    engines_cfg = engine.load_engines_config()
    return (
        HTML_CONTENT
        .replace("__API__", engine.DEFAULT_API_URL)
        .replace("__VISION__", engine.DEFAULT_VISION_MODEL)
        .replace("__TRANSLATE__", engine.DEFAULT_TRANSLATE_MODEL)
        .replace("__ENGINES_JSON__", json.dumps(engines_cfg, ensure_ascii=False))
        .replace("__VERSION__", str(getattr(engine, "APP_VERSION", "")))
        .replace("__LOGO__", logo_html())
    )


class Api:
    def __init__(self):
        self._window = None
        self._ready = False
        self._busy = False
        self._gpu_busy = False
        self._closing = False
        self._input_dir = ""
        self._output_dir = ""
        self._stop = threading.Event()
        self._prefs = load_gui_settings()
        self._tryb_modeli = self._prefs.get("tryb_modeli", "auto")
        self._jakosc = self._prefs.get("jakosc", "wylacz")
        self._silniki = self._prefs.get("silniki", "gemma12b")
        self._speculative = self._prefs.get("speculative", "off")
        self._zwolnij_po = bool(self._prefs.get("zwolnij_po", True))
        self._poll_thread = None

    def _js(self, code):
        if self._window and self._ready and not self._closing:
            try:
                self._window.evaluate_js(code)
            except Exception:
                pass

    def _log(self, text):
        for line in str(text).splitlines():
            if line.strip():
                self._js(f"addLog({json.dumps(line, ensure_ascii=False)})")

    def get_preferences(self) -> dict:
        return dict(self._prefs)

    def save_preferences(self, prefs: dict) -> dict:
        if isinstance(prefs, dict):
            if prefs.get("silniki") in ("gemma12b", "gemma26b"):
                self._prefs["silniki"] = prefs["silniki"]
                self._silniki = prefs["silniki"]
            if prefs.get("speculative") in ("off", "adaptive"):
                self._prefs["speculative"] = prefs["speculative"]
                self._speculative = prefs["speculative"]
            if isinstance(prefs.get("zwolnij_po"), bool):
                self._prefs["zwolnij_po"] = prefs["zwolnij_po"]
                self._zwolnij_po = prefs["zwolnij_po"]
            if prefs.get("tryb_modeli") in ("auto", "razem", "po-kolei"):
                self._prefs["tryb_modeli"] = prefs["tryb_modeli"]
                self._tryb_modeli = prefs["tryb_modeli"]
            if prefs.get("jakosc") in ("wylacz", "auto", "zawsze"):
                self._prefs["jakosc"] = prefs["jakosc"]
                self._jakosc = prefs["jakosc"]
            if prefs.get("gui_lang") in GUI_LANGS:
                self._prefs["gui_lang"] = prefs["gui_lang"]
            save_gui_settings(self._prefs)
        return dict(self._prefs)

    def get_i18n(self) -> dict:
        lang = self._prefs.get("gui_lang", "pl")
        return {"lang": lang, "strings": load_i18n(lang)}

    def set_gui_lang(self, lang: str) -> dict:
        lang = lang if lang in GUI_LANGS else "pl"
        self.save_preferences({"gui_lang": lang})
        return {"lang": lang, "strings": load_i18n(lang)}

    def open_url(self, key: str) -> dict:
        url = SUPPORT_URLS.get(str(key or ""))
        if not url:
            return {"ok": False}
        try:
            webbrowser.open(url)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def start_gpu_polling(self):
        if self._poll_thread is not None and self._poll_thread.is_alive():
            return

        def _loop():
            while not self._closing:
                if self._ready:
                    try:
                        st = vram.stan()
                        self._js(f"updateGpuPanel({json.dumps(st, ensure_ascii=False)})")
                    except Exception:
                        pass
                for _ in range(50):
                    if self._closing:
                        return
                    time.sleep(0.1)

        self._poll_thread = threading.Thread(target=_loop, daemon=True)
        self._poll_thread.start()

    def refresh_gpu_now(self):
        def _run():
            try:
                st = vram.stan()
                self._js(f"updateGpuPanel({json.dumps(st, ensure_ascii=False)})")
            except Exception:
                pass
        threading.Thread(target=_run, daemon=True).start()
        return "OK"

    def select_folder(self, folder_type):
        try:
            dlg = webview.FileDialog.FOLDER if hasattr(webview, "FileDialog") else webview.FOLDER_DIALOG
            res = self._window.create_file_dialog(dlg)
            if not res:
                return ""
            path = os.path.normpath(res if isinstance(res, str) else res[0])
            if folder_type == "input":
                self._input_dir = path
            else:
                self._output_dir = path
            return path
        except Exception as e:
            return f"ERROR: {e}"

    def copy_to_clipboard(self, text):
        try:
            if sys.platform == "win32":
                p = subprocess.Popen(["clip"], stdin=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
                p.communicate(input=(text or "").encode("utf-16le"))
                return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}
        return {"ok": False}

    def open_logs_folder(self):
        d = os.path.join(app_dir(), "logs")
        os.makedirs(d, exist_ok=True)
        try:
            os.startfile(d)
        except Exception:
            pass
        return d

    def check_models(self, api_url, vision, translator, silniki="gemma12b"):
        orig = (api_url or "").strip().rstrip("/") or engine.DEFAULT_API_URL
        api_key = os.environ.get("AQUARIUS_AIOCR_API_KEY", "")
        ai = engine.AI(orig, vision, translator, api_key=api_key)
        try:
            resolved = ai.resolve_server(log=self._log)
            ids = ai.list_models()
        except engine.VisionUnavailable as e:
            return f"❌ {e}"
        except Exception as e:
            return f"❌ LM Studio nieosiągalne pod {ai.api_url}: {e}"
        if resolved != orig:
            self._js(f"document.getElementById('api-url').value={json.dumps(resolved, ensure_ascii=False)}")
        if silniki == "gemma26b":
            exe = vram.find_litert_exe()
            lt_ok = "✅ litert-lm znaleziony" if exe else "❌ brak litert-lm na komputerze"
            eye_ok = "✅ oczy gotowe" if vision in ids else f"❌ brak modelu oczu ({vision}) w LM Studio"
            return f"LM Studio ({resolved}): {eye_ok} · LiteRT (9380): {lt_ok}"
        miss = [m for m in (vision, translator) if m not in ids]
        if miss:
            return f"❌ Serwer działa ({resolved}), ale nie ma modeli: {', '.join(miss)}. Dostępne: {', '.join(ids)}"
        return f"✅ Połączono ({resolved}). Modele gotowe: {vision}, {translator}"

    def check_models_async(self, api_url, vision, translator, silniki="gemma12b"):
        def _run():
            msg = self.check_models(api_url, vision, translator, silniki)
            self._log(msg)
        threading.Thread(target=_run, daemon=True).start()
        return "OK"

    # --- Ręczna obsługa karty graficznej (8C pkt 3-5) ---
    def gpu_load_eyes(self, vision_model: str):
        if self._busy or self._gpu_busy:
            self._log("⚠️ Karta jest zajęta inną operacją.")
            return {"ok": False}

        def _run():
            self._gpu_busy = True
            self._js("setGpuButtonsDisabled(true)")
            try:
                st = vram.stan()
                if st.get("gpu_ok") and st["gpu_free_mib"] < 3500:
                    zaj = vram.co_zajmuje_karte(st)
                    self._log(f"⚠️ Za mało wolnej pamięci ({st['gpu_free_mib']} MiB, potrzeba ok. 3500 MiB). "
                              f"Kartę zajmuje: {zaj}. Najpierw kliknij „🧹 Zwolnij kartę”.")
                    return
                ok, msg = vram.zaladuj_oczy(vision_model or engine.DEFAULT_VISION_MODEL, log=self._log)
                self._log(("✅ " if ok else "❌ ") + msg)
                self.refresh_gpu_now()
            finally:
                self._gpu_busy = False
                if not self._busy:
                    self._js("setGpuButtonsDisabled(false)")

        threading.Thread(target=_run, daemon=True).start()
        return {"ok": True}

    def gpu_load_translator(self, silniki: str, translator_model: str, speculative: str = "off"):
        if self._busy or self._gpu_busy:
            self._log("⚠️ Karta jest zajęta inną operacją.")
            return {"ok": False}

        def _run():
            self._gpu_busy = True
            self._js("setGpuButtonsDisabled(true)")
            try:
                st = vram.stan()
                key, prof = engine.get_engine_profile(silniki)
                if key == "gemma26b":
                    min_mib = int(prof.get("min_free_mib") or vram.LITERT_26B_MIN_FREE_MIB)
                    if st.get("gpu_ok") and st["gpu_free_mib"] < min_mib and not st.get("litert_nasz"):
                        zaj = vram.co_zajmuje_karte(st)
                        self._log(f"⚠️ Za mało wolnej pamięci dla Gemmy 26B: wolne {st['gpu_free_mib']} MiB, "
                                  f"potrzeba ≥ {min_mib} MiB (brakuje {min_mib - st['gpu_free_mib']} MiB). "
                                  f"Kartę zajmuje: {zaj}. Najpierw kliknij „🧹 Zwolnij kartę”.")
                        return
                    t_prof = {
                        "serwer": "litert",
                        "model": translator_model or prof.get("tlumacz") or "gemma4-26b",
                        "port": int(prof.get("port") or 9380),
                        "backend": str(prof.get("backend") or "npu"),
                        "ctx": int(prof.get("okno") or 8192),
                        "speculative": speculative or prof.get("speculative") or "off",
                        "thinking": bool(prof.get("thinking", False)),
                        "min_free_mib": min_mib,
                    }
                else:
                    if st.get("gpu_ok") and st["gpu_free_mib"] < 8000:
                        loaded = st.get("lms_models") or []
                        if not any(vram._model_matches(m, translator_model) for m in loaded):
                            zaj = vram.co_zajmuje_karte(st)
                            self._log(f"⚠️ Za mało wolnej pamięci dla {translator_model}: wolne {st['gpu_free_mib']} MiB. "
                                      f"Kartę zajmuje: {zaj}. Najpierw kliknij „🧹 Zwolnij kartę”.")
                            return
                    t_prof = {
                        "serwer": "lmstudio",
                        "model": translator_model or engine.DEFAULT_TRANSLATE_MODEL,
                        "ctx": int(prof.get("tlumacz_ctx") or engine.TEXT_CTX),
                    }
                ok, msg = vram.zaladuj_tlumacza(t_prof, log=self._log)
                self._log(("✅ " if ok else "❌ ") + msg)
                self.refresh_gpu_now()
            finally:
                self._gpu_busy = False
                if not self._busy:
                    self._js("setGpuButtonsDisabled(false)")

        threading.Thread(target=_run, daemon=True).start()
        return {"ok": True}

    def gpu_free_card(self) -> dict:
        """Zwalnia od razu nasze modele; sprawdza obce w LM Studio i port 9379 (AC Alex)."""
        if self._busy or self._gpu_busy:
            self._log("⚠️ Karta jest zajęta inną operacją.")
            return {"ok": False}
        self._gpu_busy = True
        try:
            res = vram.zwolnij("wszystko", log=self._log)
            st = vram.stan()
            if st.get("litert_obcy_9379"):
                self._log("⚠️ Kartę trzyma prawdopodobnie Qwen z AC Alex. Wyłącz go w Alexie.")
            extra = list(st.get("lms_models") or [])
            self.refresh_gpu_now()
            return {
                "ok": res.get("ok", True),
                "message": res.get("message", ""),
                "confirm_extra": bool(extra),
                "extra_models": extra,
                "obcy_9379": bool(st.get("litert_obcy_9379")),
            }
        finally:
            self._gpu_busy = False

    def gpu_free_extra_lms(self, models: list[str]):
        if self._busy or self._gpu_busy:
            return {"ok": False}

        def _run():
            self._gpu_busy = True
            self._js("setGpuButtonsDisabled(true)")
            try:
                vram.zwolnij_obce_lms(models or [], log=self._log)
                self.refresh_gpu_now()
            finally:
                self._gpu_busy = False
                if not self._busy:
                    self._js("setGpuButtonsDisabled(false)")

        threading.Thread(target=_run, daemon=True).start()
        return {"ok": True}

    def gpu_measure_26b(self, speculative: str = "off"):
        if self._busy or self._gpu_busy:
            self._log("⚠️ Karta jest zajęta inną operacją.")
            return {"ok": False}
        script = os.path.join(app_dir(), "tests", "pomiar_26b.py")
        if not os.path.isfile(script):
            self._log("⚠️ Skrypt pomiaru tests/pomiar_26b.py nie jest jeszcze dostępny.")
            return {"ok": False}

        def _run():
            self._gpu_busy = True
            self._js("setGpuButtonsDisabled(true)")
            try:
                self._log(f"⏱ Rozpoczynam pomiar szybkości Gemmy 26B (tryb: {speculative})…")
                cmd = [sys.executable, script, "--tryby", speculative, "--powtorzenia", "1"]
                p = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                    encoding="utf-8", errors="replace", cwd=app_dir(),
                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
                )
                assert p.stdout is not None
                for line in p.stdout:
                    self._log(line.rstrip())
                rc = p.wait()
                self._log(f"{'✅' if rc == 0 else '❌'} Pomiar zakończony (kod {rc}).")
                self.refresh_gpu_now()
            except Exception as e:
                self._log(f"❌ Błąd pomiaru: {e}")
            finally:
                self._gpu_busy = False
                if not self._busy:
                    self._js("setGpuButtonsDisabled(false)")

        threading.Thread(target=_run, daemon=True).start()
        return {"ok": True}

    def start_processing(self, api_url, vision, translator, lang, context, detector="hybrid",
                         tryb_modeli="auto", jakosc="wylacz", silniki="gemma12b",
                         speculative="off", zwolnij_po=True):
        if self._busy:
            return "Już trwa przetwarzanie!"
        if not os.path.isdir(self._input_dir):
            return "❌ Błąd: wybierz folder z ilustracjami."
        silniki = (silniki or "gemma12b").strip().lower()
        if silniki not in ("gemma12b", "gemma26b"):
            return f"❌ Błąd: nieznany zestaw silników '{silniki}'."
        tryb_modeli = "po-kolei" if silniki == "gemma26b" else (tryb_modeli or "auto").strip().lower()
        if tryb_modeli not in ("auto", "razem", "po-kolei"):
            return f"❌ Błąd: nieznany tryb modelów '{tryb_modeli}'."
        jakosc = (jakosc or "wylacz").strip().lower()
        if jakosc not in ("wylacz", "auto", "zawsze"):
            return f"❌ Błąd: nieznany tryb jakości '{jakosc}'."
        self.save_preferences({
            "silniki": silniki,
            "speculative": speculative if speculative in ("off", "adaptive") else "off",
            "zwolnij_po": bool(zwolnij_po),
            "tryb_modeli": tryb_modeli,
            "jakosc": jakosc,
        })
        self._busy = True
        self._stop.clear()
        api_key = os.environ.get("AQUARIUS_AIOCR_API_KEY", "")
        cfg = SimpleNamespace(
            input=[self._input_dir],
            out=self._output_dir,
            api_url=(api_url or "").strip() or engine.DEFAULT_API_URL,
            vision_model=vision,
            translate_model=translator,
            api_key=api_key,
            target_lang=lang,
            context=context,
            glossary=os.path.join(app_dir(), "aiocr_glosariusz.txt"),
            timeout=300,
            limit=0,
            dry_run=False,
            detector=detector,
            tryb_modeli=tryb_modeli,
            jakosc=jakosc,
            silniki=silniki,
            speculative=speculative if speculative in ("off", "adaptive") else "off",
            zwolnij_po=bool(zwolnij_po),
            od_nowa=False,
        )
        threading.Thread(target=self._worker, args=(cfg,), daemon=True).start()
        return "Rozpoczęto."

    def stop_processing(self):
        """Miękkie zatrzymanie — silnik kończy bieżący krok i zwalnia nasze modele z karty."""
        if not self._busy:
            return "Brak aktywnego przetwarzania."
        self._stop.set()
        return "⏹ Zatrzymywanie po zakończeniu bieżącej ilustracji (karta zostanie zwolniona)..."

    def on_closing(self):
        """Zamknięcie okna: przerwij pracę i zwolnij nasze modele z karty."""
        self._closing = True
        self._stop.set()
        try:
            vram.zwolnij("wszystko", log=lambda *_: None, wait_s=5.0)
        except Exception:
            pass

    def _worker(self, cfg):
        orig_url = getattr(cfg, "api_url", "")
        try:
            res = engine.run(cfg, log=self._log, progress=lambda p: self._js(f"setProgress({p})"), stop=self._stop)
            if getattr(cfg, "api_url", "") and cfg.api_url != orig_url:
                self._js(f"document.getElementById('api-url').value={json.dumps(cfg.api_url, ensure_ascii=False)}")
            if self._stop.is_set():
                self._log(f"⏹ Przerwano. Zapisano częściowy raport: {res['report']}")
            else:
                try:
                    os.startfile(res["report"])
                except Exception:
                    pass
        except (engine.VisionUnavailable, engine.VramError) as e:
            self._log(f"❌ {e}")
        except Exception as e:
            import traceback
            self._log(f"❌ Błąd: {type(e).__name__}: {e}")
            try:
                os.makedirs(os.path.join(app_dir(), "logs"), exist_ok=True)
                with open(os.path.join(app_dir(), "logs", "AIOCR_bledy.txt"), "a", encoding="utf-8") as f:
                    f.write(traceback.format_exc() + "\n")
            except Exception:
                pass
        finally:
            self._busy = False
            self._js("resetButton()")
            self.refresh_gpu_now()


def main():
    api = Api()
    win = webview.create_window(
        f"AC PRO - AIOCR Translator v{getattr(engine, 'APP_VERSION', '')}".rstrip(" v"),
        html=build_html(),
        js_api=api,
        width=1020,
        height=800,
        background_color="#0b1526",
        text_select=True,
        min_size=(760, 560),
    )
    api._window = win

    def _on_loaded():
        api._ready = True
        api.start_gpu_polling()

    win.events.loaded += _on_loaded
    win.events.closing += api.on_closing
    try:
        webview.start(gui="edgechromium")
    except Exception:
        webview.start()


if __name__ == "__main__":
    main()
