/* JFFL Player Data Center · 2026 选秀复盘、2027 快照与无图鉴基础摘要。 */
(function (root) {
  'use strict';

  const u = typeof require === 'function' ? require('../shared/utils.js') : root.JFFLUtils;
  const { normalizeText, queryTokens, formatNumber } = u;
  const renderMod =
    root.JFFLAtlasCenterRecapRender ||
    (typeof require === 'function' ? require('./center-recap-render.js') : null);
  const {
    LEAGUE_TABS,
    SNAPSHOT_EMPTY_TEXT,
    RECAP_EMPTY_TEXT,
    SNAPSHOT_POS_FILTERS,
    displayNumber,
    moneyText,
    formatUtcWithOffset,
    createRecapRenderers,
  } = renderMod;

  const RECAP_URL = '../data/center/draft-recap-2026.json';
  const SNAPSHOT_URL = '../data/center/draft-snapshot-2027.json';
  const RECAP_SCHEMA = 'wb04b3-recap-1';
  const SNAPSHOT_QUERY_SCHEMA = 'wb04b3-snapshot-query-1';
  const UNSELECTED_PREVIEW_LIMIT = 30;
  const DEFAULT_SNAKE = { teams: 16, slot: 1, rounds: 5, jump: 1 };

  function tokensMatch(haystack, tokens) {
    if (!tokens.length) return true;
    const words = String(haystack || '').split(' ');
    return tokens.every((token) =>
      words.some((word) => word.startsWith(token) || (token.length >= 3 && word.includes(token)))
    );
  }

  function validateRecapDoc(doc) {
    if (!doc || typeof doc !== 'object' || Array.isArray(doc)) return false;
    if (doc.schema !== RECAP_SCHEMA) return false;
    if (doc.state !== undefined && typeof doc.state !== 'string') return false;
    if (!doc.leagues || typeof doc.leagues !== 'object' || Array.isArray(doc.leagues)) return false;
    for (const slug of Object.keys(doc.leagues)) {
      const league = doc.leagues[slug];
      if (!league || typeof league !== 'object' || Array.isArray(league)) return false;
      if (!Array.isArray(league.events)) return false;
    }
    if (doc.search !== undefined) {
      if (!doc.search || typeof doc.search !== 'object' || Array.isArray(doc.search)) return false;
      if (doc.search.unselected !== undefined && !Array.isArray(doc.search.unselected))
        return false;
    }
    return true;
  }

  function validateSnapshotQuery(doc) {
    if (!doc || typeof doc !== 'object' || Array.isArray(doc)) return false;
    if (doc.schema !== SNAPSHOT_QUERY_SCHEMA) return false;
    if (typeof doc.state !== 'string') return false;
    if (doc.state === 'ok' && !Array.isArray(doc.rows)) return false;
    return true;
  }

  function eventSearchText(event) {
    return normalizeText(
      [
        event.playerName,
        event.position,
        root.JFFLAtlasCenterList?.searchExtras?.(event.playerName, event.teamAbbrev),
        event.teamName,
        event.teamAbbrev,
        event.eligiblePositions ? event.eligiblePositions.join(' ') : '',
      ].join(' ')
    );
  }

  function poolSearchText(item) {
    return normalizeText(
      [
        item.name,
        item.position,
        root.JFFLAtlasCenterList?.searchExtras?.(item.name, item.teamAtRead),
        item.teamAtRead,
        item.eligiblePositions ? item.eligiblePositions.join(' ') : '',
      ].join(' ')
    );
  }

  function eventKey(event) {
    const id = String(event.espnPlayerId ?? '').trim();
    return id ? `espn:${id}` : `event:${String(event.sourceEventId ?? '').trim()}`;
  }

  function teamLabelOf(event) {
    return event.teamName || event.teamAbbrev || '—';
  }

  function matchesTeam(value, team) {
    if (!team) return true;
    return teamLabelOf(value) === team || String(value.teamAbbrev || '') === team;
  }

  function snakeAllowedFor(header, leagueSlug) {
    const draftType = String(header?.draftType || '').toUpperCase();
    if (draftType === 'AUCTION') return false;
    if (leagueSlug === 'salarycap') return false;
    return true;
  }

  function normalizeSnakeSettings(raw, header) {
    const source = raw && typeof raw === 'object' ? raw : {};
    const toInt = (value, fallback) => {
      if (value === '' || value === null || value === undefined) return fallback;
      const num = Number(value);
      return Number.isInteger(num) ? num : NaN;
    };
    const headerTeams = Number(header?.teamCount);
    const teams = toInt(
      source.teams,
      Number.isInteger(headerTeams) && headerTeams > 0 ? headerTeams : DEFAULT_SNAKE.teams
    );
    const slot = toInt(source.slot, DEFAULT_SNAKE.slot);
    const rounds = toInt(source.rounds, DEFAULT_SNAKE.rounds);
    const jump = toInt(source.jump, DEFAULT_SNAKE.jump);
    const errors = [];
    if (!Number.isInteger(teams) || teams < 2 || teams > 32) errors.push('teams');
    if (!Number.isInteger(slot) || slot < 1 || (Number.isInteger(teams) && slot > teams))
      errors.push('slot');
    if (!Number.isInteger(rounds) || rounds < 1 || rounds > 60) errors.push('rounds');
    if (!Number.isInteger(jump) || jump < 1 || (Number.isInteger(rounds) && jump > rounds))
      errors.push('jump');
    return { teams, slot, rounds, jump, valid: errors.length === 0, errors };
  }

  /** 第 r 轮（1 起）第 s 顺位：奇数轮 s，偶数轮 N+1-s；非法参数返回 null。 */
  function snakePick(round, settings) {
    const n = Number(settings?.teams);
    const s = Number(settings?.slot);
    const r = Number(round);
    if (!Number.isInteger(n) || n < 1 || !Number.isInteger(s) || s < 1 || s > n) return null;
    if (!Number.isInteger(r) || r < 1) return null;
    return (r - 1) * n + (r % 2 === 1 ? s : n + 1 - s);
  }

  function snakePicks(settings) {
    const normalized = normalizeSnakeSettings(settings, null);
    if (!normalized.valid) return [];
    const out = [];
    for (let round = 1; round <= normalized.rounds; round += 1) {
      out.push({ round, pick: snakePick(round, normalized) });
    }
    return out;
  }

  function buildRecapView(doc, options = {}) {
    const leagues = (doc && doc.leagues) || {};
    const slug = LEAGUE_TABS.some((tab) => tab.slug === options.league)
      ? options.league
      : LEAGUE_TABS[0].slug;
    const league = leagues[slug];
    if (!league) {
      return {
        slug,
        missing: true,
        draftType: slug === 'salarycap' ? 'AUCTION' : 'SNAKE',
        events: [],
        totalEvents: 0,
        selectedCount: 0,
        queryActive: false,
        unselectedTotal: 0,
        unselected: [],
        poolAvailable: false,
        poolScope: '',
        priceSort: '',
        teamOptions: [],
        positionOptions: [],
        roundOptions: [],
        highlightTeam: '',
        activePositions: [],
        activeTeam: '',
        activeRound: '',
        bidMin: null,
        bidMax: null,
        filteredBidTotal: 0,
        filteredBidCount: 0,
        leagueTotalBid: 0,
        maxBid: league?.maxBid ?? null,
      };
    }
    const draftType = String(league.draftType || '').toUpperCase();
    const tokens = queryTokens(options.query);
    const queryActive = tokens.length > 0;
    const allEvents = Array.isArray(league.events) ? league.events.slice() : [];
    const roundOptions = [
      ...new Set(
        allEvents.map((event) => Number(event.roundId)).filter((r) => Number.isInteger(r) && r > 0)
      ),
    ].sort((a, b) => a - b);
    const positionOptions = [
      ...new Set(
        allEvents
          .map((event) =>
            String(event.position || '')
              .trim()
              .toUpperCase()
          )
          .filter(Boolean)
      ),
    ].sort();
    const teamOptions = [
      ...new Set(
        allEvents.map((event) => teamLabelOf(event)).filter((name) => name && name !== '—')
      ),
    ].sort((a, b) => a.localeCompare(b, 'zh-Hans-CN'));
    const activeRoundRaw = Number(options.round);
    const activeRound =
      Number.isInteger(activeRoundRaw) && activeRoundRaw > 0 ? String(activeRoundRaw) : '';
    const activePositions = [
      ...new Set(
        (Array.isArray(options.positions) ? options.positions : [options.position])
          .map((pos) =>
            String(pos ?? '')
              .trim()
              .toUpperCase()
          )
          .filter(Boolean)
      ),
    ];
    const activeTeam = String(options.team || '').trim();
    const bidMinRaw =
      options.bidMin === '' || options.bidMin == null ? null : Number(options.bidMin);
    const bidMaxRaw =
      options.bidMax === '' || options.bidMax == null ? null : Number(options.bidMax);
    const bidMin = Number.isFinite(bidMinRaw) ? bidMinRaw : null;
    const bidMax = Number.isFinite(bidMaxRaw) ? bidMaxRaw : null;
    const highlightTeam = String(options.highlightTeam || '').trim();

    let events = allEvents.filter((event) => {
      if (queryActive && !tokensMatch(eventSearchText(event), tokens)) return false;
      if (activeRound && String(event.roundId ?? '') !== activeRound) return false;
      if (
        activePositions.length &&
        !activePositions.includes(
          String(event.position || '')
            .trim()
            .toUpperCase()
        )
      )
        return false;
      if (activeTeam && !matchesTeam(event, activeTeam)) return false;
      if (draftType === 'AUCTION') {
        const bid = Number(event.bidAmount);
        if (bidMin !== null && !(Number.isFinite(bid) && bid >= bidMin)) return false;
        if (bidMax !== null && !(Number.isFinite(bid) && bid <= bidMax)) return false;
      }
      return true;
    });
    let priceSort = '';
    if (draftType === 'AUCTION') {
      priceSort =
        options.priceSort === 'asc' || options.priceSort === 'desc' ? options.priceSort : '';
      if (priceSort) {
        events.sort((a, b) => {
          const diff = (Number(a.bidAmount) || 0) - (Number(b.bidAmount) || 0);
          if (diff !== 0) return priceSort === 'asc' ? diff : -diff;
          return (Number(a.sourceOrder) || 0) - (Number(b.sourceOrder) || 0);
        });
      } else {
        events.sort((a, b) => (Number(a.sourceOrder) || 0) - (Number(b.sourceOrder) || 0));
      }
    } else {
      events.sort((a, b) => {
        const diff = (Number(a.overallPickNumber) || 0) - (Number(b.overallPickNumber) || 0);
        return diff !== 0 ? diff : (Number(a.sourceOrder) || 0) - (Number(b.sourceOrder) || 0);
      });
    }

    let unselected = [];
    let unselectedTotal = 0;
    let poolAvailable = true;
    let poolScope = '';
    if (queryActive) {
      const drafted = new Set(
        allEvents.map((event) => String(event.espnPlayerId ?? '')).filter(Boolean)
      );
      const search = doc && doc.search && typeof doc.search === 'object' ? doc.search : null;
      if (search) {
        poolScope = typeof search.scope === 'string' ? search.scope : '';
        const block = Array.isArray(search.unselected) ? search.unselected : [];
        const blockTokens = queryTokens(search.query ?? options.query);
        const selectedSearch =
          !search.query ||
          !blockTokens.length ||
          tokensMatch(normalizeText(search.query), blockTokens);
        if (selectedSearch) {
          unselectedTotal = Number.isFinite(Number(search.unselectedTotal))
            ? Number(search.unselectedTotal)
            : block.length;
          unselected = block.slice(0, UNSELECTED_PREVIEW_LIMIT);
          poolAvailable = search.poolAvailable !== false;
        } else {
          poolAvailable = search.poolAvailable !== false;
        }
      } else {
        const pool = Array.isArray(doc?.searchPool) ? doc.searchPool : [];
        if (!pool.length) {
          poolAvailable = false;
        } else {
          const hits = pool.filter(
            (item) =>
              !drafted.has(String(item.sourcePlayerId ?? '')) &&
              tokensMatch(poolSearchText(item), tokens)
          );
          unselectedTotal = hits.length;
          unselected = hits.slice(0, UNSELECTED_PREVIEW_LIMIT);
        }
      }
    }

    let filteredBidTotal = 0;
    let filteredBidCount = 0;
    let allBidTotal = 0;
    let maxBidValue = -Infinity;
    for (const event of allEvents) {
      const bid = Number(event.bidAmount);
      if (Number.isFinite(bid)) {
        allBidTotal += bid;
        if (bid > maxBidValue) maxBidValue = bid;
      }
    }
    for (const event of events) {
      const bid = Number(event.bidAmount);
      if (Number.isFinite(bid)) {
        filteredBidTotal += bid;
        filteredBidCount += 1;
      }
    }
    const leagueTotalBid = Number.isFinite(Number(league.totalBid))
      ? Number(league.totalBid)
      : allBidTotal;
    const maxBid = Number.isFinite(Number(league.maxBid))
      ? Number(league.maxBid)
      : Number.isFinite(maxBidValue)
        ? maxBidValue
        : null;

    return {
      slug,
      missing: false,
      name: league.name || slug,
      draftType,
      events,
      totalEvents: allEvents.length,
      selectedCount: events.length,
      queryActive,
      unselectedTotal,
      unselected,
      poolAvailable,
      poolScope,
      priceSort,
      teamOptions,
      positionOptions,
      roundOptions,
      activeRound,
      activePositions,
      activeTeam,
      bidMin,
      bidMax,
      highlightTeam,
      filteredBidTotal,
      filteredBidCount,
      leagueTotalBid,
      maxBid,
      startAtUTC: league.startAtUTC || null,
      completeAtUTC: league.completeAtUTC || null,
      timeNote: league.timeNote || '',
      pickCount: league.pickCount,
      teamCount: league.teamCount,
      rounds: league.rounds,
      totalBid: leagueTotalBid,
      reconciled: Boolean(league.reconciliation && league.reconciliation.reconciled),
      diffCount:
        (league.reconciliation &&
          league.reconciliation.diffs &&
          league.reconciliation.diffs.length) ||
        0,
    };
  }

  const {
    renderRecapDetail,
    renderRecapPanel,
    marketAvailability,
    renderSnapshotPanel,
    describeFollowEntries,
    renderBaseDetail,
  } = createRecapRenderers({
    eventKey,
    teamLabelOf,
    matchesTeam,
    buildRecapView,
    snakeAllowedFor,
    normalizeSnakeSettings,
    snakePick,
    snakePicks,
  });

  function makeError(code, message, status) {
    const err = new Error(message || code);
    err.code = code;
    if (status != null) err.status = status;
    return err;
  }

  function buildDraftUrl(baseUrl, params) {
    const entries = Object.entries(params || {}).filter(
      ([, value]) => value !== null && value !== undefined && String(value).trim() !== ''
    );
    if (!entries.length) return baseUrl;
    const sep = baseUrl.includes('?') ? '&' : '?';
    const query = entries
      .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`)
      .join('&');
    return `${baseUrl}${sep}${query}`;
  }

  function createDraftStore(options = {}) {
    const recapUrl = options.recapUrl || RECAP_URL;
    const snapshotUrl = options.snapshotUrl || SNAPSHOT_URL;
    const timeoutMs = Number.isFinite(options.timeoutMs) ? options.timeoutMs : 8000;
    const fetchImpl =
      typeof options.fetchImpl === 'function'
        ? options.fetchImpl
        : typeof root.fetch === 'function'
          ? root.fetch.bind(root)
          : null;
    const controllers = { recap: null, snapshot: null };

    function makeController() {
      const Ctor =
        typeof root.AbortController === 'function'
          ? root.AbortController
          : typeof AbortController === 'function'
            ? AbortController
            : null;
      return Ctor ? new Ctor() : null;
    }

    function cancel(kind) {
      const keys = kind ? [kind] : Object.keys(controllers);
      for (const key of keys) {
        const controller = controllers[key];
        if (controller && typeof controller.abort === 'function') {
          try {
            controller.abort();
          } catch (_err) {
            /* ignore */
          }
        }
        if (controllers[key] === controller) controllers[key] = null;
      }
    }

    async function fetchJson(url, kind) {
      if (!fetchImpl) throw makeError('unavailable', '当前环境不支持 fetch');
      cancel(kind);
      const controller = makeController();
      controllers[kind] = controller;
      let timer = null;
      const timeout = new Promise((_, reject) => {
        timer = setTimeout(() => {
          try {
            if (controller && typeof controller.abort === 'function') controller.abort();
          } catch (_err) {
            /* ignore */
          }
          reject(makeError('timeout', '请求超时，请重试'));
        }, timeoutMs);
      });
      try {
        const resp = await Promise.race([
          Promise.resolve().then(() =>
            fetchImpl(url, {
              cache: 'no-cache',
              signal: controller ? controller.signal : undefined,
            })
          ),
          timeout,
        ]);
        if (!resp || !resp.ok) {
          const status = resp && resp.status != null ? resp.status : 0;
          const message =
            status === 404
              ? '接口不存在（HTTP 404）'
              : status >= 500
                ? `服务暂不可用（HTTP ${status}）`
                : `请求失败（HTTP ${status || '—'}）`;
          throw makeError(
            status === 404 ? 'route_missing' : status >= 500 ? 'server' : 'http',
            message,
            status
          );
        }
        const readBody =
          typeof resp.text === 'function'
            ? () => resp.text()
            : typeof resp.json === 'function'
              ? () => resp.json().then((value) => JSON.stringify(value))
              : null;
        if (!readBody) throw makeError('format', '响应缺少正文');
        const text = await Promise.race([readBody(), timeout]);
        try {
          return typeof text === 'string' ? JSON.parse(String(text)) : text;
        } catch (_err) {
          throw makeError('format', '返回内容不是有效 JSON');
        }
      } catch (err) {
        if (err && (err.name === 'AbortError' || (err.code && err.code !== 'timeout'))) {
          if (err.name === 'AbortError') throw makeError('aborted', '请求已取消');
          throw err;
        }
        if (err && err.code) throw err;
        throw makeError('network', '网络请求失败，请检查连接后重试');
      } finally {
        if (timer) clearTimeout(timer);
        if (controllers[kind] === controller) controllers[kind] = null;
      }
    }

    async function loadRecap(params = {}) {
      const league = String(params.league || 'elite').trim() || 'elite';
      const url = buildDraftUrl(recapUrl, { league, q: params.query });
      const doc = await fetchJson(url, 'recap');
      if (!validateRecapDoc(doc)) throw makeError('schema', '选秀复盘数据结构不符合约定');
      return doc;
    }

    async function loadSnapshot(params = {}) {
      const league = String(params.league || 'elite').trim() || 'elite';
      const url = buildDraftUrl(snapshotUrl, {
        league,
        source: params.source,
        scoring: params.scoring,
      });
      const doc = await fetchJson(url, 'snapshot');
      if (!validateSnapshotQuery(doc)) throw makeError('schema', '选秀快照数据结构不符合约定');
      return doc;
    }

    return { loadRecap, loadSnapshot, cancel };
  }

  const api = {
    RECAP_URL,
    SNAPSHOT_URL,
    RECAP_SCHEMA,
    SNAPSHOT_QUERY_SCHEMA,
    LEAGUE_TABS,
    SNAPSHOT_EMPTY_TEXT,
    RECAP_EMPTY_TEXT,
    SNAPSHOT_POS_FILTERS,
    DEFAULT_SNAKE,
    normalizeText,
    queryTokens,
    tokensMatch,
    displayNumber,
    formatNumber,
    moneyText,
    formatUtcWithOffset,
    validateRecapDoc,
    validateSnapshotQuery,
    snakeAllowedFor,
    normalizeSnakeSettings,
    snakePick,
    snakePicks,
    buildRecapView,
    renderRecapPanel,
    renderRecapDetail,
    marketAvailability,
    renderSnapshotPanel,
    renderBaseDetail,
    describeFollowEntries,
    createDraftStore,
    buildDraftUrl,
    makeError,
  };
  root.JFFLAtlasCenterRecap = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
