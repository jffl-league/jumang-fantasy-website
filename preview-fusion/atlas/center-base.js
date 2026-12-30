/* JFFL Player Data Center · WB-04A base list loader, validator and row builder (center=1 trial). */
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

  const BASE_LIST_URL = '../data/center/base-list.json';
  const BASE_LIST_SCHEMA = 'wb04a-base-list-1';
  const ELIGIBLE_STATUSES = ['atlas', 'base_only', 'team_entity'];
  const BASE_POS_ORDER = ['QB', 'RB', 'WR', 'TE', 'DL', 'LB', 'DB', 'K', 'D/ST'];
  const BASE_FILTERS = [
    { value: 'all', label: '全部', status: null },
    { value: 'atlas', label: '有图鉴', status: 'atlas' },
    { value: 'base', label: '仅基础资料', status: 'base_only' },
    { value: 'dst', label: 'D/ST', status: 'team_entity' },
  ];
  const BASE_FILTER_STATUS = { all: null, atlas: 'atlas', base: 'base_only', dst: 'team_entity' };
  const STATUS_LABELS = {
    atlas: '图鉴可用',
    base_only: '仅基础资料',
    team_entity: 'D/ST 团队',
  };
  const SOURCE_TYPE_LABELS = {
    atlas_index: '图鉴索引',
    league_roster_snapshot: '联盟名册快照',
    nflverse_players_parquet: '历史球员名录（仅身份映射）',
  };
  const ERROR_MESSAGES = {
    unavailable: '基础名单暂未接入（只读数据源未提供），原图鉴仍可正常使用。',
    http: '基础名单读取失败，原图鉴仍可正常使用。',
    timeout: '基础名单请求超时，原图鉴仍可正常使用。',
    format: '基础名单数据格式异常，已忽略该响应，原图鉴仍可正常使用。',
    schema: '基础名单字段不符合约定，已忽略该响应，原图鉴仍可正常使用。',
    core_unavailable:
      '核心名单暂不可用，且当前基础名单不是已验证的精简版本；系统不会回退到全量名单，请稍后重试。',
  };
  const MARKET_ARCHIVE_NOTE =
    'W13 ESPN 市场归档未纳入基础名单：不展示 ADP、持有率、拍卖价或预计得分，也不参与当前图鉴计分，不得标注为今日更新。';

  function makeError(code, message) {
    const err = new Error(message || code);
    err.code = code;
    return err;
  }

  function errorMessage(err) {
    const code = err && err.code;
    const base = ERROR_MESSAGES[code] || '基础名单读取失败，原图鉴仍可正常使用。';
    const detail = err && typeof err.message === 'string' ? err.message.trim() : '';
    if (!detail || detail === code || base.includes(detail)) return base;
    return `${base}（${detail}）`;
  }

  function normalizeText(value) {
    return String(value ?? '')
      .normalize('NFKD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .replace(/[^\p{L}\p{N}/]+/gu, ' ')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function compactText(value) {
    return normalizeText(value).replace(/ /g, '');
  }

  function computeHaystackWords(row) {
    const words = [];
    for (const field of [
      row?.name,
      row?.team,
      row?.teamLabel,
      row?.pos,
      row?.rawPos,
      row?.playerKey,
      row?.espnId,
      row?.statusLabel,
    ]) {
      const text = String(field ?? '');
      if (!text) continue;
      for (const part of text.split(/\s+/)) {
        const norm = normalizeText(part);
        if (norm) for (const word of norm.split(' ')) if (word) words.push(word);
        const compact = compactText(part);
        if (compact && compact !== norm) words.push(compact);
      }
    }
    return words;
  }

  function queryTokens(query) {
    const norm = normalizeText(query);
    return norm ? norm.split(' ').filter(Boolean) : [];
  }

  function matchesTokens(words, tokens) {
    return tokens.every((token) =>
      words.some((word) => word.startsWith(token) || (token.length >= 3 && word.includes(token)))
    );
  }

  function normalizeBasePositions(raw) {
    const list = Array.isArray(raw) ? raw : String(raw ?? '').split(',');
    const chosen = new Set();
    for (const item of list) {
      const pos = String(item || '')
        .trim()
        .toUpperCase();
      if (BASE_POS_ORDER.includes(pos)) chosen.add(pos);
    }
    return BASE_POS_ORDER.filter((pos) => chosen.has(pos));
  }

  function normalizeBaseFilter(value) {
    const raw = String(value ?? 'all')
      .trim()
      .toLowerCase();
    return Object.prototype.hasOwnProperty.call(BASE_FILTER_STATUS, raw) ? raw : 'all';
  }

  function daysRangeLabel(weeks) {
    const list = (Array.isArray(weeks) ? weeks : []).map(Number).filter(Number.isFinite);
    if (!list.length) return '';
    const min = Math.min(...list);
    const max = Math.max(...list);
    return min === max ? `W${min}` : `W${min}–W${max}`;
  }

  function formatObservedAt(value) {
    const text = String(value ?? '').trim();
    if (!text) return '时间未提供';
    return text
      .replace('T', ' ')
      .replace(/\.\d+/, '')
      .replace(/\+00:00$/, ' UTC');
  }

  function validateBaseListDoc(doc) {
    if (!doc || typeof doc !== 'object' || Array.isArray(doc)) {
      throw makeError('schema', '基础名单不是 JSON 对象');
    }
    if (doc.schema !== BASE_LIST_SCHEMA) {
      throw makeError('schema', `基础名单 schema 应为 ${BASE_LIST_SCHEMA}`);
    }
    if (!Number.isFinite(Number(doc.season))) {
      throw makeError('schema', '基础名单缺少赛季');
    }
    if (!Array.isArray(doc.rows)) {
      throw makeError('schema', '基础名单缺少 rows 数组');
    }
    for (const row of doc.rows) {
      if (
        !row ||
        typeof row !== 'object' ||
        typeof row.playerKey !== 'string' ||
        !row.playerKey.trim() ||
        !ELIGIBLE_STATUSES.includes(row.status)
      ) {
        throw makeError('schema', '基础名单存在无效条目');
      }
    }
    return doc;
  }

  function parseBaseListText(text) {
    const trimmed = String(text ?? '').trim();
    if (!trimmed) throw makeError('format', '基础名单内容为空');
    if (trimmed[0] === '<') throw makeError('format', '基础名单返回了 HTML 而非 JSON');
    let doc;
    try {
      doc = JSON.parse(trimmed);
    } catch (_err) {
      throw makeError('format', '基础名单 JSON 解析失败');
    }
    return validateBaseListDoc(doc);
  }

  async function readBaseListResponse(resp) {
    if (!resp || typeof resp !== 'object') throw makeError('format', '基础名单响应为空');
    if (typeof resp.text === 'function') return parseBaseListText(await resp.text());
    if (typeof resp.json === 'function') {
      let doc;
      try {
        doc = await resp.json();
      } catch (_err) {
        throw makeError('format', '基础名单 JSON 解析失败');
      }
      if (typeof doc === 'string') return parseBaseListText(doc);
      return validateBaseListDoc(doc);
    }
    throw makeError('format', '基础名单响应无法读取');
  }

  function buildBaseRows(doc, _opts = {}) {
    validateBaseListDoc(doc);
    const rows = [];
    const anomalies = [];
    const seen = new Set();
    doc.rows.forEach((raw, index) => {
      const key = String(raw.playerKey || '').trim();
      if (seen.has(key)) {
        anomalies.push({ index, id: key, reason: 'duplicate-key' });
        return;
      }
      seen.add(key);
      const entityType = raw.entityType === 'team_entity' ? 'team_entity' : 'player';
      const status = ELIGIBLE_STATUSES.includes(raw.status)
        ? raw.status
        : entityType === 'team_entity'
          ? 'team_entity'
          : raw.hasAtlas === true
            ? 'atlas'
            : 'base_only';
      const hasAtlas = status === 'atlas' && raw.hasAtlas !== false;
      const atlasRankNum = Number(raw.atlasRank);
      const atlasRank =
        hasAtlas && raw.atlasRank != null && Number.isFinite(atlasRankNum) ? atlasRankNum : null;
      const position = String(raw.position || '')
        .trim()
        .toUpperCase();
      const rawPosition = String(raw.rawPosition || '')
        .trim()
        .toUpperCase();
      const team = String(raw.team || '')
        .trim()
        .toUpperCase();
      const teamState = ['active', 'free_agent', 'missing'].includes(raw.teamState)
        ? raw.teamState
        : team
          ? 'active'
          : 'missing';
      const positionMissing = raw.positionMissing === true || !position;
      const teamNote = raw.teamNote == null ? '' : String(raw.teamNote).trim();
      const positionNote = raw.positionNote == null ? '' : String(raw.positionNote).trim();
      const notes = [];
      if (teamState === 'free_agent') notes.push('自由球员');
      else if (teamState === 'missing') notes.push('球队未提供');
      if (positionMissing) {
        notes.push(positionNote ? `位置缺失（${positionNote}）` : '位置缺失');
      } else if (positionNote) {
        notes.push(positionNote);
      }
      if (teamNote) notes.push(teamNote);
      const row = {
        id: key,
        playerKey: key,
        entityType,
        status,
        hasAtlas,
        name: String(raw.name ?? '').trim() || '（未知球员）',
        pos: position,
        rawPos: rawPosition || position,
        team,
        teamLabel: team || (teamState === 'free_agent' ? 'FA' : '—'),
        teamState,
        teamNote,
        positionMissing,
        positionNote,
        atlasId: raw.atlasId == null ? null : String(raw.atlasId),
        atlasRank,
        rank: atlasRank,
        espnId: raw.espnId == null ? '' : String(raw.espnId),
        gsisId: raw.gsisId == null ? '' : String(raw.gsisId),
        statusLabel: STATUS_LABELS[status] || status,
        note: notes.join('；'),
        searchWords: [],
      };
      row.searchWords = computeHaystackWords(row);
      rows.push(row);
    });
    const counts =
      doc.counts && typeof doc.counts === 'object' && !Array.isArray(doc.counts)
        ? { ...doc.counts }
        : {};
    const computed = baseStatusCounts(rows);
    if (!Number.isFinite(Number(counts.all))) counts.all = computed.all;
    if (!Number.isFinite(Number(counts.atlas))) counts.atlas = computed.atlas;
    if (!Number.isFinite(Number(counts.baseOnly))) counts.baseOnly = computed.base;
    if (!Number.isFinite(Number(counts.dst))) counts.dst = computed.dst;
    return {
      rows,
      anomalies,
      meta: {
        schema: doc.schema,
        season: Number(doc.season),
        week: doc.week ?? null,
        weekLabel: String(doc.weekLabel || ''),
        dataVersion: String(doc.dataVersion || ''),
        generatedAt: String(doc.generatedAt || ''),
        counts,
        sources: Array.isArray(doc.sources) ? doc.sources : [],
        exclusions: doc.exclusions && typeof doc.exclusions === 'object' ? doc.exclusions : {},
      },
    };
  }

  function baseStatusCounts(rows) {
    const counts = { all: 0, atlas: 0, base: 0, dst: 0 };
    for (const row of Array.isArray(rows) ? rows : []) {
      counts.all += 1;
      if (row.status === 'atlas') counts.atlas += 1;
      else if (row.status === 'base_only') counts.base += 1;
      else if (row.status === 'team_entity') counts.dst += 1;
    }
    return counts;
  }

  function filterBaseRows(rows, filters = {}) {
    const baseFilter = normalizeBaseFilter(filters.baseFilter);
    const statusWanted = BASE_FILTER_STATUS[baseFilter];
    const positions = normalizeBasePositions(filters.positions);
    const team = String(filters.team || 'ALL')
      .trim()
      .toUpperCase();
    const tokens = queryTokens(filters.query);
    return (Array.isArray(rows) ? rows : []).filter((row) => {
      if (statusWanted && row.status !== statusWanted) return false;
      if (positions.length && !positions.includes(row.pos)) return false;
      if (team !== 'ALL' && row.team !== team) return false;
      if (tokens.length) {
        const words = Array.isArray(row.searchWords) ? row.searchWords : computeHaystackWords(row);
        if (!matchesTokens(words, tokens)) {
          const extra = root.JFFLAtlasCenterList?.searchExtras?.(row.name, row.team) || '';
          if (!extra || !matchesTokens(words.concat(extra.split(' ')), tokens)) return false;
        }
      }
      return true;
    });
  }

  function formatSource(source) {
    const raw = source && typeof source === 'object' ? source : {};
    const type = String(raw.type || '');
    const typeLabel = SOURCE_TYPE_LABELS[type] || type || '未知来源';
    const applies =
      Array.isArray(raw.appliesTo) && raw.appliesTo.length
        ? raw.appliesTo.join(' / ')
        : raw.appliesToLabel || '—';
    const season = raw.season == null ? '—' : String(raw.season);
    const rangeLabel = daysRangeLabel(raw.weeks);
    const fallbackCoverage = rangeLabel || (raw.week != null ? `W${raw.week}` : '覆盖周未提供');
    const coverage = String(raw.coverage || fallbackCoverage).trim() || fallbackCoverage;
    const observedAt = raw.observedAt
      ? formatObservedAt(raw.observedAt)
      : String(raw.timeNote || '').trim() || '时间未提供';
    return {
      id: String(raw.id || type || ''),
      label: String(raw.label || typeLabel),
      typeLabel,
      appliesTo: String(raw.appliesToLabel || applies),
      season,
      coverage,
      observedAt,
      note: String(raw.note || ''),
    };
  }

  function createBaseListStore(options = {}) {
    const url = options.url || BASE_LIST_URL;
    const timeoutMs = Number.isFinite(options.timeoutMs) ? Number(options.timeoutMs) : 8000;
    const fetchImpl =
      typeof options.fetchImpl === 'function'
        ? options.fetchImpl
        : typeof root.fetch === 'function'
          ? root.fetch.bind(root)
          : null;
    const entries = new Map();
    const stats = { fetches: 0, cacheHits: 0, versionChanges: 0, staleDropped: 0 };
    let version = null;
    let latestKey = null;

    function keyFor(league, season) {
      return `base|${String(league || '')}|${season == null ? '' : String(season)}`;
    }

    async function request() {
      if (!fetchImpl) throw makeError('unavailable', '当前环境不支持 fetch');
      const controller =
        typeof root.AbortController === 'function' ? new root.AbortController() : null;
      let timer = null;
      const timeout = new Promise((_, reject) => {
        timer = setTimeout(() => {
          try {
            if (controller && typeof controller.abort === 'function') controller.abort();
          } catch (_err) {
            /* ignore abort failures */
          }
          reject(makeError('timeout', '基础名单请求超时'));
        }, timeoutMs);
      });
      try {
        const responsePromise = Promise.resolve().then(() =>
          fetchImpl(url, { cache: 'no-cache', signal: controller ? controller.signal : undefined })
        );
        const resp = await Promise.race([responsePromise, timeout]);
        if (!resp || !resp.ok) {
          const status = resp && resp.status != null ? resp.status : '—';
          const coreHeader =
            resp && resp.headers && typeof resp.headers.get === 'function'
              ? String(resp.headers.get('x-jffl-core-status') || '').toLowerCase()
              : '';
          if (status === 503 && coreHeader === 'unavailable') {
            throw makeError('core_unavailable', '核心名单暂不可用');
          }
          throw makeError(
            resp && resp.status === 404 ? 'unavailable' : 'http',
            resp && resp.status === 404 ? 'HTTP 404' : `HTTP ${status}`
          );
        }
        const doc = await Promise.race([readBaseListResponse(resp), timeout]);
        return validateBaseListDoc(doc);
      } finally {
        if (timer) clearTimeout(timer);
      }
    }

    function load(input = {}) {
      const key = keyFor(input.league, input.season);
      latestKey = key;
      const existing = entries.get(key);
      if (existing && !input.force) {
        if (existing.status === 'ready') {
          stats.cacheHits += 1;
          return Promise.resolve(existing.doc);
        }
        if (existing.status === 'loading') {
          stats.cacheHits += 1;
          return existing.promise;
        }
        if (existing.status === 'error') return Promise.reject(existing.error);
      }
      stats.fetches += 1;
      const entry = { status: 'loading', doc: null, error: null, promise: null };
      entry.promise = request().then(
        (doc) => {
          const isLatest = key === latestKey;
          if (!isLatest && version && doc.dataVersion && doc.dataVersion !== version) {
            stats.staleDropped += 1;
            if (entries.get(key) === entry) entries.delete(key);
            return doc;
          }
          if (isLatest) {
            if (version && doc.dataVersion && doc.dataVersion !== version) {
              stats.versionChanges += 1;
              for (const [entryKey, cached] of [...entries.entries()]) {
                if (entryKey !== key && cached.status === 'ready') entries.delete(entryKey);
              }
            }
            if (doc.dataVersion) version = doc.dataVersion;
          }
          entry.status = 'ready';
          entry.doc = doc;
          entries.set(key, entry);
          return doc;
        },
        (err) => {
          entry.status = 'error';
          entry.error = err;
          if (entries.get(key) === entry) entries.delete(key);
          throw err;
        }
      );
      entries.set(key, entry);
      return entry.promise;
    }

    function peek(input = {}) {
      const cached = entries.get(keyFor(input.league, input.season));
      return cached && cached.status === 'ready' ? cached.doc : null;
    }

    function reset() {
      entries.clear();
      version = null;
      latestKey = null;
    }

    return { load, peek, reset, stats, keyFor };
  }

  const api = {
    BASE_LIST_URL,
    BASE_LIST_SCHEMA,
    BASE_POS_ORDER,
    BASE_FILTERS,
    STATUS_LABELS,
    SOURCE_TYPE_LABELS,
    MARKET_ARCHIVE_NOTE,
    esc,
    makeError,
    errorMessage,
    normalizeText,
    computeHaystackWords,
    queryTokens,
    matchesTokens,
    normalizeBasePositions,
    normalizeBaseFilter,
    daysRangeLabel,
    formatObservedAt,
    validateBaseListDoc,
    parseBaseListText,
    readBaseListResponse,
    buildBaseRows,
    baseStatusCounts,
    filterBaseRows,
    formatSource,
    createBaseListStore,
  };
  root.JFFLAtlasCenterBase = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
