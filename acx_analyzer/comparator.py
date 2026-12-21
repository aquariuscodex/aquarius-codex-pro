"""A vs B comparator, _ACX_analizy snapshots, multi-book summaries and Analyzer CLI main()."""
from __future__ import annotations

import argparse
import difflib
import json
import logging
import os
import re
import sys
from datetime import datetime
from bs4 import BeautifulSoup

from acx_core.paths import APP_DIR
from acx_core.shared.latex import (
    _BR,
    _FORMULA_START_RE,
    _LTX_BARE_RE,
    _LTX_BARE_SYM_RE,
    _LTX_DROP,
    _LTX_FUNCS,
    _LTX_SKIP_TAGS_RE,
    _LTX_SPAN_RE,
    _LTX_SYMBOLS,
    _SUB,
    _SUP,
    _is_formula_para,
    _ltx_script,
    _ltx_wrap,
    _reader_text,
    latex_to_readable_html,
    latex_to_unicode,
)
from acx_core.shared.html_utils import (
    _ZW_CHARS_RE,
    _vis_text,
    extract_visible_body_soup,
    extract_visible_body_text,
    normalize_text,
    strip_leading_num,
)
from acx_core.shared.lang_detect import (
    _CONT_END_EXT_RE,
    _LANG_TO_SCRIPT_CODE,
    _LETTER_ANY_RE,
    _SCRIPT_CHAR_RES,
    _SENT_END_EXT_RE,
    detect_dominant_script,
    detect_target_lang_from_folder,
    detect_text_script_share,
    get_length_thresholds,
    get_script_profile,
)
from acx_core.shared.glossary import (
    _parse_json_glossary_file as _parse_glossary_json_file,
    load_book_glossary_entries,
)
from acx_core.shared.sqlite_store import audit_sqlite_versions
from acx_analyzer.actions import (
    SNAPSHOT_DIR_NAME,
    AnalysisCancelled,
    _check_cancel,
    _scan_dir_files,
    discover_book_dirs,
    is_book_backup_dir,
    reset_chunks_in_book_dir,
    restore_backup_to_pdf_out,
)
from acx_analyzer.chunk_auditor import analyze_book_dir
from acx_analyzer.final_auditor import _find_backup_root_sibling_pdf_out
from acx_analyzer.scorer import compute_book_quality_score
from acx_analyzer.text_checks import (
    ARTIFACT_HTML_RE,
    ARTIFACT_LATEX_RE,
    CORRUPTED_LATEX_ESC_RE,
    LOST_FORMULA_RE,
    THINK_LEAK_RE,
    _clip,
    check_language,
    check_sentence_continuity,
    count_duplicate_paragraphs,
    detect_duplicate_blocks,
)

logger = logging.getLogger(__name__)


def _final_html_metrics(book_dir: str, final_html_file: str) -> dict:
    """v1.7.6: metryki finalnego pliku .html (gotowej książki) — do porównywarki A vs B."""
    out = {"file": final_html_file or "", "exists": False, "chars": 0, "paras": [], "p_count": 0,
           "cont_lower": 0, "cont_trunc": 0, "dup_paras": 0, "dup_block": 0, "lost_formulas": 0}
    path = os.path.join(book_dir, final_html_file) if final_html_file else ""
    if not path or not os.path.isfile(path):
        return out
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            soup = extract_visible_body_soup(fh.read())
    except Exception:
        return out
    for tag in soup.find_all(["nav"]):
        tag.decompose()
    for tag in soup.select("#cover-page, #glossary-appendix, #toc-page"):
        tag.decompose()

    def _nz(t: str) -> str:
        return re.sub(r"\s+", " ", re.sub(r"[\u200b-\u200f\u2060\ufeff]", "", t or "")).strip()

    paras = [_nz(x.get_text(" ", strip=True)) for x in soup.find_all(["p", "li", "h1", "h2", "h3", "h4"])]
    paras = [x for x in paras if x]
    lo, tr = check_sentence_continuity(soup)
    dup_p, dup_blk, _ = detect_duplicate_blocks(soup)
    joined_txt = " ".join(paras)
    lost_f = len(LOST_FORMULA_RE.findall(joined_txt))
    out.update({
        "exists": True,
        "chars": len(joined_txt),
        "paras": paras,
        "p_count": len(paras),
        "cont_lower": lo,
        "cont_trunc": tr,
        "dup_paras": dup_p,
        "dup_block": dup_blk,
        "lost_formulas": lost_f,
    })
    return out


