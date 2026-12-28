"""Live terminology hot-reloader, local terminology guardian and chunk term applier."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import queue
import re
import shutil
import threading
import time
from bs4 import BeautifulSoup

from acx_core import runtime
from acx_core.llm.client import safe_chat_completion
from acx_core.llm.prompts import DEFAULT_PROMPT_TEMPLATE, DEFAULT_RULES_TEMPLATE
from acx_core.llm.router import _has_valid_api_key, _is_google_translate_engine
from acx_core.shared.glossary import (
    _merge_entry_lists,
    _parse_json_glossary_file,
    get_glossary_editor_path,
    get_glossary_json_path,
    load_glossary_dict,
    load_glossary_entries,
    merge_ai_glossary_updates,
    save_glossary_dict,
    save_glossary_entries,
)
from acx_core.shared.sqlite_store import TerminologyVersionStore
from acx_core.state import load_progress, save_progress

logger = logging.getLogger(__name__)

_GUARDIAN_OFFLINE = False

# DEFAULT_RULES_TEMPLATE, DEFAULT_PROMPT_TEMPLATE imported from acx_core.llm.prompts above.


# Core glossary functions (_parse_glossary_txt_line, load/save_glossary_*,
# merge_ai_glossary_updates) imported from acx_core.shared.glossary above.


def ensure_glossary_workspace(script_dir: str) -> dict[str, str]:
    """Tworzy katalog glossary/ z plikami wielokrotnego użytku (glossary.json, rules.txt, prompt_template.txt) i zwraca aktywne ścieżki."""
    gloss_dir = os.environ.get("AQUARIUS_GLOSSARY_DIR", "").strip() or os.path.join(script_dir, "glossary")
    os.makedirs(gloss_dir, exist_ok=True)

    default_shared_json = os.path.join(gloss_dir, "glossary.json")
    default_rules = os.path.join(gloss_dir, "rules.txt")
    default_prompt = os.path.join(gloss_dir, "prompt_template.txt")

    if not os.path.exists(default_shared_json):
        try:
            with open(default_shared_json, "w", encoding="utf-8") as f:
                json.dump({"_info": "Wspólna baza terminologiczna (Hot-Reload). Dopisuj pary: 'Termin': 'tłumaczenie'.", "entries": []}, f, indent=2, ensure_ascii=False)
        except Exception as err:
            logger.warning("Nie udało się utworzyć domyślnego pliku glossary.json: %s", err)
    if not os.path.exists(default_rules):
        try:
            with open(default_rules, "w", encoding="utf-8") as f:
                f.write(DEFAULT_RULES_TEMPLATE)
        except Exception as err:
            logger.warning("Nie udało się utworzyć domyślnego pliku rules.txt: %s", err)
    if not os.path.exists(default_prompt):
        try:
            with open(default_prompt, "w", encoding="utf-8") as f:
                f.write(DEFAULT_PROMPT_TEMPLATE)
        except Exception as err:
            logger.warning("Nie udało się utworzyć domyślnego pliku prompt_template.txt: %s", err)

    profile = os.environ.get("AQUARIUS_GLOSSARY_PROFILE", "").strip()
    if profile and profile.lower() not in ("default", "domyślny", "domyslny"):
        prof_dir = os.path.join(gloss_dir, profile)
        if os.path.isdir(prof_dir):
            cand_json = os.path.join(prof_dir, "glossary.json")
            cand_rules = os.path.join(prof_dir, "rules.txt")
            cand_prompt = os.path.join(prof_dir, "prompt_template.txt")
        else:
            cand_json = os.path.join(gloss_dir, f"{profile}_glossary.json")
            cand_rules = os.path.join(gloss_dir, f"{profile}_rules.txt")
            cand_prompt = os.path.join(gloss_dir, f"{profile}_prompt_template.txt")
        if os.path.isfile(cand_json):
            default_shared_json = cand_json
        if os.path.isfile(cand_rules):
            default_rules = cand_rules
        if os.path.isfile(cand_prompt):
            default_prompt = cand_prompt

    shared_json = os.environ.get("AQUARIUS_SHARED_GLOSSARY_JSON", "").strip() or default_shared_json
    rules_file = os.environ.get("AQUARIUS_RULES_FILE", "").strip() or default_rules
    prompt_file = os.environ.get("AQUARIUS_PROMPT_TEMPLATE_FILE", "").strip() or default_prompt

    return {
        "glossary_dir": gloss_dir,
        "shared_glossary_json": shared_json,
        "rules_file": rules_file,
        "prompt_template_file": prompt_file,
    }


def _read_clean_text_file(path: str, strip_comments: bool = True) -> str:
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except Exception:
        return ""
    if strip_comments:
        lines = [ln for ln in lines if not ln.lstrip().startswith("#")]
    return "".join(lines).strip()


def _short_sha(text: str) -> str:
    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()[:8]


class TerminologyHotReloader:
    """
    Mechanizm Hot-Reload (watchdog + niezawodny fallback mtime):
    Przed każdym chunkiem automatycznie przeładowuje glossary.json (książkowy + wspólny), rules.txt i prompt_template.txt.
    Śledzi wersję (hash) zestawu i powiadamia użytkownika o wykryciu zmian w locie.
    """
    def __init__(
        self,
        book_glossary_path: str,
        shared_glossary_json: str = "",
        rules_file: str = "",
        prompt_template_file: str = "",
        use_glossary: bool = True,
    ):
        self.book_glossary_path = book_glossary_path
        self.shared_glossary_json = shared_glossary_json
        self.rules_file = rules_file
        self.prompt_template_file = prompt_template_file
        self.use_glossary = use_glossary
        self._lock = threading.Lock()
        self._file_sigs: dict[str, tuple[float, int]] = {}
        self._dirty_flag = threading.Event()
        self._observer = None
        self.revision = 0
        self._bundle: dict = {}
        self.check_and_reload(silent=True)
        self._start_watchdog_if_available()

    def _watched_paths(self) -> list[str]:
        paths = [
            self.book_glossary_path,
            get_glossary_json_path(self.book_glossary_path),
            get_glossary_editor_path(self.book_glossary_path),
            self.shared_glossary_json,
            self.rules_file,
            self.prompt_template_file,
        ]
        return [os.path.abspath(p) for p in dict.fromkeys(paths) if p]

    def _start_watchdog_if_available(self):
        try:
            from watchdog.observers import Observer
            from watchdog.events import FileSystemEventHandler
        except ImportError:
            return
        watched_set = {p.lower() for p in self._watched_paths()}
        watched_dirs = sorted({os.path.dirname(p) for p in self._watched_paths() if os.path.isdir(os.path.dirname(p))})
        if not watched_dirs:
            return

        reloader_ref = self

        class _Handler(FileSystemEventHandler):
            def on_modified(self, event):
                if not event.is_directory and os.path.abspath(event.src_path).lower() in watched_set:
                    reloader_ref._dirty_flag.set()

            def on_created(self, event):
                if not event.is_directory and os.path.abspath(event.src_path).lower() in watched_set:
                    reloader_ref._dirty_flag.set()

        try:
            obs = Observer()
            h = _Handler()
            for d in watched_dirs:
                obs.schedule(h, d, recursive=False)
            obs.daemon = True
            obs.start()
            self._observer = obs
        except Exception:
            self._observer = None

    def stop(self):
        if self._observer is not None:
            try:
                self._observer.stop()
                self._observer.join(timeout=2)
            except Exception:  # intentionally silent: stopping file watcher during cleanup
                pass
            self._observer = None

    def check_and_reload(self, silent: bool = False) -> dict:
        with self._lock:
            changed_files: list[str] = []
            cur_sigs: dict[str, tuple[float, int]] = {}
            for p in self._watched_paths():
                if os.path.isfile(p):
                    try:
                        st = os.stat(p)
                        sig = (round(st.st_mtime, 3), st.st_size)
                    except OSError:
                        sig = (0.0, 0)
                else:
                    sig = (0.0, 0)
                cur_sigs[p] = sig
                if p in self._file_sigs and self._file_sigs[p] != sig:
                    changed_files.append(os.path.basename(p))

            need_reload = (not self._bundle) or bool(changed_files) or self._dirty_flag.is_set()
            self._dirty_flag.clear()
            if not need_reload:
                return dict(self._bundle)

            self._file_sigs = cur_sigs
            self.revision += 1

            shared_entries = _parse_json_glossary_file(self.shared_glossary_json) if self.use_glossary else []
            book_entries = load_glossary_entries(self.book_glossary_path) if self.use_glossary else []
            merged_entries = _merge_entry_lists(shared_entries, book_entries, extra_wins=True)

            active_dict: dict[str, str] = {}
            for e in merged_entries:
                orig = e["original"].strip()
                val = (e.get("human_edit") or e.get("ai_edit") or e.get("translation") or "").strip()
                if len(orig) >= 2 and val:
                    active_dict[orig] = val

            rules_text = _read_clean_text_file(self.rules_file, strip_comments=True)
            prompt_template = _read_clean_text_file(self.prompt_template_file, strip_comments=True)

            g_canon = json.dumps(active_dict, ensure_ascii=False, sort_keys=True)
            g_hash = _short_sha(g_canon)
            r_hash = _short_sha(rules_text)
            p_hash = _short_sha(prompt_template)
            bundle_ver = f"v{self.revision}|G:{g_hash}|R:{r_hash}|P:{p_hash}"

            self._bundle = {
                "revision": self.revision,
                "bundle_version": bundle_ver,
                "glossary_hash": g_hash,
                "rules_hash": r_hash,
                "prompt_hash": p_hash,
                "glossary_dict": active_dict,
                "entries": merged_entries,
                "rules_text": rules_text,
                "prompt_template": prompt_template,
            }

            if changed_files and not silent:
                uniq_f = ", ".join(dict.fromkeys(changed_files))
                print(
                    f"\n🔄 [HOT-RELOAD] Wykryto aktualizację ({uniq_f}) → {bundle_ver} "
                    f"(pojęć: {len(active_dict)}). Nowe zasady zostaną zastosowane od następnego chunka!",
                    flush=True,
                )
            return dict(self._bundle)


# TerminologyVersionStore imported from acx_core.shared.sqlite_store above.


# format_rules_prompt imported from acx_core.llm.prompts above.


def find_local_guardian_engine(
    translation_chain: list[dict],
    expert_chain: list[dict],
    proofread_chain: list[dict],
    fallback_url: str = "",
    fallback_key: str = "",
    fallback_model: str = "",
) -> dict | None:
    """Znajduje lokalny model (np. Gemma w LM Studio) dla Nadzorcy Terminologicznego."""
    env_u = os.environ.get("AQUARIUS_LOCAL_GUARDIAN_URL", "").strip()
    env_m = os.environ.get("AQUARIUS_LOCAL_GUARDIAN_MODEL", "").strip()
    env_k = os.environ.get("AQUARIUS_LOCAL_GUARDIAN_KEY", "local").strip()
    if env_u and env_m:
        return {"name": "Nadzorca (Local)", "api_url": env_u, "api_key": env_k, "model_id": env_m}

    for chain in (translation_chain, expert_chain, proofread_chain):
        for eng in chain or []:
            u = (eng.get("api_url") or "").strip()
            m = (eng.get("model_id") or "").strip()
            if u.lower().startswith("http://") and m and not _is_google_translate_engine(eng):
                return eng
    if fallback_url.lower().startswith("http://") and fallback_model:
        return {"name": "Nadzorca (Local)", "api_url": fallback_url, "api_key": fallback_key or "local", "model_id": fallback_model}
    return None


class _AsyncGuardian:
    """v1.7.9b: Nadzorca Terminologiczny w tle — szkic NIE czeka na lokalny model.
    Log: 10–37 s przerwy przed każdą paczką, bo Nadzorca czekał na tę samą blokadę GPU co korekta Gemmą.
    Nowe pojęcia trafiają do glossary.json, a Hot-Reload podaje je kolejnym paczkom i korekcie."""

    MAX_PENDING = 2

    def __init__(self):
        self._lock = threading.Lock()
        self._pending = 0
        self._ex = None
        self._skipped = 0

    def submit(self, fn, *args, **kwargs) -> bool:
        import concurrent.futures as _cf
        with self._lock:
            if self._pending >= self.MAX_PENDING:
                self._skipped += 1
                return False
            if self._ex is None:
                self._ex = _cf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="acx-guardian")
            self._pending += 1

        def _run():
            try:
                return fn(*args, **kwargs)
            except Exception:
                return []
            finally:
                with self._lock:
                    self._pending -= 1

        self._ex.submit(_run)
        return True

    def shutdown(self):
        with self._lock:
            ex, self._ex = self._ex, None
            skipped = self._skipped
        if ex is not None:
            try:
                ex.shutdown(wait=False, cancel_futures=True)
            except TypeError:
                ex.shutdown(wait=False)
        if skipped:
            print(f"ℹ️ Nadzorca Terminologiczny: pominięto {skipped} paczek (lokalny model był zajęty korektą) — szkic nie czekał.", flush=True)


_GUARDIAN_ASYNC = _AsyncGuardian()


def run_local_terminology_guardian(
    chunk_text: str,
    chunk_idx: int,
    target_lang_name: str,
    guardian_engine: dict | None,
    glossary_path: str,
    current_glossary: dict[str, str],
    rules_text: str = "",
    local_gpu_lock=None,
) -> list[tuple[str, str]]:
    """
    Lokalny Nadzorca Terminologiczny (np. Gemma w LM Studio):
    Szybko skanuje paczkę PRZED wysłaniem do chmury, wyłapuje nowe, nietypowe / specjalistyczne terminy
    (np. Ojas, Kundalini, Chitta Vritti), których brakuje w glosariuszu, wyświetla wyraźne powiadomienie
    i dopisuje je od razu do 4-kolumnowego glossary.json.
    """
    global _GUARDIAN_OFFLINE
    if not runtime.TERM_GUARDIAN_ENABLED or _GUARDIAN_OFFLINE or not guardian_engine or not chunk_text or len(chunk_text.strip()) < 80:
        return []

    u = (guardian_engine.get("api_url") or "").strip()
    m = (guardian_engine.get("model_id") or "").strip()
    k = (guardian_engine.get("api_key") or "local").strip()
    if not u or not m or not _has_valid_api_key(u, k, m):
        return []

    known_lower = {term.lower() for term in (current_glossary or {}).keys()}
    known_preview = ", ".join(sorted(list(current_glossary.keys()))[:80])
    rules_note = ("\nActive user rules to respect:\n" + rules_text[:1000] + "\n") if rules_text else ""

    prompt = (
        f"Scan this book excerpt quickly BEFORE cloud translation into {target_lang_name}.\n"
        "Find ONLY NEW, unusual, domain-specific, Sanskrit/Chinese/esoteric/technical terms, "
        "or rare proper names that are NOT in the existing glossary and could be mistranslated by a generic translator "
        "(e.g. 'Ojas', 'Kundalini', 'Chitta Vritti', 'Prana', 'Fa-Jing', 'Dim Mak').\n"
        "DO NOT include common everyday words, chapter titles, or terms already listed below.\n"
        'Return AT MOST 8 truly important new terms as a JSON object {"Original Term": "Recommended translation"}.\n'
        "If there are NO important new terms, return {}.\n"
        f"Existing glossary terms (SKIP these): {known_preview or '(empty)'}\n"
        f"{rules_note}\n"
        "EXCERPT:\n" + chunk_text[:6500]
    )

    payload = {
        "model": m,
        "messages": [
            {"role": "system", "content": "You are a fast local Terminology Guardian. Return ONLY a valid JSON object (or {})."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
    }

    try:
        if local_gpu_lock is not None and runtime.LOCAL_GT_DRAFT:
            # v1.7.9w: Nadzorca ustępuje korekcie — wchodzi tylko, gdy karta jest wolna (do 10 min prób)
            _t_end = time.time() + 600
            while not local_gpu_lock.acquire(blocking=False):
                if time.time() > _t_end:
                    return []
                time.sleep(2.0)
            try:
                raw = safe_chat_completion(
                    u, k, payload, idle_timeout=60, total_timeout=120,
                    max_retries=1, apply_controls=True, apply_temperature=False,
                ).strip()
            finally:
                local_gpu_lock.release()
        elif local_gpu_lock is not None:
            with local_gpu_lock:
                raw = safe_chat_completion(
                    u, k, payload, idle_timeout=60, total_timeout=120,
                    max_retries=1, apply_controls=True, apply_temperature=False,
                ).strip()
        else:
            raw = safe_chat_completion(
                u, k, payload, idle_timeout=60, total_timeout=120,
                max_retries=1, apply_controls=True, apply_temperature=False,
            ).strip()
    except Exception as e:
        low_e = str(e).lower()
        if "refused" in low_e or "10061" in low_e or "failed to establish" in low_e:
            _GUARDIAN_OFFLINE = True
            print(f"  ℹ️ Nadzorca Terminologiczny ({m}): serwer lokalny niedostępny — wyłączam Nadzorcę na resztę sesji.", flush=True)
        else:
            print(f"  [!] Nadzorca Terminologiczny ({m}) pominięty dla paczki #{chunk_idx}: {e}", flush=True)
        return []

    if not raw:
        return []

    raw = re.sub(r"<(?:think|thought)>.*?</(?:think|thought)>", "", raw, flags=re.DOTALL | re.IGNORECASE).strip()
    idx_obj = raw.find("{")
    if idx_obj == -1:
        return []

    candidates: dict[str, str] = {}
    forbidden_keys = {"id", "output", "input", "original", "translation", "text"}
    try:
        parsed, _ = json.JSONDecoder().raw_decode(raw[idx_obj:])
        if isinstance(parsed, dict):
            chunk_low = chunk_text.lower()
            for orig_k, trans_v in parsed.items():
                ok = str(orig_k).strip()
                tv = str(trans_v).strip()
                if (
                    len(ok) < 2 or len(ok) > 70 or not tv or len(tv) > 110
                    or ok.lower() in known_lower
                    or ok.lower() in forbidden_keys
                    or ok.lower() not in chunk_low
                ):
                    continue
                candidates[ok] = tv
    except Exception:
        return []

    if not candidates:
        return []

    added = merge_ai_glossary_updates(glossary_path, candidates, source=f"guardian:{m}")
    if added:
        print("\n╔══════════════════════════════════════════════════════════════════════╗", flush=True)
        print(f"║ 🛡️  NADZORCA TERMINOLOGICZNY ({m}) — NOWE POJĘCIA (PACZKA #{chunk_idx})", flush=True)
        for o_t, tr_t in added:
            print(f"║   ✨ + {o_t}  →  {tr_t}", flush=True)
        print("║   💾 Dopisano do glossary.json — przekazuję dalej do modelu!", flush=True)
        print("╚══════════════════════════════════════════════════════════════════════╝", flush=True)
    return added


def extract_ai_glossary_updates_from_response(raw_html: str) -> tuple[str, dict[str, str]]:
    """Wycina opcjonalny blok <GLOSSARY_UPDATES>{...}</GLOSSARY_UPDATES> z końca odpowiedzi Nauczyciela AI."""
    if not raw_html or "glossary_updates" not in raw_html.lower():
        return raw_html, {}
    updates: dict[str, str] = {}

    def _strip_cb(m):
        inner = (m.group(1) or "").strip()
        idx_o = inner.find("{")
        if idx_o != -1:
            try:
                parsed, _ = json.JSONDecoder().raw_decode(inner[idx_o:])
                if isinstance(parsed, dict):
                    for k, v in parsed.items():
                        ks, vs = str(k).strip(), str(v).strip()
                        if 2 <= len(ks) <= 80 and 1 <= len(vs) <= 120:
                            updates[ks] = vs
            except Exception:
                logger.debug("Failed to parse glossary JSON from response", exc_info=True)
        return ""

    cleaned = re.sub(r"<GLOSSARY_UPDATES>(.*?)</GLOSSARY_UPDATES>", _strip_cb, raw_html, flags=re.DOTALL | re.IGNORECASE).strip()
    return cleaned, updates


def _glossary_term_stem(word: str) -> str:
    """Light inflection stem for English/European glossary matching (e.g. integration <-> integrating)."""
    w = (word or "").strip().lower()
    if len(w) < 6 or not w.isalpha():
        return w
    for sfx in ("ations", "ation", "ising", "izing", "ments", "ment", "ness", "ings", "ing", "ies", "ied", "ion", "es", "ed", "ly", "s"):
        if w.endswith(sfx) and len(w) - len(sfx) >= 4:
            return w[: -len(sfx)]
    return w


def _term_matches_text(term_low: str, lower_text: str, text_words: set[str]) -> bool:
    if term_low in lower_text:
        return True
    toks = re.findall(r"[a-z]{3,}", term_low)
    if not toks:
        return False
    # Match single- or multi-word terms by inflection stem (at least 5-char stem to avoid false hits)
    stems = [_glossary_term_stem(t) for t in toks]
    if any(len(st) < 5 for st in stems):
        return False
    return all(any(tw.startswith(st) for tw in text_words) for st in stems)


def filter_glossary_for_text(glossary: dict[str, str], text: str, max_terms: int = 25) -> dict[str, str]:
    if not glossary or not text:
        return {}
    lower_text = text.lower()
    text_words = set(re.findall(r"[a-z]{4,}", lower_text))
    matched: dict[str, str] = {}
    for orig in sorted(glossary.keys(), key=len, reverse=True):
        if _term_matches_text(orig.lower(), lower_text, text_words):
            matched[orig] = glossary[orig]
            if len(matched) >= max_terms:
                break
    return matched


def format_glossary_prompt(filtered_glossary: dict[str, str]) -> str:
    if not filtered_glossary:
        return ""
    pairs = "; ".join(f"{k} = {v}" for k, v in filtered_glossary.items())
    return (
        "MANDATORY GLOSSARY REPLACEMENTS — replace any literal/machine-translated variants in <DRAFT_HTML> "
        "with these exact approved translations (including inflected/plural/verbal forms of each term), "
        f"declining them naturally to match target-language grammar: {pairs}."
    )

def format_human_corrections_prompt(entries: list[dict], text: str, max_terms: int = 25) -> str:
    """Buduje priorytetową instrukcję poprawek z kolumny 3 (Korekta człowieka) dla #4 Korekty AI."""
    if not entries:
        return ""
    human_only = [e for e in entries if (e.get("human_edit") or "").strip()]
    if not human_only:
        return ""
    low_txt = (text or "").lower()
    matched = []
    for e in sorted(human_only, key=lambda x: len(x.get("original", "")), reverse=True):
        orig = e["original"].strip()
        old_tr = (e.get("translation") or "").strip()
        new_tr = e["human_edit"].strip()
        stem_old = old_tr[:max(4, len(old_tr) - 3)].lower() if len(old_tr) >= 6 else old_tr.lower()
        stem_new = new_tr[:max(4, len(new_tr) - 3)].lower() if len(new_tr) >= 6 else new_tr.lower()
        if (
            not low_txt
            or (orig and orig.lower() in low_txt)
            or (old_tr and old_tr.lower() in low_txt)
            or (stem_old and len(stem_old) >= 4 and stem_old in low_txt)
            or (stem_new and len(stem_new) >= 4 and stem_new in low_txt)
        ):
            if old_tr and old_tr.lower() != new_tr.lower():
                suffix = f' (orig: "{orig}")' if orig else ""
                matched.append(f'"{old_tr}" -> "{new_tr}"{suffix}')
            elif orig:
                matched.append(f'"{orig}" -> "{new_tr}"')
            if len(matched) >= max_terms:
                break
    if not matched:
        return ""
    return (
        "MANDATORY HUMAN EDITOR CORRECTIONS (override ALL earlier draft choices; "
        "replace incorrect terms AND fix surrounding declension, grammatical gender, adjectives, and agreement): "
        + "; ".join(matched) + "."
    )


