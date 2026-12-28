"""Pipeline stage: stage_setup."""
from __future__ import annotations
import logging

from acx_core._compat_exports import *  # noqa: F401, F403

logger = logging.getLogger(__name__)


def _with_inline_text(input_pdf: str) -> tuple[str, dict]:
    """Numbers and marks kept in the PDF as tiny pictures become real text in a working copy; the original stays as is."""
    from acx_core.extractors.inline_images import cached_text_pdf

    try:
        path, info = cached_text_pdf(input_pdf)
    except Exception as err:
        logger.warning("Nie udało się odczytać drobnych obrazków w tekście PDF: %s", err)
        return input_pdf, {}
    if path:
        print(f"🔡 Liczby i znaki zapisane w PDF jako obrazki: odczytano {info['replaced']} na {info['pages']} str. i wstawiono do tekstu (lokalny OCR, 0 tokenów).")
    if info.get("unread"):
        print(f"⚠️ Drobne obrazki w tekście, których nie dało się odczytać: {info['unread']} — sprawdź te miejsca w oryginale (str. {', '.join(map(str, info['unread_pages'][:15]))}).")
    return path or input_pdf, info


def run_stage_setup(ctx: dict) -> None:
    script_dir = ctx.get("script_dir")

    install_excepthook()
    if len(sys.argv) < 2:
        print("Błąd: Podaj ścieżkę do pliku PDF.")
        sys.exit(1)

    raw_path = sys.argv[1].replace('"', "").replace("'", "").strip()
    input_pdf = os.path.abspath(raw_path)

    if not os.path.exists(input_pdf):
        print(f"Błąd: Nie znaleziono pliku: {input_pdf}")
        sys.exit(1)

    script_dir = os.path.abspath(script_dir) if script_dir else APP_DIR
    ui_lang = os.environ.get("AQUARIUS_UI_LANG", "pl").strip().lower()
    init_ui_log_strings(script_dir, ui_lang)

    target_lang, target_lang_name, toc_heading = select_target_language()
    lang_upper = target_lang.upper()

    output_dir = os.path.join(script_dir, "pdf_out")
    os.makedirs(output_dir, exist_ok=True)

    base_name = os.path.splitext(os.path.basename(input_pdf))[0]
    glossary_file = os.path.join(output_dir, f"{base_name}_{lang_upper}_glossary.txt")
    custom_gloss_env = os.environ.get("AQUARIUS_CUSTOM_GLOSSARY_FILE", "").strip()
    if custom_gloss_env and os.path.isfile(custom_gloss_env):
        if os.path.abspath(custom_gloss_env) != os.path.abspath(glossary_file):
            try:
                loaded_custom = load_glossary_entries(custom_gloss_env)
                if loaded_custom:
                    save_glossary_entries(glossary_file, loaded_custom)
            except Exception as err:
                logger.warning("Nie udało się skopiować własnego glosariusza do glosariusza książki: %s", err)

    api_url = os.environ.get("AQUARIUS_API_URL", "http://127.0.0.1:1234/v1").strip()
    api_key = os.environ.get("AQUARIUS_API_KEY", "local").strip()
    model_id = os.environ.get("AQUARIUS_MODEL_ID", "google/gemma-4-12b").strip()

    use_expert = os.environ.get("AQUARIUS_USE_EXPERT", "0").strip() == "1"
    expert_api_url = os.environ.get("AQUARIUS_EXPERT_API_URL", "").strip()
    expert_api_key = os.environ.get("AQUARIUS_EXPERT_API_KEY", "").strip()
    expert_model_id = os.environ.get("AQUARIUS_EXPERT_MODEL_ID", "").strip()

    use_expert2 = os.environ.get("AQUARIUS_USE_EXPERT2", "0").strip() == "1"
    expert2_role = os.environ.get("AQUARIUS_EXPERT2_ROLE", "fallback").strip().lower()
    if expert2_role not in ("fallback", "translation"):
        expert2_role = "fallback"
    expert2_api_url = os.environ.get("AQUARIUS_EXPERT2_API_URL", "").strip()
    expert2_api_key = os.environ.get("AQUARIUS_EXPERT2_API_KEY", "").strip()
    expert2_model_id = os.environ.get("AQUARIUS_EXPERT2_MODEL_ID", "").strip()

    use_hybrid_gt = os.environ.get("AQUARIUS_USE_HYBRID_GT", "0").strip() == "1"
    hybrid_gt_role = os.environ.get("AQUARIUS_HYBRID_GT_ROLE", "fallback").strip().lower()
    if hybrid_gt_role not in ("fallback", "translation"):
        hybrid_gt_role = "fallback"

    cloud_slots = _parse_cloud_slots_from_env()
    if not cloud_slots and expert_api_url and expert_model_id and _has_valid_api_key(expert_api_url, expert_api_key):
        cloud_slots.append({
            "name": "Cloud #1",
            "model_id": expert_model_id,
            "api_url": expert_api_url,
            "api_key": expert_api_key or "local",
        })

    ai_mode = os.environ.get("AQUARIUS_AI_MODE", "").strip().lower()
    if ai_mode not in ("local", "cloud", "hybrid"):
        ai_mode = "hybrid" if use_expert else "local"

    local_engine = None
    translation_chain: list[dict] = []
    expert_chain: list[dict] = []

    if ai_mode == "cloud":
        if not cloud_slots:
            cloud_slots.append({
                "name": "Cloud #3 (Google Translate)",
                "model_id": "google-translate",
                "api_url": "https://translate.googleapis.com/translate_a/single",
                "api_key": "free",
            })
        translation_chain = list(cloud_slots)
        expert_chain = list(cloud_slots)
        api_url = cloud_slots[0]["api_url"]
        api_key = cloud_slots[0]["api_key"]
        model_id = cloud_slots[0]["model_id"]
        e_url, e_key, e_model = api_url, api_key, model_id
    elif ai_mode == "hybrid":
        exp1_engine = (
            {"name": "Ext. #1", "model_id": expert_model_id, "api_url": expert_api_url, "api_key": expert_api_key or "local"}
            if (expert_model_id and expert_api_url and _has_valid_api_key(expert_api_url, expert_api_key))
            else None
        )
        exp2_engine = (
            {"name": "Ext. #2", "model_id": expert2_model_id, "api_url": expert2_api_url, "api_key": expert2_api_key or "local"}
            if (use_expert2 and expert2_model_id and expert2_api_url and _has_valid_api_key(expert2_api_url, expert2_api_key))
            else None
        )
        gt_engine = (
            {
                "name": "Hybrid GT (Google Translate)",
                "model_id": "google-translate",
                "api_url": "https://translate.googleapis.com/translate_a/single",
                "api_key": "free",
            }
            if use_hybrid_gt
            else None
        )
        local_engine = {"name": "Local", "model_id": model_id, "api_url": api_url, "api_key": api_key or "local"}

        extra_cloud_backups = [s for s in cloud_slots if not _is_google_translate_engine(s)]

        if exp2_engine and expert2_role == "translation":
            raw_trans = [exp2_engine, local_engine, exp1_engine] + extra_cloud_backups
        else:
            raw_trans = [local_engine, exp1_engine]
            if exp2_engine and expert2_role == "fallback":
                raw_trans.append(exp2_engine)
            raw_trans.extend(extra_cloud_backups)

        if gt_engine:
            if hybrid_gt_role == "translation":
                raw_trans.insert(0, gt_engine)
            else:
                raw_trans.append(gt_engine)

        translation_chain = _dedupe_engines(raw_trans)
        expert_chain = _dedupe_engines([exp1_engine, exp2_engine] + extra_cloud_backups + [local_engine])
        first_exp = expert_chain[0] if expert_chain else local_engine
        e_url, e_key, e_model = first_exp["api_url"], first_exp["api_key"], first_exp["model_id"]
    else:
        ai_mode = "local"
        local_engine = {"name": "Local", "model_id": model_id, "api_url": api_url, "api_key": api_key or "local"}
        translation_chain = [local_engine]
        expert_chain = [local_engine]
        e_url, e_key, e_model = api_url, api_key, model_id
    env_analysis_chain = _parse_engine_chain_env("AQUARIUS_ANALYSIS_CHAIN_JSON")
    env_translation_chain = _parse_engine_chain_env("AQUARIUS_TRANSLATION_CHAIN_JSON")
    env_proofread_chain = _parse_engine_chain_env("AQUARIUS_PROOFREAD_CHAIN_JSON")

    if env_analysis_chain:
        expert_chain = env_analysis_chain
        e_url, e_key, e_model = expert_chain[0]["api_url"], expert_chain[0]["api_key"], expert_chain[0]["model_id"]
    if env_translation_chain:
        translation_chain = env_translation_chain
        api_url, api_key, model_id = translation_chain[0]["api_url"], translation_chain[0]["api_key"], translation_chain[0]["model_id"]
    if "--scan-glossary" in sys.argv:
        scan_book_for_glossary(
            input_pdf, glossary_file, target_lang_name, e_url, e_key, e_model,
            fallback_api_url=api_url, fallback_api_key=api_key, fallback_model_id=model_id,
            expert_chain=expert_chain,
        )
        sys.exit(0)
    gloss_ws = ensure_glossary_workspace(script_dir)
    version_db_path = os.path.join(output_dir, f"{base_name}_{lang_upper}_terminology_history.sqlite")

    if "--apply-glossary" in sys.argv:
        apply_glossary_to_existing_chunks(input_pdf, target_lang, output_dir, script_dir, glossary_file)
        sys.exit(0)
    if "--check-outdated" in sys.argv or "--reprocess-outdated" in sys.argv:
        tmp_rel = TerminologyHotReloader(
            glossary_file,
            shared_glossary_json=gloss_ws["shared_glossary_json"],
            rules_file=gloss_ws["rules_file"],
            prompt_template_file=gloss_ws["prompt_template_file"],
            use_glossary=True,
        )
        cur_b = tmp_rel.check_and_reload(silent=True)
        tmp_rel.stop()
        db_cand = version_db_path
        if not os.path.isfile(db_cand):
            b_root = os.path.join(script_dir, "backup")
            clean_bn = re.sub(r'[\\/*?:"<>|]', "_", base_name)
            suf = f"_{clean_bn}_{lang_upper}".lower()
            if os.path.isdir(b_root):
                for dn in sorted(os.listdir(b_root), reverse=True):
                    cand_p = os.path.join(b_root, dn, os.path.basename(version_db_path))
                    if dn.lower().endswith(suf) and os.path.isfile(cand_p):
                        db_cand = cand_p
                        break
        vstore_cli = TerminologyVersionStore(db_cand)
        outdated = vstore_cli.find_outdated_chunks(cur_b)
        print(f"📊 Aktualna wersja terminologii: {cur_b['bundle_version']} (pojęć: {len(cur_b['glossary_dict'])})")
        if not outdated:
            print("✅ Wszystkie paczki w historii SQLite są aktualne względem bieżącego glosariusza i rules.txt.")
        else:
            idxs = [r["chunk_idx"] for r in outdated]
            print(f"🔄 Paczki przetworzone na starszej wersji terminologii ({len(outdated)} szt.): {idxs}")
            for r in outdated:
                print(f"   • Paczka #{r['chunk_idx']} [{r['stage']} | {r['engine_model']} | {r['created_at']}]: " + ", ".join(r["reasons"]))
            if "--reprocess-outdated" in sys.argv:
                pf_c = os.path.join(output_dir, f"{'PR_' if runtime.PROOFREAD_ONLY else ''}{base_name}_{lang_upper}_progress.json")
                if os.path.isfile(pf_c):
                    pd_c = load_progress(pf_c)
                    for ci in idxs:
                        pd_c.get("proofread", {}).pop(str(ci), None)
                    save_progress(pf_c, pd_c)
                    print(f"🔧 Zresetowano etap Korekty AI dla {len(idxs)} przestarzałych paczek w {os.path.basename(pf_c)}.")
        sys.exit(0)

    logs_dir = os.path.join(script_dir, "logs")
    os.makedirs(logs_dir, exist_ok=True)
    safe_base = re.sub(r'[\\/*?:"<>|]', "_", base_name)
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    # v1.7.9: Korekta AI → prefiks CO_ (dawniej PR_; pliki robocze PR_*_chunk_* zostają bez zmian dla zgodności)
    mode_prefix = "CO" if runtime.PROOFREAD_ONLY else {"local": "LO", "hybrid": "HY", "cloud": "CL"}.get(ai_mode, "LO")
    rebuild_only = "--rebuild" in sys.argv
    rebuild_source_dir = ""
    # v1.7.9: GUI może wskazać folder backupu, do którego trafi wynik (kontynuacja z backupu po resecie paczek)
    backup_target_override = os.environ.get("AQUARIUS_BACKUP_TARGET_DIR", "").strip()
    if backup_target_override and os.path.isdir(backup_target_override) and not rebuild_only:
        m_bt = re.match(r"^((?:RE\d*_)?(?:LO|HY|CL|PR|CO))_", os.path.basename(os.path.normpath(backup_target_override)))
        if m_bt:
            mode_prefix = m_bt.group(1)
    else:
        backup_target_override = ""
    # v1.7.9: nazwa wyjściowa korekty bez podwójnego języka (CO_HY_Tytuł_PL zamiast PR_HY_Tytuł_PL_PL)
    out_base_name = re.sub(rf"_{re.escape(lang_upper)}$", "", base_name, flags=re.IGNORECASE) if runtime.PROOFREAD_ONLY else base_name

    # v1.7.7: BLOKADA — gotowe tłumaczenie z Aquarius w języku docelowym podane jako plik wejściowy
    # (np. HY_Książka_PL.pdf przy tłumaczeniu na polski). Bez tej blokady program tłumaczył PL→PL całą książkę
    # i przepalał limity API. Korekta AI (PR) celowo pracuje na gotowych plikach — jej nie blokujemy.
    if not runtime.PROOFREAD_ONLY and input_pdf.lower().endswith(".pdf"):
        stem_in = os.path.splitext(os.path.basename(input_pdf))[0]
        same_lang_name = re.search(rf"_{re.escape(lang_upper)}(?:_|$)", stem_in, flags=re.IGNORECASE) is not None
        if same_lang_name and is_aquarius_output_pdf(input_pdf):
            print(f"❌ ZATRZYMANO: plik wejściowy to GOTOWE TŁUMACZENIE z Aquarius Codex Pro ({os.path.basename(input_pdf)}),")
            print(f"   a nie oryginał książki. Tłumaczenie {lang_upper} → {lang_upper} nie ma sensu i zużyłoby limity API.")
            print("   ➜ Wczytaj plik ORYGINAŁU (bez prefiksu LO_/HY_/CL_/CO_/PR_/RE_ i bez końcówki języka).")
            print("   ➜ Szybka przebudowa też potrzebuje oryginału — z niego bierze spis treści, zakładki i numery stron.")
            print("   ➜ Chcesz tylko poprawić styl gotowego tłumaczenia? Użyj trybu 🎓 Korekta AI.")
            sys.exit(3)
    if rebuild_only:
        manual_bdir = os.environ.get("AQUARIUS_REBUILD_BACKUP_DIR", "").strip()
        chosen_bdir = ""
        chosen_dname = ""

        # v1.7.9c: ręcznie wskazany folder backupu musi pasować do książki — inaczej przebudowa Jürgensona
        # wzięła paczki książki 19 (folder został zapamiętany w GUI z poprzedniej przebudowy) i zaczęła tłumaczyć od zera.
        if manual_bdir and os.path.isdir(manual_bdir):
            def _core_norm(name: str) -> str:
                n = re.sub(r"^(?:(?:RE\d*_)?(?:LO|HY|CL|PR|CO)_)+", "", name or "", flags=re.IGNORECASE)
                n = re.sub(rf"_{re.escape(lang_upper)}(?:_.*)?$", "", n, flags=re.IGNORECASE)
                n = unicodedata.normalize("NFKD", n)
                return re.sub(r"[^a-z0-9]", "", "".join(c for c in n if not unicodedata.combining(c)).lower())
            _in_core = _core_norm(safe_base)
            _bd_core = _core_norm(os.path.basename(os.path.abspath(manual_bdir).rstrip("\\/")))
            _ok_match = bool(_in_core and _bd_core) and (
                _in_core in _bd_core or _bd_core in _in_core
                or difflib.SequenceMatcher(None, _in_core, _bd_core).ratio() >= 0.8
            )
            if not _ok_match:
                print(f"⚠️ Wskazany folder backupu „{os.path.basename(manual_bdir)}” NIE pasuje do książki „{safe_base}” — pomijam go i szukam właściwego backupu automatycznie.")
                manual_bdir = ""
        if manual_bdir and os.path.isdir(manual_bdir):
            chosen_bdir = os.path.abspath(manual_bdir)
            chosen_dname = os.path.basename(chosen_bdir.rstrip("\\/"))
        else:
            backup_root = os.path.join(script_dir, "backup")
            stripped_base = re.sub(r"^(?:RE\d*_)?(?:LO|HY|CL|PR|CO)_", "", safe_base, flags=re.IGNORECASE)
            stripped_base = re.sub(rf"_{re.escape(lang_upper)}(?:_.*)?$", "", stripped_base, flags=re.IGNORECASE)
            exact_targets = {
                safe_base.lower(),
                f"{safe_base}_{lang_upper}".lower(),
                stripped_base.lower(),
                f"{stripped_base}_{lang_upper}".lower(),
            }
            suffix_targets = {
                f"_{safe_base}_{lang_upper}".lower(),
                f"_{stripped_base}_{lang_upper}".lower(),
            }
            cand_bdirs = []
            if os.path.isdir(backup_root):
                for dname in os.listdir(backup_root):
                    full_d = os.path.join(backup_root, dname)
                    if not os.path.isdir(full_d):
                        continue
                    dlow = dname.lower()
                    if dlow in exact_targets or any(s and dlow.endswith(s) for s in suffix_targets):
                        cand_bdirs.append((os.path.getmtime(full_d), dname, full_d))
            cand_bdirs.sort(key=lambda x: x[0], reverse=True)
            if cand_bdirs:
                _, chosen_dname, chosen_bdir = cand_bdirs[0]

        if chosen_bdir:
            rebuild_source_dir = chosen_bdir
            m_pref = re.match(r"^(?:RE\d*_)?(LO|HY|CL|PR|CO)_", chosen_dname)
            if m_pref and not runtime.PROOFREAD_ONLY:
                mode_prefix = m_pref.group(1)
            _rebuild_src_mode = mode_prefix

            found_prog_file = ""
            for fn_p in os.listdir(chosen_bdir):
                m_prog = re.match(rf"^(?:PR_)?(.+?)(?:_{re.escape(lang_upper)})?_progress\.json$", fn_p, flags=re.IGNORECASE)
                if m_prog:
                    found_prog_file = fn_p
                    base_name = m_prog.group(1)
                    safe_base = re.sub(r'[\\/*?:"<>|]', "_", base_name)
                    glossary_file = os.path.join(output_dir, f"{base_name}_{lang_upper}_glossary.txt")
                    break
            if not found_prog_file:
                for fn_p in os.listdir(chosen_bdir):
                    m_chk = re.match(rf"^(?:PR_)?(.+?)(?:_{re.escape(lang_upper)})?_chunk_\d+", fn_p, flags=re.IGNORECASE)
                    if m_chk and fn_p.lower().endswith(".html"):
                        base_name = m_chk.group(1)
                        safe_base = re.sub(r'[\\/*?:"<>|]', "_", base_name)
                        glossary_file = os.path.join(output_dir, f"{base_name}_{lang_upper}_glossary.txt")
                        break

            img_subdir_copied = False
            fallback_subdirs = []
            for fname in os.listdir(chosen_bdir):
                src_p = os.path.join(chosen_bdir, fname)
                dst_p = os.path.join(output_dir, fname)
                if os.path.isfile(src_p) and (
                    "_chunk_" in fname
                    or fname.endswith(("_progress.json", "_cover.png", "_glossary.txt", "_glossary.json", "_editor.json", "_terminology_history.sqlite"))
                ):
                    need_copy = not os.path.exists(dst_p)
                    if not need_copy and fname.endswith("_progress.json"):
                        if not load_progress(dst_p).get("completed") and load_progress(src_p).get("completed"):
                            need_copy = True
                    if need_copy:
                        shutil.copy2(src_p, dst_p)
                elif os.path.isdir(src_p):
                    if fname.lower() == base_name.lower():
                        dst_img = os.path.join(output_dir, base_name)
                        if not os.path.exists(dst_img):
                            shutil.copytree(src_p, dst_img)
                        img_subdir_copied = True
                    else:
                        fallback_subdirs.append(src_p)

            if not img_subdir_copied and len(fallback_subdirs) == 1:
                dst_img = os.path.join(output_dir, base_name)
                if not os.path.exists(dst_img):
                    shutil.copytree(fallback_subdirs[0], dst_img)

            # Obsługa bardzo starego progress.json (bez _{LANG} w nazwie)
            expected_pf = os.path.join(output_dir, f"{base_name}_{lang_upper}_progress.json")
            legacy_pf = os.path.join(output_dir, f"{base_name}_progress.json")
            if os.path.exists(legacy_pf) and (
                not os.path.exists(expected_pf) or not load_progress(expected_pf).get("completed")
            ):
                shutil.copy2(legacy_pf, expected_pf)

            for pf_cand in (
                expected_pf,
                os.path.join(output_dir, f"PR_{base_name}_{lang_upper}_progress.json"),
            ):
                if os.path.exists(pf_cand):
                    pd_tmp = load_progress(pf_cand)
                    remapped = {}
                    for k, old_p in (pd_tmp.get("completed") or {}).items():
                        new_p = os.path.join(output_dir, os.path.basename(old_p))
                        if os.path.exists(new_p):
                            remapped[str(k)] = new_p
                    if not remapped:
                        for fn_d in sorted(os.listdir(output_dir)):
                            if not fn_d.lower().endswith(".html") or "cover" in fn_d.lower():
                                continue
                            if base_name.lower() in fn_d.lower() and "_chunk_" in fn_d.lower():
                                m_ci = re.search(r"_chunk_(\d+)", fn_d, flags=re.IGNORECASE)
                                if m_ci:
                                    remapped[str(int(m_ci.group(1)))] = os.path.join(output_dir, fn_d)
                    if remapped:
                        pd_tmp["completed"] = remapped
                        save_progress(pf_cand, pd_tmp)
    # v1.7.9: wynik Szybkiej przebudowy trafia pod RE_ (kolejne: RE1_, RE2_…) do OSOBNEGO folderu backupu —
    # pierwsze tłumaczenie (HY_/LO_/CL_) i wcześniejsze przebudowy zostają nietknięte do analizy i porównań.
    if rebuild_only:
        try:
            _src_mode = _rebuild_src_mode
        except NameError:
            _src_mode = mode_prefix
        _src_mode = re.sub(r"^RE\d*_", "", _src_mode or "HY")
        _safe_b = re.sub(r'[\\/*?:"<>|]', "_", base_name)
        _re_nums: list[int] = []
        _broot = os.path.join(script_dir, "backup")
        if os.path.isdir(_broot):
            for _dn in os.listdir(_broot):
                _m_re = re.match(
                    rf"^RE(\d*)_{re.escape(_src_mode)}_{re.escape(_safe_b)}_{re.escape(lang_upper)}$", _dn, flags=re.IGNORECASE
                )
                if _m_re:
                    _re_nums.append(int(_m_re.group(1) or 0))
        _re_label = "RE" if not _re_nums else f"RE{max(_re_nums) + 1}"
        mode_prefix = f"{_re_label}_{_src_mode}"
        print(f"🔁 Wynik przebudowy zostanie zapisany jako NOWA wersja: {mode_prefix}_{_safe_b}_{lang_upper} (oryginał i wcześniejsze wersje bez zmian).")
    log_file_path = os.path.join(logs_dir, f"{timestamp}_{mode_prefix}_{safe_base}_{lang_upper}.txt")

    tee_out = TeeLogger(log_file_path, sys.stdout)
    tee_err = TeeLogger(log_file_path, sys.stderr)
    sys.stdout = tee_out
    sys.stderr = tee_err

    try:
        log_retention_days = int(os.environ.get("AQUARIUS_LOG_RETENTION_DAYS", "7"))
    except ValueError:
        log_retention_days = 7
    if log_retention_days > 0:
        deleted_logs = cleanup_old_logs(logs_dir, retention_days=log_retention_days, keep_min=5)
        if deleted_logs:
            print(f"🧹 Wyczyszczono {deleted_logs} starych plików logów (starszych niż {log_retention_days} dni).")

    doctranslate_exe = r"C:\doctranslate-env\Scripts\doctranslate.exe"
    if not os.path.exists(doctranslate_exe):
        doctranslate_exe = "doctranslate"

    try:
        chunk_size = max(1, min(10, int(os.environ.get("AQUARIUS_CHUNK_SIZE", "5"))))
    except ValueError:
        chunk_size = 5

    use_glossary = os.environ.get("AQUARIUS_USE_GLOSSARY", "1").strip() != "0"
    auto_glossary = os.environ.get("AQUARIUS_AUTO_GLOSSARY", "1").strip() != "0"
    auto_scan_glossary = os.environ.get("AQUARIUS_AUTO_SCAN_GLOSSARY", "0").strip() == "1"

    doctranslate_prompt_flag = detect_doctranslate_prompt_flag(doctranslate_exe)
    doctranslate_temp_flag = detect_doctranslate_temp_flag(doctranslate_exe)
    doctranslate_thinking_args = detect_doctranslate_thinking_args(doctranslate_exe) if runtime.DISABLE_REASONING else []

    is_epub = input_pdf.lower().endswith(".epub")
    translate_title_enabled = os.environ.get("AQUARIUS_TRANSLATE_TITLE", "1").strip() != "0"

    if runtime.PROOFREAD_ONLY or rebuild_only:
        auto_scan_glossary = False
        auto_glossary = False
        translate_title_enabled = False

    progress_file = os.path.join(output_dir, f"{'PR_' if runtime.PROOFREAD_ONLY else ''}{base_name}_{lang_upper}_progress.json")
    progress = load_progress(progress_file)

    if progress.get("completed") and "chunk_size" in progress:
        saved_chunk = int(progress["chunk_size"])
        if saved_chunk != chunk_size:
            print(f"[!] Wznawianie sesji: zachowuję zapisany rozmiar paczki ({saved_chunk}) zamiast nowego ({chunk_size}).")
        chunk_size = saved_chunk
    else:
        progress["chunk_size"] = chunk_size
    if rebuild_only:
        if rebuild_source_dir:
            print(f"📦 Przywrócono paczki robocze z backupu: {rebuild_source_dir}")
        has_disk_chunks = any(
            f.endswith(".html") and "_chunk_" in f and base_name.lower() in f.lower()
            for f in os.listdir(output_dir)
        )
        if not progress.get("completed") and not has_disk_chunks:
            print("❌ Tryb --rebuild: nie znaleziono gotowych paczek HTML w pdf_out/ ani w backup/ dla tego pliku i języka.")
            print("   Wskazówka: w zakładce 🎓 Korekta wskaż ręcznie folder backupu przyciskiem [📦 Folder] lub sprawdź język docelowy.")
            sys.stdout = tee_out.terminal
            sys.stderr = tee_err.terminal
            tee_out.close()
            tee_err.close()
            sys.exit(1)

    translate_from_p1 = os.environ.get("AQUARIUS_TRANSLATE_FROM_P1", "0").strip() == "1"
    images_dir = os.path.join(output_dir, base_name)
    cover_png = os.path.join(output_dir, f"{base_name}_cover.png")

    reader = None
    epub_data = None
    if is_epub:
        epub_data = parse_epub_book(input_pdf, images_dir, cover_png, chunk_size=chunk_size, translate_from_p1=translate_from_p1)
        total_pages = len(epub_data["chunks"])
        start_page = 0
        total_chunks = max(1, total_pages)
    else:
        _inline = {}
        if not runtime.PROOFREAD_ONLY and os.environ.get("AQUARIUS_INLINE_IMAGE_TEXT", "1").strip() != "0":
            _with_text, _inline = _with_inline_text(input_pdf)
            if rebuild_only and not runtime.REBUILD_HEAL and not progress.get("inline_text_v"):
                # a rebuild without AI cannot change the translated sentences, so the numbers stay as pictures
                if _inline.get("replaced_pages"):
                    print("💡 Zdania z tymi liczbami przetłumaczono wcześniej bez nich. Aby je poprawić, włącz przy przebudowie "
                          "„🔁 Dotłumacz i napraw” — ponownie pójdą tylko paczki z tych stron.")
            else:
                input_pdf = _with_text
        ctx["inline_text_info"] = _inline
        reader = PdfReader(input_pdf)
        total_pages = len(reader.pages)
        start_page = 0 if (translate_from_p1 or total_pages <= 1) else 1
        total_chunks = math.ceil((total_pages - start_page) / chunk_size) if total_pages > start_page else 1
        pdf_meta = reader.metadata or {}
        if (
            bool(pdf_meta.get("/ACX_ID"))
            or "aquarius codex" in str(pdf_meta.get("/Creator") or "").lower()
            or "aquarius codex" in str(pdf_meta.get("/Producer") or "").lower()
        ):
            print("⚠️ Wykryto PDF wygenerowany wcześniej przez Aquarius Codex Pro (zawiera znak wodny i kolofon).")
            if not runtime.PROOFREAD_ONLY:
                print("   ℹ️ Traktuję go jako źródło do przetłumaczenia na inny język (nazwa nie wskazuje języka docelowego).")
            if runtime.PROOFREAD_ONLY:
                print("   💡 Wskazówka: znaki wodne i stary kolofon zostaną automatycznie odfiltrowane, ale do korekty najlepiej użyć pliku .epub lub oryginału + --rebuild.")

    # v1.7.7: BLOKADA — zapisane paczki nie pasują do wczytanego pliku (np. 482 paczki w backupie, a plik daje 262).
    # Najczęściej to zły plik wejściowy; brakujące paczki zostałyby „przetłumaczone” z obcych stron.
    if not runtime.PROOFREAD_ONLY:
        try:
            saved_keys = [int(k) for k in (progress.get("completed") or {}).keys() if str(k).isdigit()]
        except Exception:
            saved_keys = []
        max_saved = max(saved_keys) if saved_keys else 0
        if max_saved > total_chunks and max_saved > int(total_chunks * 1.25) + 2:
            print(f"❌ ZATRZYMANO: zapisane paczki tej książki sięgają nr {max_saved}, a wczytany plik daje tylko {total_chunks} paczek.")
            print(f"   To znaczy, że wczytano INNY plik niż ten, z którego powstało tłumaczenie ({os.path.basename(input_pdf)}).")
            print("   ➜ Wczytaj ten sam plik ORYGINAŁU, z którego książka była tłumaczona. Nic nie zostało zmienione.")
            sys.stdout = tee_out.terminal
            sys.stderr = tee_err.terminal
            tee_out.close()
            tee_err.close()
            sys.exit(3)

    print("=== AQUARIUS CODEX PRO | HYBRID AI BOOK TRANSLATOR (PDF / EPUB) ===")
    print(f"Data uruchomienia: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Format wejściowy:  {'EPUB (natywny, bez Doclinga)' if is_epub else 'PDF (Docling + Plan B)'}")
    print(f"Język docelowy:    {target_lang_name} ({target_lang})")
    print(f"Plik logu:         {log_file_path}")
    if not rebuild_only or runtime.REBUILD_HEAL:
        _load_quota_state()  # v1.7.9b: limity wyczerpane przy poprzedniej książce w kolejce
        _load_model_cooldown_state()  # v1.7.9d: cooldown martwych/wolnych modeli chmurowych między książkami
    print(f"Plik wejściowy:    {input_pdf}")
    print(f"Katalog roboczy:   {output_dir}")
    print(t_log("log_mode_info", mode=ai_mode.upper(), model=model_id, url=api_url))
    if ai_mode == "cloud":
        chain_desc = " → ".join(f"{s['name']}:{s['model_id']}" for s in cloud_slots)
        print(t_log("log_cloud_chain", count=len(cloud_slots), chain=chain_desc))
    elif ai_mode == "hybrid":
        exp2_desc = f"{expert2_model_id} ({expert2_role})" if (use_expert2 and expert2_model_id) else "OFF"
        gt_desc = f"ON ({hybrid_gt_role})" if use_hybrid_gt else "OFF"
        print(t_log("log_hybrid_chain", local_model=model_id, exp1_model=(expert_model_id or "OFF"), exp2_info=exp2_desc, gt_info=gt_desc))
    if runtime.LOCAL_GT_DRAFT:
        print("🌐 Tylko lokalny + szkic Google Translate: Google robi szkic, model lokalny — korektę. Przy blokadzie Google "
              "szkic czeka, aż korekta skończy kolejkę; dopiero potem model lokalny tłumaczy sam.")
    if _GCT_KEY and _GCT_STATE["disabled"] == "profile":
        print("☁️ Rezerwa Google Cloud Translation: WYŁĄCZONA w tym profilu — używam tylko darmowego Google Translate.")
    elif _GCT_KEY:
        _u0 = gct_load_usage()
        print(
            f"☁️ Rezerwa Google Cloud Translation: klucz ✓ | próg programu {_GCT_LIMIT:,} zn./mies. | zużyto {int(_u0.get('chars', 0)):,}".replace(",", " ")
        )
    print("📋 Przydział ról:")
    print("   • #1/#2 Analiza (TOC/Glos.): " + (" → ".join(f"{e['name']}:{e['model_id']}" for e in expert_chain) or "BRAK"))
    print("   • #3 Tłumaczenie (Draft):    " + (" → ".join(f"{e['name']}:{e['model_id']}" for e in translation_chain) or "BRAK"))
    if env_proofread_chain is not None:
        pr_desc = " → ".join(f"{e['name']}:{e['model_id']}" for e in env_proofread_chain if not _is_google_translate_engine(e))
        print("   • #4 🎓 Korekta AI:          " + (pr_desc if pr_desc else "WYŁĄCZONA"))
        if runtime.SCIENTIFIC_MODE:
            print("🧪 Tryb naukowy:   AKTYWNY (Docling formuły + ochrona LaTeX/chemii + natywne równania SVG/MathML)")
        if runtime.PROOFREAD_ONLY:
            print("🎓 Tryb KOREKTY:   AKTYWNY (redakcja istniejącego pliku bez ponownego tłumaczenia | prefiks CO_)")      

    if is_epub:
        print(f"Paczki EPUB:       {total_chunks} (grafik: {epub_data['img_count']}, okładka: {'TAK' if epub_data['has_cover'] else 'NIE'})")
    else:
        print(f"Liczba stron:      {total_pages} (łącznie {total_chunks} paczek po {chunk_size} str.)")
    emit_progress(2, t_log("log_stage_chunks", done=len(progress.get("completed", {})), total=total_chunks))

    ctx["ai_mode"] = ai_mode
    ctx["api_key"] = api_key
    ctx["api_url"] = api_url
    ctx["auto_glossary"] = auto_glossary
    ctx["auto_scan_glossary"] = auto_scan_glossary
    ctx["backup_target_override"] = backup_target_override
    ctx["base_name"] = base_name
    ctx["chunk_size"] = chunk_size
    ctx["cloud_slots"] = cloud_slots
    ctx["cover_png"] = cover_png
    ctx["doctranslate_exe"] = doctranslate_exe
    ctx["doctranslate_prompt_flag"] = doctranslate_prompt_flag
    ctx["doctranslate_temp_flag"] = doctranslate_temp_flag
    ctx["doctranslate_thinking_args"] = doctranslate_thinking_args
    ctx["e_key"] = e_key
    ctx["e_model"] = e_model
    ctx["e_url"] = e_url
    ctx["env_proofread_chain"] = env_proofread_chain
    ctx["epub_data"] = epub_data
    ctx["expert_chain"] = expert_chain
    ctx["gloss_ws"] = gloss_ws
    ctx["glossary_file"] = glossary_file
    ctx["images_dir"] = images_dir
    ctx["input_pdf"] = input_pdf
    ctx["is_epub"] = is_epub
    ctx["lang_upper"] = lang_upper
    ctx["local_engine"] = local_engine
    ctx["log_file_path"] = log_file_path
    ctx["mode_prefix"] = mode_prefix
    ctx["model_id"] = model_id
    ctx["out_base_name"] = out_base_name
    ctx["output_dir"] = output_dir
    ctx["progress"] = progress
    ctx["progress_file"] = progress_file
    ctx["reader"] = reader
    ctx["rebuild_only"] = rebuild_only
    ctx["safe_base"] = safe_base
    ctx["script_dir"] = script_dir
    ctx["start_page"] = start_page
    ctx["target_lang"] = target_lang
    ctx["target_lang_name"] = target_lang_name
    ctx["tee_err"] = tee_err
    ctx["tee_out"] = tee_out
    ctx["toc_heading"] = toc_heading
    ctx["total_chunks"] = total_chunks
    ctx["total_pages"] = total_pages
    ctx["translate_title_enabled"] = translate_title_enabled
    ctx["translation_chain"] = translation_chain
    ctx["use_glossary"] = use_glossary
    ctx["version_db_path"] = version_db_path
