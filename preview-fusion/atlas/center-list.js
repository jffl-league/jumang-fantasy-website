/* JFFL Player Data Center · WB-01 basic read-only player list (trial view enabled by center=1). */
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
  const scoring =
    root.JFFLAtlasScoring || (typeof require === 'function' ? require('./scoring.js') : null);
  const identity =
    root.JFFLAtlasCenterIdentity ||
    (typeof require === 'function' ? require('./center-identity.js') : null);
  const idp =
    root.JFFLAtlasCenterIdp || (typeof require === 'function' ? require('./center-idp.js') : null);
  const baseMod =
    root.JFFLAtlasCenterBase ||
    (typeof require === 'function' ? require('./center-base.js') : null);

  const POS_ORDER = ['QB', 'RB', 'WR', 'TE', 'DL', 'LB', 'DB', 'K'];
  const SALARYCAP_LEAGUE = 'salarycap';
  const SUBPOS_ORDER = ['DT', 'DE', 'LB', 'CB', 'S'];
  const SUBPOS_PARENT = { DT: 'DL', DE: 'DL', LB: 'LB', CB: 'DB', S: 'DB' };
  const SUBPOS_POSITIONS = ['DL', 'LB', 'DB'];
  const TEAM_ALIASES = {
    LAR: ['LA'],
    WSH: ['WAS'],
    JAC: ['JAX'],
    LVR: ['LV'],
    ARZ: ['ARI'],
    HST: ['HOU'],
    CLV: ['CLE'],
  };

  const COLUMNS = [
    {
      key: 'rank',
      label: '赛季得分排名',
      short: '排名',
      className: 'c-rank',
      defaultDir: 'asc',
    },
    { key: 'name', label: '球员', short: '球员', className: 'c-name', defaultDir: 'asc' },
    { key: 'pos', label: '位置', short: '位置', className: 'c-pos', defaultDir: 'asc' },
    { key: 'team', label: '球队', short: '球队', className: 'c-team', defaultDir: 'asc' },
    { key: 'total', label: '赛季总分', short: '总分', className: 'c-total', defaultDir: 'desc' },
    { key: 'ppg', label: '场均', short: '场均', className: 'c-ppg', defaultDir: 'desc' },
    {
      key: 'posRank',
      label: '位置排名',
      short: '位置排名',
      className: 'c-posrank',
      defaultDir: 'asc',
    },
    { key: 'bye', label: '轮空周', short: '轮空', className: 'c-bye', defaultDir: 'asc' },
  ];
  const COLUMN_KEYS = COLUMNS.map((col) => col.key);
  const COLUMN_DEFAULT_DIR = Object.fromEntries(COLUMNS.map((col) => [col.key, col.defaultDir]));
  const DEFAULT_SORT = { key: 'rank', dir: 'asc' };

  const SCOPE_ATLAS = 'atlas';
  const SCOPE_BASE = 'base';
  const BASE_POS_ORDER = [...POS_ORDER, 'D/ST'];
  const BASE_COLUMNS = [
    {
      key: 'rank',
      label: '图鉴排名',
      short: '图鉴排名',
      className: 'c-rank',
      defaultDir: 'asc',
      hint: '仅在图鉴内有效，无图鉴显示 —',
    },
    { key: 'name', label: '球员', short: '球员', className: 'c-name', defaultDir: 'asc' },
    { key: 'pos', label: '位置', short: '位置', className: 'c-pos', defaultDir: 'asc' },
    { key: 'team', label: 'NFL 球队', short: '球队', className: 'c-team', defaultDir: 'asc' },
    { key: 'status', label: '资料状态', short: '状态', className: 'c-status', defaultDir: 'asc' },
    {
      key: 'note',
      label: '备注',
      short: '备注',
      className: 'c-note',
      defaultDir: 'asc',
      sortable: false,
    },
  ];
  const BASE_SORT_KEYS = BASE_COLUMNS.filter((col) => col.sortable !== false).map((col) => col.key);
  const BASE_COLUMN_DEFAULT_DIR = Object.fromEntries(
    BASE_COLUMNS.map((col) => [col.key, col.defaultDir])
  );
  const BASE_DEFAULT_SORT = { key: 'name', dir: 'asc' };
  const SORT_KEYS = [...new Set([...COLUMN_KEYS, ...BASE_SORT_KEYS])];

  function normalizeScope(scope) {
    return scope === SCOPE_BASE ? SCOPE_BASE : SCOPE_ATLAS;
  }

  function normalizeBaseFilter(value) {
    return baseMod ? baseMod.normalizeBaseFilter(value) : 'all';
  }

  function columnsForScope(scope) {
    return scope === SCOPE_BASE ? BASE_COLUMNS : COLUMNS;
  }

  function sortableKeysForScope(scope) {
    return scope === SCOPE_BASE ? BASE_SORT_KEYS : COLUMN_KEYS;
  }

  function defaultSortForScope(scope) {
    return scope === SCOPE_BASE ? BASE_DEFAULT_SORT : DEFAULT_SORT;
  }

  function defaultDirForScope(scope, key) {
    return scope === SCOPE_BASE ? BASE_COLUMN_DEFAULT_DIR[key] : COLUMN_DEFAULT_DIR[key];
  }

  function normalizePositionsForScope(raw, scope) {
    if (scope === SCOPE_BASE && baseMod) return baseMod.normalizeBasePositions(raw);
    return normalizePositions(raw);
  }

  function baseHeadMarkup() {
    return BASE_COLUMNS.map((col) => {
      const hintAttr = col.hint ? ` title="${esc(col.hint)}"` : '';
      if (col.sortable === false) {
        return `<th scope="col" class="${col.className}" id="center-th-${col.key}"${hintAttr}>${esc(col.label)}</th>`;
      }
      return (
        `<th scope="col" class="${col.className}" id="center-th-${col.key}" aria-sort="none"${hintAttr}>` +
        `<button type="button" class="center-sort" data-center-action="sort" data-center-sort-btn="${col.key}" aria-label="按${esc(col.label)}排序">` +
        `<span class="sort-full">${esc(col.label)}</span><span class="sort-short" aria-hidden="true">${esc(col.short)}</span>` +
        `<span class="center-arrow" id="center-arrow-${col.key}" aria-hidden="true">↕</span>` +
        '</button></th>'
      );
    }).join('');
  }

  function normalizeText(value) {
    return String(value ?? '')
      .normalize('NFKD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .replace(/[^\p{L}\p{N}]+/gu, ' ')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function compactText(value) {
    return normalizeText(value).replace(/ /g, '');
  }

  function computeHaystackWords(row) {
    const words = [];
    for (const field of [row?.name, row?.team, row?.pos, row?.rawPos]) {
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

  function normalizePositions(raw) {
    const list = Array.isArray(raw) ? raw : String(raw ?? '').split(',');
    const chosen = new Set();
    for (const item of list) {
      const pos = String(item || '')
        .trim()
        .toUpperCase();
      if (POS_ORDER.includes(pos)) chosen.add(pos);
    }
    return POS_ORDER.filter((pos) => chosen.has(pos));
  }

  function normalizeEligibilityCodes(raw) {
    if (idp && typeof idp.normalizeEligibilityCodes === 'function') {
      return idp.normalizeEligibilityCodes(raw);
    }
    const list = Array.isArray(raw) ? raw : String(raw ?? '').split(',');
    const codes = ['QB', 'RB', 'WR', 'TE', 'DT', 'DE', 'DL', 'LB', 'CB', 'S', 'DB', 'K', 'D/ST'];
    const chosen = new Set();
    for (const item of list) {
      const code = String(item || '')
        .trim()
        .toUpperCase();
      if (codes.includes(code)) chosen.add(code);
    }
    return codes.filter((code) => chosen.has(code)).sort();
  }

  function entityStatus(row) {
    if (idp && typeof idp.entityStatus === 'function') return idp.entityStatus(row);
    if (row?.status) return row.status;
    if (row?.entityType === 'team_entity' || row?.isTeamEntity === true) return 'team_entity';
    if (row?.hasAtlas === false) return 'base_only';
    return 'atlas';
  }

  function entityStateLabel(row) {
    const status = entityStatus(row);
    if (status === 'team_entity') return '球队防守组';
    if (status === 'base_only') return '仅基础资料';
    return '图鉴可用';
  }

  function finiteNumber(value) {
    return typeof value === 'number' && Number.isFinite(value) ? value : null;
  }

  function normalizeScore(score) {
    if (!score || typeof score !== 'object') return null;
    if (score.games === 0) return null;
    const total = finiteNumber(score.total);
    if (total === null) return null;
    return {
      total,
      ppg: finiteNumber(score.ppg),
      p25: finiteNumber(score.p25),
      p90: finiteNumber(score.p90),
      games: finiteNumber(score.games),
    };
  }

  function buildByeMap(byeDoc) {
    const map = {};
    const weeks = byeDoc?.weeks && typeof byeDoc.weeks === 'object' ? byeDoc.weeks : {};
    for (const [weekKey, teams] of Object.entries(weeks)) {
      const week = Number(weekKey);
      if (!Number.isFinite(week) || !Array.isArray(teams)) continue;
      for (const rawTeam of teams) {
        const code = String(rawTeam || '')
          .trim()
          .toUpperCase();
        if (!code) continue;
        if (map[code] === undefined) map[code] = week;
        for (const alias of TEAM_ALIASES[code] || []) {
          if (map[alias] === undefined) map[alias] = week;
        }
      }
    }
    return map;
  }

  function byeForTeam(map, team) {
    const code = String(team || '')
      .trim()
      .toUpperCase();
    if (!code) return null;
    const week = map?.[code];
    return Number.isFinite(week) ? week : null;
  }

  function buildCenterRows(roster, opts = {}) {
    const list = Array.isArray(roster) ? roster : [];
    const league = String(opts.league || '');
    const getScore =
      typeof opts.getScore === 'function'
        ? opts.getScore
        : (item) => item?.scoresByLeague?.[league] ?? null;
    const byeMap = opts.byeByTeam && typeof opts.byeByTeam === 'object' ? opts.byeByTeam : {};
    const rows = [];
    const anomalies = [];
    const seen = new Set();
    list.forEach((item, index) => {
      const raw = item && typeof item === 'object' ? item : {};
      const id = String(raw.id ?? '').trim();
      if (!id) {
        anomalies.push({ index, id: '', reason: 'missing-id' });
        return;
      }
      if (seen.has(id)) {
        anomalies.push({ index, id, reason: 'duplicate-id' });
        return;
      }
      seen.add(id);
      const entityType =
        raw.entityType === 'team_entity' || raw.isTeamEntity === true ? 'team_entity' : 'player';
      const explicitHasAtlas = typeof raw.hasAtlas === 'boolean' ? raw.hasAtlas : null;
      const derivedStatus =
        entityType === 'team_entity'
          ? 'team_entity'
          : (explicitHasAtlas ?? true)
            ? 'atlas'
            : 'base_only';
      const status = ['atlas', 'base_only', 'team_entity'].includes(raw.status)
        ? raw.status
        : derivedStatus;
      const hasAtlas = status === 'atlas';
      const score = hasAtlas ? normalizeScore(getScore(raw)) : null;
      let pos = String(raw.pos || '')
        .trim()
        .toUpperCase();
      if (status === 'team_entity' && !pos) pos = 'D/ST';
      const row = {
        id,
        name: String(raw.name ?? '').trim(),
        team: String(raw.team ?? '')
          .trim()
          .toUpperCase(),
        pos,
        rawPos: String(raw.rawPos ?? '')
          .trim()
          .toUpperCase(),
        espnId: raw.espnId == null ? '' : String(raw.espnId),
        playerKey: typeof raw.playerKey === 'string' ? raw.playerKey : '',
        entityType,
        hasAtlas,
        status,
        eligibility:
          raw.eligibility && typeof raw.eligibility === 'object' ? raw.eligibility : null,
        headshot: typeof raw.headshot === 'string' ? raw.headshot : '',
        games: finiteNumber(raw.games) ?? score?.games ?? null,
        total: score ? score.total : null,
        ppg: score ? score.ppg : null,
        p25: score ? score.p25 : null,
        p90: score ? score.p90 : null,
        valid: Boolean(score),
        rank: null,
        posRank: null,
        bye: byeForTeam(byeMap, raw.team),
        searchWords: [],
      };
      row.searchWords = computeHaystackWords(row);
      rows.push(row);
    });
    return { rows, anomalies };
  }

  function rankComparator(a, b) {
    if (a.total !== b.total) return b.total - a.total;
    return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
  }

  function applyCompetitionRanks(sortedRows, setRank) {
    let prevTotal = null;
    let prevRank = 0;
    sortedRows.forEach((row, index) => {
      if (prevTotal === null || Math.abs(row.total - prevTotal) > 1e-9) {
        prevRank = index + 1;
        prevTotal = row.total;
      }
      setRank(row, prevRank);
    });
  }

  function isRankableRow(row) {
    if (!row || !row.valid) return false;
    if (row.hasAtlas === false) return false;
    const status = row.status;
    return status !== 'base_only' && status !== 'team_entity';
  }

  function assignRanks(rows) {
    const out = (Array.isArray(rows) ? rows : []).map((row) => ({
      ...row,
      rank: null,
      posRank: null,
    }));
    const ranked = out.filter((row) => isRankableRow(row)).sort(rankComparator);
    applyCompetitionRanks(ranked, (row, rank) => {
      row.rank = rank;
    });
    const groups = new Map();
    for (const row of ranked) {
      if (!groups.has(row.pos)) groups.set(row.pos, []);
      groups.get(row.pos).push(row);
    }
    for (const group of groups.values()) {
      applyCompetitionRanks(group, (row, rank) => {
        row.posRank = rank;
      });
    }
    return out;
  }

  function subPosApplicable(league, positions) {
    if (String(league || '') !== SALARYCAP_LEAGUE) return false;
    const chosen = normalizePositions(positions);
    if (!chosen.length) return true;
    return chosen.some((pos) => SUBPOS_POSITIONS.includes(pos));
  }

  function matchesSubPos(row, subPos) {
    if (scoring && typeof scoring.matchesSubPositionFilter === 'function') {
      return scoring.matchesSubPositionFilter(
        { pos: row.pos, rawPos: row.rawPos || row.pos },
        'ALL',
        subPos
      );
    }
    const parent = SUBPOS_PARENT[subPos];
    if (parent && row.pos !== parent) return false;
    return String(row.rawPos || row.pos || '').toUpperCase() === subPos;
  }

  function filterCenterRows(rows, filters = {}, ctx = {}) {
    const positions = normalizePositions(filters.positions);
    const team = String(filters.team || 'ALL')
      .trim()
      .toUpperCase();
    const subPos = String(filters.subPos || 'ALL')
      .trim()
      .toUpperCase();
    const tokens = queryTokens(filters.query);
    const useSubPos =
      String(ctx.league || '') === SALARYCAP_LEAGUE &&
      subPos !== 'ALL' &&
      SUBPOS_ORDER.includes(subPos);
    const matched = (Array.isArray(rows) ? rows : []).filter((row) => {
      if (positions.length && !positions.includes(row.pos)) return false;
      if (team !== 'ALL' && row.team !== team) return false;
      if (useSubPos && !matchesSubPos(row, subPos)) return false;
      if (tokens.length) {
        const words = Array.isArray(row.searchWords) ? row.searchWords : computeHaystackWords(row);
        if (!matchesTokens(words, tokens)) return false;
      }
      return true;
    });
    const eligibility = normalizeEligibilityCodes(filters.eligibility || filters.centerElig);
    if (!eligibility.length || !ctx.eligibilityScope || !idp) return matched;
    return idp.filterByEligibility(matched, eligibility, ctx.eligibilityScope);
  }

  function sortValue(row, key) {
    switch (key) {
      case 'rank':
        return row.rank;
      case 'posRank':
        return row.posRank;
      case 'total':
        return row.total;
      case 'ppg':
        return row.ppg;
      case 'bye':
        return row.bye;
      case 'name':
        return normalizeText(row.name) || null;
      case 'pos':
        return row.pos || null;
      case 'team':
        return row.team || null;
      case 'status':
        return row.statusLabel || row.status || null;
      default:
        return null;
    }
  }

  function idCompare(a, b) {
    const ida = String(a.id ?? '');
    const idb = String(b.id ?? '');
    return ida < idb ? -1 : ida > idb ? 1 : 0;
  }

  function sortCenterRows(rows, sort = {}) {
    const key = SORT_KEYS.includes(sort.key) ? sort.key : DEFAULT_SORT.key;
    const direction = sort.dir === 'desc' ? 'desc' : 'asc';
    const factor = direction === 'desc' ? -1 : 1;
    return (Array.isArray(rows) ? rows : []).slice().sort((a, b) => {
      const va = sortValue(a, key);
      const vb = sortValue(b, key);
      const missingA = va === null || va === undefined || va === '';
      const missingB = vb === null || vb === undefined || vb === '';
      if (missingA && missingB) return idCompare(a, b);
      if (missingA) return 1;
      if (missingB) return -1;
      let cmp;
      if (typeof va === 'number' && typeof vb === 'number') {
        cmp = va === vb ? 0 : va < vb ? -1 : 1;
      } else {
        const sa = String(va);
        const sb = String(vb);
        cmp = sa < sb ? -1 : sa > sb ? 1 : 0;
      }
      if (cmp !== 0) return cmp * factor;
      return idCompare(a, b);
    });
  }

  function weeksLabel(weeksReg) {
    const weeks = (Array.isArray(weeksReg) ? weeksReg : []).map(Number).filter(Number.isFinite);
    if (!weeks.length) return '常规赛';
    const min = Math.min(...weeks);
    const max = Math.max(...weeks);
    return min === max ? `W${min}` : `W${min}–W${max}`;
  }

  function leagueDisplayName(model) {
    return (
      model?.leagueName ||
      model?.index?.scoringByLeague?.[model?.league]?.shortName ||
      model?.league ||
      ''
    );
  }

  function rulesStatusText(model) {
    const name = leagueDisplayName(model);
    switch (model?.rulesState) {
      case 'ready':
        return model.rulesMode === 'dynamic'
          ? `计分规则已就绪：${name} · 按当前规则实时重算得分`
          : `计分规则已就绪：${name} · 使用构建快照得分`;
      case 'computing':
        return '计算中：正在按当前联盟规则重算得分…';
      case 'unavailable':
        return '当前联盟计分规则暂不可用，仅展示球员基本资料。';
      case 'error':
        return '当前联盟得分暂不可用，仍可浏览球员身份信息。';
      case 'loading':
      default:
        return '正在读取计分规则…（仅展示球员身份信息，得分与排名待规则就绪）';
    }
  }

  function summaryText(model, matchedRows) {
    const season = model?.season ?? '—';
    const weeks = weeksLabel(model?.weeksReg);
    const rankable = (Array.isArray(matchedRows) ? matchedRows : []).filter(
      (row) => row.valid
    ).length;
    let text = `${leagueDisplayName(model)} · ${season} 常规赛 · 覆盖 ${weeks} · 命中 ${matchedRows.length} 人 · 可排名 ${rankable} 人`;
    if (model?.anomalies > 0) text += ` · 异常 ${model.anomalies} 条（缺 ID 或重复 ID，未列入）`;
    return text;
  }

  function parseCenterState(search) {
    const params = typeof search === 'string' ? new URLSearchParams(search) : search;
    const scope = normalizeScope(params?.get?.('centerScope'));
    const allowedPositions = scope === SCOPE_BASE ? BASE_POS_ORDER : POS_ORDER;
    const positions = normalizePositionsForScope(params?.get?.('centerPos'), scope);
    let chosen = positions;
    if (!chosen.length) {
      const single = String(params?.get?.('pos') || '')
        .trim()
        .toUpperCase();
      if (allowedPositions.includes(single)) chosen = [single];
    }
    const teamRaw = String(params?.get?.('centerTeam') || '')
      .trim()
      .toUpperCase();
    const sortKeys = sortableKeysForScope(scope);
    const fallbackSort = defaultSortForScope(scope);
    const sortKeyRaw = String(params?.get?.('centerSort') || '').trim();
    const sortKey = sortKeys.includes(sortKeyRaw) ? sortKeyRaw : fallbackSort.key;
    const dirRaw = String(params?.get?.('centerDir') || '').trim();
    const sortDir =
      dirRaw === 'asc' || dirRaw === 'desc' ? dirRaw : defaultDirForScope(scope, sortKey);
    return {
      scope,
      positions: chosen,
      team: /^[A-Z0-9]{2,4}$/.test(teamRaw) ? teamRaw : 'ALL',
      query: String(params?.get?.('q') || '').trim(),
      sortKey,
      sortDir,
      subPos: 'ALL',
      eligibility:
        scope === SCOPE_BASE ? [] : normalizeEligibilityCodes(params?.get?.('centerElig') || ''),
      baseFilter: normalizeBaseFilter(params?.get?.('centerBase')),
    };
  }

  function centerParamsFor(state) {
    const scope = normalizeScope(state?.scope);
    const positions = normalizePositionsForScope(state?.positions, scope);
    const query = String(state?.query ?? '').trim();
    const baseFilter = scope === SCOPE_BASE ? normalizeBaseFilter(state?.baseFilter) : 'all';
    const params = {
      pos: positions.length === 1 ? positions[0] : '',
      centerPos: positions.length > 1 ? positions.join(',') : '',
      centerTeam: state?.team && state.team !== 'ALL' ? String(state.team).toUpperCase() : '',
      q: query,
      centerSort: '',
      centerDir: '',
      centerScope: scope === SCOPE_BASE ? SCOPE_BASE : '',
      centerBase: baseFilter !== 'all' ? baseFilter : '',
    };
    const sortKeys = sortableKeysForScope(scope);
    const fallbackSort = defaultSortForScope(scope);
    const sortKey = sortKeys.includes(state?.sortKey) ? state.sortKey : fallbackSort.key;
    const sortDir = state?.sortDir === 'desc' ? 'desc' : 'asc';
    if (sortKey !== fallbackSort.key || sortDir !== fallbackSort.dir) {
      params.centerSort = sortKey;
      params.centerDir = sortDir;
    }
    const eligibility = scope === SCOPE_BASE ? [] : normalizeEligibilityCodes(state?.eligibility);
    if (eligibility.length) params.centerElig = eligibility.join(',');
    return params;
  }

  function resolveOfficialAtlasId(rowId, identityIndex) {
    if (identityIndex && typeof identityIndex.resolveAtlasId === 'function') {
      const resolved = identityIndex.resolveAtlasId(rowId);
      if (resolved?.identity?.atlasId) return resolved.identity.atlasId;
    } else if (identity && typeof identity.resolveAtlasId === 'function') {
      const built = identity.getIdentityIndex([{ id: rowId }]);
      const resolved = built.resolveAtlasId(rowId);
      if (resolved?.identity?.atlasId) return resolved.identity.atlasId;
    }
    return String(rowId ?? '').trim();
  }

  function renderBaseRowMarkup(row, opts = {}) {
    const highlighted = opts.highlighted ? ' is-highlighted' : '';
    const isAtlas = row.status === 'atlas' && row.hasAtlas;
    const rank = isAtlas && row.atlasRank != null ? String(row.atlasRank) : '—';
    const initial = String(row.name || '?')
      .slice(0, 1)
      .toUpperCase();
    let nameCell = `<span class="center-player-static" aria-disabled="true" title="${esc(row.statusLabel)}">${esc(row.name || '（未知球员）')}</span>`;
    if (isAtlas) {
      const atlasId = row.atlasId || resolveOfficialAtlasId(row.playerKey, opts.identityIndex);
      const league = encodeURIComponent(String(opts.league || ''));
      const href = `./?league=${league}&player=${encodeURIComponent(atlasId)}`;
      nameCell = `<a class="center-player-link" href="${esc(href)}" data-center-action="player" data-center-player-id="${esc(row.playerKey)}">${esc(row.name || '（未知球员）')}</a>`;
    }
    const teamTag =
      row.status === 'team_entity'
        ? '<span class="center-status-tag center-team-tag" data-center-row-state="球队防守组">D/ST 团队</span>'
        : '';
    const entityFlag = row.status === 'team_entity' ? ' data-center-entity="team_entity"' : '';
    const posTitle = row.positionMissing ? ` title="${esc(row.positionNote || '位置缺失')}"` : '';
    return (
      `<tr class="center-row center-row-base center-row-${esc(row.status)}${highlighted}" data-center-row-id="${esc(row.playerKey)}" data-center-row-status="${esc(row.status)}"${entityFlag}>` +
      `<td class="c-rank">${esc(rank)}</td>` +
      `<td class="c-name"><div class="center-player-cell"><span class="avatar" aria-hidden="true"><span>${esc(initial)}</span></span>${nameCell}${teamTag}</div></td>` +
      `<td class="c-pos"><span class="atlas-pos-badge${row.positionMissing ? ' is-missing' : ''}"${posTitle}>${esc(row.pos || '—')}</span></td>` +
      `<td class="c-team">${esc(row.teamLabel || row.team || '—')}</td>` +
      `<td class="c-status"><span class="center-status-tag" data-center-row-state="${esc(row.statusLabel)}">${esc(row.statusLabel)}</span></td>` +
      `<td class="c-note">${esc(row.note || '—')}</td>` +
      '</tr>'
    );
  }

  function sourceLineMarkup(info) {
    return (
      `<li data-source-id="${esc(info.id)}">` +
      `<b>${esc(info.label)}</b>` +
      `<span>来源类型：${esc(info.typeLabel)}</span>` +
      `<span>适用联盟：${esc(info.appliesTo)}</span>` +
      `<span>赛季：${esc(info.season)}</span>` +
      `<span>覆盖：${esc(info.coverage)}</span>` +
      `<span>观测时间：${esc(info.observedAt)}</span>` +
      (info.note ? `<em>${esc(info.note)}</em>` : '') +
      '</li>'
    );
  }

  function renderAtlasSourcesMarkup(model) {
    const entries = Object.values(model?.index?.scoringByLeague || {});
    const leagueNames = entries
      .map((entry) => entry?.shortName || entry?.name || entry?.slug)
      .filter(Boolean);
    const coverage = `覆盖 ${weeksLabel(model?.weeksReg)}`;
    const info = {
      id: 'atlas_index',
      label: '球员图鉴索引（atlas-index.json）',
      typeLabel: '图鉴索引',
      appliesTo: leagueNames.join(' / ') || '—',
      season: String(model?.season ?? '—'),
      coverage,
      observedAt: '时间未提供',
      note: '图鉴球员沿用原索引的入选门槛、位置与赛季得分排名；基础名单仅在主动切换后按需加载。',
    };
    const marketNote = baseMod
      ? baseMod.MARKET_ARCHIVE_NOTE
      : 'W13 市场归档不进入当前图鉴计分，也不得标注为今日更新。';
    return (
      `<ul class="center-source-list">${sourceLineMarkup(info)}</ul>` +
      `<p class="center-source-note" data-source="market">${esc(marketNote)}</p>`
    );
  }

  function renderBaseSourcesMarkup(baseModel) {
    if (!baseModel) {
      return `<p class="center-source-note" data-source="status">${esc('基础名单数据尚未就绪，获取成功后在此显示来源、覆盖时间与资料状态。')}</p>`;
    }
    const meta = baseModel.meta || {};
    const sources = Array.isArray(meta.sources) ? meta.sources : [];
    const items = sources
      .map((source) => (baseMod && baseMod.formatSource ? baseMod.formatSource(source) : null))
      .filter(Boolean)
      .map(sourceLineMarkup)
      .join('');
    const counts = meta.counts || {};
    const exclusions = meta.exclusions || {};
    const parts = [
      `<ul class="center-source-list">${items || '<li><b>来源未提供</b><span>观测时间：时间未提供</span></li>'}</ul>`,
    ];
    const statusLine =
      `资料状态：图鉴可用 ${counts.atlas ?? '—'} · 仅基础资料 ${counts.baseOnly ?? '—'} · D/ST 团队 ${counts.dst ?? '—'} · 总计 ${counts.all ?? baseModel.rows.length}` +
      (meta.dataVersion ? ` · 数据版本 ${meta.dataVersion}` : '');
    parts.push(`<p class="center-source-note" data-source="status">${esc(statusLine)}</p>`);
    if (counts.missingPosition != null) {
      const extras = [
        `缺位置 ${counts.missingPosition}`,
        counts.freeAgentTeam != null ? `自由球员（FA） ${counts.freeAgentTeam}` : null,
        counts.missingTeam != null ? `球队未提供 ${counts.missingTeam}` : null,
      ]
        .filter(Boolean)
        .join(' · ');
      if (extras) {
        parts.push(
          `<p class="center-source-note" data-source="quality">${esc(`缺项：${extras}`)}</p>`
        );
      }
    }
    if (exclusions.marketArchive) {
      parts.push(
        `<p class="center-source-note" data-source="market">${esc(exclusions.marketArchive)}</p>`
      );
    }
    if (exclusions.parquetOnlyNotListed != null) {
      parts.push(
        `<p class="center-source-note" data-source="excluded">${esc(`未并入：${exclusions.parquetOnlyNotListed} 条历史名录未被图鉴或当前名册快照观测，不把历史数据当作实时榜。`)}</p>`
      );
    }
    parts.push(
      `<p class="center-source-note" data-source="privacy">${esc('已脱敏：不展示经理、范特西所属队、阵容槽位、IR 归属、预计得分与原始归档。')}</p>`
    );
    return parts.join('');
  }

  function renderNonAtlasRowMarkup(row, opts = {}, status) {
    const highlighted = opts.highlighted ? ' is-highlighted' : '';
    const tag = status === 'team_entity' ? '球队防守组' : '暂无完整图鉴';
    const stateLabel = entityStateLabel(row);
    const avatar = row.headshot
      ? `<img src="${esc(row.headshot)}" alt="" loading="lazy">`
      : `<span>${esc(
          String(row.name || '?')
            .slice(0, 1)
            .toUpperCase()
        )}</span>`;
    return (
      `<tr class="center-row center-row-${esc(status)}${highlighted}" data-center-row-id="${esc(row.id)}" data-center-row-status="${esc(status)}">` +
      `<td class="c-rank">—</td>` +
      `<td class="c-name"><div class="center-player-cell"><span class="avatar" aria-hidden="true">${avatar}</span>` +
      `<span class="center-player-static" aria-disabled="true" title="${esc(stateLabel)}">${esc(row.name || '（未知球员）')}</span>` +
      `<span class="center-status-tag" data-center-row-state="${esc(stateLabel)}">${esc(tag)}</span></div></td>` +
      `<td class="c-pos"><span class="atlas-pos-badge">${esc(row.pos || '—')}</span></td>` +
      `<td class="c-team">${esc(row.team || '—')}</td>` +
      `<td class="c-total">—</td>` +
      `<td class="c-ppg">—</td>` +
      `<td class="c-posrank">—</td>` +
      `<td class="c-bye">${esc(row.bye == null ? '—' : String(row.bye))}</td>` +
      '</tr>'
    );
  }

  function renderRowMarkup(row, opts = {}) {
    const status = entityStatus(row);
    if (status !== 'atlas') return renderNonAtlasRowMarkup(row, opts, status);
    const atlasId = resolveOfficialAtlasId(row.id, opts.identityIndex);
    const league = encodeURIComponent(String(opts.league || ''));
    const href = `./?league=${league}&player=${encodeURIComponent(atlasId)}`;
    const highlighted = opts.highlighted ? ' is-highlighted' : '';
    const unranked = row.valid ? '' : ' is-unranked';
    const avatar = row.headshot
      ? `<img src="${esc(row.headshot)}" alt="" loading="lazy">`
      : `<span>${esc(
          String(row.name || '?')
            .slice(0, 1)
            .toUpperCase()
        )}</span>`;
    const rank = row.rank == null ? '—' : String(row.rank);
    const posRank = row.posRank == null ? '—' : String(row.posRank);
    return (
      `<tr class="center-row${highlighted}${unranked}" data-center-row-id="${esc(row.id)}">` +
      `<td class="c-rank">${esc(rank)}</td>` +
      `<td class="c-name"><div class="center-player-cell"><span class="avatar" aria-hidden="true">${avatar}</span>` +
      `<a class="center-player-link" href="${esc(href)}" data-center-action="player" data-center-player-id="${esc(row.id)}">${esc(row.name || '（未知球员）')}</a></div></td>` +
      `<td class="c-pos"><span class="atlas-pos-badge">${esc(row.pos || '—')}</span></td>` +
      `<td class="c-team">${esc(row.team || '—')}</td>` +
      `<td class="c-total">${esc(fixed(row.total))}</td>` +
      `<td class="c-ppg">${esc(fixed(row.ppg))}</td>` +
      `<td class="c-posrank">${esc(posRank)}</td>` +
      `<td class="c-bye">${esc(row.bye == null ? '—' : String(row.bye))}</td>` +
      '</tr>'
    );
  }

  function createCenterList(options = {}) {
    const rootEl = options.root;
    if (!rootEl || typeof rootEl.addEventListener !== 'function') return null;
    const doc = rootEl.ownerDocument || (typeof document !== 'undefined' ? document : null);
    if (!doc || typeof doc.getElementById !== 'function') return null;

    const el = (id) => doc.getElementById(id);
    const refs = {
      status: el('center-status'),
      summary: el('center-summary'),
      search: el('center-search'),
      team: el('center-team'),
      clearSearch: el('center-clear-search'),
      clearAll: el('center-clear-all'),
      scopeTabs: el('center-scope-tabs'),
      baseFilters: el('center-base-filters'),
      sources: el('center-sources-body'),
      headRow: el('center-head-row'),
      posTabs: el('center-pos-tabs'),
      subPos: el('center-subpos-pills'),
      highlightNote: el('center-highlight-note'),
      error: el('center-error'),
      body: el('center-body'),
      th: {},
      arrow: {},
    };
    for (const col of COLUMNS) {
      refs.th[col.key] = el(`center-th-${col.key}`);
      refs.arrow[col.key] = el(`center-arrow-${col.key}`);
    }
    const atlasHeadMarkup = refs.headRow ? refs.headRow.innerHTML : '';
    let baseHeadApplied = false;

    const initial = options.initial || {};
    const initialScope = normalizeScope(initial.scope);
    const initialSortKeys = sortableKeysForScope(initialScope);
    const initialKey = initialSortKeys.includes(initial.sortKey)
      ? initial.sortKey
      : defaultSortForScope(initialScope).key;
    const uiState = {
      scope: initialScope,
      positions: normalizePositionsForScope(initial.positions, initialScope),
      team: String(initial.team || 'ALL').toUpperCase(),
      query: String(initial.query ?? ''),
      subPos: 'ALL',
      eligibility:
        initialScope === SCOPE_BASE ? [] : normalizeEligibilityCodes(initial.eligibility),
      sortKey: initialKey,
      sortDir:
        initial.sortDir === 'asc' || initial.sortDir === 'desc'
          ? initial.sortDir
          : defaultDirForScope(initialScope, initialKey),
      baseFilter: normalizeBaseFilter(initial.baseFilter),
      highlight:
        initial.highlight && typeof initial.highlight === 'object' ? initial.highlight : null,
    };

    let latestModel = null;
    let latestBase = { status: 'idle', doc: null, error: null };
    let baseModel = null;
    let baseDocRef = null;
    let loadError = '';
    let byeCacheDoc = null;
    let byeCacheMap = {};
    let teamSignature = '';
    let lastLeague = '';
    let searchTimer = null;
    const searchDelay = Number.isFinite(options.searchDelay) ? Number(options.searchDelay) : 120;

    function emit() {
      if (typeof options.onStateChange === 'function') {
        options.onStateChange(centerParamsFor(uiState));
      }
    }

    function syncTeamOptions(rows) {
      const select = refs.team;
      if (!select) return;
      const teams = [...new Set(rows.map((row) => row.team).filter(Boolean))].sort();
      const sig = teams.join('|');
      if (sig !== teamSignature) {
        teamSignature = sig;
        select.innerHTML =
          '<option value="ALL">全部球队</option>' +
          teams.map((team) => `<option value="${esc(team)}">${esc(team)}</option>`).join('');
      }
      if (uiState.team !== 'ALL' && !teams.includes(uiState.team)) uiState.team = 'ALL';
      if (select.value !== uiState.team) select.value = uiState.team;
    }

    function renderScopeTabs() {
      const host = refs.scopeTabs;
      if (!host) return;
      const tabs = [
        { value: SCOPE_ATLAS, label: '图鉴球员', hint: '按当前联盟赛季得分排名的图鉴名录' },
        {
          value: SCOPE_BASE,
          label: '基础名单',
          hint: '已核实身份、资料状态与图鉴排名（仅在图鉴内有效，只读）',
        },
      ];
      host.innerHTML = tabs
        .map((tab) => {
          const active = uiState.scope === tab.value ? 'true' : 'false';
          return `<button type="button" class="atlas-pos-tab center-scope-tab" data-center-action="scope" data-center-scope="${tab.value}" aria-pressed="${active}" title="${esc(tab.hint)}">${esc(tab.label)}</button>`;
        })
        .join('');
    }

    function renderBaseFilters() {
      const host = refs.baseFilters;
      if (!host) return;
      if (uiState.scope !== SCOPE_BASE || !baseModel) {
        host.hidden = true;
        host.innerHTML = '';
        return;
      }
      host.hidden = false;
      const counts = baseModel?.meta?.counts || {};
      const defs = baseMod ? baseMod.BASE_FILTERS : [{ value: 'all', label: '全部' }];
      const countFor = (value) => {
        if (value === 'all') return counts.all ?? 0;
        if (value === 'atlas') return counts.atlas ?? 0;
        if (value === 'base') return counts.baseOnly ?? 0;
        return counts.dst ?? 0;
      };
      host.innerHTML =
        '<span class="center-filter-label">资料筛选：</span>' +
        defs
          .map((def) => {
            const active = uiState.baseFilter === def.value ? 'true' : 'false';
            return `<button type="button" class="atlas-sub-pill center-base-filter" data-center-action="base-filter" data-center-base-filter="${esc(def.value)}" aria-pressed="${active}">${esc(def.label)} <span>${countFor(def.value)}</span></button>`;
          })
          .join('');
    }

    function renderPosTabs(rows, posCounts) {
      const host = refs.posTabs;
      if (!host) return;
      const order = uiState.scope === SCOPE_BASE ? BASE_POS_ORDER : POS_ORDER;
      const index = latestModel?.index;
      const allActive = uiState.positions.length === 0 ? 'true' : 'false';
      const buttons = [
        `<button type="button" class="atlas-pos-tab center-pos-tab" data-center-action="pos" data-center-pos="ALL" aria-pressed="${allActive}">全部 <span>${rows.length}</span></button>`,
      ];
      for (const pos of order) {
        const active = uiState.positions.includes(pos) ? 'true' : 'false';
        const label = pos === 'D/ST' ? '团队防守' : String(index?.positions?.[pos]?.label || '');
        const count = posCounts[pos] || 0;
        buttons.push(
          `<button type="button" class="atlas-pos-tab center-pos-tab" data-center-action="pos" data-center-pos="${esc(pos)}" aria-pressed="${active}">${esc(pos)}${label ? ` <small>${esc(label)}</small>` : ''} <span>${count}</span></button>`
        );
      }
      host.innerHTML = buttons.join('');
    }

    function renderSubPosPills(model) {
      const host = refs.subPos;
      if (!host) return;
      const applicable =
        uiState.scope === SCOPE_ATLAS && subPosApplicable(model.league, uiState.positions);
      host.hidden = !applicable;
      if (!applicable) {
        host.innerHTML = '';
        return;
      }
      host.innerHTML =
        '<span class="atlas-sub-label">工资帽细分：</span>' +
        ['ALL', ...SUBPOS_ORDER]
          .map((sp) => {
            const active = uiState.subPos === sp ? 'true' : 'false';
            return `<button type="button" class="atlas-sub-pill" data-center-action="subpos" data-center-subpos="${sp}" aria-pressed="${active}">${sp === 'ALL' ? '细分不限' : sp}</button>`;
          })
          .join('');
    }

    function applyHeadForScope() {
      const row = refs.headRow;
      if (!row) return;
      if (uiState.scope === SCOPE_BASE) {
        if (!baseHeadApplied) {
          row.innerHTML = baseHeadMarkup();
          baseHeadApplied = true;
        }
      } else if (baseHeadApplied) {
        row.innerHTML = atlasHeadMarkup;
        baseHeadApplied = false;
      }
    }

    function renderSortState() {
      for (const col of columnsForScope(uiState.scope)) {
        if (col.sortable === false) continue;
        const th = uiState.scope === SCOPE_BASE ? el(`center-th-${col.key}`) : refs.th[col.key];
        const arrow =
          uiState.scope === SCOPE_BASE ? el(`center-arrow-${col.key}`) : refs.arrow[col.key];
        const active = uiState.sortKey === col.key;
        if (th) {
          th.setAttribute(
            'aria-sort',
            active ? (uiState.sortDir === 'desc' ? 'descending' : 'ascending') : 'none'
          );
        }
        if (arrow) arrow.textContent = active ? (uiState.sortDir === 'desc' ? '↓' : '↑') : '↕';
      }
    }

    function renderSources() {
      const host = refs.sources;
      if (!host) return;
      if (uiState.scope === SCOPE_BASE) {
        host.innerHTML = renderBaseSourcesMarkup(baseModel);
        return;
      }
      host.innerHTML = renderAtlasSourcesMarkup(latestModel);
    }

    function renderHighlightNote(rows) {
      const host = refs.highlightNote;
      if (!host) return;
      const hi = uiState.highlight || {};
      if (hi.unknownId) {
        host.hidden = false;
        host.textContent = `链接中的球员 ID「${String(hi.unknownId)}」不在当前名录，未自动选中任何球员。`;
        return;
      }
      const row = hi.id ? rows.find((item) => item.id === hi.id) : null;
      if (!row) {
        host.hidden = true;
        host.textContent = '';
        return;
      }
      host.hidden = false;
      if (uiState.scope === SCOPE_BASE) {
        const tail =
          row.status === 'atlas'
            ? '点击姓名进入原图鉴；列表不会自动打开详情。'
            : '该条目仅有基础资料或为团队实体，不提供图鉴详情链接，也不会自动打开详情。';
        host.textContent = `已高亮链接指定的基础名单条目：${row.name}（${row.pos || '—'} · ${row.teamLabel || row.team || 'FA'}）。${tail}`;
        return;
      }
      host.textContent = `已高亮链接指定的球员：${row.name}（${row.pos || '—'} · ${row.team || 'FA'}）。点击姓名进入原图鉴；列表不会自动打开详情。`;
    }

    function renderErrorBlock(model) {
      const host = refs.error;
      if (!host) return;
      if (uiState.scope === SCOPE_BASE) {
        if (latestBase.status === 'error') {
          const message = baseMod
            ? baseMod.errorMessage(latestBase.error)
            : '基础名单读取失败，原图鉴仍可正常使用。';
          host.hidden = false;
          host.innerHTML = `<span>${esc(message)}</span><button type="button" class="button ghost center-retry" data-center-action="retry-base">重试基础名单</button>`;
          return;
        }
        host.hidden = true;
        host.innerHTML = '';
        return;
      }
      const state = model.rulesState;
      if (state !== 'error' && state !== 'unavailable') {
        host.hidden = true;
        host.innerHTML = '';
        return;
      }
      const message =
        state === 'unavailable'
          ? '当前联盟计分规则暂不可用：列表仍可浏览球员身份与位置，得分与名次暂不显示。'
          : '当前联盟得分暂不可用：列表仍可浏览球员身份与位置，可点击重试重新加载规则。';
      host.hidden = false;
      host.innerHTML = `<span>${esc(message)}</span><button type="button" class="button ghost center-retry" data-center-action="retry">重试</button>`;
    }

    function focusSelectorFor(node) {
      if (!node || typeof node.getAttribute !== 'function') return null;
      const action = node.getAttribute('data-center-action');
      if (!action) return null;
      if (action === 'player') {
        const id = String(node.getAttribute('data-center-player-id') || '').replace(/["\\]/g, '');
        return id ? `[data-center-action="player"][data-center-player-id="${id}"]` : null;
      }
      const attrMap = {
        sort: 'data-center-sort-btn',
        pos: 'data-center-pos',
        subpos: 'data-center-subpos',
      };
      const attr = attrMap[action];
      if (!attr) return null;
      const val = String(node.getAttribute(attr) || '').replace(/["\\]/g, '');
      return val ? `[data-center-action="${action}"][${attr}="${val}"]` : null;
    }

    function captureBodyFocus() {
      const active = doc.activeElement;
      const body = refs.body;
      if (!active || !body || typeof body.contains !== 'function') return null;
      if (!body.contains(active)) return null;
      return focusSelectorFor(active);
    }

    function restoreBodyFocus(selector) {
      const body = refs.body;
      if (!selector || !body || typeof body.querySelector !== 'function') return;
      const active = doc.activeElement;
      if (
        active &&
        active !== doc.body &&
        active !== doc.documentElement &&
        typeof body.contains === 'function' &&
        body.contains(active)
      ) {
        return;
      }
      const next = body.querySelector(selector);
      if (next && typeof next.focus === 'function') next.focus({ preventScroll: true });
    }

    function baseStatusText() {
      const meta = baseModel?.meta || {};
      const parts = [`基础名单已加载：${baseModel.rows.length} 条`];
      if (meta.dataVersion) parts.push(`数据版本 ${meta.dataVersion}`);
      if (meta.weekLabel) parts.push(`覆盖 ${meta.weekLabel}`);
      parts.push('只读脱敏身份与资料状态');
      return parts.join(' · ');
    }

    function baseSummaryText(model, matchedRows) {
      const meta = baseModel?.meta || {};
      const counts = meta.counts || {};
      const season = meta.season ?? model.season ?? '—';
      let text = `${leagueDisplayName(model)} · ${season} 常规赛 · 基础名单 ${baseModel.rows.length} 条（图鉴 ${counts.atlas ?? '—'} · 仅基础资料 ${counts.baseOnly ?? '—'} · D/ST ${counts.dst ?? '—'}）· 命中 ${matchedRows.length} 条`;
      if (meta.weekLabel) text += ` · 覆盖 ${meta.weekLabel}`;
      if (meta.dataVersion) text += ` · 数据版本 ${meta.dataVersion}`;
      if (baseModel.anomalies.length)
        text += ` · 异常 ${baseModel.anomalies.length} 条（重复键未列入）`;
      return text;
    }

    function renderRows(model, sortedRows, matchedRows, scope) {
      const body = refs.body;
      if (!body) return;
      const base = scope === SCOPE_BASE;
      const colspan = base ? 6 : 8;
      const keepFocus = captureBodyFocus();
      if (!matchedRows.length) {
        const emptyText = base
          ? model.rows.length
            ? '没有符合条件的基础名单条目。可调整筛选，或点击「清空条件」恢复完整基础名单。'
            : '基础名单为空：当前只读数据源没有可展示条目。'
          : model.rows.length
            ? '没有找到符合条件的球员。可调整筛选，或点击「清空条件」恢复完整名录。'
            : '名录为空：当前索引暂无球员记录。';
        body.innerHTML = `<tr><td colspan="${colspan}" class="empty-state center-empty">${esc(emptyText)}</td></tr>`;
        restoreBodyFocus(keepFocus);
        return;
      }
      const highlightId = uiState.highlight?.id || '';
      body.innerHTML = sortedRows
        .map((row) => {
          const opts = {
            league: model.league,
            highlighted: row.id === highlightId,
            identityIndex: model.identityIndex,
          };
          return base ? renderBaseRowMarkup(row, opts) : renderRowMarkup(row, opts);
        })
        .join('');
      restoreBodyFocus(keepFocus);
    }

    function updateClearButtons(scope) {
      if (refs.clearSearch) refs.clearSearch.disabled = !uiState.query;
      if (refs.clearAll) {
        refs.clearAll.disabled = !(
          uiState.query ||
          uiState.positions.length ||
          uiState.team !== 'ALL' ||
          uiState.subPos !== 'ALL' ||
          uiState.eligibility.length ||
          (scope === SCOPE_BASE && uiState.baseFilter !== 'all')
        );
      }
    }

    function render() {
      const model = latestModel;
      if (!model) return;
      const scope = uiState.scope;
      if (uiState.subPos !== 'ALL' && !subPosApplicable(model.league, uiState.positions)) {
        uiState.subPos = 'ALL';
      }
      let activeModel = model;
      let scopeRows = [];
      let matched = [];
      const posCounts = {};
      const baseReady = scope === SCOPE_BASE && latestBase.status === 'ready' && Boolean(baseModel);
      if (scope === SCOPE_BASE) {
        if (baseReady) {
          scopeRows = baseModel.rows;
          activeModel = {
            ...model,
            rows: scopeRows,
            season: baseModel.meta.season ?? model.season,
          };
        } else {
          activeModel = { ...model, rows: [] };
        }
      } else {
        scopeRows = model.rows;
      }
      if (scope === SCOPE_ATLAS || baseReady) syncTeamOptions(scopeRows);
      if (scope === SCOPE_BASE) {
        if (baseReady) {
          matched = baseMod.filterBaseRows(scopeRows, {
            positions: uiState.positions,
            team: uiState.team,
            query: uiState.query,
            baseFilter: uiState.baseFilter,
          });
          for (const row of scopeRows) posCounts[row.pos] = (posCounts[row.pos] || 0) + 1;
        }
      } else {
        matched = filterCenterRows(model.rows, uiState, {
          league: model.league,
          eligibilityScope: model.eligibilityScope,
        });
        for (const row of model.rows) posCounts[row.pos] = (posCounts[row.pos] || 0) + 1;
      }
      const sorted = sortCenterRows(matched, { key: uiState.sortKey, dir: uiState.sortDir });

      renderScopeTabs();
      if (rootEl.classList) {
        if (uiState.scope === SCOPE_BASE) rootEl.classList.add('is-base-scope');
        else if (typeof rootEl.classList.remove === 'function')
          rootEl.classList.remove('is-base-scope');
      }
      if (refs.search && refs.search.value !== uiState.query) refs.search.value = uiState.query;
      applyHeadForScope();
      renderSortState();
      renderSubPosPills(model);
      renderErrorBlock(model);
      renderSources();

      if (scope === SCOPE_BASE && !baseReady) {
        const pendingText =
          latestBase.status === 'error'
            ? baseMod
              ? baseMod.errorMessage(latestBase.error)
              : '基础名单读取失败，原图鉴仍可正常使用。'
            : latestBase.status === 'loading'
              ? '正在读取基础名单（只读脱敏数据）…'
              : '基础名单尚未加载。';
        if (refs.status) {
          refs.status.textContent =
            latestBase.status === 'error'
              ? '基础名单暂未接入或读取失败'
              : latestBase.status === 'loading'
                ? '正在读取基础名单（只读脱敏数据）…'
                : '基础名单尚未加载';
        }
        if (refs.summary) refs.summary.textContent = '基础名单尚未就绪，可重试或切回图鉴球员';
        renderBaseFilters();
        if (refs.posTabs) refs.posTabs.innerHTML = '';
        renderHighlightNote([]);
        if (refs.body) {
          refs.body.innerHTML = `<tr><td colspan="6" class="empty-state center-empty">${esc(pendingText)}</td></tr>`;
        }
        updateClearButtons(scope);
        return;
      }

      if (scope === SCOPE_BASE) {
        if (refs.status) refs.status.textContent = baseStatusText();
        if (refs.summary) refs.summary.textContent = baseSummaryText(model, matched);
      } else {
        if (refs.status) refs.status.textContent = rulesStatusText(model);
        if (refs.summary) refs.summary.textContent = summaryText(model, matched);
      }
      renderBaseFilters();
      renderPosTabs(activeModel.rows, posCounts);
      renderHighlightNote(activeModel.rows);
      renderRows(activeModel, sorted, matched, scope);
      updateClearButtons(scope);
    }

    function renderLoadError() {
      if (refs.status) refs.status.textContent = '无法读取图鉴索引';
      if (refs.summary) refs.summary.textContent = '名录尚未载入';
      if (refs.highlightNote) {
        refs.highlightNote.hidden = true;
        refs.highlightNote.textContent = '';
      }
      if (refs.posTabs) refs.posTabs.innerHTML = '';
      if (refs.subPos) {
        refs.subPos.hidden = true;
        refs.subPos.innerHTML = '';
      }
      if (refs.body) {
        refs.body.innerHTML =
          '<tr><td colspan="8" class="empty-state center-empty">无法读取图鉴索引，请重试。</td></tr>';
      }
      if (refs.error) {
        refs.error.hidden = false;
        refs.error.innerHTML = `<span>${esc(loadError)}</span><button type="button" class="button ghost center-retry" data-center-action="retry">重试</button>`;
      }
      if (refs.clearSearch) refs.clearSearch.disabled = !uiState.query;
      if (refs.clearAll) refs.clearAll.disabled = true;
    }

    function dataSelector(node) {
      if (!node || typeof node.getAttribute !== 'function') return '';
      const escAttr = (v) => String(v ?? '').replace(/[\\"]/g, (ch) => `\\${ch}`);
      const action = node.getAttribute('data-center-action');
      if (!action || action === 'player') return '';
      for (const attr of [
        'data-center-pos',
        'data-center-subpos',
        'data-center-sort-btn',
        'data-center-scope',
        'data-center-base-filter',
      ]) {
        const val = node.getAttribute(attr);
        if (val) return `[data-center-action="${escAttr(action)}"][${attr}="${escAttr(val)}"]`;
      }
      return `[data-center-action="${escAttr(action)}"]`;
    }

    function refocus(origin, selector) {
      if (!selector || typeof rootEl.querySelector !== 'function') return;
      const active = doc.activeElement;
      if (!active || active !== origin) return;
      const next = rootEl.querySelector(selector);
      if (next && typeof next.focus === 'function') next.focus({ preventScroll: true });
    }

    function onClick(event) {
      const target = event?.target;
      const hit =
        target && typeof target.closest === 'function'
          ? target.closest('[data-center-action]')
          : null;
      if (!hit) return;
      const action = hit.getAttribute('data-center-action');
      if (action === 'player') {
        const id = hit.getAttribute('data-center-player-id') || '';
        if (typeof options.onPlayerNavigate === 'function') options.onPlayerNavigate(id);
        return;
      }
      const selector = dataSelector(hit);
      if (action === 'sort') {
        const key = hit.getAttribute('data-center-sort-btn');
        if (!sortableKeysForScope(uiState.scope).includes(key)) return;
        if (uiState.sortKey === key) uiState.sortDir = uiState.sortDir === 'asc' ? 'desc' : 'asc';
        else {
          uiState.sortKey = key;
          uiState.sortDir = defaultDirForScope(uiState.scope, key) || 'asc';
        }
        emit();
        render();
        refocus(hit, selector);
        return;
      }
      if (action === 'scope') {
        const next = normalizeScope(hit.getAttribute('data-center-scope'));
        if (next === uiState.scope) return;
        applyScopeChange(next);
        emit();
        render();
        if (next === SCOPE_BASE && typeof options.onScopeChange === 'function') {
          options.onScopeChange(next);
        }
        refocus(hit, selector);
        return;
      }
      if (action === 'base-filter') {
        const next = normalizeBaseFilter(hit.getAttribute('data-center-base-filter'));
        if (next === uiState.baseFilter) return;
        uiState.baseFilter = next;
        emit();
        render();
        refocus(hit, selector);
        return;
      }
      if (action === 'pos') {
        const pos = String(hit.getAttribute('data-center-pos') || 'ALL').toUpperCase();
        if (pos === 'ALL') uiState.positions = [];
        else if (uiState.positions.includes(pos))
          uiState.positions = uiState.positions.filter((item) => item !== pos);
        else
          uiState.positions = normalizePositionsForScope(
            [...uiState.positions, pos],
            uiState.scope
          );
        uiState.subPos = 'ALL';
        emit();
        render();
        refocus(hit, selector);
        return;
      }
      if (action === 'subpos') {
        const sub = String(hit.getAttribute('data-center-subpos') || 'ALL').toUpperCase();
        uiState.subPos = sub === 'ALL' || uiState.subPos === sub ? 'ALL' : sub;
        emit();
        render();
        refocus(hit, selector);
        return;
      }
      if (action === 'clear-search') {
        uiState.query = '';
        if (refs.search) refs.search.value = '';
        emit();
        render();
        return;
      }
      if (action === 'clear-all') {
        uiState.positions = [];
        uiState.subPos = 'ALL';
        uiState.eligibility = [];
        uiState.team = 'ALL';
        uiState.query = '';
        uiState.baseFilter = 'all';
        if (refs.search) refs.search.value = '';
        if (refs.team) refs.team.value = 'ALL';
        emit();
        render();
        return;
      }
      if (action === 'retry') {
        if (typeof options.onRetry === 'function') options.onRetry();
        return;
      }
      if (action === 'retry-base') {
        if (typeof options.onRetryBase === 'function') options.onRetryBase();
      }
    }

    function applyScopeChange(next) {
      uiState.scope = normalizeScope(next);
      const sortKeys = sortableKeysForScope(uiState.scope);
      if (!sortKeys.includes(uiState.sortKey)) {
        const fallback = defaultSortForScope(uiState.scope);
        uiState.sortKey = fallback.key;
        uiState.sortDir = fallback.dir;
      }
      uiState.positions = normalizePositionsForScope(uiState.positions, uiState.scope);
      uiState.subPos = 'ALL';
      if (uiState.scope !== SCOPE_BASE) uiState.baseFilter = 'all';
    }

    function onInput(event) {
      if (!refs.search || event?.target !== refs.search) return;
      const value = String(refs.search.value ?? '');
      const apply = () => {
        searchTimer = null;
        if (uiState.query === value) return;
        uiState.query = value;
        emit();
        render();
      };
      if (searchTimer) clearTimeout(searchTimer);
      if (searchDelay <= 0) apply();
      else searchTimer = setTimeout(apply, searchDelay);
    }

    function onChange(event) {
      if (!refs.team || event?.target !== refs.team) return;
      const team = String(refs.team.value || 'ALL').toUpperCase();
      if (team === uiState.team) return;
      uiState.team = team;
      emit();
      render();
    }

    rootEl.addEventListener('click', onClick);
    rootEl.addEventListener('input', onInput);
    rootEl.addEventListener('change', onChange);

    function update(input = {}) {
      const index = input.index || null;
      const league = String(input.league || index?.defaultLeague || '');
      if (lastLeague && league !== lastLeague) {
        uiState.eligibility = [];
        uiState.subPos = 'ALL';
      }
      lastLeague = league;

      const baseInput =
        input.baseList && typeof input.baseList === 'object' ? input.baseList : null;
      if (baseInput) {
        latestBase = {
          status: baseInput.status || (baseInput.doc ? 'ready' : 'idle'),
          doc: baseInput.doc || null,
          error: baseInput.error || null,
        };
      } else if (!latestBase || latestBase.status === 'idle') {
        latestBase = { status: 'idle', doc: null, error: null };
      }
      const baseDoc = latestBase.status === 'ready' ? latestBase.doc : null;
      if (baseDoc !== baseDocRef) {
        baseDocRef = baseDoc;
        baseModel = null;
        if (baseDoc && baseMod) {
          try {
            baseModel = baseMod.buildBaseRows(baseDoc);
          } catch (_err) {
            baseModel = null;
          }
        }
        teamSignature = '';
      }
      if (latestBase.status === 'ready' && !baseModel) {
        latestBase = {
          status: 'error',
          doc: null,
          error: baseMod ? baseMod.makeError('schema', '基础名单解析失败') : new Error('schema'),
        };
      }

      const entry = index?.scoringByLeague?.[league];
      const leagueName = input.leagueName || entry?.shortName || entry?.name || league;
      const byeWeeks = input.byeWeeks && typeof input.byeWeeks === 'object' ? input.byeWeeks : null;
      if (byeWeeks !== byeCacheDoc) {
        byeCacheDoc = byeWeeks;
        byeCacheMap = byeWeeks ? buildByeMap(byeWeeks) : {};
      }
      const built = buildCenterRows(index?.roster, {
        league,
        getScore: input.getScore,
        byeByTeam: byeCacheMap,
      });
      const ranked = assignRanks(built.rows);
      const identityIndex =
        identity && typeof identity.getIdentityIndex === 'function' && Array.isArray(index?.roster)
          ? identity.getIdentityIndex(index.roster)
          : null;
      const posCounts = {};
      for (const row of ranked) posCounts[row.pos] = (posCounts[row.pos] || 0) + 1;
      latestModel = {
        index,
        league,
        leagueName,
        rulesState: input.rulesState || 'loading',
        rulesMode: input.rulesMode || 'none',
        season: index?.season ?? null,
        weeksReg: index?.weeksReg || [],
        rows: ranked,
        anomalies: built.anomalies.length,
        posCounts,
        identityIndex,
        eligibilityScope:
          input.eligibilityScope && typeof input.eligibilityScope === 'object'
            ? input.eligibilityScope
            : null,
      };
      loadError = '';
      render();
    }

    function showLoadError(message) {
      loadError = String(message || '无法读取图鉴索引，请重试。');
      latestModel = null;
      renderLoadError();
      return loadError;
    }

    function restore(view) {
      if (!view || typeof view !== 'object') return;
      const y = Number(view.scrollY);
      if (Number.isFinite(y) && y > 0 && typeof root.scrollTo === 'function') root.scrollTo(0, y);
      const focusId = String(view.focusId || '');
      if (!focusId || !refs.body || typeof refs.body.querySelector !== 'function') return;
      const safeId = focusId.replace(/["\\]/g, '');
      const link = refs.body.querySelector(`[data-center-player-id="${safeId}"]`);
      if (link && typeof link.focus === 'function') link.focus({ preventScroll: true });
    }

    emit();

    return { update, showLoadError, restore };
  }

  const api = {
    POS_ORDER,
    SUBPOS_ORDER,
    COLUMNS,
    DEFAULT_SORT,
    SCOPE_ATLAS,
    SCOPE_BASE,
    BASE_POS_ORDER,
    BASE_COLUMNS,
    BASE_DEFAULT_SORT,
    normalizeText,
    normalizePositions,
    normalizeEligibilityCodes,
    normalizeScope,
    normalizeBaseFilter,
    normalizePositionsForScope,
    entityStatus,
    entityStateLabel,
    parseCenterState,
    centerParamsFor,
    buildByeMap,
    subPosApplicable,
    buildCenterRows,
    assignRanks,
    filterCenterRows,
    sortCenterRows,
    weeksLabel,
    rulesStatusText,
    summaryText,
    renderRowMarkup,
    renderBaseRowMarkup,
    createCenterList,
  };
  root.JFFLAtlasCenterList = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
