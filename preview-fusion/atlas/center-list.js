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
  const rangeMod =
    root.JFFLAtlasCenterRange ||
    (typeof require === 'function' ? require('./center-range.js') : null);
  const followMod =
    root.JFFLAtlasCenterFollow ||
    (typeof require === 'function' ? require('./center-follow.js') : null);
  const recapMod =
    root.JFFLAtlasCenterRecap ||
    (typeof require === 'function' ? require('./center-recap.js') : null);
  const snakeMod =
    root.JFFLAtlasCenterSnake ||
    (typeof require === 'function' ? require('./center-snake.js') : null);
  const boardMod =
    root.JFFLAtlasCenterBoard ||
    (typeof require === 'function' ? require('./center-board.js') : null);
  const compareMod =
    root.JFFLAtlasCenterCompare ||
    (typeof require === 'function' ? require('./center-compare.js') : null);
  const weeklyMod =
    root.JFFLAtlasCenterWeekly ||
    (typeof require === 'function' ? require('./center-weekly.js') : null);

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

  function compareCheckboxMarkup(key, name, pos, opts = {}) {
    if (!opts.compareOpen) return '';
    const label = String(name || '该球员').replace(/[<>"&]/g, '');
    return `<input type="checkbox" class="center-row-check" data-center-action="compare-check" data-base-key="${esc(key)}" data-name="${esc(name || '')}" data-pos="${esc(pos || '')}" aria-label="将${esc(label)}加入对比" title="将 ${esc(label)} 加入对比" ${opts.compared ? 'checked' : ''} />`;
  }

  function dstBadge(team) {
    const raw = String(team || '')
      .trim()
      .toUpperCase();
    const code = raw === 'LA' ? 'LAR' : raw === 'WAS' ? 'WSH' : raw;
    const fallback = '<b class="dst-code">' + esc(code || 'DST') + '</b>';
    if (!/^[A-Z]{2,3}$/.test(code)) return fallback;
    return `<span class="dst-emblem" aria-hidden="true"><img loading="lazy" decoding="async" alt="" src="https://a.espncdn.com/i/teamlogos/nfl/500/${code.toLowerCase()}.png">${fallback}</span>`;
  }

  // 手机端 DST 名称：桌面端保留完整 "队名 D/ST"，窄屏通过 .dst-suffix 隐藏后缀并由位置徽标表达。
  function dstNameMarkup(name) {
    const full = String(name ?? '');
    const match = full.match(/^(.*?)(\s+D\/ST)$/i);
    if (!match) return esc(full);
    return `${esc(match[1])}<span class="dst-suffix">${esc(match[2])}</span>`;
  }

  function renderBaseRowMarkup(row, opts = {}) {
    const highlighted = opts.highlighted ? ' is-highlighted' : '';
    const isAtlas = row.status === 'atlas' && row.hasAtlas;
    const rank = opts.sharedDraft
      ? String(row.displayRank ?? '—')
      : isAtlas && row.atlasRank != null
        ? String(row.atlasRank)
        : '—';
    const fullNameTitle = opts.viewMode ? ` title="${esc(row.name || '（未知球员）')}"` : '';
    let nameCell = `<button type="button" class="center-player-button${row.status === 'team_entity' ? ' dst-name-button' : ''}"${row.status === 'team_entity' ? ` aria-label="${esc(row.name || '（未知球员）')}"` : ''} data-center-action="base-detail" data-center-player-id="${esc(row.playerKey)}" title="${opts.viewMode ? esc(row.name || '（未知球员）') : '查看基础摘要（暂无球员图鉴）'}">${row.status === 'team_entity' ? dstNameMarkup(row.name || '（未知球员）') : esc(row.name || '（未知球员）')}</button>`;
    if (isAtlas) {
      const atlasId = row.atlasId || resolveOfficialAtlasId(row.playerKey, opts.identityIndex);
      const league = encodeURIComponent(String(opts.league || ''));
      const href = `./?league=${league}&player=${encodeURIComponent(atlasId)}`;
      nameCell = `<a class="center-player-link" href="${esc(href)}" data-center-action="player" data-center-player-id="${esc(row.playerKey)}"${fullNameTitle}${opts.showTotal && Number.isFinite(row.total) ? ` data-season-total="${esc(fixed(row.total))} 分"` : ''}>${esc(row.name || '（未知球员）')}</a>`;
    }
    const teamTag =
      row.status === 'team_entity'
        ? '<span class="center-status-tag center-team-tag" data-center-row-state="球队防守组">D/ST 团队</span>'
        : '';
    const entityFlag = row.status === 'team_entity' ? ' data-center-entity="team_entity"' : '';
    const posTitle = row.positionMissing ? ` title="${esc(row.positionNote || '位置缺失')}"` : '';
    const fixedPart =
      `<tr class="center-row center-row-base center-row-${esc(row.status)}${highlighted}" data-center-row-id="${esc(row.playerKey)}" data-center-row-status="${esc(row.status)}"${entityFlag}>` +
      `<td class="c-rank">${esc(rank)}</td>` +
      `<td class="c-name"><div class="center-player-cell">${compareCheckboxMarkup(opts.compareKey || row.playerKey, row.name, row.pos, opts)}${row.status === 'team_entity' ? dstBadge(row.team) : '<span class="avatar avatar-empty" aria-hidden="true"></span>'}${nameCell}${teamTag}</div></td>` +
      `<td class="c-pos"><span class="atlas-pos-badge${row.positionMissing ? ' is-missing' : ''}"${posTitle}>${esc(row.pos || '—')}</span></td>`;
    if (opts.dynamicCellsHtml !== undefined) return fixedPart + opts.dynamicCellsHtml + '</tr>';
    return (
      fixedPart +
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
      note: '图鉴球员按当前联盟赛季得分排名。仅有基础资料的球员保留在列表中，D/ST 在独立位置内排名。',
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
    const avatar = row.headshot ? `<img src="${esc(row.headshot)}" alt="" loading="lazy">` : '';
    const fixedPart =
      `<tr class="center-row center-row-${esc(status)}${highlighted}" data-center-row-id="${esc(row.id)}" data-center-row-status="${esc(status)}">` +
      `<td class="c-rank">—</td>` +
      `<td class="c-name"><div class="center-player-cell">${compareCheckboxMarkup(opts.compareKey || row.id, row.name, row.pos, opts)}<span class="avatar${avatar ? '' : ' avatar-empty'}" aria-hidden="true">${avatar}</span>` +
      `<span class="center-player-static" aria-disabled="true" title="${esc(stateLabel)}">${esc(row.name || '（未知球员）')}</span>` +
      `<span class="center-status-tag" data-center-row-state="${esc(stateLabel)}">${esc(tag)}</span></div></td>` +
      `<td class="c-pos"><span class="atlas-pos-badge">${esc(row.pos || '—')}</span></td>`;
    if (opts.dynamicCellsHtml !== undefined) return fixedPart + opts.dynamicCellsHtml + '</tr>';
    return (
      fixedPart +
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
    const avatar = row.headshot ? `<img src="${esc(row.headshot)}" alt="" loading="lazy">` : '';
    const rank = row.rank == null ? '—' : String(row.rank);
    const posRank = row.posRank == null ? '—' : String(row.posRank);
    const fullNameTitle = opts.viewMode ? ` title="${esc(row.name || '（未知球员）')}"` : '';
    const fixedPart =
      `<tr class="center-row${highlighted}${unranked}" data-center-row-id="${esc(row.id)}" data-player-role="${esc(row.pos)}">` +
      `<td class="c-rank">${esc(rank)}</td>` +
      `<td class="c-name"><div class="center-player-cell">${compareCheckboxMarkup(opts.compareKey || row.id, row.name, row.pos, opts)}<a class="avatar center-photo-link${avatar ? '' : ' avatar-empty'}" href="${esc(href)}" data-center-action="player" data-center-player-id="${esc(row.id)}" aria-label="查看${esc(row.name)}的球员图鉴">${avatar}</a>` +
      `<a class="center-player-link" href="${esc(href)}" data-center-action="player" data-center-player-id="${esc(row.id)}"${fullNameTitle}${opts.showTotal && Number.isFinite(row.total) ? ` data-season-total="${esc(fixed(row.total))} 分"` : ''}>${esc(row.name || '（未知球员）')}</a></div></td>` +
      `<td class="c-pos"><span class="atlas-pos-badge">${esc(row.pos || '—')}</span></td>`;
    if (opts.dynamicCellsHtml !== undefined) return fixedPart + opts.dynamicCellsHtml + '</tr>';
    return (
      fixedPart +
      `<td class="c-team">${esc(row.team || '—')}</td>` +
      `<td class="c-total">${esc(fixed(row.total))}</td>` +
      `<td class="c-ppg">${esc(fixed(row.ppg))}</td>` +
      `<td class="c-posrank">${esc(posRank)}</td>` +
      `<td class="c-bye">${esc(row.bye == null ? '—' : String(row.bye))}</td>` +
      '</tr>'
    );
  }

  function safeLocalStorage() {
    try {
      return root.localStorage || null;
    } catch (_err) {
      return null;
    }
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
      tableWrap: el('center-table-wrap'),
      recapPanel: el('center-recap-panel'),
      draftSetup: el('center-draft-setup'),
      baseDetail: el('center-base-detail'),
      compareTray: el('center-compare-tray'),
      compareToggle: el('center-compare-toggle'),
      comparePanel: el('center-compare-panel'),
      viewMenu: el('center-view-menu'),
      viewEditor: el('center-view-editor'),
      weeklyStatus: el('center-weekly-status'),
      weekDialog: el('center-week-dialog'),
      scrollHint: el('center-scroll-hint'),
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
      sharedDraft: Boolean(initial.sharedDraft && initialScope === SCOPE_ATLAS),
      snakeDraftFromUrl: Boolean(initial.snakeDraftFromUrl),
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
      league: normalizeRecapLeague(initial.league),
      priceSort: normalizePriceSort(initial.priceSort),
      range: normalizeDisplayRange(initial.range),
      round: normalizeRecapRound(initial.round),
      recapTeam: normalizeRecapTeam(initial.recapTeam),
      recapHighlight: normalizeRecapTeam(initial.recapHighlight),
      bidMin: normalizeBidBound(initial.bidMin),
      bidMax: normalizeBidBound(initial.bidMax),
      snake: normalizeSnakeState(initial.snake),
      boardRange: boardMod ? boardMod.normalizeBoardRange(initial.boardRange) : 400,
      boardRefRound: boardMod ? boardMod.normalizeBoardRefRound(initial.boardRefRound) : 'ALL',
      boardByeWeek:
        Number.isInteger(Number(initial.boardByeWeek)) && Number(initial.boardByeWeek) > 0
          ? Number(initial.boardByeWeek)
          : null,
      boardFollowOnly: Boolean(initial.boardFollowOnly),
      boardLimit: boardMod ? boardMod.BOARD_PAGE : 120,
      boardDetailEspn: '',
      snakeDraft: snakeMod
        ? snakeMod.normalizeSnakeSettings(initial.snakeDraft)
        : { teams: 16, slot: 10, rounds: 21, jump: 1 },
      draftSettingsOpen: false,
      snakeError: '',
      boardNotice: '',
      conflictAction: null,
      focusedBoardRound: null,
      focusedBoardPick: null,
      compareOpen: false,
      comparePanelOpen: false,
      compareNotice: '',
      recapDetailKey: '',
      snapshotLimit: SNAPSHOT_PAGE,
      selectedBaseKey: '',
      followNotice: '',
      highlight:
        initial.highlight && typeof initial.highlight === 'object' ? initial.highlight : null,
      weekDialog: null,
    };

    let latestModel = null;
    let latestBase = { status: 'idle', doc: null, error: null };
    let latestRecap = { status: 'idle', doc: null, error: null };
    let latestSnapshot = { status: 'idle', doc: null, error: null };
    let latestReference = { status: 'idle', doc: null, error: null };
    // WB-08：周分文档仅按需加载（首次进入含周字段视图时触发）；按 sig 缓存/丢弃旧响应。
    let latestWeekly = {
      status: 'idle',
      doc: null,
      error: null,
      reason: '',
      sig: '',
      key: '',
    };
    let weeklyToken = 0;
    let weekDialogSavedBodyOverflow = null;
    let pendingWeekFocusSelector = '';
    let baseModel = null;
    let baseDocRef = null;
    let boardPrefsHydratedFor = '';
    let boardSig = '';
    let boardAutoJumpDone = false;
    let boardFilteredTotal = 0;
    let latestBoardEnriched = [];
    const injectedStorage = options.storage !== undefined ? options.storage : safeLocalStorage();
    const followStore = followMod ? followMod.createFollowStore(injectedStorage) : null;
    // WB-07：仅当显式传入 options.viewModule 时启用信息视图；旧调用与旧单测完全保持原列结构。
    const viewMod =
      options.viewModule && typeof options.viewModule.createViewStore === 'function'
        ? options.viewModule
        : null;
    const viewEnabled = Boolean(viewMod);
    const viewStore = viewEnabled
      ? viewMod.createViewStore(
          options.viewStorage !== undefined ? options.viewStorage : injectedStorage
        )
      : null;
    if (viewEnabled) {
      if (initial.resume?.viewId) {
        viewStore.selectView(initial.resume.viewId);
        uiState.sortKey = initial.resume.sortKey || uiState.sortKey;
        uiState.sortDir = initial.resume.sortDir === 'desc' ? 'desc' : 'asc';
      }
      uiState.viewMenuOpen = false;
      uiState.viewEditor = null;
      uiState.viewEditorError = '';
      uiState.scrollHintDismissed = false;
    }
    let viewCtxInputs = null;
    let viewCtxValue = null;
    let viewWarningsDismissed = false;
    let viewFocusEditorOnRender = false;
    let viewDragFieldId = '';
    let savedViewBodyOverflow = null;
    let viewNameTipEl = null;
    let viewNamePressTimer = null;
    let viewNameSuppressClick = false;
    let viewNameTipFromFocus = false;
    let compareColorSlots = {};
    let compareReturnView = null;
    let compareCtxInputs = null;
    let compareCtxValue = null;
    let savedBodyOverflow = null;
    let panelFocusPending = false;
    let loadError = '';
    let byeCacheDoc = null;
    let byeCacheMap = {};
    let teamSignature = '';
    let lastLeague = '';
    let searchTimer = null;
    let snapshotSig = '';
    const savedLeagueFilters = {};
    const searchDelay = Number.isFinite(options.searchDelay) ? Number(options.searchDelay) : 120;

    function emit() {
      if (typeof options.onStateChange === 'function') {
        const params = centerParamsFor(uiState);
        if (viewEnabled && uiState.scope === SCOPE_ATLAS) {
          params.centerBase = uiState.baseFilter === 'all' ? '' : uiState.baseFilter;
          params.mode = uiState.sharedDraft ? 'draft' : 'season';
          if (uiState.snakeDraftFromUrl || boardPrefsHydratedFor) {
            params.centerBoardN = String(uiState.snakeDraft.teams);
            params.centerBoardS = String(uiState.snakeDraft.slot);
            params.centerBoardRounds = String(uiState.snakeDraft.rounds);
          }
        }
        options.onStateChange(params);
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
      const draftMode = uiState.sharedDraft || isPanelScope(uiState.scope);
      const mode = draftMode ? 'draft' : 'season';
      const modeTabs = [
        { value: 'season', label: '赛季模式', hint: '图鉴球员与基础名单：按当前联盟赛季得分排名' },
        {
          value: 'draft',
          label: '选秀模式',
          hint: '2026 选秀历史参考榜、2026 选秀复盘与 2027 正式快照',
        },
      ]
        .map((tab) => {
          const active = mode === tab.value ? 'true' : 'false';
          return `<button type="button" class="atlas-sub-pill center-mode-tab" data-center-action="mode" data-center-mode="${tab.value}" aria-pressed="${active}" title="${esc(tab.hint)}">${esc(tab.label)}</button>`;
        })
        .join('');
      const views =
        mode === 'draft'
          ? [
              {
                value: SCOPE_BOARD,
                label: '选秀排名',
                hint: '2026 选秀历史参考榜（历史存档）与个人蛇形签位定位',
              },
              {
                value: SCOPE_RECAP,
                label: '选秀复盘',
                hint: '2026 两盟真实选秀记录：精英盟按实际顺位，工资帽盟按实际成交',
              },
              {
                value: SCOPE_RANK,
                label: '2027 正式快照',
                hint: '2027 选秀快照排名：默认前 400，搜索覆盖全库；未录入时显示空态',
              },
            ]
          : [
              { value: SCOPE_ATLAS, label: '图鉴球员', hint: '按当前联盟赛季得分排名的图鉴名录' },
              {
                value: SCOPE_BASE,
                label: '基础名单',
                hint: '已核实身份、资料状态与图鉴排名（仅在图鉴内有效，只读）',
              },
            ];
      if (draftMode && viewEnabled) {
        views[0].label = '历史参考榜';
        views.unshift({ value: SCOPE_ATLAS, label: '图鉴球员', hint: '在同一名单查看选秀顺序' });
      }
      const viewTabs = views
        .filter((tab) => !viewEnabled || ![SCOPE_ATLAS, SCOPE_BASE].includes(tab.value))
        .map((tab) => {
          const active = uiState.scope === tab.value ? 'true' : 'false';
          return `<button type="button" class="atlas-pos-tab center-scope-tab" data-center-action="scope" data-center-scope="${tab.value}" aria-pressed="${active}" title="${esc(tab.hint)}">${esc(tab.label)}</button>`;
        })
        .join('');
      host.innerHTML =
        `<div class="center-mode-tabs" role="group" aria-label="数据中心模式">${modeTabs}</div>` +
        `<div class="center-view-tabs" role="group" aria-label="${draftMode ? '选秀模式年份视图' : '赛季模式视图'}">${viewTabs}</div>`;
    }

    function renderBaseFilters() {
      const host = refs.baseFilters;
      if (!host) return;
      if (viewEnabled && uiState.scope === SCOPE_ATLAS && !baseModel) {
        host.hidden = false;
        const failed = latestBase.status === 'error';
        const choice = el('center-material-choice');
        if (choice) choice.textContent = failed ? ' · 加载失败，展开重试' : '';
        host.innerHTML = failed
          ? '<span role="status">基础资料暂不可用，仍可浏览图鉴球员。</span><button type="button" class="button ghost center-retry" data-center-action="retry-base">重试基础资料</button>'
          : '<span role="status">正在加载资料分类…</span>';
        return;
      }
      if (
        !baseModel ||
        (uiState.scope !== SCOPE_BASE && !(viewEnabled && uiState.scope === SCOPE_ATLAS))
      ) {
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
      const choice = el('center-material-choice');
      if (choice)
        choice.textContent =
          uiState.baseFilter === 'all'
            ? ''
            : ' · ' + (defs.find((x) => x.value === uiState.baseFilter)?.label || '');
      host.innerHTML = defs
        .map((def) => {
          const active = uiState.baseFilter === def.value ? 'true' : 'false';
          return `<button type="button" class="atlas-sub-pill center-base-filter" data-center-action="base-filter" data-center-base-filter="${esc(def.value)}" aria-pressed="${active}">${esc(def.label)} <span>${countFor(def.value)}</span></button>`;
        })
        .join('');
    }

    function renderPosTabs(rows, posCounts) {
      const host = refs.posTabs;
      if (!host) return;
      const order = uiState.scope === SCOPE_ATLAS && !viewEnabled ? POS_ORDER : BASE_POS_ORDER;
      const index = latestModel?.index;
      const allActive = uiState.positions.length === 0 ? 'true' : 'false';
      const buttons = [
        `<button type="button" class="atlas-pos-tab center-pos-tab" data-center-action="pos" data-center-pos="ALL" aria-pressed="${allActive}">全部 <span>${rows.length}</span></button>`,
      ];
      for (const pos of order) {
        const active = uiState.positions.includes(pos) ? 'true' : 'false';
        const label =
          pos === 'D/ST' || pos === 'DST'
            ? '团队防守'
            : String(index?.positions?.[pos]?.label || '');
        const count =
          pos === 'D/ST' && uiState.scope === SCOPE_ATLAS && latestModel?.season === 2026
            ? 32
            : posCounts[pos] || 0;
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

    // ===== WB-07 信息视图辅助函数（仅在 viewEnabled 时执行） =====
    let pendingViewFocusSelector = '';

    function viewTableActive() {
      return viewEnabled && (uiState.scope === SCOPE_ATLAS || uiState.scope === SCOPE_BASE);
    }

    function referenceDisplayAllowed(doc) {
      return Boolean(doc && ['preview', 'ok', 'approved'].includes(doc.state));
    }

    function viewBoardAllowed() {
      if (!viewEnabled) return false;
      const doc = latestReference.status === 'ready' ? latestReference.doc : null;
      return referenceDisplayAllowed(doc);
    }

    let expandedPosition = '';
    function atlasDst() {
      return (
        viewEnabled &&
        uiState.scope === SCOPE_ATLAS &&
        (uiState.positions.includes('D/ST') || uiState.baseFilter === 'dst')
      );
    }
    function singlePosition() {
      if (atlasDst()) return 'DST';
      if (
        uiState.scope === SCOPE_BASE &&
        (uiState.baseFilter === 'dst' ||
          (uiState.positions.length === 1 && uiState.positions[0] === 'D/ST'))
      )
        return 'DST';
      return uiState.positions.length === 1 ? uiState.positions[0] : '';
    }
    function currentViewModel() {
      const view = viewStore.getCurrentView();
      if (view.id === 'breakdown' || view.id === 'specialist') {
        const pos = singlePosition();
        return { ...view, ...viewMod.analysisLayout(view.id, pos, expandedPosition === pos) };
      }
      return !uiState.sharedDraft && uiState.scope === SCOPE_ATLAS && view.id === 'general'
        ? { ...view, cols: ['team', 'sr', 'pts', 'avg', 'bye', 'draftDelta'] }
        : view;
    }

    function currentViewNeedsWeekly() {
      if (atlasDst()) return true;
      if (!viewEnabled || !viewMod || !weeklyMod) return false;
      const view = currentViewModel();
      if (!view || !Array.isArray(view.cols)) return false;
      return view.cols.some((fid) =>
        Boolean(viewMod.FIELD_MAP[fid] && viewMod.FIELD_MAP[fid].weekly)
      );
    }

    function needsDst() {
      if (atlasDst()) return true;
      return (
        viewEnabled &&
        singlePosition() === 'DST' &&
        ['specialist', 'breakdown'].includes(currentViewModel().id)
      );
    }
    function weeklySig() {
      if (!latestModel) return '';
      return [
        latestModel.league || '',
        latestModel.season ?? '',
        latestModel.rulesState || '',
        latestModel.rulesMode || '',
        latestModel.rulesVersion || '',
        needsDst() ? 'dst14' : 'personal',
      ].join('|');
    }

    function weeklyRulesStatus() {
      if (!latestModel) return { status: 'idle', reason: '名录尚未载入' };
      if (latestModel.rulesState === 'ready') return null;
      if (latestModel.rulesState === 'unavailable' || latestModel.rulesState === 'error') {
        return {
          status: 'unavailable',
          reason: '当前联盟计分规则不可用：未计算周分（不套用默认规则），周字段显示 —',
        };
      }
      return {
        status: 'loading',
        reason: '正在读取当前联盟计分规则，周分尚未加载（周字段暂显 —）…',
      };
    }

    function weeklyDocUsable() {
      return Boolean(
        latestWeekly.status === 'ready' && latestWeekly.doc && latestWeekly.doc.ok !== false
      );
    }

    function ensureWeeklyLoaded() {
      if (!currentViewNeedsWeekly() || !latestModel) return;
      const sig = weeklySig();
      const pre = weeklyRulesStatus();
      if (pre) {
        if (latestWeekly.status !== pre.status || latestWeekly.sig !== sig) {
          weeklyToken += 1;
          latestWeekly = {
            status: pre.status,
            doc: null,
            error: null,
            reason: pre.reason,
            sig,
            key: '',
          };
        }
        return;
      }
      if (latestWeekly.sig === sig && ['loading', 'ready', 'error'].includes(latestWeekly.status)) {
        return;
      }
      if (typeof options.weeklyLoader !== 'function') {
        latestWeekly = {
          status: 'unavailable',
          doc: null,
          error: null,
          reason: '周分加载器未接入（未配置批量周分数据源），周字段显示 —',
          sig,
          key: '',
        };
        return;
      }
      const token = ++weeklyToken;
      const league = latestModel.league;
      latestWeekly = { status: 'loading', doc: null, error: null, reason: '', sig, key: '' };
      let promise;
      try {
        promise = Promise.resolve(
          options.weeklyLoader({
            dst: needsDst(),
            league,
            season: latestModel.season,
            rulesState: latestModel.rulesState,
            rulesMode: latestModel.rulesMode,
            rulesVersion: latestModel.rulesVersion || '',
            rulesSource: latestModel.rulesSource || '',
            leagueName: latestModel.leagueName,
            weeksReg: latestModel.weeksReg,
          })
        );
      } catch (err) {
        promise = Promise.reject(err);
      }
      promise.then(
        (res) => {
          if (token !== weeklyToken) return;
          if (!latestModel || latestModel.league !== league) return;
          const doc = res && Object.prototype.hasOwnProperty.call(res, 'doc') ? res.doc : res;
          const key = res && res.key ? String(res.key) : '';
          const errMsg = res && res.error ? String(res.error) : '';
          if (!doc) {
            latestWeekly = {
              status: 'error',
              doc: null,
              error: new Error(errMsg || '周分文档为空'),
              reason: errMsg || '周分文档为空',
              sig,
              key,
            };
          } else if (doc.ok === false) {
            latestWeekly = {
              status: 'ready',
              doc,
              error: null,
              reason: doc.reason || '周分文档未计算',
              sig,
              key,
            };
          } else {
            latestWeekly = { status: 'ready', doc, error: null, reason: '', sig, key };
          }
          render();
        },
        (err) => {
          if (token !== weeklyToken) return;
          if (!latestModel || latestModel.league !== league) return;
          latestWeekly = {
            status: 'error',
            doc: null,
            error: err || new Error('周分加载失败'),
            reason: String(err?.message || err || '周分加载失败'),
            sig,
            key: '',
          };
          render();
        }
      );
    }

    function weeklyOptionsForRow(row) {
      if (!currentViewNeedsWeekly()) return null;
      const doc = latestWeekly.status === 'ready' ? latestWeekly.doc : null;
      const usable = Boolean(doc && doc.ok !== false);
      const teamRecord = usable && needsDst() ? doc.dst?.[row.espnId] : null;
      const record =
        teamRecord && teamRecord.team === row.team
          ? teamRecord
          : usable && weeklyMod
            ? weeklyMod.findRecord(doc, row)
            : null;
      return {
        status: latestWeekly.status,
        doc,
        record,
        reason: latestWeekly.reason || (doc && doc.ok === false ? doc.reason : ''),
      };
    }

    function isViewFieldSortable(fieldId) {
      if (viewMod && typeof viewMod.isFieldSortable === 'function') {
        return viewMod.isFieldSortable(fieldId, viewBoardAllowed());
      }
      return !viewMod.isFieldBlocked(fieldId, viewBoardAllowed());
    }

    function viewFieldIdForSortKey(sortKey) {
      const f = viewMod.FIELDS.find((item) => item.sortKey === sortKey);
      return f ? f.id : null;
    }

    function activeViewSortKeys() {
      if (!viewEnabled) return sortableKeysForScope(uiState.scope);
      if (isPanelScope(uiState.scope) && uiState.scope !== SCOPE_BOARD) {
        return sortableKeysForScope(uiState.scope);
      }
      const fixed =
        uiState.scope === SCOPE_BOARD
          ? currentViewModel().id === viewMod.DEFAULT_VIEW_ID
            ? ['rank', 'total']
            : ['rank']
          : ['rank', 'name', 'pos'];
      const dynKeys = currentViewModel()
        .cols.filter((fid) => isViewFieldSortable(fid))
        .map((fid) => viewMod.FIELD_MAP[fid].sortKey);
      return [...new Set([...fixed, ...dynKeys])];
    }

    function defaultViewSortForScope(scope) {
      if (scope === SCOPE_BOARD) return BOARD_DEFAULT_SORT;
      if (scope === SCOPE_BASE) return BASE_DEFAULT_SORT;
      return DEFAULT_SORT;
    }

    function defaultDirForViewKey(key) {
      const fid = viewFieldIdForSortKey(key);
      if (fid) return viewMod.FIELD_MAP[fid].defaultDir;
      return 'asc';
    }

    function reconcileViewSort() {
      if (
        !viewEnabled ||
        (uiState.scope !== SCOPE_ATLAS &&
          uiState.scope !== SCOPE_BASE &&
          uiState.scope !== SCOPE_BOARD)
      ) {
        return;
      }
      const next = viewMod.resolveSortAfterViewChange({
        scope: uiState.scope,
        prevSortKey: uiState.sortKey,
        prevSortDir: uiState.sortDir,
        visibleSortKeys: activeViewSortKeys(),
        defaultSort: defaultViewSortForScope(uiState.scope),
      });
      uiState.sortKey = next.key;
      uiState.sortDir = next.dir;
    }

    function getViewProfilesContext() {
      if (!viewEnabled || !compareMod) return null;
      const boardAllowed = viewBoardAllowed();
      const inputs = [
        latestModel,
        baseModel,
        latestReference.doc,
        latestReference.status,
        boardAllowed,
        uiState.boardRange,
        byeCacheMap,
        uiState.snakeDraft,
        latestModel ? latestModel.league : '',
      ];
      if (
        viewCtxInputs &&
        viewCtxValue &&
        inputs.length === viewCtxInputs.length &&
        inputs.every((v, i) => v === viewCtxInputs[i])
      ) {
        return viewCtxValue;
      }
      const atlasRows = latestModel && Array.isArray(latestModel.rows) ? latestModel.rows : [];
      const baseRows = baseModel && Array.isArray(baseModel.rows) ? baseModel.rows : [];
      const atlasByEspn = {};
      for (const row of atlasRows) if (row && row.espnId) atlasByEspn[String(row.espnId)] = row;
      const baseByEspn = {};
      for (const row of baseRows) {
        if (row && row.espnId && !baseByEspn[String(row.espnId)]) {
          baseByEspn[String(row.espnId)] = row;
        }
      }
      const boardRows =
        boardAllowed && boardMod && latestReference.doc
          ? boardMod.enrichRows(latestReference.doc, {
              atlasByEspn,
              baseByEspn,
              byeMap: byeCacheMap,
            })
          : [];
      viewCtxInputs = inputs;
      viewCtxValue = compareMod.buildCompareContext({
        atlasRows,
        baseRows,
        boardRows,
        boardAllowed,
        recapEvents: [],
        byeMap: byeCacheMap,
        rangeLimit: uiState.boardRange,
        snake: uiState.snakeDraft,
        meta: {
          league: latestModel ? latestModel.league : '',
          season: (latestModel && latestModel.season) || viewMod.SEASON,
        },
      });
      return viewCtxValue;
    }

    function viewProfileForRow(row) {
      if (row.dstTeam) return { ...row, seasonPosRank: row.rank, boardK: null };
      const ctx = getViewProfilesContext();
      const canonical = canonicalCompareKeyOf(row);
      const p = ctx && canonical ? ctx.profilesByKey[canonical] : null;
      if (p) {
        if (p.seasonPosRank == null && row.posRank != null) {
          return { ...p, seasonPosRank: row.posRank };
        }
        return p;
      }
      return {
        team: row.team || row.currentTeam || '',
        pos: row.pos || row.position || '',
        positions: row.eligiblePositions || [row.pos || row.position].filter(Boolean),
        bye: row.bye != null ? row.bye : null,
        total: row.total != null ? row.total : null,
        games: row.games != null ? row.games : null,
        seasonPosRank: row.posRank != null ? row.posRank : null,
        boardK: Number.isInteger(row.displayRank) ? row.displayRank : null,
        boardPosRanks: null,
      };
    }

    function computeViewField(fieldId, row) {
      const field = viewMod.FIELD_MAP[fieldId];
      const opts = {
        boardAllowed: viewBoardAllowed(),
        snake: uiState.snakeDraft,
      };
      if (field && field.weekly) opts.weekly = weeklyOptionsForRow(row);
      return viewMod.computeField(fieldId, viewProfileForRow(row), opts);
    }

    function dynamicCellsForRow(row) {
      return currentViewModel()
        .cols.map((fid) => viewMod.renderFieldCellHtml(fid, computeViewField(fid, row)))
        .join('');
    }

    function sortViewMainRows(rows) {
      if (uiState.sharedDraft && uiState.sortKey === 'rank') {
        const dir = uiState.sortDir === 'desc' ? -1 : 1;
        return rows.slice().sort((a, b) => {
          if (a.rank == null || b.rank == null)
            return Number(a.rank == null) - Number(b.rank == null);
          return dir * (a.rank - b.rank);
        });
      }
      if (
        uiState.sortKey === 'rank' &&
        !uiState.sharedDraft &&
        uiState.scope === SCOPE_ATLAS &&
        viewBoardAllowed()
      ) {
        const ranks = new Map(
          (latestReference.doc.rows || []).map((r) => [String(r.espnId), r.displayRank])
        );
        const sign = uiState.sortDir === 'desc' ? -1 : 1;
        return rows.slice().sort((a, b) => {
          if (a.rank == null || b.rank == null)
            return Number(a.rank == null) - Number(b.rank == null) || idCompare(a, b);
          return (
            sign * (a.rank - b.rank) ||
            (ranks.get(String(a.espnId)) ?? Infinity) - (ranks.get(String(b.espnId)) ?? Infinity) ||
            idCompare(a, b)
          );
        });
      }
      if (uiState.sortKey === 'rank' || uiState.sortKey === 'name' || uiState.sortKey === 'pos') {
        return sortCenterRows(rows, { key: uiState.sortKey, dir: uiState.sortDir });
      }
      const fid = viewFieldIdForSortKey(uiState.sortKey);
      if (!fid) return sortCenterRows(rows, { key: 'rank', dir: uiState.sortDir });
      const field = viewMod.FIELD_MAP[fid];
      const opts = { boardAllowed: viewBoardAllowed(), snake: uiState.snakeDraft };
      return viewMod.sortRowsByViewField(
        rows,
        fid,
        { dir: uiState.sortDir },
        (row) => {
          if (field && field.weekly) {
            const profile = viewProfileForRow(row);
            return {
              ...profile,
              name: row.name || profile.name || '',
              weeklyOption: weeklyOptionsForRow(row),
            };
          }
          return viewProfileForRow(row);
        },
        opts
      );
    }

    function fixedViewThHtml(col) {
      return (
        `<th scope="col" class="${col.className}" id="center-th-${col.key}" aria-sort="none">` +
        `<button type="button" class="center-sort" data-center-action="sort" data-center-sort-btn="${col.key}" aria-label="按${esc(col.label)}排序">` +
        `<span class="sort-full">${esc(col.label)}</span><span class="sort-short" aria-hidden="true">${esc(col.short)}</span>` +
        `<span class="center-arrow" id="center-arrow-${col.key}" aria-hidden="true">↕</span>` +
        '</button></th>'
      );
    }

    function dynamicViewThHtml(field, sortable) {
      if (field.id === 'sr') field = { ...field, label: '位置排名' };
      if (field.id === 'pts' && currentViewModel().id === 'general')
        field = { ...field, label: '总得分' };
      const reason =
        field.id === 'draftDelta'
          ? '选秀排名 − W13 ADP，缺少已授权数据'
          : '依赖历史参考榜：当前参考榜未开放或未授权（G2/G3 门禁），已禁用该字段排序';
      const gateAttr = field.requiresBoard ? ' data-board-gated="1"' : '';
      if (field.spark) {
        return (
          `<th scope="col" class="c-field c-field-${field.id} is-graphic" id="center-th-${field.sortKey}" data-field-col="${field.id}" data-graphic-col="1" aria-sort="none">` +
          `<span class="center-th-graphic"><span class="sort-full">${esc(field.label)}</span><span class="sort-short" aria-hidden="true">${esc(field.short)}</span><span class="center-arrow" aria-hidden="true">◌</span></span>` +
          '</th>'
        );
      }
      if (!sortable) {
        return (
          `<th scope="col" class="c-field c-field-${field.id} is-gated" id="center-th-${field.sortKey}" data-field-col="${field.id}" aria-sort="none"${gateAttr}>` +
          `<button type="button" class="center-sort" data-center-action="sort" data-center-sort-btn="${field.sortKey}" data-field-sort="${field.id}" disabled title="${esc(reason)}">` +
          `<span class="sort-full">${esc(field.label)}</span><span class="sort-short" aria-hidden="true">${esc(field.short)}</span>` +
          `<span class="center-arrow" id="center-arrow-${field.sortKey}" aria-hidden="true">⊘</span>` +
          '</button></th>'
        );
      }
      return (
        `<th scope="col" class="c-field c-field-${field.id}" id="center-th-${field.sortKey}" data-field-col="${field.id}" aria-sort="none"${gateAttr}>` +
        `<button type="button" class="center-sort" data-center-action="sort" data-center-sort-btn="${field.sortKey}" data-field-sort="${field.id}" aria-label="按${esc(field.label)}排序">` +
        `<span class="sort-full">${esc(field.label)}</span><span class="sort-short" aria-hidden="true">${esc(field.short)}</span>` +
        `<span class="center-arrow" id="center-arrow-${field.sortKey}" aria-hidden="true">↕</span>` +
        '</button></th>'
      );
    }

    function viewHeadMarkup(scope) {
      const fixedCols = scope === SCOPE_BASE ? BASE_COLUMNS.slice(0, 3) : COLUMNS.slice(0, 3);
      const fixedHtml = fixedCols
        .map((col) =>
          fixedViewThHtml(
            uiState.sharedDraft && col.key === 'rank'
              ? { ...col, label: '选秀排名', short: '选秀' }
              : col
          )
        )
        .join('');
      const dynHtml = currentViewModel()
        .cols.map((fid) => {
          const f = viewMod.FIELD_MAP[fid];
          return f ? dynamicViewThHtml(f, isViewFieldSortable(fid)) : '';
        })
        .join('');
      return fixedHtml + dynHtml;
    }

    function viewContextText() {
      const leagueName = latestModel?.leagueName || latestModel?.league || '未知';
      const seasonNum =
        latestModel && Number.isFinite(Number(latestModel.season)) && Number(latestModel.season)
          ? Number(latestModel.season)
          : viewMod.SEASON;
      const cutoff =
        latestModel && Array.isArray(latestModel.weeksReg) && latestModel.weeksReg.length
          ? weeksLabel(latestModel.weeksReg)
          : '未知';
      const base = `联盟：${leagueName} · 赛季：${seasonNum} · 数据截至：${atlasDst() ? 'W1–W14' : cutoff}`;
      if (currentViewNeedsWeekly()) {
        const doc = weeklyDocUsable() ? latestWeekly.doc : null;
        const view = currentViewModel();
        const settled = doc && Array.isArray(doc.settledWeeks) ? doc.settledWeeks : null;
        const cutoffLabel = atlasDst()
          ? 'W1–W14 · D/ST'
          : settled && settled.length
            ? weeksLabel(settled)
            : cutoff;
        const source =
          doc && doc.ok !== false
            ? doc.sourceLabel || 'Atlas 逐周分片 × 当前联盟计分规则'
            : 'Atlas 逐周分片 × 当前联盟计分规则';
        const reason = !doc && latestWeekly.reason ? ` · 待就绪：${latestWeekly.reason}` : '';
        return `${view?.name || '周分视图'} · ${base} · 统计截止：${cutoffLabel} · 来源：${source}${reason}`;
      }
      return base + (viewBoardAllowed() ? '' : ' · 参考榜未授权（榜单字段显 —）');
    }

    const NAME_TIP_SELECTOR = '.center-player-link, .center-player-static, .center-board-name-btn';

    function setNodeClassFlag(node, name, on) {
      if (!node || !node.classList) return;
      if (on) {
        if (typeof node.classList.add === 'function') node.classList.add(name);
      } else if (typeof node.classList.remove === 'function') {
        node.classList.remove(name);
      }
    }

    function activeTableViewWraps() {
      const wraps = [];
      if (uiState.scope === SCOPE_BOARD) {
        const boardWrap =
          typeof rootEl.querySelector === 'function'
            ? rootEl.querySelector('.center-board-wrap')
            : null;
        if (boardWrap) wraps.push(boardWrap);
      } else if (viewTableActive() && refs.tableWrap) {
        wraps.push(refs.tableWrap);
      }
      return wraps;
    }

    function updateViewScrollIndicators() {
      if (!viewEnabled) return;
      let anyScrollable = false;
      for (const wrap of activeTableViewWraps()) {
        const sw = Number(wrap.scrollWidth) || 0;
        const cw = Number(wrap.clientWidth) || 0;
        const sl = Number(wrap.scrollLeft) || 0;
        const scrollable = sw > cw + 1;
        if (scrollable) anyScrollable = true;
        setNodeClassFlag(wrap, 'is-h-scrollable', scrollable);
        setNodeClassFlag(wrap, 'can-scroll-left', scrollable && sl > 2);
        setNodeClassFlag(wrap, 'can-scroll-right', scrollable && sl + cw < sw - 2);
        if (!wrap.__jfflTableViewScrollBound && typeof wrap.addEventListener === 'function') {
          wrap.__jfflTableViewScrollBound = true;
          wrap.addEventListener('scroll', onTableViewScroll, { passive: true });
        }
      }
      if (refs.scrollHint) {
        refs.scrollHint.hidden = !(anyScrollable && !uiState.scrollHintDismissed);
      }
    }

    function onTableViewScroll(event) {
      const wrap = event && event.currentTarget;
      if (wrap && Number(wrap.scrollLeft) > 8) uiState.scrollHintDismissed = true;
      if (!viewNameTipFromFocus) hideViewNameTip();
      updateViewScrollIndicators();
    }

    function onTableViewportResize() {
      hideViewNameTip();
      updateViewScrollIndicators();
    }

    function isNameTruncated(node) {
      if (!node || typeof node.getBoundingClientRect !== 'function') return false;
      const sw = Number(node.scrollWidth);
      const cw = Number(node.clientWidth);
      return Number.isFinite(sw) && Number.isFinite(cw) && sw > cw + 1;
    }

    function hideViewNameTip() {
      if (viewNamePressTimer) {
        clearTimeout(viewNamePressTimer);
        viewNamePressTimer = null;
      }
      viewNameTipFromFocus = false;
      if (viewNameTipEl) {
        viewNameTipEl.hidden = true;
        viewNameTipEl.textContent = '';
      }
    }

    function showViewNameTip(target) {
      if (!isNameTruncated(target)) return;
      const text = String(target.textContent || '').trim();
      if (!text) return;
      if (!viewNameTipEl && typeof doc.createElement === 'function') {
        const tip = doc.createElement('div');
        tip.id = 'center-name-tip';
        tip.className = 'center-name-tip';
        tip.setAttribute('role', 'tooltip');
        tip.hidden = true;
        if (doc.body && typeof doc.body.appendChild === 'function') doc.body.appendChild(tip);
        viewNameTipEl = tip;
      }
      if (!viewNameTipEl) return;
      viewNameTipEl.textContent = text;
      viewNameTipEl.hidden = false;
      const rect = target.getBoundingClientRect();
      const vw = Number(root.innerWidth) || 0;
      const maxWidth = Math.min(260, vw ? vw - 16 : 260);
      let left = rect.left;
      if (vw) left = Math.max(8, Math.min(left, vw - maxWidth - 8));
      viewNameTipEl.style.left = `${Math.round(left)}px`;
      viewNameTipEl.style.top = `${Math.round(rect.bottom + 6)}px`;
      viewNameTipEl.style.maxWidth = `${Math.round(maxWidth)}px`;
    }

    function cancelViewNamePress() {
      if (viewNamePressTimer) {
        clearTimeout(viewNamePressTimer);
        viewNamePressTimer = null;
      }
    }

    function onViewNamePointerDown(event) {
      if (!viewEnabled) return;
      const target = event && event.target;
      if (!target || typeof target.closest !== 'function') return;
      const node = target.closest(NAME_TIP_SELECTOR);
      if (!node || !isNameTruncated(node)) return;
      cancelViewNamePress();
      viewNamePressTimer = setTimeout(() => {
        viewNamePressTimer = null;
        viewNameSuppressClick = true;
        viewNameTipFromFocus = false;
        showViewNameTip(node);
        setTimeout(() => {
          viewNameSuppressClick = false;
        }, 700);
      }, 450);
    }

    function onViewNameFocusIn(event) {
      if (!viewEnabled) return;
      const target = event && event.target;
      if (!target || typeof target.closest !== 'function') return;
      const node = target.closest(NAME_TIP_SELECTOR);
      if (node) {
        viewNameTipFromFocus = true;
        showViewNameTip(node);
      }
    }

    function onViewNameFocusOut() {
      if (viewEnabled) hideViewNameTip();
    }

    function onViewNameLongPressClick(event) {
      if (!viewNameSuppressClick) return;
      viewNameSuppressClick = false;
      if (event && typeof event.preventDefault === 'function') event.preventDefault();
      if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
    }

    function lockViewBodyOverflow() {
      if (savedViewBodyOverflow === null && doc.body && doc.body.style) {
        savedViewBodyOverflow = doc.body.style.overflow || '';
        doc.body.style.overflow = 'hidden';
      }
    }

    function restoreViewBodyOverflow() {
      if (savedViewBodyOverflow !== null && doc.body && doc.body.style) {
        doc.body.style.overflow = savedViewBodyOverflow;
        savedViewBodyOverflow = null;
      }
    }

    function focusViewTrigger() {
      const trigger = doc.getElementById('center-view-trigger');
      if (trigger && typeof trigger.focus === 'function') {
        trigger.focus({ preventScroll: true });
      }
    }

    function renderViewUi() {
      if (!viewEnabled) return;
      const menuScopeAllowed =
        uiState.scope === SCOPE_ATLAS ||
        uiState.scope === SCOPE_BASE ||
        uiState.scope === SCOPE_BOARD;
      if (!menuScopeAllowed) {
        if (uiState.viewMenuOpen) uiState.viewMenuOpen = false;
        if (uiState.viewEditor) closeViewEditor(false);
        if (refs.viewMenu) {
          refs.viewMenu.hidden = true;
          refs.viewMenu.innerHTML = '';
        }
        return;
      }
      if (refs.viewMenu) refs.viewMenu.hidden = false;
      const currentId = viewStore.getCurrentId();
      const defaultId = viewStore.getDefaultId();
      const menuOpen = Boolean(uiState.viewMenuOpen);
      const noticeParts = [];
      const storeNotice = viewStore.getNotice();
      if (storeNotice) noticeParts.push(storeNotice);
      if (!viewWarningsDismissed) {
        for (const w of viewStore.getWarnings()) {
          if (!noticeParts.includes(w)) noticeParts.push(w);
        }
      }
      if (refs.viewMenu) {
        const menuHtml = viewMod.renderViewMenuHtml({
          views: viewStore.listViews(),
          currentId,
          defaultId,
          open: menuOpen,
          contextText: viewContextText(),
          notice: menuOpen ? noticeParts.join(' ') : '',
        });
        const barHtml =
          !menuOpen && noticeParts.length
            ? `<div class="center-view-notice-bar" data-view-notice-bar="1"><span>${esc(noticeParts.join(' '))}</span><button type="button" class="center-view-notice-close" data-center-action="view-dismiss-notice" aria-label="关闭视图提示">×</button></div>`
            : '';
        refs.viewMenu.innerHTML = menuHtml + barHtml;
      }
      if (!refs.viewEditor) return;
      if (!uiState.viewEditor) {
        if (!refs.viewEditor.hidden || refs.viewEditor.innerHTML) {
          refs.viewEditor.hidden = true;
          refs.viewEditor.innerHTML = '';
          restoreViewBodyOverflow();
        }
        return;
      }
      refs.viewEditor.hidden = false;
      refs.viewEditor.innerHTML = viewMod.renderEditorHtml({
        draft: uiState.viewEditor,
        boardAllowed: viewBoardAllowed(),
        error: uiState.viewEditorError,
      });
      lockViewBodyOverflow();
      if (viewFocusEditorOnRender) {
        viewFocusEditorOnRender = false;
        const nameInput = doc.getElementById('center-view-name');
        if (nameInput && typeof nameInput.focus === 'function') {
          nameInput.focus({ preventScroll: true });
        }
      } else if (pendingViewFocusSelector) {
        const selector = pendingViewFocusSelector;
        pendingViewFocusSelector = '';
        if (typeof refs.viewEditor.querySelector === 'function') {
          const target = refs.viewEditor.querySelector(selector);
          if (target && typeof target.focus === 'function') target.focus({ preventScroll: true });
        }
      }
      pendingViewFocusSelector = '';
    }

    function openViewEditor(draft) {
      uiState.viewEditor = draft;
      uiState.viewEditorError = '';
      uiState.viewMenuOpen = false;
      viewFocusEditorOnRender = true;
      pendingViewFocusSelector = '';
      renderViewUi();
    }

    function closeViewEditor(restoreFocus = true) {
      uiState.viewEditor = null;
      uiState.viewEditorError = '';
      restoreViewBodyOverflow();
      renderViewUi();
      if (restoreFocus) focusViewTrigger();
    }

    function saveScrollPosition() {
      const y = Number(root.scrollY);
      let x = null;
      const wrap = activeTableViewWraps()[0] || (viewTableActive() ? refs.tableWrap : null);
      if (wrap && Number.isFinite(Number(wrap.scrollLeft))) x = Number(wrap.scrollLeft);
      return { y: Number.isFinite(y) ? y : 0, x };
    }

    function restoreScrollPosition(pos) {
      const y = typeof pos === 'number' ? pos : pos && pos.y;
      const x = pos && typeof pos === 'object' ? pos.x : null;
      if (Number.isFinite(y) && typeof root.scrollTo === 'function') root.scrollTo(0, y);
      if (x !== null) {
        const wrap = activeTableViewWraps()[0] || (viewTableActive() ? refs.tableWrap : null);
        if (wrap) {
          wrap.scrollLeft = x;
          updateViewScrollIndicators();
        }
      }
    }

    // ===== WB-08 周分状态、周表明细弹窗 =====

    function weeklyCaptionHtml() {
      const doc = latestWeekly.doc;
      if (!doc || doc.ok === false) return '';
      const view = currentViewModel();
      const leagueName = latestModel?.leagueName || latestModel?.league || '未知';
      const seasonNum = latestModel?.season || viewMod.SEASON;
      const settled = Array.isArray(doc.settledWeeks) ? doc.settledWeeks : [];
      const cutoff = settled.length ? weeksLabel(settled) : '未知';
      const rulesSource = doc.rulesSource ? `（规则来源：${doc.rulesSource}）` : '';
      return (
        `<p class="center-weekly-caption" data-weekly-caption="1">` +
        `${esc(view?.name || '周分视图')} · 联盟：${esc(leagueName)} · ${esc(String(seasonNum))} 赛季 · ` +
        `统计截止：${esc(cutoff)}（已结算 ${settled.length} 周）· 来源：${esc(doc.sourceLabel || 'Atlas 逐周分片 × 当前联盟计分规则')}${esc(rulesSource)}` +
        '</p>'
      );
    }

    function renderWeeklyStatus() {
      const host = refs.weeklyStatus;
      if (!host) return;
      const needed = Boolean(viewEnabled && currentViewNeedsWeekly() && viewTableActive());
      if (!needed) {
        if (!host.hidden || host.innerHTML) {
          host.hidden = true;
          host.innerHTML = '';
        }
        return;
      }
      host.hidden = false;
      const status = latestWeekly.status;
      const doc = latestWeekly.doc;
      let html = '';
      if (status === 'ready' && doc && doc.ok !== false) {
        html = needsDst()
          ? '<p class="center-weekly-caption">' +
            (doc.dst
              ? 'ESPN 2026 · W1–W14 静态快照（不随周报更新） · 32 队各 13 场 · 按当前联盟重算 · 破坏传球仅计抄截，负档位计入扣分'
              : 'D/ST 记录或规则不完整，暂无分项') +
            '</p>'
          : weeklyCaptionHtml();
        const id = currentViewModel().id;
        const notes = {
          value:
            '同位置当季得分比较 · VORP 按 ' +
            uiState.snakeDraft.teams +
            ' 队、每队 RB/WR/LB/DB 各 2 人，其他 1 人。第 ' +
            uiState.snakeDraft.slot +
            ' 顺位 · 选秀设置可调整。W13 ADP 为历史快照，未授权榜单的签位显示 —',
          health:
            '按当前球队已赛场次计算出勤，扣除轮空。未出场 0–1 场为低、2–4 场为中、5 场以上为高。非伤病预测，转队可能影响分母。W13 状态仅供回看。',
          schedule:
            '2026 同位置每场合计允许分 · 1 最易，32 最难。绿色 1–8，红色 25–32，灰色轮空或无评级。选周次查看主客场 · 开局 W1–4，季后赛 W15–17',
        };
        if (notes[id]) html += '<div class="analysis-key">' + esc(notes[id]) + '</div>';
        if (id === 'breakdown' || id === 'specialist') {
          const pos = singlePosition();
          html += viewMod.analysisCaption(id, pos, pos === expandedPosition);
        }
        const anomalies =
          (Number(doc.totals?.conflictEntries) || 0) + (Number(doc.totals?.duplicateEntries) || 0);
        if (anomalies > 0) {
          html += `<p class="center-weekly-note is-warn" data-weekly-note="1">周分去重：同周重复记录 ${esc(String(doc.totals.duplicateEntries || 0))} 条已去重，冲突记录 ${esc(String(doc.totals.conflictEntries || 0))} 条已隔离（不重复累加、不计入统计）。</p>`;
        }
      } else if (status === 'ready' && doc && doc.ok === false) {
        html = `<p class="center-weekly-note is-error" data-weekly-note="1">周分未计算：${esc(doc.reason || '无可靠计分规则')}（周字段显示 —，不套用默认规则）</p>`;
      } else if (status === 'error') {
        html =
          `<p class="center-weekly-note is-error" data-weekly-note="1">周分数据加载失败：${esc(latestWeekly.reason || '未知错误')}（周字段显示 —，不估算、不反推）` +
          '<button type="button" class="button ghost center-weekly-retry" data-center-action="weekly-retry">重试加载周分</button></p>';
      } else if (status === 'loading') {
        html =
          '<p class="center-weekly-note" data-weekly-note="1">正在按需加载 2026 周分数据（Atlas 8 个位置分片 × 当前联盟规则，仅首次进入周视图时请求）…</p>';
      } else {
        html = `<p class="center-weekly-note is-error" data-weekly-note="1">${esc(latestWeekly.reason || '周分数据尚未就绪，周字段显示 —')}</p>`;
      }
      host.innerHTML = html;
    }

    function lockWeekDialogBody() {
      if (!doc.body || !doc.body.style) return;
      if (weekDialogSavedBodyOverflow === null) {
        weekDialogSavedBodyOverflow = doc.body.style.overflow || '';
      }
      doc.body.style.overflow = 'hidden';
    }

    function releaseWeekDialogBodyLock() {
      if (weekDialogSavedBodyOverflow !== null && doc.body && doc.body.style) {
        doc.body.style.overflow = weekDialogSavedBodyOverflow;
        weekDialogSavedBodyOverflow = null;
      }
    }

    function weekDialogSourceLine() {
      const doc = latestWeekly.doc;
      const leagueName = latestModel?.leagueName || latestModel?.league || '';
      const base = `Atlas 逐周分片 × ${leagueName || '当前联盟'}计分规则`;
      return doc && doc.rulesSource ? `${base}（规则来源：${doc.rulesSource}）` : base;
    }

    function renderWeekDialog() {
      const host = refs.weekDialog;
      if (!host) return;
      if (!uiState.weekDialog || !weeklyMod || !weeklyDocUsable()) {
        if (!host.hidden || host.innerHTML) {
          host.hidden = true;
          host.innerHTML = '';
        }
        releaseWeekDialogBodyLock();
        return;
      }
      const doc = latestWeekly.doc;
      const record = doc.byKey ? doc.byKey[uiState.weekDialog.key] : null;
      if (!record) {
        uiState.weekDialog = null;
        host.hidden = true;
        host.innerHTML = '';
        releaseWeekDialogBodyLock();
        return;
      }
      const body = weeklyMod.renderWeekDialogHtml(record, {
        zoom: uiState.weekDialog.zoom,
        season: latestModel?.season || viewMod.SEASON,
        docSeason: doc.season,
        sourceLine: weekDialogSourceLine(),
        settledWeeks: doc.settledWeeks || [],
      });
      host.hidden = false;
      host.innerHTML = body;
      lockWeekDialogBody();
      const focusSel = pendingWeekFocusSelector || '[data-center-action="weekly-close"]';
      pendingWeekFocusSelector = '';
      if (typeof host.querySelector === 'function') {
        const target =
          host.querySelector(focusSel) || host.querySelector('[data-center-action="weekly-close"]');
        if (target && typeof target.focus === 'function') target.focus({ preventScroll: true });
      }
    }

    function openWeekDialog(key) {
      if (!weeklyMod || !refs.weekDialog || !weeklyDocUsable()) return;
      const doc = latestWeekly.doc;
      const record = doc.byKey ? doc.byKey[String(key || '')] : null;
      if (!record) return;
      const pos = saveScrollPosition();
      uiState.weekDialog = {
        key: record.key,
        zoom: 1,
        scroll: pos,
        returnFocusKey: record.key,
      };
      pendingWeekFocusSelector = '';
      renderWeekDialog();
    }

    function closeWeekDialog(restoreFocus = true, skipScroll = false) {
      const dlg = uiState.weekDialog;
      if (!dlg) {
        releaseWeekDialogBodyLock();
        return;
      }
      uiState.weekDialog = null;
      pendingWeekFocusSelector = '';
      releaseWeekDialogBodyLock();
      if (refs.weekDialog) {
        refs.weekDialog.hidden = true;
        refs.weekDialog.innerHTML = '';
      }
      if (skipScroll) return;
      restoreScrollPosition(dlg.scroll);
      if (restoreFocus && rootEl && typeof rootEl.querySelector === 'function') {
        const safeKey = String(dlg.returnFocusKey || '').replace(/["\\]/g, '');
        const trigger = rootEl.querySelector(
          `[data-center-action="weekly-open"][data-center-player-key="${safeKey}"]`
        );
        if (trigger && typeof trigger.focus === 'function') {
          trigger.focus({ preventScroll: true });
        }
      }
    }

    function handleWeekClick(action, hit) {
      if (action === 'weekly-open') {
        openWeekDialog(String(hit.getAttribute('data-center-player-key') || ''));
        return true;
      }
      if (action === 'weekly-close' || action === 'weekly-backdrop') {
        closeWeekDialog(true);
        return true;
      }
      if (
        action === 'weekly-zoom-in' ||
        action === 'weekly-zoom-out' ||
        action === 'weekly-zoom-reset'
      ) {
        if (!uiState.weekDialog) return true;
        const steps = [1, 1.5, 2, 2.5];
        const cur = steps.includes(uiState.weekDialog.zoom) ? uiState.weekDialog.zoom : 1;
        const idx = steps.indexOf(cur);
        const next =
          action === 'weekly-zoom-in'
            ? steps[Math.min(steps.length - 1, idx + 1)]
            : action === 'weekly-zoom-out'
              ? steps[Math.max(0, idx - 1)]
              : 1;
        let prevLeft = 0;
        const oldScroll =
          refs.weekDialog && typeof refs.weekDialog.querySelector === 'function'
            ? refs.weekDialog.querySelector('[data-week-chart-scroll="1"]')
            : null;
        if (oldScroll && Number.isFinite(Number(oldScroll.scrollLeft))) {
          prevLeft = Number(oldScroll.scrollLeft);
        }
        uiState.weekDialog.zoom = next;
        pendingWeekFocusSelector =
          (action === 'weekly-zoom-in' && next >= 2.5) ||
          (action === 'weekly-zoom-out' && next <= 1)
            ? '[data-center-action="weekly-zoom-reset"]'
            : `[data-center-action="${action}"]`;
        renderWeekDialog();
        const newScroll =
          refs.weekDialog && typeof refs.weekDialog.querySelector === 'function'
            ? refs.weekDialog.querySelector('[data-week-chart-scroll="1"]')
            : null;
        if (newScroll && prevLeft > 0) {
          try {
            newScroll.scrollLeft = prevLeft;
          } catch (_err) {
            // 忽略测试桩只读 scrollLeft
          }
        }
        return true;
      }
      if (action === 'weekly-retry') {
        weeklyToken += 1;
        latestWeekly = { status: 'idle', doc: null, error: null, reason: '', sig: '', key: '' };
        render();
        return true;
      }
      return false;
    }

    function afterActiveViewChanged(emitParams = true) {
      reconcileViewSort();
      uiState.viewMenuOpen = false;
      uiState.scrollHintDismissed = false;
      if (emitParams) emit();
      render();
    }

    function selectViewById(id) {
      const view = viewStore.selectView(id);
      if (!view) {
        viewStore.setNotice('所选视图不存在或已删除，已保留当前视图。');
        renderViewUi();
        return;
      }
      const y = saveScrollPosition();
      uiState.viewMenuOpen = false;
      afterActiveViewChanged(true);
      restoreScrollPosition(y);
      focusViewTrigger();
    }

    function buildBoardDynamicView(visibleRows) {
      if (!viewEnabled || currentViewModel().id === 'general') return undefined;
      const boardAllowed = viewBoardAllowed();
      const columns = currentViewModel().cols.map((fid) => {
        const f = viewMod.FIELD_MAP[fid];
        return {
          id: f.id,
          label: f.label,
          sortKey: f.sortKey,
          spark: Boolean(f.spark),
          sortable: isViewFieldSortable(fid),
          reason: f.spark
            ? '图形列（周分折线）不参与排序；选秀排名面板块仅显示文本占位，折线请到赛季模式图鉴/基础名单查看'
            : boardAllowed
              ? ''
              : '参考榜未授权，排序已禁用',
        };
      });
      const cellsByKey = {};
      for (const row of Array.isArray(visibleRows) ? visibleRows : []) {
        const map = {};
        for (const fid of currentViewModel().cols) {
          const info = computeViewField(fid, row);
          const f = viewMod.FIELD_MAP[fid];
          if (f && f.spark) {
            map[fid] = {
              text: info.html ? '见赛季列表' : '—',
              value: null,
              blocked: false,
              hint:
                info.hint ||
                '选秀排名面板以文本显示：周分折线请在赛季模式图鉴/基础名单查看（图形列不参与排序）',
            };
          } else {
            map[fid] = info;
          }
        }
        cellsByKey[row.espnId] = map;
      }
      return { id: currentViewModel().id, columns, cellsByKey };
    }

    function applyHeadForScope() {
      const row = refs.headRow;
      if (refs.tableWrap && typeof refs.tableWrap.setAttribute === 'function') {
        refs.tableWrap.setAttribute('data-view-active', viewTableActive() ? '1' : '0');
        refs.tableWrap.setAttribute(
          'data-view-kind',
          viewTableActive() ? currentViewModel().id : ''
        );
      }
      if (!row) return;
      if (viewTableActive()) {
        row.innerHTML = viewHeadMarkup(uiState.scope);
        baseHeadApplied = false;
        return;
      }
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
      if (viewTableActive()) {
        const keys = [
          'rank',
          'name',
          'pos',
          ...currentViewModel().cols.map((fid) => viewMod.FIELD_MAP[fid].sortKey),
        ];
        for (const key of new Set(keys)) {
          const th = el(`center-th-${key}`);
          const arrow = el(`center-arrow-${key}`);
          const active = uiState.sortKey === key;
          if (th && typeof th.setAttribute === 'function') {
            th.setAttribute(
              'aria-sort',
              active ? (uiState.sortDir === 'desc' ? 'descending' : 'ascending') : 'none'
            );
          }
          if (arrow) arrow.textContent = active ? (uiState.sortDir === 'desc' ? '↓' : '↑') : '↕';
        }
        return;
      }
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
      if (uiState.scope === SCOPE_BOARD) {
        host.innerHTML =
          boardMod && typeof boardMod.renderReferenceDetails === 'function'
            ? boardMod.renderReferenceDetails(
                latestReference.status === 'ready' ? latestReference.doc : null
              )
            : '<p class="center-source-note" data-source="status">2026 选秀历史参考榜数据尚未载入。</p>';
        return;
      }
      host.innerHTML =
        renderAtlasSourcesMarkup(latestModel) +
        (viewEnabled && uiState.scope === SCOPE_ATLAS && baseModel
          ? renderBaseSourcesMarkup(baseModel)
          : '');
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
      const useView = viewTableActive();
      const colspan = useView ? 3 + currentViewModel().cols.length : base ? 6 : 8;
      const keepFocus = captureBodyFocus();
      if (!matchedRows.length) {
        const notListed = '当前核心名单未收录：';
        const missNote = '未收录不代表 ESPN 无此球员，也不代表未被选中。';
        const emptyText = base
          ? model.rows.length
            ? uiState.query
              ? `${notListed}没有符合条件的基础名单条目。可调整筛选，或点击「清空条件」恢复完整基础名单。${missNote}`
              : '没有符合条件的基础名单条目。可调整筛选，或点击「清空条件」恢复完整基础名单。'
            : '基础名单为空：当前只读数据源没有可展示条目。'
          : model.rows.length
            ? uiState.query
              ? `${notListed}没有找到符合条件的球员。可调整筛选，或点击「清空条件」恢复完整名录。${missNote}`
              : '没有找到符合条件的球员。可调整筛选，或点击「清空条件」恢复完整名录。'
            : '名录为空：当前索引暂无球员记录。';
        body.innerHTML = `<tr><td colspan="${colspan}" class="empty-state center-empty">${esc(emptyText)}</td></tr>`;
        restoreBodyFocus(keepFocus);
        return;
      }
      const highlightId = uiState.highlight?.id || '';
      body.innerHTML = sortedRows
        .map((row, i) => {
          const line = pickLine(i, colspan);
          const cmpSource = base ? row : { ...row, playerKey: row.id };
          const opts = {
            league: model.league,
            highlighted: row.id === highlightId,
            identityIndex: model.identityIndex,
            compareOpen: uiState.compareOpen,
            compareKey: canonicalCompareKeyOf(cmpSource),
            compared: isComparedCanonical(cmpSource),
            viewMode: useView,
            showTotal:
              useView && ['trend', 'season', 'stability', 'boom'].includes(currentViewModel().id),
          };
          if (useView) opts.dynamicCellsHtml = dynamicCellsForRow(row);
          if (row.dstTeam)
            return (
              line +
              `<tr class="center-row dst-team" data-center-row-id="${esc(row.id)}"><td class="c-rank">${row.rank ?? '—'}</td><td class="c-name"><div class="center-player-cell">${dstBadge(row.team)}<span class="dst-name" title="${esc(row.name)}">${dstNameMarkup(row.name)}</span></div></td><td class="c-pos"><span class="atlas-pos-badge">D/ST</span></td>${opts.dynamicCellsHtml}</tr>`
            );
          return (
            line +
            (base || row.extra
              ? renderBaseRowMarkup(row, { ...opts, sharedDraft: uiState.sharedDraft })
              : renderRowMarkup(row, opts))
          );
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
          uiState.range !== DEFAULT_RANGE ||
          uiState.priceSort ||
          uiState.baseFilter !== 'all' ||
          (scope === SCOPE_BOARD &&
            (uiState.boardRange !== 400 ||
              uiState.boardRefRound !== 'ALL' ||
              uiState.boardByeWeek !== null ||
              uiState.boardFollowOnly))
        );
      }
    }

    function baseLookup() {
      const map = {};
      if (!baseModel) return map;
      for (const row of baseModel.rows) {
        if (row.espnId) map[row.espnId] = { name: row.name, position: row.pos };
      }
      return map;
    }

    function renderBaseDetail() {
      const host = refs.baseDetail;
      if (!host) return;
      if (!uiState.selectedBaseKey || !baseModel || isPanelScope(uiState.scope)) {
        host.hidden = true;
        host.innerHTML = '';
        return;
      }
      const row = baseModel.rows.find((item) => item.playerKey === uiState.selectedBaseKey);
      if (!row) {
        host.hidden = true;
        host.innerHTML = '';
        return;
      }
      host.hidden = false;
      host.innerHTML = recapMod
        ? recapMod.renderBaseDetail({
            row,
            league: latestModel?.league || '',
            followList: followStore ? followStore.follows() : [],
            compareList: followStore ? followStore.compares() : [],
            meta: followStore ? followStore.meta() : {},
            lookup: centerLookup(),
            notice: uiState.compareNotice || uiState.followNotice,
          })
        : '';
    }

    function centerLookup() {
      const map = baseLookup();
      if (boardCompareAllowed()) {
        for (const row of latestBoardEnriched) {
          map[row.playerKey] = {
            name: row.name,
            position: row.positionLabel,
            team: row.currentTeam || row.archiveTeam,
            summary: `2026 选秀历史参考榜 K=${row.displayRank} · 存档队码 ${row.archiveTeam} · 现队码 ${row.currentTeam}`,
          };
        }
      }
      const put = (key, info) => {
        if (key && !map[key]) map[key] = info;
      };
      if (latestModel && Array.isArray(latestModel.rows)) {
        for (const row of latestModel.rows) {
          const rankText = row.rank == null ? '—' : String(row.rank);
          const info = {
            name: row.name,
            position: row.pos,
            team: row.team,
            summary: `图鉴球员 · 赛季排名 ${rankText} · 球队 ${row.team || '—'}`,
          };
          put(row.id, info);
          put(canonicalCompareKeyOf(row), info);
        }
      }
      if (baseModel && Array.isArray(baseModel.rows)) {
        for (const row of baseModel.rows) {
          const info = {
            name: row.name,
            position: row.pos,
            team: row.teamLabel || row.team,
            summary: `${row.statusLabel || '基础名单'} · 球队 ${row.teamLabel || row.team || 'FA'}`,
          };
          put(row.playerKey, info);
          put(canonicalCompareKeyOf(row), info);
        }
      }
      const snapshotDoc =
        latestSnapshot && latestSnapshot.status === 'ready' ? latestSnapshot.doc : null;
      if (snapshotDoc && snapshotDoc.state === 'ok' && Array.isArray(snapshotDoc.rows)) {
        for (const row of snapshotDoc.rows) {
          const id = String(row.sourcePlayerId ?? '').trim();
          if (!id) continue;
          const position =
            row.position ||
            (Array.isArray(row.eligiblePositions) && row.eligiblePositions[0]) ||
            '—';
          const rank = row.displayRank == null ? '未排名' : `排名 ${row.displayRank}`;
          put(`espn:${id}`, {
            name: row.name || row.playerName || `ESPN 球员 ${id}`,
            position,
            team: row.teamAtCaptured || '—',
            summary: `2027 选秀快照 · ${rank} · 当时球队 ${row.teamAtCaptured || '—'}`,
          });
        }
      }
      const recapDoc = latestRecap && latestRecap.status === 'ready' ? latestRecap.doc : null;
      if (recapDoc && recapDoc.leagues && typeof recapDoc.leagues === 'object') {
        for (const slug of Object.keys(recapDoc.leagues)) {
          const league = recapDoc.leagues[slug];
          const events = league && Array.isArray(league.events) ? league.events : [];
          const auction = String(league && league.draftType).toUpperCase() === 'AUCTION';
          for (const event of events) {
            const id = String(event.espnPlayerId ?? '').trim();
            const key = id ? `espn:${id}` : `event:${String(event.sourceEventId ?? '').trim()}`;
            const detail = auction
              ? `2026 选秀复盘 · 成交 ${recapMod && recapMod.moneyText ? recapMod.moneyText(event.bidAmount) : String(event.bidAmount ?? '—')} · ${event.teamName || event.teamAbbrev || '—'}`
              : `2026 选秀复盘 · 总顺位 #${event.overallPickNumber ?? '—'} · ${event.teamName || event.teamAbbrev || '—'}`;
            put(key, {
              name: event.playerName,
              position: event.position,
              team: event.teamName || event.teamAbbrev,
              summary: detail,
            });
          }
        }
      }
      return map;
    }

    function boardCompareAllowed() {
      const doc = latestReference.status === 'ready' ? latestReference.doc : null;
      return Boolean(uiState.scope === SCOPE_BOARD && referenceDisplayAllowed(doc));
    }

    function getCompareContext() {
      if (!compareMod) return null;
      const boardAllowed = boardCompareAllowed();
      const inputs = [
        latestModel,
        baseModel,
        latestReference.doc,
        latestReference.status,
        boardAllowed,
        uiState.boardRange,
        byeCacheMap,
        latestRecap.doc,
        latestModel ? latestModel.league : '',
        latestModel ? latestModel.rulesState : '',
        uiState.snakeDraft,
      ];
      if (
        compareCtxInputs &&
        compareCtxValue &&
        inputs.length === compareCtxInputs.length &&
        inputs.every((v, i) => v === compareCtxInputs[i])
      ) {
        return compareCtxValue;
      }
      const atlasRows = latestModel && Array.isArray(latestModel.rows) ? latestModel.rows : [];
      const baseRows = baseModel && Array.isArray(baseModel.rows) ? baseModel.rows : [];
      const atlasByEspn = {};
      for (const row of atlasRows) if (row && row.espnId) atlasByEspn[String(row.espnId)] = row;
      const baseByEspn = {};
      for (const row of baseRows) {
        if (row && row.espnId && !baseByEspn[String(row.espnId)]) {
          baseByEspn[String(row.espnId)] = row;
        }
      }
      const boardRows =
        boardAllowed && boardMod && latestReference.doc
          ? boardMod.enrichRows(latestReference.doc, {
              atlasByEspn,
              baseByEspn,
              byeMap: byeCacheMap,
            })
          : [];
      const recapEvents = [];
      const recapLeagues =
        latestRecap.status === 'ready' && latestRecap.doc && latestRecap.doc.leagues
          ? latestRecap.doc.leagues
          : {};
      for (const slug of Object.keys(recapLeagues)) {
        const events = recapLeagues[slug] && recapLeagues[slug].events;
        if (Array.isArray(events)) {
          for (const ev of events) recapEvents.push(ev);
        }
      }
      compareCtxInputs = inputs;
      compareCtxValue = compareMod.buildCompareContext({
        atlasRows,
        baseRows,
        boardRows,
        boardAllowed,
        recapEvents,
        byeMap: byeCacheMap,
        rangeLimit: boardMod ? boardMod.normalizeBoardRange(uiState.boardRange) : 400,
        snake: uiState.snakeDraft,
        meta: {
          league: latestModel ? latestModel.league : '',
          leagueName: latestModel ? latestModel.leagueName || latestModel.league : '',
          season:
            (latestModel && latestModel.season) ||
            (baseModel && baseModel.meta && baseModel.meta.season) ||
            null,
          weeksLabel: weeksLabel((latestModel && latestModel.weeksReg) || []),
          rulesReady: Boolean(latestModel && latestModel.rulesState === 'ready'),
        },
      });
      return compareCtxValue;
    }

    function canonicalCompareKeyOf(row) {
      if (!row) return '';
      const base =
        compareMod && typeof compareMod.canonicalKeyFor === 'function'
          ? compareMod.canonicalKeyFor(row)
          : row.espnId
            ? `espn:${row.espnId}`
            : String(row.playerKey || row.id || '').trim();
      const ctx = getCompareContext();
      if (ctx && compareMod) {
        const viaAlias =
          (row.playerKey && compareMod.resolveAlias(row.playerKey, ctx)) ||
          (row.id && compareMod.resolveAlias(row.id, ctx)) ||
          base;
        if (ctx.profilesByKey && ctx.profilesByKey[viaAlias]) return viaAlias;
      }
      return compareMod && ctx ? compareMod.resolveAlias(base, ctx) || base : base;
    }

    function canonicalCompareKey(rawKey) {
      const text = String(rawKey ?? '').trim();
      if (!text) return '';
      const ctx = getCompareContext();
      return compareMod && ctx ? compareMod.resolveAlias(text, ctx) || text : text;
    }

    function isComparedCanonical(rowOrKey) {
      if (!followStore) return false;
      const canonical =
        typeof rowOrKey === 'string'
          ? canonicalCompareKey(rowOrKey)
          : canonicalCompareKeyOf(rowOrKey);
      const raw =
        typeof rowOrKey === 'string'
          ? rowOrKey.trim()
          : String(rowOrKey.playerKey || rowOrKey.id || '').trim();
      const ctx = getCompareContext();
      return followStore
        .compares()
        .some(
          (k) =>
            k === canonical ||
            k === raw ||
            (compareMod && ctx && compareMod.resolveAlias(k, ctx) === canonical)
        );
    }

    function reconcileCompareStore() {
      const keys = followStore ? followStore.compares() : [];
      const ready = Boolean(
        latestModel && baseModel && latestBase.status === 'ready' && compareMod
      );
      const ctx = getCompareContext();
      if (!compareMod || !followStore) {
        return { keys, displayKeys: keys, changed: false, removedCount: 0, pending: true };
      }
      const res = compareMod.reconcileCompareList(keys, ctx, { ready });
      if (!res.pending && res.changed) {
        followStore.clearCompare();
        for (const key of res.keys) {
          const p = ctx && ctx.profilesByKey ? ctx.profilesByKey[key] : null;
          followStore.toggleCompare(key, p ? { name: p.name, position: p.pos } : undefined);
        }
        if (res.removedCount > 0) {
          uiState.compareNotice = `已清理 ${res.removedCount} 个在当前可展示名单中失效或不可用的历史对比项（被筛选隐藏的球员不会清理）。`;
        }
      }
      return res;
    }

    function syncCompareBodyLock(lock) {
      if (!doc.body || !doc.body.style) return;
      if (lock) {
        if (savedBodyOverflow === null) savedBodyOverflow = doc.body.style.overflow || '';
        doc.body.style.overflow = 'hidden';
      } else if (savedBodyOverflow !== null) {
        doc.body.style.overflow = savedBodyOverflow;
        savedBodyOverflow = null;
      }
    }

    function syncCompareTraySpacing() {
      const active = Boolean(uiState.compareOpen);
      for (const elNode of [rootEl, doc.body]) {
        if (!elNode || !elNode.classList) continue;
        if (active && typeof elNode.classList.add === 'function')
          elNode.classList.add('has-center-compare-tray');
        else if (!active && typeof elNode.classList.remove === 'function')
          elNode.classList.remove('has-center-compare-tray');
      }
      if (rootEl.style && typeof rootEl.style.setProperty === 'function') {
        const h =
          active && refs.compareTray && !refs.compareTray.hidden
            ? Number(refs.compareTray.offsetHeight) || 92
            : 0;
        rootEl.style.setProperty('--center-cmp-tray-space', `${Math.round(h) + 28}px`);
        if (doc.body && doc.body.style && typeof doc.body.style.setProperty === 'function') {
          doc.body.style.setProperty('--center-cmp-tray-space', `${Math.round(h) + 28}px`);
        }
      }
    }

    function renderComparePanel(prebuiltModel) {
      const host = refs.comparePanel;
      if (!compareMod) {
        if (host) {
          host.hidden = true;
          host.innerHTML = '';
        }
        syncCompareBodyLock(false);
        return;
      }
      if (!uiState.comparePanelOpen) {
        if (host) {
          host.hidden = true;
          host.innerHTML = '';
        }
        syncCompareBodyLock(false);
        panelFocusPending = false;
        return;
      }
      const res = reconcileCompareStore();
      const ctx = getCompareContext();
      const model =
        prebuiltModel && prebuiltModel.count === res.keys.length
          ? prebuiltModel
          : compareMod.buildComparisonModel(res.keys, ctx, compareColorSlots);
      compareColorSlots = model.colorSlots || compareColorSlots;
      if (host) {
        host.hidden = false;
        host.innerHTML = compareMod.renderComparePanel(model, {
          notice: uiState.compareNotice,
        });
        if (panelFocusPending && typeof host.querySelector === 'function') {
          const closeBtn = host.querySelector('.center-cmp-close');
          if (closeBtn && typeof closeBtn.focus === 'function')
            closeBtn.focus({ preventScroll: true });
        }
      }
      panelFocusPending = false;
      syncCompareBodyLock(true);
    }

    function focusTriggerSelector(hit) {
      if (!hit || typeof hit.getAttribute !== 'function') return '#center-compare-toggle';
      const action = hit.getAttribute('data-center-action');
      if (!action) return '#center-compare-toggle';
      const escAttr = (v) => String(v ?? '').replace(/[\\"]/g, (ch) => `\\${ch}`);
      const baseKey = hit.getAttribute('data-base-key');
      if (baseKey) {
        return `[data-center-action="${escAttr(action)}"][data-base-key="${escAttr(baseKey)}"]`;
      }
      return `[data-center-action="${escAttr(action)}"]`;
    }

    function instantScrollTop(y) {
      if (typeof root.scrollTo !== 'function') return;
      const top = Math.max(0, Number(y) || 0);
      try {
        root.scrollTo({ top, left: 0, behavior: 'instant' });
      } catch (_err) {
        root.scrollTo(0, top);
      }
    }

    function openComparePanel(trigger) {
      if (!compareMod || !uiState.compareOpen) uiState.compareOpen = true;
      const res = reconcileCompareStore();
      if (res.keys.length < 2) {
        uiState.compareNotice = `还需选择 ${Math.max(0, 2 - res.keys.length)} 人才能开始比较`;
        render();
        return;
      }
      compareReturnView = {
        scrollY: Number(root.scrollY) || 0,
        selector: focusTriggerSelector(trigger),
        focusEl: doc.activeElement || null,
      };
      uiState.comparePanelOpen = true;
      uiState.compareNotice = '';
      panelFocusPending = true;
      render();
    }

    function closeComparePanel(opts = {}) {
      const saved = compareReturnView;
      compareReturnView = null;
      uiState.comparePanelOpen = false;
      if (opts.toSelect) uiState.compareOpen = true;
      render();
      const y = saved && Number.isFinite(saved.scrollY) ? saved.scrollY : Number(root.scrollY) || 0;
      instantScrollTop(y);
      let target = null;
      if (saved && saved.selector && typeof doc.querySelector === 'function') {
        target = doc.querySelector(saved.selector);
      }
      if (!target && saved && saved.focusEl && typeof saved.focusEl.focus === 'function') {
        target = saved.focusEl.isConnected === false ? null : saved.focusEl;
      }
      if (!target)
        target =
          refs.compareToggle ||
          (typeof doc.querySelector === 'function'
            ? doc.querySelector('#center-compare-toggle')
            : null);
      if (target && typeof target.focus === 'function') {
        try {
          target.focus({ preventScroll: true });
        } catch (_err) {
          target.focus();
        }
      }
      instantScrollTop(y);
    }

    function handleCompareToggleAction(keyRaw, info, opts = {}) {
      if (!followStore || !keyRaw) return;
      const canonical = canonicalCompareKey(keyRaw) || String(keyRaw).trim();
      const wasCompared = isComparedCanonical(canonical);
      if (opts.forceRemove && !wasCompared) {
        render();
        return;
      }
      const result = followStore.toggleCompare(canonical, info);
      if (!wasCompared && result.limitReached) {
        if (opts.hit && 'checked' in opts.hit) opts.hit.checked = false;
        uiState.compareNotice =
          '最多对比 4 人，请先移出一名球员（第 5 个勾选已立即取消，原前 4 人不变）';
      } else {
        uiState.compareNotice = wasCompared ? '已移出对比' : '已加入对比';
      }
      render();
    }

    function renderCompareTray() {
      const host = refs.compareTray;
      const res = reconcileCompareStore();
      const count = res.keys.length;
      if (refs.compareToggle) {
        refs.compareToggle.textContent = uiState.compareOpen
          ? `退出选人（${count}/4）`
          : `多人对比${count ? `（${count}/4）` : ''}`;
        refs.compareToggle.setAttribute('aria-expanded', uiState.compareOpen ? 'true' : 'false');
        refs.compareToggle.setAttribute('aria-pressed', uiState.compareOpen ? 'true' : 'false');
      }
      if (host) {
        if (!uiState.compareOpen) {
          host.hidden = true;
          host.innerHTML = '';
        } else if (compareMod) {
          host.hidden = false;
          const ctx = getCompareContext();
          const fullModel = compareMod.buildComparisonModel(res.keys, ctx, compareColorSlots);
          compareColorSlots = fullModel.colorSlots || compareColorSlots;
          const itemByKey = {};
          for (const it of fullModel.items) itemByKey[it.key] = it;
          const trayItems = res.keys.map((key, idx) => {
            if (itemByKey[key]) return itemByKey[key];
            return {
              key,
              name: res.pending ? '身份核对中…' : '未载入球员',
              pos: '—',
              color: compareMod.COMPARE_PALETTE[idx % compareMod.COMPARE_PALETTE.length],
            };
          });
          host.innerHTML = compareMod.renderCandidateTray({
            items: trayItems,
            limit: compareMod.MAX_COMPARE,
            notice: uiState.compareNotice,
          });
          renderComparePanel(fullModel);
          syncCompareTraySpacing();
          return;
        } else {
          host.hidden = true;
          host.innerHTML = '';
        }
      }
      renderComparePanel();
      syncCompareTraySpacing();
    }

    function renderPanelScope(scope) {
      if (refs.tableWrap) refs.tableWrap.hidden = true;
      if (scope === SCOPE_BOARD) {
        renderBoardScope();
        return;
      }
      if (refs.draftSetup) {
        refs.draftSetup.hidden = true;
        refs.draftSetup.innerHTML = '';
      }
      if (refs.baseFilters) {
        refs.baseFilters.hidden = true;
        refs.baseFilters.innerHTML = '';
      }
      if (refs.posTabs) refs.posTabs.innerHTML = '';
      if (refs.subPos) {
        refs.subPos.hidden = true;
        refs.subPos.innerHTML = '';
      }
      if (refs.error) {
        refs.error.hidden = true;
        refs.error.innerHTML = '';
      }
      if (refs.baseDetail) {
        refs.baseDetail.hidden = true;
        refs.baseDetail.innerHTML = '';
      }
      if (refs.status) {
        refs.status.textContent =
          scope === SCOPE_RECAP
            ? '2026 选秀复盘：仅展示两盟实际选秀记录（不展示模拟顺位设置与预测红线）'
            : '2027 选秀排名快照：内部只读数据；未录入时仅显示空态，不回退到 2026 或赛季得分';
      }
      if (!recapMod) {
        if (refs.summary) refs.summary.textContent = '选秀组件未能加载';
        if (refs.recapPanel) {
          refs.recapPanel.hidden = false;
          refs.recapPanel.innerHTML =
            '<p class="center-recap-empty" data-recap-state="unavailable">选秀组件未能加载，请刷新重试。</p>';
        }
        return;
      }
      if (refs.recapPanel) {
        const lookup = centerLookup();
        const follows = followStore ? followStore.follows() : [];
        const compares = followStore ? followStore.compares() : [];
        const meta = followStore ? followStore.meta() : {};
        if (scope === SCOPE_RANK) {
          const sig = [
            uiState.league,
            uiState.range,
            uiState.query,
            uiState.positions.join(','),
            uiState.team,
            uiState.sortKey,
            uiState.sortDir,
            JSON.stringify(uiState.snake),
            latestSnapshot.doc?.dataVersion || latestSnapshot.status,
          ].join('|');
          if (sig !== snapshotSig) {
            snapshotSig = sig;
            uiState.snapshotLimit = SNAPSHOT_PAGE;
          }
        }
        refs.recapPanel.hidden = false;
        refs.recapPanel.innerHTML =
          scope === SCOPE_RECAP
            ? recapMod.renderRecapPanel({
                status: latestRecap.status,
                doc: latestRecap.doc,
                error: latestRecap.error,
                league: uiState.league,
                query: uiState.query,
                priceSort: uiState.priceSort,
                round: uiState.round,
                positions: uiState.positions,
                team: uiState.recapTeam,
                highlightTeam: uiState.recapHighlight,
                bidMin: uiState.bidMin,
                bidMax: uiState.bidMax,
                compareOpen: uiState.compareOpen,
                followList: follows,
                compareList: compares,
                meta,
                lookup,
                detailKey: uiState.recapDetailKey,
              })
            : recapMod.renderSnapshotPanel({
                status: latestSnapshot.status,
                doc: latestSnapshot.doc,
                error: latestSnapshot.error,
                range: uiState.range,
                query: uiState.query,
                positions: uiState.positions,
                team: uiState.team,
                sortKey: uiState.sortKey,
                sortDir: uiState.sortDir,
                snake: uiState.snake,
                limit: uiState.snapshotLimit,
                compareOpen: uiState.compareOpen,
                followList: follows,
                compareList: compares,
                meta,
                lookup,
              });
      }
      if (refs.summary) {
        if (scope === SCOPE_RECAP) {
          refs.summary.textContent = uiState.query
            ? `选秀复盘核心名单搜索：${uiState.query}（实际选中与未选中分列，未选中不写入成交记录）`
            : '2026 选秀复盘 · 仅实际选秀记录 · 精英盟按总顺位 / 工资帽盟按成交顺序与成交价';
        } else {
          refs.summary.textContent = uiState.query
            ? `2027 快照核心名单搜索：${uiState.query}（仅核心名单内球员，范围外 / 未排名已标注）`
            : '2027 选秀排名快照 · 默认前 400 · 可切换范围或搜索核心名单';
        }
        // 核心名单降级 / 跨赛季提示：仅在有提示时追加，不改变既有默认文案
        const coreDoc = scope === SCOPE_RECAP ? latestRecap.doc : latestSnapshot.doc;
        const coreNotice =
          rangeMod && typeof rangeMod.coreNoticeText === 'function'
            ? rangeMod.coreNoticeText(coreDoc)
            : '';
        if (coreNotice) refs.summary.textContent = `${refs.summary.textContent}｜${coreNotice}`;
      }
      renderHighlightNote([]);
      updateClearButtons(scope);
      renderCompareTray();
    }

    function boardSeasonValue() {
      return Number(latestModel?.season) || 2026;
    }

    function boardLeagueKey() {
      return String(latestModel?.league || uiState.league || 'elite');
    }

    function persistBoardPrefs() {
      if (!snakeMod) return false;
      const store = injectedStorage;
      const ok = snakeMod.savePrefs(
        store,
        boardSeasonValue(),
        boardLeagueKey(),
        uiState.snakeDraft,
        uiState.draftSettingsOpen
      );
      return ok;
    }

    function hydrateBoardPrefs() {
      if (!snakeMod) return;
      const key = `${boardSeasonValue()}|${boardLeagueKey()}`;
      if (boardPrefsHydratedFor === key) return;
      const store = injectedStorage;
      const prefs = snakeMod.loadPrefs(store, boardSeasonValue(), boardLeagueKey());
      if (!uiState.snakeDraftFromUrl) {
        uiState.snakeDraft = prefs.settings;
      }
      uiState.draftSettingsOpen = uiState.sharedDraft || prefs.settingsOpen;
      boardPrefsHydratedFor = key;
    }

    function buildBoardModel() {
      if (!boardMod) return null;
      const atlasByEspn = {};
      const rows = latestModel && Array.isArray(latestModel.rows) ? latestModel.rows : [];
      for (const row of rows) {
        if (row.espnId) atlasByEspn[String(row.espnId)] = row;
      }
      const baseByEspn = {};
      if (baseModel && Array.isArray(baseModel.rows)) {
        for (const row of baseModel.rows) {
          if (row.espnId && !baseByEspn[String(row.espnId)]) baseByEspn[String(row.espnId)] = row;
        }
      }
      const doc = latestReference.status === 'ready' ? latestReference.doc : null;
      const enriched = doc
        ? boardMod.enrichRows(doc, { atlasByEspn, baseByEspn, byeMap: byeCacheMap })
        : [];
      latestBoardEnriched = enriched;
      let view = boardMod.buildBoardView(enriched, {
        range: uiState.boardRange,
        positions: uiState.positions,
        team: uiState.team,
        query: uiState.query,
        refRound: uiState.boardRefRound,
        byeWeek: uiState.boardByeWeek,
        followOnly: uiState.boardFollowOnly,
        followKeys: followStore ? followStore.follows() : [],
        sortKey: uiState.sortKey,
        sortDir: uiState.sortDir,
        snake: uiState.snakeDraft,
      });
      // WB-07：非综合信息视图下，非 rank/total 的动态排序键按原值重排 view.rows；
      // view.sortKey 保持原字段键以触发 computePickMarkers 非 rank 排序隐藏签位线。
      const boardDynActive =
        viewEnabled && uiState.scope === SCOPE_BOARD && currentViewModel().id !== 'general';
      if (
        boardDynActive &&
        uiState.sortKey !== 'rank' &&
        uiState.sortKey !== 'total' &&
        activeViewSortKeys().includes(uiState.sortKey)
      ) {
        const fid = viewFieldIdForSortKey(uiState.sortKey);
        if (fid) {
          view = {
            ...view,
            rows: viewMod.sortRowsByViewField(
              view.rows,
              fid,
              { dir: uiState.sortDir },
              (row) => viewProfileForRow(row),
              { boardAllowed: viewBoardAllowed(), snake: uiState.snakeDraft }
            ),
            sortKey: uiState.sortKey,
          };
        }
      }
      const markers =
        snakeMod && referenceDisplayAllowed(doc)
          ? snakeMod.computePickMarkers(view.rows, uiState.snakeDraft, {
              sortKey: view.sortKey,
              sortDir: view.sortDir,
              rangeLimit: view.rangeLimit,
            })
          : {
              active: false,
              reason: 'unavailable',
              dir: 1,
              byIndex: new Map(),
              positions: new Map(),
              exactRanks: new Set(),
              count: 0,
            };
      const rail = snakeMod
        ? snakeMod.buildPickRail(uiState.snakeDraft, view.rangeLimit)
        : { buttons: [], rangeLimit: view.rangeLimit, enabledCount: 0, disabledCount: 0 };
      return { view, markers, rail, enriched };
    }

    function switchShared(draft) {
      if (uiState.scope !== SCOPE_ATLAS) applyScopeChange(SCOPE_ATLAS);
      uiState.sharedDraft = draft;
      uiState.sortKey = 'rank';
      uiState.sortDir = 'asc';
      uiState.boardNotice = '';
      uiState.conflictAction = null;
      if (draft) {
        hydrateBoardPrefs();
        uiState.draftSettingsOpen = true;
      }
      emit();
      render();
      options.onScopeChange?.(SCOPE_ATLAS);
    }
    let sharedMarkers = null;
    function draftLimit() {
      return uiState.boardRange === 500 || uiState.boardRange === 'all' ? 500 : 400;
    }
    function draftRows(rows) {
      hydrateBoardPrefs();
      const authorized = viewBoardAllowed();
      const byId = new Map();
      if (authorized)
        for (const r of latestReference.doc.rows || []) {
          if (
            r.espnId &&
            Number.isInteger(r.displayRank) &&
            r.displayRank > 0 &&
            r.displayRank <= draftLimit()
          )
            byId.set(String(r.espnId), r.displayRank);
        }
      return rows.map((r) => {
        const k = byId.get(String(r.espnId)) ?? null;
        return { ...r, rank: k, displayRank: k };
      });
    }
    function draftTools(rows) {
      const maximum = viewBoardAllowed()
        ? Math.max(400, ...(latestReference.doc.rows || []).map((r) => Number(r.displayRank) || 0))
        : 400;
      const size = Math.min(draftLimit(), maximum);
      const eligible = rows.filter((r) => r.displayRank != null);
      const ordered = uiState.sortKey === 'rank' && uiState.sortDir === 'asc';
      sharedMarkers =
        ordered && snakeMod && eligible.length
          ? snakeMod.computePickMarkers(eligible, uiState.snakeDraft, {
              sortKey: 'rank',
              sortDir: 'asc',
              rangeLimit: size,
            })
          : null;
      if (refs.draftSetup && boardMod && snakeMod) {
        refs.draftSetup.hidden = false;
        const choices =
          maximum > 400
            ? '<div class="center-board-ranges" role="group" aria-label="选秀排名范围">' +
              [400, 500]
                .map(
                  (n) =>
                    `<button type="button" class="atlas-sub-pill center-range-pill" data-board-action="board-range" data-board-range="${n}" aria-pressed="${draftLimit() === n}">前 ${n}</button>`
                )
                .join('') +
              '</div>'
            : '';
        refs.draftSetup.innerHTML =
          choices +
          boardMod.renderRailAndSettings({
            snake: uiState.snakeDraft,
            settingsOpen: uiState.draftSettingsOpen,
            snakeError: uiState.snakeError,
            rail: snakeMod.buildPickRail(uiState.snakeDraft, size),
            boardNotice:
              uiState.boardNotice ||
              (!viewBoardAllowed()
                ? '参考榜未就绪，选秀排名和签位线暂不可用'
                : !ordered
                  ? '点击选秀模式恢复选秀顺序和签位线'
                  : ''),
          });
      }
      if (refs.summary)
        refs.summary.textContent =
          leagueDisplayName(latestModel) +
          ' · 2026 选秀 · ' +
          rows.length +
          ' 项 · ' +
          (viewBoardAllowed()
            ? '历史参考榜匹配 ' + eligible.length + ' 项，未匹配保留原名单并显示 —'
            : '暂无授权参考榜，排名显示 —');
    }
    function pickLine(i, colspan) {
      return (sharedMarkers?.byIndex.get(i) || [])
        .map(
          (m) =>
            `<tr class="center-board-pick-line myPick" id="${esc(m.id)}"><td colspan="${colspan}"><div class="center-board-pick-line-inner"><b>${esc(m.label)}</b>${m.exact ? '' : '<i>当前名单未显示该签位</i>'}</div></td></tr>`
        )
        .join('');
    }
    function renderBoardScope() {
      hydrateBoardPrefs();
      const setupHost = refs.draftSetup;
      const panelHost = refs.recapPanel;
      const built = buildBoardModel();
      if (!boardMod || !built) {
        if (setupHost) {
          setupHost.hidden = true;
          setupHost.innerHTML = '';
        }
        if (panelHost) {
          panelHost.hidden = false;
          panelHost.innerHTML =
            '<p class="center-recap-empty">2026 选秀历史参考榜组件未能加载，请刷新重试。</p>';
        }
        return;
      }
      const { view, markers, rail } = built;
      const sig = [
        boardLeagueKey(),
        uiState.query,
        uiState.positions.join(','),
        uiState.team,
        uiState.sortKey,
        uiState.sortDir,
        uiState.boardRange,
        uiState.boardRefRound,
        uiState.boardByeWeek,
        uiState.boardFollowOnly,
      ].join('|');
      if (sig !== boardSig) {
        boardSig = sig;
        uiState.boardLimit = boardMod.BOARD_PAGE;
      }
      boardFilteredTotal = view.rows.length;
      const limit = Math.max(
        boardMod.BOARD_PAGE,
        Math.min(
          uiState.boardLimit || boardMod.BOARD_PAGE,
          Math.max(view.rows.length, boardMod.BOARD_PAGE)
        )
      );
      const visibleRows = view.rows.slice(0, limit);
      const detailBase =
        latestBoardEnriched.find((r) => r.espnId === uiState.boardDetailEspn) || null;
      const detailRow = detailBase
        ? {
            ...detailBase,
            refRound: snakeMod
              ? snakeMod.roundAt(
                  detailBase.displayRank,
                  uiState.snakeDraft.teams,
                  uiState.snakeDraft.rounds
                )
              : null,
            refRoundLabel: (() => {
              const r = snakeMod
                ? snakeMod.roundAt(
                    detailBase.displayRank,
                    uiState.snakeDraft.teams,
                    uiState.snakeDraft.rounds
                  )
                : null;
              return r === null ? '轮外' : `R${r}`;
            })(),
          }
        : null;
      if (setupHost) {
        setupHost.hidden = false;
        setupHost.innerHTML =
          latestReference.doc && referenceDisplayAllowed(latestReference.doc)
            ? boardMod.renderRailAndSettings({
                snake: uiState.snakeDraft,
                settingsOpen: uiState.draftSettingsOpen,
                snakeError: uiState.snakeError,
                rail,
                boardNotice: uiState.boardNotice,
                conflictAction: uiState.conflictAction,
              })
            : '';
      }
      const prevBoardWrap =
        typeof rootEl.querySelector === 'function'
          ? rootEl.querySelector('.center-board-wrap')
          : null;
      const prevBoardScrollLeft =
        prevBoardWrap && Number.isFinite(Number(prevBoardWrap.scrollLeft))
          ? Number(prevBoardWrap.scrollLeft)
          : null;
      if (panelHost) {
        panelHost.hidden = false;
        panelHost.innerHTML = boardMod.renderBoardPanel({
          status: latestReference.status,
          doc: latestReference.doc,
          error: latestReference.error,
          view,
          visibleRows,
          markers,
          rail,
          snake: uiState.snakeDraft,
          settingsOpen: uiState.draftSettingsOpen,
          snakeError: uiState.snakeError,
          boardNotice: uiState.boardNotice,
          conflictAction: uiState.conflictAction,
          focusedRound: uiState.focusedBoardRound,
          focusedPick: uiState.focusedBoardPick,
          detailRow,
          compareOpen: uiState.compareOpen,
          followList: followStore ? followStore.follows() : [],
          compareList: followStore ? followStore.compares() : [],
          compareNotice: uiState.compareNotice,
          dynamicView: buildBoardDynamicView(visibleRows),
          byeWeekOptions: [
            ...new Set(latestBoardEnriched.map((r) => r.bye).filter((w) => Number.isInteger(w))),
          ].sort((a, b) => a - b),
          league: latestModel?.league || '',
        });
        if (prevBoardScrollLeft !== null && typeof rootEl.querySelector === 'function') {
          const nextWrap = rootEl.querySelector('.center-board-wrap');
          if (nextWrap) nextWrap.scrollLeft = prevBoardScrollLeft;
        }
      }
      if (refs.status) {
        refs.status.textContent = latestBoardStatusText();
      }
      if (refs.summary) {
        refs.summary.textContent =
          view.rangeNotice.kind === 'user_selected_400'
            ? `2026 选秀历史参考榜（历史存档）· 主动选择前 400 · 原榜共 ${view.rankedTotal} 条`
            : view.rangeNotice.kind === 'insufficient_data'
              ? `2026 选秀历史参考榜 · 数据不足（仅 ${view.rankedTotal} 条）`
              : `2026 选秀历史参考榜 · ${view.rangeLabel}范围 · 筛选命中 ${view.rows.length} 人`;
      }
      if (refs.posTabs) {
        const inRangePool = latestBoardEnriched.filter(
          (r) => r.displayRank && r.displayRank <= view.rangeLimit
        );
        const posCounts = {};
        for (const r of latestBoardEnriched) {
          const key = r.position === 'DST' || r.position === 'D/ST' ? 'D/ST' : r.position;
          posCounts[key] = (posCounts[key] || 0) + 1;
        }
        renderPosTabs(inRangePool, posCounts);
      }
      if (refs.subPos) {
        refs.subPos.hidden = true;
        refs.subPos.innerHTML = '';
      }
      if (refs.error) {
        refs.error.hidden = true;
        refs.error.innerHTML = '';
      }
      if (refs.baseFilters) {
        refs.baseFilters.hidden = true;
        refs.baseFilters.innerHTML = '';
      }
      if (refs.baseDetail) {
        refs.baseDetail.hidden = true;
        refs.baseDetail.innerHTML = '';
      }
      renderSources();
      renderHighlightNote([]);
      syncTeamOptions(
        latestBoardEnriched.map((r) => ({
          team: r.currentTeam !== '—' ? r.currentTeam : r.archiveTeam,
        }))
      );
      if (refs.team && uiState.team !== 'ALL') refs.team.value = uiState.team;
      updateClearButtons(SCOPE_BOARD);
      renderCompareTray();
      if (
        !boardAutoJumpDone &&
        initial.boardJumpFromUrl &&
        referenceDisplayAllowed(latestReference.doc)
      ) {
        boardAutoJumpDone = true;
        const targetRound = uiState.snakeDraft.jump || 1;
        setTimeout(() => {
          if (uiState.scope === SCOPE_BOARD)
            performBoardJump(targetRound, { forceRank: uiState.sortKey === 'rank' });
        }, 0);
      }
    }

    function latestBoardStatusText() {
      if (latestReference.status === 'error')
        return '2026 选秀历史参考榜读取失败（可点击重试，不影响选秀复盘与图鉴）';
      if (latestReference.status !== 'ready' || !latestReference.doc)
        return '正在读取 2026 选秀历史参考榜…';
      const st = latestReference.doc.state;
      if (st === 'approved')
        return `2026 选秀历史参考榜 · 项目内部批准版本（仅限内部测试与受控验收）· ${latestReference.doc.availableCount ?? 0} 人`;
      if (st === 'preview')
        return `本地隔离预览 · 2026 选秀历史参考榜 ${latestReference.doc.availableCount ?? 0} 人（非正式发布）`;
      if (st === 'ok')
        return `2026 选秀历史参考榜已加载 · ${latestReference.doc.availableCount ?? 0} 人`;
      if (latestReference.doc.reason === 'reference_approval_expired')
        return '2026 选秀历史参考榜临时批准已到期，等待重新审核';
      return '2026 选秀历史参考榜暂未开放展示';
    }

    function scrollBoardToRound(round, pick, exact) {
      const lineEl =
        doc && typeof doc.getElementById === 'function'
          ? doc.getElementById(`board-pick-${round}`)
          : null;
      const railEl =
        doc && typeof doc.getElementById === 'function'
          ? doc.getElementById('center-pick-rail')
          : null;
      if (railEl && typeof railEl.querySelector === 'function') {
        const btn = railEl.querySelector(`[data-board-round="${round}"]`);
        if (
          btn &&
          typeof btn.getBoundingClientRect === 'function' &&
          typeof railEl.getBoundingClientRect === 'function'
        ) {
          const a = railEl.getBoundingClientRect();
          const b = btn.getBoundingClientRect();
          if ((b.left < a.left || b.right > a.right) && a.width > 0) {
            railEl.scrollLeft += b.left - a.left - (a.width - b.width) / 2;
          }
        }
      }
      if (!lineEl || typeof lineEl.getBoundingClientRect !== 'function') return;
      const instantTo = (y) => {
        if (typeof root.scrollTo !== 'function') return;
        try {
          root.scrollTo({ top: Math.max(0, y), left: 0, behavior: 'instant' });
        } catch (_err) {
          root.scrollTo(0, Math.max(0, y));
        }
      };
      const instantBy = (dy) => {
        if (Math.abs(dy) < 1 || typeof root.scrollBy !== 'function') return;
        try {
          root.scrollBy({ top: dy, left: 0, behavior: 'instant' });
        } catch (_err) {
          root.scrollBy(0, dy);
        }
      };
      const computeStickyTop = () => {
        const tableEl = typeof lineEl.closest === 'function' ? lineEl.closest('table') : null;
        const thead =
          tableEl && typeof tableEl.querySelector === 'function'
            ? tableEl.querySelector('thead')
            : null;
        const theadH = thead && Number.isFinite(thead.offsetHeight) ? thead.offsetHeight : 40;
        let headerBottom = 0;
        if (doc && typeof doc.querySelector === 'function') {
          const headerEl = doc.querySelector('header');
          if (headerEl && typeof headerEl.getBoundingClientRect === 'function') {
            const hr = headerEl.getBoundingClientRect();
            if (hr.top <= 1 && hr.bottom > 0) headerBottom = hr.bottom;
          }
        }
        return Math.max(0, theadH || 0, headerBottom || 0);
      };
      const adjust = () => {
        const currentLine =
          doc && typeof doc.getElementById === 'function'
            ? doc.getElementById(`board-pick-${round}`)
            : lineEl;
        if (!currentLine || typeof currentLine.getBoundingClientRect !== 'function') return;
        const winHeight = Number(root.innerHeight) || 900;
        const trayH =
          refs.compareTray && !refs.compareTray.hidden
            ? Number(refs.compareTray.offsetHeight) || 96
            : 0;
        const bottomReserve = trayH ? trayH + 24 : 0;
        const effectiveBottom = Math.max(240, winHeight - bottomReserve);
        const stickyTop = computeStickyTop();
        const space = Math.max(0, effectiveBottom - stickyTop - 68);
        const dest =
          (Number(root.scrollY) || 0) +
          currentLine.getBoundingClientRect().top -
          stickyTop -
          space * 0.43;
        instantTo(dest);
        if (exact) {
          const prevRow = doc.querySelector
            ? doc.querySelector(`tr.center-board-row[data-display-rank="${pick - 1}"]`)
            : null;
          const nextRow = doc.querySelector
            ? doc.querySelector(`tr.center-board-row[data-display-rank="${pick + 1}"]`)
            : null;
          if (nextRow && nextRow.getBoundingClientRect().bottom > effectiveBottom - 8) {
            instantBy(nextRow.getBoundingClientRect().bottom - effectiveBottom + 16);
          }
          if (prevRow && prevRow.getBoundingClientRect().top < stickyTop + 8) {
            instantBy(prevRow.getBoundingClientRect().top - stickyTop - 12);
          }
        }
      };
      adjust();
      if (typeof root.requestAnimationFrame === 'function') {
        root.requestAnimationFrame(() => adjust());
      }
    }

    function performBoardJump(round, opts = {}) {
      if (!snakeMod || !boardMod) return false;
      const r = Number(round);
      const s = uiState.snakeDraft;
      if (!Number.isInteger(r) || r < 1 || r > s.rounds) {
        uiState.boardNotice = `第 ${round} 轮超出当前设定轮次（1–${s.rounds} 轮）。`;
        uiState.conflictAction = null;
        render();
        return false;
      }
      const p = snakeMod.pickAt(r, s.teams, s.slot);
      const viewState = buildBoardModel();
      const rangeLimit = viewState ? viewState.view.rangeLimit : 400;
      if (p === null || p > rangeLimit) {
        uiState.boardNotice = `第 ${r} 轮签位（总第 ${p} 签）超出当前前 ${rangeLimit} 展示范围，无法定位；签位仍按公式计算，未虚构球员。`;
        uiState.conflictAction =
          rangeLimit < 500 && p <= 500
            ? { action: 'expand-range-500-jump', round: r, label: `切至前 500 并定位第 ${r} 轮` }
            : null;
        render();
        return false;
      }
      if (!opts.forceRank && uiState.sortKey !== 'rank') {
        uiState.boardNotice = `当前按赛季总分排序，个人签位红线与定位已隐藏（第 ${r} 轮 · 总第 ${p} 签）。是否恢复参考排名排序？`;
        uiState.conflictAction = {
          action: 'restore-rank-jump',
          round: r,
          label: '恢复参考排名并跳转',
        };
        render();
        return false;
      }
      const built = buildBoardModel();
      const markers = built ? built.markers : null;
      const atIndex = markers && markers.positions ? markers.positions.get(r) : undefined;
      uiState.snakeDraft = { ...s, jump: r };
      persistBoardPrefs();
      if (atIndex === undefined) {
        uiState.focusedBoardRound = null;
        uiState.focusedBoardPick = null;
        uiState.boardNotice = `第 ${r} 轮（总第 ${p} 签）在当前展示范围或筛选条件下无可见位置（整轮无结果时不绘制虚假红线）。`;
        uiState.conflictAction = {
          action: 'resolve-board-filters-jump',
          round: r,
          label: '解除筛选并跳转',
        };
        render();
        return false;
      }
      const listAt = markers.byIndex.get(atIndex) || [];
      const marker = listAt.find((m) => m.round === r);
      const exact = Boolean(marker && marker.exact);
      emit();
      uiState.focusedBoardRound = r;
      uiState.focusedBoardPick = p;
      uiState.snakeError = '';
      uiState.boardLimit = Math.max(
        uiState.boardLimit || 0,
        Math.min(built.view.rows.length, atIndex + 16)
      );
      if (!exact) {
        uiState.boardNotice = `第 ${r} 轮 · 总第 ${p} 签的原始名次已被当前筛选排除（红线处标记「该名次已筛除」，不给相邻球员误加高亮）。`;
        uiState.conflictAction = {
          action: 'resolve-board-filters-jump',
          round: r,
          label: '解除筛选并查看该球员',
        };
      } else {
        if (!opts.keepNotice) uiState.boardNotice = '';
        uiState.conflictAction = null;
      }
      render();
      scrollBoardToRound(r, p, exact);
      return true;
    }

    function resolveBoardFiltersForRound(round) {
      uiState.positions = [];
      uiState.team = 'ALL';
      uiState.query = '';
      uiState.boardRefRound = 'ALL';
      uiState.boardByeWeek = null;
      uiState.boardFollowOnly = false;
      uiState.sortKey = 'rank';
      uiState.sortDir = 'asc';
      uiState.boardNotice = '';
      uiState.conflictAction = null;
      if (refs.search) refs.search.value = '';
      if (refs.team) refs.team.value = 'ALL';
      if (Number.isInteger(round) && snakeMod) {
        const p = snakeMod.pickAt(round, uiState.snakeDraft.teams, uiState.snakeDraft.slot);
        const curLimit = uiState.boardRange === 'all' ? 500 : Number(uiState.boardRange);
        if (p !== null && p > curLimit && p <= 500) uiState.boardRange = 500;
      }
    }

    function handleBoardClick(hit, event) {
      const action = hit.getAttribute('data-board-action');
      if (action === 'toggle-settings') {
        if (event && typeof event.preventDefault === 'function') event.preventDefault();
        uiState.draftSettingsOpen = !uiState.draftSettingsOpen;
        persistBoardPrefs();
        render();
        return;
      }
      if (action === 'rail-prev' || action === 'rail-next') {
        const railEl =
          doc && typeof doc.getElementById === 'function'
            ? doc.getElementById('center-pick-rail')
            : null;
        if (railEl) {
          const delta = action === 'rail-prev' ? -280 : 280;
          if (typeof railEl.scrollBy === 'function')
            railEl.scrollBy({ left: delta, behavior: 'smooth' });
          else railEl.scrollLeft = (railEl.scrollLeft || 0) + delta;
        }
        return;
      }
      if (action === 'jump-pick' && uiState.sharedDraft) {
        const round = Number(hit.getAttribute('data-board-round'));
        uiState.snakeDraft = { ...uiState.snakeDraft, jump: round };
        persistBoardPrefs();
        uiState.sortKey = 'rank';
        uiState.sortDir = 'asc';
        uiState.boardNotice = '';
        render();
        const target = doc?.getElementById('board-pick-' + round);
        if (target) {
          target.scrollIntoView?.({ block: 'center' });
          target.classList?.add('is-focused');
        } else {
          uiState.boardNotice = '当前名单没有该轮可定位的参考排名';
          render();
        }
        return;
      }
      if (action === 'jump-pick') {
        performBoardJump(Number(hit.getAttribute('data-board-round')));
        return;
      }
      if (action === 'restore-rank' || action === 'restore-rank-jump') {
        uiState.sortKey = 'rank';
        uiState.sortDir = 'asc';
        uiState.boardNotice = '';
        uiState.conflictAction = null;
        emit();
        if (action === 'restore-rank-jump')
          performBoardJump(Number(hit.getAttribute('data-board-round')), { forceRank: true });
        else render();
        return;
      }
      if (action === 'expand-range-500-jump') {
        uiState.boardRange = 500;
        emit();
        performBoardJump(Number(hit.getAttribute('data-board-round')), {
          forceRank: uiState.sortKey === 'rank',
        });
        return;
      }
      if (action === 'resolve-board-filters-jump') {
        const r = Number(hit.getAttribute('data-board-round'));
        resolveBoardFiltersForRound(r);
        emit();
        performBoardJump(r, { forceRank: true });
        return;
      }
      if (action === 'clear-board-filters') {
        uiState.positions = [];
        uiState.team = 'ALL';
        uiState.query = '';
        uiState.boardRefRound = 'ALL';
        uiState.boardByeWeek = null;
        uiState.boardFollowOnly = false;
        uiState.boardNotice = '';
        uiState.conflictAction = null;
        if (refs.search) refs.search.value = '';
        if (refs.team) refs.team.value = 'ALL';
        emit();
        render();
        return;
      }
      if (action === 'board-range') {
        uiState.boardRange = boardMod.normalizeBoardRange(hit.getAttribute('data-board-range'));
        uiState.boardNotice = '';
        uiState.conflictAction = null;
        emit();
        render();
        return;
      }
      if (action === 'sort') {
        const key = hit.getAttribute('data-board-sort');
        if (!BOARD_SORT_KEYS.includes(key)) return;
        if (uiState.sortKey === key) uiState.sortDir = uiState.sortDir === 'asc' ? 'desc' : 'asc';
        else {
          uiState.sortKey = key;
          uiState.sortDir = defaultDirForScope(SCOPE_BOARD, key) || 'asc';
        }
        uiState.focusedBoardRound = null;
        emit();
        render();
        return;
      }
      if (action === 'follow-only') {
        uiState.boardFollowOnly = !uiState.boardFollowOnly;
        emit();
        render();
        return;
      }
      if (action === 'goto-scope') {
        const next = normalizeScope(hit.getAttribute('data-board-scope'));
        applyScopeChange(next);
        emit();
        render();
        if (typeof options.onScopeChange === 'function') options.onScopeChange(next);
        return;
      }
      if (action === 'detail') {
        uiState.boardDetailEspn = String(hit.getAttribute('data-board-key') || '');
        render();
        return;
      }
      if (action === 'close-detail') {
        uiState.boardDetailEspn = '';
        render();
        return;
      }
      if (action === 'retry') {
        if (typeof options.onRetryReference === 'function') options.onRetryReference();
      }
    }

    function render() {
      const model = latestModel;
      refs.status?.setAttribute?.(
        'data-quiet',
        uiState.scope === SCOPE_ATLAS && model?.rulesState === 'ready' ? '1' : '0'
      );
      if (!model) {
        renderViewUi();
        return;
      }
      reconcileCompareStore();
      renderViewUi();
      ensureWeeklyLoaded();
      renderWeeklyStatus();
      const scope = uiState.scope;
      if (uiState.subPos !== 'ALL' && !subPosApplicable(model.league, uiState.positions)) {
        uiState.subPos = 'ALL';
      }
      const material = el('center-material');
      if (material) material.hidden = isPanelScope(scope);
      if (isPanelScope(scope)) {
        if (refs.tableWrap && typeof refs.tableWrap.setAttribute === 'function') {
          refs.tableWrap.setAttribute('data-view-active', '0');
        }
        renderScopeTabs();
        if (rootEl.classList) {
          if (typeof rootEl.classList.remove === 'function')
            rootEl.classList.remove('is-base-scope');
        }
        if (refs.search && refs.search.value !== uiState.query) refs.search.value = uiState.query;
        renderPanelScope(scope);
        updateViewScrollIndicators();
        return;
      }
      if (refs.tableWrap) refs.tableWrap.hidden = false;
      if (refs.draftSetup) {
        refs.draftSetup.hidden = true;
        refs.draftSetup.innerHTML = '';
      }
      if (refs.recapPanel) {
        refs.recapPanel.hidden = true;
        refs.recapPanel.innerHTML = '';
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
      if (scope === SCOPE_ATLAS && viewEnabled && baseModel) {
        const keys = new Set(
          scopeRows.flatMap((r) => [r.id, r.espnId].filter(Boolean).map(String))
        );
        const extras = baseModel.rows
          .filter(
            (r) =>
              r.status !== 'atlas' &&
              ![r.playerKey, r.espnId, r.atlasId].some((k) => k && keys.has(String(k)))
          )
          .map((r) => ({ ...r, id: r.playerKey, extra: true, valid: false, rank: null }));
        scopeRows = scopeRows.concat(extras);
        activeModel = { ...model, rows: scopeRows };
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
        if (atlasDst()) {
          const records = weeklyDocUsable() ? Object.values(latestWeekly.doc.dst || {}) : [];
          scopeRows = records.length
            ? records
                .map((r) => {
                  const total = Number(r.validPoints.reduce((a, b) => a + b, 0).toFixed(2));
                  return {
                    id: r.key,
                    playerKey: r.key,
                    espnId: r.espnId,
                    dstTeam: true,
                    name: r.name,
                    team: r.team,
                    pos: 'D/ST',
                    status: 'team_entity',
                    entityType: 'team_entity',
                    valid: true,
                    total,
                    games: r.validPoints.length,
                    ppg: total / r.validPoints.length,
                    bye: r.entries.find((e) => e.status === 'bye')?.week,
                  };
                })
                .sort(rankComparator)
            : scopeRows.filter((r) => r.status === 'team_entity');
          if (records.length)
            applyCompetitionRanks(scopeRows, (r, rank) => {
              r.rank = rank;
              r.posRank = rank;
            });
        }
        if (viewEnabled && baseModel && !atlasDst()) {
          if (uiState.baseFilter === 'atlas') scopeRows = scopeRows.filter((r) => !r.extra);
          if (uiState.baseFilter === 'base')
            scopeRows = scopeRows.filter((r) => r.status === 'base_only');
        }
        matched = filterCenterRows(scopeRows, uiState, {
          league: model.league,
          eligibilityScope: model.eligibilityScope,
        });
        for (const row of activeModel.rows) posCounts[row.pos] = (posCounts[row.pos] || 0) + 1;
      }
      sharedMarkers = null;
      if (uiState.sharedDraft) {
        const first = !boardPrefsHydratedFor;
        matched = draftRows(matched);
        if (first) emit();
      }
      const sorted = viewTableActive()
        ? sortViewMainRows(matched)
        : sortCenterRows(matched, { key: uiState.sortKey, dir: uiState.sortDir });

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
        if (refs.baseDetail) {
          refs.baseDetail.hidden = true;
          refs.baseDetail.innerHTML = '';
        }
        if (refs.body) {
          const pendingSpan = viewTableActive() ? 3 + currentViewModel().cols.length : 6;
          refs.body.innerHTML = `<tr><td colspan="${pendingSpan}" class="empty-state center-empty">${esc(pendingText)}</td></tr>`;
        }
        updateClearButtons(scope);
        renderCompareTray();
        return;
      }

      if (scope === SCOPE_BASE) {
        if (refs.status) refs.status.textContent = baseStatusText();
        if (refs.summary) refs.summary.textContent = baseSummaryText(model, matched);
      } else {
        if (refs.status) {
          refs.status.textContent = rulesStatusText(model);
        }
        if (refs.summary)
          refs.summary.textContent = atlasDst()
            ? `D/ST · 团队独立排名 · ${matched.length} 支球队 · W1–W14 静态快照（不随周报更新）`
            : summaryText(model, matched);
      }
      renderBaseFilters();
      renderPosTabs(activeModel.rows, posCounts);
      renderHighlightNote(activeModel.rows);
      if (uiState.sharedDraft) draftTools(sorted);
      renderRows(activeModel, sorted, matched, scope);
      renderBaseDetail();
      updateClearButtons(scope);
      renderCompareTray();
      updateViewScrollIndicators();
    }

    function renderLoadError() {
      refs.status?.setAttribute?.('data-quiet', '0');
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

    function handleViewClick(action, hit) {
      if (!viewEnabled) return;
      if (action === 'view-menu-toggle') {
        uiState.viewMenuOpen = !uiState.viewMenuOpen;
        renderViewUi();
        return;
      }
      if (action === 'view-select') {
        selectViewById(String(hit.getAttribute('data-view-id') || ''));
        return;
      }
      if (action === 'view-new') {
        openViewEditor(viewStore.buildDraft(null));
        return;
      }
      if (action === 'view-edit') {
        const cur = currentViewModel();
        const draft = viewStore.buildDraft(cur.id);
        if (!draft.editId) draft.name = `${cur.name} 自定义`;
        openViewEditor(draft);
        return;
      }
      if (action === 'view-set-default-current') {
        const res = viewStore.setDefault(viewStore.getCurrentId());
        if (!res.ok) viewStore.setNotice(res.error);
        uiState.viewMenuOpen = false;
        renderViewUi();
        focusViewTrigger();
        return;
      }
      if (action === 'view-restore-general') {
        const y = saveScrollPosition();
        viewStore.restoreGeneral();
        uiState.viewEditor = null;
        uiState.viewMenuOpen = false;
        afterActiveViewChanged(true);
        restoreScrollPosition(y);
        focusViewTrigger();
        return;
      }
      if (action === 'view-delete-current') {
        const cur = currentViewModel();
        const res = viewStore.deleteView(cur.id);
        if (!res.ok) {
          viewStore.setNotice(res.error);
          renderViewUi();
          return;
        }
        const y = saveScrollPosition();
        afterActiveViewChanged(true);
        restoreScrollPosition(y);
        focusViewTrigger();
        return;
      }
      if (action === 'view-dismiss-notice') {
        viewStore.clearNotice();
        viewWarningsDismissed = true;
        renderViewUi();
        focusViewTrigger();
        return;
      }
      if (!uiState.viewEditor) return;
      const draft = uiState.viewEditor;
      if (action === 'view-cancel' || action === 'view-backdrop') {
        closeViewEditor(true);
        return;
      }
      if (action === 'view-locked-col') {
        const fid = String(hit.getAttribute('data-fixed-id') || '');
        uiState.viewEditorError = viewMod.fixedColLockReason(fid);
        pendingViewFocusSelector = `[data-center-action="view-locked-col"][data-fixed-id="${fid}"]`;
        renderViewUi();
        return;
      }
      if (action === 'view-toggle-field') {
        const fid = String(hit.getAttribute('data-field-id') || '');
        if (viewMod.FIXED_COL_IDS.includes(fid)) {
          uiState.viewEditorError = viewMod.fixedColLockReason(fid);
          renderViewUi();
          return;
        }
        const idx = draft.cols.indexOf(fid);
        if (idx >= 0) draft.cols.splice(idx, 1);
        else if (viewMod.FIELD_MAP[fid]) draft.cols.push(fid);
        uiState.viewEditorError = '';
        pendingViewFocusSelector = `[data-center-action="view-toggle-field"][data-field-id="${fid}"]`;
        renderViewUi();
        return;
      }
      if (action === 'view-remove-field') {
        const fid = String(hit.getAttribute('data-field-id') || '');
        const idx = draft.cols.indexOf(fid);
        if (idx >= 0) draft.cols.splice(idx, 1);
        uiState.viewEditorError = '';
        const nextFocusFid = draft.cols[Math.min(Math.max(idx, 0), draft.cols.length - 1)];
        pendingViewFocusSelector = nextFocusFid
          ? `[data-center-action="view-remove-field"][data-field-id="${nextFocusFid}"]`
          : '[data-center-action="view-toggle-field"]';
        renderViewUi();
        return;
      }
      if (action === 'view-move-up' || action === 'view-move-down') {
        const fid = String(hit.getAttribute('data-field-id') || '');
        const idx = draft.cols.indexOf(fid);
        const nextIdx = idx + (action === 'view-move-up' ? -1 : 1);
        if (idx >= 0 && nextIdx >= 0 && nextIdx < draft.cols.length) {
          const copy = draft.cols.slice();
          copy[idx] = copy[nextIdx];
          copy[nextIdx] = fid;
          draft.cols = copy;
        }
        uiState.viewEditorError = '';
        const focusAction =
          action === 'view-move-up' && nextIdx <= 0
            ? 'view-move-down'
            : action === 'view-move-down' && nextIdx >= draft.cols.length - 1
              ? 'view-move-up'
              : action;
        pendingViewFocusSelector = `[data-center-action="${focusAction}"][data-field-id="${fid}"]`;
        renderViewUi();
        return;
      }
      if (action === 'view-save' || action === 'view-save-as') {
        const nameEl = doc.getElementById('center-view-name');
        if (nameEl) draft.name = String(nameEl.value ?? '');
        const res = viewStore.saveDraft(draft, action === 'view-save-as' ? 'saveAs' : 'save');
        if (!res.ok) {
          uiState.viewEditorError = res.error;
          pendingViewFocusSelector = '';
          renderViewUi();
          const input = doc.getElementById('center-view-name');
          if (input && typeof input.focus === 'function') input.focus({ preventScroll: true });
          return;
        }
        const y = saveScrollPosition();
        closeViewEditor(false);
        afterActiveViewChanged(true);
        restoreScrollPosition(y);
        focusViewTrigger();
        return;
      }
      if (action === 'view-delete-editor') {
        const editId = draft.editId;
        if (!editId) {
          uiState.viewEditorError =
            '内置视图或未保存的新视图不可删除；如需恢复标准列请使用「恢复综合信息」。';
          renderViewUi();
          return;
        }
        const res = viewStore.deleteView(editId);
        if (!res.ok) {
          uiState.viewEditorError = res.error;
          renderViewUi();
          return;
        }
        const y = saveScrollPosition();
        closeViewEditor(false);
        afterActiveViewChanged(true);
        restoreScrollPosition(y);
        focusViewTrigger();
      }
    }

    function onClick(event) {
      const target = event?.target;
      const boardHit =
        target && typeof target.closest === 'function'
          ? target.closest('[data-board-action]')
          : null;
      if (boardHit) {
        handleBoardClick(boardHit, event);
        return;
      }
      const hit =
        target && typeof target.closest === 'function'
          ? target.closest('[data-center-action]')
          : null;
      if (!hit) return;
      const action = hit.getAttribute('data-center-action');
      if (action === 'fixture') {
        const output = hit.closest('td')?.querySelector('.fixture-info');
        if (output) output.textContent = hit.getAttribute('aria-label');
        return;
      }
      if (action === 'parts-fold') {
        expandedPosition = expandedPosition === singlePosition() ? '' : singlePosition();
        reconcileViewSort();
        render();
        rootEl
          .querySelector?.('[data-center-action="parts-fold"]')
          ?.focus?.({ preventScroll: true });
        return;
      }
      if (action && action.indexOf('weekly-') === 0) {
        if (handleWeekClick(action, hit)) return;
      }
      if (viewEnabled && action && action.indexOf('view-') === 0) {
        handleViewClick(action, hit);
        return;
      }
      if (action === 'player') {
        const id = hit.getAttribute('data-center-player-id') || '';
        if (typeof options.onPlayerNavigate === 'function')
          options.onPlayerNavigate(
            id,
            {
              viewId: viewStore?.getCurrentId(),
              sortKey: uiState.sortKey,
              sortDir: uiState.sortDir,
              offset: refs.tableWrap?.scrollLeft || 0,
              material: !!el('center-material')?.open,
              candidates: Array.from(
                refs.body?.querySelectorAll?.('a.center-player-link[data-center-player-id]') || [],
                (a) => a.getAttribute('data-center-player-id')
              ),
            },
            event,
            hit
          );
        return;
      }
      const selector = dataSelector(hit);
      if (action === 'base-detail') {
        uiState.selectedBaseKey = String(hit.getAttribute('data-center-player-id') || '');
        uiState.followNotice = '';
        render();
        return;
      }
      if (action === 'close-base-detail') {
        uiState.selectedBaseKey = '';
        uiState.followNotice = '';
        render();
        return;
      }
      if (action === 'toggle-follow') {
        const key = String(hit.getAttribute('data-base-key') || '');
        const info = {
          name: hit.getAttribute('data-name') || '',
          position: hit.getAttribute('data-pos') || '',
        };
        if (followStore && key) {
          const list = followStore.toggleFollow(key, info);
          uiState.followNotice = list.includes(key) ? '已加入关注' : '已取消关注';
        }
        render();
        return;
      }
      if (
        action === 'toggle-compare' ||
        action === 'compare-check' ||
        action === 'remove-compare'
      ) {
        const key = String(hit.getAttribute('data-base-key') || '');
        const info = {
          name: hit.getAttribute('data-name') || '',
          position: hit.getAttribute('data-pos') || '',
        };
        handleCompareToggleAction(key, info, {
          hit,
          forceRemove: action === 'remove-compare',
        });
        return;
      }
      if (action === 'compare-toggle') {
        uiState.compareOpen = !uiState.compareOpen;
        uiState.compareNotice = '';
        render();
        return;
      }
      if (action === 'close-compare') {
        uiState.compareOpen = false;
        render();
        if (refs.compareToggle && typeof refs.compareToggle.focus === 'function') {
          refs.compareToggle.focus({ preventScroll: true });
        }
        return;
      }
      if (action === 'start-compare') {
        openComparePanel(hit);
        return;
      }
      if (action === 'close-compare-panel') {
        closeComparePanel();
        return;
      }
      if (action === 'back-to-select') {
        closeComparePanel({ toSelect: true });
        return;
      }
      if (action === 'clear-compare') {
        if (followStore) {
          followStore.clearCompare();
          uiState.compareNotice = '';
          uiState.followNotice = '已清空对比';
        }
        render();
        return;
      }
      if (action === 'mode') {
        const mode = String(hit.getAttribute('data-center-mode') || '').trim();
        if (viewEnabled && (mode === 'season' || mode === 'draft')) {
          switchShared(mode === 'draft');
          return;
        }
        let next = uiState.scope;
        if (mode === 'season') next = isPanelScope(uiState.scope) ? SCOPE_ATLAS : uiState.scope;
        else if (mode === 'draft') next = isPanelScope(uiState.scope) ? uiState.scope : SCOPE_BOARD;
        if (next === uiState.scope) return;
        applyScopeChange(next);
        emit();
        render();
        if (typeof options.onScopeChange === 'function') options.onScopeChange(next);
        return;
      }
      if (action === 'recap-detail') {
        uiState.recapDetailKey =
          String(hit.getAttribute('data-recap-key') || '') ||
          `event:${String(hit.getAttribute('data-recap-detail') || '')}`;
        render();
        return;
      }
      if (action === 'close-recap-detail') {
        uiState.recapDetailKey = '';
        render();
        return;
      }
      if (action === 'recap-league') {
        const nextLeague = normalizeRecapLeague(hit.getAttribute('data-recap-league'));
        if (nextLeague !== uiState.league) {
          savedLeagueFilters[uiState.league] = {
            round: uiState.round,
            recapTeam: uiState.recapTeam,
            recapHighlight: uiState.recapHighlight,
            bidMin: uiState.bidMin,
            bidMax: uiState.bidMax,
            priceSort: uiState.priceSort,
            positions: [...uiState.positions],
          };
          const restored = savedLeagueFilters[nextLeague] || {};
          uiState.league = nextLeague;
          uiState.round = normalizeRecapRound(restored.round);
          uiState.recapTeam = normalizeRecapTeam(restored.recapTeam);
          uiState.recapHighlight = normalizeRecapTeam(restored.recapHighlight);
          uiState.bidMin = normalizeBidBound(restored.bidMin);
          uiState.bidMax = normalizeBidBound(restored.bidMax);
          uiState.priceSort = normalizePriceSort(restored.priceSort);
          uiState.recapDetailKey = '';
          // 轮次/成交价等专属条件按联盟分别记忆；共用搜索与位置保留（新联盟无记忆位置时保留共用值）
          if (Array.isArray(restored.positions) && restored.positions.length)
            uiState.positions = normalizePositionsForScope(restored.positions, uiState.scope);
          emit();
          render();
        }
        return;
      }
      if (action === 'recap-price-sort') {
        uiState.priceSort = normalizePriceSort(hit.getAttribute('data-recap-sort'));
        emit();
        render();
        return;
      }
      if (action === 'range') {
        uiState.range = normalizeDisplayRange(hit.getAttribute('data-center-range'));
        emit();
        render();
        return;
      }
      if (action === 'sort') {
        const key = hit.getAttribute('data-center-sort-btn');
        const allowedSortKeys = viewEnabled
          ? activeViewSortKeys()
          : sortableKeysForScope(uiState.scope);
        if (!allowedSortKeys.includes(key)) return;
        if (uiState.sortKey === key) uiState.sortDir = uiState.sortDir === 'asc' ? 'desc' : 'asc';
        else {
          uiState.sortKey = key;
          uiState.sortDir = viewEnabled
            ? defaultDirForViewKey(key)
            : defaultDirForScope(uiState.scope, key) || 'asc';
        }
        emit();
        render();
        refocus(hit, selector);
        return;
      }
      if (action === 'scope') {
        const next = normalizeScope(hit.getAttribute('data-center-scope'));
        if (next === SCOPE_ATLAS && isPanelScope(uiState.scope) && viewEnabled) {
          switchShared(true);
          return;
        }
        if (next === uiState.scope) return;
        applyScopeChange(next);
        emit();
        render();
        if (typeof options.onScopeChange === 'function') options.onScopeChange(next);
        refocus(hit, selector);
        return;
      }
      if (action === 'base-filter') {
        const next = normalizeBaseFilter(hit.getAttribute('data-center-base-filter'));
        if (next === uiState.baseFilter && !atlasDst()) return;
        if (uiState.scope === SCOPE_ATLAS) {
          if (next === 'dst' || atlasDst()) {
            uiState.positions = [];
            uiState.subPos = 'ALL';
          }
          uiState.selectedBaseKey = '';
        }
        uiState.baseFilter = next;
        if (viewEnabled) reconcileViewSort();
        emit();
        render();
        refocus(hit, selector);
        return;
      }
      if (action === 'pos') {
        expandedPosition = '';
        const pos = String(hit.getAttribute('data-center-pos') || 'ALL').toUpperCase();
        if (atlasDst() && pos !== 'D/ST') uiState.positions = [];
        if (uiState.scope === SCOPE_ATLAS && (pos === 'D/ST' || uiState.baseFilter === 'dst'))
          uiState.baseFilter = 'all';
        if (pos === 'ALL') uiState.positions = [];
        else if (uiState.positions.includes(pos))
          uiState.positions = uiState.positions.filter((item) => item !== pos);
        else
          uiState.positions = normalizePositionsForScope(
            [...uiState.positions, pos],
            uiState.scope
          );
        uiState.subPos = 'ALL';
        if (viewEnabled) reconcileViewSort();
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
        uiState.range = DEFAULT_RANGE;
        uiState.priceSort = '';
        uiState.round = '';
        uiState.recapTeam = '';
        uiState.recapHighlight = '';
        uiState.bidMin = null;
        uiState.bidMax = null;
        uiState.recapDetailKey = '';
        uiState.snake = { ...SNAKE_DEFAULT };
        uiState.boardRange = boardMod ? boardMod.BOARD_DEFAULT_RANGE : 400;
        uiState.boardRefRound = 'ALL';
        uiState.boardByeWeek = null;
        uiState.boardFollowOnly = false;
        uiState.boardDetailEspn = '';
        uiState.boardNotice = '';
        uiState.conflictAction = null;
        uiState.selectedBaseKey = '';
        uiState.followNotice = '';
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
      if (action === 'retry-recap') {
        if (typeof options.onRetryRecap === 'function') options.onRetryRecap(uiState.league);
      }
      if (action === 'retry-snapshot') {
        if (typeof options.onRetrySnapshot === 'function') options.onRetrySnapshot();
      }
    }

    function applyScopeChange(next) {
      uiState.scrollHintDismissed = false;
      const previousScope = uiState.scope;
      uiState.sharedDraft = false;
      uiState.scope = normalizeScope(next);
      uiState.viewMenuOpen = false;
      const sortKeys = viewEnabled ? activeViewSortKeys() : sortableKeysForScope(uiState.scope);
      if (!sortKeys.includes(uiState.sortKey)) {
        const fallback = viewEnabled
          ? defaultViewSortForScope(uiState.scope)
          : defaultSortForScope(uiState.scope);
        uiState.sortKey = fallback.key;
        uiState.sortDir = fallback.dir;
      }
      // 共用位置筛选跨模式保留（不可用于新范围的 D/ST 等由 normalize 剔除）
      uiState.positions = normalizePositionsForScope(uiState.positions, uiState.scope);
      uiState.subPos = 'ALL';
      uiState.selectedBaseKey = '';
      uiState.followNotice = '';
      uiState.recapDetailKey = '';
      uiState.boardDetailEspn = '';
      if (uiState.scope !== SCOPE_BOARD) {
        uiState.boardNotice = '';
        uiState.conflictAction = null;
      }
      if (
        isPanelScope(uiState.scope) &&
        uiState.scope !== SCOPE_BOARD &&
        !isPanelScope(previousScope)
      ) {
        uiState.team = 'ALL';
      }
      if (uiState.scope !== SCOPE_BASE) uiState.baseFilter = 'all';
    }

    function onInput(event) {
      if (
        viewEnabled &&
        uiState.viewEditor &&
        event?.target &&
        typeof event.target.getAttribute === 'function' &&
        event.target.getAttribute('data-view-name-input')
      ) {
        uiState.viewEditor.name = String(event.target.value ?? '');
        return;
      }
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
      const target = event?.target;
      if (
        viewEnabled &&
        uiState.viewEditor &&
        target &&
        typeof target.getAttribute === 'function' &&
        target.getAttribute('data-view-default-input')
      ) {
        uiState.viewEditor.isDefault = Boolean(target.checked);
        return;
      }
      if (refs.team && target === refs.team) {
        const team = String(refs.team.value || 'ALL').toUpperCase();
        if (team === uiState.team) return;
        uiState.team = team;
        emit();
        render();
        return;
      }
      if (!target || typeof target.getAttribute !== 'function') return;
      const boardSnakeField = target.getAttribute('data-board-snake');
      if (boardSnakeField && snakeMod) {
        const res = snakeMod.validateSnakePatch(
          { [boardSnakeField]: String(target.value ?? '').trim() },
          uiState.snakeDraft
        );
        if (!res.ok) {
          uiState.snakeError = res.error || '输入不合法，已拒绝修改';
          render();
          return;
        }
        uiState.snakeDraft = res.settings;
        uiState.snakeError = '';
        uiState.focusedBoardRound = null;
        uiState.focusedBoardPick = null;
        uiState.boardNotice = res.clampedSlot
          ? `联盟人数减少，个人顺位已自动收至第 ${res.settings.teams} 位（原超界顺位不再保留）。`
          : '';
        uiState.conflictAction = null;
        persistBoardPrefs();
        emit();
        render();
        if (
          !uiState.sharedDraft &&
          uiState.sortKey === 'rank' &&
          !uiState.query &&
          !uiState.positions.length &&
          uiState.team === 'ALL' &&
          uiState.boardRefRound === 'ALL' &&
          !uiState.boardByeWeek &&
          !uiState.boardFollowOnly &&
          uiState.snakeDraft.jump <= uiState.snakeDraft.rounds
        ) {
          performBoardJump(uiState.snakeDraft.jump || 1, { forceRank: true, keepNotice: true });
        }
        return;
      }
      const boardFilter = target.getAttribute('data-board-filter');
      if (boardFilter && boardMod) {
        if (boardFilter === 'refRound') {
          uiState.boardRefRound = boardMod.normalizeBoardRefRound(target.value);
        } else if (boardFilter === 'byeWeek') {
          const w = Number(String(target.value || '').trim());
          uiState.boardByeWeek = Number.isInteger(w) && w > 0 ? w : null;
        } else return;
        emit();
        render();
        return;
      }
      const snakeField = target.getAttribute('data-snake-field');
      if (snakeField && ['teams', 'slot', 'rounds', 'jump'].includes(snakeField)) {
        const raw = String(target.value ?? '').trim();
        const num = raw === '' ? '' : Number(raw);
        uiState.snake = { ...uiState.snake, [snakeField]: num };
        emit();
        render();
        return;
      }
      const filter = target.getAttribute('data-recap-filter');
      if (!filter) return;
      const value = String(target.value ?? '').trim();
      if (filter === 'round') {
        uiState.round = normalizeRecapRound(value);
        uiState.recapDetailKey = '';
      } else if (filter === 'position') {
        const pos = value.toUpperCase();
        uiState.positions = pos ? normalizePositionsForScope([pos], SCOPE_RECAP) : [];
        uiState.recapDetailKey = '';
      } else if (filter === 'team') {
        uiState.recapTeam = normalizeRecapTeam(value);
        uiState.recapDetailKey = '';
      } else if (filter === 'highlightTeam') {
        uiState.recapHighlight = normalizeRecapTeam(value);
      } else if (filter === 'bidMin') {
        uiState.bidMin = normalizeBidBound(value);
        uiState.recapDetailKey = '';
      } else if (filter === 'bidMax') {
        uiState.bidMax = normalizeBidBound(value);
        uiState.recapDetailKey = '';
      } else {
        return;
      }
      emit();
      render();
    }

    function onScroll() {
      if (viewEnabled && !viewNameTipFromFocus) hideViewNameTip();
      if (uiState.scope === SCOPE_BOARD) {
        if (!boardMod || !referenceDisplayAllowed(latestReference.doc)) return;
        if (uiState.boardLimit >= boardFilteredTotal) return;
        const docEl = root.document && root.document.documentElement;
        if (!docEl || !Number.isFinite(Number(root.innerHeight))) return;
        const y = Number(root.scrollY) || 0;
        if (y + Number(root.innerHeight) >= Number(docEl.scrollHeight || 0) - 320) {
          uiState.boardLimit += boardMod.BOARD_PAGE;
          render();
        }
        return;
      }
      if (uiState.scope !== SCOPE_RANK || !uiState.snapshotLimit) return;
      const doc = latestSnapshot && latestSnapshot.status === 'ready' ? latestSnapshot.doc : null;
      if (!doc || doc.state !== 'ok' || !Array.isArray(doc.rows)) return;
      const totalRows = doc.rows.length;
      if (uiState.snapshotLimit >= totalRows) return;
      const docEl = root.document && root.document.documentElement;
      if (!docEl || !Number.isFinite(Number(root.innerHeight))) return;
      const y = Number(root.scrollY) || 0;
      if (y + Number(root.innerHeight) >= Number(docEl.scrollHeight || 0) - 320) {
        uiState.snapshotLimit += SNAPSHOT_PAGE;
        render();
      }
    }

    const handledViewKeyEvents = typeof WeakSet === 'function' ? new WeakSet() : null;

    function trapTabInContainer(container, event) {
      if (!container || typeof container.querySelectorAll !== 'function') return;
      const focusables = container.querySelectorAll(
        'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'
      );
      if (!focusables || !focusables.length) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = doc.activeElement;
      if (event.shiftKey && (active === first || active === container)) {
        if (typeof event.preventDefault === 'function') event.preventDefault();
        last.focus({ preventScroll: true });
      } else if (!event.shiftKey && active === last) {
        if (typeof event.preventDefault === 'function') event.preventDefault();
        first.focus({ preventScroll: true });
      }
    }

    function focusMenuItemRelative(delta) {
      if (!refs.viewMenu || typeof refs.viewMenu.querySelectorAll !== 'function') return;
      const items = refs.viewMenu.querySelectorAll('[role="menuitemradio"], .center-view-action');
      if (!items || !items.length) return;
      let idx = -1;
      for (let i = 0; i < items.length; i += 1) {
        if (items[i] === doc.activeElement) {
          idx = i;
          break;
        }
      }
      const next =
        idx < 0 ? (delta > 0 ? 0 : items.length - 1) : (idx + delta + items.length) % items.length;
      if (typeof items[next].focus === 'function') items[next].focus({ preventScroll: true });
    }

    function onKeydown(event) {
      if (uiState.weekDialog) {
        if (!event) return;
        if (handledViewKeyEvents) {
          if (handledViewKeyEvents.has(event)) return;
          handledViewKeyEvents.add(event);
        }
        if (event.key === 'Escape') {
          if (typeof event.preventDefault === 'function') event.preventDefault();
          if (typeof event.stopPropagation === 'function') event.stopPropagation();
          closeWeekDialog(true);
          return;
        }
        if (event.key === 'Tab') {
          trapTabInContainer(refs.weekDialog, event);
          return;
        }
        return;
      }
      if (viewEnabled && event) {
        if (handledViewKeyEvents && handledViewKeyEvents.has(event)) return;
        if (uiState.viewEditor) {
          if (handledViewKeyEvents) handledViewKeyEvents.add(event);
          if (event.key === 'Escape') {
            if (typeof event.preventDefault === 'function') event.preventDefault();
            if (typeof event.stopPropagation === 'function') event.stopPropagation();
            closeViewEditor(true);
            return;
          }
          if (event.key === 'Tab') trapTabInContainer(refs.viewEditor, event);
          return;
        }
        if (uiState.viewMenuOpen && !uiState.comparePanelOpen) {
          if (event.key === 'Escape') {
            if (handledViewKeyEvents) handledViewKeyEvents.add(event);
            if (typeof event.preventDefault === 'function') event.preventDefault();
            if (typeof event.stopPropagation === 'function') event.stopPropagation();
            uiState.viewMenuOpen = false;
            renderViewUi();
            focusViewTrigger();
            return;
          }
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            if (handledViewKeyEvents) handledViewKeyEvents.add(event);
            if (typeof event.preventDefault === 'function') event.preventDefault();
            focusMenuItemRelative(event.key === 'ArrowDown' ? 1 : -1);
            return;
          }
        }
        if (
          !uiState.viewMenuOpen &&
          event.key === 'ArrowDown' &&
          event.target &&
          event.target.id === 'center-view-trigger'
        ) {
          if (handledViewKeyEvents) handledViewKeyEvents.add(event);
          if (typeof event.preventDefault === 'function') event.preventDefault();
          uiState.viewMenuOpen = true;
          renderViewUi();
          focusMenuItemRelative(1);
          return;
        }
      }
      if (!uiState.comparePanelOpen) return;
      if (event && event.key === 'Escape') {
        if (typeof event.preventDefault === 'function') event.preventDefault();
        if (typeof event.stopPropagation === 'function') event.stopPropagation();
        closeComparePanel();
        return;
      }
      if (!event || event.key !== 'Tab' || !refs.comparePanel) return;
      if (typeof refs.comparePanel.querySelectorAll !== 'function') return;
      const focusables = refs.comparePanel.querySelectorAll(
        'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])'
      );
      if (!focusables || !focusables.length) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = doc.activeElement;
      if (event.shiftKey && active === first) {
        if (typeof event.preventDefault === 'function') event.preventDefault();
        last.focus({ preventScroll: true });
      } else if (!event.shiftKey && active === last) {
        if (typeof event.preventDefault === 'function') event.preventDefault();
        first.focus({ preventScroll: true });
      }
    }

    function onDocClick(event) {
      if (!viewEnabled || !uiState.viewMenuOpen) return;
      const target = event ? event.target : null;
      if (target && typeof target.closest === 'function') {
        if (
          target.closest('#center-view-menu') ||
          (target.closest('[data-center-action]') &&
            String(
              target.closest('[data-center-action]').getAttribute('data-center-action') || ''
            ).indexOf('view-') === 0)
        ) {
          return;
        }
      }
      const host = refs.viewMenu;
      const inside =
        host &&
        ((typeof host.contains === 'function' && host.contains(target)) ||
          (target &&
            typeof target.closest === 'function' &&
            Boolean(target.closest('#center-view-menu'))));
      if (!inside) {
        uiState.viewMenuOpen = false;
        renderViewUi();
      }
    }

    function moveDraftFieldTo(fromId, toId) {
      if (!uiState.viewEditor || fromId === toId) return;
      const cols = uiState.viewEditor.cols.slice();
      const fromIdx = cols.indexOf(fromId);
      if (fromIdx < 0) return;
      cols.splice(fromIdx, 1);
      const toIdx = cols.indexOf(toId);
      if (toIdx < 0) return;
      cols.splice(toIdx, 0, fromId);
      uiState.viewEditor.cols = cols;
      uiState.viewEditorError = '';
    }

    function onDragStart(event) {
      if (!viewEnabled || !uiState.viewEditor || !event?.target?.closest) return;
      const item = event.target.closest('[data-view-order-item]');
      if (!item) return;
      viewDragFieldId = String(item.getAttribute('data-field-id') || '');
      if (event.dataTransfer) {
        try {
          event.dataTransfer.setData('text/plain', viewDragFieldId);
          event.dataTransfer.effectAllowed = 'move';
        } catch (_err) {
          // 忽略部分测试桩的 dataTransfer 限制
        }
      }
    }

    function onDragOver(event) {
      if (!viewDragFieldId || !uiState.viewEditor || !event?.target?.closest) return;
      if (event.target.closest('[data-view-order-item]')) {
        if (typeof event.preventDefault === 'function') event.preventDefault();
      }
    }

    function onDrop(event) {
      if (!viewDragFieldId || !uiState.viewEditor || !event?.target?.closest) return;
      const item = event.target.closest('[data-view-order-item]');
      if (!item) return;
      if (typeof event.preventDefault === 'function') event.preventDefault();
      const toId = String(item.getAttribute('data-field-id') || '');
      const movingId = viewDragFieldId;
      viewDragFieldId = '';
      moveDraftFieldTo(movingId, toId);
      pendingViewFocusSelector = `[data-center-action="view-move-up"][data-field-id="${movingId}"]`;
      renderViewUi();
    }

    function onDragEnd() {
      viewDragFieldId = '';
    }

    rootEl.addEventListener(
      'error',
      (event) => {
        const img = event.target;
        if (!img?.matches?.('.dst-emblem img')) return;
        if (img.src.endsWith('/wsh.png')) img.src = img.src.replace('/wsh.png', '/was.png');
        else img.remove();
      },
      true
    );
    rootEl.addEventListener('click', onClick);
    rootEl.addEventListener('input', onInput);
    rootEl.addEventListener('change', onChange);
    rootEl.addEventListener('keydown', onKeydown);
    if (viewEnabled) {
      rootEl.addEventListener('dragstart', onDragStart);
      rootEl.addEventListener('dragover', onDragOver);
      rootEl.addEventListener('drop', onDrop);
      rootEl.addEventListener('dragend', onDragEnd);
      rootEl.addEventListener('pointerdown', onViewNamePointerDown);
      rootEl.addEventListener('pointerup', cancelViewNamePress);
      rootEl.addEventListener('pointercancel', cancelViewNamePress);
      rootEl.addEventListener('pointermove', cancelViewNamePress);
      rootEl.addEventListener('focusin', onViewNameFocusIn);
      rootEl.addEventListener('focusout', onViewNameFocusOut);
      rootEl.addEventListener('click', onViewNameLongPressClick, true);
    }
    if (typeof doc.addEventListener === 'function') {
      doc.addEventListener('keydown', onKeydown);
      if (viewEnabled) doc.addEventListener('pointerdown', onDocClick);
    }
    if (typeof root.addEventListener === 'function') {
      root.addEventListener('scroll', onScroll, { passive: true });
      if (viewEnabled) root.addEventListener('resize', onTableViewportResize, { passive: true });
    }

    function update(input = {}) {
      const index = input.index || null;
      const league = String(input.league || index?.defaultLeague || '');
      const leagueChanged = Boolean(lastLeague && league !== lastLeague);
      if (leagueChanged) {
        uiState.eligibility = [];
        uiState.subPos = 'ALL';
        // 切盟丢弃旧响应：递增 token，旧周分请求即使后到也不会写入新联盟状态
        weeklyToken += 1;
        latestWeekly = { status: 'idle', doc: null, error: null, reason: '', sig: '', key: '' };
        if (uiState.weekDialog) closeWeekDialog(false, true);
      }
      lastLeague = league;

      const recapInput = input.recap && typeof input.recap === 'object' ? input.recap : null;
      if (recapInput) {
        latestRecap = {
          status: recapInput.status || (recapInput.doc ? 'ready' : 'idle'),
          doc: recapInput.doc || null,
          error: recapInput.error || null,
        };
      }
      const snapshotInput =
        input.snapshot && typeof input.snapshot === 'object' ? input.snapshot : null;
      if (snapshotInput) {
        latestSnapshot = {
          status: snapshotInput.status || (snapshotInput.doc ? 'ready' : 'idle'),
          doc: snapshotInput.doc || null,
          error: snapshotInput.error || null,
        };
      }
      const referenceInput =
        input.reference && typeof input.reference === 'object' ? input.reference : null;
      if (referenceInput) {
        latestReference = {
          status: referenceInput.status || (referenceInput.doc ? 'ready' : 'idle'),
          doc: referenceInput.doc || null,
          error: referenceInput.error || null,
        };
      }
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
        rulesVersion: String(input.rulesVersion || ''),
        rulesSource: String(input.rulesSource || ''),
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
      if (refs.tableWrap) refs.tableWrap.scrollLeft = Number(view.offset) || 0;
      const material = el('center-material');
      if (material) material.open = !!view.material;
      const y = Number(view.scrollY);
      if (Number.isFinite(y) && y > 0 && typeof root.scrollTo === 'function') root.scrollTo(0, y);
      const focusId = String(view.focusId || '');
      if (!focusId || !refs.body || typeof refs.body.querySelector !== 'function') return;
      const safeId = focusId.replace(/["\\]/g, '');
      let link = refs.body.querySelector(`[data-center-player-id="${safeId}"]`);
      if (!link && refs.recapPanel && typeof refs.recapPanel.querySelector === 'function') {
        link = refs.recapPanel.querySelector(`[data-center-player-id="${safeId}"]`);
      }
      if (link && typeof link.focus === 'function') link.focus({ preventScroll: true });
    }

    emit();

    function getViewState() {
      if (!viewEnabled) return null;
      const weeklyDoc = latestWeekly.doc;
      const weeklyVisible = Boolean(currentViewNeedsWeekly());
      const dlg = uiState.weekDialog;
      const record = dlg && weeklyDoc && weeklyDoc.byKey ? weeklyDoc.byKey[dlg.key] : null;
      return {
        positions: uiState.positions.slice(),
        currentId: viewStore.getCurrentId(),
        defaultId: viewStore.getDefaultId(),
        currentView: currentViewModel(),
        menuOpen: Boolean(uiState.viewMenuOpen),
        editorOpen: Boolean(uiState.viewEditor),
        draft: uiState.viewEditor
          ? { ...uiState.viewEditor, cols: uiState.viewEditor.cols.slice() }
          : null,
        sortKey: uiState.sortKey,
        sortDir: uiState.sortDir,
        boardAllowed: viewBoardAllowed(),
        warnings: viewStore.getWarnings(),
        notice: viewStore.getNotice(),
        weekly: {
          visible: weeklyVisible,
          status: latestWeekly.status,
          reason: latestWeekly.reason || '',
          key: latestWeekly.key || '',
          docOk: Boolean(weeklyDoc && weeklyDoc.ok !== false),
          docLeague: weeklyDoc?.league || '',
          docSeason: weeklyDoc?.season ?? null,
          settledWeeks: Array.isArray(weeklyDoc?.settledWeeks)
            ? weeklyDoc.settledWeeks.slice()
            : [],
          records: Number(weeklyDoc?.totals?.records) || 0,
          sourceLabel: weeklyDoc?.sourceLabel || '',
          rulesSource: weeklyDoc?.rulesSource || '',
          dialogOpen: Boolean(dlg),
          dialogKey: dlg ? dlg.key : '',
          dialogZoom: dlg ? dlg.zoom : null,
          dialogHasRecord: Boolean(record),
        },
      };
    }

    return { update, showLoadError, restore, getViewState };
  }

  const api = {
    searchExtras,
    POS_ORDER,
    SUBPOS_ORDER,
    COLUMNS,
    DEFAULT_SORT,
    SCOPE_ATLAS,
    SCOPE_BASE,
    SCOPE_BOARD,
    SCOPE_RECAP,
    SCOPE_RANK,
    PANEL_SCOPES,
    BASE_POS_ORDER,
    BASE_COLUMNS,
    BASE_DEFAULT_SORT,
    normalizeText,
    normalizePositions,
    normalizeEligibilityCodes,
    normalizeScope,
    normalizeRecapLeague,
    normalizePriceSort,
    normalizeDisplayRange,
    isPanelScope,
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
