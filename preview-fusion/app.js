/* Main weekly center orchestrator: parallel data loading, league switching, and rendering. */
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
  const stamp = u.stamp || ((v) => String(v || ''));
  const tzLabel = u.tzLabel || (() => '本地时间');
  const tzDisplay = u.tzDisplay || (() => '本地时间');
  const avatar =
    u.avatar || ((_url, name) => `<span>${esc(String(name || '').slice(0, 1))}</span>`);
  const images = u.images || (() => {});
  const debounce = u.debounce || ((fn) => fn);
  const edgeApiEnabled = u.edgeApiEnabled || (() => false);
  const seedEnabled = u.seedEnabled || (() => false);
  const $ = (s) => (typeof document !== 'undefined' ? document.querySelector(s) : null);

  let league,
    teams = [],
    matches = [],
    filter = 'all',
    leagueDataSource = 'static',
    byeTeams = new Set();
  const leagueCache = {};
  const byeWeeksCache = {};

  const manager = (t) => t.managers.map((m) => m.name).join(' / ');
  const nickname = (t) =>
    t.managers
      .map((m) => m.nickname)
      .filter(Boolean)
      .join(' / ');
  const byId = (id) => teams.find((t) => t.id === id);

  root.manager = manager;
  root.nickname = nickname;
  root.byId = byId;
  root.byeTeams = byeTeams;

  function applyByeWeeks(data, week) {
    const list = data?.weeks?.[String(week)];
    byeTeams = new Set(Array.isArray(list) ? list : []);
    root.byeTeams = byeTeams;
  }

  async function fetchByeWeeksData(entry) {
    const slug = entry?.slug || 'elite';
    if (Object.prototype.hasOwnProperty.call(byeWeeksCache, slug)) {
      return byeWeeksCache[slug];
    }
    const urls = root.JFFLLeagueRegistry?.byeWeeksUrls
      ? root.JFFLLeagueRegistry.byeWeeksUrls(entry)
      : ['data/bye-weeks.json'];
    for (const url of urls) {
      try {
        const response = await fetch(url, { cache: 'no-cache' });
        if (!response.ok) continue;
        const data = await response.json();
        byeWeeksCache[slug] = data;
        return data;
      } catch {}
    }
    byeWeeksCache[slug] = null;
    return null;
  }

  async function loadByeWeeks(entry) {
    byeTeams = new Set();
    root.byeTeams = byeTeams;
    const data = await fetchByeWeeksData(entry);
    applyByeWeeks(data, league?.week);
  }

  async function loadSyncStatus(entry) {
    const host = $('#sync-health');
    if (!host) return;
    const hide = () => {
      host.hidden = true;
      host.innerHTML = '';
    };
    const statusUrl = root.JFFLLeagueRegistry?.syncStatusUrl
      ? root.JFFLLeagueRegistry.syncStatusUrl(entry)
      : 'data/sync-status.json';
    try {
      const response = await fetch(statusUrl, { cache: 'no-cache' });
      if (!response.ok) return hide();
      const data = await response.json();
      const html = root.JFFLDualSync?.renderHealth?.(data, stamp);
      if (!html) return hide();
      host.innerHTML = html;
      host.hidden = false;
    } catch {
      hide();
    }
  }

  function runBackgroundPbpLoad(active, slug) {
    void root.JFFLPbpChart.loadSnapshot({ dataDir: active?.dataDir }).then(() => {
      if (!league || (root.JFFLLeagueRegistry?.getActive?.()?.slug || 'elite') !== slug) return;
      root.JFFLFusion.report(root.JFFLPbpChart.displayData(league), {
        stamp,
        openMatch: root.openMatch,
      });
      const current = $('#detail-content')?.dataset?.openMatchId;
      if ($('#detail')?.open && current && matches.some((m) => m.id === Number(current)))
        root.openMatch(Number(current));
    });
  }

  function scheduleBackgroundPbpLoad(active, slug) {
    let immediate = false;
    try {
      immediate = new URLSearchParams(location.search).get('longreport') === '1';
    } catch {}
    if (immediate) {
      runBackgroundPbpLoad(active, slug);
      return;
    }
    const start = () => runBackgroundPbpLoad(active, slug);
    if (typeof window !== 'undefined' && typeof window.requestIdleCallback === 'function') {
      window.requestIdleCallback(start, { timeout: 1200 });
    } else {
      setTimeout(start, 0);
    }
  }

  async function loadLeague(entry) {
    const active = entry || root.JFFLLeagueRegistry?.getActive?.();
    const slug = active?.slug || 'elite';
    if (leagueCache[slug]) {
      scheduleBackgroundPbpLoad(active, slug);
      return leagueCache[slug];
    }
    scheduleBackgroundPbpLoad(active, slug);
    const staticUrl = root.JFFLLeagueRegistry?.dataUrl
      ? root.JFFLLeagueRegistry.dataUrl(active, 'league.json')
      : 'data/league.json';
    const candidates =
      edgeApiEnabled() && (!active || active.dataDir === 'data')
        ? [
            ['/api/league', 'kv'],
            [staticUrl, 'static'],
          ]
        : [[staticUrl, 'static']];
    for (const [url, source] of candidates) {
      const controller = new AbortController(),
        timer = setTimeout(() => controller.abort(), 6000);
      try {
        const response = await fetch(url, { cache: 'no-cache', signal: controller.signal });
        if (!response.ok) continue;
        const data = await response.json();
        if (
          data.schemaVersion !== 1 ||
          !Array.isArray(data.teams) ||
          data.teams.length < 2 ||
          !Array.isArray(data.matchups) ||
          !data.matchups.length
        )
          continue;
        leagueDataSource = ['static', 'kv', 'kv+pbp'].includes(
          response.headers.get('X-Data-Source')
        )
          ? response.headers.get('X-Data-Source')
          : source;
        const seeded = seedEnabled() ? await root.JFFLFusion.loadSeed(data) : data;
        leagueCache[slug] = seeded;
        return seeded;
      } catch {
      } finally {
        clearTimeout(timer);
      }
    }
    throw Error('snapshot_unavailable');
  }

  function scheduleNote() {
    const phase = league.phase === 'closed' ? '上周收官' : '本周进行中';
    const source = leagueDataSource === 'static' ? '站内数据' : '接口数据';
    return `${phase} · ${source} · 赛后自动同步与定期更新；数据以最近同步时间为准，刷新页面可查看最新进展。概率模型保留原始时间；走势记录各节点的真实胜率。`;
  }

  function applyLeagueBrand(entry, leagueData) {
    const leagueName = leagueData?.leagueName || entry?.name || '巨蟒橄榄球范特西联盟';
    const brandTitle = entry?.brand?.title || leagueName;
    const brandCode = entry?.brand?.code || 'JFFL';
    const established = entry?.brand?.established || 2026;
    const headerTitle = $('header .brand-title');
    if (headerTitle) {
      headerTitle.innerHTML = `${esc(brandTitle)}<small>${esc(brandCode)} · EST. ${esc(established)}</small>`;
    }
    const espnLink = $('#espn-league-link');
    const lid = leagueData?.leagueId || entry?.leagueId;
    if (espnLink && lid) {
      espnLink.setAttribute('href', `https://fantasy.espn.com/football/league?leagueId=${lid}`);
    }
    const teamCount = Array.isArray(leagueData?.teams) ? leagueData.teams.length : 0;
    if (teamCount > 0) {
      const heroTeamCount = $('#hero-team-count');
      if (heroTeamCount) heroTeamCount.textContent = String(teamCount);
      const heroTeamBadge = $('#hero-team-badge');
      if (heroTeamBadge) heroTeamBadge.textContent = `${teamCount} 支球队`;
    }
    if (leagueData?.season) {
      const heroSeason = $('#hero-season');
      if (heroSeason) heroSeason.textContent = `${leagueData.season} 赛季`;
    }
    $('#data-banner').innerHTML =
      `<span class="pill">ESPN 数据</span><span>${esc(leagueName)} · ${leagueData.season} 赛季 · 真实数据快照，非实时比分</span>`;
  }

  function renderLeagueSwitch(manifest, activeSlug) {
    const host = $('#league-switch');
    if (!host) return;
    const list = Array.isArray(manifest?.leagues) ? manifest.leagues : [];
    if (list.length <= 1) {
      host.hidden = true;
      host.innerHTML = '';
      return;
    }
    host.hidden = false;
    const activeEntry = list.find((item) => item.slug === activeSlug) || list[0];
    host.innerHTML =
      '<span class="ls-label">切换联盟</span>' +
      '<div class="ls-tabs" role="tablist" aria-label="联盟列表">' +
      list
        .map((item) => {
          const isActive = item.slug === activeSlug;
          return `<button type="button" class="ls-tab${isActive ? ' active' : ''}" role="tab" aria-selected="${isActive}" data-league-switch="${esc(item.slug)}">${esc(item.shortName || item.name)}</button>`;
        })
        .join('') +
      '</div>' +
      '<button id="sr-open" type="button" aria-haspopup="dialog" disabled>联盟计分规则</button>' +
      `<span class="ls-note">当前：${esc(activeEntry.name || activeEntry.slug)}</span>`;
    root.JFFLRuleViewer?.mount(
      () => ({ ...activeEntry, rules: undefined }),
      activeEntry.season,
      './'
    );
    host.querySelectorAll('[data-league-switch]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const targetSlug = /** @type {HTMLElement} */ (btn).dataset.leagueSwitch;
        if (targetSlug && targetSlug !== activeSlug) void switchLeague(targetSlug);
      });
    });
  }

  function renderMatches() {
    const list = matches.filter((m) => filter === 'all' || m.status === filter);
    $('#matches').innerHTML = list.length
      ? list
          .map((m) =>
            root.JFFLMatchCard.render(m, {
              byId,
              avatar,
              manager,
              nickname,
              week: league.week,
              stamp,
            })
          )
          .join('')
      : '<p class="empty-state">此状态下暂无对阵。</p>';
    $('#match-count').textContent = `显示 ${list.length} 组对阵`;
    images();
  }

  function ranksCtx() {
    return { league, teams, manager, nickname, openTeam: root.openTeam };
  }

  async function renderLeagueData(entry, data, byeData) {
    league = data;
    teams = (league.teams || [])
      .slice()
      .sort((a, b) => (a.rank ?? 999) - (b.rank ?? 999) || (a.id || 0) - (b.id || 0));
    league.teams = teams;
    matches = league.matchups;
    filter = 'all';
    root.league = league;
    root.teams = teams;
    root.matches = matches;

    if (byeData !== undefined) {
      applyByeWeeks(byeData, league?.week);
    } else {
      await loadByeWeeks(entry);
    }
    applyLeagueBrand(entry, league);
    $('#week-title').innerHTML =
      `WEEK ${league.week} <span>${matches.every((m) => m.playoffTierType === 'NONE') ? '常规赛' : '季后赛'}</span>`;
    $('#week-stats').innerHTML =
      `<div><strong>${matches.length}</strong><span>组对阵</span></div><div><strong>${teams.length}</strong><span>支球队</span></div><div><strong>${matches.filter((m) => m.status === 'final').length}</strong><span>组已结束</span></div>`;
    $('#sync-note').innerHTML =
      `<span>最近同步：${stamp(league.syncedAt)}${league.lastSync?.checkpoint ? ' · 检查点 ' + esc(league.lastSync.checkpoint) : ''}</span><span>${esc(scheduleNote())}</span><small>页面时间：本地时间 · ${esc(tzDisplay(league.syncedAt))}</small>`;
    $('#ranking-note').textContent =
      `按 ESPN 当前排位；累计战绩和总得分直接取自 ESPN。排名来源更新时间：${stamp(league.standingsUpdatedAt)}（${tzLabel(league.standingsUpdatedAt)}）。点击球队查看经理昵称和完整阵容。`;
    renderMatches();
    root.JFFLStandings.renderRanks(ranksCtx());
    root.renderPlayoffs();
    root.JFFLFusion.report(root.JFFLPbpChart.displayData(league), {
      stamp,
      openMatch: root.openMatch,
    });
    void loadSyncStatus(entry);
  }

  async function switchLeague(slug) {
    if (!root.JFFLLeagueRegistry) return;
    if ($('#detail')?.open) $('#detail').close();
    const nextEntry = root.JFFLLeagueRegistry.setActive(slug);
    root.JFFLLeagueRegistry.updateUrl(nextEntry.slug);
    renderLeagueSwitch(root.JFFLLeagueRegistry.getManifest(), nextEntry.slug);
    try {
      const [data, byeData] = await Promise.all([
        loadLeague(nextEntry),
        fetchByeWeeksData(nextEntry),
      ]);
      await renderLeagueData(nextEntry, data, byeData);
    } catch {
      $('#data-banner').textContent = `${nextEntry.name || nextEntry.slug} 数据暂时无法加载。`;
      $('#matches').innerHTML = '<p class="empty-state">数据加载失败。</p>';
    }
  }

  async function init() {
    try {
      const reg = root.JFFLLeagueRegistry;
      const defaultEntry = reg?.DEFAULT_ENTRY || null;
      const reqSlug = reg?.parseRequestedSlug ? reg.parseRequestedSlug() : '';
      let savedSlug = '';
      try {
        savedSlug = (root.localStorage?.getItem('jfflActiveLeague') || '').trim().toLowerCase();
      } catch {}
      const speculateDefault =
        Boolean(defaultEntry) && !reqSlug && (!savedSlug || savedSlug === defaultEntry.slug);
      const specLeaguePromise = speculateDefault
        ? loadLeague(defaultEntry).catch(() => null)
        : null;
      const specByePromise = speculateDefault
        ? fetchByeWeeksData(defaultEntry).catch(() => undefined)
        : null;

      const state = reg?.loadManifest ? await reg.loadManifest() : { manifest: null, active: null };
      if (state.manifest && state.active) {
        renderLeagueSwitch(state.manifest, state.active.slug);
      }
      const useSpec = speculateDefault && state.active && state.active.slug === defaultEntry.slug;
      const dataPromise =
        useSpec && specLeaguePromise
          ? specLeaguePromise.then((res) => res || loadLeague(state.active))
          : loadLeague(state.active);
      const byePromise =
        useSpec && specByePromise
          ? specByePromise.then((res) =>
              res !== undefined ? res : fetchByeWeeksData(state.active)
            )
          : fetchByeWeeksData(state.active);
      const [data, byeData] = await Promise.all([dataPromise, byePromise]);
      await renderLeagueData(state.active, data, byeData);
    } catch {
      $('#data-banner').textContent = '联盟数据暂时无法加载，请刷新页面重试。';
      $('#matches').innerHTML = '<p class="empty-state">数据加载失败。</p>';
    }
  }

  function mount() {
    if (typeof document === 'undefined' || !$('#matches')) return;
    root.JFFLStandings?.initTabs(ranksCtx);
    $('#matches')?.addEventListener('click', (e) => {
      const target = /** @type {HTMLElement | null} */ (e.target);
      const card = target?.closest?.('[data-match]');
      if (card) root.openMatch(+(/** @type {HTMLElement} */ (card).dataset.match));
    });
    $('#team-search')?.addEventListener(
      'input',
      debounce(() => root.JFFLStandings.renderRanks(ranksCtx()), 120)
    );
    const dialog = $('#detail');
    if (dialog) {
      $('#close-dialog').onclick = () => dialog.close();
      dialog.addEventListener('click', (e) => {
        if (e.target === dialog) {
          const r = dialog.getBoundingClientRect();
          if (
            e.clientX < r.left ||
            e.clientX > r.right ||
            e.clientY < r.top ||
            e.clientY > r.bottom
          )
            dialog.close();
        }
      });
    }
    root.JFFLSiteNav?.bindNavLinks('nav a');
    init();
    let _resizeRaf = null;
    root.addEventListener?.(
      'resize',
      () => {
        if (_resizeRaf !== null) return;
        _resizeRaf = requestAnimationFrame(() => {
          _resizeRaf = null;
          root.JFFLMatchDetail?.fitWideDetailBlocks();
        });
      },
      { passive: true }
    );
  }

  const api = { init: mount };
  root.JFFLMainApp = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
