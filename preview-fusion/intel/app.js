/* JFFL AI 个人情报包生成器 · 前端交互控制器（纯前端复用现有站点 JSON 与 ScoringStore）。 */
(function (root) {
  'use strict';

  const u = root.JFFLUtils || {};
  const esc =
    u.esc ||
    ((v) =>
      String(v ?? '').replace(
        /[&<>"']/g,
        (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
      ));
  const compiler =
    root.JFFLIntelCompiler || (typeof require === 'function' ? require('./compiler.js') : null);

  const DEFAULT_POS_STATE = () => ({
    QB: { enabled: false, depth: 10 },
    RB: { enabled: true, depth: 10 },
    WR: { enabled: false, depth: 10 },
    TE: { enabled: false, depth: 10 },
    DL: { enabled: false, depth: 20 },
    LB: { enabled: false, depth: 20 },
    DB: { enabled: false, depth: 20 },
    K: { enabled: false, depth: 5 },
    'D/ST': { enabled: true, depth: 'ALL' },
  });

  function formatKb(bytes) {
    return `${(Number(bytes || 0) / 1024).toFixed(1)} KB`;
  }

  function createState(searchStr = '') {
    const q = new URLSearchParams(searchStr);
    return {
      leagues: [],
      byeDoc: null,
      atlasIndex: null,
      leagueCache: new Map(),
      activeSlug: q.get('league') || '',
      activeTeamId: q.get('team') ? Number(q.get('team')) : null,
      facts: null,
      mode: 'preset',
      presetId: 'lineup',
      includeStandings: true,
      includeBlacklist: true,
      positions: DEFAULT_POS_STATE(),
      lastOutput: null,
      maxAllBytes: 32768,
    };
  }

  async function fetchJson(url) {
    const res = await fetch(url, { cache: 'no-cache' });
    if (!res.ok) throw new Error(`HTTP ${res.status}: ${url}`);
    return res.json();
  }

  async function loadScoringForLeague(entry, atlasIndex) {
    const slug = entry.slug;
    const season = Number(entry.season || atlasIndex?.season || 2026);
    const atlasInfo = atlasIndex?.scoringByLeague?.[slug] || {
      slug,
      name: entry.name || slug,
      shortName: entry.shortName || slug,
      leagueId: entry.leagueId,
      rules: null,
      source: '',
    };
    const store = root.JFFLScoringStore;
    if (store && typeof store.get === 'function') {
      try {
        const profile = await store.get(atlasInfo, season, '../');
        if (profile && profile.rules && Object.keys(profile.rules).length > 0) {
          return { rules: profile.rules, source: profile.source || '已验证联盟规则' };
        }
      } catch {
        // Fallback below.
      }
    }
    const archived = root.JFFLRuleArchive?.[slug];
    if (archived?.rules && Object.keys(archived.rules).length > 0) {
      return { rules: archived.rules, source: '仓库归档 · 2026 快照' };
    }
    if (atlasInfo?.rules && Object.keys(atlasInfo.rules).length > 0) {
      return { rules: atlasInfo.rules, source: '图鉴索引快照' };
    }
    return { rules: {}, source: '规则未加载' };
  }

  function showToast(el, text, isWarn = false) {
    if (!el) return;
    el.hidden = false;
    el.textContent = text;
    el.style.color = isWarn ? '#fde68a' : '#6ee7b7';
    clearTimeout(el.__timer);
    el.__timer = setTimeout(() => {
      el.hidden = true;
    }, 3400);
  }

  function syncUrl(state) {
    if (!root.history?.replaceState || !root.location?.href) return;
    const url = new URL(root.location.href);
    if (state.activeSlug) url.searchParams.set('league', state.activeSlug);
    if (state.activeTeamId != null && Number.isFinite(state.activeTeamId)) {
      url.searchParams.set('team', String(state.activeTeamId));
    } else {
      url.searchParams.delete('team');
    }
    root.history.replaceState(root.history.state, '', url.toString());
  }

  function copyFallback(text) {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', 'true');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try {
      ok = document.execCommand('copy');
    } catch {
      ok = false;
    }
    document.body.removeChild(ta);
    return ok;
  }

  function downloadMarkdown(filename, content) {
    const blob = new Blob([content], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function init() {
    if (typeof document === 'undefined' || !compiler) return;
    const $ = (id) => document.getElementById(id);

    const els = {
      syncTime: $('intel-sync-time'),
      weekBadge: $('intel-week-badge'),
      error: $('intel-error'),
      scoringSource: $('intel-scoring-source'),
      leagueBar: $('intel-league-bar'),
      teamSelect: $('intel-team-select'),
      modePresetBox: $('intel-mode-preset'),
      modeCustomBox: $('intel-mode-custom'),
      modePresetPill: $('intel-mode-preset-pill'),
      modeCustomPill: $('intel-mode-custom-pill'),
      mutexSep: $('intel-mutex-sep'),
      sizeLineup: $('intel-size-lineup'),
      sizeWaiver: $('intel-size-waiver'),
      optStandings: $('intel-opt-standings'),
      optBlacklist: $('intel-opt-blacklist'),
      posSummary: $('intel-pos-summary'),
      posGrid: $('intel-pos-grid'),
      btnAllPos: $('intel-btn-all-pos'),
      btnClearPos: $('intel-btn-clear-pos'),
      btnTop10: $('intel-btn-top10'),
      btnMaxAll: $('intel-btn-max-all'),
      sizeText: $('intel-size-text'),
      sizeBadge: $('intel-size-badge'),
      meterFill: $('intel-meter-fill'),
      downloadBtn: $('intel-download-btn'),
      copyBtn: $('intel-copy-btn'),
      filename: $('intel-filename'),
      copyHint: $('intel-copy-hint'),
      toast: $('intel-toast'),
      previewCode: $('intel-preview-code'),
    };
    if (!els.leagueBar || !els.posGrid) return;

    const state = createState(root.location?.search || '');

    function setError(msg) {
      if (!els.error) return;
      els.error.hidden = !msg;
      els.error.textContent = msg || '';
    }

    function renderLeagueBar() {
      els.leagueBar.innerHTML = state.leagues
        .map(
          (lg) =>
            `<button type="button" role="tab" class="intel-seg-btn${lg.slug === state.activeSlug ? ' is-active' : ''}" data-slug="${esc(lg.slug)}" aria-selected="${lg.slug === state.activeSlug ? 'true' : 'false'}">${esc(lg.shortName || lg.name || lg.slug)}</button>`
        )
        .join('');
    }

    function renderTeamSelect() {
      if (!state.facts || !state.facts.teams.length) {
        els.teamSelect.innerHTML = '<option value="">暂无球队数据</option>';
        return;
      }
      if (!state.facts.teamById.has(state.activeTeamId)) {
        state.activeTeamId = state.facts.teams[0].id;
      }
      els.teamSelect.innerHTML = state.facts.teams
        .map((t) => {
          const po = Number.isFinite(Number(t.playoffOdds))
            ? `PO ${Math.round(Number(t.playoffOdds) * 100)}%`
            : '';
          const rec = `${t.wins ?? 0}-${t.losses ?? 0}${t.ties ? `-${t.ties}` : ''}`;
          const label = `#${t.rank ?? '-'} ${t.name} · ${rec}${po ? ` · ${po}` : ''}`;
          return `<option value="${esc(t.id)}"${t.id === state.activeTeamId ? ' selected' : ''}>${esc(label)}</option>`;
        })
        .join('');
    }

    function renderPosGrid() {
      const facts = state.facts;
      const enabledCount = compiler.POSITIONS.filter((p) => state.positions[p]?.enabled).length;
      if (els.posSummary) {
        els.posSummary.textContent = `附加位置可用候选池（已选 ${enabledCount} / ${compiler.POSITIONS.length}）`;
      }
      els.posGrid.innerHTML = compiler.POSITIONS.map((pos) => {
        const cfg = state.positions[pos] || { enabled: false, depth: 10 };
        const pool = facts?.availableByPos?.[pos] || [];
        const remLabel =
          pos === 'D/ST'
            ? `余 ${pool.length}/${facts?.totalNflTeams || 32} 队`
            : `余 ${pool.length} 人`;
        const isAll = cfg.depth === 'ALL';
        const depthOptions = compiler.DEPTH_OPTIONS || [5, 10, 20, 'ALL'];
        const optHtml = depthOptions
          .map((opt) => {
            const val = String(opt);
            const txt = opt === 'ALL' ? '全部 ALL' : `Top ${opt}`;
            const sel = String(cfg.depth) === val ? ' selected' : '';
            return `<option value="${val}"${sel}>${txt}</option>`;
          })
          .join('');
        const tag = pos === 'D/ST' ? '<span class="intel-dst-tag">32队差集</span>' : '';
        return `<div class="intel-pos-card${cfg.enabled ? ' is-on' : ''}${cfg.enabled && isAll ? ' is-all' : ''}" data-pos="${esc(pos)}">
          <label class="intel-pos-check">
            <input type="checkbox" data-pos-toggle="${esc(pos)}"${cfg.enabled ? ' checked' : ''} />
            <span>
              <span class="intel-pos-code">${esc(pos)}${tag}</span>
              <span class="intel-pos-rem">${esc(remLabel)}</span>
            </span>
          </label>
          <select class="intel-depth-select" data-pos-depth="${esc(pos)}" aria-label="${esc(pos)} 导出深度">${optHtml}</select>
        </div>`;
      }).join('');
    }

    function renderModeBoxes() {
      const isPreset = state.mode === 'preset';
      els.modePresetBox.classList.toggle('is-active', isPreset);
      els.modePresetBox.classList.toggle('is-disabled', !isPreset);
      els.modePresetBox.setAttribute('aria-disabled', isPreset ? 'false' : 'true');

      els.modeCustomBox.classList.toggle('is-active', !isPreset);
      els.modeCustomBox.classList.toggle('is-disabled', isPreset);
      els.modeCustomBox.setAttribute('aria-disabled', isPreset ? 'true' : 'false');

      if (els.modePresetPill) {
        els.modePresetPill.textContent = isPreset ? '● 当前启用' : '未启用 · 点击切换';
      }
      if (els.modeCustomPill) {
        els.modeCustomPill.textContent = !isPreset ? '● 当前启用' : '未启用 · 点击切换';
      }
      if (els.mutexSep) {
        els.mutexSep.textContent = isPreset
          ? '⇅ 严格互斥 · 当前激活模式 A，下方模式 B 已自动置灰'
          : '⇅ 严格互斥 · 当前激活模式 B，上方模式 A 已自动置灰';
      }

      document.querySelectorAll('input[name="intel-mode"]').forEach((inp) => {
        inp.checked = inp.value === state.mode;
      });
      document.querySelectorAll('.intel-preset-card').forEach((btn) => {
        const active = btn.getAttribute('data-preset-id') === state.presetId;
        btn.classList.toggle('is-selected', active);
        btn.setAttribute('aria-pressed', active ? 'true' : 'false');
      });
      if (els.optStandings) els.optStandings.checked = state.includeStandings;
      if (els.optBlacklist) els.optBlacklist.checked = state.includeBlacklist;
    }

    function refreshOutput() {
      if (!state.facts) {
        els.downloadBtn.disabled = true;
        els.copyBtn.disabled = true;
        return;
      }
      const lineup = compiler.compileIntelMarkdown(state.facts, {
        teamId: state.activeTeamId,
        mode: 'preset',
        presetId: 'lineup',
      });
      const waiver = compiler.compileIntelMarkdown(state.facts, {
        teamId: state.activeTeamId,
        mode: 'preset',
        presetId: 'waiver',
      });
      if (els.sizeLineup) els.sizeLineup.textContent = `~${formatKb(lineup.bytes)}`;
      if (els.sizeWaiver) els.sizeWaiver.textContent = `~${formatKb(waiver.bytes)}`;

      const maxAll = compiler.compileIntelMarkdown(state.facts, {
        teamId: state.activeTeamId,
        mode: 'custom',
        includeStandings: true,
        includeBlacklist: true,
        positions: Object.fromEntries(
          compiler.POSITIONS.map((p) => [p, { enabled: true, depth: 'ALL' }])
        ),
      });
      state.maxAllBytes = Math.max(maxAll.bytes, 16384);

      const res = compiler.compileIntelMarkdown(state.facts, {
        teamId: state.activeTeamId,
        mode: state.mode,
        presetId: state.presetId,
        includeStandings: state.includeStandings,
        includeBlacklist: state.includeBlacklist,
        positions: state.positions,
      });
      state.lastOutput = res;

      const modeDesc =
        state.mode === 'preset'
          ? state.presetId === 'waiver'
            ? '模式 A（捡人综合推荐）'
            : '模式 A（排兵布阵专用）'
          : `模式 B（自由拼接 · ${res.summary.enabledPositions.length}/${compiler.POSITIONS.length} 位置）`;

      if (els.sizeText) {
        els.sizeText.innerHTML = `当前生效：${esc(modeDesc)} · 预计 <strong>${esc(formatKb(res.bytes))}</strong>（约 <strong>~${esc(res.estTokens.toLocaleString())} tokens</strong> · ${res.scoringCount} 项规则）`;
      }
      if (els.sizeBadge) {
        els.sizeBadge.classList.toggle('is-warn', res.warnLargeCopy);
        els.sizeBadge.textContent = res.warnLargeCopy
          ? `超 8 KB · 推荐下载`
          : `满血上限 ~${formatKb(state.maxAllBytes)}`;
      }
      if (els.meterFill) {
        const pct = Math.min(100, Math.max(6, Math.round((res.bytes / state.maxAllBytes) * 100)));
        els.meterFill.style.width = `${pct}%`;
      }
      if (els.filename) els.filename.textContent = `文件名：${res.filename}`;
      if (els.copyHint) {
        els.copyHint.textContent = res.warnLargeCopy
          ? '当前超过 8 KB，手机聊天框粘贴易截断，强烈建议直接下载 .md 附件上传'
          : '提示：超 8 KB 建议直接下载附件上传，防手机输入框截断';
      }
      if (els.previewCode) els.previewCode.textContent = res.markdown;
      els.downloadBtn.disabled = false;
      els.copyBtn.disabled = false;
    }

    async function activateLeague(slug) {
      const entry = state.leagues.find((l) => l.slug === slug) || state.leagues[0];
      if (!entry) return;
      state.activeSlug = entry.slug;
      renderLeagueBar();
      setError('');

      try {
        let leagueDoc = state.leagueCache.get(entry.slug);
        if (!leagueDoc) {
          const dataDir = String(entry.dataDir || 'data').replace(/\/+$/, '');
          leagueDoc = await fetchJson(`../${dataDir}/league.json`);
          state.leagueCache.set(entry.slug, leagueDoc);
        }
        const scoring = await loadScoringForLeague(entry, state.atlasIndex);
        state.facts = compiler.buildLeagueFacts({
          leagueDoc,
          leagueEntry: entry,
          atlasIndex: state.atlasIndex,
          byeDoc: state.byeDoc,
          scoringRules: scoring.rules,
          scoringSource: scoring.source,
        });
        if (els.syncTime)
          els.syncTime.textContent = state.facts.syncedAtLocal || state.facts.syncedAtBjt;
        if (els.weekBadge) {
          els.weekBadge.textContent = `（${state.facts.season} 第 ${state.facts.week} 周 · 非实时自由池）`;
        }
        if (els.scoringSource) {
          els.scoringSource.textContent = `计分来源：${scoring.source}`;
        }
        renderTeamSelect();
        renderPosGrid();
        renderModeBoxes();
        refreshOutput();
        syncUrl(state);
      } catch (err) {
        setError(`读取联盟数据失败：${err?.message || err}`);
        els.downloadBtn.disabled = true;
        els.copyBtn.disabled = true;
      }
    }

    function setMode(nextMode) {
      if (nextMode !== 'preset' && nextMode !== 'custom') return;
      if (state.mode === nextMode) return;
      state.mode = nextMode;
      renderModeBoxes();
      refreshOutput();
    }

    // Bind events
    els.leagueBar.addEventListener('click', (ev) => {
      const btn = ev.target?.closest?.('[data-slug]');
      if (!btn) return;
      const slug = btn.getAttribute('data-slug');
      if (slug && slug !== state.activeSlug) {
        state.activeTeamId = null;
        void activateLeague(slug);
      }
    });

    els.teamSelect.addEventListener('change', () => {
      state.activeTeamId = Number(els.teamSelect.value) || null;
      refreshOutput();
      syncUrl(state);
    });

    els.modePresetBox.addEventListener('click', (ev) => {
      if (state.mode !== 'preset') {
        setMode('preset');
      }
      const card = ev.target?.closest?.('[data-preset-id]');
      if (card) {
        state.presetId = card.getAttribute('data-preset-id') === 'waiver' ? 'waiver' : 'lineup';
        renderModeBoxes();
        refreshOutput();
      }
    });

    els.modeCustomBox.addEventListener('click', () => {
      if (state.mode !== 'custom') {
        setMode('custom');
      }
    });

    document.querySelectorAll('input[name="intel-mode"]').forEach((inp) => {
      inp.addEventListener('change', () => {
        if (inp.checked) setMode(inp.value);
      });
    });

    if (els.optStandings) {
      els.optStandings.addEventListener('change', () => {
        state.includeStandings = els.optStandings.checked;
        refreshOutput();
      });
    }
    if (els.optBlacklist) {
      els.optBlacklist.addEventListener('change', () => {
        state.includeBlacklist = els.optBlacklist.checked;
        refreshOutput();
      });
    }

    els.posGrid.addEventListener('change', (ev) => {
      const toggle = ev.target?.closest?.('[data-pos-toggle]');
      if (toggle) {
        const pos = toggle.getAttribute('data-pos-toggle');
        if (pos && state.positions[pos]) {
          state.positions[pos].enabled = toggle.checked;
          renderPosGrid();
          refreshOutput();
        }
        return;
      }
      const depthSel = ev.target?.closest?.('[data-pos-depth]');
      if (depthSel) {
        const pos = depthSel.getAttribute('data-pos-depth');
        if (pos && state.positions[pos]) {
          const val = depthSel.value;
          state.positions[pos].depth = val === 'ALL' ? 'ALL' : Number(val) || 10;
          state.positions[pos].enabled = true;
          renderPosGrid();
          refreshOutput();
        }
      }
    });

    els.btnAllPos?.addEventListener('click', () => {
      for (const pos of compiler.POSITIONS) state.positions[pos].enabled = true;
      renderPosGrid();
      refreshOutput();
    });
    els.btnClearPos?.addEventListener('click', () => {
      for (const pos of compiler.POSITIONS) state.positions[pos].enabled = false;
      renderPosGrid();
      refreshOutput();
    });
    els.btnTop10?.addEventListener('click', () => {
      for (const pos of compiler.POSITIONS) state.positions[pos].depth = 10;
      renderPosGrid();
      refreshOutput();
    });
    els.btnMaxAll?.addEventListener('click', () => {
      for (const pos of compiler.POSITIONS) {
        state.positions[pos] = { enabled: true, depth: 'ALL' };
      }
      state.includeStandings = true;
      state.includeBlacklist = true;
      renderModeBoxes();
      renderPosGrid();
      refreshOutput();
    });

    els.downloadBtn.addEventListener('click', () => {
      if (!state.lastOutput) return;
      downloadMarkdown(state.lastOutput.filename, state.lastOutput.markdown);
      showToast(els.toast, `已开始下载 ${state.lastOutput.filename}`);
    });

    els.copyBtn.addEventListener('click', async () => {
      if (!state.lastOutput) return;
      const text = state.lastOutput.markdown;
      let ok = false;
      if (root.navigator?.clipboard?.writeText) {
        try {
          await root.navigator.clipboard.writeText(text);
          ok = true;
        } catch {
          ok = copyFallback(text);
        }
      } else {
        ok = copyFallback(text);
      }
      if (ok) {
        showToast(
          els.toast,
          state.lastOutput.warnLargeCopy
            ? `已复制 ${formatKb(state.lastOutput.bytes)}（偏长，若 AI 输入框截断请改用下载 .md）`
            : `已复制 ${formatKb(state.lastOutput.bytes)} 到剪贴板`,
          state.lastOutput.warnLargeCopy
        );
      } else {
        showToast(els.toast, '复制失败，请直接点击「下载 .md 文件」', true);
      }
    });

    // Boot
    Promise.all([
      fetchJson('../data/leagues.json'),
      fetchJson('../data/bye-weeks.json'),
      fetchJson('../atlas/data/atlas-index.json'),
    ])
      .then(([leaguesDoc, byeDoc, atlasIndex]) => {
        state.leagues = Array.isArray(leaguesDoc?.leagues) ? leaguesDoc.leagues : [];
        state.byeDoc = byeDoc;
        state.atlasIndex = atlasIndex;
        const initial =
          state.leagues.find((l) => l.slug === state.activeSlug)?.slug ||
          leaguesDoc?.defaultLeague ||
          state.leagues[0]?.slug ||
          'elite';
        return activateLeague(initial);
      })
      .catch((err) => {
        setError(`初始化失败：${err?.message || err}`);
      });
  }

  const api = { init, createState, formatKb };
  root.JFFLIntelApp = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', init);
    } else {
      init();
    }
  }
})(typeof globalThis !== 'undefined' ? globalThis : this);
