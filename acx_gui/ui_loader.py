"""Asset & i18n loader for Aquarius Codex PRO pywebview windows."""

from __future__ import annotations

import json
import os
from pathlib import Path

GUI_DIR = Path(__file__).resolve().parent
UI_DIR = GUI_DIR / "ui"
I18N_DIR = GUI_DIR / "i18n"


def load_ui_html(app_name: str, replacements: dict[str, str] | None = None) -> str:
    """Assemble index.html + style.css + app.js for a pywebview window and apply token replacements."""
    base = UI_DIR / app_name
    html = (base / "index.html").read_text(encoding="utf-8")
    css_path = base / "style.css"
    js_path = base / "app.js"
    if css_path.is_file():
        html = html.replace("/*__ACX_INLINE_CSS__*/", css_path.read_text(encoding="utf-8"), 1)
    if js_path.is_file():
        html = html.replace("/*__ACX_INLINE_JS__*/", js_path.read_text(encoding="utf-8"), 1)
    if replacements:
        for k, v in replacements.items():
            html = html.replace(k, v)
    return html


def load_i18n_dict(prefix: str, langs: tuple[str, ...] = ("pl", "en", "zh", "ru")) -> dict[str, dict]:
    """Load per-language JSON translation tables for a GUI window."""
    out: dict[str, dict] = {}
    for code in langs:
        path = I18N_DIR / f"{prefix}_{code}.json"
        if path.is_file():
            with open(path, "r", encoding="utf-8") as fh:
                out[code] = json.load(fh)
        else:
            out[code] = {}
    return out