def _match_case_replacement(matched_txt: str, replacement: str) -> str:
    if not matched_txt or not replacement:
        return replacement
    if matched_txt.isupper() and len(matched_txt) > 1:
        return replacement.upper()
    if matched_txt[0].isupper() and matched_txt[1:].islower():
        return replacement[0].upper() + replacement[1:]
    if matched_txt.islower():
        return replacement.lower()
    return replacement


def _replace_terms_in_html_text(html_str: str, rules: list[tuple[str, str]]) -> tuple[str, int]:
    """Podmienia terminy wyłącznie w węzłach tekstowych HTML (omija tagi, atrybuty, SVG, MathML, kod)."""
    if not html_str or not rules:
        return html_str, 0
    from bs4 import NavigableString

    compiled = []
    for old_t, new_t in sorted(rules, key=lambda r: len(r[0]), reverse=True):
        if not old_t or not new_t or old_t.lower() == new_t.lower():
            continue
        pat_str = re.escape(old_t)
        if old_t[0].isalnum():
            pat_str = r"(?<!\w)" + pat_str
        if old_t[-1].isalnum():
            pat_str = pat_str + r"(?!\w)"
        compiled.append((re.compile(pat_str, flags=re.IGNORECASE), new_t))

    if not compiled:
        return html_str, 0

    soup = BeautifulSoup(html_str, "html.parser")
    skip_parents = {"script", "style", "pre", "code", "svg", "math"}
    total_repl = 0

    for node in list(soup.find_all(string=True)):
        if not isinstance(node, NavigableString):
            continue
        if any((p.name or "").lower() in skip_parents for p in node.parents):
            continue
        orig_s = str(node)
        new_s = orig_s
        for pat, repl in compiled:
            new_s, cnt = pat.subn(lambda m, r=repl: _match_case_replacement(m.group(0), r), new_s)
            total_repl += cnt
        if new_s != orig_s:
            node.replace_with(new_s)

    return (str(soup) if total_repl > 0 else html_str), total_repl