def _compare_final_htmls(fa: dict, fb: dict, max_examples: int = 8) -> dict:
    """v1.7.6: różnice akapit po akapicie między finalnymi HTML A i B."""
    res = {"available": fa.get("exists") and fb.get("exists"), "similarity_pct": None,
           "changed": 0, "only_a": 0, "only_b": 0, "examples": [], "winner": "tie"}
    if not res["available"]:
        return res
    pa, pb = fa["paras"], fb["paras"]
    sm = difflib.SequenceMatcher(None, [x.lower() for x in pa], [x.lower() for x in pb], autojunk=False)
    res["similarity_pct"] = round(sm.ratio() * 100.0, 2)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            continue
        if op == "replace":
            res["changed"] += max(i2 - i1, j2 - j1)
        elif op == "delete":
            res["only_a"] += i2 - i1
        elif op == "insert":
            res["only_b"] += j2 - j1
        if len(res["examples"]) < max_examples:
            res["examples"].append({
                "op": op,
                "a": [_clip(x, 220) for x in pa[i1:i2][:2]],
                "b": [_clip(x, 220) for x in pb[j1:j2][:2]],
            })
    issues_a = fa["cont_lower"] + fa["cont_trunc"] + fa["dup_paras"] + (fa.get("lost_formulas", 0) * 3)
    issues_b = fb["cont_lower"] + fb["cont_trunc"] + fb["dup_paras"] + (fb.get("lost_formulas", 0) * 3)
    res["issues_a"], res["issues_b"] = issues_a, issues_b
    res["winner"] = "A" if issues_a < issues_b else ("B" if issues_b < issues_a else "tie")
    return res


# ---------------------------------------------------------------------------
# v1.7.9b: ZAPISANE ANALIZY (w folderze książki) — wczytanie bez ponownego skanowania
# i porównanie „przed / po” ponownym tłumaczeniu, gdy nie powstaje nowy folder (np. reset paczek).
# ---------------------------------------------------------------------------
SNAPSHOT_DIR_NAME = "_ACX_analizy"
SNAPSHOT_KEEP = 15


def _read_chunk_plain(path: str) -> str:
    if not path or not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return extract_visible_body_text(extract_visible_body_soup(f.read()))
    except Exception:
        return ""


