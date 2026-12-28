
  let STATE = { i18n: {}, gui_lang: "en", running: false, file_name: "", export_dir: "", cover_name: "", cover_thumb: "", rebuild_backup_name: "" };
  let LAST_STATUSES = {};
  let PROVIDER_KEYS = {};
  let PROVIDER_CUSTOM_MODELS = {};
  let PROVIDER_MODELS_CACHE = {};
  let VERIFIED_PROVIDERS = {};
  let REMOTE_MODELS = { models: [], expired: [] };   // v1.7.9: models.json (cache offline)
  const DL_MODE = { 'dl-exp1': 'hybrid', 'dl-exp2': 'hybrid', 'dl-hpr': 'hybrid', 'dl-c1': 'cloud', 'dl-c2': 'cloud', 'dl-c3': 'cloud', 'dl-cpr': 'cloud', 'dl-pr-modal': 'any' };
  let GLOSSARY_ENTRIES = [];
  let GLOSSARY_RAW_MODE = false;
  let PR_ENGINES = [];
  let PR_STATUSES = {};

  function syncOptionPills() {
    const pairs = [
      ['pill-opt-p1', 'translate-from-p1'],
      ['pill-opt-toc', 'number-toc'],
      ['pill-opt-sci', 'scientific-mode'],
      ['pill-opt-reas', 'disable-reasoning'],
      ['pill-opt-imgcap', 'ai-image-captioning'],
      ['pill-opt-audit', 'vision-audit'],
      ['pill-opt-rapidocr', 'img-ocr-rapid'],
      ['pill-opt-aiocr', 'img-ocr-ai'],
      ['pill-pr-imgcap', 'pr-ai-image-captioning'],
      ['pill-rep-toc', 'rep-number-toc'],
      ['pill-pr-toc', 'pr-number-toc'],
      ['pill-pr-reas', 'pr-disable-reasoning'],
      ['pill-pr-dyn-ai', 'pr-dynamic-glossary-ai'],
      ['pill-pr-gpu', 'pr-only-parallel-gpu'],
      ['pill-fix-dedupe', 'fix-dedupe'],
      ['pill-fix-toc', 'fix-toc'],
      ['pill-fix-latex', 'fix-spurious-latex'],
      ['pill-fix-img', 'fix-hide-img-caps'],
      ['pill-fix-hdr', 'fix-strip-headers'],
      ['pill-rebuild-toc-ai', 'rebuild-translate-toc'],
      ['pill-rebuild-heal', 'rebuild-heal'],
    ];
    pairs.forEach(([pillId, chkId]) => {
      const p = document.getElementById(pillId);
      const c = document.getElementById(chkId);
      if (p && c) p.classList.toggle('active', !!c.checked);
    });
  }

  function syncNumberToc(checked) {
    ['number-toc', 'pr-number-toc', 'rep-number-toc'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.checked = !!checked;
    });
    syncOptionPills();
  }

  function syncDynamicGlossaryAI(checked) {
    ['dynamic-glossary-ai', 'pr-dynamic-glossary-ai'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.checked = !!checked;
    });
    syncOptionPills();
  }

  // Napisy na ilustracjach: RapidOCR i AIOCR wzajemnie się wykluczają (oba wyłączone = funkcja wyłączona)
  function syncImageOcr(which, checked) {
    const rapid = document.getElementById('img-ocr-rapid');
    const ai = document.getElementById('img-ocr-ai');
    if (which === 'rapidocr' && checked && ai) ai.checked = false;
    if (which === 'aiocr' && checked && rapid) rapid.checked = false;
    syncOptionPills();
  }

  function currentImageOcr() {
    if (document.getElementById('img-ocr-rapid')?.checked) return 'rapidocr';
    if (document.getElementById('img-ocr-ai')?.checked) return 'aiocr';
    return 'off';
  }

  function syncAiImageCaptioning(checked) {
    ['ai-image-captioning', 'pr-ai-image-captioning'].forEach(id => {
      const el = document.getElementById(id);
      if (el) el.checked = !!checked;
    });
    syncOptionPills();
  }

  function setProofreadTabMode(mode, persist = true) {
    const m = (mode === 'ai') ? 'ai' : 'repair';
    STATE.pr_tab_mode = m;
    const bRep = document.getElementById('pr-sub-btn-repair');
    const bAi = document.getElementById('pr-sub-btn-ai');
    const vRep = document.getElementById('pr-view-repair');
    const vAi = document.getElementById('pr-view-ai');
    const topRep = document.getElementById('pr-top-repair-right');
    const topAi = document.getElementById('pr-top-ai-right');
    if (bRep) bRep.classList.toggle('active', m === 'repair');
    if (bAi) bAi.classList.toggle('active', m === 'ai');
    if (vRep) vRep.classList.toggle('active', m === 'repair');
    if (vAi) vAi.classList.toggle('active', m === 'ai');
    if (topRep) topRep.style.display = (m === 'repair') ? 'flex' : 'none';
    if (topAi) topAi.style.display = (m === 'ai') ? 'flex' : 'none';
    if (m === 'ai') {
      renderPrEngines();
      checkPrOnlyStatus();
    }
    if (persist && window.pywebview && pywebview.api && pywebview.api.save_pr_tab_mode) {
      pywebview.api.save_pr_tab_mode(m);
    }
  }

  function switchGlossarySubTab(sub) {
    ['terms', 'rules', 'prompt', 'versions'].forEach(k => {
      const b = document.getElementById('gl-sub-btn-' + k);
      const v = document.getElementById('gl-view-' + k);
      if (b) b.classList.toggle('active', k === sub);
      if (v) v.classList.toggle('active', k === sub);
    });
    if (sub === 'rules' || sub === 'prompt') loadGlossaryProfileFiles();
  }

  async function loadGlossaryProfileFiles(profileOverride = '') {
    const sel1 = document.getElementById('glossary-profile');
    const sel2 = document.getElementById('pr-glossary-profile');
    const prof = profileOverride || sel1?.value || sel2?.value || 'default';
    const res = await pywebview.api.load_glossary_workspace(prof);
    if (!res) return;
    const list = Array.isArray(res.profiles) ? res.profiles : ['default'];
    [sel1, sel2].forEach(sel => {
      if (!sel) return;
      sel.innerHTML = '';
      list.forEach(p => {
        const opt = document.createElement('option');
        opt.value = p;
        opt.textContent = p === 'default' ? (STATE.i18n?.opt_profile_default || 'Default (glossary\\)') : p;
        sel.appendChild(opt);
      });
      sel.value = res.profile || 'default';
    });
    const rEd = document.getElementById('rules-editor');
    const pEd = document.getElementById('prompt-template-editor');
    if (rEd) rEd.value = res.rules_text || '';
    if (pEd) pEd.value = res.prompt_template || '';
    const pBadge = document.getElementById('lbl-prompt-file-badge');
    if (pBadge && res.prompt_file_label) pBadge.textContent = res.prompt_file_label;
  }

  async function onGlossaryProfileChanged(val) {
    await pywebview.api.set_glossary_profile(val || 'default');
    await loadGlossaryProfileFiles(val || 'default');
  }

  async function createGlossaryProfile() {
    const name = prompt(STATE.i18n?.prompt_new_profile || 'Enter new thematic profile name (e.g. vivekananda, martial_arts, physics):');
    if (!name || !name.trim()) return;
    const res = await pywebview.api.create_glossary_profile(name.trim());
    if (res && res.ok) {
      await loadGlossaryProfileFiles(res.profile);
      appendLog(`📂 Utworzono nowy profil tematyczny w glossary\\${res.profile}\\ (rules.txt + prompt_template.txt + glossary.json).\n`);
    } else if (res && res.error) {
      alert(res.error);
    }
  }

  async function saveRulesFile() {
    const prof = document.getElementById('glossary-profile')?.value || 'default';
    const content = document.getElementById('rules-editor')?.value || '';
    const res = await pywebview.api.save_rules_file(prof, content);
    if (res && res.ok) {
      appendLog(`🔥 Zapisano ${res.label} — Hot-Reload zastosuje nowe reguły od kolejnej paczki!\n`);
      document.getElementById('glossary-status').textContent = `✓ Zapisano ${res.label}`;
    } else if (res && res.error) {
      alert(res.error);
    }
  }

  async function savePromptTemplateFile() {
    const prof = document.getElementById('glossary-profile')?.value || 'default';
    const content = document.getElementById('prompt-template-editor')?.value || '';
    const res = await pywebview.api.save_prompt_template_file(prof, content);
    if (res && res.ok) {
      appendLog(`🎓 Zapisano ${res.label} — Nauczyciel AI użyje nowego szablonu od kolejnej paczki!\n`);
      document.getElementById('glossary-status').textContent = `✓ Zapisano ${res.label}`;
    } else if (res && res.error) {
      alert(res.error);
    }
  }

  async function resetPromptTemplateDefault() {
    const prof = document.getElementById('glossary-profile')?.value || 'default';
    const res = await pywebview.api.reset_prompt_template(prof);
    if (res && res.ok) {
      const pEd = document.getElementById('prompt-template-editor');
      if (pEd) pEd.value = res.prompt_template || '';
      appendLog(`↺ Przywrócono domyślny szablon prompt_template.txt (${prof}).\n`);
    }
  }

  async function checkOutdatedChunks(reprocess = false) {
    const lang = getActiveGlossaryLang();
    const prof = document.getElementById('glossary-profile')?.value || 'default';
    const box = document.getElementById('sqlite-versions-output');
    if (box) box.textContent = '⏳ Checking SQLite history...';
    const res = await pywebview.api.check_outdated_chunks(lang, prof, !!reprocess);
    if (res && res.error) {
      if (box) box.textContent = '⚠️ ' + res.error;
      return;
    }
    if (box) box.textContent = (res && res.output) ? res.output : 'No SQLite records yet.';
    if (res && res.output) appendLog('\n' + res.output + '\n');
  }

  function syncDisableReasoning(checked) {
    const el1 = document.getElementById('disable-reasoning');
    const el2 = document.getElementById('pr-disable-reasoning');
    if (el1) el1.checked = !!checked;
    if (el2) el2.checked = !!checked;
    syncOptionPills();
  }

  function _tempLabelText(val) {
    const v = Math.max(0, Math.min(1, parseFloat(val) || 0));
    const t = STATE.i18n || {};
    let tag = t.temp_balanced || 'Balanced';
    if (v <= 0.15) tag = t.temp_strict || 'Strict (Sci)';
    else if (v <= 0.35) tag = t.temp_balanced || 'Balanced';
    else if (v <= 0.65) tag = t.temp_literary || 'Literary';
    else tag = t.temp_creative || 'Creative';
    return `${v.toFixed(2)} · ${tag}`;
  }

  function syncAiTemperature(val) {
    const v = Math.max(0, Math.min(1, parseFloat(val) || 0));
    const sVal = v.toFixed(2);
    const el1 = document.getElementById('ai-temperature');
    const el2 = document.getElementById('pr-ai-temperature');
    if (el1) el1.value = sVal;
    if (el2) el2.value = sVal;
    const txt = _tempLabelText(v);
    const b1 = document.getElementById('temp-val');
    const b2 = document.getElementById('pr-temp-val');
    if (b1) b1.textContent = txt;
    if (b2) b2.textContent = txt;
  }

  function onScientificModeChanged(checked) {
    if (checked) {
      syncAiTemperature(0.05);
    } else {
      const cur = parseFloat(document.getElementById('ai-temperature')?.value || '0.2');
      if (cur <= 0.05) syncAiTemperature(0.20);
    }
    syncOptionPills();
  }

  function _shortModel(m) {
    const s = String(m || '').trim();
    if (!s) return '—';
    const parts = s.split('/');
    return parts[parts.length - 1];
  }

  function _hexStatusClass(stKey, disabled = false) {
    if (disabled) return 'st-off';
    const st = LAST_STATUSES[stKey];
    if (!st) return '';
    if (st.checking) return 'st-busy';
    if (st.warn) return 'st-warn';
    return st.ok ? 'st-ok' : 'st-err';
  }

  function _getRoleTextMap() {
    const t = STATE.i18n || {};
    return {
      1: t.role_desc_1 || '#1 TOC — extract & translate Table of Contents and bookmarks.',
      2: t.role_desc_2 || '#2 Glossary + Title — extract 40–50 key terms and translate filename.',
      3: t.role_desc_3 || '#3 Draft — working translation of page chunks.',
      4: t.role_desc_4 || '#4 AI Proofreading (🎓 Teacher) — bilingual literary editing (style, grammar, meaning, glossary).',
    };
  }

  function renderRoleLegend() {
    const box = document.getElementById('role-legend-box');
    if (!box) return;
    const t = STATE.i18n || {};
    const rm = _getRoleTextMap();
    const title = t.role_legend_title || '📋 AI Engine Roles (#1–#4):';
    const fmt = (txt) => {
      const idx = txt.indexOf('—');
      return idx > 0 ? `<b>${txt.slice(0, idx).trim()}</b> — ${txt.slice(idx + 1).trim()}` : txt;
    };
    box.innerHTML =
      `<div class="role-legend-title">${title}</div>` +
      [1, 2, 3, 4].map(n => `<div class="role-legend-item">• ${fmt(rm[n])}</div>`).join('');
  }

  function _formatRolesTooltip(primaryRoles, backupRoles, roleLabel, model, stInfo) {
    const t = STATE.i18n || {};
    const rm = _getRoleTextMap();
    const lines = [`${roleLabel}  |  Model: ${model}`, `Status: ${stInfo}`];
    if (primaryRoles && primaryRoles.length) {
      lines.push('');
      lines.push(t.tip_roles_assigned || 'Assigned functions:');
      primaryRoles.forEach(r => { if (rm[r]) lines.push(`• ${rm[r]}`); });
    }
    if (backupRoles && backupRoles.length) {
      lines.push('');
      lines.push(t.tip_roles_backup || 'Backup / Failover:');
      backupRoles.forEach(r => { if (rm[r]) lines.push(`◦ ${rm[r]}`); });
    }
    lines.push('');
    lines.push(t.tip_click_gear || 'Click ⚙ to configure model, URL and API key.');
    return lines.join('\n');
  }

  function _renderBadgesHtml(primaryRoles, backupRoles, off = false) {
    if (off) return `<span class="hex-badge b-bak">OFF</span>`;
    const chips = [];
    (primaryRoles || []).forEach(r => {
      chips.push(`<span class="hex-badge${r === 4 ? ' b-pr' : ''}">#${r}</span>`);
    });
    if (!chips.length && backupRoles && backupRoles.length) {
      backupRoles.forEach(r => chips.push(`<span class="hex-badge b-bak">↻#${r}</span>`));
    }
    return chips.join('');
  }

  function _hexCardStageRank(card, origIdx) {
    if (card.off) return 900 + origIdx;
    const prim = Array.isArray(card.primaryRoles) ? card.primaryRoles : [];
    const back = Array.isArray(card.backupRoles) ? card.backupRoles : [];
    if (prim.length > 0) {
      const firstRole = Math.min(...prim);
      // Aktywne etapy wg kolejności pracy programu: #1/#2 -> #3 -> #4 (karta Korekty tuż po głównym silniku #4)
      return firstRole * 100 + (card.isProofreadCard ? 20 : 0) + origIdx;
    }
    if (back.length > 0) {
      // Czysty zapas (↻) zawsze na końcu po wszystkich aktywnych etapach #1-#4
      return 600 + Math.min(...back) * 10 + origIdx;
    }
    return 800 + origIdx;
  }

  function _stripCardNumPrefix(title) {
    return String(title || '').replace(/^\s*\d+\.\s*/, '').trim();
  }

  function renderHexCards() {
    const grid = document.getElementById('hex-cards-grid');
    if (!grid) return;
    const mode = document.getElementById('ai-mode')?.value || 'hybrid';
    const t = STATE.i18n || {};
    const cards = [];

    if (mode === 'local') {
      const lPrOn = !!document.getElementById('local-pr-enabled')?.checked;
      const lPrSrc = document.getElementById('local-pr-source')?.value || 'same';
      const prModel = !lPrOn ? (t.hex_off || 'OFF') : (lPrSrc === 'same' ? document.getElementById('model-id')?.value : document.getElementById('local-pr-model')?.value);
      const locPrimary = (lPrOn && lPrSrc === 'same') ? [1, 2, 3, 4] : [1, 2, 3];
      cards.push({
        title: t.hex_local_title || '1. Local Engine',
        role: t.hex_local_role_only || 'LM Studio / LAN',
        model: _shortModel(document.getElementById('model-id')?.value),
        stKey: 'local', focus: 'local', off: false,
        primaryRoles: locPrimary, backupRoles: [],
      });
      cards.push({
        title: t.hex_pr_title || '2. AI Proofread',
        role: lPrOn ? (t.hex_pr_role || 'Thread 2: Teacher') : (t.hex_off || 'Disabled'),
        model: _shortModel(prModel),
        stKey: (lPrSrc === 'same') ? 'local' : 'lpr', focus: 'lpr', off: !lPrOn,
        primaryRoles: lPrOn ? [4] : [], backupRoles: [], isProofreadCard: true,
      });
    } else if (mode === 'hybrid') {
      const hAn = document.getElementById('hybrid-analysis-engine')?.value || 'cloud';
      const hDraft = document.getElementById('hybrid-draft-engine')?.value || 'google_translate';
      const hPrOn = !!document.getElementById('hybrid-pr-enabled')?.checked;
      const hPrSrc = document.getElementById('hybrid-pr-source')?.value || 'cloud';
      const exp2On = !!document.getElementById('use-expert2')?.checked;

      let prModel = document.getElementById('expert-model-id')?.value;
      let prStKey = 'exp1';
      if (!hPrOn) { prModel = t.hex_off || 'OFF'; }
      else if (hPrSrc === 'local') { prModel = document.getElementById('model-id')?.value; prStKey = 'local'; }
      else if (hPrSrc === 'both') { prModel = 'Local + Cloud'; prStKey = 'exp1'; }
      else if (hPrSrc === 'custom') { prModel = document.getElementById('hybrid-pr-model')?.value; prStKey = 'hpr'; }

      const locPrimary = [];
      const locBackup = [];
      if (hAn === 'local') locPrimary.push(1, 2); else locBackup.push(1, 2);
      if (hDraft === 'local') locPrimary.push(3); else locBackup.push(3);
      if (hPrOn && (hPrSrc === 'local' || hPrSrc === 'both')) locPrimary.push(4);
      else if (hPrOn) locBackup.push(4);

      const c1Primary = [];
      const c1Backup = [];
      if (hAn === 'cloud') c1Primary.push(1, 2); else c1Backup.push(1, 2);
      if (hDraft === 'cloud') c1Primary.push(3); else c1Backup.push(3);
      if (hPrOn && ['cloud', 'both'].includes(hPrSrc)) c1Primary.push(4);
      else if (hPrOn && hPrSrc === 'custom') c1Backup.push(4);

      const c4Primary = [];
      const c4Backup = [];
      const exp2ModelRaw = document.getElementById('expert2-model-id')?.value || '';
      if (hDraft === 'google_translate') {
        c4Primary.push(3);
        if (exp2On) {
          c4Backup.push(1, 2);
          if (hPrOn && hPrSrc !== 'local') c4Backup.push(4);
        }
      } else if (exp2On) {
        c4Backup.push(1, 2, 3);
        if (hPrOn && hPrSrc !== 'local') c4Backup.push(4);
      }

      // v2.0: gdy #3 Draft robi Google Translate, wyraźnie pokazujemy google-translate zamiast mylącego modelu exp2
      const card4Title = (hDraft === 'google_translate')
        ? (t.hex_draft_title || 'Cloud Draft')
        : (exp2On ? (t.hex_c2_title || 'Cloud #2') : (t.hex_draft_title || 'Cloud Draft'));
      const card4Role = (hDraft === 'google_translate')
        ? (exp2On ? '#3 Draft (GT) + Zapas' : (t.hex_draft_role || '#3 Draft / Roles'))
        : (exp2On ? (t.hex_c2_role || 'Backup / Parallel') : (t.hex_standby || 'Standby'));
      const card4Model = (hDraft === 'google_translate')
        ? (exp2On && exp2ModelRaw ? `google-translate + ${_shortModel(exp2ModelRaw)}` : 'google-translate')
        : (exp2On ? _shortModel(exp2ModelRaw) : (t.hex_standby || 'Standby'));
      const card4StKey = (hDraft === 'google_translate') ? (exp2On ? 'exp2' : 'h_gt') : (exp2On ? 'exp2' : '');

      cards.push({
        title: t.hex_c1_title || 'Cloud #1',
        role: t.hex_c1_role || 'TOC / Glossary / #4',
        model: _shortModel(document.getElementById('expert-model-id')?.value),
        stKey: 'exp1', focus: 'exp1', off: false,
        primaryRoles: c1Primary, backupRoles: c1Backup,
      });
      cards.push({
        title: card4Title,
        role: card4Role,
        model: card4Model,
        stKey: card4StKey, focus: 'exp2', off: (!exp2On && hDraft !== 'google_translate'),
        primaryRoles: c4Primary, backupRoles: c4Backup,
      });
      cards.push({
        title: t.hex_pr_title || 'AI Proofread',
        role: hPrOn ? (t.hex_pr_role || 'Thread 2: Teacher') : (t.hex_off || 'Disabled'),
        model: _shortModel(prModel),
        stKey: prStKey, focus: 'hpr', off: !hPrOn,
        primaryRoles: hPrOn ? [4] : [], backupRoles: [], isProofreadCard: true,
      });
      cards.push({
        title: t.hex_local_title || 'Local Engine',
        role: t.hex_local_role || 'LM Studio / LAN',
        model: _shortModel(document.getElementById('model-id')?.value),
        stKey: 'local', focus: 'local', off: false,
        primaryRoles: locPrimary, backupRoles: locBackup,
      });
    } else {
      const cPrOn = !!document.getElementById('cloud-pr-enabled')?.checked;
      const cPrSrc = document.getElementById('cloud-pr-source')?.value || 'cascade';
      const c1ModelRaw = document.getElementById('c1-model')?.value || '';
      const c2ModelRaw = document.getElementById('c2-model')?.value || '';
      const c3ModelRaw = document.getElementById('c3-model')?.value || '';
      const _isGt = (v) => String(v || '').toLowerCase().includes('google-translate');
      const c1IsGt = _isGt(c1ModelRaw);
      const c2IsGt = _isGt(c2ModelRaw);
      const c3IsGt = _isGt(c3ModelRaw);

      const c1Title = _stripCardNumPrefix(t.hex_c1_title || 'Cloud #1');
      const c2Title = _stripCardNumPrefix(t.hex_c2_title || 'Cloud #2');
      const c3Title = _stripCardNumPrefix(t.hex_c3_title || 'Cloud #3');

      // Dopasowanie ról 1:1 do acx_gui/translator_api.py (bez dublowania zielonego #4 na 2 kartach)
      const c1Primary = [], c1Backup = [];
      const c2Primary = [], c2Backup = [];
      const c3Primary = [], c3Backup = [];

      // #1/#2 Analiza (TOC/Glosariusz) -> pierwszy slot niebędący Google Translate
      if (!c1IsGt) {
        c1Primary.push(1, 2);
        if (!c2IsGt) c2Backup.push(1, 2);
        if (!c3IsGt) c3Backup.push(1, 2);
      } else if (!c2IsGt) {
        c2Primary.push(1, 2);
        if (!c3IsGt) c3Backup.push(1, 2);
      } else if (!c3IsGt) {
        c3Primary.push(1, 2);
      }

      // #3 Tłumaczenie (Draft) -> kaskada c1 -> c2 -> c3
      c1Primary.push(3);
      c2Backup.push(3);
      c3Backup.push(3);

      // #4 Korekta AI -> wyłącznie na dedykowanej karcie Korekta AI; pozostałe LLM-y jako zapas ↻#4
      let cPrModel = c1IsGt ? (c2IsGt ? c3ModelRaw : c2ModelRaw) : c1ModelRaw;
      let cPrStKey = c1IsGt ? (c2IsGt ? 'c3' : 'c2') : 'c1';
      let cPrRole = t.hex_pr_role || 'Thread 2: Teacher';
      let primaryPrSlot = c1IsGt ? (c2IsGt ? 'c3' : 'c2') : 'c1';
      if (!cPrOn) {
        cPrModel = t.hex_off || 'OFF';
        cPrRole = t.hex_off || 'Disabled';
      } else if (cPrSrc === 'slot2') {
        cPrModel = c2IsGt ? c1ModelRaw : c2ModelRaw;
        cPrStKey = c2IsGt ? 'c1' : 'c2';
        primaryPrSlot = c2IsGt ? 'c1' : 'c2';
        cPrRole = `${t.hex_pr_role || 'Thread 2: Teacher'} (${primaryPrSlot === 'c2' ? c2Title : c1Title})`;
      } else if (cPrSrc === 'custom') {
        cPrModel = document.getElementById('cloud-pr-model')?.value || '';
        cPrStKey = 'cpr';
        primaryPrSlot = 'cpr';
      } else {
        const srcLbl = primaryPrSlot === 'c1' ? c1Title : (primaryPrSlot === 'c2' ? c2Title : c3Title);
        cPrRole = `${t.hex_pr_role || 'Thread 2: Teacher'} (${srcLbl})`;
      }

      if (cPrOn) {
        if (!c1IsGt && primaryPrSlot !== 'c1') c1Backup.push(4);
        if (!c2IsGt && primaryPrSlot !== 'c2') c2Backup.push(4);
        if (!c3IsGt && primaryPrSlot !== 'c3') c3Backup.push(4);
      }

      cards.push({
        title: c1Title,
        role: c1IsGt ? '#3 Draft (GT)' : (t.hex_cloud_primary || 'Primary (#1-#3)'),
        model: _shortModel(c1ModelRaw), stKey: 'c1', focus: 'c1', off: false,
        primaryRoles: c1Primary, backupRoles: c1Backup,
      });
      cards.push({
        title: t.hex_pr_cloud_title || 'AI Proofread',
        role: cPrRole,
        model: _shortModel(cPrModel), stKey: cPrStKey, focus: 'cpr', off: !cPrOn,
        primaryRoles: cPrOn ? [4] : [], backupRoles: [], isProofreadCard: true,
      });
      cards.push({
        title: c2Title,
        role: (c1IsGt && !c2IsGt) ? '#1/#2 TOC / Glosariusz' : (t.hex_cloud_backup || 'Failover / #4'),
        model: _shortModel(c2ModelRaw), stKey: 'c2', focus: 'c2', off: false,
        primaryRoles: c2Primary, backupRoles: c2Backup,
      });
      cards.push({
        title: c3Title,
        role: c3IsGt ? (t.hex_cloud_gt || 'Backup / GT') : (t.hex_c2_role || 'Backup / Parallel'),
        model: _shortModel(c3ModelRaw), stKey: 'c3', focus: 'c3', off: false,
        primaryRoles: c3Primary, backupRoles: c3Backup,
      });
    }

    // v2.0 Wariant A: układamy karty dokładnie w kolejności pracy programu (#1/#2 -> #3 -> #4 -> ↻ Zapas -> Wyłączone)
    const ordered = cards
      .map((card, idx) => ({ card, rank: _hexCardStageRank(card, idx) }))
      .sort((a, b) => a.rank - b.rank)
      .map((item, pos) => ({
        ...item.card,
        title: `${pos + 1}. ${_stripCardNumPrefix(item.card.title)}`,
      }));

    grid.className = 'hex-grid' + (ordered.length <= 2 ? ' cols-2' : '');
    grid.innerHTML = '';
    const gearLbl = t.hex_gear_btn || '⚙';
    ordered.forEach(c => {
      const wrap = document.createElement('div');
      wrap.className = 'hex-card-wrap ' + _hexStatusClass(c.stKey, c.off);
      const stInfo = c.stKey ? _statusText(LAST_STATUSES[c.stKey]) : (t.hex_standby || 'Standby');
      wrap.setAttribute('data-tip-title', c.title);
      wrap.setAttribute('data-tip-body', _formatRolesTooltip(c.primaryRoles, c.backupRoles, c.role, c.model, stInfo));
      wrap.innerHTML = `
        <div class="hex-card-border">
          <div class="hex-card-inner" onclick="openEngineModal('${c.focus}')">
            <div class="hex-title">${c.title}</div>
            <div class="hex-badges">${_renderBadgesHtml(c.primaryRoles, c.backupRoles, c.off)}</div>
            <div class="hex-role">${c.role}</div>
            <div class="hex-model">(${c.model})</div>
            <button type="button" class="hex-gear-btn" onclick="event.stopPropagation(); openEngineModal('${c.focus}')">${gearLbl}</button>
          </div>
        </div>`;
      grid.appendChild(wrap);
    });
  }

  function openEngineModal(focusKey = '') {
    const modal = document.getElementById('engine-config-modal');
    if (!modal) return;
    if (focusKey) modal.setAttribute('data-focus', focusKey);
    else modal.removeAttribute('data-focus');
    const t = STATE.i18n || {};
    const titleEl = document.getElementById('engine-cfg-title');
    if (titleEl) titleEl.textContent = t.engine_cfg_modal_title || '⚙️ AI Engine Configuration';
    modal.classList.add('open');
    setTimeout(mdlRefresh, 150);
  }

  function closeEngineModal() {
    const modal = document.getElementById('engine-config-modal');
    if (modal) modal.classList.remove('open');
    renderHexCards();
  }

  function toggleLogsPanel(forceCollapsed = null) {
    const row = document.getElementById('log-row');
    const cont = document.querySelector('.container');
    const btn = document.getElementById('btn-toggle-logs');
    if (!row || !cont) return;
    const wasCollapsed = row.classList.contains('logs-collapsed');
    const next = (forceCollapsed === null) ? !wasCollapsed : !!forceCollapsed;
    const deltaCss = (!wasCollapsed && next) ? Math.max(0, Math.round(row.offsetHeight - 37)) : 0;
    const prevInnerH = window.innerHeight || 800;

    row.classList.toggle('logs-collapsed', next);
    cont.classList.toggle('logs-collapsed-layout', next);
    if (btn) btn.textContent = next ? '▴' : '▾';
    try { localStorage.setItem('aquarius_logs_collapsed', next ? '1' : '0'); } catch (e) {}

    fitWindowScale();
    const isMaximized = (window.outerWidth >= screen.availWidth - 16) && (window.outerHeight >= screen.availHeight - 16);
    if (!isMaximized && window.pywebview && pywebview.api && pywebview.api.set_logs_window_mode) {
      pywebview.api.set_logs_window_mode(next, deltaCss, prevInnerH);
    }
    setTimeout(fitWindowScale, 90);
  }

  function getTooltipData(el) {
    const directTitle = el.getAttribute('data-tip-title');
    const directBody = el.getAttribute('data-tip-body');
    if (directTitle || directBody) return { title: directTitle || '', body: directBody || '' };
    const key = el.getAttribute('data-tip-key');
    if (!key) return null;
    if (key === 'preset') return presetTooltipData(el);
    const t = STATE.i18n || {};
    const map = {
      p1: [t.tip_p1_title || 'Translate from page 1', t.tip_p1_body || 'Skips cover extraction and translates from page 1.\nIdeal for articles, papers, and text documents.'],
      toc: [t.tip_toc_title || 'Table of Contents numbering', t.tip_toc_body || 'Adds consistent numbering to clickable TOC bookmarks\nand matching chapter headings inside the text.'],
      sci: [t.tip_sci_title || 'Scientific / Technical mode', t.tip_sci_body || 'Recognizes formulas (Docling) & protects LaTeX\nRenders vector SVG / MathML equations\nAuto-sets AI Creativity to 0.05'],
      reas: [t.tip_reas_title || 'Disable Reasoning / Thinking', t.tip_reas_body || 'Turns off hidden chain-of-thought tokens\nfor Gemma 4 / Qwen 3 / GLM Flash (much faster).'],
      mode_local: [t.mode_local || 'Local Only', t.tip_mode_local_full || t.tip_mode_local || '100% offline on your GPU.'],
      mode_hybrid: [t.mode_hybrid || 'Hybrid', t.tip_mode_hybrid_full || t.tip_mode_hybrid || 'Fast Draft + parallel AI Proofreading.'],
      mode_cloud: [t.mode_cloud || 'Cloud Only', t.tip_mode_cloud_full || t.tip_mode_cloud || '3-slot Cloud failover + parallel AI Proofreading.'],
      mode_profile: [t.tip_profile_title || 'PR — profile: ECO / STANDARD / PREMIUM', t.tip_profile_body || 'ECO: fewer AI calls, waits for free engines instead of paying.\nSTANDARD: your current settings.\nPREMIUM: extra quality-gate repair pass, no waiting for free Google — cloud right away.'],
      check_status: [t.tip_check_status_title || 'Check AI engines status', t.tip_check_status || 'Checks live connection to all active AI engines.'],
      all_engines: [t.engine_cfg_modal_title || 'All engines & roles', t.tip_all_engines || 'Opens full configuration for all engines and task roles.'],
      toggle_logs: [t.tip_toggle_logs_title || 'Show / Hide logs', t.tip_toggle_logs_body || 'Collapses the live log panel to give more workspace\nfor engines, glossary, or proofreading list.'],
      copy_logs: [t.log_copy || 'Copy logs', t.tip_copy_logs || 'Copies full session logs with timestamps to clipboard.'],
      report_logs: [t.log_report || '🐞 Report a bug', t.tip_report_logs || 'Sends the log of this session with a short description to the author (API keys, e-mails and user name are masked).'],
      clear_logs: [t.log_clear || 'Clear logs', t.tip_clear_logs || 'Clears the live log window (saved log files stay intact).'],
      fetch: [t.tip_fetch_models || 'Fetch models', t.tip_fetch_body || 'Downloads the live list of available models from this API.'],
      test: [t.tip_test_model || 'Test model', t.tip_test_body || 'Sends a quick test prompt and verifies HTTP 200 response.'],
      pr_mode_local: [t.tip_pr_mode_local_title || '🏠 Proofread mode: Local Only', t.tip_pr_mode_local_body || '100% offline — uses local / LAN servers only.'],
      pr_mode_hybrid: [t.tip_pr_mode_hybrid_title || '⚡ Proofread mode: Hybrid', t.tip_pr_mode_hybrid_body || 'Runs local GPU and cloud engines in parallel.'],
      pr_mode_cloud: [t.tip_pr_mode_cloud_title || '☁️ Proofread mode: Cloud Only', t.tip_pr_mode_cloud_body || 'Uses cloud engines only — ideal without a local GPU.'],
      fix_dedupe: [t.tip_fix_dedupe_title || '🧹 Remove duplicate paragraphs', t.tip_fix_dedupe_body || 'Detects and removes adjacent repeated paragraphs.'],
      fix_toc: [t.tip_fix_toc_title || '📑 Fix bookmarks & TOC', t.tip_fix_toc_body || 'Validates bookmarks via PDFium and rebuilds clean TOC from H1/H2 if broken.'],
      fix_latex: [t.tip_fix_latex_title || '✨ Clean spurious $...$ quotes', t.tip_fix_latex_body || 'Converts broken LaTeX artifacts around quotes back to plain text.'],
      fix_img: [t.tip_fix_img_title || '🖼️ Clean images', t.tip_fix_img_body || 'Hides debug yellow filenames under illustrations in final PDF/EPUB.'],
      fix_hdr: [t.tip_fix_hdr_title || '✂️ Strip running headers & old TOC', t.tip_fix_hdr_body || 'Removes repeating page headers and duplicated printed Table of Contents.'],
      btn_rebuild: [t.tip_btn_rebuild_title || '🔧 Quick Rebuild (--rebuild)', t.tip_btn_rebuild_body || 'Restores HTML chunks from backup/, applies selected filters, and rebuilds PDF/EPUB with zero AI tokens.'],
      custom_cover: [t.tip_custom_cover_title || '🖼️ Custom book cover (page 1)', t.tip_custom_cover_body || 'Pick a PNG/JPG/WEBP image to replace the cover or add one if the book has none.\nWorks in First Translation, AI Proofread, and Quick Rebuild (--rebuild).'],
      rebuild_backup: [t.tip_rebuild_backup_title || '📦 Backup folder for Quick Rebuild', t.tip_rebuild_backup_body || 'Optional: manually select an older or renamed backup folder containing *_chunk_*.html files.\nLeave on Auto to search backup/ automatically.'],
      swap_cover_now: [t.tip_swap_cover_title || '⚡ Swap Cover Only (2 sec · NO AI)', t.tip_swap_cover_body || 'Instantly replaces page 1 of the selected PDF (and matching EPUB in the same folder) with a full-page A4 cover.\nCheck "From p. 1" to prepend as a new page 1 instead of replacing page 1.'],
      rebuild_heal: [t.tip_rebuild_heal_title || '🔁 Translate & repair chunks (--rebuild)', t.tip_rebuild_heal_body || 'In one run: translates chunks missing from the backup and lets the Quality Gate (stage 4.5) repair critical chunks with AI, then builds the book.\nUses the engines and profile of the selected mode. OFF = assembly only, no AI.'],
      rebuild_toc_ai: [t.tip_rebuild_toc_ai_title || '🧠 Translate TOC with AI (--rebuild)', t.tip_rebuild_toc_ai_body || 'Optional for Quick Rebuild: translates ONLY the original PDF/EPUB bookmark titles via AI (~3 sec), without touching or re-translating the book text.'],
      pr_add_cloud: [t.btn_pr_add_engine || '➕ Add Cloud AI', t.tip_pr_add_cloud || 'Adds a new cloud proofreading engine and opens its configuration.'],
      pr_add_local: [t.btn_pr_add_local || '🏠 + Local AI', t.tip_pr_add_local || 'Adds your local LM Studio / LAN engine to proofreading.'],
      pr_import: [t.btn_pr_import_engines || '📥 Copy from AI Engine', t.tip_pr_import || 'Copies active Local and Cloud engines from the AI Engine tab.'],
      pr_check_all: [t.btn_pr_check_all || '🔄 Check all', t.tip_check_status || 'Checks live connection to all proofreading engines.'],
      pr_info: ['🎓 ' + (t.tab_proofread || 'Proofread'), t.pr_only_desc || 'Proofread an already translated PDF or EPUB without translating it again. Exports clean PR_* files (HTML + PDF + EPUB 3).'],
      pr_gpu_parallel: ['🖥️ GPU Parallel', t.chk_pr_only_parallel || 'Runs Docling and Local AI simultaneously — recommended for strong GPUs only.'],
      pr_load_gloss: [t.btn_pr_load_glossary || '📂 Load glossary', t.tip_pr_load_gloss || 'Load a saved .txt or .json glossary file for proofreading.'],
      pr_apply_gloss: [t.btn_apply_glossary || '🔧 Apply to HTML', t.tip_pr_apply_gloss || 'Applies Human Edit (column 3) replacements directly into backup HTML chunks and resets their proofreading flag.'],
      pr_gloss_box: [t.pr_gloss_title || '📖 Glossary for Proofreading', t.tip_pr_gloss_box || 'Active glossary terms and Human Edit overrides (column 3) passed to the AI Teacher.'],
      pr_sub_repair: [t.tip_pr_sub_repair_title || '🔧 Mode A: Repair without AI (--rebuild)', t.tip_pr_sub_repair_body || 'Fast offline rebuild from backup/ (0 AI tokens).\n• Book has bookmarks → keep all 5 filters ON\n• Printed TOC, no bookmarks → turn ON 🧠 AI Translate TOC\n• No TOC at all → Fix TOC builds bookmarks from H1/H2\n• Updated glossary terms → click 🔧 HTML then Rebuild'],
      pr_sub_ai: [t.tip_pr_sub_ai_title || '🎓 Mode B: AI Proofread (Language Teacher)', t.tip_pr_sub_ai_body || 'Full literary & stylistic editing by the AI Teacher (#4).\nUses glossary\\rules.txt, prompt_template.txt, and 4-col glossary (inflects terms naturally, updates column 4 dynamically).'],
      pr_scenarios_btn: [t.tip_pr_scenarios_title || '🧭 Book scenarios cheat-sheet', t.tip_pr_scenarios_body || 'Click to see exact settings for each book type (with bookmarks, printed TOC only, no TOC, glossary re-apply).'],
      term_guardian: [t.tip_term_guardian_title || '🛡️ Terminology Guardian (Local Gemma)', t.tip_term_guardian_body || 'Before sending a chunk to the cloud (e.g. DeepSeek), your local Gemma scans it for new specialized terms (e.g. Ojas, Kundalini), shows an alert, adds them to glossary.json (col. 4) and passes them forward.'],
      dyn_gloss_ai: [t.tip_dyn_gloss_ai_title || '✨ Dynamic AI Terminology', t.tip_dyn_gloss_ai_body || 'Allows the AI Teacher (#4) to append newly standardized terms to column 4 of glossary.json live (never overwrites Human Edit in column 3).'],
      gl_sub_terms: [t.gl_sub_terms || '📋 4-Column Glossary', t.tip_gl_sub_terms || '1. Original | 2. Base Translation | 3. Human Edit (priority!) | 4. AI Teacher / Gemma Guardian.'],
      gl_sub_rules: [t.gl_sub_rules || '📜 Rules (rules.txt)', t.tip_gl_sub_rules || 'Reusable style & term rules stored in glossary\\ — Hot-Reloaded before every chunk (applies to #3 Draft & #4 AI Teacher).'],
      gl_sub_prompt: [t.gl_sub_prompt || '🎓 Teacher Prompt', t.tip_gl_sub_prompt || 'Customizable prompt_template.txt for #4 AI Teacher — guides proofreading angle & tone (Hot-Reloaded live).'],
      gl_sub_versions: [t.gl_sub_versions || '🗄️ SQLite Version History', t.tip_gl_sub_versions || 'Tracks which glossary/rules hash was used for every chunk so you know which chapters need re-processing.'],
      new_profile: [t.tip_new_profile_title || '➕ New thematic profile', t.tip_new_profile_body || 'Creates a subfolder in glossary\\ with its own rules.txt, prompt_template.txt, and glossary.json for books on similar topics.'],
      save_hot_reload: [t.tip_save_hot_reload_title || '💾 Save with Hot-Reload', t.tip_save_hot_reload_body || 'Saves immediately to disk. If translation is running or paused, the next chunk picks up changes automatically!'],
      open_glossary_dir: [t.tip_open_glossary_dir_title || '📂 Open glossary\\ folder', t.tip_open_glossary_dir_body || 'Opens the reusable glossary\\ templates folder in Explorer (you can also edit files in Notepad!).'],
      pr_profile_mini: [t.tip_pr_profile_mini_title || '📜 Active glossary\\ profile', t.tip_pr_profile_mini_body || 'Select which reusable rules.txt & prompt_template.txt profile the AI Teacher uses for this book.'],
      typo_btn: [t.tip_typo_title || '🔤 Book Font & Chapter Style', t.tip_typo_body || 'Choose font family, body text size, chapter heading size, bold, and underline (applies to PDF & EPUB 3).'],
      img_cap: [t.tip_img_cap_title || '🖼️ AI Image Captioning (Vision)', t.tip_img_cap_body || 'Generates short captions ONLY for images that have no original author caption and no embedded text. Existing captions stay 1:1 untouched.'],
      vision_audit: [t.tip_vision_audit_title || '👁️ Vision Audit of the book', t.tip_vision_audit_body || 'Before translation a vision model inspects the book pages: detects cover, TOC, formulas, tables, scans and illustrations, builds homogeneous ranges and autonomously activates/extinguishes pipeline tools per stage.'],
      vision_audit_ctrl: [
        t.tip_vision_ctrl_title || '🤖 AUTO / 🎛️ MANUAL — Vision Audit tool control',
        t.tip_vision_ctrl_body || '🤖 AUTO (default): Vision Audit autonomously activates needed tools (e.g. direct Vision+LaTeX when ≥50% pages have formulas) and extinguishes unneeded ones — zero popups.\n🎛️ MANUAL: opens the tool matrix window and lets you toggle tools ON/OFF yourself (before start or per stage in Book Plan).'
      ],
      ui_scale: [
        t.tip_ui_scale_title || '🔍 Program UI Scale',
        t.tip_ui_scale_body || 'Auto: scales the entire interface smoothly when the window is not maximized so no option hides off-screen.\n85%–110%: fixed zoom level (Ctrl + / Ctrl - / Ctrl 0).'
      ],
      img_ocr_rapid: [t.tip_rapidocr_title || '🔤 RapidOCR — text on illustrations', t.tip_rapidocr_body || 'Local OCR finds the exact position of every label (0 tokens); the AI model only translates the list of labels. Only letter pixels are replaced; an illustration is translated only as a whole. Requires: pip install rapidocr_onnxruntime. Turning it on turns AIOCR off.'],
      img_ocr_ai: [t.tip_aiocr_title || '🤖 AIOCR — text on illustrations (built-in)', t.tip_aiocr_body || 'Built-in AIOCR engine detects, translates (with the glossary), and replaces text on diagrams and charts. Requires a vision model (e.g. LM Studio); on error the original image is kept. Turning it on turns RapidOCR off.'],
      queue_manager: [_qL('tip_title'), _qL('tip_body')],
    };
    const item = map[key];
    return item ? { title: item[0], body: item[1] } : null;
  }

  let _TT_TIMER = null;
  let _TT_TARGET = null;

  function _hideHudTooltip() {
    clearTimeout(_TT_TIMER);
    _TT_TARGET = null;
    const tip = document.getElementById('hud-tooltip');
    if (tip) tip.classList.remove('visible');
  }

  function _showHudTooltip(el) {
    const tip = document.getElementById('hud-tooltip');
    const data = getTooltipData(el);
    if (!tip || !data || (!data.title && !data.body)) return;
    tip.querySelector('.tt-title').textContent = data.title;
    tip.querySelector('.tt-title').style.display = data.title ? 'block' : 'none';
    tip.querySelector('.tt-body').textContent = data.body;
    tip.classList.remove('pos-top', 'pos-bottom');
    tip.style.left = '-9999px';
    tip.style.top = '-9999px';
    tip.classList.add('visible');

    const r = el.getBoundingClientRect();
    const tr = tip.getBoundingClientRect();
    const pad = 10;
    let placeTop = (r.top - tr.height - 12) >= 8;
    let top = placeTop ? (r.top - tr.height - 10) : (r.bottom + 10);
    let left = r.left + (r.width / 2) - (tr.width / 2);
    left = Math.max(pad, Math.min(window.innerWidth - tr.width - pad, left));

    tip.style.left = `${Math.round(left)}px`;
    tip.style.top = `${Math.round(top)}px`;
    tip.classList.add(placeTop ? 'pos-top' : 'pos-bottom');

    const arrow = tip.querySelector('.tt-arrow');
    const arrowLeft = Math.max(14, Math.min(tr.width - 22, (r.left + r.width / 2) - left - 4.5));
    arrow.style.left = `${Math.round(arrowLeft)}px`;
  }

  function initHudTooltips() {
    document.addEventListener('pointerover', e => {
      const target = e.target?.closest?.('[data-tip-key], [data-tip-title]');
      if (!target) return;
      if (_TT_TARGET === target) return;
      _TT_TARGET = target;
      clearTimeout(_TT_TIMER);
      _TT_TIMER = setTimeout(() => {
        if (_TT_TARGET === target) _showHudTooltip(target);
      }, 120);
    });
    document.addEventListener('pointerout', e => {
      if (!_TT_TARGET) return;
      const related = e.relatedTarget?.closest?.('[data-tip-key], [data-tip-title]');
      if (related !== _TT_TARGET) _hideHudTooltip();
    });
    document.addEventListener('pointerdown', _hideHudTooltip);
  }

  const PRESET_OPTIONS = [
    { key: "gemini", label: "Google Gemini (Free Flash / Pro)", model: "gemini-3.6-flash", url: "https://generativelanguage.googleapis.com/v1beta/openai", suggestions: ["gemini-3.6-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-4-neon"] },
    { key: "openrouter", label: "OpenRouter (Free :free / Multi)", model: "openrouter/free", url: "https://openrouter.ai/api/v1", suggestions: ["openrouter/free", "nvidia/nemotron-3-super-120b-a12b:free", "google/gemma-4-27b-it:free"] },
    { key: "groq", label: "Groq (Free / Ultra-Fast)", model: "openai/gpt-oss-120b", url: "https://api.groq.com/openai/v1", suggestions: ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.8-27b"] },
    { key: "cohere", label: "Cohere — Command A (Free)", model: "command-a-03-2025", url: "https://api.cohere.ai/compatibility/v1", suggestions: ["command-a-03-2025", "command-r-plus-08-2024"] },
    { key: "mistral", label: "Mistral AI — Small / Medium", model: "mistral-small-latest", url: "https://api.mistral.ai/v1", suggestions: ["mistral-small-latest", "mistral-medium-latest", "open-mistral-nemo"] },
    { key: "nvidia", label: "NVIDIA NIM (Free Dev API)", model: "mistralai/mistral-large-4", url: "https://integrate.api.nvidia.com/v1", suggestions: ["mistralai/mistral-large-4", "moonshotai/kimi-k3.1-pro", "deepseek-ai/deepseek-v4-flash"] },
    { key: "deepseek", label: "DeepSeek API (Low-cost · ½ price off-peak)", model: "deepseek-flash", url: "https://api.deepseek.com/v1", suggestions: ["deepseek-flash", "deepseek-v4-pro", "deepseek-chat", "deepseek-reasoner"] },
    { key: "cerebras", label: "Cerebras (Ultra-Fast)", model: "gpt-oss-120b", url: "https://api.cerebras.ai/v1", suggestions: ["gpt-oss-120b", "qwen-3.8-27b"] },
    { key: "zai", label: "Z.ai — GLM Flash (Free)", model: "glm-4.5-flash", url: "https://api.z.ai/api/paas/v4", suggestions: ["glm-4.5-flash", "glm-4.7-flash"] },
    { key: "google_translate", label: "Google Translate (Free / No API key)", model: "google-translate", url: "https://translate.googleapis.com/translate_a/single", suggestions: ["google-translate"] },
    { key: "custom", label: "Custom / Local LAN API", model: null, url: null, suggestions: [] }
  ];

  function getVerifiedForUrl(url) {
    const clean = (url || "").trim().replace(/\/+$/, "");
    const entry = VERIFIED_PROVIDERS[clean];
    return (entry && Array.isArray(entry.models)) ? entry.models : [];
  }

  // v1.8.1: chmurka nad polem „Preset” — ceny i godziny szczytu wybranego dostawcy (DeepSeek: liczone na żywo)
  function deepseekPeakInfo() {
    const d = new Date();
    const hh = h => {
      const x = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), d.getUTCDate(), h, 0));
      return String(x.getHours()).padStart(2, '0') + ':00';
    };
    const ranges = `${hh(1)}–${hh(4)}, ${hh(6)}–${hh(10)}`;
    const wd = d.getUTCDay();
    const uh = d.getUTCHours() + d.getUTCMinutes() / 60;
    const peak = wd >= 1 && wd <= 5 && ((uh >= 1 && uh < 4) || (uh >= 6 && uh < 10));
    return { ranges, peak };
  }
  function presetTooltipData(el) {
    const t = STATE.i18n || {};
    const isPL = String(STATE.lang || 'pl').toLowerCase().startsWith('pl');
    const pk = (el && el.value) || '';
    if (pk === 'deepseek') {
      const info = deepseekPeakInfo();
      const now = info.peak
        ? (t.tip_preset_now_peak || (isPL ? '🔴 SZCZYT (2× drożej)' : '🔴 PEAK (2× price)'))
        : (t.tip_preset_now_offpeak || (isPL ? '🟢 POZA SZCZYTEM (½ ceny — najtaniej!)' : '🟢 OFF-PEAK (½ price — cheapest!)'));
      if (isPL) {
        return {
          title: '💰 DeepSeek — cennik, godziny szczytu i role modeli',
          body:
            `Godziny szczytu (Pn–Pt, Twój czas): ${info.ranges} (2× drożej)\n` +
            `Teraz: ${now}\n\n` +
            `⚡ deepseek-flash (1M, Vision ✅ eksp., domyślnie thinking — wyłączany w trybie ⚡):\n` +
            `  • Najlepszy do: szybkie tłumaczenia, drafty, audyt Vision\n` +
            `  • Wej. (cache miss): $0.15 poza szczytem / $0.30 szczyt\n` +
            `  • Wej. (cache hit):  $0.003 poza szczytem / $0.006 szczyt\n` +
            `  • Wyjście:           $0.60 poza szczytem / $1.20 szczyt\n` +
            `  • Książka ~200 str.: ${info.peak ? 'TERAZ ~$0.18 | poza szczytem ~$0.09' : 'TERAZ ~$0.09 | w szczycie ~$0.18'}\n\n` +
            `🎓 deepseek-v4-pro (1M, Vision ❌):\n` +
            `  • Najlepszy do: korekta literacka, złożone instrukcje, glosariusz\n` +
            `  • Wej. (miss/hit):   $0.66/$0.022 poza szczytem · $1.32/$0.044 szczyt\n` +
            `  • Wyjście:           $1.98 poza szczytem / $3.96 szczyt\n` +
            `  • Korekta ~200 str.: ${info.peak ? 'TERAZ ~$0.58 | poza szczytem ~$0.29' : 'TERAZ ~$0.29 | w szczycie ~$0.58'}`
        };
      }
      return {
        title: t.tip_preset_deepseek_title || '💰 DeepSeek — peak hours, prices & roles',
        body:
          `Peak (Mon–Fri, your time): ${info.ranges} (2× price)\n` +
          `Now: ${now}\n\n` +
          `⚡ deepseek-flash (1M, Vision ✅ exp., fast drafts & audit):\n` +
          `  • Off-peak / Peak per 1M: in $0.15/$0.30 (cache $0.003/$0.006), out $0.60/$1.20\n` +
          `  • ~200p book: ${info.peak ? 'NOW ~$0.18 | off-peak ~$0.09' : 'NOW ~$0.09 | peak ~$0.18'}\n\n` +
          `🎓 deepseek-v4-pro (1M, Vision ❌, literary proofreading & glossary):\n` +
          `  • Off-peak / Peak per 1M: in $0.66/$1.32 (cache $0.022/$0.044), out $1.98/$3.96\n` +
          `  • ~200p proofread: ${info.peak ? 'NOW ~$0.58 | off-peak ~$0.29' : 'NOW ~$0.29 | peak ~$0.58'}`
      };
    }
    if (pk === 'gemini') {
      return {
        title: t.tip_preset_gemini_title || (isPL ? '💰 Google Gemini — darmowa pula i cennik (24/7)' : '💰 Google Gemini — Free Tier & prices (24/7)'),
        body: isPL
          ? 'Godziny pracy: 24/7 (stałe stawki, brak godzin szczytu).\n' +
            '🆓 Darmowe limity (Free Tier): $0.00 do wyczerpania dziennej puli AI Studio (Vision ✅ — świetny do Audytu Vision i wzorów).\n' +
            '💳 Płatne API (poza pulą Free): gemini-3.6-flash $0.75 / $3.75 za 1M tokenów (do 31.12.2026, potem $1.50 / $7.50).'
          : (t.tip_preset_gemini_body || '24/7 flat pricing (no peak hours).\n🆓 Free Tier: $0.00 within daily AI Studio quota (Vision ✅).\n💳 Paid: gemini-3.6-flash $0.75 / $3.75 per 1M tokens until 31.12.2026, then $1.50 / $7.50.')
      };
    }
    if (pk === 'google_translate') {
      return {
        title: isPL ? '🆓 Google Translate — 100% darmowe szkice (24/7)' : '🆓 Google Translate — 100% free drafts (24/7)',
        body: isPL
          ? 'Teraz: 🆓 korzystasz z darmowych limitów ($0.00, bez klucza API).\nGodziny pracy: 24/7, bez godzin szczytu.\nNajlepsze w Hybrydzie jako szkic (#3) + korekta AI przez DeepSeek / lokalny model. Rezerwa Google Cloud Translation: 500 tys. zn./mies. gratis.'
          : 'Now: 🆓 free limits ($0.00, no API key required), 24/7.\nBest in Hybrid mode as Draft (#3) + AI Proofreading. Optional Google Cloud Translation fallback gives 500k chars/month free.'
      };
    }
    if (pk === 'openrouter') {
      return {
        title: isPL ? '🆓 OpenRouter — darmowe modele :free (24/7)' : '🆓 OpenRouter — free :free models (24/7)',
        body: isPL
          ? 'Teraz: 🆓 modele z dopiskiem „:free” korzystają z darmowych limitów ($0.00).\nGodziny pracy: 24/7 (limity RPM/dzienne, brak godzin szczytu).\nUwaga: modele bez „:free” są rozliczane z salda OpenRouter.'
          : 'Now: 🆓 models tagged “:free” use free daily limits ($0.00), 24/7 (no peak hours).\nModels without “:free” bill your OpenRouter balance.'
      };
    }
    if (pk === 'groq') {
      return {
        title: isPL ? '🆓 Groq — darmowy plan Ultra-Fast (24/7)' : '🆓 Groq — Free Tier Ultra-Fast (24/7)',
        body: isPL
          ? 'Teraz: 🆓 korzystasz z darmowych limitów Free Tier ($0.00).\nGodziny pracy: 24/7, brak godzin szczytu, bardzo duża szybkość.\nUwaga: limity tokenów/min (TPM) i dzienne — świetny jako szybki zapas.'
          : 'Now: 🆓 Free Tier ($0.00), 24/7 flat (no peak hours), ultra-fast inference with TPM/daily limits.'
      };
    }
    if (pk === 'cerebras') {
      return {
        title: isPL ? '🆓 Cerebras — darmowy plan Ultra-Fast (24/7)' : '🆓 Cerebras — Free Tier Ultra-Fast (24/7)',
        body: isPL
          ? 'Teraz: 🆓 korzystasz z darmowych limitów Free Tier ($0.00).\nGodziny pracy: 24/7, brak godzin szczytu, błyskawiczne generowanie.'
          : 'Now: 🆓 Free Tier ($0.00), 24/7 (no peak hours), ultra-fast generation.'
      };
    }
    if (pk === 'cohere') {
      return {
        title: isPL ? '🆓 Cohere — darmowy klucz Trial (24/7)' : '🆓 Cohere — Free Trial key (24/7)',
        body: isPL
          ? 'Teraz: 🆓 darmowy klucz Trial ($0.00, miesięczny limit wywołań).\nGodziny pracy: 24/7, bez godzin szczytu · Vision ❌ (tylko tekst).'
          : 'Now: 🆓 Free Trial key ($0.00, monthly quota), 24/7, text-only (Vision ❌).'
      };
    }
    if (pk === 'mistral') {
      return {
        title: isPL ? '💰 Mistral AI — darmowy Experiment / tanie API (24/7)' : '💰 Mistral AI — Free Experiment / low-cost API (24/7)',
        body: isPL
          ? 'Godziny pracy: 24/7 (stałe stawki, brak godzin szczytu).\n🆓 Plan Experiment: $0.00 w darmowych limitach.\n💳 Płatne API: mistral-small ok. $0.10 / $0.30 za 1M tokenów.'
          : '24/7 flat pricing (no peak hours).\n🆓 Experiment plan: $0.00 within free limits.\n💳 Paid: mistral-small ~$0.10 / $0.30 per 1M tokens.'
      };
    }
    if (pk === 'nvidia') {
      return {
        title: isPL ? '🆓 NVIDIA NIM — darmowe Dev API (24/7)' : '🆓 NVIDIA NIM — Free Dev API (24/7)',
        body: isPL
          ? 'Teraz: 🆓 korzystasz z darmowego Dev API / kredytów ($0.00).\nGodziny pracy: 24/7, brak godzin szczytu, limit RPM.'
          : 'Now: 🆓 Free Dev API / credits ($0.00), 24/7 (no peak hours), RPM limits apply.'
      };
    }
    if (pk === 'zai') {
      return {
        title: isPL ? '🆓 Z.ai (GLM Flash) — darmowe modele Flash (24/7)' : '🆓 Z.ai (GLM Flash) — Free Flash models (24/7)',
        body: isPL
          ? 'Teraz: 🆓 korzystasz z darmowych limitów modeli GLM Flash ($0.00).\nGodziny pracy: 24/7, bez godzin szczytu · Vision ❌ (tekst).'
          : 'Now: 🆓 Free GLM Flash limits ($0.00), 24/7, text-only (Vision ❌).'
      };
    }
    if (pk === 'custom') {
      return {
        title: isPL ? '🏠 Lokalny GPU / Custom LAN — $0.00 API (24/7)' : '🏠 Local GPU / Custom LAN — $0.00 API (24/7)',
        body: isPL
          ? 'Teraz: 🆓 100% lokalnie ($0.00 kosztów API, 24/7 bez limitów i godzin szczytu).\nDla modeli Vision (np. Gemma 4) działa też lokalny Audyt Vision i odczyt wzorów.'
          : 'Now: 🆓 100% local ($0.00 API cost, 24/7 unlimited). Vision-capable local models (e.g. Gemma 4) also support Vision Audit.'
      };
    }
    return { title: t.tip_preset_title || 'Provider preset',
             body: t.tip_preset_body || 'Pick an AI provider — the address and model fill in automatically.' };
  }

  function populatePresetSelects() {
    ['expert-preset', 'expert2-preset', 'c1-preset', 'c2-preset', 'c3-preset', 'local-pr-preset', 'hybrid-pr-preset', 'cloud-pr-preset'].forEach(id => {
      const sel = document.getElementById(id);
      if (!sel) return;
      const cur = sel.value;
      sel.innerHTML = "";
      PRESET_OPTIONS.forEach(opt => {
        const o = document.createElement('option');
        o.value = opt.key;
        o.textContent = opt.label;
        sel.appendChild(o);
      });
      if (cur) sel.value = cur;
    });
    document.querySelectorAll('select[id$="-preset"]').forEach(s => s.setAttribute('data-tip-key', 'preset'));
  }

  function providerHasKey(pk) {
    const k = PROVIDER_KEYS[pk] ?? (pk === 'gemini' ? (PROVIDER_KEYS['gemini_flash'] || PROVIDER_KEYS['gemini_4_neon']) : undefined);
    return !!(k && String(k).trim() && String(k).trim() !== 'free');
  }
  function remoteModelsFor(presetKey, dlId) {
    const mode = DL_MODE[dlId];
    if (!mode) return [];   // Lokalny / Custom LAN — nigdy nie dokładamy modeli z chmury
    return (REMOTE_MODELS.models || []).filter(m => m.provider === presetKey && (mode === 'any' || (m.modes || []).includes(mode)));
  }
  function renderDatalist(dlId, models, verifiedList = [], remoteList = []) {
    const dl = document.getElementById(dlId);
    if (!dl) return;
    dl.innerHTML = "";
    const seen = new Set();
    const t = STATE.i18n || {};
    (remoteList || []).forEach(m => {
      const s = String(m.id || "").trim();
      if (!s || seen.has(s)) return;
      seen.add(s);
      const opt = document.createElement('option');
      opt.value = s;
      const keyMark = providerHasKey(m.provider) ? (t.models_key_ok || '🔑 key set') : (t.models_key_missing || '🔒 no API key');
      const extra = [m.rpm_hint, m.note].filter(Boolean).join(' · ');
      opt.label = `🆕 ${m.name || s} — ${keyMark}${extra ? ' · ' + extra : ''}`;
      opt.title = extra;
      dl.appendChild(opt);
    });
    (verifiedList || []).forEach(m => {
      const s = String(m || "").trim();
      if (!s || seen.has(s)) return;
      seen.add(s);
      const opt = document.createElement('option');
      opt.value = s;
      opt.label = `✅ ${s} (verified free)`;
      dl.appendChild(opt);
    });
    (models || []).forEach(m => {
      const s = String(m || "").trim();
      if (!s || seen.has(s)) return;
      seen.add(s);
      const opt = document.createElement('option');
      opt.value = s;
      dl.appendChild(opt);
    });
  }

  function refreshDatalistForPreset(presetKey, dlId, overrideUrl = "") {
    const found = PRESET_OPTIONS.find(p => p.key === presetKey);
    const urlToUse = overrideUrl || (found && found.url ? found.url : "");
    const verified = getVerifiedForUrl(urlToUse);
    const cached = PROVIDER_MODELS_CACHE[presetKey] || [];
    const customM = PROVIDER_CUSTOM_MODELS[presetKey] ? [PROVIDER_CUSTOM_MODELS[presetKey]] : [];
    const base = (found && found.suggestions) ? found.suggestions : [];
    // v1.7.9: modele wygasłe w models.json znikają z podpowiedzi — ale NIGDY model wpisany/wybrany przez użytkownika
    const expired = new Set((REMOTE_MODELS.expired || []).filter(k => k.startsWith(presetKey + ':')).map(k => k.slice(presetKey.length + 1)));
    const inputEl = document.querySelector(`input[list="${dlId}"]`);
    const current = inputEl ? (inputEl.value || '').trim() : '';
    const keep = m => !expired.has(String(m || '').trim()) || String(m || '').trim() === current;
    renderDatalist(dlId, [...customM, ...cached.filter(keep), ...base.filter(keep)], verified, remoteModelsFor(presetKey, dlId));
  }
  function refreshAllModelDatalists() {
    [['expert-preset', 'expert-api-url', 'dl-exp1'], ['expert2-preset', 'expert2-api-url', 'dl-exp2'], ['hybrid-pr-preset', 'hybrid-pr-url', 'dl-hpr'],
     ['c1-preset', 'c1-url', 'dl-c1'], ['c2-preset', 'c2-url', 'dl-c2'], ['c3-preset', 'c3-url', 'dl-c3'], ['cloud-pr-preset', 'cloud-pr-url', 'dl-cpr']]
      .forEach(([selId, urlId, dlId]) => {
        const sel = document.getElementById(selId), urlEl = document.getElementById(urlId);
        if (sel && sel.value) refreshDatalistForPreset(sel.value, dlId, urlEl ? urlEl.value : '');
      });
  }
  async function syncFreeModels() {
    const t = STATE.i18n || {};
    const titleEl = document.getElementById('modal-title');
    const bodyEl = document.getElementById('modal-body');
    titleEl.textContent = t.models_title || '🆕 Free models';
    bodyEl.textContent = t.models_checking || '⏳ Downloading the list of free models…';
    document.getElementById('modal').classList.add('open');
    let res = null;
    try { res = await pywebview.api.sync_free_models(); } catch (e) { res = { ok: false, code: 'network' }; }
    if (res && res.cache) REMOTE_MODELS = res.cache;
    refreshAllModelDatalists();
    const nm = k => { const m = (REMOTE_MODELS.models || []).find(x => `${x.provider}:${x.id}` === k); return m ? `${m.name} (${m.provider})` : k.replace(':', ' → '); };
    if (!res || !res.ok) {
      const err = (res && res.code === 'format') ? (t.models_err_format || '⚠️ The models list has an invalid format. Nothing was changed.')
                                                 : (t.models_err_network || '🌐 Could not download the list. The saved (offline) list is still used.');
      bodyEl.textContent = err;
      return;
    }
    const lines = [];
    lines.push((t.models_summary || '✅ Lists updated. Added: {ADDED} · Expired removed: {EXPIRED} · List date: {DATE}')
      .replace('{ADDED}', (res.added || []).length).replace('{EXPIRED}', (res.expired || []).length).replace('{DATE}', res.updated_at || '—'));
    if ((res.added || []).length) { lines.push(''); lines.push(t.models_added_hdr || '🆕 New:'); res.added.forEach(k => lines.push('  • ' + nm(k))); }
    if ((res.expired || []).length) { lines.push(''); lines.push(t.models_expired_hdr || '⌛ Expired (removed from suggestions):'); res.expired.forEach(k => lines.push('  • ' + k.replace(':', ' → '))); }
    lines.push(''); lines.push(t.models_note || 'Your currently selected models and Custom / Local models were not changed.');
    bodyEl.textContent = lines.join('\n');
  }

  function applyPreset(tag, selId, modelId, urlId, keyId, dlId) {
    const key = document.getElementById(selId).value;
    const found = PRESET_OPTIONS.find(p => p.key === key);
    if (found && found.url) {
      document.getElementById(urlId).value = found.url;
      const rememberedModel = PROVIDER_CUSTOM_MODELS[key];
      const verified = getVerifiedForUrl(found.url);
      document.getElementById(modelId).value = rememberedModel || verified[0] || found.model || '';
    }
    if (keyId) {
      const keyEl = document.getElementById(keyId);
      if (key === 'google_translate') {
        keyEl.value = 'free';
      } else {
        const rememberedKey = PROVIDER_KEYS[key]
          ?? (key === 'gemini' ? (PROVIDER_KEYS['gemini_flash'] || PROVIDER_KEYS['gemini_4_neon']) : undefined);
        if (rememberedKey !== undefined) keyEl.value = rememberedKey;
      }
    }
    if (dlId) refreshDatalistForPreset(key, dlId, document.getElementById(urlId).value);
    if (tag === 'pronly') checkPrOnlyStatus();
    else checkEngineStatuses();
  }

  async function onModelChanged(selId, modelId) {
    const presetKey = selId ? document.getElementById(selId).value : 'local';
    const val = (document.getElementById(modelId).value || '').trim();
    if (presetKey && presetKey !== 'google_translate' && val) {
      PROVIDER_CUSTOM_MODELS[presetKey] = val;
      await pywebview.api.save_provider_model(presetKey, val);
    }
    if (selId === 'pr-only-preset') checkPrOnlyStatus();
    else checkEngineStatuses();
  }

  async function onApiKeyChanged(selId, keyId) {
    const presetKey = document.getElementById(selId).value;
    const val = (document.getElementById(keyId).value || '').trim();
    if (presetKey && presetKey !== 'google_translate') {
      PROVIDER_KEYS[presetKey] = val;
      await pywebview.api.save_provider_key(presetKey, val);
    }
    if (selId === 'pr-only-preset') checkPrOnlyStatus();
    else checkEngineStatuses();
  }

  async function fetchModelsFor(statusKey, selId, modelId, urlId, keyId, dlId, isLocal, btnEl) {
    const presetKey = selId ? document.getElementById(selId).value : 'local';
    const url = (document.getElementById(urlId).value || '').trim();
    const apiKey = (document.getElementById(keyId).value || '').trim();
    if (btnEl) btnEl.disabled = true;
    LAST_STATUSES[statusKey] = { checking: true };
    renderStatusStrip();
    try {
      const res = await pywebview.api.fetch_models(url, apiKey, presetKey, !!isLocal);
      if (res && res.ok && Array.isArray(res.models) && res.models.length > 0) {
        PROVIDER_MODELS_CACHE[presetKey] = res.models;
        renderDatalist(dlId, res.models, getVerifiedForUrl(url));
        const curModel = (document.getElementById(modelId).value || '').trim();
        if (!curModel) document.getElementById(modelId).value = res.models[0];
        LAST_STATUSES[statusKey] = { ok: true, detail: `pobrano ${res.models.length} modeli` };
        appendLog(`🔄 [${presetKey}] Pobrano ${res.models.length} modeli z API (kliknij pole Model, aby wybrać z listy).\n`);
      } else {
        const det = (res && res.detail) ? res.detail : 'brak listy modeli';
        LAST_STATUSES[statusKey] = { ok: false, detail: det };
        appendLog(`⚠️ [${presetKey}] Nie udało się pobrać modeli: ${det}\n`);
      }
    } finally {
      if (btnEl) btnEl.disabled = false;
      renderStatusStrip();
    }
  }

  // v1.7.9c: darmowy GT zablokowany (429), ale jest klucz Cloud Translation → żółta kontrolka zamiast czerwonej
  function _applyGctBackupStatus() {
    const t = STATE.i18n || {};
    const st = LAST_STATUSES['h_gt'];
    const key = (document.getElementById('gct-api-key')?.value || '').trim();
    if (!st || st.checking) return;
    if (st.warn && !key) { delete st.warn; st.detail = st.raw_detail || st.detail; return; }
    if (st.ok || !key) return;
    const det = `${st.detail || ''} ${st.raw_error || ''}`;
    if (!/429|too many/i.test(det) && !st.warn) return;
    st.raw_detail = st.raw_detail || st.detail;
    st.warn = true;
    st.detail = t.gct_status_backup || 'blocked (429) → backup: Google Cloud Translation ✓';
  }

  // v1.7.9c: Google Cloud Translation — test klucza i licznik zużycia
  async function refreshGctUsage() {
    const t = STATE.i18n || {};
    const el = document.getElementById('gct-usage');
    if (!el) return;
    const key = (document.getElementById('gct-api-key')?.value || '').trim();
    const lim = parseInt(document.getElementById('gct-month-limit')?.value || '0', 10) || 0;
    try {
      const r = await pywebview.api.get_gcloud_translate_usage();
      const used = (r && r.chars) || 0;
      const fmt = n => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
      const head = key ? (t.gct_status_on || '✅ Key set — used only when free Google Translate is blocked (429).') : (t.gct_status_off || '⚪ No key — on a Google Translate block the draft goes to the local model.');
      el.textContent = `${head} ${(t.gct_usage || 'This month:')} ${fmt(used)} / ${fmt(lim)}`;
    } catch (e) { /* GUI bez API */ }
  }

  // v1.7.9c: zapis klucza i limitu od razu (wcześniej dopiero przy starcie — klucz ginął po restarcie okna)
  async function saveGctSettings() {
    const key = (document.getElementById('gct-api-key')?.value || '').trim();
    const lim = parseInt(document.getElementById('gct-month-limit')?.value || '480000', 10) || 0;
    try { await pywebview.api.save_gct_settings(key, lim); } catch (e) { /* GUI bez API */ }
  }

  async function testGcloudTranslate(btnEl) {
    await saveGctSettings();
    const key = (document.getElementById('gct-api-key')?.value || '').trim();
    if (btnEl) btnEl.disabled = true;
    try {
      const res = await pywebview.api.test_gcloud_translate(key);
      if (res && res.ok) appendLog(`⚡ Google Cloud Translation: ✅ ${res.detail}\n`);
      else appendLog(`⚡ Google Cloud Translation: ❌ ${(res && res.detail) || 'error'}\n`);
    } finally {
      if (btnEl) btnEl.disabled = false;
      refreshGctUsage();
    }
  }

  async function testEngineFor(statusKey, modelId, urlId, keyId, isLocal, btnEl) {
    const url = (document.getElementById(urlId).value || '').trim();
    const apiKey = (document.getElementById(keyId).value || '').trim();
    const model = (document.getElementById(modelId).value || '').trim();
    if (btnEl) btnEl.disabled = true;
    LAST_STATUSES[statusKey] = { checking: true };
    renderStatusStrip();
    try {
      const res = await pywebview.api.test_engine(url, apiKey, model, !!isLocal);
      if (res) {
        LAST_STATUSES[statusKey] = res;
        if (res.ok) {
          if (!isLocal && Array.isArray(res.verified_models) && res.verified_models.length) {
            const cleanU = url.replace(/\/+$/, '');
            if (!VERIFIED_PROVIDERS[cleanU]) VERIFIED_PROVIDERS[cleanU] = { name: cleanU, models: [] };
            VERIFIED_PROVIDERS[cleanU].models = res.verified_models;
          }
          appendLog(`⚡ Test [${model || url}]: ✅ ${res.detail}\n`);
        } else {
          appendLog(`⚡ Test [${model || url}]: ❌ ${res.detail}${res.raw_error ? ' | ' + res.raw_error : ''}\n`);
        }
      }
    } finally {
      if (btnEl) btnEl.disabled = false;
      renderStatusStrip();
    }
  }

  function syncPresetFor(selId, modelId, urlId, dlId) {
    const m = (document.getElementById(modelId).value || '').trim();
    const curUrl = (document.getElementById(urlId).value || '').trim();
    const u = curUrl.replace(/\/+$/, '').toLowerCase();
    let found = PRESET_OPTIONS.find(p => p.url && p.url.replace(/\/+$/, '').toLowerCase() === u && p.model === m);
    if (!found) {
      found = PRESET_OPTIONS.find(p => p.url && p.url.replace(/\/+$/, '').toLowerCase() === u);
    }
    const pKey = found ? found.key : 'custom';
    document.getElementById(selId).value = pKey;
    if (dlId) refreshDatalistForPreset(pKey, dlId, curUrl);
  }

  function toggleExpert2UI() {
    const on = document.getElementById('use-expert2').checked;
    document.getElementById('hybrid-exp2-card').style.display = on ? 'flex' : 'none';
    updateProofreadPanels();
  }

  function onHybridRolesChanged() {
    updateProofreadPanels();
  }

  function updateProofreadPanels() {
    const mode = document.getElementById('ai-mode').value;

    const lPrOn = document.getElementById('local-pr-enabled').checked;
    const lPrSrc = document.getElementById('local-pr-source').value;
    document.getElementById('local-pr-body').style.display = lPrOn ? 'flex' : 'none';
    const lCustom = lPrOn && (lPrSrc === 'lan' || lPrSrc === 'cloud');
    document.getElementById('local-pr-custom-fields').style.display = lCustom ? 'flex' : 'none';
    document.getElementById('row-lpr-preset').style.display = (lPrSrc === 'cloud') ? 'grid' : 'none';
    document.getElementById('pill-lpr').style.display = lCustom ? 'inline-flex' : 'none';
    document.getElementById('btn-led-local-pr').style.display = (mode === 'local' && lCustom) ? 'inline-block' : 'none';

    const hPrOn = document.getElementById('hybrid-pr-enabled').checked;
    const hPrSrc = document.getElementById('hybrid-pr-source').value;
    const hDraft = document.getElementById('hybrid-draft-engine').value;
    const exp2On = document.getElementById('use-expert2').checked;
    document.getElementById('hybrid-pr-body').style.display = hPrOn ? 'flex' : 'none';
    const hCustom = hPrOn && hPrSrc === 'custom';
    document.getElementById('hybrid-pr-custom-fields').style.display = hCustom ? 'flex' : 'none';
    document.getElementById('pill-hpr').style.display = hCustom ? 'inline-flex' : 'none';
    document.getElementById('pill-h-gt').style.display = (hDraft === 'google_translate') ? 'inline-flex' : 'none';
    const gctBox = document.getElementById('gct-box');
    if (gctBox && mode !== 'local') {
      if (GCT_HOME && gctBox.parentNode !== GCT_HOME) GCT_HOME.appendChild(gctBox);
      gctBox.style.display = (hDraft === 'google_translate') ? 'flex' : 'none';
    }
    updateLocalGtPanel();
    document.getElementById('btn-led-hybrid-3').style.display = (mode === 'hybrid' && exp2On) ? 'inline-block' : 'none';
    document.getElementById('btn-led-hybrid-4').style.display = (mode === 'hybrid' && (hDraft === 'google_translate' || hCustom)) ? 'inline-block' : 'none';

    const cPrOn = document.getElementById('cloud-pr-enabled').checked;
    const cPrSrc = document.getElementById('cloud-pr-source').value;
    document.getElementById('cloud-pr-body').style.display = cPrOn ? 'flex' : 'none';
    const cCustom = cPrOn && cPrSrc === 'custom';
    document.getElementById('cloud-pr-custom-fields').style.display = cCustom ? 'flex' : 'none';
    document.getElementById('pill-cpr').style.display = cCustom ? 'inline-flex' : 'none';
    document.getElementById('btn-led-cloud-pr').style.display = (mode === 'cloud' && cCustom) ? 'inline-block' : 'none';

    renderStatusStrip();
    checkEngineStatuses();
  }

  function setAiMode(mode) {
    if (!['local', 'hybrid', 'cloud'].includes(mode)) mode = 'hybrid';
    document.getElementById('ai-mode').value = mode;
    ['local', 'hybrid', 'cloud'].forEach(m => {
      const btn = document.getElementById('mode-' + m);
      if (btn) btn.classList.toggle('active', m === mode);
    });
    document.getElementById('local-engine-box').style.display = (mode === 'cloud') ? 'none' : 'flex';
    document.getElementById('row-local-parallel').style.display = (mode === 'local') ? 'flex' : 'none';
    document.getElementById('row-local-gt').style.display = (mode === 'local') ? 'flex' : 'none';
    document.getElementById('local-pr-card').style.display = (mode === 'local') ? 'flex' : 'none';
    document.getElementById('hybrid-tasks-card').style.display = (mode === 'hybrid') ? 'flex' : 'none';
    document.getElementById('hybrid-right-box').style.display = (mode === 'hybrid') ? 'flex' : 'none';
    document.getElementById('cloud-left-box').style.display = (mode === 'cloud') ? 'flex' : 'none';
    document.getElementById('cloud-right-box').style.display = (mode === 'cloud') ? 'flex' : 'none';
    document.getElementById('cloud-hint').style.display = (mode === 'cloud') ? 'block' : 'none';
    updateLocalCardTitle();
    updateProofreadPanels();
  }

  // v1.7.9u: profile EKO / STANDARD / PREMIUM — osobno dla każdego trybu (Lokalny / Hybrydowy / Chmura)
  const PROFILE_ICONS = { eco: '🌱', std: '⚖️', premium: '💎' };
  function _profileText(mode, p) {
    const t = STATE.i18n || {};
    const names = { eco: t.prof_eco || '🌱 ECO', std: t.prof_std || '⚖️ STANDARD', premium: t.prof_premium || '💎 PREMIUM' };
    const desc = {
      eco: t['prof_eco_' + mode] || t.prof_eco_desc || 'Fewer AI calls, waits for free engines.',
      std: t.prof_std_desc || 'Your current settings, nothing changed.',
      premium: t['prof_premium_' + mode] || t.prof_premium_desc || 'Extra repair pass, no waiting.',
    };
    return [names[p], desc[p]];
  }
  function getModeProfile(mode) {
    const p = (STATE.mode_profiles || {})[mode];
    return ['eco', 'std', 'premium'].includes(p) ? p : 'std';
  }
  function renderProfileButtons() {
    ['local', 'hybrid', 'cloud'].forEach(m => {
      const p = getModeProfile(m);
      const ico = document.getElementById('prof-ico-' + m);
      if (ico) ico.textContent = PROFILE_ICONS[p];
      const b = document.getElementById('prof-btn-' + m);
      if (b) { b.classList.toggle('p-eco', p === 'eco'); b.classList.toggle('p-premium', p === 'premium'); }
    });
  }
  function toggleProfileMenu(mode, ev) {
    if (ev) ev.stopPropagation();
    const menu = document.getElementById('prof-menu-' + mode);
    if (!menu) return;
    const wasOpen = menu.classList.contains('open');
    document.querySelectorAll('.prof-menu.open').forEach(x => x.classList.remove('open'));
    if (wasOpen) return;
    const cur = getModeProfile(mode);
    menu.innerHTML = '';
    ['eco', 'std', 'premium'].forEach(p => {
      const [name, desc] = _profileText(mode, p);
      const o = document.createElement('button');
      o.type = 'button';
      o.className = 'prof-opt' + (p === cur ? ' sel' : '');
      o.innerHTML = '<b></b><small></small>';
      o.querySelector('b').textContent = name;
      o.querySelector('small').textContent = desc;
      o.onclick = (e) => { e.stopPropagation(); setModeProfile(mode, p); menu.classList.remove('open', 'open-up'); };
      menu.appendChild(o);
    });
    menu.classList.remove('open-up');
    menu.classList.add('open');
    try {
      const panel = document.getElementById('panel-engine');
      const mRect = menu.getBoundingClientRect();
      const pRect = panel ? panel.getBoundingClientRect() : { bottom: window.innerHeight };
      const limitBottom = Math.min(window.innerHeight - 8, pRect.bottom - 4);
      if (mRect.bottom > limitBottom) menu.classList.add('open-up');
    } catch (e) {}
  }
  // v1.7.9w: Tylko lokalny + szkic Google Translate. Rezerwa GCT: EKO — nigdy, STANDARD — za zgodą, PREMIUM — tak (z powiadomieniem)
  let GCT_HOME = null;
  function updateLocalGtPanel() {
    const t = STATE.i18n || {};
    const mode = document.getElementById('ai-mode').value;
    const on = !!document.getElementById('local-gt-draft')?.checked;
    const body = document.getElementById('local-gt-body');
    if (!body) return;
    const gctBox = document.getElementById('gct-box');
    if (gctBox && !GCT_HOME) GCT_HOME = gctBox.parentNode;
    body.style.display = (mode === 'local' && on) ? 'flex' : 'none';
    const p = getModeProfile('local');
    document.getElementById('row-local-gt-reserve').style.display = (p === 'std') ? 'flex' : 'none';
    const resOn = !!document.getElementById('local-gt-reserve')?.checked;
    const hint = document.getElementById('hint-local-gt');
    if (hint) {
      if (p === 'eco') hint.textContent = t.hint_local_gt_eco || '🌱 ECO: free Google Translate only — when it blocks, the local model drafts by itself (no paid backup).';
      else if (p === 'premium') hint.textContent = t.hint_local_gt_premium || '💎 PREMIUM: when free Google blocks, the draft uses the Google Cloud Translation backup (your key) — you will get a notification.';
      else hint.textContent = resOn ? (t.hint_local_gt_std_res || '⚖️ STANDARD: backup allowed — used only after free Google blocks, up to your monthly limit.') : (t.hint_local_gt_std || '⚖️ STANDARD: free Google Translate only. Tick above to allow the paid backup.');
    }
    const useGct = mode === 'local' && on && (p === 'premium' || (p === 'std' && resOn));
    if (gctBox && mode === 'local') {
      const slot = document.getElementById('local-gct-slot');
      if (useGct && slot && gctBox.parentNode !== slot) slot.appendChild(gctBox);
      gctBox.style.display = useGct ? 'flex' : 'none';
      if (useGct) { try { refreshGctUsage(); } catch (e) {} }
    }
  }

  // v1.7.9w: powiadomienie w chmurce (np. szkic przeszedł na płatną rezerwę Google Cloud Translation)
  function showToast(text, kind) {
    let box = document.getElementById('toast-box');
    if (!box) {
      box = document.createElement('div');
      box.id = 'toast-box';
      box.style.cssText = 'position:fixed; right:18px; bottom:18px; z-index:99999; display:flex; flex-direction:column; gap:8px; max-width:380px;';
      document.body.appendChild(box);
    }
    const el = document.createElement('div');
    const col = kind === 'warn' ? '#f59e0b' : '#38bdf8';
    el.style.cssText = `background:#071a2e; border:1px solid ${col}; color:#e2e8f0; border-radius:12px; padding:10px 14px; font-size:12.5px; box-shadow:0 8px 24px rgba(0,0,0,0.55); cursor:pointer;`;
    el.textContent = text;
    el.onclick = () => el.remove();
    box.appendChild(el);
    setTimeout(() => { try { el.remove(); } catch (e) {} }, 15000);
  }

  function setModeProfile(mode, p) {
    STATE.mode_profiles = Object.assign({ local: 'std', hybrid: 'std', cloud: 'std' }, STATE.mode_profiles || {});
    STATE.mode_profiles[mode] = p;
    renderProfileButtons();
    updateLocalGtPanel();
    try { pywebview.api.save_mode_profiles(STATE.mode_profiles); } catch (e) {}
  }
  document.addEventListener('click', () => document.querySelectorAll('.prof-menu.open').forEach(x => x.classList.remove('open')));

  function updateLocalCardTitle() {
    const el = document.getElementById('lbl-local-card-title');
    if (!el) return;
    const mode = document.getElementById('ai-mode').value;
    const t = STATE.i18n || {};
    if (mode === 'local') {
      el.textContent = t.local_card_title_local || '🏠 1. Local Engine (#1 TOC, #2 Glossary, #3 Draft)';
    } else {
      el.textContent = t.local_card_title_hybrid || '🏠 1. Local Engine (LM Studio / LAN)';
    }
  }

  function _ledClass(st) {
    if (!st) return '';
    if (st.checking) return 'busy';
    if (st.warn) return 'warn';
    return st.ok ? 'ok' : 'err';
  }

  function _statusText(st) {
    const t = STATE.i18n || {};
    if (!st) return t.status_unchecked || 'Unchecked';
    if (st.checking) return t.status_checking || 'Checking...';
    if (st.warn) return st.detail || (t.gct_status_backup || 'blocked (429) → backup: Google Cloud Translation ✓');
    const base = st.ok ? (t.status_ok || 'Connected') : (t.status_err || 'Error');
    return st.detail ? `${base} (${st.detail})` : base;
  }

  function renderStatusStrip() {
    const mode = document.getElementById('ai-mode').value;
    const exp2On = document.getElementById('use-expert2').checked;
    const hDraft = document.getElementById('hybrid-draft-engine').value;
    const lPrCustom = document.getElementById('local-pr-enabled').checked && ['lan', 'cloud'].includes(document.getElementById('local-pr-source').value);
    const hPrCustom = document.getElementById('hybrid-pr-enabled').checked && document.getElementById('hybrid-pr-source').value === 'custom';
    const cPrCustom = document.getElementById('cloud-pr-enabled').checked && document.getElementById('cloud-pr-source').value === 'custom';
    const box = document.getElementById('status-items-box');
    const t = STATE.i18n || {};
    const items = [];

    const addItem = (label, key) => {
      const st = LAST_STATUSES[key];
      items.push(`<span class="status-pill"><span class="led ${_ledClass(st)}"></span>${label}: ${_statusText(st)}</span>`);
    };

    const stLocal = t.lbl_st_local || 'Local';
    const stCloud1 = t.lbl_st_cloud1 || 'Cloud #1';
    const stCloud2 = t.lbl_st_cloud2 || 'Cloud #2';
    const stTeacher = t.lbl_st_teacher || '🎓 Teacher';

    if (mode === 'local') {
      addItem(stLocal, 'local');
      if (document.getElementById('local-gt-draft').checked) addItem('GT', 'h_gt');
      if (lPrCustom) addItem(stTeacher, 'lpr');
    } else if (mode === 'hybrid') {
      addItem(stLocal, 'local');
      addItem(stCloud1, 'exp1');
      if (exp2On) addItem(stCloud2, 'exp2');
      if (hDraft === 'google_translate') addItem('GT', 'h_gt');
      if (hPrCustom) addItem(stTeacher, 'hpr');
    } else {
      addItem(t.slot_1 || '1', 'c1');
      addItem(t.slot_2 || '2', 'c2');
      addItem(t.slot_3 || '3', 'c3');
      if (cPrCustom) addItem(stTeacher, 'cpr');
    }
    if (box) box.innerHTML = items.join('');

    const setLed = (id, key) => {
      const el = document.getElementById(id);
      if (el) el.className = 'led ' + _ledClass(LAST_STATUSES[key]);
    };
    setLed('btn-led-local', 'local');
    setLed('btn-led-local-pr', 'lpr');
    setLed('led-local-card', 'local');
    setLed('led-lpr', 'lpr');
    setLed('btn-led-hybrid-1', 'local');
    setLed('btn-led-hybrid-2', 'exp1');
    setLed('btn-led-hybrid-3', 'exp2');
    setLed('btn-led-hybrid-4', hPrCustom ? 'hpr' : 'h_gt');
    setLed('led-h-exp1', 'exp1');
    setLed('led-h-exp2', 'exp2');
    setLed('led-h-gt', 'h_gt');
    setLed('led-hpr', 'hpr');
    setLed('btn-led-cloud-1', 'c1');
    setLed('btn-led-cloud-2', 'c2');
    setLed('btn-led-cloud-3', 'c3');
    setLed('btn-led-cloud-pr', 'cpr');
    setLed('led-c1', 'c1');
    setLed('led-c2', 'c2');
    setLed('led-c3', 'c3');
    setLed('led-cpr', 'cpr');
    setLed('led-pronly', 'pronly');

    const setTxt = (id, key) => {
      const el = document.getElementById(id);
      if (el) el.textContent = _statusText(LAST_STATUSES[key]);
    };
    setTxt('txt-local-card', 'local');
    setTxt('txt-lpr', 'lpr');
    setTxt('txt-h-exp1', 'exp1');
    setTxt('txt-h-exp2', 'exp2');
    setTxt('txt-h-gt', 'h_gt');
    setTxt('txt-hpr', 'hpr');
    setTxt('txt-c1', 'c1');
    setTxt('txt-c2', 'c2');
    setTxt('txt-c3', 'c3');
    setTxt('txt-cpr', 'cpr');
    renderHexCards();
  }

  async function checkEngineStatuses() {
    const mode = document.getElementById('ai-mode').value;
    const exp2On = document.getElementById('use-expert2').checked;
    const hDraft = document.getElementById('hybrid-draft-engine').value;
    const lPrSrc = document.getElementById('local-pr-source').value;
    const lPrCustom = document.getElementById('local-pr-enabled').checked && ['lan', 'cloud'].includes(lPrSrc);
    const hPrCustom = document.getElementById('hybrid-pr-enabled').checked && document.getElementById('hybrid-pr-source').value === 'custom';
    const cPrCustom = document.getElementById('cloud-pr-enabled').checked && document.getElementById('cloud-pr-source').value === 'custom';
    const targets = [];

    if (mode === 'local' || mode === 'hybrid') {
      targets.push({ key: 'local', url: document.getElementById('api-url').value, api_key: document.getElementById('api-key').value, model_id: document.getElementById('model-id').value, is_local: true });
    }
    if (mode === 'local' && document.getElementById('local-gt-draft').checked) {
      targets.push({ key: 'h_gt', url: 'https://translate.googleapis.com/translate_a/single', api_key: 'free', model_id: 'google-translate', is_local: false });
    }
    if (mode === 'local' && lPrCustom) {
      targets.push({ key: 'lpr', url: document.getElementById('local-pr-url').value, api_key: document.getElementById('local-pr-key').value, model_id: document.getElementById('local-pr-model').value, is_local: lPrSrc === 'lan' });
    }
    if (mode === 'hybrid') {
      targets.push({ key: 'exp1', url: document.getElementById('expert-api-url').value, api_key: document.getElementById('expert-api-key').value, model_id: document.getElementById('expert-model-id').value, is_local: false });
      if (exp2On) {
        targets.push({ key: 'exp2', url: document.getElementById('expert2-api-url').value, api_key: document.getElementById('expert2-api-key').value, model_id: document.getElementById('expert2-model-id').value, is_local: false });
      }
      if (hDraft === 'google_translate') {
        targets.push({ key: 'h_gt', url: 'https://translate.googleapis.com/translate_a/single', api_key: 'free', model_id: 'google-translate', is_local: false });
      }
      if (hPrCustom) {
        targets.push({ key: 'hpr', url: document.getElementById('hybrid-pr-url').value, api_key: document.getElementById('hybrid-pr-key').value, model_id: document.getElementById('hybrid-pr-model').value, is_local: false });
      }
    }
    if (mode === 'cloud') {
      for (const n of [1, 2, 3]) {
        targets.push({ key: 'c' + n, url: document.getElementById(`c${n}-url`).value, api_key: document.getElementById(`c${n}-key`).value, model_id: document.getElementById(`c${n}-model`).value, is_local: false });
      }
      if (cPrCustom) {
        targets.push({ key: 'cpr', url: document.getElementById('cloud-pr-url').value, api_key: document.getElementById('cloud-pr-key').value, model_id: document.getElementById('cloud-pr-model').value, is_local: false });
      }
    }

    targets.forEach(item => { LAST_STATUSES[item.key] = { checking: true }; });
    renderStatusStrip();

    const results = await pywebview.api.check_engines(targets);
    if (results) {
      for (const [k, st] of Object.entries(results)) {
        LAST_STATUSES[k] = st;
      }
      _applyGctBackupStatus();
      renderStatusStrip();
    }
  }

  function setRecommendedCloudChunk() {
    const slider = document.getElementById('chunk-size');
    if (slider) { slider.value = 3; updateChunkLabel(); }
  }

  async function saveLogRetention() {
    const days = parseInt(document.getElementById('log-retention-days').value, 10);
    await pywebview.api.set_log_retention(isNaN(days) ? 7 : days);
  }
  async function clearLogFilesNow() {
    if (!confirm(STATE.i18n.confirm_clear_logs)) return;
    const res = await pywebview.api.clear_logs_now();
    if (res && res.ok) alert(STATE.i18n.msg_logs_cleared.replace("{count}", res.removed));
  }
  async function saveTranslateTitle() {
    await pywebview.api.set_translate_title(document.getElementById('translate-title').checked);
  }
  function switchTab(name) {
    for (const tab of ['engine', 'glossary', 'email', 'proofread', 'plan']) {
      const btn = document.getElementById('tab-btn-' + tab);
      const pnl = document.getElementById('panel-' + tab);
      if (btn) btn.classList.toggle('active', name === tab);
      if (pnl) pnl.classList.toggle('active', name === tab);
    }
    if (name === 'glossary') reloadGlossary();
    if (name === 'engine') checkEngineStatuses();
    if (name === 'proofread') updatePrOnlyPanel();
    if (name === 'plan') refreshBookPlan(true);
  }
  const FONT_PREVIEW_MAP = {
    georgia: ["'Georgia', serif", "'Segoe UI', Arial, sans-serif", "Georgia"],
    times: ["'Times New Roman', Times, serif", "'Times New Roman', Times, serif", "Times New Roman"],
    palatino: ["'Palatino Linotype', 'Book Antiqua', Palatino, serif", "'Palatino Linotype', 'Book Antiqua', Palatino, serif", "Palatino"],
    cambria: ["'Cambria', Georgia, serif", "'Calibri', 'Segoe UI', sans-serif", "Cambria"],
    segoe: ["'Segoe UI', Arial, sans-serif", "'Segoe UI', Arial, sans-serif", "Segoe UI"],
    arial: ["Arial, Helvetica, sans-serif", "Arial, Helvetica, sans-serif", "Arial"],
    verdana: ["Verdana, Geneva, sans-serif", "Verdana, Geneva, sans-serif", "Verdana"],
  };

  function openTypographyModal() {
    updateTypographyPreview(false);
    const m = document.getElementById('typo-modal');
    if (m) m.classList.add('open');
  }

  function closeTypographyModal() {
    const m = document.getElementById('typo-modal');
    if (m) m.classList.remove('open');
    updateTypographyPreview(true);
  }

  function resetTypographyDefaults() {
    document.getElementById('book-font-family').value = 'georgia';
    document.getElementById('book-font-size').value = '11.5';
    document.getElementById('book-heading-size').value = '15.0';
    document.getElementById('book-heading-bold').checked = true;
    document.getElementById('book-heading-underline').checked = false;
    updateTypographyPreview(true);
  }

  function updateTypographyPreview(persist = false) {
    const fam = document.getElementById('book-font-family')?.value || 'georgia';
    const bSz = parseFloat(document.getElementById('book-font-size')?.value || '11.5') || 11.5;
    const hSz = parseFloat(document.getElementById('book-heading-size')?.value || '15.0') || 15.0;
    const hBold = document.getElementById('book-heading-bold')?.checked !== false;
    const hUnder = !!document.getElementById('book-heading-underline')?.checked;

    const bValEl = document.getElementById('book-font-size-val');
    const hValEl = document.getElementById('book-heading-size-val');
    if (bValEl) bValEl.textContent = `${bSz.toFixed(1)} pt`;
    if (hValEl) hValEl.textContent = `${hSz.toFixed(1)} pt`;

    const [bodyCss, headCss, labelName] = FONT_PREVIEW_MAP[fam] || FONT_PREVIEW_MAP.georgia;
    const prevH = document.getElementById('typo-preview-h');
    const prevP = document.getElementById('typo-preview-p');
    if (prevH) {
      prevH.style.fontFamily = headCss;
      prevH.style.fontSize = `${hSz.toFixed(1)}pt`;
      prevH.style.fontWeight = hBold ? '700' : '600';
      prevH.style.borderBottom = hUnder ? '1.5px solid #2b4c7e' : 'none';
      prevH.style.paddingBottom = hUnder ? '3px' : '0';
    }
    if (prevP) {
      prevP.style.fontFamily = bodyCss;
      prevP.style.fontSize = `${bSz.toFixed(1)}pt`;
    }
    const infoEl = document.getElementById('lbl-settings-typo-info');
    if (infoEl) infoEl.textContent = `🔤 ${labelName} · ${bSz.toFixed(1)} pt / ${hSz.toFixed(1)} pt${hUnder ? ' · U' : ''}`;

    if (persist && window.pywebview && pywebview.api && pywebview.api.save_typography) {
      pywebview.api.save_typography({
        book_font_family: fam,
        book_font_size: bSz,
        book_heading_size: hSz,
        book_heading_bold: hBold,
        book_heading_underline: hUnder,
      });
    }
  }

  function toggleNotes() {
    const box = document.getElementById('notes-box');
    const btn = document.getElementById('notes-toggle');
    box.classList.toggle('collapsed');
    btn.textContent = box.classList.contains('collapsed') ? '◀' : '▶';
  }
  function updateChunkLabel() {
    const val = document.getElementById('chunk-size').value;
    const unit = (STATE.i18n && STATE.i18n.chunk_unit) ? STATE.i18n.chunk_unit : "p.";
    document.getElementById('chunk-val').textContent = `${val} ${unit}`;
  }

  function applyI18n(data) {
    STATE.i18n = data.i18n;
    STATE.gui_lang = data.gui_lang;
    const t = STATE.i18n;
    const setTxt = (id, val) => {
      const el = document.getElementById(id);
      if (el && val !== undefined) el.textContent = val;
    };

    setTxt('m-file', t.menu_file);
    setTxt('m-new', t.menu_new);
    setTxt('m-save', t.menu_save);
    setTxt('m-save-as', t.menu_save_as);
    setTxt('m-exit-file', t.menu_exit);
    setTxt('m-settings', t.menu_settings);
    setTxt('m-info', t.menu_info);
    setTxt('m-lang', (t.menu_language || "Language") + " 🌐");
    setTxt('m-support', t.menu_support);
    setTxt('m-version', t.menu_version);
    setTxt('m-guide', t.menu_guide);
    setTxt('m-manual', t.menu_manual || '📘 User Guide');
    setTxt('m-activation', t.menu_activation || '🔑 License activation');
    setTxt('m-sync-models', t.menu_sync_models || '🆕 Update free models');
    setTxt('m-check-updates', t.menu_check_updates || '🔄 Check for updates');
    setTxt('m-bug-report', t.menu_bug_report || '🐞 Report a bug');
    setTxt('m-security', t.menu_security);
    setTxt('m-license', t.menu_license);
    setTxt('m-about', t.menu_about_author);
    setTxt('m-kofi', t.menu_kofi);
    setTxt('m-tiktok', t.menu_tiktok);

    setTxt('settings-title', t.settings_title);
    setTxt('lbl-export-dir', t.lbl_export_dir);
    setTxt('btn-browse-export', t.btn_browse);
    setTxt('btn-clear-export', t.btn_clear_dir);
    setTxt('btn-open-export', t.btn_open_dir);
    const expInp = document.getElementById('export-dir-input');
    if (expInp && t.placeholder_export !== undefined) expInp.placeholder = t.placeholder_export;
    setTxt('hint-export', t.hint_export);
    setTxt('lbl-log-retention', t.lbl_log_retention);
    setTxt('opt-log-7', t.opt_log_7);
    setTxt('opt-log-14', t.opt_log_14);
    setTxt('opt-log-30', t.opt_log_30);
    setTxt('opt-log-0', t.opt_log_0);
    setTxt('btn-clear-logs-now', t.btn_clear_logs);
    setTxt('lbl-translate-title', t.chk_translate_title);
    setTxt('settings-close-btn', t.btn_close);

    setTxt('hdr-title', (t.header_title || t.app_title || "").toUpperCase());  // program name on top, brand below
    setTxt('hdr-sub', t.header_subtitle);
    setTxt('drop-text', t.drop_text);
    setTxt('tab-btn-engine', "⚙️ " + t.tab_engine);
    setTxt('tab-btn-glossary', "📖 " + t.tab_glossary);
    setTxt('tab-btn-email', "✉️ " + t.tab_email);
    setTxt('tab-btn-proofread', "🎓 " + (t.tab_proofread || "Proofread"));
    setTxt('tab-btn-plan', "🎬 " + (t.tab_plan || "Book plan"));
    setTxt('btn-plan-continue', t.plan_btn_continue || '▶️ Continue');
    setTxt('btn-plan-retry', t.plan_btn_retry || '🔁 Retry stage');
    setTxt('btn-plan-open-md', t.plan_btn_open || '📄 Open plan');
    setTxt('btn-plan-report', t.plan_btn_report || '📊 Report');
    { const rb = document.getElementById('btn-plan-refresh'); if (rb) rb.title = t.plan_btn_refresh || 'Refresh'; }
    if (!(PLAN_STATE.stages && PLAN_STATE.stages.length)) setTxt('plan-book-meta', t.plan_meta_empty || 'Choose a book or start a translation to see the Director’s stage plan.');
    try { renderPlanAutopilotButton(); } catch (e) {}
    setTxt('lbl-pr-only-lang', t.lbl_pr_only_lang);
    setTxt('lbl-pr-m-preset', t.lbl_preset);
    setTxt('lbl-pr-m-model', t.lbl_expert_model);
    setTxt('lbl-pr-m-url', t.lbl_expert_url);
    setTxt('lbl-pr-m-key', t.lbl_expert_key);
    setTxt('btn-pr-m-ok', t.btn_close || 'OK');
    setTxt('lbl-pr-only-card', t.lbl_pr_only_card);
    setTxt('lbl-pr-only-mode', t.lbl_pr_engine);
    setTxt('opt-pronly-cloud', t.opt_pronly_cloud);
    setTxt('opt-pronly-local', t.opt_pronly_local);
    setTxt('opt-pronly-both', t.opt_pronly_both);
    setTxt('opt-pronly-custom', t.opt_pronly_custom);
    setTxt('lbl-pronly-preset', t.lbl_preset);
    setTxt('lbl-pronly-model', t.lbl_expert_model);
    setTxt('lbl-pronly-url', t.lbl_expert_url);
    setTxt('lbl-pronly-key', t.lbl_expert_key);
    setTxt('lbl-pr-only-parallel', t.chk_pr_only_parallel);
    setTxt('hint-pr-only', t.hint_pr_only);
    setTxt('txt-start-pr-only', STATE.running ? t.btn_processing : (t.btn_start_pr_only || "START PROOFREADING"));
    const prKeyInp = document.getElementById('pr-only-key');
    if (prKeyInp && t.placeholder_expert_key !== undefined) prKeyInp.placeholder = t.placeholder_expert_key;
    setTxt('lbl-target', t.lbl_target_lang);
    setTxt('lbl-chunk', t.lbl_chunk_size);
    setTxt('lbl-pill-p1', t.pill_from_p1 || 'From p. 1');
    setTxt('lbl-pill-toc', t.pill_number_toc || 'TOC No.');
    setTxt('lbl-pill-sci', t.pill_sci || 'Science');
    setTxt('lbl-pill-reas', t.pill_no_think || 'No Think');
    setTxt('lbl-pill-imgcap', t.pill_img_cap || 'AI Captions');
    setTxt('lbl-pill-audit', t.pill_vision_audit || 'Vision Audit');
    setTxt('opt-scale-auto', t.ui_scale_auto || 'Auto');
    renderVisionAuditControlUI();
    setTxt('lbl-pill-rapidocr', t.pill_rapidocr || 'RapidOCR');
    setTxt('lbl-pill-aiocr', t.pill_aiocr || 'AIOCR');
    mdlTexts();
    setTxt('btn-open-aiocr', t.btn_open_aiocr || '🖼️ Translate images (AIOCR)');
    setTxt('btn-quickstart', t.btn_quickstart || '🚀 Quick Start (3-page sample)');
    setTxt('lbl-pr-pill-imgcap', t.pill_img_cap || 'AI Captions');
    setTxt('lbl-pr-pill-toc', t.pill_number_toc || 'TOC No.');
    setTxt('lbl-pr-pill-reas', t.pill_no_think || 'No Think');
    setTxt('lbl-pr-pill-gpu', t.pill_gpu_parallel || 'GPU ||');
    setTxt('btn-cfg-show-all', t.btn_cfg_show_all || '🎛️ All');
    setTxt('engine-cfg-close-btn', t.btn_close || 'OK');
    setTxt('lbl-creativity', t.lbl_creativity);
    setTxt('lbl-pr-creativity', t.lbl_creativity);
    syncAiTemperature(document.getElementById('ai-temperature')?.value || '0.2');
    setTxt('btn-add-glossary-row', t.btn_add_row);
    setTxt('btn-apply-glossary', t.btn_apply_glossary);
    setTxt('th-gl-orig', t.th_gl_orig);
    setTxt('th-gl-trans', t.th_gl_trans);
    setTxt('th-gl-human', t.th_gl_human);
    setTxt('th-gl-ai', t.th_gl_ai || '4. 🎓 AI Teacher / Gemma');
    setTxt('lbl-pr-sub-repair', t.pr_sub_repair || 'Repair (No AI)');
    setTxt('lbl-pr-sub-ai', t.pr_sub_ai || 'AI Proofread');
    setTxt('lbl-rep-pill-toc', t.pill_number_toc || 'TOC No.');
    setTxt('lbl-pr-scenarios', t.btn_pr_scenarios || 'Scenario?');
    setTxt('lbl-btn-typo', t.btn_text_style || 'Text style');
    setTxt('btn-settings-typo', t.btn_settings_typo || '🔤 Font & Chapter Style...');
    setTxt('typo-modal-title', t.typo_modal_title || '🔤 Font & Chapter Style (PDF / EPUB)');
    setTxt('lbl-typo-family', t.lbl_typo_family || 'Font family:');
    setTxt('opt-font-georgia', t.opt_font_georgia || 'Georgia (default — serif)');
    setTxt('opt-font-times', t.opt_font_times || 'Times New Roman (classic serif)');
    setTxt('opt-font-palatino', t.opt_font_palatino || 'Palatino / Book Antiqua (literary)');
    setTxt('opt-font-cambria', t.opt_font_cambria || 'Cambria (modern serif)');
    setTxt('opt-font-segoe', t.opt_font_segoe || 'Segoe UI (clean sans-serif)');
    setTxt('opt-font-arial', t.opt_font_arial || 'Arial / Helvetica (sans-serif)');
    setTxt('opt-font-verdana', t.opt_font_verdana || 'Verdana (high readability)');
    setTxt('lbl-typo-body-size', t.lbl_typo_body_size || 'Body text size:');
    setTxt('lbl-typo-head-size', t.lbl_typo_head_size || 'Chapter heading size:');
    setTxt('lbl-typo-bold', t.lbl_typo_bold || 'Bold chapter titles');
    setTxt('lbl-typo-underline', t.lbl_typo_underline || 'Underline chapter titles');
    setTxt('typo-preview-h', t.typo_preview_h || '4. CHAPTER 1 — Introduction');
    setTxt('typo-preview-p', t.typo_preview_p || 'Sample body paragraph in your exported PDF and EPUB 3 book.');
    setTxt('hint-typo-apply', t.hint_typo_apply);
    setTxt('btn-typo-reset', t.btn_typo_reset || '↺ Default');
    setTxt('btn-typo-ok', t.btn_close || 'OK');
    setTxt('lbl-pr-pill-dyn', t.pill_dyn_gloss || 'Dyn. Glossary');
    const scEl = document.getElementById('lbl-repair-scenario-hint');
    if (scEl && t.repair_scenario_hint_html) scEl.innerHTML = t.repair_scenario_hint_html;
    setTxt('gl-sub-btn-terms', t.gl_sub_terms || '📋 Terms (4 col.)');
    setTxt('gl-sub-btn-rules', t.gl_sub_rules || '📜 Rules (rules.txt)');
    setTxt('gl-sub-btn-prompt', t.gl_sub_prompt || '🎓 Teacher Prompt');
    setTxt('gl-sub-btn-versions', t.gl_sub_versions || '🗄️ Versions (SQLite)');
    setTxt('lbl-chk-guardian', t.chk_term_guardian || '🛡️ Guardian (Gemma)');
    setTxt('lbl-chk-dyn-ai', t.chk_dyn_gloss_ai || '✨ Dynamic AI');
    setTxt('lbl-gl-profile', t.lbl_gl_profile || 'Profile (glossary\\):');
    setTxt('btn-save-rules', t.btn_save_hot_reload || '💾 Save (Hot-Reload)');
    setTxt('btn-save-prompt', t.btn_save_hot_reload || '💾 Save (Hot-Reload)');
    setTxt('btn-reset-prompt', t.btn_reset_prompt || '↺ Default');
    setTxt('hint-rules-hotreload', t.hint_rules_hotreload);
    setTxt('hint-prompt-vars', t.hint_prompt_vars);
    setTxt('btn-check-outdated', t.btn_check_outdated || '🔍 Check outdated (SQLite)');
    setTxt('btn-reset-outdated', t.btn_reset_outdated || '🔄 Reset outdated');
    setTxt('hint-sqlite-versions', t.hint_sqlite_versions);
    setTxt('mode-local-txt', t.mode_local);
    setTxt('mode-hybrid-txt', t.mode_hybrid);
    setTxt('mode-cloud-txt', t.mode_cloud);
    setTxt('pr-mode-local-txt', t.mode_local);
    setTxt('pr-mode-hybrid-txt', t.mode_hybrid);
    setTxt('pr-mode-cloud-txt', t.mode_cloud);
    setTxt('lbl-fix-opts-title', t.fix_opts_title);
    setTxt('lbl-fix-dedupe', t.fix_dedupe);
    setTxt('lbl-fix-toc', t.fix_toc);
    setTxt('lbl-fix-latex', t.fix_latex);
    setTxt('lbl-fix-img', t.fix_img);
    setTxt('lbl-fix-hdr', t.fix_hdr);
    setTxt('lbl-rebuild-toc-ai', t.rebuild_toc_ai || 'AI Translate TOC');
    setTxt('lbl-rebuild-heal', t.rebuild_heal || 'Translate & repair chunks');
    setTxt('txt-start-rebuild', STATE.running ? t.btn_processing : (t.btn_start_rebuild || 'QUICK REBUILD (NO AI)'));
    const btnChkSt = document.getElementById('btn-check-status');
    if (btnChkSt) btnChkSt.textContent = '🔄';
    renderRoleLegend();

    const chEl = document.getElementById('cloud-hint-text');
    if (chEl && t.cloud_hint_html !== undefined) chEl.innerHTML = t.cloud_hint_html;
    setTxt('btn-cloud-3p', t.btn_set_3p);

    updateLocalCardTitle();
    setTxt('lbl-model', t.lbl_model);
    setTxt('lbl-url', t.lbl_api_url);
    setTxt('lbl-key', t.lbl_api_key);
    setTxt('lbl-local-parallel', t.chk_local_parallel);
    setTxt('lbl-local-gt', t.chk_local_gt);
    setTxt('lbl-local-gt-reserve', t.chk_local_gt_reserve);
    try { updateLocalGtPanel(); } catch (e) {}
    setTxt('hint-api', t.hint_api);

    setTxt('lbl-hybrid-tasks-title', t.hybrid_tasks_title);
    setTxt('lbl-hybrid-analysis', t.lbl_hybrid_analysis);
    setTxt('opt-ha-cloud', t.opt_ha_cloud);
    setTxt('opt-ha-local', t.opt_ha_local);
    setTxt('lbl-hybrid-draft', t.lbl_hybrid_draft);
    setTxt('opt-hd-gt', t.opt_hd_gt);
    setTxt('lbl-gct-title', t.lbl_gct_title);
    setTxt('lbl-gct-key', t.lbl_gct_key);
    setTxt('lbl-gct-limit', t.lbl_gct_limit);
    setTxt('hint-gct', t.hint_gct);
    setTxt('opt-hd-local', t.opt_hd_local);
    setTxt('opt-hd-cloud', t.opt_hd_cloud);

    setTxt('lbl-local-pr-title', t.local_pr_title);
    setTxt('lbl-local-pr-chk', t.chk_local_pr);
    setTxt('lbl-local-pr-src', t.lbl_pr_engine);
    setTxt('opt-lpr-same', t.opt_lpr_same);
    setTxt('opt-lpr-lan', t.opt_lpr_lan);
    setTxt('opt-lpr-cloud', t.opt_lpr_cloud);
    setTxt('hint-local-pr', t.hint_local_pr);

    setTxt('lbl-hybrid-pr-title', t.hybrid_pr_title);
    setTxt('lbl-hybrid-pr-chk', t.chk_hybrid_pr);
    setTxt('lbl-hybrid-pr-src', t.lbl_pr_editor);
    setTxt('opt-hpr-cloud', t.opt_hpr_cloud);
    setTxt('opt-hpr-local', t.opt_hpr_local);
    setTxt('opt-hpr-both', t.opt_hpr_both);
    setTxt('opt-hpr-custom', t.opt_hpr_custom);

    setTxt('lbl-hybrid-exp1-title', t.hybrid_expert1_title);
    setTxt('lbl-preset-h1', t.lbl_preset);
    setTxt('lbl-expert-model', t.lbl_expert_model);
    setTxt('lbl-expert-url', t.lbl_expert_url);
    setTxt('lbl-expert-key', t.lbl_expert_key);
    setTxt('lbl-chk-exp2', t.chk_use_expert2);
    setTxt('lbl-hybrid-exp2-title', t.hybrid_expert2_title);
    setTxt('lbl-preset-h2', t.lbl_preset);
    setTxt('lbl-exp2-model', t.lbl_expert_model);
    setTxt('lbl-exp2-url', t.lbl_expert_url);
    setTxt('lbl-exp2-key', t.lbl_expert_key);

    setTxt('lbl-cloud-header', t.cloud_section_title);
    setTxt('lbl-slot1-title', t.slot_1);
    setTxt('lbl-slot2-title', t.slot_2);
    setTxt('lbl-slot3-title', t.slot_3);

    setTxt('lbl-cloud-pr-col', t.cloud_pr_col_title);
    setTxt('lbl-cloud-pr-title', t.cloud_pr_title);
    setTxt('lbl-cloud-pr-chk', t.chk_cloud_pr);
    setTxt('lbl-cloud-pr-src', t.lbl_pr_editor);
    setTxt('opt-cpr-cascade', t.opt_cpr_cascade);
    setTxt('opt-cpr-slot2', t.opt_cpr_slot2);
    setTxt('opt-cpr-custom', t.opt_cpr_custom);
    setTxt('hint-cloud-pr', t.hint_cloud_pr);

    ['c1', 'c2', 'c3'].forEach(s => {
      setTxt(`lbl-preset-${s}`, t.lbl_preset);
      setTxt(`lbl-${s}-model`, t.lbl_expert_model);
      setTxt(`lbl-${s}-url`, t.lbl_expert_url);
      setTxt(`lbl-${s}-key`, t.lbl_expert_key);
    });
    ['lpr', 'hpr', 'cpr'].forEach(s => {
      setTxt(`lbl-${s}-preset`, t.lbl_preset);
      setTxt(`lbl-${s}-model`, t.lbl_expert_model);
      setTxt(`lbl-${s}-url`, t.lbl_expert_url);
      setTxt(`lbl-${s}-key`, t.lbl_expert_key);
    });

    ['expert-api-key', 'expert2-api-key', 'c1-key', 'c2-key', 'c3-key', 'local-pr-key', 'hybrid-pr-key', 'cloud-pr-key'].forEach(id => {
      const el = document.getElementById(id);
      if (el && t.placeholder_expert_key !== undefined) el.placeholder = t.placeholder_expert_key;
    });

    document.querySelectorAll('button[data-tip="fetch"]').forEach(b => {
      if (t.tip_fetch_models) b.title = t.tip_fetch_models;
    });
    document.querySelectorAll('button[data-tip="test"]').forEach(b => {
      if (t.tip_test_model) b.title = t.tip_test_model;
    });

    setTxt('lbl-chk-glossary', t.chk_use_glossary);
    setTxt('lbl-chk-auto-glossary', t.chk_auto_glossary);
    setTxt('btn-scan-glossary', t.btn_scan_glossary);
    setTxt('btn-save-glossary', t.btn_save_glossary);
    setTxt('btn-reload-glossary', t.btn_reload_glossary);
    setTxt('btn-import-glossary', t.btn_import_glossary);
    const glArea = document.getElementById('glossary-text');
    if (glArea && t.placeholder_glossary !== undefined) glArea.placeholder = t.placeholder_glossary;

    setTxt('lbl-chk-email', t.chk_send_email);
    setTxt('lbl-email', t.lbl_email);
    setTxt('lbl-pass', t.lbl_password);
    setTxt('hint-email', t.hint_email);
    setTxt('link-sec', t.link_security);

    setTxt('txt-start', STATE.running ? t.btn_processing : t.btn_start);
    setTxt('txt-stop', t.btn_stop);
    setTxt('txt-folder', t.btn_open_folder);
    setTxt('log-title', "📋 " + t.log_header);
    setTxt('notes-title', t.notes_title);
    setTxt('notes-content', t.notes_body);
    setTxt('footer-creator', t.footer_creator);
    setTxt('modal-close-btn', t.btn_close);
    const glViewBtn = document.getElementById('btn-toggle-glossary-view');
    if (glViewBtn) glViewBtn.textContent = GLOSSARY_RAW_MODE ? (t.btn_gl_view_table || '📋 3 col.') : (t.btn_gl_view_txt || '📝 .txt');

    syncOptionPills();
    renderPrEngines();
    renderStatusStrip();
    updateChunkLabel();
    updateFileLabel();
    updateCoverUI();
    updateRebuildBackupUI();
  }

  function refreshExportUI(path) {
    STATE.export_dir = path || "";
    document.getElementById('export-dir-input').value = STATE.export_dir;
    document.getElementById('btn-open-export').style.display = STATE.export_dir ? 'inline-block' : 'none';
  }
  function openSettingsModal() { refreshExportUI(STATE.export_dir); document.getElementById('settings-modal').classList.add('open'); }
  function closeSettingsModal() { document.getElementById('settings-modal').classList.remove('open'); }

  async function browseExportDir() { const c = await pywebview.api.browse_export_dir(); if (c) refreshExportUI(c); }
  async function clearExportDir() { await pywebview.api.clear_export_dir(); refreshExportUI(""); }
  async function openExportDir() { await pywebview.api.open_export_dir(); }

  async function newTranslation() {
    const lang = document.getElementById('target-lang').value || 'pl';
    const res = await pywebview.api.new_translation(lang);
    if (res && res.ok) {
      STATE.file_name = ""; updateFileLabel(); clearLogs(); setProgress(0, "0/0"); setQueueProgress(0, 0);
      STATE.cover_name = ""; STATE.cover_thumb = ""; updateCoverUI();
      STATE.rebuild_backup_name = ""; updateRebuildBackupUI();
      GLOSSARY_ENTRIES = [];
      renderGlossaryTable();
      document.getElementById('glossary-status').textContent = "";
    }
  }
  async function fileSave() {
    const res = await pywebview.api.save_results();
    if (!res || res.cancelled) return;
    if (res.export_dir !== undefined) refreshExportUI(res.export_dir);
    if (res.error) { alert(res.error); return; }
    alert(STATE.i18n.msg_saved.replace("{path}", res.path).replace("{files}", res.copied.join("\n")));
  }
  async function fileSaveAs() {
    const res = await pywebview.api.save_results_as();
    if (!res || res.cancelled) return;
    if (res.error) { alert(res.error); return; }
    alert(STATE.i18n.msg_saved.replace("{path}", res.path).replace("{files}", res.copied.join("\n")));
  }

  function getActiveGlossaryLang() {
    const prPanel = document.getElementById('panel-proofread');
    if (prPanel && prPanel.classList.contains('active')) {
      return document.getElementById('pr-only-lang')?.value || document.getElementById('target-lang').value || 'pl';
    }
    return document.getElementById('target-lang').value || 'pl';
  }

  function entriesToRawText(entries) {
    return (entries || [])
      .filter(e => {
        const o = (e.original || '').trim();
        const t = (e.translation || '').trim();
        const h = (e.human_edit || '').trim();
        const a = (e.ai_edit || '').trim();
        return (o.length >= 2 && (t || h || a)) || (t && (h || a));
      })
      .map(e => {
        const o = (e.original || '').trim();
        const t = (e.translation || '').trim();
        const h = (e.human_edit || '').trim();
        const a = (e.ai_edit || '').trim();
        const aiPart = a ? ` | AI: ${a}` : '';
        return h ? `${o} = ${t || a || h} => ${h}${aiPart}` : `${o} = ${t || a}${aiPart}`;
      })
      .join('\n');
  }

  function rawTextToEntries(text, prevEntries) {
    const prevByLow = {};
    (prevEntries || []).forEach(e => {
      if (e.original) prevByLow[e.original.trim().toLowerCase()] = e;
    });
    const out = [];
    String(text || '').split(/\r?\n/).forEach(line => {
      let s = line.trim();
      if (!s || s.startsWith('#') || !s.includes('=')) return;
      let aiEdit = '';
      if (s.includes('| AI:')) {
        const aiParts = s.split('| AI:');
        s = aiParts[0].trim();
        aiEdit = aiParts.slice(1).join('| AI:').trim();
      }
      const idx = s.indexOf('=');
      const orig = s.slice(0, idx).trim();
      const rest = s.slice(idx + 1).trim();
      let tr = rest, he = '';
      if (rest.includes('=>')) {
        const parts = rest.split('=>');
        tr = parts[0].trim();
        he = parts.slice(1).join('=>').trim();
      }
      if (!((orig.length >= 2 && (tr || he || aiEdit)) || (tr && (he || aiEdit)))) return;
      if (!he && orig && prevByLow[orig.toLowerCase()]) {
        const old = prevByLow[orig.toLowerCase()];
        const keptHe = (old.translation && tr !== old.translation) ? tr : (old.human_edit || '');
        out.push({ original: orig, translation: old.translation || tr, human_edit: keptHe, ai_edit: aiEdit || old.ai_edit || '' });
      } else {
        out.push({ original: orig, translation: tr, human_edit: he, ai_edit: aiEdit });
      }
    });
    return out;
  }

  function updatePrGlossaryBadge(fileLabel = '') {
    const el = document.getElementById('pr-glossary-info');
    if (!el) return;
    const total = GLOSSARY_ENTRIES.filter(e => (e.original || '').trim()).length;
    const humanCnt = GLOSSARY_ENTRIES.filter(e => (e.human_edit || '').trim()).length;
    const aiCnt = GLOSSARY_ENTRIES.filter(e => (e.ai_edit || '').trim()).length;
    const lbl = fileLabel || (document.getElementById('glossary-status')?.textContent || '');
    el.textContent = total > 0 ? `${total} · ✍️${humanCnt} · 🎓${aiCnt}` : '0';
    const pill = document.getElementById('pr-gloss-pill');
    if (pill && lbl) pill.setAttribute('data-tip-body', `${lbl}\nTerms: ${total} | Human Edit: ${humanCnt} | AI Teacher/Gemma: ${aiCnt}`);
  }

  function renderGlossaryTable() {
    const tbody = document.getElementById('glossary-tbody');
    if (!tbody) return;
    tbody.innerHTML = '';
    const rows = GLOSSARY_ENTRIES.length ? GLOSSARY_ENTRIES : [{ original: '', translation: '', human_edit: '', ai_edit: '' }];
    if (!GLOSSARY_ENTRIES.length) GLOSSARY_ENTRIES = rows;

    rows.forEach((item, idx) => {
      const tr = document.createElement('tr');
      if ((item.human_edit || '').trim()) tr.classList.add('row-human-edited');
      if ((item.ai_edit || '').trim()) tr.classList.add('row-ai-edited');

      const mkCell = (field, cls = '') => {
        const td = document.createElement('td');
        const inp = document.createElement('input');
        inp.type = 'text';
        if (cls) inp.className = cls;
        inp.value = item[field] || '';
        inp.oninput = () => {
          GLOSSARY_ENTRIES[idx][field] = inp.value;
          if (field === 'human_edit') {
            tr.classList.toggle('row-human-edited', !!inp.value.trim());
            updatePrGlossaryBadge();
          } else if (field === 'ai_edit') {
            tr.classList.toggle('row-ai-edited', !!inp.value.trim());
            updatePrGlossaryBadge();
          }
          document.getElementById('glossary-text').value = entriesToRawText(GLOSSARY_ENTRIES);
        };
        td.appendChild(inp);
        return td;
      };

      tr.appendChild(mkCell('original'));
      tr.appendChild(mkCell('translation'));
      tr.appendChild(mkCell('human_edit', 'inp-human'));
      tr.appendChild(mkCell('ai_edit', 'inp-ai'));

      const tdDel = document.createElement('td');
      tdDel.style.textAlign = 'center';
      const btnDel = document.createElement('button');
      btnDel.type = 'button';
      btnDel.className = 'btn-del-row';
      btnDel.textContent = '✕';
      btnDel.onclick = () => {
        GLOSSARY_ENTRIES.splice(idx, 1);
        document.getElementById('glossary-text').value = entriesToRawText(GLOSSARY_ENTRIES);
        renderGlossaryTable();
        updatePrGlossaryBadge();
      };
      tdDel.appendChild(btnDel);
      tr.appendChild(tdDel);
      tbody.appendChild(tr);
    });
    document.getElementById('glossary-text').value = entriesToRawText(GLOSSARY_ENTRIES);
    updatePrGlossaryBadge();
  }

  function addGlossaryRow() {
    if (GLOSSARY_RAW_MODE) toggleGlossaryView();
    GLOSSARY_ENTRIES.push({ original: '', translation: '', human_edit: '', ai_edit: '' });
    renderGlossaryTable();
    const wrap = document.getElementById('glossary-table-wrap');
    if (wrap) wrap.scrollTop = wrap.scrollHeight;
  }

  function toggleGlossaryView() {
    GLOSSARY_RAW_MODE = !GLOSSARY_RAW_MODE;
    const wrap = document.getElementById('glossary-table-wrap');
    const ta = document.getElementById('glossary-text');
    const btn = document.getElementById('btn-toggle-glossary-view');
    if (GLOSSARY_RAW_MODE) {
      ta.value = entriesToRawText(GLOSSARY_ENTRIES);
      wrap.style.display = 'none';
      ta.style.display = 'block';
      if (btn) btn.textContent = STATE.i18n.btn_gl_view_table || '📋 3 col.';
    } else {
      GLOSSARY_ENTRIES = rawTextToEntries(ta.value, GLOSSARY_ENTRIES);
      ta.style.display = 'none';
      wrap.style.display = 'block';
      if (btn) btn.textContent = STATE.i18n.btn_gl_view_txt || '📝 .txt';
      renderGlossaryTable();
    }
  }

  async function reloadGlossary(overrideLang = '') {
    const lang = overrideLang || getActiveGlossaryLang();
    const res = await pywebview.api.load_glossary(lang);
    if (res) {
      GLOSSARY_ENTRIES = Array.isArray(res.entries) ? res.entries : rawTextToEntries(res.text || '', []);
      renderGlossaryTable();
      document.getElementById('glossary-status').textContent = res.file_label || '';
      updatePrGlossaryBadge(res.file_label || '');
    }
  }

  async function saveGlossary(overrideLang = '') {
    if (GLOSSARY_RAW_MODE) {
      GLOSSARY_ENTRIES = rawTextToEntries(document.getElementById('glossary-text').value, GLOSSARY_ENTRIES);
    }
    const lang = overrideLang || getActiveGlossaryLang();
    const res = await pywebview.api.save_glossary_entries(GLOSSARY_ENTRIES, lang);
    if (res && res.error) { alert(res.error); return false; }
    const label = res.file_label || '';
    document.getElementById('glossary-status').textContent = STATE.i18n.glossary_saved + (label ? ` (${label})` : '');
    updatePrGlossaryBadge(label);
    return true;
  }

  async function importGlossaryFile() {
    const lang = getActiveGlossaryLang();
    const res = await pywebview.api.import_glossary_file(lang);
    if (res && Array.isArray(res.entries)) {
      GLOSSARY_ENTRIES = res.entries;
      renderGlossaryTable();
      const lbl = res.file_label || '';
      const humanCnt = GLOSSARY_ENTRIES.filter(e => (e.human_edit || '').trim()).length;
      document.getElementById('glossary-status').textContent = STATE.i18n.glossary_saved + (lbl ? ` (${lbl})` : '');
      updatePrGlossaryBadge(lbl);
      appendLog(`📖 Wczytano glosariusz: ${lbl} (${GLOSSARY_ENTRIES.length} pojęć, w tym ${humanCnt} w kolumnie 3 — Korekta człowieka).\n`);
    }
  }

  async function applyGlossaryToChunks() {
    const lang = getActiveGlossaryLang();
    const ok = await saveGlossary(lang);
    if (!ok) return;
    const res = await pywebview.api.apply_glossary_to_chunks(lang);
    if (res && res.error) alert(res.error);
  }

  function collectEnginePayload(targetLang) {
    const aiMode = document.getElementById('ai-mode').value;
    const hDraft = document.getElementById('hybrid-draft-engine').value;
    return {
      target_lang: targetLang,
      scientific_mode: document.getElementById('scientific-mode').checked,
      number_toc: document.getElementById('number-toc').checked,
      disable_reasoning: document.getElementById('disable-reasoning').checked,
      ai_temperature: parseFloat(document.getElementById('ai-temperature').value) || 0.0,
      fix_dedupe: document.getElementById('fix-dedupe')?.checked !== false,
      fix_toc: document.getElementById('fix-toc')?.checked !== false,
      fix_spurious_latex: document.getElementById('fix-spurious-latex')?.checked !== false,
      fix_hide_img_caps: document.getElementById('fix-hide-img-caps')?.checked !== false,
      fix_strip_headers: document.getElementById('fix-strip-headers')?.checked !== false,
      rebuild_translate_toc: !!document.getElementById('rebuild-translate-toc')?.checked,
      rebuild_heal: !!document.getElementById('rebuild-heal')?.checked,
      term_guardian: document.getElementById('term-guardian')?.checked !== false,
      dynamic_glossary_ai: document.getElementById('dynamic-glossary-ai')?.checked !== false,
      ai_image_captioning: document.getElementById('ai-image-captioning')?.checked !== false,
      vision_audit: document.getElementById('vision-audit')?.checked !== false,
      vision_audit_control: STATE.vision_audit_control || 'auto',
      ui_scale: STATE.ui_scale || 'auto',
      image_ocr_engine: currentImageOcr(),
      autopilot: STATE.autopilot !== false,
      glossary_profile: document.getElementById('glossary-profile')?.value || 'default',
      pr_tab_mode: STATE.pr_tab_mode || 'repair',
      book_font_family: document.getElementById('book-font-family')?.value || 'georgia',
      book_font_size: parseFloat(document.getElementById('book-font-size')?.value || '11.5') || 11.5,
      book_heading_size: parseFloat(document.getElementById('book-heading-size')?.value || '15.0') || 15.0,
      book_heading_bold: document.getElementById('book-heading-bold')?.checked !== false,
      book_heading_underline: !!document.getElementById('book-heading-underline')?.checked,
      glossary_entries: GLOSSARY_RAW_MODE ? rawTextToEntries(document.getElementById('glossary-text').value, GLOSSARY_ENTRIES) : GLOSSARY_ENTRIES,
      model_id: document.getElementById('model-id').value,
      api_url: document.getElementById('api-url').value,
      api_key: document.getElementById('api-key').value,
      ai_mode: aiMode,
      run_profile: getModeProfile(aiMode),
      mode_profiles: STATE.mode_profiles || {},
      use_expert: aiMode !== 'local',
      local_parallel_gpu: document.getElementById('local-parallel-gpu').checked,
      local_gt_draft: document.getElementById('local-gt-draft').checked,
      local_gt_reserve: document.getElementById('local-gt-reserve').checked,
      local_pr_enabled: document.getElementById('local-pr-enabled').checked,
      local_pr_source: document.getElementById('local-pr-source').value,
      local_pr_model: document.getElementById('local-pr-model').value,
      local_pr_url: document.getElementById('local-pr-url').value,
      local_pr_key: document.getElementById('local-pr-key').value,
      hybrid_analysis_engine: document.getElementById('hybrid-analysis-engine').value,
      hybrid_draft_engine: hDraft,
      hybrid_pr_enabled: document.getElementById('hybrid-pr-enabled').checked,
      hybrid_pr_source: document.getElementById('hybrid-pr-source').value,
      hybrid_pr_model: document.getElementById('hybrid-pr-model').value,
      hybrid_pr_url: document.getElementById('hybrid-pr-url').value,
      hybrid_pr_key: document.getElementById('hybrid-pr-key').value,
      expert_model_id: document.getElementById('expert-model-id').value,
      expert_api_url: document.getElementById('expert-api-url').value,
      expert_api_key: document.getElementById('expert-api-key').value,
      use_expert2: document.getElementById('use-expert2').checked,
      expert2_role: 'fallback',
      expert2_model_id: document.getElementById('expert2-model-id').value,
      expert2_api_url: document.getElementById('expert2-api-url').value,
      expert2_api_key: document.getElementById('expert2-api-key').value,
      use_hybrid_gt: hDraft === 'google_translate',
      gct_api_key: (document.getElementById('gct-api-key')?.value || '').trim(),
      gct_month_limit: parseInt(document.getElementById('gct-month-limit')?.value || '480000', 10) || 0,
      hybrid_gt_role: hDraft === 'google_translate' ? 'translation' : 'fallback',
      cloud_pr_enabled: document.getElementById('cloud-pr-enabled').checked,
      cloud_pr_source: document.getElementById('cloud-pr-source').value,
      cloud_pr_model: document.getElementById('cloud-pr-model').value,
      cloud_pr_url: document.getElementById('cloud-pr-url').value,
      cloud_pr_key: document.getElementById('cloud-pr-key').value,
      cloud_slots: [1, 2, 3].map(n => ({
        model_id: document.getElementById(`c${n}-model`).value,
        api_url: document.getElementById(`c${n}-url`).value,
        api_key: document.getElementById(`c${n}-key`).value,
      })),
    };
  }

  async function scanGlossary() {
    const payload = collectEnginePayload(document.getElementById('target-lang').value);
    const res = await pywebview.api.scan_glossary(payload);
    if (res && res.error) alert(res.error);
  }

  let TARGET_LANGS_MAP = {};
  let _QUEUE_HIGHLIGHT_IDS = new Set();

  function _qL(key) {
    const g = (STATE.gui_lang || 'en').toLowerCase();
    const dict = {
      pl: {
        tip_title: '⚙️ Kolejka plików i języki docelowe',
        tip_body: 'Kliknij, aby ustawić osobny język docelowy dla każdego pliku w kolejce (możesz też dodać ten sam plik na kilka języków).\nPodczas trwającego tłumaczenia przeciągnięcie nowego pliku dopisze go do kolejki i otworzy okno wyboru języka.\nJęzyk z końcówki folderu (np. _ZH, _AR, _JA) jest podpowiadany automatycznie.',
        title: '📚 Kolejka plików i języki docelowe',
        hint: 'Ustaw indywidualny język docelowy dla każdej książki. Podczas pracy programu przeciągnięcie nowych plików PDF/EPUB (lub folderów) dopisze je na koniec kolejki. Końcówki folderów (_PL, _ZH, _AR, _JA…) podpowiadają język automatycznie.',
        add: '➕ Dodaj plik(i)',
        apply_global: '🌐 Ustaw główny język dla oczekujących',
        clear_pending: '🗑 Usuń oczekujące',
        empty: 'Kolejka jest pusta — przeciągnij pliki PDF/EPUB lub kliknij „Dodaj plik(i)”.',
        count: '{n} szt. ({p} oczekuje)',
        toast_added: '➕ Dodano do kolejki: {n} plik(ów) — możesz wybrać język docelowy.',
      },
      ru: {
        tip_title: '⚙️ Очередь файлов и целевые языки',
        tip_body: 'Нажмите, чтобы задать отдельный целевой язык для каждой книги в очереди (один файл можно добавить на несколько языков).\nВо время перевода перетаскивание новых файлов добавит их в конец очереди и откроет выбор языка.\nЯзык из суффикса папки (_ZH, _AR, _JA…) определяется автоматически.',
        title: '📚 Очередь файлов и целевые языки',
        hint: 'Выберите целевой язык для каждой книги. Во время перевода можно перетаскивать новые PDF/EPUB (или папки) — они добавятся в очередь. Суффиксы папок (_PL, _ZH, _AR, _JA…) подсказывают язык автоматически.',
        add: '➕ Добавить файлы',
        apply_global: '🌐 Главный язык для ожидающих',
        clear_pending: '🗑 Очистить ожидающие',
        empty: 'Очередь пуста — перетащите PDF/EPUB или нажмите «Добавить файлы».',
        count: '{n} шт. ({p} в очереди)',
        toast_added: '➕ Добавлено в очередь: {n} файл(ов) — выберите целевой язык.',
      },
      zh: {
        tip_title: '⚙️ 队列与每本书的目标语言',
        tip_body: '点击为队列中的每本书单独设置目标语言（同一文件也可重复添加为多种语言）。\n翻译进行中拖入新文件会自动追加到队列末尾并弹出语言选择窗口。\n文件夹后缀（如 _ZH、_AR、_JA）会自动识别目标语言。',
        title: '📚 翻译队列与目标语言',
        hint: '可为每本书单独指定目标语言。翻译运行期间拖入新的 PDF/EPUB（或文件夹）会自动加入队列末尾；文件夹后缀（_PL、_ZH、_AR、_JA…）会自动提示语言。',
        add: '➕ 添加文件',
        apply_global: '🌐 将主语言应用到待译项',
        clear_pending: '🗑 清空待译项',
        empty: '队列为空 — 请拖入 PDF/EPUB 文件或点击“添加文件”。',
        count: '共 {n} 本（{p} 本等待中）',
        toast_added: '➕ 已加入队列：{n} 个文件 — 可选择目标语言。',
      },
      en: {
        tip_title: '⚙️ Book Queue & Per-File Languages',
        tip_body: 'Click to assign a separate target language to each book in the queue (you can even queue the same file for multiple languages).\nDropping new files while running appends them to the live queue and opens the language picker.\nFolder suffixes (_ZH, _AR, _JA…) auto-suggest the language.',
        title: '📚 Queue & Target Languages',
        hint: 'Pick an individual target language for each book. Dragging & dropping new PDF/EPUB files (or folders) while running appends them to the live queue. Folder suffixes (_PL, _ZH, _AR, _JA…) auto-suggest the language.',
        add: '➕ Add file(s)',
        apply_global: '🌐 Apply main language to pending',
        clear_pending: '🗑 Clear pending',
        empty: 'Queue is empty — drag & drop PDF/EPUB files or click "Add file(s)".',
        count: '{n} item(s) ({p} pending)',
        toast_added: '➕ Added {n} file(s) to queue — pick target language(s).',
      },
    };
    const pack = dict[g] || dict.en;
    return pack[key] || dict.en[key] || '';
  }

  function updateFileLabel() {
    const el = document.getElementById('file-status');
    const btnQ = document.getElementById('btn-queue-cfg');
    if (STATE.file_name) {
      el.textContent = STATE.i18n.file_selected.replace("{name}", STATE.file_name);
      el.classList.add('selected');
      if (btnQ) btnQ.style.display = 'inline-block';
    } else {
      el.textContent = STATE.i18n.no_file;
      el.classList.remove('selected');
      if (btnQ) { btnQ.style.display = 'none'; btnQ.classList.remove('has-multi'); }
    }
  }
  function setSelectedFile(name, hasMulti) {
    STATE.file_name = name;
    updateFileLabel();
    const btnQ = document.getElementById('btn-queue-cfg');
    if (btnQ && hasMulti !== undefined) btnQ.classList.toggle('has-multi', !!hasMulti);
    reloadGlossary();
  }

  async function renderQueueModal() {
    const listEl = document.getElementById('queue-modal-list');
    const cntEl = document.getElementById('queue-modal-count');
    if (!listEl) return;
    document.getElementById('queue-modal-title').textContent = _qL('title');
    document.getElementById('queue-modal-hint').textContent = _qL('hint');
    document.getElementById('btn-q-add').textContent = _qL('add');
    document.getElementById('btn-q-apply-global').textContent = _qL('apply_global');
    document.getElementById('btn-q-clear-pending').textContent = _qL('clear_pending');

    const res = await pywebview.api.get_queue_items();
    const items = (res && res.items) ? res.items : [];
    const pendingCnt = items.filter(it => it.status === 'pending').length;
    if (cntEl) cntEl.textContent = _qL('count').replace('{n}', items.length).replace('{p}', pendingCnt);
    const btnQ = document.getElementById('btn-queue-cfg');
    if (btnQ) btnQ.classList.toggle('has-multi', !!(res && res.has_multi));

    listEl.innerHTML = '';
    if (!items.length) {
      const empty = document.createElement('div');
      empty.className = 'hint';
      empty.style.padding = '16px 8px';
      empty.style.textAlign = 'center';
      empty.textContent = _qL('empty');
      listEl.appendChild(empty);
      return;
    }

    const langEntries = Object.entries(TARGET_LANGS_MAP);
    for (const it of items) {
      const row = document.createElement('div');
      row.className = 'queue-row';
      if (it.status === 'running') row.classList.add('q-running');
      else if (it.status === 'done') row.classList.add('q-done');
      else if (_QUEUE_HIGHLIGHT_IDS.has(it.id)) row.classList.add('q-new');

      const st = document.createElement('div');
      st.className = 'queue-st';
      st.textContent = it.status === 'running' ? '▶' : (it.status === 'done' ? '✅' : (it.status === 'error' ? '❌' : '⏳'));

      const nm = document.createElement('div');
      nm.className = 'queue-name';
      nm.title = it.path;
      nm.textContent = it.name;
      if (it.auto_lang) {
        const badge = document.createElement('span');
        badge.className = 'queue-auto-tag';
        badge.textContent = 'AUTO';
        nm.appendChild(badge);
      }

      const sel = document.createElement('select');
      sel.className = 'queue-lang-sel';
      sel.disabled = (it.status !== 'pending');
      for (const [code, label] of langEntries) {
        const opt = document.createElement('option');
        opt.value = code;
        opt.textContent = `${label} (${code})`;
        if (code === it.lang) opt.selected = true;
        sel.appendChild(opt);
      }
      sel.onchange = () => setQueueItemLang(it.id, sel.value);

      const rm = document.createElement('button');
      rm.type = 'button';
      rm.className = 'btn-rm-engine';
      rm.textContent = '✕';
      rm.style.visibility = (it.status === 'pending') ? 'visible' : 'hidden';
      rm.onclick = () => removeQueueItem(it.id);

      row.appendChild(st);
      row.appendChild(nm);
      row.appendChild(sel);
      row.appendChild(rm);
      listEl.appendChild(row);
    }
  }

  async function openQueueModal(highlightIds) {
    _QUEUE_HIGHLIGHT_IDS = new Set(Array.isArray(highlightIds) ? highlightIds : []);
    await renderQueueModal();
    document.getElementById('queue-modal').classList.add('open');
  }
  function closeQueueModal() {
    _QUEUE_HIGHLIGHT_IDS.clear();
    document.getElementById('queue-modal').classList.remove('open');
  }
  function refreshQueueModalIfOpen() {
    const m = document.getElementById('queue-modal');
    if (m && m.classList.contains('open')) renderQueueModal();
  }
  async function setQueueItemLang(itemId, langCode) {
    const res = await pywebview.api.set_queue_item_lang(itemId, langCode);
    if (res && res.label !== undefined) setSelectedFile(res.label, res.has_multi);
    await renderQueueModal();
  }
  async function removeQueueItem(itemId) {
    const res = await pywebview.api.remove_queue_item(itemId);
    if (res && res.label !== undefined) {
      setSelectedFile(res.label, res.has_multi);
      if (STATE.running && res.total !== undefined) setQueueProgress(res.done || 0, res.total);
    }
    await renderQueueModal();
  }
  async function addFilesToQueue() {
    const curLang = document.getElementById('target-lang')?.value || 'pl';
    const res = await pywebview.api.add_files_to_queue(curLang);
    if (res && res.added_ids && res.added_ids.length) {
      _QUEUE_HIGHLIGHT_IDS = new Set(res.added_ids);
      setSelectedFile(res.label, res.has_multi);
      if (STATE.running) setQueueProgress(res.done || 0, res.total || 0);
      await renderQueueModal();
    }
  }
  async function applyGlobalLangToQueue() {
    const curLang = document.getElementById('target-lang')?.value || 'pl';
    const res = await pywebview.api.set_all_pending_lang(curLang);
    if (res && res.label !== undefined) setSelectedFile(res.label, res.has_multi);
    await renderQueueModal();
  }
  async function clearPendingQueue() {
    const res = await pywebview.api.clear_pending_queue();
    if (res && res.label !== undefined) {
      setSelectedFile(res.label, res.has_multi);
      if (STATE.running) setQueueProgress(res.done || 0, res.total || 0);
    }
    await renderQueueModal();
  }
  function onLiveQueueAdded(label, addedIds, doneCnt, totalCnt, hasMulti, autoOpen) {
    setSelectedFile(label, hasMulti);
    if (STATE.running && totalCnt > 0) setQueueProgress(doneCnt, totalCnt);
    if (addedIds && addedIds.length) {
      showToast(_qL('toast_added').replace('{n}', addedIds.length), 'info');
      if (autoOpen) openQueueModal(addedIds);
      else refreshQueueModalIfOpen();
    }
  }
  function setRunning(isRunning) {
    STATE.running = isRunning;
    document.getElementById('btn-start').disabled = isRunning;
    document.getElementById('btn-scan-glossary').disabled = isRunning;
    document.getElementById('btn-stop').disabled = !isRunning;
    document.getElementById('txt-start').textContent = isRunning ? STATE.i18n.btn_processing : STATE.i18n.btn_start;
    const btnPr = document.getElementById('btn-start-pr-only');
    if (btnPr) btnPr.disabled = isRunning;
    const btnReb = document.getElementById('btn-start-rebuild');
    if (btnReb) btnReb.disabled = isRunning;
    const btnSwp = document.getElementById('btn-swap-cover-now');
    if (btnSwp) btnSwp.disabled = isRunning;
    const btnAp1 = document.getElementById('btn-apply-glossary');
    if (btnAp1) btnAp1.disabled = isRunning;
    const btnAp2 = document.getElementById('btn-pr-apply-glossary');
    if (btnAp2) btnAp2.disabled = isRunning;
    const txtPr = document.getElementById('txt-start-pr-only');
    if (txtPr) txtPr.textContent = isRunning ? STATE.i18n.btn_processing : (STATE.i18n.btn_start_pr_only || 'START PROOFREADING');
    const txtReb = document.getElementById('txt-start-rebuild');
    if (txtReb) txtReb.textContent = isRunning ? STATE.i18n.btn_processing : (STATE.i18n.btn_start_rebuild || 'QUICK REBUILD (NO AI)');
  }
  function setProgress(pct, info) {
    const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
    document.getElementById('progress-fill').style.width = clamped + '%';
    document.getElementById('progress-label').textContent = info ? `${clamped}% — ${info}` : `${clamped}%`;
  }
  function setQueueProgress(done, total) {
    const el = document.getElementById('queue-badge');
    if (!el) return;
    if (total > 0) { el.style.display = 'inline-flex'; el.textContent = `✅ ${done}/${total}`; }
    else { el.style.display = 'none'; }
  }
  function clearPasswordField() { document.getElementById('email-pass').value = ""; }

  // Dziennik: przewinięty w górę zostaje w miejscu, a przycisk „Wróć na dół” znów włącza podążanie za końcem
  let LOG_PINNED = true, LOG_POINTER = false;
  function logInit(box) {
    if (box._sticky) return;
    box._sticky = true;
    box.addEventListener('scroll', () => {
      if (!box.clientHeight) return;   // zwinięty panel nie jest „przewinięciem w górę”
      LOG_PINNED = (box.scrollHeight - box.scrollTop - box.clientHeight) <= 60;
      document.getElementById('log-jump')?.classList.toggle('show', !LOG_PINNED);
    });
    box.addEventListener('pointerdown', () => { LOG_POINTER = true; });
    window.addEventListener('pointerup', () => { LOG_POINTER = false; });
    window.addEventListener('pointercancel', () => { LOG_POINTER = false; });
  }
  function logFollow(box) {
    const sel = window.getSelection ? window.getSelection() : null;
    const marking = !!(sel && !sel.isCollapsed && box.contains(sel.anchorNode));
    if (LOG_PINNED && !LOG_POINTER && !marking) box.scrollTop = box.scrollHeight;
    else document.getElementById('log-jump')?.classList.add('show');
  }
  function logToBottom() {
    const box = document.getElementById('log-content');
    window.getSelection()?.removeAllRanges();
    LOG_PINNED = true;
    box.scrollTop = box.scrollHeight;
    document.getElementById('log-jump')?.classList.remove('show');
  }

  // ===== Karta graficzna i modele lokalne =====
  const MDL = { t: 0, busy: false, st: null, ask: null, rows: [], skip: '' };
  const mdlT = (k, v) => { let s = (STATE.i18n || {})['mdl_' + k] || k; Object.entries(v || {}).forEach(([a, b]) => { s = s.split('{' + a + '}').join(b); }); return s; };
  const mdlGB = m => (m / 1024).toFixed(1).replace('.', STATE.gui_lang === 'pl' || STATE.gui_lang === 'ru' ? ',' : '.');
  const mdlEsc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const mdlSame = (a, b) => { const f = x => String(x || '').trim().toLowerCase().replace(/:\d+$/, ''); a = f(a); b = f(b); return !!a && !!b && (a === b || a.endsWith('/' + b) || b.endsWith('/' + a)); };
  const mdlUrl = () => { const u = (document.getElementById('api-url')?.value || '').trim(); return u.toLowerCase().startsWith('http://') ? u : ''; };

  function mdlTexts() {
    const set = (id, k) => { const e = document.getElementById(id); if (e) e.textContent = mdlT(k); };
    set('mdl-title', 'title'); set('mdl-gpu-n', 'gpu'); set('mdl-ram-n', 'ram'); set('mdl-aiocr-title', 'aiocr'); set('mdl-eyes-lbl', 'eyes'); set('mdl-text-lbl', 'text');
    set('mdl-eyes-load', 'load'); set('mdl-text-load', 'load'); set('btn-settings-models', 'open'); set('log-jump', 'log_bottom');
    set('mdl-ask-title', 'ask_title'); set('mdl-ask-cancel', 'cancel'); set('mdl-ask-go', 'go'); set('mdl-ask-load', 'load_go');
    if (!MDL.busy) set('mdl-free', 'free');
    if (MDL.st) mdlDraw(MDL.st);
  }
  function mdlBar(id, d) {
    const i = document.getElementById(id), t = document.getElementById(id + '-t');
    if (!d) { i.style.width = '0'; t.textContent = mdlT('unknown'); return; }
    const p = Math.round(100 * d.used / Math.max(1, d.total));
    i.style.width = p + '%'; i.className = p >= 93 ? 'full' : p >= 75 ? 'much' : '';
    t.innerHTML = mdlEsc(mdlT('used', { a: mdlGB(d.used), b: mdlGB(d.total) })) + ' · <b>' + mdlEsc(mdlT('free_gb', { a: mdlGB(d.free) })) + '</b>';
  }
  function mdlLed(id, st, model) {
    const on = st.loaded.some(m => mdlSame(m, model)), has = st.installed.some(m => mdlSame(m, model));
    const e = document.getElementById(id + '-led'), b = document.getElementById(id + '-load');
    e.className = 'led ' + (on ? 'ok' : has ? 'warn' : 'err');
    e.style.background = on ? '#4ade80' : has ? '#f59e0b' : '#ef4444';
    e.title = mdlT(!st.server ? 'st_server_off' : on ? 'st_loaded' : has ? 'st_installed' : 'st_missing');
    if (!MDL.busy) { b.disabled = on || !st.here || !model; b.textContent = on ? mdlT('on_card') : mdlT('load'); }
  }
  function mdlDraw(st) {
    MDL.st = st;
    if (st.gpu) document.getElementById('mdl-gpu-n').textContent = st.gpu.name || mdlT('gpu');
    mdlBar('mdl-gpu', st.gpu); mdlBar('mdl-ram', st.ram);
    const who = st.loaded.map(m => 'LM Studio: ' + m).concat(st.others);
    document.getElementById('mdl-who').innerHTML = !st.server ? '⚠️ ' + mdlEsc(mdlT('st_server_off')) + (st.others.length ? ' ' + mdlEsc(mdlT('on')) + ' ' + st.others.map(x => `<b>${mdlEsc(x)}</b>`).join(' · ') : '')
      : who.length ? mdlEsc(mdlT('on')) + ' ' + who.map(x => `<b>${mdlEsc(x)}</b>`).join(' · ') : mdlEsc(mdlT('nothing'));
    const sel = document.getElementById('mdl-eyes');
    if (document.activeElement !== sel) {
      const list = (st.vision.length ? st.vision : st.installed).slice();
      if (!list.some(m => mdlSame(m, st.eyes))) list.unshift(st.eyes);
      sel.innerHTML = list.map(m => `<option value="${mdlEsc(m)}">${mdlEsc(m)}</option>`).join('');
      sel.value = list.find(m => mdlSame(m, st.eyes)) || st.eyes;
    }
    document.getElementById('mdl-text').textContent = st.text || '—';
    mdlLed('mdl-eyes', st, st.eyes); mdlLed('mdl-text', st, st.text);
  }
  async function mdlRefresh() {
    clearTimeout(MDL.t);
    const open = document.getElementById('engine-config-modal').classList.contains('open');
    if (!open) return;
    if (!MDL.busy && !document.hidden) { try { const s = await pywebview.api.models_status(mdlUrl(), document.getElementById('model-id')?.value || ''); if (s && s.ok) mdlDraw(s); } catch (e) {} }
    clearTimeout(MDL.t); MDL.t = setTimeout(mdlRefresh, 4000);
  }
  function openModelsCard() { openEngineModal('models'); }
  function mdlResult(r, model) {
    const k = { loaded: 'r_loaded', already: 'r_loaded', missing: 'r_missing', remote: 'r_remote', no_lms: 'r_no_lms', server_off: 'st_server_off', bad_name: 'r_missing', failed: 'r_failed', left: 'r_left', freed: 'r_freed', empty: 'nothing' }[r && r.code] || 'r_failed';
    let s = (r && r.ok ? '✅ ' : '⚠️ ') + mdlT(k, { m: model || (r && r.detail) || '', d: (r && r.detail) || '' });
    if (r && r.code === 'freed' && r.gained != null) s += ' ' + mdlT('gained', { a: mdlGB(r.gained), b: mdlGB(r.free) });
    if (r && r.code === 'loaded' && r.free != null && r.free < 1024) s += ' ⚠️ ' + mdlT('tight', { a: mdlGB(r.free) });
    return s;
  }
  async function mdlLoad(which) {
    if (MDL.busy || !MDL.st) return;
    const model = which === 'eyes' ? MDL.st.eyes : MDL.st.text, b = document.getElementById(`mdl-${which}-load`), msg = document.getElementById('mdl-msg');
    MDL.busy = true; b.disabled = true; b.textContent = mdlT('loading'); msg.textContent = mdlT('loading_m', { m: model });
    let r; try { r = await pywebview.api.models_load(model, mdlUrl(), which === 'eyes' ? 8192 : 16384); } catch (e) { r = { ok: false, code: 'failed', detail: String(e) }; }
    MDL.busy = false; msg.textContent = mdlResult(r, model); showToast(msg.textContent, r && r.ok ? 'info' : 'warn');
    mdlRefresh();
  }
  async function mdlFree() {
    if (MDL.busy) return;
    const b = document.getElementById('mdl-free'), msg = document.getElementById('mdl-msg');
    MDL.busy = true; b.disabled = true; b.textContent = mdlT('freeing');
    let r = null;
    try {
      r = await pywebview.api.models_free(mdlUrl(), false);
      if (r && r.code === 'confirm') {
        const q = (r.busy ? mdlT('free_busy') + '\n\n' : '') + mdlT('free_ask') + '\n' + r.models.map(m => '• ' + m).join('\n');
        r = confirm(q) ? await pywebview.api.models_free(mdlUrl(), true) : null;
      }
    } catch (e) { r = { ok: false, code: 'failed', detail: String(e) }; }
    MDL.busy = false; b.disabled = false; b.textContent = mdlT('free');
    if (r) { msg.textContent = mdlResult(r); showToast(msg.textContent, r.ok ? 'info' : 'warn'); }
    mdlRefresh();
  }
  async function mdlSetEyes(model) { try { await pywebview.api.models_set_eyes(model); } catch (e) {} document.getElementById('mdl-eyes').blur(); mdlRefresh(); }

  // Przed startem: czy modele lokalne, których potrzebuje ten przebieg, są na karcie
  function mdlAskDraw() {
    document.getElementById('mdl-ask-rows').innerHTML = MDL.rows.map(r => `<div class="mdl-ask"><span class="led" style="background:${r.state === 'loaded' || r.state === 'served' ? '#4ade80' : r.state === 'installed' ? '#f59e0b' : '#ef4444'}"></span>`
      + `<span><b>${mdlEsc(r.model)}</b> — ${mdlEsc(mdlT('role_' + r.role))}<br>${mdlEsc(r.note || mdlT('st_' + r.state))}</span></div>`).join('');
  }
  function mdlAskDone(go) {
    if (MDL.busy) return;
    document.getElementById('mdl-modal').classList.remove('open');
    const f = MDL.ask; MDL.ask = null; if (f) f(go);
  }
  async function mdlAskLoad() {
    if (MDL.busy) return;
    const btns = ['mdl-ask-load', 'mdl-ask-go', 'mdl-ask-cancel'].map(i => document.getElementById(i));
    MDL.busy = true; btns.forEach(b => { b.disabled = true; }); btns[0].textContent = mdlT('loading');
    let all = true;
    for (const r of MDL.rows) {
      if (r.state === 'loaded' || r.state === 'served') continue;
      r.note = mdlT('loading_m', { m: r.model }); mdlAskDraw();
      let x; try { x = await pywebview.api.models_load(r.model, r.url, r.ctx); } catch (e) { x = { ok: false, code: 'failed', detail: String(e) }; }
      if (x && x.ok) r.state = 'loaded'; else all = false;
      r.note = mdlResult(x, r.model); mdlAskDraw();
    }
    MDL.busy = false; btns.forEach(b => { b.disabled = false; }); btns[0].textContent = mdlT('load_go');
    if (all) mdlAskDone(true);
  }
  async function mdlBeforeStart(payload) {
    let c = null;
    try { c = await pywebview.api.models_check(payload); } catch (e) { return true; }
    if (!c || !c.lacking) return true;
    if (c.soft) { showToast('🎮 ' + mdlT('soft', { m: c.rows.filter(r => !['loaded', 'served'].includes(r.state)).map(r => r.model).join(', ') }), 'warn'); return true; }
    const sig = c.rows.map(r => r.model + ':' + r.state).join('|');
    if (MDL.skip === sig) return true;   // w tej sesji użytkownik już wybrał „Startuj mimo to” przy tym samym stanie
    MDL.rows = c.rows;
    const hard = c.rows.some(r => r.state === 'missing' || r.state === 'server_off');
    document.getElementById('mdl-ask-intro').textContent = mdlT(hard ? 'ask_hard' : 'ask_soft');
    document.getElementById('mdl-ask-note').textContent = mdlT(payload.ai_mode === 'local' ? 'note_local' : 'note_hybrid');
    document.getElementById('mdl-ask-load').style.display = c.rows.some(r => r.can_load && (r.state === 'installed' || r.state === 'server_off')) ? '' : 'none';
    mdlTexts(); mdlAskDraw();
    document.getElementById('mdl-modal').classList.add('open');
    return new Promise(done => { MDL.ask = go => { if (go && MDL.rows.some(r => !['loaded', 'served'].includes(r.state))) MDL.skip = sig; done(go); }; });
  }

  function appendLog(text) {
    const box = document.getElementById('log-content');
    logInit(box);
    const now = new Date();
    const pad = n => String(n).padStart(2, '0');
    const ts = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} | ${pad(now.getHours())}:${pad(now.getMinutes())}:${pad(now.getSeconds())} :`;
    const normalized = String(text).replace(/\r\n/g, '\n').replace(/\r/g, '\n');
    const lines = normalized.endsWith('\n') ? normalized.slice(0, -1).split('\n') : normalized.split('\n');

    for (const ln of lines) {
      const row = document.createElement('div');
      row.className = 'log-line';
      if (ln.trim().length > 0) {
        const timeEl = document.createElement('span');
        timeEl.className = 'log-time';
        timeEl.textContent = ts;
        row.appendChild(timeEl);
      }
      const msg = document.createElement('span');
      msg.className = 'log-msg ';
      const up = ln.toUpperCase();
      if (up.includes('ERROR') || up.includes('BŁĄD') || up.includes('TRACEBACK')) msg.className += 'log-err';
      else if (ln.startsWith('→') || ln.includes('═══') || up.includes('[INFO]')) msg.className += 'log-info';
      else if (ln.includes('NADZORCA TERMINOLOGICZNY') || ln.includes('[HOT-RELOAD]') || ln.includes('╔══') || ln.includes('╚══') || ln.includes('║') || ln.includes('⏸') || ln.includes('⏳') || ln.includes('🔐') || ln.includes('☕') || ln.includes('ko-fi.com') || up.includes('WARN') || ln.includes('⚠')) msg.className += 'log-gold';
      else msg.className += 'log-ok';
      msg.textContent = ln;
      row.appendChild(msg);
      if (ln.includes('→ szkic przez Google Cloud Translation')) {
        const tt = STATE.i18n || {};
        showToast(tt.toast_gct_used || '☁️ Free Google Translate is blocked — the draft now uses your Google Cloud Translation key (counted against your monthly limit).', 'warn');
        LAST_STATUSES['h_gt'] = { ok: false, warn: true, detail: tt.gct_status_backup || 'blocked (429) → backup: Google Cloud Translation ✓' };
        try { renderStatusStrip(); } catch (e) {}
      }
      box.appendChild(row);
    }
    logFollow(box);
  }

  function clearLogs() { document.getElementById('log-content').innerHTML = ""; logToBottom(); }
  async function copyLogs() {
    const rows = document.querySelectorAll('#log-content .log-line');
    const text = Array.from(rows).map(r => {
      const ts = r.querySelector('.log-time')?.textContent ?? '';
      const msg = r.querySelector('.log-msg')?.textContent ?? '';
      return ts ? `${ts} ${msg}` : msg;
    }).join('\n');
    if (!text.trim()) return;

    let copied = false;
    try {
      const res = await pywebview.api.copy_to_clipboard(text);
      if (res && res.ok) copied = true;
    } catch (e) {}

    if (!copied) {
      try {
        const ta = document.createElement('textarea');
        ta.value = text;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand('copy');
        document.body.removeChild(ta);
      } catch (e) {}
    }

    const btn = document.getElementById('btn-copy-logs');
    btn.textContent = '✓';
    setTimeout(() => { btn.textContent = '📋'; }, 1500);
  }

  async function browseFile() {
    const curLang = document.getElementById('target-lang')?.value || 'pl';
    const res = await pywebview.api.browse_file(curLang);
    if (!res) return;
    if (typeof res === 'string') { setSelectedFile(res); return; }
    if (res.label) {
      setSelectedFile(res.label, res.has_multi);
      if (res.live_added && res.added_ids && res.added_ids.length) {
        onLiveQueueAdded(res.label, res.added_ids, res.done || 0, res.total || 0, res.has_multi, true);
      } else if (res.auto_detected && res.added_ids && res.added_ids.length) {
        showToast(_qL('toast_added').replace('{n}', res.added_ids.length), 'info');
      }
    }
  }
  async function loadQuickstartSample() {
    const curLang = document.getElementById('target-lang')?.value || 'pl';
    try {
      const res = await pywebview.api.load_quickstart_sample(curLang);
      if (!res) return;
      if (res.label) {
        setSelectedFile(res.label, res.has_multi);
        showToast('🚀 Quick Start (3p sample) ready — click START!', 'info');
      }
    } catch (e) {}
  }
  async function openAiocrWindow() {
    try {
      const res = await pywebview.api.open_aiocr_window();
      if (!res) return;
      if (res.ok) {
        showToast('🖼️ AIOCR…', 'info');
      } else if (res.error) {
        showToast(res.error, 'err');
      }
    } catch (e) {
      showToast('AIOCR error: ' + String(e || ''), 'err');
    }
  }
  function updateCoverUI() {
    const box = document.getElementById('cover-picker-box');
    const lbl = document.getElementById('cover-status');
    const thumb = document.getElementById('cover-thumb');
    const icon = document.getElementById('cover-icon');
    const btnClr = document.getElementById('btn-clear-cover');
    const btnPick = document.getElementById('btn-pick-cover');
    const btnSwap = document.getElementById('btn-swap-cover-now');
    const t = STATE.i18n || {};
    if (!box || !lbl) return;

    if (STATE.cover_name) {
      box.classList.add('has-cover');
      lbl.textContent = (t.cover_selected || 'Cover: {name}').replace('{name}', STATE.cover_name);
      if (btnClr) btnClr.style.display = 'inline-block';
      if (btnPick) btnPick.textContent = '🔄';
      if (btnSwap) btnSwap.style.display = 'inline-block';
      if (STATE.cover_thumb && thumb && icon) {
        thumb.src = STATE.cover_thumb;
        thumb.style.display = 'block';
        icon.style.display = 'none';
      }
    } else {
      box.classList.remove('has-cover');
      lbl.textContent = t.cover_auto || 'Cover: Auto (from book)';
      if (btnClr) btnClr.style.display = 'none';
      if (btnPick) btnPick.textContent = t.btn_pick_cover || '📂 Cover';
      if (btnSwap) btnSwap.style.display = 'none';
      if (thumb) { thumb.style.display = 'none'; thumb.src = ''; }
      if (icon) icon.style.display = 'inline';
    }
  }

  async function browseCover() {
    const res = await pywebview.api.browse_custom_cover();
    if (res && res.ok) {
      STATE.cover_name = res.name || '';
      STATE.cover_thumb = res.thumb || '';
      updateCoverUI();
      appendLog(`🖼️ Wybrano nową okładkę: ${STATE.cover_name}\n`);
    }
  }

  async function clearCover() {
    await pywebview.api.clear_custom_cover();
    STATE.cover_name = '';
    STATE.cover_thumb = '';
    updateCoverUI();
  }
  async function swapCoverOnlyNow() {
    const prepend = !!document.getElementById('translate-from-p1')?.checked;
    const btn = document.getElementById('btn-swap-cover-now');
    if (btn) btn.disabled = true;
    try {
      const res = await pywebview.api.swap_cover_only(prepend);
      if (res && res.error) {
        alert(res.error);
      } else if (res && res.ok) {
        appendLog(`✅ Podmieniono okładkę (pełne A4 · 0 AI): ${(res.updated || []).join(', ')}\n`);
      }
    } finally {
      if (btn) btn.disabled = false;
    }
  }
  function updateRebuildBackupUI() {
    const box = document.getElementById('rebuild-backup-box');
    const lbl = document.getElementById('rebuild-backup-status');
    const btnClr = document.getElementById('btn-clear-backup');
    const btnPick = document.getElementById('btn-pick-backup');
    const t = STATE.i18n || {};
    if (!box || !lbl) return;

    if (STATE.rebuild_backup_name) {
      box.classList.add('has-cover');
      lbl.textContent = (t.rebuild_backup_selected || 'Backup: {name}').replace('{name}', STATE.rebuild_backup_name);
      if (btnClr) btnClr.style.display = 'inline-block';
      if (btnPick) btnPick.textContent = '🔄';
    } else {
      box.classList.remove('has-cover');
      lbl.textContent = t.rebuild_backup_auto || 'Backup (--rebuild): Auto (backup/)';
      if (btnClr) btnClr.style.display = 'none';
      if (btnPick) btnPick.textContent = t.btn_pick_backup || '📂 Folder';
    }
  }

  async function browseRebuildBackup() {
    const res = await pywebview.api.browse_rebuild_backup();
    if (res && res.ok) {
      STATE.rebuild_backup_name = res.name || '';
      updateRebuildBackupUI();
      appendLog(`📦 Wybrano folder backupu do przebudowy: ${res.path}\n`);
    }
  }

  async function clearRebuildBackup() {
    await pywebview.api.clear_rebuild_backup();
    STATE.rebuild_backup_name = '';
    updateRebuildBackupUI();
  }

  // ---- v1.7.9: wybór wersji tłumaczenia (backup HY_/RE_/RE1_…) przed startem ----
  function _verLabel(v) {
    const t = STATE.i18n || {};
    return `${v.name}  ·  ${v.date}  ·  ${(t.ver_chunks || '{n} chunks').replace('{n}', v.chunks)}`;
  }
  function askVersionChoice(book, isRebuild) {
    return new Promise(resolve => {
      const t = STATE.i18n || {};
      const modal = document.getElementById('ver-modal');
      const sel = document.getElementById('ver-select');
      const btns = document.getElementById('ver-buttons');
      sel.innerHTML = '';
      const addOpt = (path, label) => { const o = document.createElement('option'); o.value = path; o.textContent = label; sel.appendChild(o); };
      book.versions.forEach(v => addOpt(v.path, _verLabel(v)));
      document.getElementById('ver-title').textContent = isRebuild ? (t.ver_title_rebuild || '🔁 Which version should be rebuilt?') : (t.ver_title || '📚 This book already has a translation');
      document.getElementById('ver-intro').textContent = (isRebuild
        ? (t.ver_intro_rebuild || '„{book}” has several saved versions. The newest is selected. The result will be saved as a NEW version (RE_, RE1_, RE2_…); the selected one stays untouched.')
        : (t.ver_intro || '„{book}” already has a saved translation in backup/. Choose what to do:')).replace('{book}', book.name);
      btns.innerHTML = '';
      const done = (val) => { modal.classList.remove('open'); resolve(val); };
      const mk = (label, cls, fn) => {
        const b = document.createElement('button');
        b.className = 'btn-clear'; b.style.cssText = 'text-align:left;padding:8px 12px;' + (cls || '');
        b.textContent = label; b.onclick = fn; btns.appendChild(b);
      };
      if (isRebuild) {
        mk(t.ver_use_selected || '✅ Rebuild the selected version', 'border-color:rgba(34,197,94,0.6);', () => done({ action: 'rebuild_source', path: sel.value }));
      } else {
        mk(t.ver_resume || '▶ Continue from the selected backup (translate only missing / reset chunks)', 'border-color:rgba(34,197,94,0.6);', () => done({ action: 'resume_backup', path: sel.value }));
        mk(t.ver_keep_old || '🆕 Start over — keep the old translation as a copy', '', () => done({ action: 'keep_old', same_mode_name: book.same_mode_name }));
        mk(t.ver_overwrite || '♻️ Start over — overwrite the old translation', 'border-color:rgba(248,113,113,0.6);', () => done({ action: 'overwrite' }));
      }
      mk(t.ver_browse || '📂 Choose another backup folder…', '', async () => {
        let r = null;
        try { r = await pywebview.api.browse_backup_dir(); } catch (e) {}
        if (r && r.path) { addOpt(r.path, '📂 ' + r.name); sel.value = r.path; }
      });
      mk(t.ver_cancel || 'Cancel', 'opacity:0.85;', () => done(null));
      modal.classList.add('open');
    });
  }
  async function resolveVersionPlan(targetLang, aiMode, isRebuild) {
    let info = null;
    try { info = await pywebview.api.check_existing_versions(targetLang, aiMode, !!isRebuild); } catch (e) { return {}; }
    const plan = {};
    for (const book of ((info && info.books) || [])) {
      const vers = book.versions || [];
      const key = book.item_id || `${book.file}|${book.lang || targetLang || 'pl'}`;
      if (isRebuild) {
        if (book.manual_backup || vers.length === 0) continue;
        if (vers.length === 1) { plan[key] = { action: 'rebuild_source', path: vers[0].path, lang: book.lang || targetLang }; continue; }
        const ch = await askVersionChoice(book, true);
        if (!ch) return null;
        ch.lang = book.lang || targetLang;
        plan[key] = ch;
      } else {
        if (book.resume || vers.length === 0) continue;
        const ch = await askVersionChoice(book, false);
        if (!ch) return null;
        ch.lang = book.lang || targetLang;
        plan[key] = ch;
      }
    }
    return plan;
  }

  async function startTranslation() {
    const target_lang = document.getElementById('target-lang').value;
    const use_glossary = document.getElementById('use-glossary').checked;
    const glossary_text = document.getElementById('glossary-text').value;

    let auto_scan_choice = null;
    const check = await pywebview.api.check_glossary_before_start(target_lang, use_glossary, glossary_text);
    if (check && check.ask) auto_scan_choice = confirm(STATE.i18n.confirm_auto_glossary);

    const payload = {
      ...collectEnginePayload(target_lang),
      chunk_size: parseInt(document.getElementById('chunk-size').value, 10) || 5,
      translate_from_p1: document.getElementById('translate-from-p1').checked,
      use_glossary: use_glossary,
      auto_update_glossary: document.getElementById('auto-glossary').checked,
      auto_scan_choice: auto_scan_choice,
      glossary_text: glossary_text,
      log_retention_days: parseInt(document.getElementById('log-retention-days').value, 10),
      translate_title: document.getElementById('translate-title').checked,
      send_email: document.getElementById('send-email').checked,
      email: document.getElementById('email-user').value,
      password: document.getElementById('email-pass').value,
    };
    const vplan = await resolveVersionPlan(target_lang, payload.ai_mode, false);
    if (vplan === null) return;
    payload.version_plan = vplan;
    if (!(await mdlBeforeStart(payload))) return;
    const res = await pywebview.api.start_translation(payload);
    if (res && res.error) alert(res.error);
  }
  function getPrPresetList() {
    return [
      { key: "local", label: "🏠 Local AI (LM Studio / LAN)", model: "", url: "", suggestions: [] },
      ...PRESET_OPTIONS.filter(p => p.key !== "google_translate"),
    ];
  }

  function detectPrPresetKey(url, model) {
    const u = (url || "").trim().replace(/\/+$/, "").toLowerCase();
    if (u.startsWith("http://")) return "local";
    let found = PRESET_OPTIONS.find(p => p.url && p.url.replace(/\/+$/, "").toLowerCase() === u && p.model === model);
    if (!found) found = PRESET_OPTIONS.find(p => p.url && p.url.replace(/\/+$/, "").toLowerCase() === u);
    return found ? found.key : "custom";
  }

  function persistPrEngines() {
    pywebview.api.save_pr_engines(PR_ENGINES);
  }
  function _isPrEngineActiveInMode(eng, mode) {
    const isLoc = eng.preset === "local" || (eng.url || "").trim().toLowerCase().startsWith("http://");
    if (mode === "local") return isLoc;
    if (mode === "cloud") return !isLoc;
    return true;
  }

  function setPrOnlyMode(mode, skipAutoImport = false) {
    if (!["local", "hybrid", "cloud"].includes(mode)) mode = "cloud";
    const el = document.getElementById("pr-only-mode");
    if (el) el.value = mode;
    ["local", "hybrid", "cloud"].forEach(m => {
      const b = document.getElementById("pr-mode-" + m);
      if (b) b.classList.toggle("active", m === mode);
    });

    if (!skipAutoImport) {
      const hasLoc = PR_ENGINES.some(e => e.preset === "local" || (e.url || "").trim().toLowerCase().startsWith("http://"));
      const hasCloud = PR_ENGINES.some(e => e.preset !== "local" && !(e.url || "").trim().toLowerCase().startsWith("http://"));
      let changed = false;

      if ((mode === "local" || mode === "hybrid") && !hasLoc) {
        const u = (document.getElementById("api-url")?.value || "").trim();
        const m = (document.getElementById("model-id")?.value || "").trim();
        if (u && m) {
          PR_ENGINES.unshift({ preset: "local", model: m, url: u, key: (document.getElementById("api-key")?.value || "local").trim() });
          changed = true;
        }
      }
      if ((mode === "cloud" || mode === "hybrid") && !hasCloud) {
        const cands = [
          { u: document.getElementById("expert-api-url")?.value, m: document.getElementById("expert-model-id")?.value, k: document.getElementById("expert-api-key")?.value },
          { u: document.getElementById("c1-url")?.value, m: document.getElementById("c1-model")?.value, k: document.getElementById("c1-key")?.value },
        ];
        for (const c of cands) {
          const u = (c.u || "").trim(), m = (c.m || "").trim(), k = (c.k || "").trim();
          if (u && m && !u.toLowerCase().startsWith("http://") && !u.toLowerCase().includes("translate.googleapis.com")) {
            PR_ENGINES.push({ preset: detectPrPresetKey(u, m), model: m, url: u, key: k });
            changed = true;
            break;
          }
        }
      }
      if (changed) persistPrEngines();
    }
    renderPrEngines();
  }

  let ACTIVE_PR_EDIT_IDX = -1;

  function updatePrParallelVisibility() {
    const hasLocal = PR_ENGINES.some(e => (e.url || "").trim().toLowerCase().startsWith("http://"));
    const pill = document.getElementById("pill-pr-gpu");
    if (pill) pill.style.display = hasLocal ? "flex" : "none";
  }

  function _aggPrLedClass(filterFn) {
    const idxs = [];
    PR_ENGINES.forEach((e, i) => { if (filterFn(e)) idxs.push(i); });
    if (!idxs.length) return "";
    const sts = idxs.map(i => PR_STATUSES[i]).filter(Boolean);
    if (!sts.length) return "";
    if (sts.some(s => s.checking)) return "busy";
    if (sts.some(s => s.ok)) return "ok";
    return "err";
  }

  function _updatePrModeLeds() {
    const isLoc = e => e.preset === "local" || (e.url || "").trim().toLowerCase().startsWith("http://");
    const lEl = document.getElementById("pr-btn-led-local");
    const hEl = document.getElementById("pr-btn-led-hybrid");
    const cEl = document.getElementById("pr-btn-led-cloud");
    if (lEl) lEl.className = "led " + _aggPrLedClass(isLoc);
    if (cEl) cEl.className = "led " + _aggPrLedClass(e => !isLoc(e));
    if (hEl) hEl.className = "led " + _aggPrLedClass(() => true);
  }

  function _prHexStatusClass(idx, isActiveMode) {
    if (!isActiveMode) return "st-off";
    const st = PR_STATUSES[idx];
    if (!st) return "";
    if (st.checking) return "st-busy";
    return st.ok ? "st-ok" : "st-err";
  }

  function renderPrEngines() {
    const box = document.getElementById("pr-engines-list");
    if (!box) return;
    box.innerHTML = "";
    const t = STATE.i18n || {};

    if (!PR_ENGINES.length) {
      box.className = "pr-engines-list";
      const empty = document.createElement("div");
      empty.className = "pr-empty-hint";
      empty.textContent = t.pr_no_engines_hint || "No proofreading engines configured. Click '➕' or '🏠' above.";
      box.appendChild(empty);
      updatePrParallelVisibility();
      _updatePrModeLeds();
      return;
    }

    const curPrMode = document.getElementById("pr-only-mode")?.value || "cloud";
    const gearLbl = t.hex_gear_btn || "⚙";
    box.className = "hex-grid pr-hex" + (PR_ENGINES.length <= 2 ? " cols-2" : (PR_ENGINES.length === 3 ? " cols-3" : ""));

    PR_ENGINES.forEach((eng, idx) => {
      const isLoc = eng.preset === "local" || (eng.url || "").trim().toLowerCase().startsWith("http://");
      const isActiveMode = _isPrEngineActiveInMode(eng, curPrMode);
      const title = `${idx + 1}. ${isLoc ? "🏠 Local" : "☁️ Cloud"}`;
      const roleTxt = isActiveMode ? (t.hex_pr_role || "🎓 Teacher") : (t.hex_off || "OFF");
      const shortM = _shortModel(eng.model);
      const stInfo = _statusText(PR_STATUSES[idx]);

      const wrap = document.createElement("div");
      wrap.id = `pr-hex-card-${idx}`;
      wrap.className = "hex-card-wrap " + _prHexStatusClass(idx, isActiveMode);
      wrap.setAttribute("data-tip-title", `🎓 #${idx + 1} · ${isLoc ? "Local AI" : "Cloud AI"}`);
      wrap.setAttribute(
        "data-tip-body",
        `Model: ${eng.model || "—"}\nURL: ${eng.url || "—"}\nStatus: ${stInfo}\n\n${t.tip_click_gear || "Click ⚙ to configure model, URL, API key or remove."}`
      );
      wrap.innerHTML = `
        <div class="hex-card-border">
          <div class="hex-card-inner" onclick="openPrEngineModal(${idx})">
            <div class="hex-title">${title}</div>
            <div class="hex-badges"><span class="hex-badge ${isActiveMode ? "b-pr" : "b-bak"}">${isActiveMode ? "#4" : "OFF"}</span></div>
            <div class="hex-role">${roleTxt}</div>
            <div class="hex-model">(${shortM})</div>
            <button type="button" class="hex-gear-btn" onclick="event.stopPropagation(); openPrEngineModal(${idx})">${gearLbl}</button>
          </div>
        </div>`;
      box.appendChild(wrap);
    });

    updatePrParallelVisibility();
    _updatePrModeLeds();
  }

  function _syncPrModalStatus(idx) {
    if (ACTIVE_PR_EDIT_IDX !== idx) return;
    const st = PR_STATUSES[idx];
    const led = document.getElementById("pr-modal-led");
    const txt = document.getElementById("pr-modal-status");
    if (led) led.className = "led " + _ledClass(st);
    if (txt) txt.textContent = _statusText(st);
  }

  function openPrEngineModal(idx) {
    const eng = PR_ENGINES[idx];
    if (!eng) return;
    ACTIVE_PR_EDIT_IDX = idx;
    const t = STATE.i18n || {};
    const isLoc = eng.preset === "local" || (eng.url || "").trim().toLowerCase().startsWith("http://");

    const selP = document.getElementById("pr-m-preset");
    selP.innerHTML = "";
    getPrPresetList().forEach(p => {
      const opt = document.createElement("option");
      opt.value = p.key;
      opt.textContent = p.label;
      selP.appendChild(opt);
    });
    const pKey = eng.preset || detectPrPresetKey(eng.url, eng.model);
    selP.value = pKey;

    document.getElementById("pr-modal-title").textContent = `🎓 #${idx + 1} · ${isLoc ? "🏠 Local AI" : "☁️ Cloud AI"}`;
    document.getElementById("pr-m-model").value = eng.model || "";
    document.getElementById("pr-m-url").value = eng.url || "";
    const inpK = document.getElementById("pr-m-key");
    inpK.type = isLoc ? "text" : "password";
    inpK.value = eng.key || "";
    if (!isLoc && t.placeholder_expert_key) inpK.placeholder = t.placeholder_expert_key;

    refreshDatalistForPreset(pKey, "dl-pr-modal", eng.url || "");
    _syncPrModalStatus(idx);
    document.getElementById("pr-engine-modal").classList.add("open");
  }

  function closePrEngineModal() {
    ACTIVE_PR_EDIT_IDX = -1;
    const modal = document.getElementById("pr-engine-modal");
    if (modal) modal.classList.remove("open");
    renderPrEngines();
  }

  function onPrModalPresetChange() {
    const idx = ACTIVE_PR_EDIT_IDX;
    if (idx < 0 || !PR_ENGINES[idx]) return;
    const pk = document.getElementById("pr-m-preset").value;
    PR_ENGINES[idx].preset = pk;
    if (pk === "local") {
      PR_ENGINES[idx].url = (document.getElementById("api-url").value || "http://127.0.0.1:1234/v1").trim();
      PR_ENGINES[idx].model = (document.getElementById("model-id").value || "").trim();
      PR_ENGINES[idx].key = (document.getElementById("api-key").value || "local").trim();
    } else {
      const found = PRESET_OPTIONS.find(p => p.key === pk);
      if (found && found.url) {
        PR_ENGINES[idx].url = found.url;
        const verified = getVerifiedForUrl(found.url);
        PR_ENGINES[idx].model = PROVIDER_CUSTOM_MODELS[pk] || verified[0] || found.model || "";
        const remKey = PROVIDER_KEYS[pk] ?? (pk === "gemini" ? (PROVIDER_KEYS["gemini_flash"] || PROVIDER_KEYS["gemini_4_neon"]) : undefined);
        if (remKey !== undefined) PR_ENGINES[idx].key = remKey;
      }
    }
    persistPrEngines();
    openPrEngineModal(idx);
    renderPrEngines();
    checkPrSingleStatus(idx);
  }

  async function onPrModalModelChange() {
    const idx = ACTIVE_PR_EDIT_IDX;
    if (idx < 0 || !PR_ENGINES[idx]) return;
    const val = (document.getElementById("pr-m-model").value || "").trim();
    PR_ENGINES[idx].model = val;
    if (PR_ENGINES[idx].preset && PR_ENGINES[idx].preset !== "local" && val) {
      PROVIDER_CUSTOM_MODELS[PR_ENGINES[idx].preset] = val;
      await pywebview.api.save_provider_model(PR_ENGINES[idx].preset, val);
    }
    persistPrEngines();
    renderPrEngines();
    checkPrSingleStatus(idx);
  }

  function onPrModalUrlChange() {
    const idx = ACTIVE_PR_EDIT_IDX;
    if (idx < 0 || !PR_ENGINES[idx]) return;
    PR_ENGINES[idx].url = (document.getElementById("pr-m-url").value || "").trim();
    persistPrEngines();
    renderPrEngines();
    checkPrSingleStatus(idx);
  }

  async function onPrModalKeyChange() {
    const idx = ACTIVE_PR_EDIT_IDX;
    if (idx < 0 || !PR_ENGINES[idx]) return;
    const val = (document.getElementById("pr-m-key").value || "").trim();
    PR_ENGINES[idx].key = val;
    if (PR_ENGINES[idx].preset && PR_ENGINES[idx].preset !== "local") {
      PROVIDER_KEYS[PR_ENGINES[idx].preset] = val;
      await pywebview.api.save_provider_key(PR_ENGINES[idx].preset, val);
    }
    persistPrEngines();
    checkPrSingleStatus(idx);
  }

  function removePrEngineFromModal() {
    const idx = ACTIVE_PR_EDIT_IDX;
    closePrEngineModal();
    if (idx >= 0) removePrEngine(idx);
  }

  async function fetchModelsForPrModal(btnEl) {
    if (ACTIVE_PR_EDIT_IDX < 0) return;
    await fetchModelsForPr(ACTIVE_PR_EDIT_IDX, "dl-pr-modal", btnEl);
    if (PR_ENGINES[ACTIVE_PR_EDIT_IDX]) {
      document.getElementById("pr-m-model").value = PR_ENGINES[ACTIVE_PR_EDIT_IDX].model || "";
    }
  }

  async function testEngineForPrModal(btnEl) {
    if (ACTIVE_PR_EDIT_IDX < 0) return;
    await testEngineForPr(ACTIVE_PR_EDIT_IDX, btnEl);
  }

  function addPrEngine(presetKey = "gemini", openModalAfter = false) {
    let entry;
    if (presetKey === "local") {
      entry = {
        preset: "local",
        model: (document.getElementById("model-id").value || "google/gemma-4-12b").trim(),
        url: (document.getElementById("api-url").value || "http://127.0.0.1:1234/v1").trim(),
        key: (document.getElementById("api-key").value || "local").trim(),
      };
    } else {
      const usedKeys = new Set(PR_ENGINES.map(e => e.preset));
      let pk = presetKey;
      if (usedKeys.has(pk)) {
        const order = ["gemini", "cohere", "zai", "nvidia", "mistral", "openrouter", "groq", "cerebras"];
        pk = order.find(k => !usedKeys.has(k)) || "custom";
      }
      const found = PRESET_OPTIONS.find(p => p.key === pk);
      const url = (found && found.url) ? found.url : "";
      const verified = getVerifiedForUrl(url);
      const remKey = PROVIDER_KEYS[pk] ?? (pk === "gemini" ? (PROVIDER_KEYS["gemini_flash"] || PROVIDER_KEYS["gemini_4_neon"]) : "");
      entry = {
        preset: pk,
        model: PROVIDER_CUSTOM_MODELS[pk] || verified[0] || (found && found.model) || "",
        url: url,
        key: remKey || "",
      };
    }
    PR_ENGINES.push(entry);
    const newIdx = PR_ENGINES.length - 1;
    persistPrEngines();
    renderPrEngines();
    if (openModalAfter) openPrEngineModal(newIdx);
    checkPrSingleStatus(newIdx);
  }

  function removePrEngine(idx) {
    PR_ENGINES.splice(idx, 1);
    PR_STATUSES = {};
    persistPrEngines();
    renderPrEngines();
    checkPrOnlyStatus();
  }

  function importPrEnginesFromMainTab() {
    const candidates = [
      { url: document.getElementById("api-url").value, model: document.getElementById("model-id").value, key: document.getElementById("api-key").value, preset: "local" },
      { url: document.getElementById("expert-api-url").value, model: document.getElementById("expert-model-id").value, key: document.getElementById("expert-api-key").value },
    ];
    if (document.getElementById("use-expert2").checked) {
      candidates.push({ url: document.getElementById("expert2-api-url").value, model: document.getElementById("expert2-model-id").value, key: document.getElementById("expert2-api-key").value });
    }
    const existingSigs = new Set(PR_ENGINES.map(e => `${(e.url || "").trim().replace(/\/+$/, "").toLowerCase()}|${(e.model || "").trim().toLowerCase()}`));
    let added = 0;
    candidates.forEach(c => {
      const u = (c.url || "").trim();
      const m = (c.model || "").trim();
      const k = (c.key || "").trim();
      if (!u || !m || u.toLowerCase().includes("translate.googleapis.com") || m.toLowerCase() === "google-translate") return;
      if (!u.toLowerCase().startsWith("http://") && (!k || ["local", "none", "free"].includes(k.toLowerCase()))) return;
      const sig = `${u.replace(/\/+$/, "").toLowerCase()}|${m.toLowerCase()}`;
      if (existingSigs.has(sig)) return;
      existingSigs.add(sig);
      PR_ENGINES.push({ preset: c.preset || detectPrPresetKey(u, m), model: m, url: u, key: k || "local" });
      added++;
    });
    if (added > 0) {
      persistPrEngines();
      renderPrEngines();
      checkPrOnlyStatus();
    }
  }

  function _updatePrCardStatusDOM(idx, st) {
    PR_STATUSES[idx] = st;
    const eng = PR_ENGINES[idx];
    const card = document.getElementById(`pr-hex-card-${idx}`);
    if (card && eng) {
      const curPrMode = document.getElementById("pr-only-mode")?.value || "cloud";
      const isActiveMode = _isPrEngineActiveInMode(eng, curPrMode);
      card.className = "hex-card-wrap " + _prHexStatusClass(idx, isActiveMode);
      const t = STATE.i18n || {};
      card.setAttribute(
        "data-tip-body",
        `Model: ${eng.model || "—"}\nURL: ${eng.url || "—"}\nStatus: ${_statusText(st)}\n\n${t.tip_click_gear || "Click ⚙ to configure model, URL, API key or remove."}`
      );
    }
    _syncPrModalStatus(idx);
    _updatePrModeLeds();
  }

  async function checkPrSingleStatus(idx) {
    const eng = PR_ENGINES[idx];
    if (!eng) return;
    _updatePrCardStatusDOM(idx, { checking: true });
    const isLoc = eng.preset === "local" || (eng.url || "").trim().toLowerCase().startsWith("http://");
    const res = await pywebview.api.check_engines([{ key: "k", url: eng.url, api_key: eng.key, model_id: eng.model, is_local: isLoc }]);
    if (res && res.k) _updatePrCardStatusDOM(idx, res.k);
  }

  async function checkPrOnlyStatus() {
    if (!PR_ENGINES.length) return;
    const targets = PR_ENGINES.map((eng, idx) => {
      _updatePrCardStatusDOM(idx, { checking: true });
      const isLoc = eng.preset === "local" || (eng.url || "").trim().toLowerCase().startsWith("http://");
      return { key: String(idx), url: eng.url, api_key: eng.key, model_id: eng.model, is_local: isLoc };
    });
    const results = await pywebview.api.check_engines(targets);
    if (results) {
      for (const [k, st] of Object.entries(results)) {
        _updatePrCardStatusDOM(Number(k), st);
      }
    }
  }

  async function fetchModelsForPr(idx, dlId, btnEl) {
    const eng = PR_ENGINES[idx];
    if (!eng) return;
    const isLoc = eng.preset === "local" || (eng.url || "").trim().toLowerCase().startsWith("http://");
    if (btnEl) btnEl.disabled = true;
    _updatePrCardStatusDOM(idx, { checking: true });
    try {
      const res = await pywebview.api.fetch_models(eng.url, eng.key, eng.preset || "custom", isLoc);
      if (res && res.ok && Array.isArray(res.models) && res.models.length > 0) {
        PROVIDER_MODELS_CACHE[eng.preset || "custom"] = res.models;
        renderDatalist(dlId, res.models, getVerifiedForUrl(eng.url));
        if (!eng.model) {
          PR_ENGINES[idx].model = res.models[0];
          persistPrEngines();
          renderPrEngines();
        }
        _updatePrCardStatusDOM(idx, { ok: true, detail: `pobrano ${res.models.length} modeli` });
        appendLog(`🔄 [Korekta #${idx + 1}] Pobrano ${res.models.length} modeli z API.\n`);
      } else {
        const det = (res && res.detail) ? res.detail : "brak listy modeli";
        _updatePrCardStatusDOM(idx, { ok: false, detail: det });
        appendLog(`⚠️ [Korekta #${idx + 1}] Nie udało się pobrać modeli: ${det}\n`);
      }
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  async function testEngineForPr(idx, btnEl) {
    const eng = PR_ENGINES[idx];
    if (!eng) return;
    const isLoc = eng.preset === "local" || (eng.url || "").trim().toLowerCase().startsWith("http://");
    if (btnEl) btnEl.disabled = true;
    _updatePrCardStatusDOM(idx, { checking: true });
    try {
      const res = await pywebview.api.test_engine(eng.url, eng.key, eng.model, isLoc);
      if (res) {
        _updatePrCardStatusDOM(idx, res);
        if (res.ok) {
          if (!isLoc && Array.isArray(res.verified_models) && res.verified_models.length) {
            const cleanU = (eng.url || "").trim().replace(/\/+$/, "");
            if (!VERIFIED_PROVIDERS[cleanU]) VERIFIED_PROVIDERS[cleanU] = { name: cleanU, models: [] };
            VERIFIED_PROVIDERS[cleanU].models = res.verified_models;
          }
          appendLog(`⚡ Test [Korekta #${idx + 1} · ${eng.model}]: ✅ ${res.detail}\n`);
        } else {
          appendLog(`⚡ Test [Korekta #${idx + 1} · ${eng.model}]: ❌ ${res.detail}${res.raw_error ? " | " + res.raw_error : ""}\n`);
        }
      }
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  function updatePrOnlyPanel() {
    renderPrEngines();
    checkPrOnlyStatus();
  }

  async function startProofreadOnly() {
    const target_lang = document.getElementById("pr-only-lang").value || document.getElementById("target-lang").value || "pl";
    const payload = {
      ...collectEnginePayload(target_lang),
      proofread_only: true,
      pr_only_engines: PR_ENGINES,
      pr_only_mode: document.getElementById("pr-only-mode")?.value || "cloud",
      pr_only_parallel_gpu: document.getElementById("pr-only-parallel-gpu").checked,
      chunk_size: parseInt(document.getElementById("chunk-size").value, 10) || 5,
      translate_from_p1: document.getElementById("translate-from-p1").checked,
      use_glossary: document.getElementById("use-glossary").checked,
      auto_update_glossary: false,
      auto_scan_choice: null,
      glossary_text: document.getElementById("glossary-text").value,
      log_retention_days: parseInt(document.getElementById("log-retention-days").value, 10),
      translate_title: false,
      send_email: document.getElementById("send-email").checked,
      email: document.getElementById("email-user").value,
      password: document.getElementById("email-pass").value,
    };
    if (!(await mdlBeforeStart(payload))) return;
    const res = await pywebview.api.start_translation(payload);
    if (res && res.error) alert(res.error);
  }
  async function startRebuildOnly() {
    const target_lang = document.getElementById("pr-only-lang").value || document.getElementById("target-lang").value || "pl";
    const payload = {
      ...collectEnginePayload(target_lang),
      rebuild_only: true,
      proofread_only: false,
      pr_only_mode: document.getElementById("pr-only-mode")?.value || "cloud",
      pr_only_engines: PR_ENGINES,
      chunk_size: parseInt(document.getElementById("chunk-size").value, 10) || 5,
      translate_from_p1: document.getElementById("translate-from-p1").checked,
      use_glossary: document.getElementById("use-glossary").checked,
      auto_update_glossary: false,
      auto_scan_choice: null,
      glossary_text: document.getElementById("glossary-text").value,
      log_retention_days: parseInt(document.getElementById("log-retention-days").value, 10),
      translate_title: document.getElementById("translate-title").checked,
      send_email: document.getElementById("send-email").checked,
      email: document.getElementById("email-user").value,
      password: document.getElementById("email-pass").value,
    };
    const vplan = await resolveVersionPlan(target_lang, payload.ai_mode, true);
    if (vplan === null) return;
    payload.version_plan = vplan;
    if (!(await mdlBeforeStart(payload))) return;
    const res = await pywebview.api.start_translation(payload);
    if (res && res.error) alert(res.error);
  }
  async function stopTranslation() {
    if (confirm(STATE.i18n.confirm_stop)) await pywebview.api.stop_translation();
  }

  async function openModal(kind) {
    const t = STATE.i18n;
    const titleEl = document.getElementById('modal-title');
    const bodyEl = document.getElementById('modal-body');
    if (kind === 'version') { titleEl.textContent = t.version_title; bodyEl.textContent = await pywebview.api.get_version_info(); }
    else if (kind === 'guide') { titleEl.textContent = t.guide_title; bodyEl.textContent = t.guide_content; }
    else if (kind === 'manual') { titleEl.textContent = t.manual_title || '📘 User Guide'; bodyEl.textContent = await pywebview.api.get_manual_info(); }
    else if (kind === 'security') { titleEl.textContent = t.sec_title; bodyEl.textContent = t.sec_content; }
    else if (kind === 'about') { titleEl.textContent = t.about_title; bodyEl.textContent = t.about_bio; }
    else if (kind === 'license') { titleEl.textContent = t.license_title; bodyEl.textContent = await pywebview.api.get_license_text(); }
    else if (kind === 'scenarios') { titleEl.textContent = t.scenarios_title || '🧭 When to use Repair (No AI) vs AI Proofread'; bodyEl.textContent = t.scenarios_content || ''; }
    document.getElementById('modal').classList.add('open');
  }
  function closeModal() { document.getElementById('modal').classList.remove('open'); }

  // ---- v1.8.1 / v2.2: okno „Profil książki” + tryb AUTO / MANUAL i Matryca Narzędzi ON/OFF ----
  let BP_STATE = null;
  const STAGE_TOOL_META = [
    ['vision_direct_latex', 'bp_tool_vision_latex', '👁️ Vision + LaTeX (≥50% formulas — skips slow Docling)'],
    ['docling_ocr', 'bp_tool_docling_ocr', '📄 Docling OCR (scanned pages without text layer)'],
    ['pdf_script_restore', 'bp_tool_scripts', 'ⁿ Super/subscripts from PDF layout (H₂O, 10⁻¹⁵)'],
    ['careful_filters', 'bp_tool_careful', '🛡️ Careful layout filters (equations, tables, steps)'],
    ['vector_crop', 'bp_tool_vector', '📐 Vector diagram cropping from PDF'],
    ['aiocr_labels', 'bp_tool_aiocr', '🖼️ Illustration label translation (AIOCR / RapidOCR)'],
    ['skip_dense_charts', 'bp_tool_dense', '🧩 Protect dense reference charts (>150 micro-labels)'],
  ];

  function renderVisionAuditControlUI() {
    const t = STATE.i18n || {};
    const isManual = (STATE.vision_audit_control || 'auto') === 'manual';
    const badge = document.getElementById('btn-audit-ctrl');
    if (badge) {
      badge.textContent = isManual ? (t.audit_ctrl_manual_short || 'MANUAL') : (t.audit_ctrl_auto_short || 'AUTO');
      badge.classList.toggle('is-manual', isManual);
      badge.classList.toggle('is-auto', !isManual);
    }
    const planBtn = document.getElementById('btn-plan-tools-mode');
    if (planBtn) {
      planBtn.classList.toggle('active', !isManual);
      planBtn.textContent = isManual
        ? (t.plan_tools_manual || '🎛️ Narzędzia: MANUAL')
        : (t.plan_tools_auto || '🤖 Narzędzia: AUTO');
    }
  }

  async function toggleVisionAuditControl(ev) {
    if (ev) { ev.preventDefault(); ev.stopPropagation(); }
    const next = (STATE.vision_audit_control || 'auto') === 'manual' ? 'auto' : 'manual';
    STATE.vision_audit_control = next;
    renderVisionAuditControlUI();
    if (PLAN_STATE.stages && PLAN_STATE.stages.length) {
      renderBookPlanPanel({
        has_plan: true,
        autopilot: STATE.autopilot !== false,
        vision_audit_control: next,
        paused: PLAN_STATE.paused,
        paused_stage: PLAN_STATE.paused_stage,
        md_path: PLAN_STATE.md_path,
        report_path: PLAN_STATE.report_path,
        book_title: PLAN_STATE.book_title,
        total_pages: PLAN_STATE.total_pages,
        total_chunks: PLAN_STATE.total_chunks,
        stages: PLAN_STATE.stages,
      });
    }
    try { await pywebview.api.set_vision_audit_control(next); } catch (e) {}
  }

  function setBpModalMode(mode) {
    if (!BP_STATE) return;
    const t = STATE.i18n || {};
    const m = mode === 'auto' ? 'auto' : 'manual';
    BP_STATE.mode = m;
    document.getElementById('bp-btn-mode-auto')?.classList.toggle('active', m === 'auto');
    document.getElementById('bp-btn-mode-manual')?.classList.toggle('active', m === 'manual');
    const hintEl = document.getElementById('bp-auto-hint');
    const recsEl = document.getElementById('bp-recs');
    const toolsBox = document.getElementById('bp-tools-box');
    if (hintEl) {
      hintEl.style.display = m === 'auto' ? 'block' : 'none';
      hintEl.textContent = t.bp_auto_desc || '🤖 AUTO mode: Vision Audit autonomously activates needed tools and extinguishes unnecessary ones for each page range.';
    }
    if (recsEl) recsEl.style.opacity = m === 'auto' ? '0.72' : '1';
    if (toolsBox) toolsBox.style.opacity = m === 'auto' ? '0.72' : '1';
    document.querySelectorAll('#bp-recs input, #bp-tools input').forEach(inp => { inp.disabled = (m === 'auto'); });
  }

  function showBookProfile(d) {
    const t = STATE.i18n || {};
    const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
    const esc = (v) => String(v).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
    if (BP_STATE && BP_STATE.timer) clearInterval(BP_STATE.timer);
    const initMode = d.control_mode === 'auto' ? 'auto' : 'manual';
    BP_STATE = {
      answer: d.answer,
      recs: d.recs || [],
      tools: d.tools || {},
      mode: initMode,
      left: parseInt(d.timeout || 120, 10) - 5,
      timer: null,
    };
    set('bp-title', t.bp_title || '👁️ Book profile — Vision Audit & tool matrix');
    set('bp-book', d.book || '');
    set('bp-intro', t.bp_intro || 'Vision Audit inspected the book and prepared a tool plan. Switch tools ON/OFF in MANUAL mode or let AUTO run autonomously.');
    set('bp-keep', t.bp_keep || 'Keep my settings');
    set('bp-apply-auto', t.bp_apply_auto || '🤖 Switch to AUTO & start');
    set('bp-apply', t.bp_apply || '✅ Apply');
    set('bp-btn-mode-auto', t.bp_mode_auto_btn || '🤖 AUTO (autonomous)');
    set('bp-btn-mode-manual', t.bp_mode_manual_btn || '🎛️ MANUAL (toggle tools ON/OFF)');
    set('bp-tools-title', t.bp_tools_title || '🛠️ Pipeline tools (checked = ON / unchecked = OFF):');
    const kind = t['bp_kind_' + (d.kind || 'unknown')] || d.kind || '?';
    const yes = t.bp_yes || 'yes', no = t.bp_no || 'no';
    const pages = (a) => (a && a.length) ? a.join(', ') : '—';
    const facts = [
      [t.bp_f_kind || 'Book type', kind],
      [t.bp_f_cover || 'Cover on page 1', d.has_cover ? yes : no],
      [t.bp_f_formulas || 'Pages with formulas', Math.round(100 * (d.formula_share || 0)) + '%'],
      [t.bp_f_figures || 'Figures (in sampled pages)', d.figures || 0],
      [t.bp_f_toc || 'Table of contents (pages)', pages(d.toc_pages)],
      [t.bp_f_imprint || 'Imprint page (kept untranslated)', pages(d.imprint_pages)],
      [t.bp_f_engine || 'Vision model', d.engine || '?'],
    ];
    if ((d.scanned_pages || 0) >= 2) facts.push([t.bp_f_scan || 'Scanned pages (no text layer)', d.scanned_pages]);
    if ((d.two_column_pages || 0) >= 2) facts.push([t.bp_f_cols || 'Two-column pages', d.two_column_pages]);
    if (d.audit_estimate) facts.push([t.bp_f_audit_est || 'Audit Vision time', d.audit_estimate]);
    if (d.estimate) facts.push([t.bp_f_estimate || 'Estimated time / cost', d.estimate]);
    document.getElementById('bp-facts').innerHTML = facts.map(([k, v]) => '<b>' + esc(k) + ':</b> ' + esc(v)).join('<br>');
    const rangesEl = document.getElementById('bp-ranges');
    if (rangesEl) {
      const rngs = Array.isArray(d.ranges) ? d.ranges : [];
      if (rngs.length) {
        rangesEl.style.display = 'block';
        rangesEl.innerHTML = '<b style="color:#7dd3fc;">🧭 ' + esc(t.bp_ranges_title || 'Zakresy jednorodne książki') + ':</b><div style="margin-top:4px; line-height:1.5;">' + rngs.map(r => '• ' + esc(r)).join('<br>') + '</div>';
      } else {
        rangesEl.style.display = 'none';
        rangesEl.innerHTML = '';
      }
    }
    const planEl = document.getElementById('bp-plan');
    if (planEl) {
      const stg = Array.isArray(d.plan_stages) ? d.plan_stages : [];
      if (stg.length) {
        planEl.style.display = 'block';
        planEl.innerHTML = '<b style="color:#38bdf8;">🎬 ' + esc(t.bp_plan_title || 'Plan etapowy książki (Reżyser)') + ':</b><div style="margin-top:5px; line-height:1.55;">' + stg.map(s => {
          const tl = s.tools_text ? '<div style="color:#6ee7b7; font-size:11px; margin-left:10px;">🛠️ ' + esc(s.tools_text) + '</div>' : '';
          return '<div><b>[' + esc(s.id || '') + '] ' + esc(s.title || '') + '</b> — <span style="color:#94a3b8;">' + esc(s.recipe || '') + '</span>' + tl + '</div>';
        }).join('') + '</div>';
      } else {
        planEl.style.display = 'none';
        planEl.innerHTML = '';
      }
    }
    const fb = {
      start_p2: '📄 Translate from page 2 (page 1 is the cover)',
      start_p1: '📄 Translate from page 1 (no cover)',
      scientific: '🧪 Turn on scientific mode (formulas as maths notation)',
      no_toc_numbers: '🔢 Turn off TOC numbering (the book has its own “Chapter I, II…”)',
      careful_filters: '🛡️ Careful layout filters (keep similar sentences in calculations and procedures)',
      translate_image_labels: '🖼️ Translate text labels inside illustrations (Vision beta, ≥85% confidence gate)',
    };
    document.getElementById('bp-recs').innerHTML = BP_STATE.recs.length
      ? BP_STATE.recs.map(k => '<label class="check-row" style="font-size:12.5px;"><input type="checkbox" class="bp-chk" value="' + esc(k) + '" checked><span>' + esc(t['bp_rec_' + k] || fb[k] || k) + '</span></label>').join('')
      : '<i>' + esc(t.bp_none || 'No global setting changes needed — see stage tools below.') + '</i>';
    const toolsEl = document.getElementById('bp-tools');
    if (toolsEl) {
      const tm = BP_STATE.tools || {};
      toolsEl.innerHTML = STAGE_TOOL_META.map(([tKey, i18nKey, fbLbl]) => {
        const isOn = tm[tKey] !== undefined ? !!tm[tKey] : false;
        return '<label class="check-row" style="font-size:12px; color:#e2f1ff;"><input type="checkbox" class="bp-tool-chk" value="' + esc(tKey) + '"' + (isOn ? ' checked' : '') + '><span>' + esc(t[i18nKey] || fbLbl) + '</span></label>';
      }).join('');
    }
    setBpModalMode(initMode);
    const tick = () => {
      set('bp-timer', (t.bp_timer || 'Without an answer the recommendations are applied in {n} s.').replace('{n}', Math.max(0, BP_STATE.left)));
      if (BP_STATE.left-- <= 0) answerBookProfile(true, '');
    };
    tick();
    BP_STATE.timer = setInterval(tick, 1000);
    document.getElementById('bp-modal').classList.add('open');
  }
  async function answerBookProfile(apply, forceMode = '') {
    if (!BP_STATE) return;
    const st = BP_STATE; BP_STATE = null;
    if (st.timer) clearInterval(st.timer);
    const chosenMode = forceMode || st.mode || 'manual';
    const keys = apply ? Array.from(document.querySelectorAll('#bp-recs .bp-chk')).filter(c => c.checked).map(c => c.value) : [];
    const toolsMap = {};
    if (apply && chosenMode === 'manual') {
      document.querySelectorAll('#bp-tools .bp-tool-chk').forEach(c => { toolsMap[c.value] = !!c.checked; });
    }
    if (chosenMode === 'auto' || chosenMode === 'manual') {
      STATE.vision_audit_control = chosenMode;
      renderVisionAuditControlUI();
    }
    document.getElementById('bp-modal').classList.remove('open');
    try { await pywebview.api.answer_book_profile(st.answer, keys, toolsMap, chosenMode); } catch (e) {}
  }

  // ---- PRO 6 (Podetap 5A): Panel „Plan książki” (Reżyser & Autopilot) ----
  let PLAN_STATE = { selected_stage_id: '', stages: [], paused: false, paused_stage: '', md_path: '', report_path: '' };

  function _planStatusIcon(st) {
    const s = String(st?.status || ' ');
    if (s === '>') return '▶';
    if (s === 'x') return '✅';
    if (s === '!') return '❌';
    return '⏳';
  }

  function _extractStageScore(st) {
    if (typeof st?.score === 'number' && !isNaN(st.score)) return Math.round(st.score);
    const m = String(st?.result_line || '').match(/ocena\s+(\d{1,3})\/100/i);
    return m ? parseInt(m[1], 10) : null;
  }

  function _planScoreBadgeHtml(st, esc) {
    if (st?.skipped) return '<span class="plan-score-badge plan-score-none">' + esc((STATE.i18n || {}).plan_skipped || 'skipped') + '</span>';
    const sc = _extractStageScore(st);
    if (sc === null) return '';
    const cls = sc >= 80 ? 'plan-score-good' : (sc >= 60 ? 'plan-score-mid' : 'plan-score-low');
    return '<span class="plan-score-badge ' + cls + '">' + esc(sc + '/100') + '</span>';
  }

  function renderPlanAutopilotButton() {
    const btn = document.getElementById('btn-plan-autopilot');
    if (!btn) return;
    const on = STATE.autopilot !== false;
    btn.classList.toggle('active', on);
    const ti = STATE.i18n || {};
    btn.textContent = on ? (ti.plan_autopilot_on || '🤖 Autopilot: ON') : (ti.plan_autopilot_off || '✋ Autopilot: OFF');
  }

  function selectPlanStage(stageId) {
    PLAN_STATE.selected_stage_id = String(stageId || '');
    document.querySelectorAll('#plan-stages-list .plan-stage-row').forEach(el => {
      el.classList.toggle('selected', el.getAttribute('data-stage-id') === PLAN_STATE.selected_stage_id);
    });
  }

  const PLAN_TOOL_CHIPS = [
    ['vision_direct_latex', '👁️ Vision+LaTeX'],
    ['docling_ocr', '📄 OCR'],
    ['pdf_script_restore', 'ⁿ Indeksy'],
    ['careful_filters', '🛡️ Filtry'],
    ['aiocr_labels', '🖼️ AIOCR'],
  ];

  async function toggleStageToolChip(stageId, toolKey, nextEnabled) {
    if ((STATE.vision_audit_control || 'auto') !== 'manual') return;
    try {
      const lang = document.getElementById('target-lang')?.value || 'pl';
      const res = await pywebview.api.set_plan_stage_tool(stageId, toolKey, !!nextEnabled, lang);
      if (res && res.ok) renderBookPlanPanel(res);
    } catch (e) {}
  }

  function renderBookPlanPanel(data) {
    const esc = (v) => String(v ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
    if (typeof data?.autopilot === 'boolean') STATE.autopilot = data.autopilot;
    if (data?.vision_audit_control === 'manual' || data?.vision_audit_control === 'auto') {
      STATE.vision_audit_control = data.vision_audit_control;
    }
    renderPlanAutopilotButton();
    renderVisionAuditControlUI();

    PLAN_STATE.paused = !!data?.paused;
    PLAN_STATE.paused_stage = data?.paused_stage || '';
    PLAN_STATE.md_path = data?.md_path || '';
    PLAN_STATE.report_path = data?.report_path || '';
    PLAN_STATE.book_title = data?.book_title || '';
    PLAN_STATE.total_pages = data?.total_pages || 0;
    PLAN_STATE.total_chunks = data?.total_chunks || 0;
    PLAN_STATE.stages = Array.isArray(data?.stages) ? data.stages : [];

    const contBtn = document.getElementById('btn-plan-continue');
    if (contBtn) contBtn.disabled = !PLAN_STATE.paused;

    const banner = document.getElementById('plan-pause-banner');
    if (banner) {
      if (PLAN_STATE.paused) {
        banner.style.display = 'block';
        banner.textContent = ((STATE.i18n || {}).plan_paused || '⏸️ Stage {stage} is ready — click “▶️ Continue” to go to the next stage.').replace('{stage}', PLAN_STATE.paused_stage || '?');
      } else {
        banner.style.display = 'none';
        banner.textContent = '';
      }
    }

    const metaEl = document.getElementById('plan-book-meta');
    const listEl = document.getElementById('plan-stages-list');
    if (!listEl) return;

    if (!data?.has_plan || !PLAN_STATE.stages.length) {
      if (metaEl) metaEl.textContent = (STATE.i18n || {}).plan_none || 'No plan for this book yet — it is created automatically after the Director’s audit.';
      listEl.innerHTML = '';
      return;
    }

    if (metaEl) {
      const ti = STATE.i18n || {};
      metaEl.textContent = '📘 ' + (data.book_title || ti.plan_book || 'Book') + ' · ' + (ti.plan_stages || 'stages') + ': ' + PLAN_STATE.stages.length +
        (data.total_pages ? (' · ' + (ti.plan_pages || 'pages') + ': ' + data.total_pages) : '') +
        (data.total_chunks ? (' · ' + (ti.plan_chunks || 'chunks') + ': ' + data.total_chunks) : '');
    }

    if (!PLAN_STATE.selected_stage_id || !PLAN_STATE.stages.some(s => String(s.id) === PLAN_STATE.selected_stage_id)) {
      const firstFailedOr2x = PLAN_STATE.stages.find(s => s.status === '!') ||
        PLAN_STATE.stages.find(s => String(s.id || '').startsWith('2')) ||
        PLAN_STATE.stages[0];
      PLAN_STATE.selected_stage_id = firstFailedOr2x ? String(firstFailedOr2x.id) : '';
    }

    listEl.innerHTML = PLAN_STATE.stages.map(st => {
      const sid = String(st.id || '');
      const ico = _planStatusIcon(st);
      const isSel = sid === PLAN_STATE.selected_stage_id;
      const rowCls = 'plan-stage-row' +
        (isSel ? ' selected' : '') +
        (st.status === '>' ? ' running' : '') +
        (st.status === '!' ? ' failed' : '');
      const hasChunks = Array.isArray(st.chunks) && st.chunks.length > 0;
      const retryMini = hasChunks
        ? ' <button type="button" class="btn-mini" style="padding:1px 6px; font-size:10.5px;" onclick="event.stopPropagation(); retryPlanStageById(\'' + esc(sid) + '\')">🔁</button>'
        : '';
      const resTxt = (st.result_line && st.result_line !== '—') ? ('<div class="plan-stage-sub" style="color:#cbd5e1;">Wynik: ' + esc(st.result_line) + '</div>') : '';
      let toolsHtml = '';
      const stTools = st?.recipe?.tools;
      const isManualCtrl = (STATE.vision_audit_control || 'auto') === 'manual';
      if (sid.startsWith('2') && stTools && typeof stTools === 'object') {
        toolsHtml = '<div class="plan-tools-chips">' + PLAN_TOOL_CHIPS.map(([tk, lbl]) => {
          const on = !!stTools[tk];
          const cls = 'plan-tool-chip' + (on ? ' on' : '') + (isManualCtrl ? ' clickable' : '');
          const clk = isManualCtrl ? (' onclick="event.stopPropagation(); toggleStageToolChip(\'' + esc(sid) + '\', \'' + esc(tk) + '\', ' + (!on) + ')"') : '';
          return '<span class="' + cls + '"' + clk + '>' + esc(lbl) + ': ' + (on ? 'ON' : 'OFF') + '</span>';
        }).join('') + '</div>';
      } else if (st.tools_text) {
        toolsHtml = '<div class="plan-stage-sub" style="color:#6ee7b7;">🛠️ ' + esc(st.tools_text) + '</div>';
      }
      return '<div class="' + rowCls + '" data-stage-id="' + esc(sid) + '" onclick="selectPlanStage(\'' + esc(sid) + '\')">' +
        '<div class="plan-stage-top">' +
          '<span>' + ico + ' [' + esc(sid) + '] ' + esc(st.title || sid) + '</span>' +
          '<span>' + _planScoreBadgeHtml(st, esc) + retryMini + '</span>' +
        '</div>' +
        '<div class="plan-stage-sub"><b>Zakres:</b> ' + esc(st.scope_text || '—') + ' · <b>Receptura:</b> ' + esc(st.recipe_text || '—') + '</div>' +
        toolsHtml +
        resTxt +
      '</div>';
    }).join('');
  }

  async function refreshBookPlan(silent = true) {
    if (!window.pywebview || !pywebview.api || !pywebview.api.get_book_plan) return;
    try {
      const lang = document.getElementById('target-lang')?.value || 'pl';
      const res = await pywebview.api.get_book_plan(lang);
      if (res && res.ok) renderBookPlanPanel(res);
    } catch (e) {
      if (!silent) console.warn('refreshBookPlan failed', e);
    }
  }

  async function togglePlanAutopilot() {
    const nextVal = !(STATE.autopilot !== false);
    STATE.autopilot = nextVal;
    renderPlanAutopilotButton();
    try { await pywebview.api.set_autopilot(nextVal); } catch (e) {}
  }

  async function continueManualPlanStage() {
    try {
      const res = await pywebview.api.continue_manual_stage('continue');
      if (res && res.ok) {
        PLAN_STATE.paused = false;
        const contBtn = document.getElementById('btn-plan-continue');
        if (contBtn) contBtn.disabled = true;
        const banner = document.getElementById('plan-pause-banner');
        if (banner) banner.style.display = 'none';
      }
    } catch (e) {}
  }

  function onPlanStagePaused(d) {
    PLAN_STATE.paused = true;
    PLAN_STATE.paused_stage = d?.stage_id || '';
    switchTab('plan');
    refreshBookPlan(true);
  }

  async function onAuditModeAsk(d) {
    if (!d || !d.answer) return;
    const ti = STATE.i18n || {};
    const useFull = confirm(
      (ti.plan_big_book || 'Large book ({pages} pages > 800).').replace('{pages}', d.total_pages || '?') + '\n\n' +
      (ti.plan_big_book_ok || 'OK = full Vision audit of all pages (recommended for exact ranges)') + '\n' +
      (ti.plan_big_book_cancel || 'Cancel = quick audit (~21 pages)')
    );
    try { await pywebview.api.answer_audit_mode(d.answer, useFull ? 'full' : 'fast'); } catch (e) {}
  }

  async function retryPlanStageById(stageId) {
    if (!stageId) return;
    const lang = document.getElementById('target-lang')?.value || 'pl';
    const res = await pywebview.api.retry_plan_stage(stageId, lang);
    if (res && res.ok) {
      appendLog('\n🔁 ' + (res.message || ('Zresetowano etap ' + stageId)) + '\n');
      refreshBookPlan(true);
    } else if (res && res.error) {
      alert(res.error);
    }
  }

  async function retrySelectedPlanStage() {
    if (!PLAN_STATE.selected_stage_id) {
      alert((STATE.i18n || {}).plan_pick_stage || 'Pick a translation stage (2A, 2B…) in the list to retry it.');
      return;
    }
    await retryPlanStageById(PLAN_STATE.selected_stage_id);
  }

  async function openBookPlanMd() {
    const lang = document.getElementById('target-lang')?.value || 'pl';
    const res = await pywebview.api.open_book_plan_file(lang);
    if (res && !res.ok && res.error) alert(res.error);
  }

  async function openBookPlanReport() {
    const lang = document.getElementById('target-lang')?.value || 'pl';
    const res = await pywebview.api.open_book_plan_report(lang);
    if (res && !res.ok && res.error) alert(res.error);
  }

  // ---- v1.7.9: aktywacja licencji Non-Commercial ----
  let ACT_LOCKED = false;
  let ACT_STATE = { activated: false, required: false };
  function renderActivationModal() {
    const t = STATE.i18n || {};
    const st = ACT_STATE || {};
    const set = (id, v) => { const el = document.getElementById(id); if (el && v !== undefined) el.textContent = v; };
    set('act-title', t.act_title || '🔑 License activation');
    set('act-intro', t.act_intro || 'Aquarius Codex Pro is free for non-commercial use. Get a free key on aquariuscodex.com, paste it below and click Activate. The key is checked online once — after that the app works fully offline.');
    set('act-get-key', t.act_get_key || '🌐 Get a free key');
    set('act-btn', t.act_activate || '✅ Activate');
    set('act-privacy', t.act_privacy || 'Only the key itself is sent for verification — no files, logs or personal data.');
    const closeBtn = document.getElementById('act-close');
    if (closeBtn) {
      const inGrace = !st.activated && st.required && (st.grace_days_left || 0) > 0;
      closeBtn.textContent = (!st.activated && (!st.required || inGrace)) ? (t.act_later || 'Later') : (t.act_close || 'Close');
      closeBtn.style.display = ACT_LOCKED ? 'none' : '';
    }
    const box = document.getElementById('act-status-active');
    if (box) {
      if (st.activated) {
        box.style.display = '';
        box.textContent = (t.act_status_active || '✅ License active: {KEY} (since {DATE})')
          .replace('{KEY}', st.key || '').replace('{DATE}', st.activated_at || '');
      } else { box.style.display = 'none'; }
    }
    // v1.8.0: okres na aktywację (14 dni) — informacja zamiast blokady
    const gr = document.getElementById('act-grace');
    if (gr) {
      if (!st.activated && st.required) {
        const left = Math.max(0, st.grace_days_left || 0);
        gr.style.display = '';
        gr.textContent = left > 0
          ? (t.act_grace_left || '⏳ You have {DAYS} more days to activate. Until then the app works fully — get your free key on aquariuscodex.com (if it does not work today, try again tomorrow).').replace('{DAYS}', left).replace('{TOTAL}', st.grace_days || 14)
          : (t.act_grace_over || 'The {TOTAL}-day activation period has ended — get your free key to keep using the app.').replace('{TOTAL}', st.grace_days || 14);
      } else { gr.style.display = 'none'; }
    }
  }
  // ---- v1.7.9: 🐞 raport błędu ----
  async function openBugModal() {
    const t = STATE.i18n || {};
    const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
    set('bug-title', t.bug_title || '🐞 Report a bug');
    set('bug-intro', t.bug_intro || 'Describe what happened and what you expected. The end of the selected log is attached so the problem can be reproduced.');
    document.getElementById('bug-desc').placeholder = t.bug_desc_ph || 'What happened? Which book, which step, what did you click?';
    document.getElementById('bug-email').placeholder = t.bug_email_ph || 'Your e-mail (optional — only if you want a reply)';
    set('bug-include-log-lbl', t.bug_include_log || 'Attach log (API keys, e-mails and user name are masked automatically)');
    set('bug-privacy', t.bug_privacy || 'Sent: description, optional e-mail, app version, Windows/Python version and the end of the selected log. No books, PDFs or API keys.');
    set('bug-send', t.bug_send || '📨 Send');
    set('bug-close', t.bug_close || 'Close');
    set('bug-open-dir', t.bug_open_dir || '📂 Open folder');
    set('bug-msg', '');
    document.getElementById('bug-open-dir').style.display = 'none';
    document.getElementById('bug-send').disabled = false;
    const sel = document.getElementById('bug-log');
    sel.innerHTML = '';
    let logs = [];
    try { logs = await pywebview.api.list_report_logs(); } catch (e) {}
    for (const lg of (logs || [])) {
      const o = document.createElement('option');
      o.value = lg.name; o.textContent = `${lg.date} · ${lg.name}`;
      sel.appendChild(o);
    }
    if (!logs || !logs.length) {
      const o = document.createElement('option'); o.value = ''; o.textContent = t.bug_no_logs || '(no logs in logs/)'; sel.appendChild(o);
    }
    document.getElementById('bug-modal').classList.add('open');
    bugPreviewLog();
    setTimeout(() => document.getElementById('bug-desc')?.focus(), 50);
  }
  function closeBugModal() { document.getElementById('bug-modal').classList.remove('open'); }
  // v1.8.0: 🐞 przy logach — okno zgłoszenia z logiem bieżącej sesji i ostatnią linią błędu
  function lastLogErrorLine() {
    const rows = Array.from(document.querySelectorAll('#log-content .log-line'));
    const re = /❌|Traceback|Exception|Error|BŁĄD|Błąd|KRYTYCZN|CRITICAL|ОШИБКА|错误/;
    for (let i = rows.length - 1; i >= 0; i--) {
      const msg = (rows[i].querySelector('.log-msg')?.textContent ?? rows[i].textContent ?? '').trim();
      if (msg && re.test(msg)) return msg.slice(0, 400);
    }
    return '';
  }
  async function openBugModalFromLogs() {
    const t = STATE.i18n || {};
    const errLine = lastLogErrorLine();
    await openBugModal();
    const desc = document.getElementById('bug-desc');
    if (desc && !desc.value.trim() && errLine) {
      desc.value = (t.bug_prefill || 'Last error in the log:') + '\n' + errLine + '\n\n';
      desc.focus(); desc.setSelectionRange(desc.value.length, desc.value.length);
    }
  }
  async function bugPreviewLog() {
    const on = document.getElementById('bug-include-log').checked;
    const name = document.getElementById('bug-log').value;
    const pv = document.getElementById('bug-log-preview');
    document.getElementById('bug-log').disabled = !on;
    pv.style.display = on ? '' : 'none';
    if (!on || !name) { pv.value = ''; return; }
    try { pv.value = await pywebview.api.preview_report_log(name); } catch (e) { pv.value = ''; }
    pv.scrollTop = pv.scrollHeight;
  }
  async function sendBugReport() {
    const t = STATE.i18n || {};
    const msg = document.getElementById('bug-msg');
    const btn = document.getElementById('bug-send');
    const desc = (document.getElementById('bug-desc').value || '').trim();
    if (desc.length < 5) { msg.style.color = '#fbbf24'; msg.textContent = t.bug_err_description || '⚠️ Please describe the problem (at least a few words).'; return; }
    btn.disabled = true;
    msg.style.color = '#cde4f7'; msg.textContent = t.bug_sending || '⏳ Sending the report…';
    let res = null;
    try {
      res = await pywebview.api.send_bug_report(desc, document.getElementById('bug-email').value || '',
        document.getElementById('bug-log').value || '', document.getElementById('bug-include-log').checked);
    } catch (e) { res = { code: 'server' }; }
    const code = (res && res.code) || 'server';
    if (code === 'ok') {
      msg.style.color = '#86efac';
      msg.textContent = (t.bug_ok || '✅ Thank you! Report #{ID} has been sent.').replace('{ID}', res.id || '');
      return;
    }
    btn.disabled = false;
    msg.style.color = '#fbbf24';
    const base = code === 'rate' ? (t.bug_err_rate || '⏳ Too many reports in a short time.')
      : code === 'mail' ? (t.bug_err_mail || '📭 The server received the report but could not e-mail it right now.')
      : (t.bug_err_network || '🌐 Could not send the report (no connection or server unavailable).');
    let txt = base;
    if (res && res.saved_path) {
      txt += '\n' + (t.bug_saved || '💾 The report was saved to {PATH} and your e-mail app was opened — attach this file and send it to dev.jogin87@gmail.com.').replace('{PATH}', res.saved_path);
      document.getElementById('bug-open-dir').style.display = '';
    }
    msg.textContent = txt;
  }

  // ---- v1.7.9: 🔄 sprawdzanie aktualizacji ----
  let UPD_STATE = {};
  function renderUpdateBadge() {
    const t = STATE.i18n || {};
    const b = document.getElementById('upd-badge');
    if (!b) return;
    if (UPD_STATE && UPD_STATE.update) {
      b.textContent = (t.upd_badge || '🆕 v{VER} available').replace('{VER}', UPD_STATE.latest || '');
      b.style.display = '';
    } else { b.style.display = 'none'; }
  }
  function openUpdateModal() {
    const t = STATE.i18n || {};
    const st = UPD_STATE || {};
    document.getElementById('upd-title').textContent = t.upd_title || '🔄 Updates';
    document.getElementById('upd-close').textContent = t.bug_close || 'Close';
    const dl = document.getElementById('upd-download');
    dl.textContent = t.upd_download || '⬇️ Go to download page';
    let body;
    if (st.checking) body = t.upd_checking || '⏳ Checking for a new version…';
    else if (st.code === 'network') body = t.upd_err_network || '🌐 Could not check for updates (no connection). Try again later.';
    else if (st.code === 'format') body = t.upd_err_format || '⚠️ The update information has an invalid format.';
    else if (st.update) {
      body = (t.upd_available || '🆕 A new version is available: v{VER} ({DATE}). You have v{CUR}.')
        .replace('{VER}', st.latest || '').replace('{DATE}', st.date || '').replace('{CUR}', st.current || '');
      if (st.notes) body += '\n\n' + st.notes;
      body += '\n\n' + (t.upd_howto || 'Download the new version and unpack it over the old folder — your settings, glossaries, backup/ and pdf_out/ stay untouched.');
    } else body = (t.upd_latest || '✅ You have the latest version (v{CUR}).').replace('{CUR}', st.current || '');
    document.getElementById('upd-body').textContent = body;
    dl.style.display = st.update ? '' : 'none';
    document.getElementById('upd-modal').classList.add('open');
  }
  function closeUpdateModal() { document.getElementById('upd-modal').classList.remove('open'); }
  async function checkUpdates(manual) {
    if (manual) { UPD_STATE = { checking: true }; openUpdateModal(); }
    let res = null;
    try { res = await pywebview.api.check_updates(!!manual); } catch (e) { res = null; }
    if (!res) { if (manual) { UPD_STATE = { code: 'network' }; openUpdateModal(); } return; }
    if (res.skipped) return;
    UPD_STATE = res;
    renderUpdateBadge();
    if (manual) openUpdateModal();
  }

  async function openActivationModal(locked) {
    try { ACT_STATE = await pywebview.api.get_activation_state(); } catch (e) {}
    ACT_LOCKED = !!locked && !ACT_STATE.activated;
    document.getElementById('act-msg').textContent = '';
    renderActivationModal();
    document.getElementById('act-modal').classList.add('open');
    setTimeout(() => document.getElementById('act-key')?.focus(), 50);
  }
  function closeActivationModal() {
    if (ACT_LOCKED) return;
    document.getElementById('act-modal').classList.remove('open');
  }
  async function doActivate() {
    const t = STATE.i18n || {};
    const inp = document.getElementById('act-key');
    const btn = document.getElementById('act-btn');
    const msg = document.getElementById('act-msg');
    const key = (inp.value || '').replace(/\s+/g, '').toUpperCase();
    inp.value = key;
    msg.style.color = '#cde4f7';
    msg.textContent = t.act_checking || '⏳ Checking the key…';
    btn.disabled = true;
    let res = null;
    try { res = await pywebview.api.activate_license(key); } catch (e) { res = { code: 'server' }; }
    btn.disabled = false;
    const code = (res && res.code) || 'server';
    if (code === 'ok') {
      ACT_STATE = res.state || ACT_STATE;
      ACT_LOCKED = false;
      msg.style.color = '#86efac';
      msg.textContent = t.act_ok || '✅ Activated! Thank you — the app now works fully offline.';
      renderActivationModal();
      return;
    }
    const errs = {
      format: t.act_err_format || '⚠️ Invalid key format. Expected e.g. ACP-FREE-XXXX-XXXX-XXXX.',
      invalid: t.act_err_invalid || '❌ This key is not valid. Check it or get a new one on aquariuscodex.com.',
      rate: t.act_err_rate || '⏳ Too many attempts. Please try again in a few minutes.',
      network: t.act_err_network || '🌐 No connection to the activation server. Check your internet connection and try again.',
      server: t.act_err_server || '⚠️ The activation server returned an unexpected response. Please try again later.',
    };
    msg.style.color = '#fca5a5';
    msg.textContent = errs[code] || errs.server;
  }

  const dz = document.getElementById('drop-zone');
  document.addEventListener('dragenter', e => e.preventDefault());
  document.addEventListener('dragover', e => e.preventDefault());
  document.addEventListener('drop', e => { e.preventDefault(); dz.classList.remove('dragover'); });
  dz.addEventListener('dragover', e => { e.preventDefault(); dz.classList.add('dragover'); });
  dz.addEventListener('dragleave', () => dz.classList.remove('dragover'));
  dz.addEventListener('drop', e => { e.preventDefault(); dz.classList.remove('dragover'); });

  function fitWindowScale() {
    const logsCollapsed = !!document.getElementById('log-row')?.classList.contains('logs-collapsed');
    const BASE_W = 1160, BASE_H = logsCollapsed ? 690 : 915;
    const w = window.innerWidth || BASE_W, h = window.innerHeight || BASE_H;
    const pref = String(STATE.ui_scale || 'auto').toLowerCase();
    const autoScale = Math.max(0.55, Math.min(1, w / BASE_W, h / BASE_H));
    let scale = autoScale;
    if (pref !== 'auto' && !isNaN(parseInt(pref, 10))) {
      scale = Math.max(0.6, Math.min(1.2, parseInt(pref, 10) / 100));
    }
    const needsScroll = (pref !== 'auto' && (w / scale < 900 || h / scale < (logsCollapsed ? 620 : 830))) || (w < 680 || h < 500);
    document.body.classList.toggle('compact-scroll', needsScroll);
    if (Math.abs(scale - 1) > 0.005) {
      document.body.style.zoom = scale;
      document.body.style.width = (w / scale) + 'px';
      document.body.style.height = needsScroll ? 'auto' : ((h / scale) + 'px');
      document.body.style.minHeight = (h / scale) + 'px';
    } else {
      document.body.style.zoom = 1;
      document.body.style.width = '100vw';
      document.body.style.height = needsScroll ? 'auto' : '100vh';
      document.body.style.minHeight = '100vh';
    }
  }
  async function onUiScaleChanged(val) {
    const s = ['auto', '85', '90', '95', '100', '110'].includes(String(val)) ? String(val) : 'auto';
    STATE.ui_scale = s;
    const sel = document.getElementById('ui-scale-sel');
    if (sel) sel.value = s;
    fitWindowScale();
    try { await pywebview.api.set_ui_scale(s); } catch (e) {}
  }
  window.addEventListener('keydown', (ev) => {
    if (!(ev.ctrlKey || ev.metaKey)) return;
    const order = ['85', '90', '95', '100', '110'];
    if (ev.key === '0') { ev.preventDefault(); onUiScaleChanged('auto'); }
    else if (ev.key === '+' || ev.key === '=') {
      ev.preventDefault();
      const idx = order.indexOf(String(STATE.ui_scale));
      onUiScaleChanged(order[Math.min(order.length - 1, idx >= 0 ? idx + 1 : 3)]);
    } else if (ev.key === '-') {
      ev.preventDefault();
      const idx = order.indexOf(String(STATE.ui_scale));
      onUiScaleChanged(order[Math.max(0, idx >= 0 ? idx - 1 : 2)]);
    }
  });
  window.addEventListener('resize', fitWindowScale);
  window.addEventListener('load', fitWindowScale);

  window.addEventListener('pywebviewready', async () => {
    populatePresetSelects();
    const init = await pywebview.api.get_init_state();
    PROVIDER_KEYS = init.cfg.provider_keys || {};
    PROVIDER_CUSTOM_MODELS = init.cfg.provider_custom_models || {};
    PROVIDER_MODELS_CACHE = init.cfg.provider_models_cache || {};
    VERIFIED_PROVIDERS = init.verified_models || {};
    REMOTE_MODELS = init.remote_models || REMOTE_MODELS;
    if (PROVIDER_MODELS_CACHE['local']) renderDatalist('dl-local', PROVIDER_MODELS_CACHE['local']);
    TARGET_LANGS_MAP = init.target_languages || {};
    const sel = document.getElementById('target-lang');
    for (const [code, label] of Object.entries(init.target_languages)) {
      const opt = document.createElement('option');
      opt.value = code; opt.textContent = `${label} (${code})`; sel.appendChild(opt);
    }
    sel.addEventListener('change', async () => {
      if (!STATE.running) {
        try {
          const r = await pywebview.api.sync_default_lang_if_uniform(sel.value);
          if (r && r.label !== undefined) setSelectedFile(r.label, r.has_multi);
        } catch (e) {}
      }
    });
    const prSel = document.getElementById('pr-only-lang');
    for (const [code, label] of Object.entries(init.target_languages)) {
      const opt2 = document.createElement('option');
      opt2.value = code; opt2.textContent = `${label} (${code})`; prSel.appendChild(opt2);
    }
    const ld = document.getElementById('lang-dropdown');
    for (const [code, label] of Object.entries(init.gui_languages)) {
      const d = document.createElement('div');
      d.textContent = label;
      d.onclick = async () => {
        const res = await pywebview.api.set_gui_language(code);
        applyI18n(res);
      };
      ld.appendChild(d);
    }
    ACT_STATE = init.activation || ACT_STATE;
    if (ACT_STATE.required && !ACT_STATE.activated) {
      const _locked = !((ACT_STATE.grace_days_left || 0) > 0);  // v1.8.0: 14 dni na aktywację — okno do zamknięcia
      setTimeout(() => openActivationModal(_locked), 300);
    }
    setTimeout(() => checkUpdates(false), 4000);  // v1.7.9: cicho, najwyżej raz na dobę

    sel.value = init.cfg.target_lang || 'pl';
    document.getElementById('chunk-size').value = init.cfg.chunk_size || 5;
    document.getElementById('translate-from-p1').checked = !!init.cfg.translate_from_p1;
    document.getElementById('scientific-mode').checked = !!init.cfg.scientific_mode;
    syncNumberToc(!!init.cfg.number_toc);
    syncDisableReasoning(init.cfg.disable_reasoning !== false);
    syncAiTemperature(init.cfg.ai_temperature ?? 0.2);
    document.getElementById('use-glossary').checked = init.cfg.use_glossary !== false;
    document.getElementById('auto-glossary').checked = init.cfg.auto_update_glossary !== false;
    const tgEl = document.getElementById('term-guardian');
    if (tgEl) tgEl.checked = init.cfg.term_guardian !== false;
    syncDynamicGlossaryAI(init.cfg.dynamic_glossary_ai !== false);
    syncAiImageCaptioning(init.cfg.ai_image_captioning !== false);
    { const va = document.getElementById('vision-audit'); if (va) va.checked = init.cfg.vision_audit !== false; syncOptionPills(); }
    STATE.vision_audit_control = init.cfg.vision_audit_control === 'manual' ? 'manual' : 'auto';
    STATE.ui_scale = init.cfg.ui_scale || 'auto';
    { const scSel = document.getElementById('ui-scale-sel'); if (scSel) scSel.value = STATE.ui_scale; }
    renderVisionAuditControlUI();
    { const eng = String(init.cfg.image_ocr_engine || 'off'); const r = document.getElementById('img-ocr-rapid'); const a = document.getElementById('img-ocr-ai');
      if (r) r.checked = eng === 'rapidocr'; if (a) a.checked = eng === 'aiocr'; syncOptionPills(); }
    document.getElementById('model-id').value = init.cfg.model_id;
    document.getElementById('api-url').value = init.cfg.api_url;
    document.getElementById('api-key').value = init.cfg.api_key;
    document.getElementById('local-parallel-gpu').checked = !!init.cfg.local_parallel_gpu;
    document.getElementById('local-gt-draft').checked = !!init.cfg.local_gt_draft;
    document.getElementById('local-gt-reserve').checked = !!init.cfg.local_gt_reserve;

    document.getElementById('local-pr-enabled').checked = !!init.cfg.local_pr_enabled;
    document.getElementById('local-pr-source').value = init.cfg.local_pr_source || 'same';
    document.getElementById('local-pr-model').value = init.cfg.local_pr_model || '';
    document.getElementById('local-pr-url').value = init.cfg.local_pr_url || '';
    document.getElementById('local-pr-key').value = init.cfg.local_pr_key || '';
    syncPresetFor('local-pr-preset', 'local-pr-model', 'local-pr-url', 'dl-lpr');

    document.getElementById('hybrid-analysis-engine').value = init.cfg.hybrid_analysis_engine || 'cloud';
    document.getElementById('hybrid-draft-engine').value = init.cfg.hybrid_draft_engine || 'google_translate';
    document.getElementById('gct-api-key').value = init.cfg.gct_api_key || '';
    document.getElementById('gct-month-limit').value = (init.cfg.gct_month_limit ?? 480000);
    STATE.mode_profiles = Object.assign({ local: 'std', hybrid: 'std', cloud: 'std' }, init.cfg.mode_profiles || {});
    renderProfileButtons();
    setTimeout(refreshGctUsage, 300);
    document.getElementById('hybrid-pr-enabled').checked = init.cfg.hybrid_pr_enabled !== false;
    document.getElementById('hybrid-pr-source').value = init.cfg.hybrid_pr_source || 'cloud';
    document.getElementById('hybrid-pr-model').value = init.cfg.hybrid_pr_model || '';
    document.getElementById('hybrid-pr-url').value = init.cfg.hybrid_pr_url || '';
    document.getElementById('hybrid-pr-key').value = init.cfg.hybrid_pr_key || '';
    syncPresetFor('hybrid-pr-preset', 'hybrid-pr-model', 'hybrid-pr-url', 'dl-hpr');

    document.getElementById('expert-model-id').value = init.cfg.expert_model_id || '';
    document.getElementById('expert-api-url').value = init.cfg.expert_api_url || '';
    document.getElementById('expert-api-key').value = init.cfg.expert_api_key || '';
    syncPresetFor('expert-preset', 'expert-model-id', 'expert-api-url', 'dl-exp1');

    document.getElementById('use-expert2').checked = !!init.cfg.use_expert2;
    document.getElementById('expert2-model-id').value = init.cfg.expert2_model_id || '';
    document.getElementById('expert2-api-url').value = init.cfg.expert2_api_url || '';
    document.getElementById('expert2-api-key').value = init.cfg.expert2_api_key || '';
    syncPresetFor('expert2-preset', 'expert2-model-id', 'expert2-api-url', 'dl-exp2');
    document.getElementById('hybrid-exp2-card').style.display = init.cfg.use_expert2 ? 'flex' : 'none';

    document.getElementById('cloud-pr-enabled').checked = init.cfg.cloud_pr_enabled !== false;
    document.getElementById('cloud-pr-source').value = init.cfg.cloud_pr_source || 'cascade';
    document.getElementById('cloud-pr-model').value = init.cfg.cloud_pr_model || '';
    document.getElementById('cloud-pr-url').value = init.cfg.cloud_pr_url || '';
    document.getElementById('cloud-pr-key').value = init.cfg.cloud_pr_key || '';
    syncPresetFor('cloud-pr-preset', 'cloud-pr-model', 'cloud-pr-url', 'dl-cpr');
    prSel.value = init.cfg.target_lang || 'pl';
    document.getElementById('pr-only-parallel-gpu').checked = !!init.cfg.pr_only_parallel_gpu;
    document.getElementById('fix-dedupe').checked = init.cfg.fix_dedupe !== false;
    document.getElementById('fix-toc').checked = init.cfg.fix_toc !== false;
    document.getElementById('fix-spurious-latex').checked = init.cfg.fix_spurious_latex !== false;
    document.getElementById('fix-hide-img-caps').checked = init.cfg.fix_hide_img_caps !== false;
    document.getElementById('fix-strip-headers').checked = init.cfg.fix_strip_headers !== false;
    document.getElementById('rebuild-translate-toc').checked = !!init.cfg.rebuild_translate_toc;
    document.getElementById('rebuild-heal').checked = !!init.cfg.rebuild_heal;
    if (Array.isArray(init.cfg.pr_only_engines) && init.cfg.pr_only_engines.length > 0) {
      PR_ENGINES = init.cfg.pr_only_engines;
    } else if (init.cfg.pr_only_url && init.cfg.pr_only_model) {
      PR_ENGINES = [{
        preset: detectPrPresetKey(init.cfg.pr_only_url, init.cfg.pr_only_model),
        model: init.cfg.pr_only_model,
        url: init.cfg.pr_only_url,
        key: init.cfg.pr_only_key || '',
      }];
    } else {
      PR_ENGINES = [];
    }
    renderPrEngines();
    setPrOnlyMode(init.cfg.pr_only_mode || 'cloud', true);

    const slots = [
      { m: init.cfg.cloud_slot1_model, u: init.cfg.cloud_slot1_url, k: init.cfg.cloud_slot1_key },
      { m: init.cfg.cloud_slot2_model, u: init.cfg.cloud_slot2_url, k: init.cfg.cloud_slot2_key },
      { m: init.cfg.cloud_slot3_model, u: init.cfg.cloud_slot3_url, k: init.cfg.cloud_slot3_key },
    ];
    [1, 2, 3].forEach(n => {
      document.getElementById(`c${n}-model`).value = slots[n - 1].m || '';
      document.getElementById(`c${n}-url`).value = slots[n - 1].u || '';
      document.getElementById(`c${n}-key`).value = slots[n - 1].k || '';
      syncPresetFor(`c${n}-preset`, `c${n}-model`, `c${n}-url`, `dl-c${n}`);
    });

    document.getElementById('log-retention-days').value = String(init.cfg.log_retention_days ?? 7);
    document.getElementById('translate-title').checked = init.cfg.translate_title !== false;
    document.getElementById('send-email').checked = !!init.cfg.send_email;
    document.getElementById('email-user').value = init.cfg.email || '';
    STATE.file_name = init.initial_file || '';
    refreshExportUI(init.cfg.export_dir || '');

    setAiMode(init.cfg.ai_mode || (init.cfg.use_expert ? 'hybrid' : 'local'));
    document.getElementById('book-font-family').value = init.cfg.book_font_family || 'georgia';
    document.getElementById('book-font-size').value = String(init.cfg.book_font_size ?? 11.5);
    document.getElementById('book-heading-size').value = String(init.cfg.book_heading_size ?? 15.0);
    document.getElementById('book-heading-bold').checked = init.cfg.book_heading_bold !== false;
    document.getElementById('book-heading-underline').checked = !!init.cfg.book_heading_underline;
    updateTypographyPreview(false);
    STATE.autopilot = init.cfg.autopilot !== false;
    renderPlanAutopilotButton();
    setProofreadTabMode(init.cfg.pr_tab_mode || 'repair', false);
    applyI18n(init);
    reloadGlossary();
    loadGlossaryProfileFiles(init.cfg.glossary_profile || 'default');
    refreshBookPlan(true);
    fitWindowScale();
    syncOptionPills();
    initHudTooltips();
    try {
      if (localStorage.getItem('aquarius_logs_collapsed') === '1') toggleLogsPanel(true);
    } catch (e) {}
  });