def apply_glossary_to_existing_chunks(
    input_pdf: str,
    target_lang: str,
    output_dir: str,
    script_dir: str,
    glossary_path: str,
) -> dict:
    """Stosuje poprawki z kolumny 3 glosariusza na gotowych paczkach HTML (pdf_out/ lub backup/) i resetuje ich korektę."""
    base_name = os.path.splitext(os.path.basename(input_pdf))[0]
    safe_base = re.sub(r'[\\/*?:"<>|]', "_", base_name)
    lang_upper = (target_lang or "pl").strip().upper()
    entries = load_glossary_entries(glossary_path)
    human_entries = [e for e in entries if (e.get("human_edit") or "").strip()]
    if not human_entries:
        print("ℹ️ Brak wpisów w kolumnie 3 (Korekta człowieka) — wpisz poprawki i kliknij Zapisz.")
        return {"ok": True, "modified_chunks": 0, "replacements": 0}

    rules = [
        (e["translation"].strip(), e["human_edit"].strip())
        for e in human_entries
        if (e.get("translation") or "").strip() and e["translation"].strip().lower() != e["human_edit"].strip().lower()
    ]
    stems_for_pr_reset = set()
    for e in human_entries:
        for cand in (e.get("original", ""), e.get("translation", ""), e.get("human_edit", "")):
            c = cand.strip().lower()
            if len(c) >= 6:
                stems_for_pr_reset.add(c[:-2])
            elif len(c) >= 3:
                stems_for_pr_reset.add(c)

    # 1. Szukanie progress.json i paczek w pdf_out/, a jeśli brak — przywrócenie z najnowszego backup/
    prog_candidates = [
        os.path.join(output_dir, f"{'PR_' if runtime.PROOFREAD_ONLY else ''}{base_name}_{lang_upper}_progress.json"),
        os.path.join(output_dir, f"{base_name}_{lang_upper}_progress.json"),
        os.path.join(output_dir, f"PR_{base_name}_{lang_upper}_progress.json"),
    ]
    progress_file = next((p for p in prog_candidates if os.path.exists(p)), "")
    chunk_html_map: dict[str, str] = {}

    if progress_file:
        prog_data = load_progress(progress_file)
        for k, pth in (prog_data.get("completed") or {}).items():
            if pth and os.path.exists(pth):
                chunk_html_map[str(k)] = pth

    if not chunk_html_map:
        backup_root = os.path.join(script_dir, "backup")
        suffix = f"_{safe_base}_{lang_upper}".lower()
        found_bdir = ""
        if os.path.isdir(backup_root):
            cands = []
            for dname in os.listdir(backup_root):
                full_d = os.path.join(backup_root, dname)
                if os.path.isdir(full_d) and dname.lower().endswith(suffix):
                    cands.append((os.path.getmtime(full_d), full_d))
            cands.sort(key=lambda x: x[0], reverse=True)
            if cands:
                found_bdir = cands[0][1]

        if found_bdir:
            print(f"📦 Znaleziono gotowe paczki HTML w kopii zapasowej: {found_bdir}")
            print("   Przywracam paczki robocze do pdf_out/ (bez ponownego tłumaczenia)...")
            for fname in os.listdir(found_bdir):
                src_p = os.path.join(found_bdir, fname)
                dst_p = os.path.join(output_dir, fname)
                if os.path.isfile(src_p) and (
                    "_chunk_" in fname or fname.endswith("_progress.json") or fname.endswith("_cover.png")
                ):
                    shutil.copy2(src_p, dst_p)
                elif os.path.isdir(src_p) and fname == base_name:
                    if not os.path.exists(dst_p):
                        shutil.copytree(src_p, dst_p)
            progress_file = next((p for p in prog_candidates if os.path.exists(p)), "")
            if progress_file:
                prog_data = load_progress(progress_file)
                remapped = {}
                for k, old_p in (prog_data.get("completed") or {}).items():
                    new_p = os.path.join(output_dir, os.path.basename(old_p))
                    if os.path.exists(new_p):
                        remapped[str(k)] = new_p
                        chunk_html_map[str(k)] = new_p
                prog_data["completed"] = remapped
                save_progress(progress_file, prog_data)

    if not chunk_html_map:
        for fname in os.listdir(output_dir):
            if fname.endswith(".html") and f"{base_name}_{lang_upper}_chunk_" in fname:
                m_idx = re.search(r"_chunk_(\d+)", fname)
                if m_idx:
                    chunk_html_map[m_idx.group(1)] = os.path.join(output_dir, fname)

    if not chunk_html_map:
        print("⚠️ Nie znaleziono gotowych paczek HTML ani w pdf_out/, ani w backup/.")
        return {"ok": False, "modified_chunks": 0, "replacements": 0}

    prog_data = load_progress(progress_file) if progress_file else {"completed": {}, "failed": [], "proofread": {}}
    pr_map = prog_data.setdefault("proofread", {})

    total_repl = 0
    modified_chunks = 0
    reset_pr_chunks = 0

    for idx_k in sorted(chunk_html_map.keys(), key=lambda x: int(x) if x.isdigit() else 99999):
        fpath = chunk_html_map[idx_k]
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                raw_html = f.read()
        except Exception:
            continue

        updated_html, repl_cnt = _replace_terms_in_html_text(raw_html, rules)
        plain_low = BeautifulSoup(updated_html, "html.parser").get_text(" ", strip=True).lower()
        mentions_edited = any(st in plain_low for st in stems_for_pr_reset)

        if repl_cnt > 0:
            with open(fpath, "w", encoding="utf-8") as f:
                f.write(updated_html)
            total_repl += repl_cnt
            modified_chunks += 1
            print(f"  ✓ Paczka {idx_k}: podmieniono {repl_cnt} wystąpień w HTML.")

        if (repl_cnt > 0 or mentions_edited) and pr_map.pop(str(idx_k), None) is not None:
            reset_pr_chunks += 1

    if progress_file:
        save_progress(progress_file, prog_data)

    print(
        f"✅ Zastosowano glosariusz w paczkach HTML: zmieniono {modified_chunks}/{len(chunk_html_map)} paczek "
        f"({total_repl} podmian), zresetowano etap Korekty AI dla {reset_pr_chunks} paczek."
    )
    print("💡 Teraz kliknij ROZPOCZNIJ (lub Korektę AI), aby Nauczyciel doszlifował fleksję i złożył nowe pliki PDF/EPUB bez ponownego tłumaczenia!")
    return {"ok": True, "modified_chunks": modified_chunks, "replacements": total_repl, "reset_pr": reset_pr_chunks}


