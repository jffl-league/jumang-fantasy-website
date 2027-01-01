/* JFFL Player Analytics Atlas overview controller: boot, rules sync, routing, and screen orchestration. */
(function (root) {
  'use strict';

  const u = root.JFFLUtils || {};
  const debounce = u.debounce || ((fn) => fn);
  const scoring =
    root.JFFLAtlasScoring || (typeof require === 'function' ? require('./scoring.js') : null);
  const rosterViewMod =
    root.JFFLAtlasRosterView ||
    (typeof require === 'function' ? require('./roster-view.js') : null);
  const centerBridgeMod =
    root.JFFLAtlasCenterBridge ||
    (typeof require === 'function' ? require('./center-bridge.js') : null);

  const {
    POS_ORDER,
    validScore,
    scoreForLeague,
    filterRoster,
    sortRoster,
    renderWeeklyBarsMarkup,
    renderPanelPreviewMarkup,
    formatDegradedNote,
    formatStatusBannerMarkup,
  } = rosterViewMod;

  const $ = (s) => (typeof document !== 'undefined' ? document.querySelector(s) : null);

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

    let rosterDirty = true;
    let bootListenersBound = false;
    let oldControlsBound = false;
    let effective = null;
    let tablePool = null;
    let generation = 0;
    let refresh;

    const centerBridge = centerBridgeMod.createCenterBridge({
      $,
      rootGlobal: root,
      state,
      initPlayer,
      validScore,
      scoreForLeague,
      currentRules: () => currentRules(),
      getEffective: () => effective,
      getTablePool: () => tablePool,
      activeLeagueInfo: () => activeLeagueInfo(),
      ensureShard: (pos) => ensureShard(pos),
      isCenterMode: () => centerMode,
      positionCenterHeading: (c) => positionCenterHeading(c),
      getPendingCenterRestore: () => pendingCenterRestore,
      syncUrl: () => syncUrl(),
      boot: () => boot(),
      loadRules: (i, s, b, o) => loadRules(i, s, b, o),
      navigateInline: (e, l, c) => navigateInline(e, l, c),
      onHistory: (e) => onHistory(e),
    });

    const rosterView = rosterViewMod.createRosterView({
      $,
      rootGlobal: root,
      state,
      isCenterMode: () => centerMode,
      renderCenter: () => centerBridge.renderCenter(),
      originHasSelectedCandidate: () => Boolean(originList?.candidates?.includes(state.selectedId)),
      syncCandidates: () => syncCandidates(),
      getTablePool: () => tablePool,
      getEffective: () => effective,
      activeLeagueInfo: () => activeLeagueInfo(),
      ensureShard: (pos) => ensureShard(pos),
      ensureDynamicForShard: (pos) => ensureDynamicForShard(pos),
      centerScoreFor: (item) => centerBridge.centerScoreFor(item),
      setRosterDirty: (v) => {
        rosterDirty = v;
      },
      setLocalOrder: (list) => {
        localOrder = list;
      },
      setRosterOpen: (open) => setRosterOpen(open),
      syncUrl: () => syncUrl(),
      onLeagueSelect: (next) => {
        state.activeLeague = next;
        effective = null;
        tablePool = null;
        state.dynEpoch += 1;
        state.dynByPosLeague = {};
        state.rulesMode = 'none';
        state.rulesState = 'loading';
        setSpotlight('正在更新联盟计分…');
        rosterView.renderLeagueBar();
        if (centerMode) {
          centerBridge.ensureCenterBaseList();
          centerBridge.ensureRecap();
          centerBridge.ensureSnapshot();
          centerBridge.ensureReference();
        }
        rosterView.renderTable();
        void loadRules();
        syncUrl();
      },
    });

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
              rosterView.renderTable();
            }, 120)
          );
        }
        $('#atlas-sort')?.addEventListener('change', (e) => {
          state.sortBy = e.target.value || 'total';
          rosterView.renderTable();
        });
        $('#atlas-show-more')?.addEventListener('click', () => {
          state.showAllRows = true;
          rosterView.renderTable();
        });
      }
    }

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
        rosterView.renderPositionTabs();
        rosterView.renderSubPosPills();
        rosterView.populateTeamFilter();
        bindProfile();
      }
      setRosterOpen(false);
      void rosterView.selectPlayer(id);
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
        centerBridge.setCenterNavState(e.state.jfflCenter);
        if (centerBridge.isDirty()) centerBridge.flushCenter();
        const view = centerBridge.getCenterNavState();
        const restore = () => {
          if (!centerMode || view !== centerBridge.getCenterNavState()) return;
          centerBridge.getCenterApi().restore(view);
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
      if (open && rosterDirty) rosterView.renderTable();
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
      void rosterView.selectPlayer(id);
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

    function syncUrl() {
      if (!root.history?.replaceState) return;
      const url = new URL(root.location.href);
      url.searchParams.set('league', state.activeLeague);
      if (centerMode) {
        const centerParams = centerBridge.getCenterParams();
        if (centerParams && centerParams.centerScope !== 'board') {
          url.searchParams.delete('mode');
        }
        for (const [key, value] of Object.entries(centerParams || {})) {
          if (value === null || value === undefined || value === '') url.searchParams.delete(key);
          else url.searchParams.set(key, String(value));
        }
        const prevState =
          root.history.state && typeof root.history.state === 'object' ? root.history.state : {};
        const centerNavState = centerBridge.getCenterNavState();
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
        if (!centerMode) centerBridge.markDirty();
        state.rulesState = 'unavailable';
        state.rulesSource = '';
        state.dynByPosLeague = {};
        setSpotlight('当前联盟计分规则暂不可用');
        rosterView.renderTable();
        return profile;
      }
      const same = (other) =>
        other &&
        Object.keys(other).length === Object.keys(rules).length &&
        Object.entries(rules).every(([k, v]) => other[k] === v);
      if (effective && same(effective.rules)) return profile;
      if (!centerMode) centerBridge.markDirty();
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
        if (state.selectedId) void rosterView.selectPlayer(state.selectedId);
        else rosterView.renderTable();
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
      rosterView.renderTable();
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
        if (state.selectedId) void rosterView.selectPlayer(state.selectedId);
        else rosterView.renderTable();
      } catch {
        if (id !== generation) return null;
        effective = null;
        tablePool = null;
        state.dynByPosLeague = {};
        state.rulesMode = 'none';
        state.rulesState = 'error';
        state.rulesSource = '';
        setSpotlight('当前联盟得分暂不可用');
        rosterView.renderTable();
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

        rosterView.renderLeagueBar();
        root.JFFLRuleViewer?.mount(indexInfo, state.index.season, '../', loadRules);
        if (!bootListenersBound) {
          bootListenersBound = true;
          root.addEventListener('focus', () => {
            if (!$('#sr-view')?.open) void loadRules(null, null, null, { force: true });
          });
        }
        if (centerMode) {
          await centerBridge.activateCenterView();
        } else {
          rosterView.renderPositionTabs();
          rosterView.renderSubPosPills();
          rosterView.populateTeamFilter();
        }
        rosterView.renderTable();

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
          centerBridge.flushCenter();
          centerBridge.getCenterApi()?.restore?.(view);
        }
      } catch (_err) {
        const centerApi = centerBridge.getCenterApi();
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
})(typeof globalThis !== 'undefined' ? globalThis : window);