def save_analysis_snapshot(book_res: dict, app_version: str = "") -> str:
    """Zapisuje wynik analizy książki (+ teksty paczek i pliku końcowego do porównań) w <książka>/_ACX_analizy/."""
    bdir = book_res.get("path") or ""
    if not bdir or not os.path.isdir(bdir) or not book_res.get("total_chunks"):
        return ""
    snap_dir = os.path.join(bdir, SNAPSHOT_DIR_NAME)
    os.makedirs(snap_dir, exist_ok=True)
    htmls, _, _, _ = _scan_dir_files(bdir)
    chunk_plain = {str(i): _read_chunk_plain(p)[:3500] for i, p in htmls.items()}
    fin = _final_html_metrics(bdir, (book_res.get("final_audit") or {}).get("final_html_file", ""))
    ts = datetime.now()
    data = {
        "acx_snapshot": 1,
        "saved_at": ts.strftime("%Y-%m-%d %H:%M:%S"),
        "app_version": app_version,
        "book_dir": bdir,
        "result": book_res,
        "chunk_plain": chunk_plain,
        "final_metrics": fin,
    }
    path = os.path.join(snap_dir, f"analiza_{ts.strftime('%Y-%m-%d_%H-%M-%S')}.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, default=str)
    os.replace(tmp, path)
    try:
        olds = sorted(fn for fn in os.listdir(snap_dir) if fn.startswith("analiza_") and fn.endswith(".json"))
        for fn in olds[:-SNAPSHOT_KEEP]:
            os.remove(os.path.join(snap_dir, fn))
    except Exception:
        logger.debug("Failed to prune old analysis snapshots", exc_info=True)
    return path


def list_analysis_snapshots(book_dirs: list[str]) -> list[dict]:
    """Lista zapisanych analiz (najnowsze najpierw) dla podanych folderów książek."""
    out: list[dict] = []
    for bdir in book_dirs or []:
        snap_dir = os.path.join(bdir, SNAPSHOT_DIR_NAME)
        if not os.path.isdir(snap_dir):
            continue
        for fn in os.listdir(snap_dir):
            if not (fn.startswith("analiza_") and fn.endswith(".json")):
                continue
            fp = os.path.join(snap_dir, fn)
            item = {"path": fp, "book_dir": bdir, "book": os.path.basename(bdir), "saved_at": "", "score": None,
                    "grade": "", "critical": None, "warnings": None}
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    d = json.load(f)
                r = d.get("result") or {}
                item.update(saved_at=d.get("saved_at", ""), score=r.get("score"), grade=r.get("grade", ""),
                            critical=r.get("critical_count"), warnings=r.get("warning_count"))
            except Exception:
                continue
            out.append(item)
    out.sort(key=lambda x: x["saved_at"], reverse=True)
    return out


def load_analysis_snapshot(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict) or d.get("acx_snapshot") != 1 or not isinstance(d.get("result"), dict):
        raise ValueError("To nie jest zapisana analiza Aquarius Codex Pro.")
    return d


def _build_whole_backup_overview_lines(books: list[dict]) -> list[str]:
    # Buduje zwiezla zbiorcza tabele wszystkich ksiazek na gorze raportu calego backupu
    if not books:
        return []
    scored = [b["score"] for b in books if b.get("total_chunks", 0) > 0]
    avg_sc = int(round(sum(scored) / len(scored))) if scored else 0
    tot_ch = sum(b.get("total_chunks", 0) for b in books)
    tot_cr = sum(b.get("critical_count", 0) for b in books)
    tot_wn = sum(b.get("warning_count", 0) for b in books)
    ok_b = sum(1 for b in books if b.get("status") == "ok")
    out = [
        "=" * 96,
        f"📊 PODSUMOWANIE CAŁEGO BACKUPU ({len(books)} książek | średnia ocena: {avg_sc}/100 | czyste: {ok_b}/{len(books)} | paczki: {tot_ch} | ❌ {tot_cr} | ⚠️ {tot_wn})",
        "=" * 96,
        f"{'Książka':46s} | {'Ocena':8s} | {'Paczki':6s} | {'Kryt.':5s} | {'Ostrz.':6s} | {'Obj.':6s} | Status",
        "-" * 96,
    ]
    for b in books:
        nm = str(b.get("folder_name") or "—")
        if len(nm) > 46:
            nm = nm[:43] + "..."
        sc = f"{b.get('score', 0):3d} ({b.get('grade', '—')})" if b.get("total_chunks", 0) > 0 else "—"
        ratio = b.get("overall_ratio")
        r_str = f"{ratio:5.1f}%" if ratio is not None else "  n/d "
        st_ico = "✅ OK" if b.get("status") == "ok" else ("⚠️ WARN" if b.get("status") == "warning" else "❌ CRIT")
        out.append(
            f"{nm:46s} | {sc:8s} | {b.get('total_chunks', 0):6d} | {b.get('critical_count', 0):5d} | {b.get('warning_count', 0):6d} | {r_str:6s} | {st_ico}"
        )
    out.append("=" * 96)
    out.append("")
    return out


def summarize_books(books: list[dict], target: str, source_note: str = "") -> dict:
    """Składa wynik w formacie analyze_target (do wyświetlenia wczytanych analiz)."""
    scored = [b["score"] for b in books if b.get("total_chunks", 0) > 0]
    lines: list[str] = [
        f"AQUARIUS CODEX PRO - BACKUP ANALYZER ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')})",
        f"Cel skanowania: {target}",
    ]
    if source_note:
        lines.append(source_note)
    lines.append(f"Znaleziono folderów: {len(books)}")
    lines.append("")
    if len(books) >= 2:
        lines.extend(_build_whole_backup_overview_lines(books))
    for b in books:
        lines.extend(b.get("text_lines") or [])
    return {
        "target": target,
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "books_count": len(books),
        "books_ok": sum(1 for b in books if b.get("status") == "ok"),
        "books_warning": sum(1 for b in books if b.get("status") == "warning"),
        "books_critical": sum(1 for b in books if b.get("status") == "critical"),
        "total_chunks": sum(b.get("total_chunks", 0) for b in books),
        "chunks_with_pdf": sum(b.get("chunks_with_pdf", 0) for b in books),
        "total_critical": sum(b.get("critical_count", 0) for b in books),
        "total_truncated": sum(len(b.get("truncated_chunks") or []) for b in books),
        "total_warnings": sum(b.get("warning_count", 0) for b in books),
        "avg_score": int(round(sum(scored) / len(scored))) if scored else 0,
        "books": books,
        "report_text": "\n".join(lines),
    }


def _compare_side(src: str) -> dict:
    """Strona porównania: folder książki (analiza na żywo) albo zapisany plik analizy (.json)."""
    src = os.path.abspath(src)
    if os.path.isfile(src) and src.lower().endswith(".json"):
        d = load_analysis_snapshot(src)
        res = dict(d["result"])
        res["folder_name"] = f"{res.get('folder_name', '')} [zapis {d.get('saved_at', '')}]"
        fin = d.get("final_metrics") or {"exists": False}
        return {"res": res, "plain": {int(k): v for k, v in (d.get("chunk_plain") or {}).items()},
                "fin": fin, "dir": d.get("book_dir") or os.path.dirname(os.path.dirname(src))}
    res = analyze_book_dir(src, reset_bad=False)
    htmls, _, _, _ = _scan_dir_files(src)
    fin = _final_html_metrics(src, (res.get("final_audit") or {}).get("final_html_file", ""))
    return {"res": res, "plain": {i: _read_chunk_plain(p) for i, p in htmls.items()}, "fin": fin, "dir": src}


def compare_book_dirs(dir_a: str, dir_b: str) -> dict:
    """Porównuje dwie wersje tej samej książki: folder backupu albo zapisaną analizę (.json) — Score, metryki,
    paczka po paczce + podglądy tekstu. v1.7.9b: obie strony mogą być zapisem (porównanie przed/po)."""
    side_a = _compare_side(dir_a)
    side_b = _compare_side(dir_b)
    res_a, res_b = side_a["res"], side_b["res"]

    rows_a = {r["idx"]: r for r in res_a["rows"]}
    rows_b = {r["idx"]: r for r in res_b["rows"]}
    all_idxs = sorted(set(rows_a.keys()) | set(rows_b.keys()))

    chunk_diffs: list[dict] = []
    for idx in all_idxs:
        ra = rows_a.get(idx)
        rb = rows_b.get(idx)
        pa = side_a["plain"].get(idx, "")
        pb = side_b["plain"].get(idx, "")
        sim = round(difflib.SequenceMatcher(None, pa[:3500], pb[:3500]).ratio() * 100.0, 1) if (pa and pb) else None

        # Kto wygrywa w tej paczce?
        def _rank(r):
            if r is None:
                return (99, 99, 99.0)
            pen_r = abs(100.0 - r["ratio"]) if r["ratio"] is not None else 25.0
            return (len(r["crit_flags"]), len(r["warn_flags"]), round(pen_r, 1))

        rk_a, rk_b = _rank(ra), _rank(rb)
        winner = "A" if rk_a < rk_b else ("B" if rk_b < rk_a else "tie")

        chunk_diffs.append({
            "idx": idx,
            "status_a": ra["status"] if ra else "missing",
            "status_b": rb["status"] if rb else "missing",
            "len_a": ra["html_len"] if ra else 0,
            "len_b": rb["html_len"] if rb else 0,
            "ratio_a": ra["ratio"] if ra else None,
            "ratio_b": rb["ratio"] if rb else None,
            "crit_a": len(ra["crit_flags"]) if ra else 0,
            "crit_b": len(rb["crit_flags"]) if rb else 0,
            "warn_a": len(ra["warn_flags"]) if ra else 0,
            "warn_b": len(rb["warn_flags"]) if rb else 0,
            "flags_a": (ra["crit_flags"] + ra["warn_flags"]) if ra else ["BRAK PACZKI"],
            "flags_b": (rb["crit_flags"] + rb["warn_flags"]) if rb else ["BRAK PACZKI"],
            "similarity_pct": sim,
            "winner": winner,
            "excerpt_a": _clip(pa, 900),
            "excerpt_b": _clip(pb, 900),
        })

    overall_winner = "A" if res_a["score"] > res_b["score"] else ("B" if res_b["score"] > res_a["score"] else "tie")

    # v1.7.6: porównanie GOTOWYCH plików .html (po --rebuild paczki są identyczne, zmienia się tylko książka)
    fin_a = side_a["fin"]
    fin_b = side_b["fin"]
    fin_cmp = _compare_final_htmls(fin_a, fin_b)
    if overall_winner == "tie" and fin_cmp.get("winner") in ("A", "B"):
        overall_winner = fin_cmp["winner"]

    def _compact_side(r: dict) -> dict:
        return {
            "folder_name": r["folder_name"],
            "path": r["path"],
            "score": r["score"],
            "grade": r["grade"],
            "score_breakdown": r["score_breakdown"],
            "total_chunks": r["total_chunks"],
            "critical_count": r["critical_count"],
            "warning_count": r["warning_count"],
            "ok_count": r["ok_count"],
            "sum_html_chars": r["sum_html_chars"],
            "sum_pdf_chars": r["sum_pdf_chars"],
            "overall_ratio": r["overall_ratio"],
            "final_audit": r["final_audit"],
            "glossary_audit": r["glossary_audit"],
            "sqlite_audit": r["sqlite_audit"],
        }

    report_lines = [
        "=" * 88,
        f"AQUARIUS CODEX PRO — PORÓWNANIE JAKOŚCI A vs B ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')})",
        "=" * 88,
        f"A: {res_a['folder_name']}  →  ⭐ {res_a['score']}/100 ({res_a['grade']}) | paczki: {res_a['total_chunks']}" + (f" (brak: {res_a.get('missing_count', 0)})" if res_a.get("missing_count") else "") + f" | ❌ {res_a['critical_count']} | ⚠️ {res_a['warning_count']} | objętość: {res_a['overall_ratio'] or 'n/d'}%",
        f"B: {res_b['folder_name']}  →  ⭐ {res_b['score']}/100 ({res_b['grade']}) | paczki: {res_b['total_chunks']}" + (f" (brak: {res_b.get('missing_count', 0)})" if res_b.get("missing_count") else "") + f" | ❌ {res_b['critical_count']} | ⚠️ {res_b['warning_count']} | objętość: {res_b['overall_ratio'] or 'n/d'}%",
        f"🏆 Zwycięzca ogólny: {'REMIS' if overall_winner == 'tie' else overall_winner}"
        + (" (rozstrzygnięty plikiem końcowym .html)" if res_a["score"] == res_b["score"] and overall_winner != "tie" else ""),
        "-" * 88,
        f"{'Paczka':<7} | {'A (zn. / % / st.)':<22} | {'B (zn. / % / st.)':<22} | {'Zbieżn.':>7} | {'Lepszy'}",
        "-" * 88,
    ]
    for d in chunk_diffs:
        sa = f"{d['len_a']} / {d['ratio_a'] if d['ratio_a'] is not None else 'n/d'}% / {d['status_a']}"
        sb = f"{d['len_b']} / {d['ratio_b'] if d['ratio_b'] is not None else 'n/d'}% / {d['status_b']}"
        sim_s = f"{d['similarity_pct']:.1f}%" if d["similarity_pct"] is not None else "n/d"
        report_lines.append(f"#{d['idx']:<6} | {sa:<22} | {sb:<22} | {sim_s:>7} | {d['winner']}")
    report_lines.append("")

    report_lines.append("-" * 88)
    report_lines.append("📘 PLIK KOŃCOWY .HTML — A vs B (gotowa książka, także po --rebuild)")
    report_lines.append("-" * 88)
    if not fin_cmp.get("available"):
        report_lines.append(
            f"ℹ️ Brak finalnego .html w {'A' if not fin_a.get('exists') else 'B'} — porównanie pliku końcowego pominięte."
        )
    else:
        for lbl, fm in (("A", fin_a), ("B", fin_b)):
            report_lines.append(
                f"{lbl}: {fm['file']} | {fm['chars']:,} zn. | akapitów: {fm['p_count']} | "
                f"urwane zdania: {fm['cont_trunc']} | mała litera: {fm['cont_lower']} | "
                f"zdublowane akapity: {fm['dup_paras']}" + (f" (blok {fm['dup_block']})" if fm["dup_block"] >= 2 else "") + (f" | nieodkodowane wzory: {fm['lost_formulas']}" if fm.get("lost_formulas") else "")
            )
        report_lines.append(
            f"Zbieżność akapitów: {fin_cmp['similarity_pct']}% | zmienione: {fin_cmp['changed']} | "
            f"tylko w A: {fin_cmp['only_a']} | tylko w B: {fin_cmp['only_b']} | "
            f"🏆 lepszy plik końcowy: {'REMIS' if fin_cmp['winner'] == 'tie' else fin_cmp['winner']}"
        )
        if fin_cmp["examples"]:
            report_lines.append("Przykłady różnic (A → B):")
            for ex in fin_cmp["examples"]:
                op_lbl = {"replace": "zmiana", "delete": "tylko w A", "insert": "tylko w B"}.get(ex["op"], ex["op"])
                report_lines.append(f"  • [{op_lbl}]")
                for t in ex["a"]:
                    report_lines.append(f"      A: {t}")
                for t in ex["b"]:
                    report_lines.append(f"      B: {t}")
    report_lines.append("")

    return {
        "compared_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "overall_winner": overall_winner,
        "a": _compact_side(res_a),
        "b": _compact_side(res_b),
        "chunk_diffs": chunk_diffs,
        "final_compare": {
            "a": {k: v for k, v in fin_a.items() if k != "paras"},
            "b": {k: v for k, v in fin_b.items() if k != "paras"},
            **fin_cmp,
        },
        "wins_a": sum(1 for d in chunk_diffs if d["winner"] == "A"),
        "wins_b": sum(1 for d in chunk_diffs if d["winner"] == "B"),
        "ties": sum(1 for d in chunk_diffs if d["winner"] == "tie"),
        "report_text": "\n".join(report_lines),
    }


def diagnose_book_dir(book_dir: str, reset_bad: bool = False, reset_truncated: bool = False, reset_warnings: bool = False) -> list[str]:
    return analyze_book_dir(book_dir, reset_bad=reset_bad, reset_truncated=reset_truncated, reset_warnings=reset_warnings)["text_lines"]


def analyze_target(target_path: str, reset_bad: bool = False, progress_cb=None, reset_truncated: bool = False, cancel_event=None, only_dirs: list | None = None, reset_warnings: bool = False) -> dict:
    target = os.path.abspath(target_path)
    # v1.7.9: GUI „☑️ Wybrane książki” — tylko zaznaczone foldery, w kolejności z listy
    book_dirs = [d for d in (only_dirs or []) if os.path.isdir(d)] or discover_book_dirs(target)
    books: list[dict] = []
    all_lines: list[str] = [
        f"AQUARIUS CODEX PRO - BACKUP ANALYZER ({datetime.now().strftime('%Y-%m-%d %H:%M:%S')})",
        f"Cel skanowania: {target}",
        f"Znaleziono folderów: {len(book_dirs)}",
        "",
    ]

    total_books = len(book_dirs)
    for b_idx, bdir in enumerate(book_dirs, start=1):
        def _inner_cb(fname, cur_c, tot_c, key=None, _bi=b_idx, _tb=total_books):
            # v1.7.9x: paczki to 15–70% pracy nad książką; reszta to etapy (plik końcowy, oryginał, grafiki, PDF, ocena)
            if progress_cb:
                if tot_c is not None and tot_c < 0:
                    frac = max(0.0, min(1.0, float(cur_c)))
                    label = f"§{key}"
                else:
                    frac = 0.15 + 0.55 * (cur_c / max(1, tot_c))
                    label = f"§st_chunks|{cur_c}|{tot_c}"
                pct = int((((_bi - 1) + frac) / max(1, _tb)) * 100)
                progress_cb(min(99, pct), f"[{_bi}/{_tb}] {fname} · {label}")

        _check_cancel(cancel_event)
        res = analyze_book_dir(bdir, reset_bad=reset_bad, progress_cb=_inner_cb, reset_truncated=reset_truncated, cancel_event=cancel_event, reset_warnings=reset_warnings)
        books.append(res)
        all_lines.extend(res["text_lines"])

    if len(books) >= 2:
        all_lines[4:4] = _build_whole_backup_overview_lines(books)
    scored_books = [b["score"] for b in books if b["total_chunks"] > 0]
    avg_score = int(round(sum(scored_books) / len(scored_books))) if scored_books else 0

    summary = {
        "target": target,
        "scanned_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "books_count": len(books),
        "books_ok": sum(1 for b in books if b["status"] == "ok"),
        "books_warning": sum(1 for b in books if b["status"] == "warning"),
        "books_critical": sum(1 for b in books if b["status"] == "critical"),
        "total_chunks": sum(b["total_chunks"] for b in books),
        "chunks_with_pdf": sum(b["chunks_with_pdf"] for b in books),
        "total_critical": sum(b["critical_count"] for b in books),
        "total_truncated": sum(len(b.get("truncated_chunks") or []) for b in books),
        "total_warnings": sum(b["warning_count"] for b in books),
        "avg_score": avg_score,
        "books": books,
        "report_text": "\n".join(all_lines),
    }
    return summary


REPORTS_DIR = os.path.join(APP_DIR, "Raports")


def _report_out_path(user_path: str, name_hint: str) -> str:
    """v1.7.6: raporty trafiają do Aquarius Codex PRO\\Raports (sama nazwa pliku → do Raports; brak nazwy → automatyczna)."""
    os.makedirs(REPORTS_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    if not user_path:
        safe = re.sub(r'[\\/*?:"<>|\s]+', "_", name_hint or "raport").strip("._") or "raport"
        return os.path.join(REPORTS_DIR, f"{safe[:90]}_raport_{ts}.txt")
    if not os.path.isabs(user_path) and not os.path.dirname(user_path):
        return os.path.join(REPORTS_DIR, user_path)
    return os.path.abspath(user_path)


def main():
    parser = argparse.ArgumentParser(
        description="Analiza i diagnostyka paczek HTML, plików końcowych, grafik, glosariusza i SQLite w backup/ Aquarius Codex Pro."
    )
    parser.add_argument(
        "target",
        nargs="?",
        default=os.path.join(APP_DIR, "backup"),
        help="Ścieżka do folderu backup/ lub konkretnego podfolderu książki (domyślnie ./backup).",
    )
    parser.add_argument(
        "--report",
        default="",
        help="Plik .txt raportu (sama nazwa → zapis do Raports\\; domyślnie raport zapisuje się automatycznie w Raports\\).",
    )
    parser.add_argument(
        "--reset-bad",
        action="store_true",
        help="Usuwa krytycznie uszkodzone paczki HTML i odpina je w progress.json do ponownego wygenerowania.",
    )
    parser.add_argument(
        "--reset-truncated",
        action="store_true",
        help="Usuwa paczki z urwanym tekstem (którego składanie nie naprawiło) i odpina je w progress.json do ponownego tłumaczenia.",
    )
    parser.add_argument(
        "--reset-warnings",
        action="store_true",
        help="Przenosi wszystkie paczki z ostrzeżeniami (⚠️) do _ACX_analizy/reset_* i odpina je w progress.json do ponownego tłumaczenia.",
    )
    parser.add_argument(
        "--reset-chunks",
        default="",
        metavar="NR,NR,...",
        help="v1.7.9: resetuje WSKAZANE paczki jednej książki (np. 271,274,333,434) — usuwa ich HTML i odpina w progress.json; "
             "target musi wskazywać folder książki w backup/.",
    )
    parser.add_argument(
        "--compare",
        nargs=2,
        metavar=("DIR_A", "DIR_B"),
        help="Porównaj jakość tłumaczenia dwóch folderów backupu (np. Model A vs Model B).",
    )
    args = parser.parse_args()

    if args.compare:
        comp = compare_book_dirs(args.compare[0], args.compare[1])
        print(comp["report_text"])
        hint = "compare_" + os.path.basename(os.path.normpath(args.compare[0])) + "_VS_" + os.path.basename(os.path.normpath(args.compare[1]))
        out_p = _report_out_path(args.report, hint)
        with open(out_p, "w", encoding="utf-8") as f:
            f.write(comp["report_text"])
        print(f"\n💾 Raport porównawczy zapisany do: {out_p}")
        sys.exit(0)

    target = os.path.abspath(args.target)
    if not os.path.isdir(target):
        print(f"[!] Nie znaleziono folderu: {target}")
        sys.exit(1)

    if args.reset_chunks:
        try:
            nums = sorted({int(x) for x in re.split(r"[,;\s]+", args.reset_chunks.strip()) if x.strip()})
        except ValueError:
            print("[!] --reset-chunks: podaj numery paczek oddzielone przecinkami, np. 271,274,333")
            sys.exit(1)
        if not is_book_backup_dir(target):
            print(f"[!] --reset-chunks wymaga folderu JEDNEJ książki (z *_progress.json): {target}")
            sys.exit(1)
        res_rc = reset_chunks_in_book_dir(target, nums)
        print(("✅ " if res_rc.get("ok") else "[!] ") + str(res_rc.get("message", "")))
        print(f"   Paczki: {', '.join(str(n) for n in nums)} — uruchom teraz zwykłe tłumaczenie tej książki (NIE rebuild), "
              "aby przetłumaczyć tylko te paczki i złożyć książkę od nowa.")
        sys.exit(0 if res_rc.get("ok") else 1)

    result = analyze_target(target, reset_bad=args.reset_bad, reset_truncated=args.reset_truncated, reset_warnings=args.reset_warnings)
    if not result["books"]:
        print(f"[!] Brak podfolderów z paczkami w: {target}")
        sys.exit(0)

    print(result["report_text"])

    hint = os.path.basename(os.path.normpath(target)) if len(result["books"]) == 1 else f"{os.path.basename(os.path.normpath(target))}_{len(result['books'])}_ksiazki"
    out_p = _report_out_path(args.report, hint)
    with open(out_p, "w", encoding="utf-8") as f:
        f.write(result["report_text"])
    print(f"\n💾 Raport zapisany do: {out_p}")

