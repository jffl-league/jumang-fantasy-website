/* JFFL Player Analytics Atlas overview controller: search, multi-league live scoring, radar/cards. */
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
  const fixed =
    u.fixed || ((n) => (typeof n === 'number' && Number.isFinite(n) ? Number(n).toFixed(2) : '—'));
  const debounce = u.debounce || ((fn) => fn);
  const images = u.images || (() => {});
  const scoring =
    root.JFFLAtlasScoring || (typeof require === 'function' ? require('./scoring.js') : null);
  const radarMod =
    root.JFFLAtlasRadar || (typeof require === 'function' ? require('./radar.js') : null);
  const kCardsMod =
    root.JFFLAtlasKCards || (typeof require === 'function' ? require('./k-cards.js') : null);
  const offenseMod =
    root.JFFLAtlasOffensePanels ||
    (typeof require === 'function' ? require('./panels-offense.js') : null);
  const defenseKMod =
    root.JFFLAtlasDefenseKPanels ||
    (typeof require === 'function' ? require('./panels-defense-k.js') : null);
  let centerListMod = root.JFFLAtlasCenterList || null;

  async function loadCenterModules() {
    if (centerListMod && typeof centerListMod.createCenterList === 'function') return centerListMod;
    await import('./center-base.js');
    await import('./center-identity.js');
    await import('./center-idp.js');
    await import('./center-range.js');
    await import('./center-follow.js');
    await import('./center-recap.js');
    await import('./center-compare.js');
    await import('./center-snake.js');
    await import('./center-board.js');
    await import('./center-weekly.js');
    await import('./center-views-fields.js');
    await import('./center-views.js');
    await import('./center-list-model.js');
    await import('./center-list-render.js');
    await import('./center-list-weekly.js');
    await import('./center-list-compare.js');
    await import('./center-list-board.js');
    await import('./center-list-views.js');
    await import('./center-list-events.js');
    await import('./center-list.js');
    centerListMod = root.JFFLAtlasCenterList || centerListMod;
    return centerListMod;
  }

  const $ = (s) => (typeof document !== 'undefined' ? document.querySelector(s) : null);
  const POS_ORDER = ['QB', 'RB', 'WR', 'TE', 'DL', 'LB', 'DB', 'K'];
  const SALARYCAP_SUBS = ['DT', 'DE', 'LB', 'CB', 'S'];
  const PAGE_LIMIT = 60;
  const searchHayCache = new WeakMap();

  function getSearchHay(item) {
    if (!item || typeof item !== 'object') return '';
    let hay = searchHayCache.get(item);
    if (hay === undefined) {
      hay =
        `${item.name || ''} ${item.team || ''} ${item.pos || ''} ${item.rawPos || ''}`.toLowerCase();
      searchHayCache.set(item, hay);
    }
    return hay;
  }

  function validScore(score, key) {
    if (!score || typeof score !== 'object') return false;
    if (score.games === 0) return false;
    const value = key ? score[key] : score.total;
    return typeof value === 'number' && Number.isFinite(value);
  }

  function scoreForLeague(item, slug, dynScore, allowSnapshot = true) {
    if (validScore(dynScore)) return dynScore;
    if (!allowSnapshot || !slug) return {};
    const own = item?.scoresByLeague?.[slug];
    return validScore(own) ? own : {};
  }

  function filterRoster(roster, opts = {}) {
    const pos = String(opts.pos || 'ALL').toUpperCase();
    const subPos = String(opts.subPos || 'ALL').toUpperCase();
    const team = String(opts.team || 'ALL').toUpperCase();
    const q = String(opts.query || '')
      .trim()
      .toLowerCase();

    return (roster || []).filter((item) => {
      if (!scoring.matchesSubPositionFilter(item, pos, subPos)) return false;
      if (team !== 'ALL' && String(item.team || '').toUpperCase() !== team) return false;
      if (q) {
        if (!getSearchHay(item).includes(q)) return false;
      }
      return true;
    });
  }

  function sortRoster(list, slug, sortBy = 'total', dynCache = {}, opts = {}) {
    const key = sortBy === 'ppg' || sortBy === 'p25' || sortBy === 'p90' ? sortBy : 'total';
    const allowSnapshot = opts.allowSnapshot !== false;
    const direction = opts.direction === 'asc' ? 'asc' : 'desc';
    return list.slice().sort((a, b) => {
      const sa = scoreForLeague(a, slug, dynCache[a.id]?.score, allowSnapshot);
      const sb = scoreForLeague(b, slug, dynCache[b.id]?.score, allowSnapshot);
      const va = validScore(sa, key) ? sa[key] : null;
      const vb = validScore(sb, key) ? sb[key] : null;
      if (va === null && vb === null)
        return String(a.name || '').localeCompare(String(b.name || ''));
      if (va === null) return 1;
      if (vb === null) return -1;
      if (va !== vb) return direction === 'asc' ? va - vb : vb - va;
      return String(a.name || '').localeCompare(String(b.name || ''));
    });
  }

  function renderWeeklyBarsMarkup(weekly, rules, rawPos) {
    const list = Array.isArray(weekly) ? weekly : [];
    if (!list.length) return '<p class="empty-state">暂无分周比赛数据。</p>';
    if (!rules || typeof rules !== 'object' || !Object.keys(rules).length)
      return '<p class="empty-state">当前联盟计分规则暂不可用，暂不展示分周得分。</p>';
    const pts = list.map((w) => ({
      week: w.week,
      opp: w.opp || '',
      pts: scoring.scorePlayerCounts(w.counts || {}, rules, rawPos),
    }));
    const maxAbs = Math.max(10, ...pts.map((x) => Math.abs(x.pts)));
    const bars = pts
      .map((x) => {
        const h = Math.max(6, Math.round((Math.max(0, x.pts) / maxAbs) * 78));
        const neg = x.pts < 0 ? ' is-neg' : '';
        return (
          `<div class="atlas-wk-col" title="W${esc(x.week)} vs ${esc(x.opp)}：${fixed(x.pts)} 分">` +
          `<span class="atlas-wk-val">${x.pts.toFixed(1)}</span>` +
          `<div class="atlas-wk-bar-wrap"><span class="atlas-wk-bar${neg}" style="height:${h}px"></span></div>` +
          `<span class="atlas-wk-lbl">W${esc(x.week)}${x.opp ? `<small>${esc(x.opp)}</small>` : ''}</span>` +
          '</div>'
        );
      })
      .join('');
    return `<div class="atlas-weekly-strip" role="region" aria-label="常规赛逐周实际得分">${bars}</div>`;
  }

  function renderPanelPreviewMarkup(player) {
    const p = player?.panel || {};
    const items = [];
    const pushIf = (label, val) => {
      if (val != null && val !== '')
        items.push(`<div><span>${esc(label)}</span><strong>${esc(val)}</strong></div>`);
    };
    if (player.position === 'QB') {
      pushIf('回撤档 Dropbacks', p.dropbacks);
      pushIf('EPA / 回撤', p.epaPerDb != null ? Number(p.epaPerDb).toFixed(3) : null);
      pushIf('精准度 CPOE', p.cpoe != null ? `${Number(p.cpoe).toFixed(1)}%` : null);
      pushIf('深远球占比', p.deepRate != null ? `${(Number(p.deepRate) * 100).toFixed(1)}%` : null);
      pushIf('被擒杀率', p.sackRate != null ? `${(Number(p.sackRate) * 100).toFixed(1)}%` : null);
      pushIf('传球分区格', Array.isArray(p.zones) ? `${p.zones.length} 格` : null);
    } else if (player.position === 'RB') {
      pushIf('冲球均码 YPC', p.ypc != null ? Number(p.ypc).toFixed(2) : null);
      pushIf('每冲 EPA', p.epaPerRush != null ? Number(p.epaPerRush).toFixed(3) : null);
      pushIf(
        '成功率',
        p.successRate != null ? `${(Number(p.successRate) * 100).toFixed(1)}%` : null
      );
      pushIf('10+ 码爆发', p.explosive10Plus);
      pushIf('门线 ≤5 码', p.glCarries);
      pushIf('7 方向通道', Array.isArray(p.directions) ? `${p.directions.length} 向` : null);
    } else if (player.position === 'WR' || player.position === 'TE') {
      pushIf('平均纵深 aDOT', p.adot != null ? Number(p.adot).toFixed(1) : null);
      pushIf('超预期 YAC', p.yacOe != null ? Number(p.yacOe).toFixed(2) : null);
      pushIf('红区目标', p.rzTargets);
      pushIf('20+ 大码接球', p.bigRec20Plus);
      pushIf(
        '对抗接球率',
        p.contestedRate != null ? `${(Number(p.contestedRate) * 100).toFixed(1)}%` : null
      );
      pushIf('接球落点格', Array.isArray(p.zones) ? `${p.zones.length} 格` : null);
    } else if (player.position === 'K') {
      pushIf('FG 命中 / 尝试', p.fgAtt ? `${p.fgMade} / ${p.fgAtt}` : null);
      pushIf('50+ 码长射', p.fg50Att ? `${p.fg50Made} / ${p.fg50Att}` : null);
      pushIf('PAT 命中 / 尝试', p.patAtt ? `${p.patMade} / ${p.patAtt}` : null);
      pushIf('逐脚记录', Array.isArray(p.kicks) ? `${p.kicks.length} 脚` : null);
    } else {
      pushIf('防守 Snap', player.snaps?.defSnaps);
      pushIf('总擒抱 (PBP)', p.tacklesPbp);
      pushIf('防跑 TFL', p.runTfl);
      pushIf('QB 撞击', p.qbHits);
      pushIf('三档关键事件', p.thirdDownEvents);
    }
    if (!items.length) return '';
    return (
      '<section class="atlas-panel-preview">' +
      '<div class="atlas-rh"><h3>位置专项数据底座</h3><span>高阶数据摘要</span></div>' +
      `<div class="atlas-mini-grid">${items.join('')}</div>` +
      '</section>'
    );
  }

  function initAtlas() {
    if (typeof document === 'undefined' || !$('#atlas-app')) return;

    const state = {
      index: null,
      shards: {},
      shardPending: {},
      dynByPosLeague: {},
      dynEpoch: 0,
      activeLeague: 'elite',
      rulesState: 'loading',
      rulesMode: 'none',
      rulesSource: '',
      posFilter: 'ALL',
      subPosFilter: 'ALL',
      teamFilter: 'ALL',
      query: '',
      sortBy: 'total',
      selectedId: '',
      showAllRows: false,
    };

    const qParams = new URLSearchParams(root.location?.search || '');
    const initLeague = qParams.get('league');
    const initPos = qParams.get('pos');
    const initPlayer = qParams.get('player');
    let centerMode =
      qParams.get('center') === '1' || ['season', 'draft'].includes(qParams.get('mode'));
    let pendingCenterRestore =
      centerMode && root.history?.state && typeof root.history.state.jfflCenter === 'object'
        ? root.history.state.jfflCenter
        : null;
    let initialCenterState = null;
    let centerApi = null;
    let centerParams = {};
    let centerNavState = null;
    let originList = root.history?.state?.jfflOrigin || null;
    let localOrder = [];
    let candidateIndex = -1;
    let candidateIds = [];
    if (!centerMode && initPlayer && !originList) {
      try {
        const key = 'jffl.atlas.origin';
        const saved = JSON.parse(root.sessionStorage.getItem(key) || 'null');
        root.sessionStorage.removeItem(key);
        if (
          saved?.id === initPlayer &&
          saved.url === document.referrer &&
          Array.isArray(saved.candidates)
        )
          originList = saved;
      } catch {
        /* 外部直达 */
      }
    }
    function bindProfile() {
      if (!centerMode && !oldControlsBound) {
        oldControlsBound = true;
        setupProfile();
        const searchEl = $('#atlas-search');
        if (searchEl) {
          searchEl.addEventListener(
            'input',
            debounce(() => {
              state.query = searchEl.value || '';
              state.showAllRows = false;
              renderTable();
            }, 120)
          );
        }
        $('#atlas-sort')?.addEventListener('change', (e) => {
          state.sortBy = e.target.value || 'total';
          renderTable();
        });
        $('#atlas-show-more')?.addEventListener('click', () => {
          state.showAllRows = true;
          renderTable();
        });
      }
    }
    let centerDirty = false,
      frame = 0,
      rosterDirty = true;
    // WB-13: keep mode controls inside the delegated center event boundary.
    function positionCenterHeading(center) {
      const section = $('#atlas-center');
      const heading = section?.querySelector?.('.center-head');
      const hero = $('#atlas-app .atlas-hero');
      const status = $('#atlas-status-banner');
      if (!heading || !hero || !status || !heading.after || !section.before) return;
      if (
        center &&
        hero.parentNode === section.parentNode &&
        status.parentNode === hero.parentNode
      ) {
        heading.after(hero, status);
      } else if (!center && hero.parentNode === section && status.parentNode === section) {
        section.before(hero, status);
      }
    }

    function showScreen(center) {
      centerMode = center;
      if (center) $('#atlas-app')?.classList?.remove('from-center-detail');
      $('#atlas-app')?.classList?.toggle('is-center-mode', center);
      positionCenterHeading(center);
      $('#atlas-center').hidden = !center;
      $('#atlas-controls').hidden = center;
      $('#atlas-workspace').hidden = center;
    }
    function enterDetail(id, origin) {
      originList = origin;
      showScreen(false);
      if (!oldControlsBound) {
        renderPositionTabs();
        renderSubPosPills();
        populateTeamFilter();
        bindProfile();
      }
      setRosterOpen(false);
      void selectPlayer(id);
      $('#atlas-return')?.focus?.({ preventScroll: true });
      root.scrollTo(0, 0);
    }
    function navigateInline(event, link, candidates) {
      if (
        !centerMode ||
        !event ||
        event.defaultPrevented ||
        event.button !== 0 ||
        event.ctrlKey ||
        event.metaKey ||
        event.shiftKey ||
        event.altKey ||
        !link?.href ||
        link.target ||
        !root.history?.pushState ||
        state.rulesState !== 'ready'
      )
        return false;
      const url = new URL(link.href, root.location.href);
      const id = url.searchParams.get('player');
      if (
        url.origin !== root.location.origin ||
        url.pathname !== root.location.pathname ||
        !state.index.roster.some((r) => r.id === id)
      )
        return false;
      const origin = { url: root.location.href, id, candidates };
      try {
        root.history.pushState({ jfflOrigin: origin }, '', url.href);
      } catch {
        return false;
      }
      event.preventDefault();
      enterDetail(id, origin);
      return true;
    }
    function onHistory(e) {
      const url = new URL(root.location.href);
      if (url.searchParams.get('league') !== state.activeLeague) {
        root.location.reload();
        return;
      }
      const id = url.searchParams.get('player');
      if (e.state?.jfflOrigin && id && !url.searchParams.has('center')) {
        enterDetail(id, e.state.jfflOrigin);
      } else if (!centerMode && e.state?.jfflCenter) {
        state.selectedId = '';
        originList = null;
        showScreen(true);
        centerNavState = e.state.jfflCenter;
        if (centerDirty) flushCenter();
        const view = centerNavState;
        const restore = () => {
          if (!centerMode || view !== centerNavState) return;
          centerApi.restore(view);
          if (!view.scrollY) root.scrollTo(0, 0);
        };
        restore();
        root.requestAnimationFrame(restore);
      }
    }
    function setRosterOpen(open) {
      const panel = $('#atlas-list-panel');
      if (!panel) return;
      $('#atlas-app')?.classList?.toggle('from-center-detail', !centerMode && Boolean(originList));
      panel.hidden = !open;
      if (open && rosterDirty) renderTable();
      $('#atlas-list-toggle')?.setAttribute('aria-expanded', String(open));
      $('#atlas-workspace')?.classList?.toggle('is-wide', !open);
    }
    function syncCandidates() {
      const prev = $('#atlas-prev'),
        next = $('#atlas-next'),
        counter = $('#atlas-counter');
      if (!prev || !next || !counter) return;
      const ids = originList?.candidates;
      candidateIds = Array.isArray(ids) && ids.includes(state.selectedId) ? ids : localOrder;
      candidateIndex = candidateIds.indexOf(state.selectedId);
      counter.textContent =
        candidateIndex < 0 ? '—' : candidateIndex + 1 + ' / ' + candidateIds.length;
      prev.disabled = candidateIndex <= 0;
      next.disabled = candidateIndex < 0 || candidateIndex === candidateIds.length - 1;
      const link = $('#atlas-return');
      if (link) link.href = './?center=1&league=' + encodeURIComponent(state.activeLeague);
    }
    function navigateCandidate(step) {
      const id = candidateIds[candidateIndex + step];
      if (!id) return;
      void selectPlayer(id);
      $('#atlas-controls')?.scrollIntoView?.({ block: 'start' });
    }
    function setupProfile() {
      const toggle = $('#atlas-list-toggle');
      if (!toggle) return;
      setRosterOpen(!originList && qParams.get('roster') === '1');
      toggle.addEventListener('click', () =>
        setRosterOpen(toggle.getAttribute('aria-expanded') !== 'true')
      );
      const back = $('#atlas-return');
      back?.addEventListener('click', (e) => {
        if (originList && root.history.length > 1 && !e.ctrlKey && !e.metaKey && !e.shiftKey) {
          e.preventDefault();
          root.history.back();
        }
      });
      $('#atlas-prev')?.addEventListener('click', () => navigateCandidate(-1));
      $('#atlas-next')?.addEventListener('click', () => navigateCandidate(1));
      document.addEventListener('keydown', (e) => {
        if (
          centerMode ||
          e.key !== 'Escape' ||
          e.defaultPrevented ||
          document.querySelector('dialog[open], [aria-modal="true"]:not([hidden])')
        )
          return;
        if (toggle.getAttribute('aria-expanded') === 'true') {
          setRosterOpen(false);
          toggle.focus();
        } else back?.click();
      });
      $('#atlas-controls')?.addEventListener('input', (e) => {
        if (e.target?.id === 'atlas-search') setRosterOpen(true);
      });
      $('#atlas-controls')?.addEventListener('change', (e) => {
        if (e.target?.tagName === 'SELECT') setRosterOpen(true);
      });
      $('#atlas-controls')?.addEventListener('click', (e) => {
        if (e.target.closest?.('#atlas-pos-tabs,#atlas-subpos-pills')) setRosterOpen(true);
      });
    }

    let byeWeeksDoc = null;
    let byeWeeksLoaded = false;
    let byeWeeksLoading = false;
    let baseStore = null;
    let baseListState = { status: 'idle', doc: null, error: null, key: '' };
    let recapStore = null;
    let recapState = { status: 'idle', doc: null, error: null, key: '' };
    let recapToken = 0;
    let snapshotState = { status: 'idle', doc: null, error: null, key: '' };
    let snapshotToken = 0;
    let boardStore = null;
    let referenceState = { status: 'idle', doc: null, error: null, key: '' };
    let referenceToken = 0;
    let baseRequestToken = 0;
    const weeklyDocCache = new Map();
    let bootListenersBound = false;
    let oldControlsBound = false;
    let centerPageShowBound = false;

    function syncUrl() {
      if (!root.history?.replaceState) return;
      const url = new URL(root.location.href);
      url.searchParams.set('league', state.activeLeague);
      if (centerMode) {
        if (centerParams && centerParams.centerScope !== 'board') {
          url.searchParams.delete('mode');
        }
        for (const [key, value] of Object.entries(centerParams || {})) {
          if (value === null || value === undefined || value === '') url.searchParams.delete(key);
          else url.searchParams.set(key, String(value));
        }
        const prevState =
          root.history.state && typeof root.history.state === 'object' ? root.history.state : {};
        root.history.replaceState(
          centerNavState ? { ...prevState, jfflCenter: centerNavState } : prevState,
          '',
          url.toString()
        );
        return;
      }
      if (state.posFilter !== 'ALL') url.searchParams.set('pos', state.posFilter);
      else url.searchParams.delete('pos');
      if (state.selectedId) url.searchParams.set('player', state.selectedId);
      else url.searchParams.delete('player');
      root.history.replaceState(originList ? { jfflOrigin: originList } : null, '', url.toString());
    }

    function indexInfo() {
      const map = state.index?.scoringByLeague || {};
      if (state.activeLeague) {
        if (map[state.activeLeague]) return map[state.activeLeague];
        // 已选联盟但规则缺失时禁止静默回退到其他联盟；仅保留 slug 供 Store 按身份核实归档/接口
        return { slug: state.activeLeague };
      }
      return map[state.index?.defaultLeague] || Object.values(map)[0] || {};
    }

    let effective = null;
    let tablePool = null;
    let generation = 0;
    let refresh;
    function activeLeagueInfo() {
      return effective || indexInfo();
    }
    function currentRules() {
      return state.rulesState === 'ready' && effective ? effective.rules || {} : {};
    }
    function setSpotlight(text) {
      const spotlight = $('#atlas-spotlight');
      if (spotlight) spotlight.textContent = text;
    }
    function loadRules(_info, _season, _base, { preview, force = false } = {}) {
      const slug = state.activeLeague;
      if (refresh?.slug === slug) {
        if (preview) {
          refresh.preview = preview;
          if (refresh.cached) preview(refresh.cached);
        }
        return refresh.promise;
      }
      const id = ++generation;
      const info = indexInfo();
      const task = { slug, preview, cached: null, promise: null };
      refresh = task;
      let applying = Promise.resolve();
      task.promise = root.JFFLScoringStore.get(info, state.index.season, '../', {
        force,
        preview(profile) {
          if (id !== generation) return;
          task.cached = profile;
          task.preview?.(profile);
          if (!effective && state.rulesState !== 'computing')
            applying = applyRules(id, info, profile);
        },
      })
        .then(async (profile) => {
          await applying;
          return applyRules(id, info, profile);
        })
        .finally(() => {
          if (id === generation) refresh = null;
        });
      return task.promise;
    }
    async function applyRules(id, info, profile) {
      if (id !== generation) return null;
      const rules = profile?.rules || {};
      state.rulesSource = String(profile?.source || '');
      if (!Object.keys(rules).length) {
        effective = null;
        tablePool = null;
        state.rulesMode = 'none';
        if (!centerMode && centerApi) centerDirty = true;
        state.rulesState = 'unavailable';
        state.rulesSource = '';
        state.dynByPosLeague = {};
        setSpotlight('当前联盟计分规则暂不可用');
        renderTable();
        return profile;
      }
      const same = (other) =>
        other &&
        Object.keys(other).length === Object.keys(rules).length &&
        Object.entries(rules).every(([k, v]) => other[k] === v);
      if (effective && same(effective.rules)) return profile;
      if (!centerMode && centerApi) centerDirty = true;
      const missingSnapshot = state.index.roster.some(
        (r) => !validScore(r.scoresByLeague?.[state.activeLeague])
      );
      const changed = !same(info.rules) || missingSnapshot;
      if (!changed) {
        effective = { ...info, rules };
        tablePool = null;
        state.dynEpoch += 1;
        state.dynByPosLeague = {};
        state.rulesMode = 'snapshot';
        state.rulesState = 'ready';
        setSpotlight('');
        if (state.selectedId) void selectPlayer(state.selectedId);
        else renderTable();
        return profile;
      }
      // 实时规则与构建快照不同：动态重算完成前隐藏旧汇总，避免把旧规则结果当成当前分数
      effective = null;
      tablePool = null;
      state.dynEpoch += 1;
      state.dynByPosLeague = {};
      state.rulesMode = 'none';
      state.rulesState = 'computing';
      state.rulesSource = '';
      setSpotlight('计算中：正在按当前联盟规则重算得分…');
      renderTable();
      try {
        await Promise.all([...new Set(state.index.roster.map((r) => r.pos))].map(ensureShard));
        if (id !== generation) return null;
        effective = { ...info, rules };
        state.dynByPosLeague = {};
        state.rulesMode = 'dynamic';
        state.rulesState = 'ready';
        state.rulesSource = String(profile?.source || '');
        const pool = Object.assign(
          {},
          ...Object.keys(state.shards).map((pos) => ensureDynamicForShard(pos))
        );
        tablePool = pool;
        setSpotlight('');
        if (state.selectedId) void selectPlayer(state.selectedId);
        else renderTable();
      } catch {
        if (id !== generation) return null;
        effective = null;
        tablePool = null;
        state.dynByPosLeague = {};
        state.rulesMode = 'none';
        state.rulesState = 'error';
        state.rulesSource = '';
        setSpotlight('当前联盟得分暂不可用');
        renderTable();
      }
      return profile;
    }
    function ensureShard(pos) {
      const key = String(pos || '').toUpperCase();
      if (!POS_ORDER.includes(key)) return Promise.resolve(null);
      if (state.shards[key]) return Promise.resolve(state.shards[key]);
      // 同一位置分片共享在途请求：并发触发（如切换联盟/规则版本变化）不重复下载
      if (state.shardPending[key]) return state.shardPending[key];
      const shardFile = state.index?.positions?.[key]?.shard || `players-${key.toLowerCase()}.json`;
      const pending = fetch(`./data/${shardFile}`, { cache: 'no-cache' })
        .then((resp) => {
          if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
          return resp.json();
        })
        .then((data) => {
          state.shards[key] = data;
          return data;
        })
        .finally(() => {
          delete state.shardPending[key];
        });
      state.shardPending[key] = pending;
      return pending;
    }

    function ensureDynamicForShard(pos) {
      const key = String(pos || '').toUpperCase();
      const rules = currentRules();
      if (!Object.keys(rules).length) return {};
      const cacheKey = `${key}:${state.activeLeague}:${state.dynEpoch}`;
      if (state.dynByPosLeague[cacheKey]) return state.dynByPosLeague[cacheKey];
      const shard = state.shards[key];
      if (!shard || !Array.isArray(shard.players)) return {};
      const dyn = scoring.recomputeDynamicRatings(shard.players, rules, { minGames: 8 });
      state.dynByPosLeague[cacheKey] = dyn;
      return dyn;
    }

    function renderLeagueBar() {
      const host = $('#atlas-league-bar');
      if (!host || !state.index) return;
      const entries = Object.values(state.index.scoringByLeague || {});
      host.innerHTML = entries
        .map((entry) => {
          const active = entry.slug === state.activeLeague;
          return `<button type="button" class="ls-tab${active ? ' active' : ''}" role="tab" aria-selected="${active}" data-atlas-league="${esc(entry.slug)}">${esc(entry.shortName || entry.name)}</button>`;
        })
        .join('');
      host.querySelectorAll('[data-atlas-league]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const next = btn.getAttribute('data-atlas-league');
          if (next && next !== state.activeLeague) {
            state.activeLeague = next;
            effective = null;
            tablePool = null;
            state.dynEpoch += 1;
            state.dynByPosLeague = {};
            state.rulesMode = 'none';
            state.rulesState = 'loading';
            setSpotlight('正在更新联盟计分…');
            renderLeagueBar();
            if (centerMode) {
              ensureCenterBaseList();
              ensureRecap();
              ensureSnapshot();
              ensureReference();
            }
            renderTable();
            void loadRules();
            syncUrl();
          }
        });
      });
    }

    function renderPositionTabs() {
      const host = $('#atlas-pos-tabs');
      if (!host || !state.index) return;
      const allBtn = `<button type="button" class="atlas-pos-tab${state.posFilter === 'ALL' ? ' active' : ''}" data-pos="ALL">全部 <span>${state.index.roster.length}</span></button>`;
      const tabs = POS_ORDER.map((pos) => {
        const meta = state.index.positions?.[pos] || {};
        const active = state.posFilter === pos;
        return `<button type="button" class="atlas-pos-tab${active ? ' active' : ''}" data-pos="${pos}">${pos} <small>${esc(meta.label || '')}</small> <span>${meta.count ?? 0}</span></button>`;
      }).join('');
      host.innerHTML = allBtn + tabs;
      host.querySelectorAll('[data-pos]').forEach((btn) => {
        btn.addEventListener('click', () => {
          state.posFilter = btn.getAttribute('data-pos') || 'ALL';
          state.subPosFilter = 'ALL';
          state.showAllRows = false;
          renderPositionTabs();
          renderSubPosPills();
          renderTable();
          syncUrl();
        });
      });
    }

    function renderSubPosPills() {
      const host = $('#atlas-subpos-pills');
      if (!host) return;
      const showSub =
        state.activeLeague === 'salarycap' || ['ALL', 'DL', 'LB', 'DB'].includes(state.posFilter);
      host.hidden = !showSub;
      if (!showSub) return;
      const pills = ['ALL', ...SALARYCAP_SUBS]
        .map((sp) => {
          const active = state.subPosFilter === sp;
          return `<button type="button" class="atlas-sub-pill${active ? ' active' : ''}" data-subpos="${sp}">${sp === 'ALL' ? '细分不限' : sp}</button>`;
        })
        .join('');
      host.innerHTML = `<span class="atlas-sub-label">工资帽/IDP细分：</span>${pills}`;
      host.querySelectorAll('[data-subpos]').forEach((btn) => {
        btn.addEventListener('click', () => {
          state.subPosFilter = btn.getAttribute('data-subpos') || 'ALL';
          state.showAllRows = false;
          renderSubPosPills();
          renderTable();
        });
      });
    }

    function populateTeamFilter() {
      const sel = $('#atlas-team-filter');
      if (!sel || !state.index) return;
      const teams = [...new Set(state.index.roster.map((r) => r.team).filter(Boolean))].sort();
      sel.innerHTML =
        '<option value="ALL">全部球队</option>' +
        teams.map((tm) => `<option value="${esc(tm)}">${esc(tm)}</option>`).join('');
      sel.addEventListener('change', () => {
        state.teamFilter = sel.value || 'ALL';
        state.showAllRows = false;
        renderTable();
      });
    }

    function centerScoreFor(item) {
      if (state.rulesState !== 'ready') return null;
      const dynamic = state.rulesMode === 'dynamic';
      const dynScore = dynamic ? tablePool?.[item.id]?.score : null;
      const allowSnapshot = state.rulesMode === 'snapshot';
      const sc = scoreForLeague(item, state.activeLeague, dynScore, allowSnapshot);
      return validScore(sc) ? sc : null;
    }

    function weeklyRulesHash(rules) {
      return Object.keys(rules || {})
        .sort()
        .map((k) => `${k}=${rules[k]}`)
        .join('|');
    }

    function centerRulesVersion() {
      const byeStamp = byeWeeksDoc ? 'bye' : byeWeeksLoaded ? 'nobye' : 'bye-pending';
      return `${weeklyRulesHash(currentRules())}|${state.rulesSource || ''}|${byeStamp}`;
    }

    /**
     * WB-08 按需周分：仅当列表进入周视图/含周字段自定义视图时由 center-list 调用。
     * 缓存键包含联盟/赛季/规则指纹/数据版本/轮空表状态；切盟后的旧响应由 center-list token 丢弃。
     */
    let decisionPromise;
    async function attachDecision(doc, season) {
      if (season !== 2026) return;
      decisionPromise ||= fetch('./data/decision-2026.json', { cache: 'no-cache' })
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null);
      const d = await decisionPromise;
      if (d?.season === season) doc.decision = d;
    }
    async function loadCenterWeekly(ctx = {}) {
      const index = state.index;
      const weeklyMod = root.JFFLAtlasCenterWeekly || null;
      if (!index || !weeklyMod) return { doc: null, key: '', error: '周分模块未加载' };
      const league = state.activeLeague;
      if (ctx && ctx.league && ctx.league !== league) {
        return { doc: null, key: '', error: '联盟已切换（丢弃旧响应）' };
      }
      if (state.rulesState !== 'ready' || !effective) {
        return { doc: null, key: '', error: '当前联盟计分规则尚未就绪，未计算周分' };
      }
      const rules = currentRules();
      if (!Object.keys(rules).length) {
        return { doc: null, key: '', error: '无可靠计分规则：未计算周分（不套用默认规则）' };
      }
      const season = Number(index.season) || 2026;
      const hash = weeklyRulesHash(rules);
      const dataVersion = String(index.inputsSha256 || '');
      const byeStamp = byeWeeksDoc ? 'bye' : byeWeeksLoaded ? 'nobye' : 'bye-pending';
      const key = `${league}|${season}|${hash}|${dataVersion}|${byeStamp}|${ctx.dst ? 'dst14' : 'personal'}`;
      const cached = weeklyDocCache.get(key);
      if (cached && cached.doc && cached.doc.ok !== false) return { doc: cached.doc, key };
      if (ctx.dst) {
        if (season !== 2026) return { doc: null, key, error: '本赛季暂无 D/ST 数据' };
        const res = await fetch('./data/dst-w14.json', { cache: 'no-cache' });
        const dst = res.ok ? weeklyMod.dstRecords(await res.json(), rules) : null;
        if (!dst) return { doc: null, key, error: 'D/ST 数据或计分规则不完整' };
        const records = Object.values(dst);
        const doc = {
          ok: true,
          league,
          season,
          dst,
          byKey: Object.fromEntries(records.map((r) => [r.key, r])),
          aliases: {},
          settledWeeks: Array.from({ length: 14 }, (_, i) => i + 1),
          maxSettledWeek: 14,
          totals: { records: records.length },
          sourceLabel: 'ESPN D/ST W1–W14',
          rulesSource: state.rulesSource || '',
        };
        await attachDecision(doc, season);
        weeklyDocCache.set(key, { doc, key });
        return { doc, key };
      }
      const positions = Object.keys(index.positions || {});
      const shardPositions = positions.length ? positions : POS_ORDER;
      const shards = await Promise.all(shardPositions.map((pos) => ensureShard(pos)));
      const players = [];
      for (const shard of shards) {
        if (shard && Array.isArray(shard.players)) {
          for (const p of shard.players) players.push(p);
        }
      }
      const info = index.scoringByLeague?.[league] || {};
      const doc = weeklyMod.buildWeeklyDoc({
        players,
        rules,
        league,
        leagueName: info.shortName || info.name || league,
        season,
        dataVersion,
        rulesSource: state.rulesSource || '',
        sourceLabel: 'Atlas 逐周分片（players-*.json）× 当前联盟计分规则',
        weeksReg: Array.isArray(index.weeksReg) ? index.weeksReg : [],
        byeWeeks: byeWeeksDoc,
      });
      await attachDecision(doc, season);
      weeklyDocCache.set(key, { doc, key });
      return { doc, key };
    }

    function centerBaseKey() {
      return `base|${state.activeLeague}|${state.index?.season ?? ''}`;
    }

    function ensureCenterBaseList({ force = false } = {}) {
      if (!centerMode || !state.index || !baseStore) return;
      const scope = centerParams ? centerParams.centerScope : '';
      if (scope && scope !== 'atlas' && scope !== 'base' && scope !== 'board') {
        baseRequestToken += 1;
        return;
      }
      const key = centerBaseKey();
      if (baseListState.key === key && baseListState.status === 'loading') return;
      if (!force) {
        if (baseListState.key === key && ['ready', 'error'].includes(baseListState.status)) {
          return;
        }
      }
      const token = ++baseRequestToken;
      const keepDoc =
        baseListState.key === key && baseListState.status === 'ready' ? baseListState.doc : null;
      baseListState = { status: 'loading', doc: keepDoc, error: null, key };
      renderCenter();
      baseStore
        .load({ league: state.activeLeague, season: state.index.season, force })
        .then((doc) => {
          if (token !== baseRequestToken || key !== centerBaseKey()) return;
          baseListState = { status: 'ready', doc, error: null, key };
          renderCenter();
        })
        .catch((err) => {
          if (token !== baseRequestToken || key !== centerBaseKey()) return;
          baseListState = { status: 'error', doc: null, error: err || null, key };
          renderCenter();
        });
    }

    function ensureDraftStore() {
      if (recapStore) return recapStore;
      const mod = root.JFFLAtlasCenterRecap || null;
      if (!mod || typeof mod.createDraftStore !== 'function') return null;
      recapStore = mod.createDraftStore({
        fetchImpl: (url, opts) => fetch(url, opts),
      });
      return recapStore;
    }

    function ensureRecap({ force = false } = {}) {
      if (!centerMode || !centerParams) return;
      const store = ensureDraftStore();
      if (!store) return;
      if (centerParams.centerScope !== 'recap') {
        if (typeof store.cancel === 'function') store.cancel('recap');
        return;
      }
      const league = centerParams.centerLeague || 'elite';
      const query = String(centerParams.q || '').trim();
      const key = `${league}|${query}`;
      if (
        !force &&
        recapState.key === key &&
        ['loading', 'ready', 'error'].includes(recapState.status)
      ) {
        return;
      }
      const token = ++recapToken;
      recapState = {
        status: 'loading',
        doc: recapState.key === key ? recapState.doc || null : null,
        error: null,
        key,
      };
      renderCenter();
      store.loadRecap({ league, query }).then(
        (doc) => {
          if (token !== recapToken) return;
          recapState = { status: 'ready', doc, error: null, key };
          renderCenter();
        },
        (err) => {
          if (token !== recapToken) return;
          if (err && err.code === 'aborted') return;
          recapState = { status: 'error', doc: null, error: err || null, key };
          renderCenter();
        }
      );
    }

    function ensureSnapshot({ force = false } = {}) {
      if (!centerMode || !centerParams) return;
      const store = ensureDraftStore();
      if (!store) return;
      if (centerParams.centerScope !== 'rank') {
        if (typeof store.cancel === 'function') store.cancel('snapshot');
        return;
      }
      const league = centerParams.centerLeague || state.activeLeague || 'elite';
      const key = league;
      if (
        !force &&
        snapshotState.key === key &&
        ['loading', 'ready', 'error'].includes(snapshotState.status)
      ) {
        return;
      }
      const token = ++snapshotToken;
      snapshotState = {
        status: 'loading',
        doc: snapshotState.key === key ? snapshotState.doc || null : null,
        error: null,
        key,
      };
      renderCenter();
      store.loadSnapshot({ league }).then(
        (doc) => {
          if (token !== snapshotToken) return;
          snapshotState = { status: 'ready', doc, error: null, key };
          renderCenter();
        },
        (err) => {
          if (token !== snapshotToken) return;
          if (err && err.code === 'aborted') return;
          snapshotState = { status: 'error', doc: null, error: err || null, key };
          renderCenter();
        }
      );
    }

    function ensureBoardStore() {
      if (boardStore) return boardStore;
      const mod = root.JFFLAtlasCenterBoard || null;
      if (!mod || typeof mod.createBoardStore !== 'function') return null;
      boardStore = mod.createBoardStore({
        url: mod.REFERENCE_URL,
        fetchImpl: (url, opts) => fetch(url, opts),
      });
      return boardStore;
    }

    function ensureReference({ force = false } = {}) {
      if (!centerMode || !centerParams) return;
      const store = ensureBoardStore();
      if (!store) return;
      if (centerParams.centerScope !== 'board' && centerParams.mode !== 'draft') {
        if (typeof store.cancel === 'function') store.cancel();
        return;
      }
      const key = `reference-2026|${state.activeLeague || ''}`;
      if (
        !force &&
        referenceState.key === key &&
        ['loading', 'ready', 'error'].includes(referenceState.status)
      ) {
        return;
      }
      const token = ++referenceToken;
      referenceState = {
        status: 'loading',
        doc: referenceState.key === key ? referenceState.doc || null : null,
        error: null,
        key,
      };
      renderCenter();
      store.load({ season: 2026 }).then(
        (doc) => {
          if (token !== referenceToken) return;
          referenceState = { status: 'ready', doc, error: null, key };
          renderCenter();
        },
        (err) => {
          if (token !== referenceToken) return;
          if (err && (err.code === 'aborted' || err.name === 'AbortError')) return;
          referenceState = { status: 'error', doc: null, error: err || null, key };
          renderCenter();
        }
      );
    }

    function renderCenter() {
      if (!centerApi || !state.index) return;
      centerDirty = true;
      if (!centerMode || frame) return;
      if (!root.requestAnimationFrame) {
        flushCenter();
        return;
      }
      frame = root.requestAnimationFrame(() => {
        frame = 0;
        flushCenter();
      });
    }
    function flushCenter() {
      if (!centerMode || !centerDirty) return;
      centerDirty = false;
      const info = activeLeagueInfo();
      centerApi.update({
        index: state.index,
        league: state.activeLeague,
        leagueName: info?.shortName || info?.name || state.activeLeague,
        rulesState: state.rulesState,
        rulesMode: state.rulesMode,
        rulesVersion: centerRulesVersion(),
        rulesSource: state.rulesSource || '',
        byeWeeks: byeWeeksDoc,
        getScore: centerScoreFor,
        season: state.index.season,
        baseList: baseListState,
        recap: recapState,
        snapshot: snapshotState,
        reference: referenceState,
      });
    }

    function loadCenterByeWeeks(force = false) {
      if (!centerMode || (!force && (byeWeeksLoaded || byeWeeksLoading)) || !state.index) return;
      byeWeeksLoading = true;
      const season = Number(state.index.season);
      fetch('../data/bye-weeks.json', { cache: 'no-cache' })
        .then((resp) => {
          if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
          return resp.json();
        })
        .then((doc) => {
          byeWeeksLoaded = true;
          byeWeeksDoc = doc && Number(doc.season) === season ? doc : null;
        })
        .catch(() => {
          byeWeeksLoaded = true;
          byeWeeksDoc = null;
        })
        .finally(() => {
          byeWeeksLoading = false;
          renderCenter();
        });
    }

    async function activateCenterView() {
      await loadCenterModules();
      if (!initialCenterState && centerListMod?.parseCenterState) {
        const entry = new URLSearchParams(root.location?.search || '');
        if (entry.get('centerScope') === 'base') entry.delete('centerScope');
        const shared = !entry.get('centerScope') && entry.get('mode') === 'draft';
        if (shared) entry.set('centerScope', 'atlas');
        for (const [short, key] of [
          ['teams', 'centerBoardN'],
          ['slot', 'centerBoardS'],
          ['rounds', 'centerBoardRounds'],
        ]) {
          if (entry.has(short) && !entry.has(key)) entry.set(key, entry.get(short));
        }
        initialCenterState = {
          ...centerListMod.parseCenterState('?' + entry.toString()),
          sharedDraft: shared,
          snakeDraftFromUrl: ['centerBoardN', 'centerBoardS', 'centerBoardRounds'].some((k) =>
            entry.has(k)
          ),
        };
      }
      $('#atlas-app')?.classList?.add('is-center-mode');
      const section = $('#atlas-center');
      if (section) section.hidden = false;
      const oldControls = $('#atlas-controls');
      if (oldControls) oldControls.hidden = true;
      const oldWorkspace = $('#atlas-workspace');
      if (oldWorkspace) oldWorkspace.hidden = true;
      if (centerApi || !section) return;
      if (!centerListMod || typeof centerListMod.createCenterList !== 'function') {
        section.innerHTML =
          '<h1 id="center-title">球员数据中心 · 基础列表</h1>' +
          `<p class="empty-state">基础列表组件未能加载。可<a href="./?center=0&league=${encodeURIComponent(state.activeLeague || '')}">返回原球员图鉴</a>继续浏览。</p>`;
        return;
      }
      positionCenterHeading(true);
      const highlight = initPlayer
        ? state.index.roster.some((r) => r.id === initPlayer)
          ? { id: initPlayer }
          : { unknownId: initPlayer }
        : null;
      const centerBaseMod = root.JFFLAtlasCenterBase || null;
      if (!baseStore && centerBaseMod && typeof centerBaseMod.createBaseListStore === 'function') {
        baseStore = centerBaseMod.createBaseListStore({
          url: centerBaseMod.BASE_LIST_URL,
          fetchImpl: (url, opts) => fetch(url, opts),
        });
      }
      centerApi = centerListMod.createCenterList({
        root: section,
        initial: { ...(initialCenterState || {}), highlight, resume: pendingCenterRestore },
        viewModule: root.JFFLAtlasCenterViews || null,
        weeklyLoader: loadCenterWeekly,
        onStateChange: (params) => {
          centerParams = params || {};
          syncUrl();
          ensureCenterBaseList();
          ensureRecap();
          ensureSnapshot();
          ensureReference();
        },
        onScopeChange: () => {
          ensureCenterBaseList();
          ensureRecap();
          ensureSnapshot();
          ensureReference();
        },
        onRetry: () => {
          if (!state.index) void boot();
          else {
            void loadRules(null, null, null, { force: true });
            void loadCenterByeWeeks(true);
          }
        },
        onRetryBase: () => ensureCenterBaseList({ force: true }),
        onRetryRecap: () => ensureRecap({ force: true }),
        onRetrySnapshot: () => ensureSnapshot({ force: true }),
        onRetryReference: () => ensureReference({ force: true }),
        onPlayerNavigate: (id, context = {}, event, link) => {
          const { candidates, ...resume } = context;
          centerNavState = {
            ...resume,
            scrollY: Math.max(0, Number(root.scrollY) || 0),
            focusId: id || '',
          };
          syncUrl();
          if (navigateInline(event, link, candidates)) return;
          try {
            root.sessionStorage.setItem(
              'jffl.atlas.origin',
              JSON.stringify({ url: root.location.href, id, candidates })
            );
          } catch {
            /* 原图鉴链接始终可用 */
          }
        },
      });
      if (!centerPageShowBound) {
        centerPageShowBound = true;
        root.addEventListener('popstate', onHistory);
        root.addEventListener('pageshow', (event) => {
          if (!centerMode || !event?.persisted || !centerNavState) return;
          const view = centerNavState;
          const run = () => centerApi?.restore?.(view);
          if (typeof root.requestAnimationFrame === 'function') root.requestAnimationFrame(run);
          else run();
        });
      }
      loadCenterByeWeeks();
      ensureCenterBaseList();
      ensureRecap();
      ensureSnapshot();
      ensureReference();
    }

    function renderTable() {
      if (centerMode) {
        renderCenter();
        return;
      }
      rosterDirty = true;
      if ($('#atlas-list-panel')?.hidden && originList?.candidates?.includes(state.selectedId)) {
        syncCandidates();
        return;
      }
      const tbody = $('#atlas-roster-body');
      const countEl = $('#atlas-match-count');
      const moreBtn = $('#atlas-show-more');
      if (!tbody || !state.index) return;

      if (state.rulesState === 'loading') {
        if ($('#atlas-list-panel')?.hidden) return;
        tbody.innerHTML = '<tr><td colspan="8">正在读取计分规则…</td></tr>';
        return;
      }
      const filtered = filterRoster(state.index.roster, {
        pos: state.posFilter,
        subPos: state.subPosFilter,
        team: state.teamFilter,
        query: state.query,
      });
      const ready = state.rulesState === 'ready';
      const allowSnapshot = ready && state.rulesMode === 'snapshot';
      const dynPool = ready
        ? state.rulesMode === 'dynamic'
          ? tablePool || {}
          : tablePool || (state.posFilter !== 'ALL' ? ensureDynamicForShard(state.posFilter) : {})
        : {};
      const sorted = sortRoster(filtered, state.activeLeague, state.sortBy, dynPool, {
        allowSnapshot,
      });
      localOrder = sorted.map((r) => r.id);
      syncCandidates();
      if ($('#atlas-list-panel')?.hidden) return;
      rosterDirty = false;
      const visible = state.showAllRows ? sorted : sorted.slice(0, PAGE_LIMIT);

      if (countEl) countEl.textContent = `匹配 ${sorted.length} 名合格球员`;
      if (moreBtn) {
        moreBtn.hidden = state.showAllRows || sorted.length <= PAGE_LIMIT;
        moreBtn.textContent = `展开全部（其余 ${sorted.length - PAGE_LIMIT} 名）`;
      }

      tbody.innerHTML = visible.length
        ? visible
            .map((r, i) => {
              const s = scoreForLeague(r, state.activeLeague, dynPool[r.id]?.score, allowSnapshot);
              const selected = r.id === state.selectedId;
              const imgHtml = r.headshot
                ? `<img src="${esc(r.headshot)}" alt="" loading="lazy">`
                : '';
              return (
                `<tr class="${selected ? 'is-selected' : ''}" data-player-id="${esc(r.id)}" tabindex="0">` +
                `<td>${i + 1}</td>` +
                `<td><div class="atlas-player-cell"><span class="avatar">${imgHtml}</span><div><b>${esc(r.name)}</b><small>${esc(r.team || 'FA')} · ${esc(r.rawPos || r.pos)}</small></div></div></td>` +
                `<td><span class="atlas-pos-badge">${esc(r.pos)}</span></td>` +
                `<td>${esc(r.games)}</td>` +
                `<td><strong>${fixed(s.total)}</strong></td>` +
                `<td>${fixed(s.ppg)}</td>` +
                `<td>${fixed(s.p25)}</td>` +
                `<td>${fixed(s.p90)}</td>` +
                '</tr>'
              );
            })
            .join('')
        : '<tr><td colspan="8" class="empty-state">没有找到符合条件的球员。</td></tr>';

      tbody.querySelectorAll('tr[data-player-id]').forEach((tr) => {
        const pick = () => {
          void selectPlayer(tr.getAttribute('data-player-id'));
          if (root.innerWidth <= 1060) setRosterOpen(false);
        };
        tr.addEventListener('click', pick);
        tr.addEventListener('keydown', (e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            pick();
          }
        });
      });
      images();
    }

    async function selectPlayer(playerId) {
      const summary = state.index?.roster?.find((r) => r.id === playerId);
      if (!summary) return;
      state.selectedId = playerId;
      syncUrl();
      renderTable();

      const host = $('#atlas-spotlight');
      if (!host) return;
      host.innerHTML = '<div class="notice">正在载入球员雷达与分周明细…</div>';

      const epoch = state.dynEpoch;
      const league = state.activeLeague;
      try {
        const shard = await ensureShard(summary.pos);
        if (
          centerMode ||
          league !== state.activeLeague ||
          state.selectedId !== playerId ||
          epoch !== state.dynEpoch
        )
          return;
        const player = shard.players.find((p) => p.id === playerId);
        if (!player) {
          host.innerHTML = '<p class="empty-state">未在分片中找到该球员记录。</p>';
          return;
        }
        const ready = state.rulesState === 'ready';
        const rules = ready ? effective?.rules || {} : {};
        const hasRules = Object.keys(rules).length > 0;
        const allowSnapshot = ready && state.rulesMode === 'snapshot';
        const dynMap = ready ? ensureDynamicForShard(summary.pos) : {};
        const dyn = dynMap[playerId] || {};
        const leagueInfo = activeLeagueInfo();
        const leagueName = leagueInfo.shortName || leagueInfo.name || state.activeLeague;
        const sc = hasRules
          ? scoreForLeague(
              player,
              state.activeLeague,
              validScore(dyn.score) ? dyn.score : null,
              allowSnapshot
            )
          : {};
        const axes = shard.axes || state.index?.positions?.[summary.pos]?.axes || [];
        const overrides = {};
        if (hasRules && dyn.fantasy_p25) overrides.fantasy_p25 = dyn.fantasy_p25;
        if (hasRules && dyn.fantasy_p90) overrides.fantasy_p90 = dyn.fantasy_p90;

        const imgHtml = player.headshot
          ? `<img src="${esc(player.headshot)}" alt="${esc(player.name)}">`
          : '';
        const metaTags = [
          player.team || 'FA',
          `${player.rawPosition || player.position}（${player.position}）`,
          player.jersey ? `#${player.jersey}` : null,
          player.experience != null ? `第 ${Number(player.experience) + 1} 季` : null,
          `常规赛 ${player.games} 场`,
        ]
          .filter(Boolean)
          .join(' · ');

        const ratingMarkup = hasRules
          ? summary.pos === 'K'
            ? kCardsMod.renderKickerCardsMarkup(player, axes, overrides)
            : radarMod.renderDualRadarMarkup(player, axes, overrides)
          : '';

        const offHtml =
          hasRules && offenseMod && ['QB', 'RB', 'WR', 'TE'].includes(summary.pos)
            ? offenseMod.renderOffensePanelMarkup(player)
            : '';
        const defKHtml =
          hasRules && !offHtml && defenseKMod && ['DL', 'LB', 'DB', 'K'].includes(summary.pos)
            ? defenseKMod.renderDefenseKPanelMarkup(player, { rules })
            : '';
        const panelBody = offHtml || defKHtml || renderPanelPreviewMarkup(player);

        const notice =
          state.rulesState === 'computing'
            ? '计算中：正在按当前联盟规则重算得分…'
            : state.rulesState === 'error' || (ready && !validScore(sc))
              ? '当前联盟得分暂不可用'
              : state.rulesState === 'unavailable'
                ? '当前联盟计分规则暂不可用，仅展示球员基本资料。'
                : '';

        const total = centerScoreFor(summary)?.total;
        const rank = Number.isFinite(total)
          ? 1 + state.index.roster.filter((r) => centerScoreFor(r)?.total > total).length
          : null;
        host.innerHTML =
          `<div class="atlas-profile-head">` +
          `<div class="atlas-profile-id">${rank ? `<strong class="atlas-overall" title="当前联盟赛季得分排名">#${rank}</strong>` : ''}<span class="avatar atlas-avatar-lg">${imgHtml}</span>` +
          `<div><div class="eyebrow">${esc(leagueName)} ${hasRules ? '计分实时计算' : '计分规则暂不可用'}</div>` +
          `<h2>${esc(player.name)}</h2><p>${esc(metaTags)}</p></div></div>` +
          `<div class="atlas-kpi-grid">` +
          `<div><span>总得分</span><strong>${fixed(sc.total)}</strong></div>` +
          `<div><span>场均 PPG</span><strong>${fixed(sc.ppg)}</strong></div>` +
          `<div><span>下限 P25</span><strong>${fixed(sc.p25)}</strong></div>` +
          `<div><span>上限 P90</span><strong>${fixed(sc.p90)}</strong></div>` +
          `</div></div>` +
          (notice ? `<div class="notice">${esc(notice)}</div>` : '') +
          (hasRules
            ? renderWeeklyBarsMarkup(player.weekly, rules, player.rawPosition || player.position)
            : '') +
          ratingMarkup +
          `<div id="atlas-position-panel">${panelBody}</div>`;

        if (hasRules && summary.pos !== 'K') {
          radarMod.bindRadarInteractions(host, player, axes, overrides);
        }
        const panelHost = host.querySelector('#atlas-position-panel');
        if (offHtml && panelHost && offenseMod) {
          offenseMod.bindOffensePanelInteractions(panelHost, player, {
            onJumpPlayer: (rid) => void selectPlayer(rid),
          });
        } else if (defKHtml && panelHost && defenseKMod) {
          defenseKMod.bindDefenseKPanelInteractions(panelHost, player, { rules });
        }
        images();
      } catch (_err) {
        if (
          centerMode ||
          league !== state.activeLeague ||
          state.selectedId !== playerId ||
          epoch !== state.dynEpoch
        )
          return;
        host.innerHTML = '<p class="empty-state">加载球员分片失败，请刷新重试。</p>';
      }
    }

    async function boot() {
      try {
        const resp = await fetch('./data/atlas-index.json', { cache: 'no-cache' });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        state.index = await resp.json();

        const validLeagues = Object.keys(state.index.scoringByLeague || {});
        state.activeLeague =
          initLeague && validLeagues.includes(initLeague)
            ? initLeague
            : state.index.defaultLeague || validLeagues[0] || 'elite';
        if (!centerMode && initPos && POS_ORDER.includes(initPos.toUpperCase())) {
          state.posFilter = initPos.toUpperCase();
        }

        const banner = $('#atlas-status-banner');
        if (banner) {
          banner.innerHTML = formatStatusBannerMarkup(state.index);
        }

        renderLeagueBar();
        root.JFFLRuleViewer?.mount(indexInfo, state.index.season, '../', loadRules);
        if (!bootListenersBound) {
          bootListenersBound = true;
          root.addEventListener('focus', () => {
            if (!$('#sr-view')?.open) void loadRules(null, null, null, { force: true });
          });
        }
        if (centerMode) {
          await activateCenterView();
        } else {
          renderPositionTabs();
          renderSubPosPills();
          populateTeamFilter();
        }
        renderTable();

        bindProfile();
        if (centerMode) {
          state.selectedId = '';
        } else {
          const firstId =
            (initPlayer && state.index.roster.some((r) => r.id === initPlayer) && initPlayer) ||
            filterRoster(state.index.roster, { pos: state.posFilter })[0]?.id;
          state.selectedId = firstId || '';
        }
        await loadRules();
        if (centerMode && pendingCenterRestore) {
          const view = pendingCenterRestore;
          pendingCenterRestore = null;
          flushCenter();
          centerApi?.restore?.(view);
        }
      } catch (_err) {
        if (centerMode && centerApi) {
          centerApi.showLoadError(
            state.index
              ? '计分规则加载失败，请点击重试。'
              : '无法读取图鉴索引，请检查静态数据或点击重试。'
          );
        } else {
          const banner = $('#atlas-status-banner');
          if (banner) banner.textContent = '无法读取图鉴索引，请先运行 atlas build 或刷新重试。';
        }
      }
    }

    void boot();
  }

  function formatDegradedNote(indexDoc) {
    const degraded = (
      Array.isArray(indexDoc?.degradedFeatures) ? indexDoc.degradedFeatures : []
    ).filter((key) => key !== 'participation_coverage_and_routes');
    if (!degraded.length) return '';
    const caps = indexDoc?.capabilities || {};
    const notes = degraded.map((key) => {
      const rawNote = String(caps[key]?.note || '').trim();
      return rawNote || key;
    });
    return ` · 注：${notes.join('；')}`;
  }

  function formatStatusBannerMarkup(indexDoc) {
    const parsedSeason = Number(indexDoc?.season);
    const season =
      Number.isFinite(parsedSeason) && parsedSeason > 0 ? String(parsedSeason) : '赛季未提供';
    const wks = Array.isArray(indexDoc?.weeksReg) ? indexDoc.weeksReg : [];
    const wkLabel = wks.length ? `W${wks[0]}–W${wks[wks.length - 1]}` : '常规赛';
    const rosterLen = Array.isArray(indexDoc?.roster) ? indexDoc.roster.length : 0;
    const deg = formatDegradedNote(indexDoc);
    return (
      `<span class="pill">${esc(season)} 常规赛</span>` +
      `<span>已载入 ${rosterLen} 名合格球员（${wkLabel}），支持按联盟规则实时重算得分与 P25/P90${esc(deg)}</span>`
    );
  }

  const api = {
    filterRoster,
    sortRoster,
    formatDegradedNote,
    formatStatusBannerMarkup,
    renderWeeklyBarsMarkup,
    renderPanelPreviewMarkup,
    initAtlas,
  };
  root.JFFLAtlasApp = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initAtlas);
    else initAtlas();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this);
