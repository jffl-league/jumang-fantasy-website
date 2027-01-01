/* JFFL Player Analytics Atlas · lazy loader and state bridge for the Player Data Center (?center=1). */
(function (root) {
  'use strict';

  const POS_ORDER = ['QB', 'RB', 'WR', 'TE', 'DL', 'LB', 'DB', 'K'];
  let centerListMod = root.JFFLAtlasCenterList || null;

  async function loadCenterModules() {
    if (centerListMod && typeof centerListMod.createCenterList === 'function') return centerListMod;
    await import('./center-base.js');
    await import('./center-identity.js');
    await import('./center-idp.js');
    await import('./center-range.js');
    await import('./center-follow.js');
    await import('./center-recap-render.js');
    await import('./center-recap.js');
    await import('./center-compare.js');
    await import('./center-snake.js');
    await import('./center-board.js');
    await import('./center-weekly-render.js');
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

  function createCenterBridge(ctx) {
    const { $, state, initPlayer, validScore, scoreForLeague } = ctx;
    const win = ctx.rootGlobal || root;

    let initialCenterState = null;
    let centerApi = null;
    let centerParams = {};
    let centerNavState = null;
    let centerDirty = false;
    let frame = 0;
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
    let centerPageShowBound = false;
    let decisionPromise;

    function centerScoreFor(item) {
      if (state.rulesState !== 'ready') return null;
      const dynamic = state.rulesMode === 'dynamic';
      const tablePool = ctx.getTablePool();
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
      return `${weeklyRulesHash(ctx.currentRules())}|${state.rulesSource || ''}|${byeStamp}`;
    }

    async function attachDecision(doc, season) {
      if (season !== 2026) return;
      decisionPromise ||= fetch('./data/decision-2026.json', { cache: 'no-cache' })
        .then((r) => (r.ok ? r.json() : null))
        .catch(() => null);
      const d = await decisionPromise;
      if (d?.season === season) doc.decision = d;
    }

    /**
     * WB-08 按需周分：仅当列表进入周视图/含周字段自定义视图时由 center-list 调用。
     * 缓存键包含联盟/赛季/规则指纹/数据版本/轮空表状态；切盟后的旧响应由 center-list token 丢弃。
     */
    async function loadCenterWeekly(wCtx = {}) {
      const index = state.index;
      const weeklyMod = win.JFFLAtlasCenterWeekly || null;
      if (!index || !weeklyMod) return { doc: null, key: '', error: '周分模块未加载' };
      const league = state.activeLeague;
      if (wCtx && wCtx.league && wCtx.league !== league) {
        return { doc: null, key: '', error: '联盟已切换（丢弃旧响应）' };
      }
      if (state.rulesState !== 'ready' || !ctx.getEffective()) {
        return { doc: null, key: '', error: '当前联盟计分规则尚未就绪，未计算周分' };
      }
      const rules = ctx.currentRules();
      if (!Object.keys(rules).length) {
        return { doc: null, key: '', error: '无可靠计分规则：未计算周分（不套用默认规则）' };
      }
      const season = Number(index.season) || 2026;
      const hash = weeklyRulesHash(rules);
      const dataVersion = String(index.inputsSha256 || '');
      const byeStamp = byeWeeksDoc ? 'bye' : byeWeeksLoaded ? 'nobye' : 'bye-pending';
      const key = `${league}|${season}|${hash}|${dataVersion}|${byeStamp}|${wCtx.dst ? 'dst14' : 'personal'}`;
      const cached = weeklyDocCache.get(key);
      if (cached && cached.doc && cached.doc.ok !== false) return { doc: cached.doc, key };
      if (wCtx.dst) {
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
      const shards = await Promise.all(shardPositions.map((pos) => ctx.ensureShard(pos)));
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
      if (!ctx.isCenterMode() || !state.index || !baseStore) return;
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
      const mod = win.JFFLAtlasCenterRecap || null;
      if (!mod || typeof mod.createDraftStore !== 'function') return null;
      recapStore = mod.createDraftStore({
        fetchImpl: (url, opts) => fetch(url, opts),
      });
      return recapStore;
    }

    function ensureRecap({ force = false } = {}) {
      if (!ctx.isCenterMode() || !centerParams) return;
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
      if (!ctx.isCenterMode() || !centerParams) return;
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
      const mod = win.JFFLAtlasCenterBoard || null;
      if (!mod || typeof mod.createBoardStore !== 'function') return null;
      boardStore = mod.createBoardStore({
        url: mod.REFERENCE_URL,
        fetchImpl: (url, opts) => fetch(url, opts),
      });
      return boardStore;
    }

    function ensureReference({ force = false } = {}) {
      if (!ctx.isCenterMode() || !centerParams) return;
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
      if (!ctx.isCenterMode() || frame) return;
      if (!win.requestAnimationFrame) {
        flushCenter();
        return;
      }
      frame = win.requestAnimationFrame(() => {
        frame = 0;
        flushCenter();
      });
    }

    function flushCenter() {
      if (!ctx.isCenterMode() || !centerDirty) return;
      centerDirty = false;
      const info = ctx.activeLeagueInfo();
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
      if (!ctx.isCenterMode() || (!force && (byeWeeksLoaded || byeWeeksLoading)) || !state.index)
        return;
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
        const entry = new URLSearchParams(win.location?.search || '');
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
      ctx.positionCenterHeading(true);
      const highlight = initPlayer
        ? state.index.roster.some((r) => r.id === initPlayer)
          ? { id: initPlayer }
          : { unknownId: initPlayer }
        : null;
      const centerBaseMod = win.JFFLAtlasCenterBase || null;
      if (!baseStore && centerBaseMod && typeof centerBaseMod.createBaseListStore === 'function') {
        baseStore = centerBaseMod.createBaseListStore({
          url: centerBaseMod.BASE_LIST_URL,
          fetchImpl: (url, opts) => fetch(url, opts),
        });
      }
      centerApi = centerListMod.createCenterList({
        root: section,
        initial: {
          ...(initialCenterState || {}),
          highlight,
          resume: ctx.getPendingCenterRestore(),
        },
        viewModule: win.JFFLAtlasCenterViews || null,
        weeklyLoader: loadCenterWeekly,
        onStateChange: (params) => {
          centerParams = params || {};
          ctx.syncUrl();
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
          if (!state.index) void ctx.boot();
          else {
            void ctx.loadRules(null, null, null, { force: true });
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
            scrollY: Math.max(0, Number(win.scrollY) || 0),
            focusId: id || '',
          };
          ctx.syncUrl();
          if (ctx.navigateInline(event, link, candidates)) return;
          try {
            win.sessionStorage.setItem(
              'jffl.atlas.origin',
              JSON.stringify({ url: win.location.href, id, candidates })
            );
          } catch {
            /* 原图鉴链接始终可用 */
          }
        },
      });
      if (!centerPageShowBound) {
        centerPageShowBound = true;
        win.addEventListener('popstate', ctx.onHistory);
        win.addEventListener('pageshow', (event) => {
          if (!ctx.isCenterMode() || !event?.persisted || !centerNavState) return;
          const view = centerNavState;
          const run = () => centerApi?.restore?.(view);
          if (typeof win.requestAnimationFrame === 'function') win.requestAnimationFrame(run);
          else run();
        });
      }
      loadCenterByeWeeks();
      ensureCenterBaseList();
      ensureRecap();
      ensureSnapshot();
      ensureReference();
    }

    return {
      centerScoreFor,
      ensureCenterBaseList,
      ensureRecap,
      ensureSnapshot,
      ensureReference,
      renderCenter,
      flushCenter,
      activateCenterView,
      getCenterApi: () => centerApi,
      getCenterParams: () => centerParams,
      getCenterNavState: () => centerNavState,
      setCenterNavState: (v) => {
        centerNavState = v;
      },
      markDirty: () => {
        if (centerApi) centerDirty = true;
      },
      isDirty: () => centerDirty,
    };
  }

  const api = { loadCenterModules, createCenterBridge };
  root.JFFLAtlasCenterBridge = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : window);
