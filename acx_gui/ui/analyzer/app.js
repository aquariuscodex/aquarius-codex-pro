
  let STATE = {
    guiLang: "pl",
    i18n: {},
    guiLanguages: {},
    mode: "all",
    defaultBackupDir: "",
    availableBooks: [],
    lastResult: null,
    lastCompare: null,
    selectedBookIdx: -1,
    running: false,
    view: "table",
  };

  function tr(key, vars) {
    let s = (STATE.i18n && STATE.i18n[key] !== undefined) ? String(STATE.i18n[key]) : key;
    if (vars) {
      for (const [k, v] of Object.entries(vars)) {
        s = s.replaceAll(`{${k}}`, String(v));
      }
    }
    return s;
  }

  // ---- v1.7.9: 🐞 raport błędu / 🔄 aktualizacje ----
  async function openBugModal() {
    setTxt("bug-title", tr("bug_title")); setTxt("bug-intro", tr("bug_intro"));
    document.getElementById("bug-desc").placeholder = tr("bug_desc_ph");
    document.getElementById("bug-email").placeholder = tr("bug_email_ph");
    setTxt("bug-include-log-lbl", tr("bug_include_log")); setTxt("bug-privacy", tr("bug_privacy"));
    setTxt("bug-send", tr("bug_send")); setTxt("bug-close", tr("bug_close")); setTxt("bug-open-dir", tr("bug_open_dir"));
    setTxt("bug-msg", "");
    document.getElementById("bug-open-dir").style.display = "none";
    document.getElementById("bug-send").disabled = false;
    const sel = document.getElementById("bug-log");
    sel.innerHTML = "";
    let logs = [];
    try { logs = await pywebview.api.list_report_logs(); } catch (e) {}
    for (const lg of (logs || [])) {
      const o = document.createElement("option"); o.value = lg.name; o.textContent = `${lg.date} · ${lg.name}`; sel.appendChild(o);
    }
    if (!logs || !logs.length) { const o = document.createElement("option"); o.value = ""; o.textContent = tr("bug_no_logs"); sel.appendChild(o); }
    document.getElementById("bug-modal").classList.add("open");
    bugPreviewLog();
  }
  function closeBugModal() { document.getElementById("bug-modal").classList.remove("open"); }
  // v1.8.0: 🐞 obok „Kopiuj raport” — zgłoszenie z nazwą i oceną zaznaczonej książki
  async function openBugModalFromReport() {
    await openBugModal();
    const desc = document.getElementById("bug-desc");
    const book = (STATE.lastResult && STATE.selectedBookIdx >= 0) ? (STATE.lastResult.books || [])[STATE.selectedBookIdx] : null;
    if (desc && !desc.value.trim() && book) {
      const score = book.score !== undefined ? ` · ${book.score}/100 (${book.grade || ""})` : "";
      desc.value = tr("bug_prefill_book", { NAME: book.folder_name || "", SCORE: score, CRIT: book.critical_count || 0, WARN: book.warning_count || 0 }) + "\n\n";
      desc.focus(); desc.setSelectionRange(desc.value.length, desc.value.length);
    }
  }
  async function bugPreviewLog() {
    const on = document.getElementById("bug-include-log").checked;
    const name = document.getElementById("bug-log").value;
    const pv = document.getElementById("bug-log-preview");
    document.getElementById("bug-log").disabled = !on;
    pv.style.display = on ? "" : "none";
    if (!on || !name) { pv.value = ""; return; }
    try { pv.value = await pywebview.api.preview_report_log(name); } catch (e) { pv.value = ""; }
    pv.scrollTop = pv.scrollHeight;
  }
  async function sendBugReport() {
    const msg = document.getElementById("bug-msg");
    const btn = document.getElementById("bug-send");
    const desc = (document.getElementById("bug-desc").value || "").trim();
    if (desc.length < 5) { msg.style.color = "#fbbf24"; msg.textContent = tr("bug_err_description"); return; }
    btn.disabled = true; msg.style.color = "#cde4f7"; msg.textContent = tr("bug_sending");
    let res = null;
    try {
      res = await pywebview.api.send_bug_report(desc, document.getElementById("bug-email").value || "",
        document.getElementById("bug-log").value || "", document.getElementById("bug-include-log").checked);
    } catch (e) { res = { code: "server" }; }
    const code = (res && res.code) || "server";
    if (code === "ok") { msg.style.color = "#86efac"; msg.textContent = tr("bug_ok", { ID: res.id || "" }); return; }
    btn.disabled = false; msg.style.color = "#fbbf24";
    let txt = code === "rate" ? tr("bug_err_rate") : (code === "mail" ? tr("bug_err_mail") : tr("bug_err_network"));
    if (res && res.saved_path) { txt += "\n" + tr("bug_saved", { PATH: res.saved_path }); document.getElementById("bug-open-dir").style.display = ""; }
    msg.textContent = txt;
  }
  async function checkUpdates(manual) {
    let r = null;
    try { r = await pywebview.api.check_updates(!!manual); } catch (e) {}
    const b = document.getElementById("upd-badge");
    if (r && r.update && b) { b.textContent = tr("upd_badge", { VER: r.latest }); b.style.display = ""; }
    if (!manual || !r || r.skipped) return;
    let body;
    if (r.code === "network") body = tr("upd_err_network");
    else if (r.code === "format") body = tr("upd_err_format");
    else if (r.update) body = tr("upd_available", { VER: r.latest, DATE: r.date || "", CUR: r.current }) + (r.notes ? "\n\n" + r.notes : "") + "\n\n" + tr("upd_howto");
    else body = tr("upd_latest", { CUR: r.current });
    setTxt("modal-title", tr("upd_title"));
    const mb = document.getElementById("modal-body");
    mb.innerHTML = escapeHtml(body).replace(/\n/g, "<br>");
    const UPD_URL = r.url || "";
    document.getElementById("modal-foot").innerHTML =
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_close"))}</button>` +
      (r.update ? `<button type="button" class="btn-sm ok" id="upd-dl-btn">${escapeHtml(tr("upd_download"))}</button>` : "");
    const dl = document.getElementById("upd-dl-btn");
    if (dl) dl.onclick = () => pywebview.api.open_download_page(UPD_URL);
    document.getElementById("modal-box").classList.add("open");
  }

  function setTxt(id, val) {
    const el = document.getElementById(id);
    if (el && val !== undefined) el.textContent = val;
  }

  function setTip(id, titleKey, bodyKey) {
    const el = document.getElementById(id);
    if (!el) return;
    el.setAttribute("data-tip-title", tr(titleKey));
    el.setAttribute("data-tip-body", tr(bodyKey));
  }

  function renderLangDropdown() {
    const dd = document.getElementById("lang-dropdown");
    if (!dd) return;
    dd.innerHTML = "";
    for (const [code, label] of Object.entries(STATE.guiLanguages || {})) {
      const item = document.createElement("div");
      const active = code === STATE.guiLang;
      item.className = active ? "lang-active" : "";
      item.textContent = (active ? "✓ " : "   ") + label;
      item.onclick = async () => {
        const res = await pywebview.api.set_gui_language(code);
        applyI18n(res);
      };
      dd.appendChild(item);
    }
  }

  function applyI18n(payload) {
    if (payload && payload.gui_lang) STATE.guiLang = payload.gui_lang;
    if (payload && payload.i18n) STATE.i18n = payload.i18n;
    document.documentElement.lang = STATE.guiLang || "pl";

    setTxt("m-file", tr("m_file"));
    setTxt("m-browse", tr("m_browse"));
    setTxt("m-save-report", tr("m_save_report"));
    setTxt("m-whole-backup-report", tr("m_whole_backup_report"));
    setTxt("m-open-txt-report", tr("m_open_txt_report"));
    setTxt("m-open-backup", tr("m_open_backup"));
    setTxt("m-open-out", tr("m_open_out"));
    setTxt("m-exit", tr("m_exit"));
    setTxt("m-info", tr("m_info"));
    setTxt("m-manual", tr("m_manual"));
    setTxt("m-lang", tr("m_lang"));
    setTxt("m-support", tr("m_support"));
    setTxt("m-kofi", tr("m_kofi"));
    setTxt("m-bug-report", tr("menu_bug_report"));
    setTxt("m-check-updates", tr("menu_check_updates"));
    setTxt("m-tiktok", tr("m_tiktok"));
    setTxt("topbar-ver", tr("topbar_ver"));

    setTxt("hdr-title", tr("hdr_title"));
    setTxt("hdr-sub", tr("hdr_sub"));

    setTxt("mode-all", tr("mode_all"));
    setTip("mode-all", "mode_all_tip_t", "mode_all_tip_b");
    setTxt("mode-single", tr("mode_single"));
    setTip("mode-single", "mode_single_tip_t", "mode_single_tip_b");
    setTip("btn-refresh-books", "refresh_tip_t", "refresh_tip_b");

    const pathInp = document.getElementById("target-path");
    if (pathInp) pathInp.placeholder = tr("path_placeholder");
    setTxt("btn-browse", tr("btn_browse"));
    setTip("btn-browse", "btn_browse_tip_t", "btn_browse_tip_b");
    setTip("btn-open-target", "btn_open_dir_tip_t", "btn_open_dir_tip_b");
    setTip("btn-copy-target", "copy_target_tip_t", "copy_target_tip_b");
    setTxt("btn-copy-target", tr("btn_copy_target"));

    setTxt("txt-only-issues", tr("pill_only_issues"));
    setTip("pill-only-issues", "pill_only_issues_tip_t", "pill_only_issues_tip_b");
    setTxt("txt-restore-out", tr("pill_restore_out"));
    setTip("pill-restore-out", "pill_restore_out_tip_t", "pill_restore_out_tip_b");

    setTxt("hex-books-t", tr("hex_books_t"));
    setTip("hex-books", "hex_books_tip_t", "hex_books_tip_b");
    setTxt("hex-score-t", tr("hex_score_t"));
    setTip("hex-score", "hex_score_tip_t", "hex_score_tip_b");
    setTxt("hex-chunks-t", tr("hex_chunks_t"));
    setTip("hex-chunks", "hex_chunks_tip_t", "hex_chunks_tip_b");
    setTxt("hex-crit-t", tr("hex_crit_t"));
    setTip("hex-crit", "hex_crit_tip_t", "hex_crit_tip_b");
    setTxt("hex-warn-t", tr("hex_warn_t"));
    setTip("hex-warn", "hex_warn_tip_t", "hex_warn_tip_b");

    setTxt("txt-scan", STATE.running ? tr("btn_scanning") : tr("btn_scan"));
    setTxt("txt-stop", tr("btn_stop"));
    setTxt("txt-reset-all", tr("btn_reset_all"));
    setTxt("txt-reset-trunc", tr("btn_reset_trunc"));
    setTxt("txt-reset-both", tr("btn_reset_both"));
    setTxt("txt-reset-warn", (STATE.lastResult && STATE.lastResult.total_warnings > 0)
      ? `${tr("btn_reset_warn")} (${STATE.lastResult.total_warnings})`
      : tr("btn_reset_warn"));
    setTxt("txt-load-saved", tr("btn_load_saved"));
    setTip("btn-load-saved", "load_saved_tip_t", "load_saved_tip_b");
    setTip("btn-cmp-snap-a", "cmp_snap_tip_t", "cmp_snap_tip_b");
    setTip("btn-cmp-snap-b", "cmp_snap_tip_t", "cmp_snap_tip_b");
    setTxt("mode-multi", tr("mode_multi"));
    setTip("mode-multi", "mode_multi_tip_t", "mode_multi_tip_b");
    setTxt("txt-sort-lbl", tr("sort_lbl"));
    [["opt-sort-name-asc","sort_name_asc"],["opt-sort-name-desc","sort_name_desc"],["opt-sort-created-desc","sort_created_desc"],
     ["opt-sort-created-asc","sort_created_asc"],["opt-sort-modified-desc","sort_modified_desc"],["opt-sort-modified-asc","sort_modified_asc"]]
      .forEach(([id, k]) => setTxt(id, tr(k)));
    setTxt("btn-sel-all", tr("sel_all"));
    setTxt("btn-sel-none", tr("sel_none"));
    if (STATE.availableBooks) renderMultiList();
    setTxt("txt-save-report", tr("btn_save_report"));
    setTxt("txt-open-reports", tr("btn_open_reports"));

    setTxt("books-panel-title", tr("books_panel_title"));
    setTxt("tab-table", tr("tab_table"));
    setTxt("tab-final", tr("tab_final"));
    setTxt("tab-compare", tr("tab_compare"));
    setTxt("tab-report", tr("tab_report"));
    setTxt("click-row-hint", tr("click_row_hint"));
    setTxt("lbl-cmp-a", tr("cmp_pick_a"));
    setTxt("lbl-cmp-b", tr("cmp_pick_b"));
    setTxt("btn-cmp-run", tr("cmp_btn_run"));
    setTxt("btn-cmp-save", tr("cmp_btn_save"));
    setTxt("txt-whole-backup-top", tr("btn_whole_backup_report").toUpperCase());
    setTxt("report-toolbar-title", tr("tab_report"));
    setTxt("btn-whole-backup-report", tr("btn_whole_backup_report"));
    setTxt("btn-open-txt-report", tr("btn_open_txt_report"));
    setTxt("btn-copy-report", tr("btn_copy_report"));
    setTxt("btn-book-folder", tr("btn_book_folder"));
    setTxt("btn-book-report", tr("btn_book_report"));
    setTip("btn-book-report", "btn_book_report_tip_t", "btn_book_report_tip_b");
    setTxt("btn-restore-book", tr("btn_book_restore"));
    setTxt("btn-copy-book", tr("btn_book_copy"));
    setTxt("btn-image-report", tr("btn_book_images"));
    setTxt("m-sync", tr("m_sync"));
    // v1.7.9x: podpowiedzi w chmurce dla każdego przycisku
    [["btn-scan","tip_scan"],["btn-stop","tip_stop"],["btn-save-report","tip_save_report"],["btn-open-reports","tip_open_reports"],
     ["btn-reset-all","tip_reset_all"],["btn-reset-trunc","tip_reset_trunc"],["btn-reset-both","tip_reset_both"],
     ["btn-reset-warn","tip_reset_warn"],["btn-reset-book-warn","tip_reset_book_warn"],
     ["btn-refresh-sort","tip_refresh_sort"],["btn-sel-all","tip_sel_all"],["btn-sel-none","tip_sel_none"],
     ["tab-table","tip_tab_table"],["tab-final","tip_tab_final"],["tab-compare","tip_tab_compare"],["tab-report","tip_tab_report"],
     ["btn-whole-backup-top","tip_whole_backup_report"],["btn-whole-backup-report","tip_whole_backup_report"],["btn-open-txt-report","tip_open_txt_report"],["btn-copy-report","tip_copy_report"],["btn-report-bug","tip_report_bug"],["btn-book-folder","tip_book_folder"],["btn-reset-book","tip_reset_book"],
     ["btn-restore-book","tip_restore_book"],["btn-copy-book","tip_copy_book"],["btn-image-report","tip_image_report"],["btn-cmp-dir-a","tip_cmp_dir"],["btn-cmp-dir-b","tip_cmp_dir"],
     ["btn-cmp-run","tip_cmp_run"],["btn-cmp-save","tip_cmp_save"]]
      .forEach(([id, k]) => setTip(id, k + "_t", k + "_b"));

    renderLangDropdown();
    populateBookDropdown(STATE.availableBooks);

    if (STATE.lastResult) {
      renderSummaryHex(STATE.lastResult);
      renderBooksList(STATE.lastResult.books || []);
      renderSelectedBookDetail();
      renderFinalBookAudit();
      if (!STATE.running) {
        setProgress(100, tr("prog_done", { books: STATE.lastResult.books_count, chunks: STATE.lastResult.total_chunks }));
      }
      setTxt("status-foot", tr("footer_summary", {
        at: STATE.lastResult.scanned_at,
        books: STATE.lastResult.books_count,
        crit: STATE.lastResult.total_critical,
        warn: STATE.lastResult.total_warnings,
      }));
    } else {
      setTxt("stat-books-sub", tr("hex_books_sub_init"));
      setTxt("stat-score-sub", tr("hex_score_sub_init"));
      setTxt("stat-chunks-sub", tr("hex_chunks_sub_init"));
      setTxt("stat-crit-sub", tr("hex_crit_sub_init"));
      setTxt("stat-warn-sub", tr("hex_warn_sub_init"));
      if (!STATE.running) setTxt("progress-label", tr("prog_ready"));
      document.getElementById("books-list").innerHTML =
        `<div class="empty-state"><strong>${escapeHtml(tr("empty_books_title"))}</strong><span>${tr("empty_books_desc")}</span></div>`;
      document.getElementById("table-wrap").innerHTML =
        `<div class="empty-state"><strong>${escapeHtml(tr("empty_table_title"))}</strong><span>${escapeHtml(tr("empty_table_desc"))}</span></div>`;
      setTxt("report-pre", tr("report_placeholder"));
      setTxt("status-foot", tr("footer_tip"));
    }
  }

  function setProgress(pct, text) {
    const p = Math.max(0, Math.min(100, Number(pct) || 0));
    document.getElementById("progress-fill").style.width = p + "%";
    // v1.7.9x: etapy analizy przychodzą jako „§klucz|bieżąca|wszystkie” — tłumaczymy je na język interfejsu
    const txt = String(text || "").replace(/§(\w+)(?:\|(\d+)\|(\d+))?/g, (_, k, c, t) => tr(k, { cur: c || "", tot: t || "" }).replace(/\s+\/\s*$/, ""));
    document.getElementById("progress-label").textContent = txt ? `${p}% — ${txt}` : `${p}%`;
  }

  function setRunning(on) {
    STATE.running = !!on;
    document.getElementById("btn-scan").disabled = STATE.running;
    document.getElementById("txt-scan").textContent = STATE.running ? tr("btn_scanning") : tr("btn_scan");
    const stopBtn = document.getElementById("btn-stop");
    if (stopBtn) stopBtn.disabled = !STATE.running;
    updateActionButtons();
  }

  function updateActionButtons() {
    const res = STATE.lastResult;
    const hasRes = !!(res && Array.isArray(res.books) && res.books.length > 0);
    const hasCrit = !!(res && res.total_critical > 0);
    document.getElementById("btn-save-report").disabled = STATE.running || !hasRes;
    document.getElementById("btn-copy-report").disabled = STATE.running || !hasRes;
    const btnResetAll = document.getElementById("btn-reset-all");
    btnResetAll.disabled = STATE.running || !hasCrit;
    btnResetAll.classList.toggle("danger", hasCrit);
    const hasTrunc = !!(res && res.total_truncated > 0);
    const btnResetTrunc = document.getElementById("btn-reset-trunc");
    if (btnResetTrunc) btnResetTrunc.disabled = STATE.running || !hasTrunc;
    const btnResetBoth = document.getElementById("btn-reset-both");
    if (btnResetBoth) {
      btnResetBoth.disabled = STATE.running || !(hasCrit || hasTrunc);
      btnResetBoth.classList.toggle("danger", hasCrit || hasTrunc);
    }
    const hasWarn = !!(res && res.total_warnings > 0);
    const btnResetWarn = document.getElementById("btn-reset-warn");
    if (btnResetWarn) {
      btnResetWarn.disabled = STATE.running || !hasWarn;
      const tw = document.getElementById("txt-reset-warn");
      if (tw) tw.textContent = hasWarn ? `${tr("btn_reset_warn")} (${res.total_warnings})` : tr("btn_reset_warn");
    }
  }

  function setScanMode(mode) {
    STATE.mode = ["single", "multi"].includes(mode) ? mode : "all";
    document.getElementById("mode-all").classList.toggle("active", STATE.mode === "all");
    document.getElementById("mode-single").classList.toggle("active", STATE.mode === "single");
    document.getElementById("mode-multi").classList.toggle("active", STATE.mode === "multi");
    document.getElementById("row-single-select").style.display = STATE.mode === "single" ? "flex" : "none";
    document.getElementById("row-multi-select").style.display = STATE.mode === "multi" ? "flex" : "none";
    document.getElementById("row-sort").style.display = STATE.mode === "all" ? "none" : "flex";

    if (STATE.mode === "all" || STATE.mode === "multi") {
      document.getElementById("target-path").value = STATE.defaultBackupDir;
      if (STATE.mode === "multi") renderMultiList();
    } else {
      const sel = document.getElementById("quick-book-select");
      if (sel && sel.value) {
        document.getElementById("target-path").value = sel.value;
      }
    }
  }

  // ---- v1.7.9: sortowanie listy książek + zaznaczanie wybranych ----
  function getBookSort() {
    let v = STATE.bookSort;
    if (!v) { try { v = localStorage.getItem("acx_an_book_sort") || ""; } catch (e) { v = ""; } }
    return ["name_asc","name_desc","created_desc","created_asc","modified_desc","modified_asc"].includes(v) ? v : "created_desc";
  }
  function sortBooks(list) {
    const mode = getBookSort();
    const [key, dir] = mode.split("_");
    const arr = (list || []).slice();
    arr.sort((a, b) => {
      let r;
      if (key === "name") r = String(a.name).localeCompare(String(b.name), undefined, { numeric: true, sensitivity: "base" });
      else r = (Number(a[key]) || 0) - (Number(b[key]) || 0);
      return dir === "desc" ? -r : r;
    });
    return arr;
  }
  function onBookSortChanged() {
    STATE.bookSort = document.getElementById("book-sort").value;
    try { localStorage.setItem("acx_an_book_sort", STATE.bookSort); } catch (e) {}
    // v1.7.9zj: zapamiętaj sortowanie na stałe (analyzer_settings.json) — localStorage w oknie bywa czyszczony
    try { pywebview.api.save_book_sort(STATE.bookSort); } catch (e) {}
    populateBookDropdown(STATE.availableBooks || []);
  }
  function fmtTs(ts) {
    if (!ts) return "—";
    const d = new Date(ts * 1000);
    const p = n => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  }
  function renderMultiList() {
    const box = document.getElementById("multi-list");
    if (!box) return;
    if (!STATE.multiSel) STATE.multiSel = new Set();
    const books = STATE.availableBooks || [];
    const key = getBookSort().startsWith("created") ? "created" : "modified";
    const dateLbl = key === "created" ? tr("sel_created") : tr("sel_modified");
    box.innerHTML = "";
    if (!books.length) {
      box.textContent = tr("no_subfolders_opt");
    }
    books.forEach(b => {
      const lab = document.createElement("label");
      lab.className = "multi-item";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = STATE.multiSel.has(b.path);
      cb.onchange = () => { if (cb.checked) STATE.multiSel.add(b.path); else STATE.multiSel.delete(b.path); updateMultiCount(); };
      const nm = document.createElement("span"); nm.className = "mi-name"; nm.textContent = `📖 ${b.name}`; nm.title = b.path;
      const dt = document.createElement("span"); dt.className = "mi-date"; dt.textContent = `${dateLbl} ${fmtTs(b[key])}`;
      lab.appendChild(cb); lab.appendChild(nm); lab.appendChild(dt);
      box.appendChild(lab);
    });
    updateMultiCount();
  }
  function updateMultiCount() {
    const books = STATE.availableBooks || [];
    const n = books.filter(b => STATE.multiSel && STATE.multiSel.has(b.path)).length;
    setTxt("multi-count", tr("sel_count", { n, tot: books.length }));
  }
  function multiSelectAll(on) {
    STATE.multiSel = new Set(on ? (STATE.availableBooks || []).map(b => b.path) : []);
    renderMultiList();
  }

  function populateBookDropdown(books) {
    const prevVal = document.getElementById("quick-book-select")?.value || "";
    STATE.availableBooks = sortBooks(books || []);
    const sortSel = document.getElementById("book-sort");
    if (sortSel) sortSel.value = getBookSort();
    if (STATE.multiSel) {
      const valid = new Set(STATE.availableBooks.map(b => b.path));
      STATE.multiSel = new Set([...STATE.multiSel].filter(p => valid.has(p)));
    }
    renderMultiList();
    const sel = document.getElementById("quick-book-select");
    if (!sel) return;
    sel.innerHTML = "";
    if (!STATE.availableBooks.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = tr("no_subfolders_opt");
      sel.appendChild(opt);
      return;
    }
    STATE.availableBooks.forEach(item => {
      const opt = document.createElement("option");
      opt.value = item.path;
      opt.textContent = `📖 ${item.name}`;
      sel.appendChild(opt);
    });
    if (prevVal && STATE.availableBooks.some(b => b.path === prevVal)) {
      sel.value = prevVal;
    }
    ["cmp-sel-a", "cmp-sel-b"].forEach((cid, idxC) => {
      const csel = document.getElementById(cid);
      if (!csel) return;
      const prevC = csel.value;
      csel.innerHTML = "";
      STATE.availableBooks.forEach(item => {
        const opt = document.createElement("option");
        opt.value = item.path;
        opt.textContent = `📖 ${item.name}`;
        csel.appendChild(opt);
      });
      if (prevC && STATE.availableBooks.some(b => b.path === prevC)) {
        csel.value = prevC;
      } else if (STATE.availableBooks.length > idxC) {
        csel.value = STATE.availableBooks[idxC].path;
      }
    });
  }

  function onQuickBookPicked() {
    const val = document.getElementById("quick-book-select").value;
    if (val) document.getElementById("target-path").value = val;
  }

  async function refreshBookList() {
    // v1.7.9zj: odświeżenie bez restartu — nowe foldery (np. RE2_…) od razu na liście i automatycznie wybrane
    const before = new Set((STATE.availableBooks || []).map(b => b.path));
    const books = await pywebview.api.list_backup_books();
    populateBookDropdown(books || []);
    const fresh = (STATE.availableBooks || []).filter(b => !before.has(b.path));
    const sel = document.getElementById("quick-book-select");
    if (fresh.length && sel) {
      const newest = fresh.slice().sort((a, b) => (Number(b.created) || 0) - (Number(a.created) || 0))[0];
      sel.value = newest.path;
    }
    if (STATE.mode === "single" && sel && sel.value) {
      document.getElementById("target-path").value = sel.value;
    }
    const btns = ["btn-refresh-books", "btn-refresh-sort"].map(id => document.getElementById(id)).filter(Boolean);
    btns.forEach(b => { b.textContent = fresh.length ? `✅ +${fresh.length}` : "✅"; });
    setTimeout(() => btns.forEach(b => { b.textContent = "🔄"; }), 1800);
  }

  async function browseFolder() {
    const res = await pywebview.api.browse_target_folder(STATE.mode);
    if (res && res.path) {
      document.getElementById("target-path").value = res.path;
      if (res.is_single_book && STATE.mode === "all") {
        setScanMode("single");
        document.getElementById("target-path").value = res.path;
      }
    }
  }

  function openCurrentTarget() {
    const p = (document.getElementById("target-path").value || "").trim();
    if (p) pywebview.api.open_path(p);
  }

  function onFilterPillsChanged() {
    document.getElementById("pill-only-issues").classList.toggle("active", document.getElementById("chk-only-issues").checked);
    document.getElementById("pill-restore-out").classList.toggle("active", document.getElementById("chk-restore-out").checked);
    renderSelectedBookDetail();
  }

  function switchView(v) {
    STATE.view = ["table", "final", "compare", "report"].includes(v) ? v : "table";
    ["table", "final", "compare", "report"].forEach(k => {
      const tb = document.getElementById("tab-" + k);
      const vw = document.getElementById("view-" + k);
      if (tb) tb.classList.toggle("active", STATE.view === k);
      if (vw) vw.style.display = STATE.view === k ? "flex" : "none";
    });
    if (STATE.view === "final") renderFinalBookAudit();
  }

  function startScan() {
    const targetPath = (document.getElementById("target-path").value || "").trim();
    if (!targetPath) {
      showInfo(tr("err_no_path_t"), tr("err_no_path_b"));
      return;
    }
    let selected = null;
    if (STATE.mode === "multi") {
      // kolejność analizy = kolejność na posortowanej liście
      selected = (STATE.availableBooks || []).map(b => b.path).filter(p => STATE.multiSel && STATE.multiSel.has(p));
      if (!selected.length) {
        showInfo(tr("err_no_sel_t"), tr("err_no_sel_b"));
        return;
      }
    }
    setRunning(true);
    setProgress(2, tr("prog_scanning"));
    pywebview.api.start_analysis(STATE.mode === "multi" ? STATE.defaultBackupDir : targetPath, selected);
  }

  async function stopScan() {
    const stopBtn = document.getElementById("btn-stop");
    if (stopBtn) stopBtn.disabled = true;
    const lbl = document.getElementById("progress-label");
    if (lbl) lbl.textContent = tr("prog_stopping");
    try { await pywebview.api.stop_analysis(); } catch (e) {}
  }

  function onAnalysisFinished(result) {
    setRunning(false);
    if (result && result.cancelled) {
      setProgress(0, tr("prog_cancelled"));
      return;
    }
    if (!result || result.error) {
      setProgress(0, tr("prog_error"));
      showInfo(tr("err_scan_t"), (result && result.error) || tr("err_scan_b"));
      return;
    }
    STATE.openedReportText = null;
    STATE.lastResult = result;
    setProgress(100, tr("prog_done", { books: result.books_count, chunks: result.total_chunks }));
    renderSummaryHex(result);
    renderBooksList(result.books || []);
    document.getElementById("report-pre").textContent = result.report_text || "";

    if (result.books && result.books.length) {
      const badIdx = result.books.findIndex(b => b.critical_count > 0 || b.warning_count > 0);
      selectBook(badIdx >= 0 ? badIdx : 0);
    } else {
      STATE.selectedBookIdx = -1;
      renderSelectedBookDetail();
    }
    updateActionButtons();
    setTxt("status-foot", tr("footer_summary", {
      at: result.scanned_at,
      books: result.books_count,
      crit: result.total_critical,
      warn: result.total_warnings,
    }));
  }

  function renderSummaryHex(res) {
    document.getElementById("stat-books").textContent = String(res.books_count);
    document.getElementById("stat-books-sub").textContent = tr("stat_books_clean", { ok: res.books_ok });
    document.getElementById("hex-books").className = "hex-card-wrap " + (res.books_count > 0 ? "st-ok" : "");

    const avgS = Number(res.avg_score || 0);
    document.getElementById("stat-score").textContent = res.total_chunks > 0 ? `${avgS}/100` : "—";
    document.getElementById("stat-score-sub").textContent = tr("stat_score_grade");
    document.getElementById("hex-score").className = "hex-card-wrap " + (avgS >= 88 ? "st-ok" : (avgS >= 65 ? "st-busy" : "st-err"));

    document.getElementById("stat-chunks").textContent = String(res.total_chunks);
    document.getElementById("stat-chunks-sub").textContent = tr("stat_chunks_pdf", { pdf: res.chunks_with_pdf });
    document.getElementById("hex-chunks").className = "hex-card-wrap " + (res.total_chunks > 0 ? "st-ok" : "");

    document.getElementById("stat-crit").textContent = String(res.total_critical);
    document.getElementById("stat-crit-sub").textContent = res.total_critical > 0
      ? tr("stat_crit_fix", { n: res.books_critical })
      : tr("stat_crit_zero");
    document.getElementById("hex-crit").className = "hex-card-wrap " + (res.total_critical > 0 ? "st-err" : "st-ok");

    document.getElementById("stat-warn").textContent = String(res.total_warnings);
    document.getElementById("stat-warn-sub").textContent = res.total_warnings > 0
      ? tr("stat_warn_some")
      : tr("stat_warn_zero");
    document.getElementById("hex-warn").className = "hex-card-wrap " + (res.total_warnings > 0 ? "st-busy" : "st-ok");
  }

  function renderBooksList(books) {
    const listEl = document.getElementById("books-list");
    document.getElementById("books-count-badge").textContent = String(books.length);
    listEl.innerHTML = "";
    if (!books.length) {
      listEl.innerHTML = `<div class="empty-state"><strong>${escapeHtml(tr("no_chunks_title"))}</strong><span>${escapeHtml(tr("no_chunks_desc"))}</span></div>`;
      return;
    }
    books.forEach((b, idx) => {
      const div = document.createElement("div");
      div.className = "book-item" + (idx === STATE.selectedBookIdx ? " active" : "");
      div.id = `book-item-${idx}`;
      div.onclick = () => selectBook(idx);

      const ledCls = b.status === "critical" ? "err" : (b.status === "warning" ? "busy" : "ok");
      let badges = "";
      if (b.total_chunks > 0 && b.score !== undefined) {
        const scCls = b.score >= 88 ? "b-ok" : (b.score >= 65 ? "b-warn" : "b-crit");
        badges += `<span class="badge-mini ${scCls}">⭐${b.score}</span> `;
      }
      if (b.critical_count > 0) badges += `<span class="badge-mini b-crit">❌ ${b.critical_count}</span> `;
      if (b.warning_count > 0) badges += `<span class="badge-mini b-warn">⚠️ ${b.warning_count}</span> `;
      if (b.critical_count === 0 && b.warning_count === 0 && b.total_chunks > 0) badges += `<span class="badge-mini b-ok">✓</span>`;

      div.innerHTML = `
        <div class="book-item-top">
          <span class="led ${ledCls}"></span>
          <span class="book-name" title="${escapeHtml(b.folder_name)}">${escapeHtml(b.folder_name)}</span>
        </div>
        <div class="book-meta">
          <span>${escapeHtml(tr("book_meta_fmt", { chunks: b.total_chunks, pdf: b.chunks_with_pdf }))}</span>
          <span>${badges}</span>
        </div>`;
      listEl.appendChild(div);
    });
  }

  function selectBook(idx) {
    STATE.selectedBookIdx = idx;
    document.querySelectorAll(".book-item").forEach((el, i) => el.classList.toggle("active", i === idx));
    renderSelectedBookDetail();
    renderFinalBookAudit();
  }

  function escapeHtml(s) {
    return String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function renderSelectedBookDetail() {
    const toolbar = document.getElementById("book-toolbar");
    const wrap = document.getElementById("table-wrap");
    if (!STATE.lastResult || STATE.selectedBookIdx < 0 || !STATE.lastResult.books[STATE.selectedBookIdx]) {
      toolbar.style.display = "none";
      if (STATE.lastResult) {
        wrap.innerHTML = `<div class="empty-state"><strong>${escapeHtml(tr("pick_book_title"))}</strong><span>${escapeHtml(tr("pick_book_desc"))}</span></div>`;
      }
      return;
    }

    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    toolbar.style.display = "flex";
    const scoreBadge = book.total_chunks > 0 && book.score !== undefined ? ` · ⭐ ${book.score}/100 (${book.grade || ""})` : "";
    document.getElementById("sel-book-title").textContent = tr("book_toolbar_fmt", {
      name: book.folder_name,
      chunks: book.total_chunks,
    }) + scoreBadge;
    const hintBar = document.getElementById("click-row-hint");
    if (hintBar) hintBar.style.display = book.rows && book.rows.length ? "block" : "none";
    const btnResetBook = document.getElementById("btn-reset-book");
    btnResetBook.disabled = STATE.running || book.critical_count === 0 || !book.has_progress;
    btnResetBook.textContent = book.critical_count > 0
      ? tr("btn_book_reset_cnt", { n: book.critical_count })
      : tr("btn_book_reset_none");
    const btnResetBookWarn = document.getElementById("btn-reset-book-warn");
    if (btnResetBookWarn) {
      const wCnt = (book.warning_chunks || []).length;
      btnResetBookWarn.disabled = STATE.running || wCnt === 0 || !book.has_progress;
      btnResetBookWarn.textContent = wCnt > 0
        ? tr("btn_book_reset_warn_cnt", { n: wCnt })
        : tr("btn_book_reset_warn_none");
    }

    const onlyIssues = document.getElementById("chk-only-issues").checked;
    const rows = onlyIssues ? book.rows.filter(r => r.status !== "ok") : book.rows;

    if (!book.rows.length) {
      wrap.innerHTML = `<div class="empty-state"><strong>${escapeHtml(tr("book_no_chunks_title"))}</strong><span>${escapeHtml(tr("book_no_chunks_desc"))}</span></div>`;
      return;
    }

    if (!rows.length) {
      wrap.innerHTML = `
        <div class="empty-state">
          <strong style="color:#4ade80;">${escapeHtml(tr("all_clean_title", { n: book.total_chunks }))}</strong>
          <span>${tr("all_clean_desc")}</span>
        </div>`;
      return;
    }

    const naTxt = escapeHtml(tr("na"));
    let html = `
      <table class="diag-table">
        <thead>
          <tr>
            <th style="width:78px;">${escapeHtml(tr("th_chunk"))}</th>
            <th style="width:92px;">${escapeHtml(tr("th_html"))}</th>
            <th style="width:92px;">${escapeHtml(tr("th_pdf"))}</th>
            <th style="width:86px;">${escapeHtml(tr("th_ratio"))}</th>
            <th>${escapeHtml(tr("th_status"))}</th>
          </tr>
        </thead>
        <tbody>`;

    rows.forEach(r => {
      const cls = r.status === "critical" ? "row-crit" : (r.status === "warning" ? "row-warn" : "row-ok");
      const ratioStr = r.ratio !== null && r.ratio !== undefined ? `${Number(r.ratio).toFixed(1)}%` : naTxt;
      const pdfStr = r.pdf_len ? String(r.pdf_len) : naTxt;
      const msgs = [];
      (r.crit_flags || []).forEach(m => msgs.push(`<span class="flag-crit">❌ ${escapeHtml(m)}</span>`));
      (r.warn_flags || []).forEach(m => msgs.push(`<span class="flag-warn">⚠️ ${escapeHtml(m)}</span>`));
      if (!msgs.length) msgs.push(`<span class="flag-ok">✓ OK</span>`);

      html += `
        <tr class="${cls}" onclick="openChunkInspector(${r.idx})">
          <td><b>#${r.idx}</b></td>
          <td>${r.html_len}</td>
          <td>${pdfStr}</td>
          <td>${ratioStr}</td>
          <td>${msgs.join(" &nbsp;·&nbsp; ")}</td>
        </tr>`;
    });
    html += "</tbody></table>";
    wrap.innerHTML = html;
  }

  function openSelectedBookDir() {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (book && book.path) pywebview.api.open_path(book.path);
  }

  // v1.7.8: kopia backupu książki (… — kopia 1, 2, 3) i synchronizacja backup/ z chmurą
  async function copySelectedBook() {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (!book) return;
    const res = await pywebview.api.copy_book_backup(book.path);
    if (res && res.started) {
      showInfo(tr("copy_running_t"), tr("copy_running_b", { name: book.folder_name }));
    } else {
      showInfo(tr("copy_err_t"), (res && res.error) || "?");
    }
  }

  function askCopyCurrentTarget() {
    const path = (document.getElementById("target-path").value || "").trim();
    if (!path) { showInfo(tr("copy_target_tip_t"), tr("copy_no_target")); return; }
    const name = path.replace(/[\\\/]+$/, "").split(/[\\\/]/).pop();
    showInfo(tr("copy_target_confirm_t"), tr("copy_target_confirm_b", { path: path, name: name }));
    document.getElementById("modal-foot").innerHTML =
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_cancel"))}</button>` +
      `<button type="button" class="btn-sm ok" onclick="doCopyCurrentTarget()">${escapeHtml(tr("copy_btn_yes"))}</button>`;
  }

  async function doCopyCurrentTarget() {
    const path = (document.getElementById("target-path").value || "").trim();
    closeModal();
    const res = await pywebview.api.copy_book_backup(path);
    if (res && res.started) {
      showInfo(tr("copy_running_t"), tr("copy_running_b", { name: res.dest }));
    } else {
      showInfo(tr("copy_err_t"), (res && res.error) || "?");
    }
  }

  function onCopyFinished(res) {
    if (res && res.partial) {
      showInfo(tr("copy_partial_t"), tr("copy_partial_b", { count: res.count, files: res.files, dest: res.dest }));
      try { refreshBookList(); } catch (e) {}
      return;
    }
    if (res && res.ok) {
      showInfo(tr("copy_ok_t"), tr("copy_ok_b", { dest: res.dest, files: res.files, size: res.size }));
      try { refreshBookList(); } catch (e) {}
    } else {
      showInfo(tr("copy_err_t"), (res && res.error) || "?");
    }
  }

  async function openSyncModal() {
    let cfg = {};
    try { cfg = await pywebview.api.get_sync_settings(); } catch (e) {}
    const card = document.querySelector("#modal-box .modal-card");
    if (card) card.classList.add("wide");
    document.getElementById("modal-title").textContent = tr("sync_title");
    const last = cfg.last_sync ? tr("sync_last", { when: cfg.last_sync }) : tr("sync_never");
    document.getElementById("modal-body").innerHTML = `
      <div style="margin-bottom:10px;">${escapeHtml(tr("sync_desc"))}</div>
      <div style="margin:6px 0 4px;font-weight:600;">${escapeHtml(tr("sync_dest_lbl"))}</div>
      <div class="path-row">
        <input type="text" class="path-input" id="sync-dest" value="${escapeHtml(cfg.dir || "")}" placeholder="${escapeHtml(cfg.suggest || "")}">
        <button type="button" class="hud-icon-btn" onclick="pickSyncFolder()">${escapeHtml(tr("sync_pick"))}</button>
      </div>
      <label style="display:flex;gap:8px;align-items:center;margin:10px 0;">
        <input type="checkbox" id="sync-reports" ${cfg.include_reports === false ? "" : "checked"}>
        <span>${escapeHtml(tr("sync_reports"))}</span>
      </label>
      <div id="sync-status" style="margin-top:8px;opacity:.9;">${escapeHtml(last)}</div>`;
    document.getElementById("modal-foot").innerHTML =
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_close"))}</button>` +
      `<button type="button" class="btn-sm sync-btn" onclick="startCloudSync('down')">${escapeHtml(tr("sync_btn_down"))}</button>` +
      `<button type="button" class="btn-sm sync-btn" onclick="startCloudSync('up')">${escapeHtml(tr("sync_btn_up"))}</button>` +
      `<button type="button" class="btn-sm ok sync-btn" onclick="startCloudSync('both')">${escapeHtml(tr("sync_btn_both"))}</button>`;
    document.getElementById("modal-box").classList.add("open");
  }

  async function pickSyncFolder() {
    const r = await pywebview.api.pick_sync_folder();
    if (r && r.path) document.getElementById("sync-dest").value = r.path;
  }

  async function startCloudSync(mode) {
    const inp = document.getElementById("sync-dest");
    const dest = (inp.value || inp.placeholder || "").trim();
    const st = document.getElementById("sync-status");
    if (!dest) { st.textContent = tr("sync_no_dest"); return; }
    inp.value = dest;
    const inclReports = document.getElementById("sync-reports").checked;
    const res = await pywebview.api.start_cloud_sync(dest, inclReports, mode || "both");
    if (res && res.started) {
      document.querySelectorAll(".sync-btn").forEach(b => b.disabled = true);
      st.textContent = tr("sync_running", { pct: 0, msg: "…" });
    } else {
      st.textContent = tr("sync_err", { msg: (res && res.error) || "?" });
    }
  }

  function onSyncProgress(pct, msg) {
    const st = document.getElementById("sync-status");
    if (st) st.textContent = tr("sync_running", { pct: pct, msg: msg });
  }

  function onSyncFinished(res) {
    const st = document.getElementById("sync-status");
    document.querySelectorAll(".sync-btn").forEach(b => b.disabled = false);
    let txt;
    if (res && res.ok) {
      txt = tr("sync_done", { up: res.up, down: res.down, size_up: res.size_up, size_down: res.size_down, errors: res.errors, secs: res.secs });
      if (res.conflicts && res.conflicts.length) txt += "\n\n" + tr("sync_conflicts") + "\n• " + res.conflicts.join("\n• ");
      if (res.skipped_conflicts && res.skipped_conflicts.length) txt += "\n\n" + tr("sync_skipped") + "\n• " + res.skipped_conflicts.join("\n• ");
      if (res.error_list && res.error_list.length) txt += "\n\n" + res.error_list.join("\n");
      if (res.down) { try { refreshBookList(); } catch (e) {} }
    } else {
      txt = tr("sync_err", { msg: (res && res.error) || "?" });
    }
    if (st) { st.style.whiteSpace = "pre-wrap"; st.textContent = txt; }
    else showInfo(tr("sync_title"), txt);
  }

  // v2.0: 🖼️ raport ilustracji (Faza 2b) — HTML w <książka>/_ACX_analizy/, otwierany w przeglądarce
  async function openImageReport() {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (!book || !book.path) return;
    let res = null;
    try { res = await pywebview.api.build_image_report(book.path); } catch (e) { res = { ok: false, error: String(e) }; }
    if (res && res.ok) {
      showInfo(tr("img_report_t"), tr("img_report_ok_b", { summary: res.summary_text || "", path: res.path || "" }));
    } else {
      showInfo(tr("img_report_err_t"), (res && res.error) || "?");
    }
  }

  async function restoreSelectedBook() {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (!book) return;
    const res = await pywebview.api.restore_book_to_out(book.path);
    if (res && res.ok) {
      showInfo(tr("restore_ok_t"), `${res.message}\n\n${tr("restore_ok_hint")}`);
    } else {
      showInfo(tr("restore_err_t"), (res && res.message) || tr("restore_err_b"));
    }
  }

  function applyResetToUI(items) {
    if (!STATE.lastResult || !Array.isArray(STATE.lastResult.books) || !Array.isArray(items)) return;
    for (const it of items) {
      const book = STATE.lastResult.books.find(b => b.path === it.path);
      if (!book) continue;
      const rm = new Set((it.chunks || []).map(Number));
      if (!rm.size) continue;
      book.rows = (book.rows || []).filter(r => !rm.has(Number(r.idx)));
      book.critical_chunks = (book.critical_chunks || []).filter(c => !rm.has(Number(c)));
      book.warning_chunks = (book.warning_chunks || []).filter(c => !rm.has(Number(c)));
      book.truncated_chunks = (book.truncated_chunks || []).filter(c => !rm.has(Number(c)));
      book.critical_count = book.critical_chunks.length;
      book.warning_count = book.warning_chunks.length;
      book.ok_count = book.rows.filter(r => r.status === "ok").length;
      book.total_chunks = book.rows.length;
      book.chunks_with_pdf = book.rows.filter(r => r.pdf_file).length;
      const finIssues = (book.final_audit && book.final_audit.issues) || [];
      const hasFinCrit = finIssues.some(x => x.severity === "critical");
      book.status = (book.critical_count > 0 || hasFinCrit) ? "critical" : ((book.warning_count > 0 || finIssues.length > 0) ? "warning" : "ok");
    }
    const books = STATE.lastResult.books;
    STATE.lastResult.total_chunks = books.reduce((s, b) => s + (b.total_chunks || 0), 0);
    STATE.lastResult.chunks_with_pdf = books.reduce((s, b) => s + (b.chunks_with_pdf || 0), 0);
    STATE.lastResult.total_critical = books.reduce((s, b) => s + (b.critical_count || 0), 0);
    STATE.lastResult.total_warnings = books.reduce((s, b) => s + (b.warning_count || 0), 0);
    STATE.lastResult.total_truncated = books.reduce((s, b) => s + ((b.truncated_chunks || []).length), 0);
    STATE.lastResult.books_ok = books.filter(b => b.status === "ok").length;
    STATE.lastResult.books_warning = books.filter(b => b.status === "warning").length;
    STATE.lastResult.books_critical = books.filter(b => b.status === "critical").length;
    renderSummaryHex(STATE.lastResult);
    renderBooksList(books);
    renderSelectedBookDetail();
    updateActionButtons();
  }

  function askResetSelectedBook() {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (!book || !book.critical_chunks.length) return;
    const restoreOut = document.getElementById("chk-restore-out").checked;
    const body = tr("reset_single_b", {
      name: book.folder_name,
      cnt: book.critical_chunks.length,
      list: book.critical_chunks.join(", "),
      restore_note: restoreOut ? tr("reset_note_copy") : tr("reset_note_keep"),
    });

    openConfirmModal(tr("reset_single_t"), body, async () => {
      const _resetItems = [{ path: book.path, chunks: book.critical_chunks }];
      const res = await pywebview.api.reset_books(_resetItems, restoreOut);
      if (res && res.ok) {
        applyResetToUI(_resetItems);
        showInfo(tr("reset_done_t"), res.summary);
      } else {
        showInfo(tr("reset_err_t"), (res && res.error) || tr("reset_err_b"));
      }
    });
  }

  function askResetSelectedBookWarnings() {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    const wChunks = (book && book.warning_chunks) || [];
    if (!book || !wChunks.length) return;
    const restoreOut = document.getElementById("chk-restore-out").checked;
    const body = tr("reset_warn_single_b", {
      name: book.folder_name,
      cnt: wChunks.length,
      list: wChunks.join(", "),
      restore_note: restoreOut ? tr("reset_note_copy") : tr("reset_note_keep"),
    });
    openConfirmModal(tr("reset_warn_single_t"), body, async () => {
      const _resetItems = [{ path: book.path, chunks: wChunks }];
      const res = await pywebview.api.reset_books(_resetItems, restoreOut);
      if (res && res.ok) {
        applyResetToUI(_resetItems);
        showInfo(tr("reset_done_t"), res.summary);
      } else {
        showInfo(tr("reset_err_t"), (res && res.error) || tr("reset_err_b"));
      }
    });
  }

  function askResetWarnings() {
    if (!STATE.lastResult || !STATE.lastResult.total_warnings) return;
    const targets = STATE.lastResult.books
      .filter(b => b.warning_chunks && b.warning_chunks.length > 0 && b.has_progress)
      .map(b => ({ path: b.path, name: b.folder_name, chunks: b.warning_chunks }));
    if (!targets.length) {
      showInfo(tr("reset_no_prog_t"), tr("reset_no_prog_b"));
      return;
    }
    const restoreOut = document.getElementById("chk-restore-out").checked;
    const lines = targets.map(t => `• ${t.name}: [${t.chunks.join(", ")}]`);
    const body = tr("reset_warn_all_b", {
      cnt: targets.length,
      lines: lines.join("\n"),
      extra: restoreOut ? tr("reset_all_extra") : "",
    });
    openConfirmModal(tr("reset_warn_all_t"), body, async () => {
      const _resetItems = targets;
      const res = await pywebview.api.reset_books(_resetItems, restoreOut);
      if (res && res.ok) {
        applyResetToUI(_resetItems);
        showInfo(tr("reset_done_t"), res.summary);
      } else {
        showInfo(tr("reset_err_t"), (res && res.error) || tr("reset_err_b"));
      }
    });
  }

  function askResetAll() {
    if (!STATE.lastResult || !STATE.lastResult.total_critical) return;
    const targets = STATE.lastResult.books
      .filter(b => b.critical_chunks && b.critical_chunks.length > 0 && b.has_progress)
      .map(b => ({ path: b.path, name: b.folder_name, chunks: b.critical_chunks }));
    if (!targets.length) {
      showInfo(tr("reset_no_prog_t"), tr("reset_no_prog_b"));
      return;
    }
    const restoreOut = document.getElementById("chk-restore-out").checked;
    const lines = targets.map(t => `• ${t.name}: [${t.chunks.join(", ")}]`);
    const body = tr("reset_all_b", {
      cnt: targets.length,
      lines: lines.join("\n"),
      extra: restoreOut ? tr("reset_all_extra") : "",
    });

    openConfirmModal(tr("reset_all_t"), body, async () => {
      const _resetItems = targets;
      const res = await pywebview.api.reset_books(_resetItems, restoreOut);
      if (res && res.ok) {
        applyResetToUI(_resetItems);
        showInfo(tr("reset_done_t"), res.summary);
      } else {
        showInfo(tr("reset_err_t"), (res && res.error) || tr("reset_err_b"));
      }
    });
  }

  function askResetTruncated() {
    if (!STATE.lastResult || !STATE.lastResult.total_truncated) return;
    const targets = STATE.lastResult.books
      .filter(b => b.truncated_chunks && b.truncated_chunks.length > 0 && b.has_progress)
      .map(b => ({ path: b.path, name: b.folder_name, chunks: b.truncated_chunks }));
    if (!targets.length) {
      showInfo(tr("reset_no_prog_t"), tr("reset_no_prog_b"));
      return;
    }
    const restoreOut = document.getElementById("chk-restore-out").checked;
    const lines = targets.map(t => `• ${t.name}: [${t.chunks.join(", ")}]`);
    const body = tr("reset_trunc_b", {
      cnt: targets.length,
      lines: lines.join("\n"),
      extra: restoreOut ? tr("reset_all_extra") : "",
    });
    openConfirmModal(tr("reset_trunc_t"), body, async () => {
      const _resetItems = targets;
      const res = await pywebview.api.reset_books(_resetItems, restoreOut);
      if (res && res.ok) {
        applyResetToUI(_resetItems);
        showInfo(tr("reset_done_t"), res.summary);
      } else {
        showInfo(tr("reset_err_t"), (res && res.error) || tr("reset_err_b"));
      }
    });
  }

  function askResetBoth() {
    if (!STATE.lastResult || !(STATE.lastResult.total_critical || STATE.lastResult.total_truncated)) return;
    const targets = STATE.lastResult.books
      .filter(b => b.has_progress && ((b.critical_chunks && b.critical_chunks.length) || (b.truncated_chunks && b.truncated_chunks.length)))
      .map(b => ({
        path: b.path, name: b.folder_name,
        chunks: [...new Set([...(b.critical_chunks || []), ...(b.truncated_chunks || [])])].sort((x, y) => x - y),
      }));
    if (!targets.length) {
      showInfo(tr("reset_no_prog_t"), tr("reset_no_prog_b"));
      return;
    }
    const restoreOut = document.getElementById("chk-restore-out").checked;
    const lines = targets.map(t => `• ${t.name}: [${t.chunks.join(", ")}]`);
    const body = tr("reset_both_b", { cnt: targets.length, lines: lines.join("\n"), extra: restoreOut ? tr("reset_all_extra") : "" });
    openConfirmModal(tr("reset_both_t"), body, async () => {
      const _resetItems = targets;
      const res = await pywebview.api.reset_books(_resetItems, restoreOut);
      if (res && res.ok) {
        applyResetToUI(_resetItems);
        showInfo(tr("reset_done_t"), res.summary);
      } else {
        showInfo(tr("reset_err_t"), (res && res.error) || tr("reset_err_b"));
      }
    });
  }

  async function saveReport() {
    if (!STATE.lastResult || !STATE.lastResult.report_text) return;
    const books = STATE.lastResult.books || [];
    let namePrefix = "";
    if (books.length === 1 && books[0].folder_name) {
      namePrefix = books[0].folder_name;
    } else if (books.length > 1) {
      const targetBase = String(STATE.lastResult.target || "backup").replace(/[\\/]+$/, "").split(/[\\/]/).pop() || "backup";
      namePrefix = `${targetBase}_${books.length}_ksiazki`;
    }
    const res = await pywebview.api.save_report_dialog(STATE.lastResult.report_text, namePrefix);
    if (res && res.ok) {
      showInfo(tr("save_ok_t"), tr("save_ok_b", { path: res.path }));
    } else if (res && res.error) {
      showInfo(tr("save_err_t"), res.error);
    }
  }

  async function saveSelectedBookReport() {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (!book) return;
    const header = [
      `AQUARIUS CODEX PRO - BACKUP ANALYZER (${STATE.lastResult.scanned_at || ""})`,
      `Cel skanowania: ${book.path || ""}`,
      "",
    ];
    const text = header.concat(book.text_lines || []).join("\n");
    const res = await pywebview.api.save_report_dialog(text, book.folder_name || "");
    if (res && res.ok) {
      showInfo(tr("save_book_ok_t"), tr("save_ok_b", { path: res.path }));
    } else if (res && res.error) {
      showInfo(tr("save_err_t"), res.error);
    }
  }

  async function copyReport() {
    const txt = (STATE.openedReportText !== undefined && STATE.openedReportText !== null)
      ? STATE.openedReportText
      : ((STATE.lastResult && STATE.lastResult.report_text) || "");
    if (!txt) return;
    const res = await pywebview.api.copy_to_clipboard(txt);
    const btn = document.getElementById("btn-copy-report");
    if (res && res.ok) {
      btn.textContent = tr("btn_copied");
      setTimeout(() => { btn.textContent = tr("btn_copy_report"); }, 1500);
    }
  }

  function openChunkInspector(chunkIdx) {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (!book) return;
    const row = (book.rows || []).find(r => r.idx === chunkIdx);
    if (!row) return;

    const card = document.querySelector("#modal-box .modal-card");
    if (card) card.classList.add("wide");
    document.getElementById("modal-title").textContent = tr("chunk_modal_title", { idx: row.idx, name: book.folder_name });

    const bodyEl = document.getElementById("modal-body");
    const snips = row.snippets || [];
    let html = `<div style="margin-bottom:8px; font-family:'Consolas',monospace; font-size:12px; color:#9bc0e0;">` +
      `HTML: <b style="color:#fff;">${row.html_len}</b> · PDF: <b style="color:#fff;">${row.pdf_len || tr("na")}</b> · ` +
      `Ratio: <b style="color:#f5c754;">${row.ratio !== null && row.ratio !== undefined ? row.ratio + "%" : tr("na")}</b> · ` +
      `File: <b style="color:#7dd3fc;">${escapeHtml(row.html_file || "")}</b></div>`;

    if (!snips.length) {
      html += `<div class="snip-card" style="border-left-color:#4ade80;"><div class="snip-msg" style="color:#4ade80;">${escapeHtml(tr("chunk_modal_no_issues"))}</div></div>`;
    } else {
      html += `<div style="font-weight:800; color:#f5c754; margin-bottom:6px;">${escapeHtml(tr("chunk_modal_snippets_hdr"))}</div>`;
      snips.forEach(s => {
        const icon = s.severity === "critical" ? "❌" : "⚠️";
        html += `<div class="snip-card sev-${escapeHtml(s.severity)}">
          <div class="snip-msg">${icon} ${escapeHtml(s.message)}</div>
          ${s.excerpt ? `<div class="snip-quote">${escapeHtml(s.excerpt)}</div>` : ""}
        </div>`;
      });
    }

    if (row.preview) {
      html += `<div style="font-weight:800; color:#7dd3fc; margin:10px 0 5px 0;">${escapeHtml(tr("chunk_modal_preview_hdr"))}</div>` +
        `<div class="snip-card"><div class="snip-quote">${escapeHtml(row.preview)}</div></div>`;
    }

    bodyEl.innerHTML = html;
    // v1.7.9zn: ponowne tłumaczenie JEDNEJ paczki (także z ostrzeżeniem, np. zgubione wzory / za krótka)
    const canReset = row.status === "warning" || row.status === "critical";
    document.getElementById("modal-foot").innerHTML =
      (canReset ? `<button type="button" class="btn-sm" style="margin-right:auto;" onclick="askResetOneChunk(${row.idx})">${escapeHtml(tr("reset_one_btn"))}</button>` : "") +
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_close"))}</button>`;
    document.getElementById("modal-box").classList.add("open");
  }

  function askResetOneChunk(idx) {
    if (!STATE.lastResult || STATE.selectedBookIdx < 0) return;
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    if (!book) return;
    const restoreOut = document.getElementById("chk-restore-out").checked;
    const body = tr("reset_one_b", {
      name: book.folder_name, idx: idx,
      restore_note: restoreOut ? tr("reset_note_copy") : tr("reset_note_keep"),
    });
    openConfirmModal(tr("reset_one_t", { idx: idx }), body, async () => {
      const _resetItems = [{ path: book.path, chunks: [idx] }];
      const res = await pywebview.api.reset_books(_resetItems, restoreOut);
      if (res && res.ok) {
        applyResetToUI(_resetItems);
        showInfo(tr("reset_done_t"), res.summary);
      } else {
        showInfo(tr("reset_err_t"), (res && res.error) || tr("reset_err_b"));
      }
    });
  }

  function renderFinalBookAudit() {
    const wrap = document.getElementById("final-audit-wrap");
    if (!wrap) return;
    if (!STATE.lastResult || STATE.selectedBookIdx < 0 || !STATE.lastResult.books[STATE.selectedBookIdx]) {
      wrap.innerHTML = `<div class="empty-state"><strong>${escapeHtml(tr("tab_final"))}</strong><span>${escapeHtml(tr("final_no_book"))}</span></div>`;
      return;
    }
    const book = STATE.lastResult.books[STATE.selectedBookIdx];
    const fa = book.final_audit || {};
    const imgs = fa.images || {};
    const ga = book.glossary_audit || {};
    const sq = book.sqlite_audit || {};
    const sb = book.score_breakdown || {};

    const kv = (k, v, cls = "") => `<div class="audit-kv"><span>${escapeHtml(k)}</span><b class="${cls}">${escapeHtml(String(v))}</b></div>`;

    let html = `<div class="audit-cards-2">`;

    const scCls = book.score >= 88 ? "good" : (book.score >= 65 ? "warn" : "bad");
    html += `<div class="audit-box">
      <div class="audit-box-title">${escapeHtml(tr("final_card_score"))}</div>
      ${kv("Score", `${book.score}/100 (${book.grade || "—"})`, scCls)}
      ${kv("Chunks penalty", `-${sb.chunks_penalty || 0}`, (sb.chunks_penalty || 0) > 0 ? "warn" : "good")}
      ${kv("Final HTML/PDF penalty", `-${sb.final_penalty || 0}`, (sb.final_penalty || 0) > 0 ? "bad" : "good")}
      ${kv("Images penalty", `-${sb.images_penalty || 0}`, (sb.images_penalty || 0) > 0 ? "warn" : "good")}
      ${kv("Glossary / SQLite penalty", `-${sb.glossary_penalty || 0}`, (sb.glossary_penalty || 0) > 0 ? "warn" : "good")}
    </div>`;

    html += `<div class="audit-box">
      <div class="audit-box-title">${escapeHtml(tr("final_card_html_pdf"))}</div>
      ${fa.has_final_html
        ? kv("HTML", `${fa.final_html_file} (${(fa.final_html_chars || 0).toLocaleString()} ch.${fa.final_pct !== null && fa.final_pct !== undefined ? ` / ${fa.final_pct}%` : ""})`)
        : `<div style="color:#9bc0e0; font-style:italic;">${escapeHtml(tr("final_missing_html"))}</div>`}
      ${kv("TOC HTML (H1-H4 / <p> / fallback)", `${fa.toc_heading_targets || 0} / ${fa.toc_p_targets || 0} / ${fa.toc_fallback_targets || 0}`, (fa.toc_p_targets || 0) > 0 ? "warn" : "good")}
      ${kv("Dead / Out-of-order TOC (HTML)", `${fa.toc_dead_links || 0} / ${fa.toc_out_of_order || 0}`, ((fa.toc_dead_links || 0) + (fa.toc_out_of_order || 0)) > 0 ? "bad" : "good")}
      ${kv("Duplicate TOC / Running headers", `${fa.duplicate_toc_blocks || 0} / ${fa.running_header_leaks || 0}`, (fa.duplicate_toc_blocks || 0) > 0 ? "bad" : ((fa.running_header_leaks || 0) > 0 ? "warn" : "good"))}
      ${kv("JSON / <think> leaks (final)", `${fa.json_leak_final ? "YES" : "0"} / ${fa.think_leak_final || 0}`, (fa.json_leak_final || (fa.think_leak_final || 0) > 0) ? "bad" : "good")}
      ${fa.has_final_pdf ? kv("PDF Outline (total / out-of-order)", `${fa.pdf_bookmarks_total || 0} / ${fa.pdf_bookmarks_out_of_order || 0}`, (fa.pdf_bookmarks_out_of_order || 0) > 0 ? "bad" : "good") : ""}
    </div>`;

    html += `<div class="audit-box">
      <div class="audit-box-title">${escapeHtml(tr("final_card_imgs"))}</div>
      ${kv("Total images / Missing files", `${imgs.total || 0} / ${imgs.missing_files || 0}`, (imgs.missing_files || 0) > 0 ? "bad" : "good")}
      ${kv("Visual duplicates (dHash) / Empty slots", `${imgs.visual_duplicates || 0} / ${imgs.empty_slots || 0}`, ((imgs.visual_duplicates || 0) + (imgs.empty_slots || 0)) > 0 ? "warn" : "good")}
      ${kv("Debug captions / OCR noise", `${imgs.debug_captions || 0} / ${imgs.ocr_noise_near_img || 0}`, ((imgs.debug_captions || 0) + (imgs.ocr_noise_near_img || 0)) > 0 ? "warn" : "good")}
      ${kv("Captions: Orig 1:1 / AI Vision / None", `${imgs.orig_captions || 0} / ${imgs.ai_captions || 0} / ${imgs.uncaptioned || 0}`)}
      ${kv("AI vs Original 1:1 collisions", `${imgs.caption_collisions || 0}`, (imgs.caption_collisions || 0) > 0 ? "warn" : "good")}
    </div>`;

    const modelsStr = sq.models_used ? Object.entries(sq.models_used).slice(0, 3).map(([k, v]) => `${k} (${v})`).join(", ") : "—";
    html += `<div class="audit-box">
      <div class="audit-box-title">${escapeHtml(tr("final_card_gloss"))}</div>
      ${kv("Glossary entries (Total / ✍️ Human / 🎓 AI)", `${ga.total_entries || 0} / ${ga.human_entries || 0} / ${ga.ai_entries || 0}`)}
      ${kv("Col. 3 Human Edit violations", `${ga.human_violations_count || 0}`, (ga.human_violations_count || 0) > 0 ? "warn" : "good")}
      ${kv("Untranslated glossary terms", `${ga.untranslated_terms_count || 0}`, (ga.untranslated_terms_count || 0) > 0 ? "warn" : "good")}
      ${kv("SQLite tracked / Outdated chunks", sq.has_db ? `${sq.tracked_chunks || 0} / ${(sq.outdated_chunks || []).length}` : "—", (sq.outdated_chunks || []).length > 0 ? "warn" : "good")}
      ${sq.has_db ? kv("Models in SQLite", modelsStr || "—") : ""}
    </div>`;

    html += `</div>`;

    const fIssues = fa.issues || [];
    if (!fIssues.length) {
      html += `<div class="snip-card" style="border-left-color:#4ade80;"><div class="snip-msg" style="color:#4ade80;">${escapeHtml(tr("final_no_issues"))}</div></div>`;
    } else {
      html += `<div style="font-weight:800; color:#f5c754; font-size:12.5px;">${escapeHtml(tr("final_issues_hdr"))} (${fIssues.length})</div>`;
      fIssues.forEach(it => {
        const icon = it.severity === "critical" ? "❌" : "⚠️";
        html += `<div class="snip-card sev-${escapeHtml(it.severity)}">
          <div class="snip-msg">${icon} ${escapeHtml(it.message)}</div>
          ${it.excerpt ? `<div class="snip-quote">${escapeHtml(it.excerpt)}</div>` : ""}
        </div>`;
      });
    }
    wrap.innerHTML = html;
  }

  async function browseCompareDir(side) {
    const res = await pywebview.api.browse_target_folder("single");
    if (!res || !res.path) return;
    const sel = document.getElementById(side === "a" ? "cmp-sel-a" : "cmp-sel-b");
    if (!sel) return;
    let opt = Array.from(sel.options).find(o => o.value === res.path);
    if (!opt) {
      opt = document.createElement("option");
      opt.value = res.path;
      opt.textContent = "📖 " + res.path.replace(/[\/]+$/, "").split(/[\/]/).pop();
      sel.appendChild(opt);
    }
    sel.value = res.path;
  }

  // ---- v1.7.9b: zapisane analizy (wczytanie bez skanowania + porównanie „przed / po”) ----
  let SNAP_SIDE = "a";
  function _addCmpOption(side, value, label) {
    const sel = document.getElementById(side === "a" ? "cmp-sel-a" : "cmp-sel-b");
    if (!sel) return;
    let opt = Array.from(sel.options).find(o => o.value === value);
    if (!opt) {
      opt = document.createElement("option");
      opt.value = value;
      opt.textContent = label;
      sel.appendChild(opt);
    }
    sel.value = value;
  }
  function _bookDirOf(v) {
    v = String(v || "");
    if (/\.json$/i.test(v)) return v.replace(/[\\\/][^\\\/]+[\\\/][^\\\/]+$/, "");
    return v;
  }
  async function pickCompareSnapshot(side) {
    SNAP_SIDE = side;
    const sel = document.getElementById(side === "a" ? "cmp-sel-a" : "cmp-sel-b");
    const other = document.getElementById(side === "a" ? "cmp-sel-b" : "cmp-sel-a");
    const dirs = [...new Set([_bookDirOf(sel && sel.value), _bookDirOf(other && other.value)].filter(Boolean))];
    let items = [];
    try { items = await pywebview.api.list_saved_analyses(dirs.length ? dirs : null); } catch (e) {}
    setTxt("snap-title", tr("snap_title"));
    setTxt("snap-intro", tr("snap_intro"));
    setTxt("snap-other", tr("snap_other"));
    setTxt("snap-close", tr("modal_close"));
    const box = document.getElementById("snap-list");
    box.innerHTML = "";
    if (!items || !items.length) box.textContent = tr("snap_none");
    (items || []).forEach(it => {
      const row = document.createElement("div");
      row.className = "multi-item";
      const nm = document.createElement("span"); nm.className = "mi-name";
      nm.textContent = `📄 ${it.book}`; nm.title = it.path;
      const dt = document.createElement("span"); dt.className = "mi-date";
      dt.textContent = `${it.saved_at} · ⭐${it.score ?? "—"} · ❌${it.critical ?? "—"} · ⚠️${it.warnings ?? "—"}`;
      row.appendChild(nm); row.appendChild(dt);
      row.onclick = () => { _useSnapshot(it.path, it.book, it.saved_at); closeSnapModal(); };
      box.appendChild(row);
    });
    document.getElementById("snap-modal").classList.add("open");
  }
  function _useSnapshot(path, book, savedAt) {
    _addCmpOption(SNAP_SIDE, path, `📄 ${book} · ${tr("snap_saved")} ${savedAt || ""}`.trim());
  }
  async function pickSnapshotFile() {
    let r = null;
    try { r = await pywebview.api.pick_snapshot_file(); } catch (e) {}
    if (r && r.path) { _useSnapshot(r.path, r.book || r.path.split(/[\\\/]/).pop(), r.saved_at || ""); closeSnapModal(); }
  }
  function closeSnapModal() { document.getElementById("snap-modal").classList.remove("open"); }

  async function loadSavedAnalyses() {
    let dirs = null;
    let rootDir = "";
    if (STATE.mode === "multi") {
      dirs = (STATE.availableBooks || []).map(b => b.path).filter(p => STATE.multiSel && STATE.multiSel.has(p));
      if (!dirs.length) { showInfo(tr("err_no_sel_t"), tr("err_no_sel_b")); return; }
    } else if (STATE.mode === "single") {
      const v = (document.getElementById("target-path").value || "").trim();
      dirs = v ? [v] : null;
    } else {
      rootDir = (document.getElementById("target-path").value || "").trim();
    }
    STATE.openedReportText = null;
    let res = null;
    try { res = await pywebview.api.load_saved_analyses(dirs, rootDir); } catch (e) { res = { error: String(e) }; }
    if (!res || res.error) { showInfo(tr("snap_load_t"), (res && res.error) || tr("snap_none")); return; }
    if (!res.books || !res.books.length) { showInfo(tr("snap_load_t"), tr("snap_none")); return; }
    onAnalysisFinished(res);
    setProgress(100, tr("snap_loaded", { n: res.books.length }));
  }

  async function loadWholeBackupReport() {
    const curPath = (document.getElementById("target-path").value || "").trim();
    STATE.openedReportText = null;
    let res = null;
    try { res = await pywebview.api.load_whole_backup_report(curPath); } catch (e) { res = { error: String(e) }; }
    if (!res || res.error) { showInfo(tr("btn_whole_backup_report"), (res && res.error) || tr("snap_none")); return; }
    if (!res.books || !res.books.length) { showInfo(tr("btn_whole_backup_report"), tr("snap_none")); return; }
    onAnalysisFinished(res);
    switchView("report");
    setProgress(100, tr("whole_backup_loaded", { n: res.books.length, missing: res.missing_snapshots || 0 }));
  }

  async function openSavedTextReport() {
    let res = null;
    try { res = await pywebview.api.open_text_report_dialog(); } catch (e) { res = { error: String(e) }; }
    if (!res || res.cancelled) return;
    if (res.error) { showInfo(tr("btn_open_txt_report"), res.error); return; }
    STATE.openedReportText = res.text || "";
    document.getElementById("report-pre").textContent = STATE.openedReportText;
    document.getElementById("btn-copy-report").disabled = !STATE.openedReportText;
    switchView("report");
    setProgress(100, tr("txt_report_loaded", { name: res.name || "" }));
    setTxt("status-foot", `${tr("txt_report_loaded", { name: res.name || "" })} (${res.path || ""})`);
  }

  function runCompareAB() {
    const pA = (document.getElementById("cmp-sel-a")?.value || "").trim();
    const pB = (document.getElementById("cmp-sel-b")?.value || "").trim();
    if (!pA || !pB || pA === pB) {
      showInfo(tr("tab_compare"), tr("cmp_err_same"));
      return;
    }
    document.getElementById("btn-cmp-run").disabled = true;
    document.getElementById("cmp-status-msg").textContent = tr("cmp_running");
    pywebview.api.start_compare(pA, pB);
  }

  function onCompareFinished(comp) {
    document.getElementById("btn-cmp-run").disabled = false;
    document.getElementById("cmp-status-msg").textContent = "";
    if (!comp || comp.error) {
      showInfo(tr("err_scan_t"), (comp && comp.error) || tr("err_scan_b"));
      return;
    }
    STATE.lastCompare = comp;
    document.getElementById("btn-cmp-save").disabled = false;
    renderCompareResults(comp);
  }

  function renderCompareResults(comp) {
    const wrap = document.getElementById("compare-results-wrap");
    if (!wrap || !comp) return;
    const a = comp.a, b = comp.b;
    const winTxt = comp.overall_winner === "tie" ? tr("cmp_tie") : comp.overall_winner;

    const sideCard = (lbl, d, isWin) => {
      const mList = d.sqlite_audit && d.sqlite_audit.models_used ? Object.keys(d.sqlite_audit.models_used).slice(0, 3).join(", ") : "—";
      return `<div class="cmp-side-card${isWin ? " winner" : ""}">
        <div style="display:flex; justify-content:space-between; align-items:center;">
          <strong style="color:${lbl === "A" ? "#38bdf8" : "#f5c754"};">${lbl}: ${escapeHtml(d.folder_name)}</strong>
          <span class="badge-mini ${d.score >= 88 ? "b-ok" : (d.score >= 65 ? "b-warn" : "b-crit")}">⭐ ${d.score}/100 (${escapeHtml(d.grade)})</span>
        </div>
        <div class="audit-kv"><span>Chunks / Critical / Warn</span><b>${d.total_chunks} / ❌${d.critical_count} / ⚠️${d.warning_count}</b></div>
        <div class="audit-kv"><span>Total chars / Ratio</span><b>${(d.sum_html_chars || 0).toLocaleString()} (${d.overall_ratio !== null ? d.overall_ratio + "%" : "n/a"})</b></div>
        <div class="audit-kv"><span>Glossary Col. 3 violations</span><b>${(d.glossary_audit || {}).human_violations_count || 0}</b></div>
        <div class="audit-kv"><span>Final HTML/PDF issues</span><b>${((d.final_audit || {}).issues || []).length}</b></div>
        <div class="audit-kv"><span>Models (SQLite)</span><b style="font-size:10.5px;">${escapeHtml(mList || "—")}</b></div>
      </div>`;
    };

    let html = `<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:2px;">
      <strong style="color:#4ade80; font-size:13px;">${escapeHtml(tr("cmp_winner_lbl"))} ${escapeHtml(winTxt)} &nbsp;(A: ${comp.wins_a} · B: ${comp.wins_b} · =: ${comp.ties})</strong>
      <span style="font-size:11px; color:#7dd3fc;">${escapeHtml(tr("cmp_click_hint"))}</span>
    </div>`;

    html += `<div class="cmp-summary-grid">${sideCard("A", a, comp.overall_winner === "A")}${sideCard("B", b, comp.overall_winner === "B")}</div>`;

    html += `<table class="diag-table"><thead><tr>
      <th style="width:62px;">${escapeHtml(tr("th_chunk"))}</th>
      <th>A (chars / % / status)</th>
      <th>B (chars / % / status)</th>
      <th style="width:76px;">${escapeHtml(tr("cmp_th_sim"))}</th>
      <th style="width:68px;">${escapeHtml(tr("cmp_th_win"))}</th>
    </tr></thead><tbody>`;

    (comp.chunk_diffs || []).forEach(d => {
      const fmtS = (st) => st === "ok" ? `<span class="flag-ok">✓ OK</span>` : (st === "warning" ? `<span class="flag-warn">⚠️ warn</span>` : `<span class="flag-crit">❌ ${escapeHtml(st)}</span>`);
      const wBadge = d.winner === "A" ? `<span class="badge-mini b-ok">A</span>` : (d.winner === "B" ? `<span class="badge-mini b-warn">B</span>` : `=`);
      html += `<tr onclick="openCompareDiffModal(${d.idx})">
        <td><b>#${d.idx}</b></td>
        <td>${d.len_a} · ${d.ratio_a !== null ? d.ratio_a + "%" : "—"} · ${fmtS(d.status_a)}</td>
        <td>${d.len_b} · ${d.ratio_b !== null ? d.ratio_b + "%" : "—"} · ${fmtS(d.status_b)}</td>
        <td>${d.similarity_pct !== null ? d.similarity_pct + "%" : "—"}</td>
        <td>${wBadge}</td>
      </tr>`;
    });
    html += `</tbody></table>`;
    wrap.innerHTML = html;
  }

  function openCompareDiffModal(chunkIdx) {
    if (!STATE.lastCompare) return;
    const d = (STATE.lastCompare.chunk_diffs || []).find(x => x.idx === chunkIdx);
    if (!d) return;
    const card = document.querySelector("#modal-box .modal-card");
    if (card) card.classList.add("wide");
    document.getElementById("modal-title").textContent = tr("cmp_diff_modal_t", { idx: d.idx });
    document.getElementById("modal-body").innerHTML = `
      <div class="side-diff-grid">
        <div>
          <div style="font-weight:800; color:#38bdf8; margin-bottom:5px;">A: ${escapeHtml(STATE.lastCompare.a.folder_name)} (${d.len_a} ch.)</div>
          ${d.flags_a.length ? `<div style="font-size:11px; color:#fca5a5; margin-bottom:5px;">${escapeHtml(d.flags_a.join(" · "))}</div>` : ""}
          <div class="side-diff-box">${escapeHtml(d.excerpt_a || "—")}</div>
        </div>
        <div>
          <div style="font-weight:800; color:#f5c754; margin-bottom:5px;">B: ${escapeHtml(STATE.lastCompare.b.folder_name)} (${d.len_b} ch.)</div>
          ${d.flags_b.length ? `<div style="font-size:11px; color:#fca5a5; margin-bottom:5px;">${escapeHtml(d.flags_b.join(" · "))}</div>` : ""}
          <div class="side-diff-box">${escapeHtml(d.excerpt_b || "—")}</div>
        </div>
      </div>`;
    document.getElementById("modal-foot").innerHTML =
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_close"))}</button>`;
    document.getElementById("modal-box").classList.add("open");
  }

  async function saveCompareReport() {
    if (!STATE.lastCompare || !STATE.lastCompare.report_text) return;
    const prefix = `compare_${STATE.lastCompare.a.folder_name}_VS_${STATE.lastCompare.b.folder_name}`;
    const res = await pywebview.api.save_report_dialog(STATE.lastCompare.report_text, prefix);
    if (res && res.ok) showInfo(tr("save_ok_t"), tr("save_ok_b", { path: res.path }));
    else if (res && res.error) showInfo(tr("save_err_t"), res.error);
  }

  function openInfoModal() {
    showInfo(tr("info_modal_t"), tr("info_modal_b"));
  }

  async function openManualModal() {
    let txt = "";
    try { txt = await pywebview.api.get_manual_info(); } catch (e) { txt = String(e); }
    showInfo(tr("m_manual"), txt || "guide/guide_en.txt — not found.");
    const card = document.querySelector("#modal-box .modal-card");
    if (card) card.classList.add("wide");
  }

  function showInfo(title, body) {
    const card = document.querySelector("#modal-box .modal-card");
    if (card) card.classList.remove("wide");
    document.getElementById("modal-title").textContent = title;
    document.getElementById("modal-body").textContent = body;
    document.getElementById("modal-foot").innerHTML =
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_close"))}</button>`;
    document.getElementById("modal-box").classList.add("open");
  }

  let _CONFIRM_CB = null;
  function openConfirmModal(title, body, onYes) {
    _CONFIRM_CB = onYes;
    document.getElementById("modal-title").textContent = title;
    document.getElementById("modal-body").textContent = body;
    document.getElementById("modal-foot").innerHTML =
      `<button type="button" class="btn-sm" onclick="closeModal()">${escapeHtml(tr("modal_cancel"))}</button>` +
      `<button type="button" class="btn-sm warn" onclick="runConfirmModal()">${escapeHtml(tr("modal_confirm_reset"))}</button>`;
    document.getElementById("modal-box").classList.add("open");
  }
  async function runConfirmModal() {
    const cb = _CONFIRM_CB;
    closeModal();
    if (cb) await cb();
  }
  function closeModal() {
    _CONFIRM_CB = null;
    const card = document.querySelector("#modal-box .modal-card");
    if (card) card.classList.remove("wide");
    document.getElementById("modal-box").classList.remove("open");
  }

  function handleDroppedFolder(path, isSingleBook) {
    if (!path) return;
    setScanMode(isSingleBook ? "single" : "all");
    document.getElementById("target-path").value = path;
    setTxt("status-foot", tr("footer_dropped", { path }));
  }

  let _TT_TIMER = null;
  let _TT_TARGET = null;
  function _hideTip() {
    clearTimeout(_TT_TIMER);
    _TT_TARGET = null;
    document.getElementById("hud-tooltip").classList.remove("visible");
  }
  function _showTip(el) {
    const tip = document.getElementById("hud-tooltip");
    const t = el.getAttribute("data-tip-title") || "";
    const b = el.getAttribute("data-tip-body") || "";
    if (!t && !b) return;
    tip.querySelector(".tt-title").textContent = t;
    tip.querySelector(".tt-body").textContent = b;
    tip.style.left = "-9999px";
    tip.style.top = "-9999px";
    tip.classList.add("visible");
    const r = el.getBoundingClientRect();
    const trRect = tip.getBoundingClientRect();
    let top = (r.top - trRect.height - 10) >= 8 ? (r.top - trRect.height - 10) : (r.bottom + 10);
    let left = Math.max(10, Math.min(window.innerWidth - trRect.width - 10, r.left + r.width / 2 - trRect.width / 2));
    tip.style.left = `${Math.round(left)}px`;
    tip.style.top = `${Math.round(top)}px`;
  }
  function initTooltips() {
    document.addEventListener("pointerover", e => {
      const target = e.target?.closest?.("[data-tip-title], [data-tip-body]");
      if (!target || _TT_TARGET === target) return;
      _TT_TARGET = target;
      clearTimeout(_TT_TIMER);
      _TT_TIMER = setTimeout(() => { if (_TT_TARGET === target) _showTip(target); }, 120);
    });
    document.addEventListener("pointerout", e => {
      if (!_TT_TARGET) return;
      const rel = e.relatedTarget?.closest?.("[data-tip-title], [data-tip-body]");
      if (rel !== _TT_TARGET) _hideTip();
    });
    document.addEventListener("pointerdown", _hideTip);
  }

  function fitWindowScale() {
    const BASE_W = 1120, BASE_H = 780;
    const w = window.innerWidth || BASE_W, h = window.innerHeight || BASE_H;
    const scale = Math.max(0.55, Math.min(1, w / BASE_W, h / BASE_H));
    if (scale < 0.999) {
      document.body.style.zoom = scale;
      document.body.style.width = (w / scale) + "px";
      document.body.style.height = (h / scale) + "px";
    } else {
      document.body.style.zoom = 1;
      document.body.style.width = "100vw";
      document.body.style.height = "100vh";
    }
  }
  window.addEventListener("resize", fitWindowScale);
  window.addEventListener("load", fitWindowScale);

  const dropCard = document.getElementById("target-drop-card");
  document.addEventListener("dragover", e => e.preventDefault());
  document.addEventListener("drop", e => { e.preventDefault(); dropCard.classList.remove("dragover"); });
  dropCard.addEventListener("dragover", e => { e.preventDefault(); dropCard.classList.add("dragover"); });
  dropCard.addEventListener("dragleave", () => dropCard.classList.remove("dragover"));

  window.addEventListener("pywebviewready", async () => {
    initTooltips();
    fitWindowScale();
    const init = await pywebview.api.get_init_state();
    try { const bs = await pywebview.api.get_book_sort(); if (bs) STATE.bookSort = bs; } catch (e) {}
    STATE.defaultBackupDir = init.default_backup_dir || "";
    STATE.guiLanguages = init.gui_languages || {};
    STATE.availableBooks = init.books || [];
    applyI18n({ gui_lang: init.gui_lang || "pl", i18n: init.i18n || {} });
    if (init.initial_target) {
      setScanMode(init.initial_is_single ? "single" : "all");
      document.getElementById("target-path").value = init.initial_target;
    } else {
      setScanMode("all");
    }
    onFilterPillsChanged();
  });
