/* Pure constants, normalizers, row builder, ranking, filtering, sorting, and URL state for center-list. */
(function (root) {
  'use strict';

  const scoring =
    root.JFFLAtlasScoring || (typeof require === 'function' ? require('./scoring.js') : null);
  const snakeMod =
    root.JFFLAtlasCenterSnake ||
    (typeof require === 'function' ? require('./center-snake.js') : null);
  const identity =
    root.JFFLAtlasCenterIdentity ||
    (typeof require === 'function' ? require('./center-identity.js') : null);
  const idp =
    root.JFFLAtlasCenterIdp || (typeof require === 'function' ? require('./center-idp.js') : null);
  const baseMod =
    root.JFFLAtlasCenterBase ||
    (typeof require === 'function' ? require('./center-base.js') : null);
  const rangeMod =
    root.JFFLAtlasCenterRange ||
    (typeof require === 'function' ? require('./center-range.js') : null);
  const boardMod =
    root.JFFLAtlasCenterBoard ||
    (typeof require === 'function' ? require('./center-board.js') : null);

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
  const SCOPE_BOARD = 'board';
  const SCOPE_RECAP = 'recap';
  const SCOPE_RANK = 'rank';
  const PANEL_SCOPES = [SCOPE_BOARD, SCOPE_RECAP, SCOPE_RANK];
  const BOARD_SORT_KEYS = ['rank', 'total'];
  const BOARD_DEFAULT_SORT = { key: 'rank', dir: 'asc' };
  const BOARD_DEFAULT_DIR = { rank: 'asc', total: 'desc' };
  const RECAP_LEAGUES = ['elite', 'salarycap'];
  const DEFAULT_RANGE = rangeMod ? rangeMod.DEFAULT_RANGE : 400;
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
    if (scope === SCOPE_BASE) return SCOPE_BASE;
    if (scope === SCOPE_BOARD) return SCOPE_BOARD;
    if (scope === SCOPE_RECAP) return SCOPE_RECAP;
    if (scope === SCOPE_RANK) return SCOPE_RANK;
    return SCOPE_ATLAS;
  }

  function isPanelScope(scope) {
    return PANEL_SCOPES.includes(scope);
  }

  function normalizeRecapLeague(value) {
    const raw = String(value ?? '')
      .trim()
      .toLowerCase();
    return RECAP_LEAGUES.includes(raw) ? raw : 'elite';
  }

  function normalizePriceSort(value) {
    const raw = String(value ?? '')
      .trim()
      .toLowerCase();
    return raw === 'asc' || raw === 'desc' ? raw : '';
  }

  function normalizeDisplayRange(value) {
    return rangeMod ? rangeMod.normalizeRange(value) : DEFAULT_RANGE;
  }

  function normalizeBaseFilter(value) {
    return baseMod ? baseMod.normalizeBaseFilter(value) : 'all';
  }

  const SNAKE_DEFAULT = { teams: 16, slot: 1, rounds: 5, jump: 1 };
  const SNAPSHOT_PAGE = 120;

  function normalizeRecapRound(value) {
    const num = Number(String(value ?? '').trim());
    return Number.isInteger(num) && num > 0 ? String(num) : '';
  }

  function normalizeRecapTeam(value) {
    return String(value ?? '')
      .trim()
      .replace(/\s+/g, ' ');
  }

  function normalizeBidBound(value) {
    if (value === '' || value === null || value === undefined) return null;
    const num = Number(value);
    return Number.isFinite(num) && num >= 0 ? num : null;
  }

  function normalizeSnakeState(raw) {
    const source = raw && typeof raw === 'object' ? raw : {};
    const out = { ...SNAKE_DEFAULT };
    for (const key of Object.keys(SNAKE_DEFAULT)) {
      const num = Number(source[key]);
      if (Number.isInteger(num) && num >= 1) out[key] = num;
    }
    return out;
  }

  function columnsForScope(scope) {
    return scope === SCOPE_BASE ? BASE_COLUMNS : COLUMNS;
  }

  function sortableKeysForScope(scope) {
    if (scope === SCOPE_BOARD) return BOARD_SORT_KEYS;
    return scope === SCOPE_BASE ? BASE_SORT_KEYS : COLUMN_KEYS;
  }

  function defaultSortForScope(scope) {
    if (scope === SCOPE_BOARD) return BOARD_DEFAULT_SORT;
    return scope === SCOPE_BASE ? BASE_DEFAULT_SORT : DEFAULT_SORT;
  }

  function defaultDirForScope(scope, key) {
    if (scope === SCOPE_BOARD) return BOARD_DEFAULT_DIR[key] || 'asc';
    return scope === SCOPE_BASE ? BASE_COLUMN_DEFAULT_DIR[key] : COLUMN_DEFAULT_DIR[key];
  }

  function normalizePositionsForScope(raw, scope) {
    if (scope === SCOPE_ATLAS && /(^|,)D\/?ST(,|$)/i.test(String(raw))) return ['D/ST'];
    if (scope === SCOPE_BASE && baseMod) return baseMod.normalizeBasePositions(raw);
    if (scope === SCOPE_BOARD && boardMod) return boardMod.normalizeBoardPositions(raw);
    if (scope === SCOPE_RANK || scope === SCOPE_RECAP) {
      const list = Array.isArray(raw) ? raw : [raw];
      const chosen = new Set();
      for (const item of list) {
        for (const part of String(item ?? '').split(',')) {
          const pos = part.trim().toUpperCase();
          if (pos === 'D/ST' || pos === 'DST') chosen.add('D/ST');
          else if (POS_ORDER.includes(pos)) chosen.add(pos);
        }
      }
      const ordered = POS_ORDER.filter((pos) => chosen.has(pos));
      if (chosen.has('D/ST')) ordered.push('D/ST');
      return ordered;
    }
    return normalizePositions(raw);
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

  // V1.3.2 aliases and nicknames, extended for the current roster. Search only.
  const searchNames = new Map(
    [
      ['Jahmyr Gibbs', '吉布斯'],
      ['Bijan Robinson', '比詹 罗宾逊'],
      ['Jaxon Smith-Njigba', 'JSN 恩吉巴 恩吉格巴 史密斯恩吉巴'],
      ['Christian McCaffrey', 'CMC 麦卡弗里 麦卡弗雷'],
      ['Jonathan Taylor', '泰勒 JT'],
      ['Trey McBride', '麦克布莱德'],
      ['Jake Ferguson', '弗格森'],
      ['Puka Nacua', '普卡 纳库阿'],
      ["Ja'Marr Chase", '蔡斯'],
      ['Josh Allen', '艾伦'],
      ['Brock Purdy', '普尔迪'],
      ['Amon-Ra St. Brown', '圣布朗 太阳神 ARSB'],
      ['George Pickens', '皮肯斯'],
      ['CeeDee Lamb', '兰姆'],
      ['Colston Loveland', '洛夫兰'],
      ['AJ Barner', '巴纳'],
      ['Myles Garrett', '加勒特 盖瑞特 加雷特'],
      ['Maxx Crosby', '克罗斯比'],
      ['T.J. Watt', '瓦特 TJ Watt'],
      ['Jordyn Brooks', '布鲁克斯'],
      ['Blake Cashman', '卡什曼'],
      ['Jack Campbell', '坎贝尔'],
      ['Nate Landman', '兰德曼'],
      ['Travis Hunter', '亨特'],
      ['Kyle Hamilton', '汉密尔顿'],
      ['Tykee Smith', '史密斯'],
      ['Cooper DeJean', '德让'],
      ['Roquan Smith', '罗奎恩 史密斯'],
      ['Devin Lloyd', '劳埃德'],
      ['Barrett Carter', '卡特'],
      ['Foyesade Oluokun', '奥卢奥昆'],
      ['Joe Burrow', '伯罗 布罗 伯洛'],
      ['C.J. Stroud', '斯特劳德'],
      ['Patrick Mahomes', '马霍姆斯 马猴'],
      ['Lamar Jackson', '拉马尔 杰克逊'],
      ['Jared Goff', '高夫 戈夫'],
      ['Dak Prescott', '普雷斯科特'],
      ['Jalen Hurts', '赫茨'],
      ['Justin Jefferson', '杰弗森 JJettas'],
      ['Travis Kelce', '凯尔西'],
      ['Saquon Barkley', '巴克利'],
      ['Derrick Henry', '亨利'],
      ['A.J. Brown', '布朗 AJB'],
      ['Breece Hall', '霍尔'],
      ['Jordan Love', '勒夫'],
      ['Micah Parsons', '帕森斯'],
      ['Nick Bosa', '博萨'],
      ['Brock Bowers', '鲍尔斯'],
    ].map(([name, aliases]) => [compactText(name), normalizeText(aliases)])
  );
  const teamCodes = new Map();
  for (const [code, variants] of Object.entries(TEAM_ALIASES)) {
    const group = [code, ...variants];
    for (const key of group) teamCodes.set(key, group.join(' ').toLowerCase());
  }

  const aliasCache = new Map();
  function searchExtras(name, ...teams) {
    const cacheKey = JSON.stringify([name, ...teams]);
    if (aliasCache.has(cacheKey)) return aliasCache.get(cacheKey);
    const text = normalizeText(name).replace(/ (jr|sr|ii|iii|iv|v)$/, '');
    const parts = text.split(' ').filter(Boolean);
    const key = parts.join('');
    const initials = parts.length >= 3 ? parts.map((word) => word[0]).join('') : '';
    const short = parts.length > 1 ? parts[0][0] + parts.slice(1).join('') : '';
    const codes = teams.map((t) => teamCodes.get(String(t || '').toUpperCase()) || '');
    const aliases = searchNames.get(key) || '';
    const fragments = aliases.split(' ').flatMap((word) => {
      if (!/^\p{Script=Han}{3,}$/u.test(word)) return [];
      return Array.from({ length: word.length - 1 }, (_, i) => word.slice(i, i + 2));
    });
    const extra = [key, short, initials, aliases, ...fragments, ...codes].join(' ').trim();
    if (aliasCache.size >= 4096) aliasCache.clear();
    aliasCache.set(cacheKey, extra);
    return extra;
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
        if (!matchesTokens(words, tokens)) {
          const extra = searchExtras(row.name, row.team);
          if (!extra || !matchesTokens(words.concat(extra.split(' ')), tokens)) return false;
        }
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
    const rawScope = params?.get?.('centerScope');
    // 进入选秀模式未指定子视图（?mode=draft 无 centerScope）时默认 2026 参考排名；
    // 显式 centerScope=recap|rank|atlas|base|board 深链接及裸 ?center=1 首页入口均保持不变。
    const scope =
      !rawScope && params?.get?.('mode') === 'draft' ? SCOPE_BOARD : normalizeScope(rawScope);
    const boardScope = scope === SCOPE_BOARD;
    const allowedPositions =
      scope === SCOPE_BASE || boardScope || scope === SCOPE_ATLAS
        ? BASE_POS_ORDER
        : scope === SCOPE_RECAP
          ? [...POS_ORDER, 'D/ST']
          : POS_ORDER;
    const rawPositions =
      scope === SCOPE_RANK
        ? `${params?.get?.('centerPos') || ''},${params?.get?.('pos') || ''}`
        : scope === SCOPE_RECAP || boardScope
          ? params?.get?.('pos') || params?.get?.('centerPos') || ''
          : params?.get?.('centerPos') || '';
    const positions = normalizePositionsForScope(rawPositions, scope);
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
    const panel = isPanelScope(scope);
    const byeRaw = Number(params?.get?.('boardBye'));
    const boardByeWeek = Number.isInteger(byeRaw) && byeRaw > 0 && byeRaw < 30 ? byeRaw : null;
    const boardSnakeFromUrl = [
      'centerBoardN',
      'centerBoardS',
      'centerBoardRounds',
      'centerBoardJump',
    ].some((k) => params?.get?.(k) !== null && params?.get?.(k) !== undefined);
    return {
      scope,
      positions: chosen,
      team: (!panel || boardScope) && /^[A-Z0-9]{2,4}$/.test(teamRaw) ? teamRaw : 'ALL',
      query: String(params?.get?.('q') || '').trim(),
      sortKey,
      sortDir,
      subPos: 'ALL',
      eligibility:
        scope === SCOPE_BASE || panel
          ? []
          : normalizeEligibilityCodes(params?.get?.('centerElig') || ''),
      baseFilter: normalizeBaseFilter(params?.get?.('centerBase')),
      league: normalizeRecapLeague(params?.get?.('centerLeague')),
      priceSort: scope === SCOPE_RECAP ? normalizePriceSort(params?.get?.('centerPriceSort')) : '',
      range:
        scope === SCOPE_RANK
          ? normalizeDisplayRange(params?.get?.('centerRange'))
          : boardScope && boardMod
            ? boardMod.normalizeBoardRange(
                params?.get?.('centerRange') ?? params?.get?.('centerBoardRange')
              )
            : DEFAULT_RANGE,
      round: scope === SCOPE_RECAP ? normalizeRecapRound(params?.get?.('centerRound')) : '',
      recapTeam: scope === SCOPE_RECAP ? normalizeRecapTeam(params?.get?.('centerRecapTeam')) : '',
      recapHighlight:
        scope === SCOPE_RECAP ? normalizeRecapTeam(params?.get?.('centerRecapHighlight')) : '',
      bidMin: scope === SCOPE_RECAP ? normalizeBidBound(params?.get?.('centerBidMin')) : null,
      bidMax: scope === SCOPE_RECAP ? normalizeBidBound(params?.get?.('centerBidMax')) : null,
      snake: normalizeSnakeState({
        teams: params?.get?.('centerSnakeN'),
        slot: params?.get?.('centerSnakeS'),
        rounds: params?.get?.('centerSnakeRounds'),
        jump: params?.get?.('centerSnakeJump'),
      }),
      boardRange:
        boardScope && boardMod
          ? boardMod.normalizeBoardRange(
              params?.get?.('centerRange') ?? params?.get?.('centerBoardRange')
            )
          : 400,
      boardRefRound:
        boardScope && boardMod
          ? boardMod.normalizeBoardRefRound(params?.get?.('boardRefRound'))
          : 'ALL',
      boardByeWeek: boardScope ? boardByeWeek : null,
      boardFollowOnly: boardScope && params?.get?.('boardFollow') === '1',
      snakeDraft: snakeMod
        ? snakeMod.normalizeSnakeSettings({
            teams: params?.get?.('centerBoardN'),
            slot: params?.get?.('centerBoardS'),
            rounds: params?.get?.('centerBoardRounds'),
            jump: params?.get?.('centerBoardJump'),
          })
        : { teams: 16, slot: 10, rounds: 21, jump: 1 },
      snakeDraftFromUrl: boardScope && boardSnakeFromUrl,
      boardJumpFromUrl:
        boardScope &&
        params?.get?.('centerBoardJump') !== null &&
        params?.get?.('centerBoardJump') !== undefined,
    };
  }

  function centerParamsFor(state) {
    const scope = normalizeScope(state?.scope);
    const positions = normalizePositionsForScope(state?.positions, scope);
    const query = String(state?.query ?? '').trim();
    const baseFilter = scope === SCOPE_BASE ? normalizeBaseFilter(state?.baseFilter) : 'all';
    const panel = isPanelScope(scope);
    const params = {
      pos: positions.length === 1 ? positions[0] : '',
      centerPos: positions.length > 1 ? positions.join(',') : '',
      centerTeam:
        (!panel || scope === SCOPE_BOARD) && state?.team && state.team !== 'ALL'
          ? String(state.team).toUpperCase()
          : '',
      q: query,
      centerSort: '',
      centerDir: '',
      centerScope: scope === SCOPE_ATLAS ? '' : scope,
      centerBase: baseFilter !== 'all' ? baseFilter : '',
    };
    if (scope === SCOPE_BOARD && boardMod && snakeMod) {
      const bRange = boardMod.normalizeBoardRange(state?.boardRange ?? state?.range);
      if (String(bRange) !== String(boardMod.BOARD_DEFAULT_RANGE))
        params.centerRange = String(bRange);
      const sd = snakeMod.normalizeSnakeSettings(state?.snakeDraft);
      const defSd = snakeMod.DEFAULT_SNAKE;
      if (sd.teams !== defSd.teams) params.centerBoardN = String(sd.teams);
      if (sd.slot !== defSd.slot) params.centerBoardS = String(sd.slot);
      if (sd.rounds !== defSd.rounds) params.centerBoardRounds = String(sd.rounds);
      if (sd.jump !== defSd.jump) params.centerBoardJump = String(sd.jump);
      const refRound = boardMod.normalizeBoardRefRound(state?.boardRefRound);
      if (refRound !== 'ALL') params.boardRefRound = refRound;
      const byeWeek = Number(state?.boardByeWeek);
      if (Number.isInteger(byeWeek) && byeWeek > 0) params.boardBye = String(byeWeek);
      if (state?.boardFollowOnly) params.boardFollow = '1';
    }
    if (scope === SCOPE_RECAP) {
      params.centerLeague = normalizeRecapLeague(state?.league);
      const priceSort = normalizePriceSort(state?.priceSort);
      if (priceSort) params.centerPriceSort = priceSort;
      const round = normalizeRecapRound(state?.round);
      if (round) params.centerRound = round;
      const recapTeam = normalizeRecapTeam(state?.recapTeam);
      if (recapTeam) params.centerRecapTeam = recapTeam;
      const recapHighlight = normalizeRecapTeam(state?.recapHighlight);
      if (recapHighlight) params.centerRecapHighlight = recapHighlight;
      const bidMin = normalizeBidBound(state?.bidMin);
      if (bidMin !== null) params.centerBidMin = String(bidMin);
      const bidMax = normalizeBidBound(state?.bidMax);
      if (bidMax !== null) params.centerBidMax = String(bidMax);
    }
    if (scope === SCOPE_RANK) {
      const range = normalizeDisplayRange(state?.range);
      if (range !== DEFAULT_RANGE) params.centerRange = String(range);
      const snake = normalizeSnakeState(state?.snake);
      if (snake.teams !== SNAKE_DEFAULT.teams) params.centerSnakeN = String(snake.teams);
      if (snake.slot !== SNAKE_DEFAULT.slot) params.centerSnakeS = String(snake.slot);
      if (snake.rounds !== SNAKE_DEFAULT.rounds) params.centerSnakeRounds = String(snake.rounds);
      if (snake.jump !== SNAKE_DEFAULT.jump) params.centerSnakeJump = String(snake.jump);
    }
    const sortKeys = sortableKeysForScope(scope);
    const fallbackSort = defaultSortForScope(scope);
    const sortKey = sortKeys.includes(state?.sortKey) ? state.sortKey : fallbackSort.key;
    const sortDir = state?.sortDir === 'desc' ? 'desc' : 'asc';
    if (sortKey !== fallbackSort.key || sortDir !== fallbackSort.dir) {
      params.centerSort = sortKey;
      params.centerDir = sortDir;
    }
    const eligibility =
      scope === SCOPE_BASE || (panel && scope !== SCOPE_BOARD)
        ? []
        : normalizeEligibilityCodes(state?.eligibility);
    if (scope !== SCOPE_BOARD && eligibility.length) params.centerElig = eligibility.join(',');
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

  const api = {
    POS_ORDER,
    SALARYCAP_LEAGUE,
    SUBPOS_ORDER,
    SUBPOS_PARENT,
    SUBPOS_POSITIONS,
    TEAM_ALIASES,
    COLUMNS,
    COLUMN_KEYS,
    COLUMN_DEFAULT_DIR,
    DEFAULT_SORT,
    SCOPE_ATLAS,
    SCOPE_BASE,
    SCOPE_BOARD,
    SCOPE_RECAP,
    SCOPE_RANK,
    PANEL_SCOPES,
    BOARD_SORT_KEYS,
    BOARD_DEFAULT_SORT,
    BOARD_DEFAULT_DIR,
    RECAP_LEAGUES,
    DEFAULT_RANGE,
    BASE_POS_ORDER,
    BASE_COLUMNS,
    BASE_SORT_KEYS,
    BASE_COLUMN_DEFAULT_DIR,
    BASE_DEFAULT_SORT,
    SORT_KEYS,
    SNAKE_DEFAULT,
    SNAPSHOT_PAGE,
    normalizeScope,
    isPanelScope,
    normalizeRecapLeague,
    normalizePriceSort,
    normalizeDisplayRange,
    normalizeBaseFilter,
    normalizeRecapRound,
    normalizeRecapTeam,
    normalizeBidBound,
    normalizeSnakeState,
    columnsForScope,
    sortableKeysForScope,
    defaultSortForScope,
    defaultDirForScope,
    normalizePositionsForScope,
    normalizeText,
    compactText,
    searchExtras,
    computeHaystackWords,
    queryTokens,
    matchesTokens,
    normalizePositions,
    normalizeEligibilityCodes,
    entityStatus,
    entityStateLabel,
    finiteNumber,
    normalizeScore,
    buildByeMap,
    byeForTeam,
    buildCenterRows,
    rankComparator,
    applyCompetitionRanks,
    isRankableRow,
    assignRanks,
    subPosApplicable,
    matchesSubPos,
    filterCenterRows,
    sortValue,
    idCompare,
    sortCenterRows,
    weeksLabel,
    leagueDisplayName,
    rulesStatusText,
    summaryText,
    parseCenterState,
    centerParamsFor,
    resolveOfficialAtlasId,
  };
  root.JFFLAtlasCenterListModel = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
