/* JFFL Player Data Center · 2027 选秀排名板块：范围截取与全库搜索（默认前 400，不重编号）。 */
(function (root) {
  'use strict';

  const RANGE_OPTIONS = [100, 200, 300, 400, 500, 'all'];
  const DEFAULT_RANGE = 400;
  const RANGE_LABELS = {
    100: '前 100',
    200: '前 200',
    300: '前 300',
    400: '前 400',
    500: '前 500',
    all: '全部有效排名',
  };

  function normalizeRange(value) {
    if (value === 'all' || value === '全部' || value === '全部有效排名') return 'all';
    const num = Number(value);
    if (RANGE_OPTIONS.includes(num)) return num;
    return DEFAULT_RANGE;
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

  function queryTokens(query) {
    const norm = normalizeText(query);
    return norm ? norm.split(' ').filter(Boolean) : [];
  }

  function normalizeFilterPositions(raw) {
    const list = Array.isArray(raw) ? raw : String(raw ?? '').split(',');
    const out = [];
    for (const item of list) {
      const pos = String(item || '')
        .trim()
        .toUpperCase();
      if (pos && !out.includes(pos)) out.push(pos);
    }
    return out;
  }

  /** 把快照查询结果（query_snapshot 输出）规整为板块行；缺名可用外部索引补齐。 */
  function normalizeRows(rows, options = {}) {
    const lookup = options.lookup && typeof options.lookup === 'object' ? options.lookup : {};
    const seen = new Set();
    const out = [];
    for (const raw of Array.isArray(rows) ? rows : []) {
      if (!raw || typeof raw !== 'object') continue;
      const id = String(raw.sourcePlayerId ?? raw.id ?? '').trim();
      if (!id || seen.has(id)) continue;
      seen.add(id);
      const ref = lookup[id] || {};
      const displayRank =
        Number.isFinite(Number(raw.displayRank)) && raw.displayRank != null
          ? Number(raw.displayRank)
          : null;
      const rawRank =
        Number.isFinite(Number(raw.rawRank)) && raw.rawRank != null ? Number(raw.rawRank) : null;
      const eligible = Array.isArray(raw.eligiblePositions)
        ? raw.eligiblePositions
            .map((p) =>
              String(p || '')
                .trim()
                .toUpperCase()
            )
            .filter(Boolean)
        : [];
      const position = String(raw.position || ref.position || eligible[0] || '').toUpperCase();
      const name = String(raw.name || raw.playerName || ref.name || '').trim() || `ESPN 球员 ${id}`;
      const team = String(raw.teamAtCaptured ?? raw.team ?? '')
        .trim()
        .toUpperCase();
      out.push({
        id,
        name,
        position,
        eligiblePositions: eligible,
        teamAtCaptured: team,
        rawRank,
        displayRank,
        rankStatus: displayRank != null ? 'ranked' : 'unranked',
        adp: raw.adp ?? null,
        referencePrice: raw.referencePrice ?? null,
        currency: raw.currency ?? null,
        missingReason: raw.missingReason ?? null,
        marketMissingReason: raw.marketMissingReason ?? null,
        searchText: normalizeText(
          [name, position, team, id, raw.sourcePlayerId].concat(eligible).join(' ')
        ),
      });
    }
    return out;
  }

  function matchesPositions(row, positions) {
    if (!positions.length) return true;
    const eligible = row.eligiblePositions.length ? row.eligiblePositions : [row.position];
    return positions.some((pos) => pos === row.position || eligible.includes(pos));
  }

  function matchesQuery(row, tokens) {
    const words = row.searchText ? row.searchText.split(' ') : [];
    return tokens.every((token) =>
      words.some((word) => word.startsWith(token) || (token.length >= 3 && word.includes(token)))
    );
  }

  /**
   * 核心规则：范围按原展示排名截取，再做位置/球队筛选，不重新编号；
   * 输入搜索词时改为全库检索（含第 401+ 名与未排名），并标注「范围外」/「未排名」。
   */
  function buildBoard(rows, state = {}) {
    const range = normalizeRange(state.range);
    const positions = normalizeFilterPositions(state.positions);
    const team = String(state.team || 'ALL')
      .trim()
      .toUpperCase();
    const tokens = queryTokens(state.query);
    const queryActive = tokens.length > 0;
    const all = Array.isArray(rows) ? rows : [];
    const rankedAll = all
      .filter((row) => row.rankStatus === 'ranked')
      .sort(
        (a, b) =>
          a.displayRank - b.displayRank ||
          (a.rawRank ?? 0) - (b.rawRank ?? 0) ||
          a.id.localeCompare(b.id)
      );
    const unrankedAll = all
      .filter((row) => row.rankStatus !== 'ranked')
      .sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id));
    const limit = range === 'all' ? rankedAll.length : range;
    const inRangeList = rankedAll.slice(0, limit);
    const inRangeIds = new Set(inRangeList.map((row) => row.id));
    const baseRows = queryActive ? rankedAll.concat(unrankedAll) : inRangeList;
    const filtered = baseRows.filter((row) => {
      if (team !== 'ALL' && row.teamAtCaptured !== team) return false;
      if (!matchesPositions(row, positions)) return false;
      if (queryActive && !matchesQuery(row, tokens)) return false;
      return true;
    });
    const matched = filtered.map((row) => {
      const inRange = inRangeIds.has(row.id);
      let rangeLabel = '';
      if (queryActive) {
        if (row.rankStatus !== 'ranked') rangeLabel = '未排名';
        else if (!inRange) rangeLabel = '范围外';
      }
      return { ...row, inRange, rangeLabel };
    });
    return {
      range,
      rangeLabel: RANGE_LABELS[range] || `前 ${range}`,
      queryActive,
      positions,
      team,
      rankedTotal: rankedAll.length,
      unrankedTotal: unrankedAll.length,
      limitCount: queryActive ? rankedAll.length : limit,
      inRangeCount: matched.filter((row) => row.inRange).length,
      matched,
      truncated: rankedAll.length > limit,
    };
  }

  function emptySnapshotText() {
    return '选秀快照尚未录入';
  }

  function snapshotMetaText(doc) {
    if (!doc || doc.state !== 'ok') return emptySnapshotText();
    const header = doc.header || {};
    return (
      `${header.season ?? '—'} 赛季 · 联盟 ${header.leagueId ?? '—'} · ${header.draftType ?? '—'} · ` +
      `口径 ${header.scoringProfile ?? '—'} · 快照 ${doc.snapshotId ?? '—'} · 记录 ${doc.recordCount ?? 0} 条`
    );
  }

  function missingLabel(row) {
    const parts = [];
    if (row.missingReason) parts.push(`排名缺失：${row.missingReason}`);
    if (row.marketMissingReason) parts.push(`市场缺失：${row.marketMissingReason}`);
    return parts.length ? parts.join('；') : '—';
  }

  const api = {
    RANGE_OPTIONS,
    DEFAULT_RANGE,
    RANGE_LABELS,
    normalizeRange,
    normalizeText,
    queryTokens,
    normalizeRows,
    buildBoard,
    emptySnapshotText,
    snapshotMetaText,
    missingLabel,
  };
  root.JFFLAtlasCenterRange = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
