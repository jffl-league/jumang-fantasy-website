/* JFFL Player Data Center · WB-06 多人横向比较（复用 center-follow 名单与身份映射，纯计算 + HTML 渲染）。 */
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

  const MIN_COMPARE = 2;
  const MAX_COMPARE = 4;
  const COMPARE_PALETTE = ['#59dfc6', '#8db8ff', '#ffc270', '#da9cff'];
  const BOARD_POS_ORDER = ['QB', 'RB', 'WR', 'TE', 'DL', 'LB', 'DB', 'K', 'D/ST'];

  function round4(n) {
    if (!Number.isFinite(n) || n === 0) return 0;
    return Math.round(n * 10000) / 10000;
  }

  function toInt(value) {
    if (typeof value === 'number') return Number.isInteger(value) ? value : null;
    if (typeof value !== 'string' || !/^\d+$/.test(value.trim())) return null;
    const num = Number(value.trim());
    return Number.isInteger(num) ? num : null;
  }

  function validBye(value) {
    const n = typeof value === 'number' ? value : null;
    return n !== null && Number.isInteger(n) && n >= 1 && n <= 18 ? n : null;
  }

  function numOrNull(value) {
    return typeof value === 'number' && Number.isFinite(value) ? value : null;
  }

  function normalizePosCode(value) {
    const pos = String(value ?? '')
      .trim()
      .toUpperCase();
    if (!pos || pos === '—') return '';
    if (pos === 'DST' || pos === 'D/ST') return 'D/ST';
    return pos;
  }

  function dedupeStrings(list) {
    const out = [];
    for (const item of Array.isArray(list) ? list : []) {
      const text = String(item ?? '').trim();
      if (text && !out.includes(text)) out.push(text);
    }
    return out;
  }

  function positionsFromParts(primary, eligible) {
    const list = [];
    const add = (p) => {
      const code = normalizePosCode(p);
      if (code && !list.includes(code)) list.push(code);
    };
    add(primary);
    for (const p of Array.isArray(eligible) ? eligible : []) add(p);
    return list;
  }

  /** 统一图鉴键、基础键与参考榜键：有经核对 ESPN ID 时统一为 espn:<ID>（保留 DST 负号）。 */
  function canonicalKeyFor(row = {}) {
    const rawEspn = String(row.espnId ?? '').trim();
    if (rawEspn) {
      const clean = rawEspn.startsWith('espn:') ? rawEspn.slice(5).trim() : rawEspn;
      if (clean && clean !== 'undefined' && clean !== 'null') return `espn:${clean}`;
    }
    return String(row.playerKey || row.id || '').trim();
  }

  function limitCap(rangeLimit) {
    if (rangeLimit === 'all' || rangeLimit === undefined || rangeLimit === null) return 500;
    const n = Number(rangeLimit);
    return Number.isInteger(n) && n >= 1 ? Math.min(500, n) : 400;
  }

  function snakePickAt(round, teams, slot) {
    const r = toInt(round);
    const n = toInt(teams);
    const s = toInt(slot);
    if (r === null || r < 1 || n === null || n < 1 || s === null || s < 1 || s > n) return null;
    return (r - 1) * n + (r % 2 === 1 ? s : n + 1 - s);
  }

  function computeUserPicks(snake = {}, rangeLimit) {
    const n = toInt(snake.teams);
    const s = toInt(snake.slot);
    const rounds = toInt(snake.rounds);
    if (n === null || n < 1 || s === null || s < 1 || s > n || rounds === null || rounds < 1) {
      return [];
    }
    const cap = limitCap(rangeLimit);
    const out = [];
    for (let r = 1; r <= rounds; r += 1) {
      const pick = snakePickAt(r, n, s);
      if (pick !== null && pick <= cap) out.push({ round: r, pick });
    }
    out.sort((a, b) => a.pick - b.pick);
    return out;
  }

  /** 从给定签位集合中取 |K-P| 最小者；等距时取较早（总签 P 更小）的一签。 */
  function nearestFromPicks(rank, picks) {
    const k = toInt(rank);
    if (k === null || k < 1) return null;
    const list = (Array.isArray(picks) ? picks : [])
      .filter((p) => p && Number.isInteger(p.pick) && p.pick >= 1)
      .slice()
      .sort((a, b) => a.pick - b.pick);
    if (!list.length) return null;
    let best = list[0];
    let bestDist = Math.abs(best.pick - k);
    for (let i = 1; i < list.length; i += 1) {
      const dist = Math.abs(list[i].pick - k);
      if (dist < bestDist) {
        best = list[i];
        bestDist = dist;
      }
    }
    return { round: best.round || Math.ceil(best.pick / 1), pick: best.pick };
  }

  function nearestPick(rank, snake, rangeLimit) {
    const k = toInt(rank);
    if (k === null || k < 1) return null;
    const picks = computeUserPicks(snake, rangeLimit);
    if (!picks.length) return null;
    let best = picks[0];
    let bestDist = Math.abs(best.pick - k);
    for (let i = 1; i < picks.length; i += 1) {
      const dist = Math.abs(picks[i].pick - k);
      if (dist < bestDist) {
        best = picks[i];
        bestDist = dist;
      }
    }
    return {
      round: best.round || Math.ceil(best.pick / Number(snake.teams || 1)),
      pick: best.pick,
    };
  }

  /** K<P 表示球员排名早于个人签位 → 早 X 位；K>P → 晚 X 位；K=P → 正好同位。 */
  function relativePickLabel(rank, pickNumber) {
    const k = toInt(rank);
    const p = Number(pickNumber);
    if (k === null || k < 1 || !Number.isInteger(p) || p < 1) return '—';
    if (k === p) return '正好同位';
    return k < p ? `早 ${p - k} 位` : `晚 ${k - p} 位`;
  }

  function referenceRoundLabel(rank, snake = {}) {
    const k = toInt(rank);
    const n = toInt(snake.teams);
    const rounds = toInt(snake.rounds);
    if (k === null || k < 1 || n === null || n < 1 || rounds === null || rounds < 1) return '—';
    return k <= n * rounds ? `第 ${Math.ceil(k / n)} 轮` : '轮外';
  }

  /** 选秀位置排名：先截取有效榜单范围（1..rangeLimit）再按原始 K 与位置资格去重计数。 */
  function computeBoardPositionRanks(boardRows, rangeLimit) {
    const cap = limitCap(rangeLimit);
    const pool = (Array.isArray(boardRows) ? boardRows : [])
      .filter(
        (r) => r && Number.isInteger(r.displayRank) && r.displayRank >= 1 && r.displayRank <= cap
      )
      .slice()
      .sort((a, b) => a.displayRank - b.displayRank);
    const counts = {};
    const byEspn = {};
    const seenPerRow = new Set();
    for (const row of pool) {
      const espnId = String(row.espnId ?? '').trim();
      if (!espnId || seenPerRow.has(espnId)) continue;
      seenPerRow.add(espnId);
      const positions = positionsFromParts(row.position, row.eligiblePositions);
      const entry = {};
      for (const code of positions) {
        counts[code] = (counts[code] || 0) + 1;
        entry[code] = counts[code];
      }
      byEspn[espnId] = entry;
    }
    return byEspn;
  }

  function formatBoardPosRanks(profile) {
    const map = profile && profile.boardPosRanks;
    if (!map || typeof map !== 'object') return { text: '—', entries: [] };
    const orderedCodes = [
      ...positionsFromParts(profile.pos, profile.positions),
      ...BOARD_POS_ORDER,
    ].filter((code, idx, arr) => arr.indexOf(code) === idx && map[code] != null);
    const entries = orderedCodes.map((code) => ({ pos: code, rank: map[code] }));
    return {
      text: entries.length ? entries.map((e) => `${e.pos} #${e.rank}`).join(' / ') : '—',
      entries,
    };
  }

  function addAlias(aliasMap, rawKey, canonical) {
    const raw = String(rawKey ?? '').trim();
    if (!raw || !canonical) return;
    if (!aliasMap[raw]) aliasMap[raw] = canonical;
  }

  function mergeProfile(map, canonical, patch, sourceTag) {
    if (!canonical) return null;
    const prev = map[canonical] || {
      key: canonical,
      espnId: '',
      name: '',
      pos: '',
      positions: [],
      team: '',
      archiveTeam: '',
      archivePosition: '',
      hasAtlas: false,
      status: '',
      headshot: '',
      total: null,
      ppg: null,
      games: null,
      seasonPosRank: null,
      bye: null,
      boardK: null,
      boardPosRanks: null,
      sources: {},
    };
    const next = { ...prev, sources: { ...prev.sources, [sourceTag]: true } };
    if (patch.espnId) next.espnId = String(patch.espnId);
    if (patch.name && (!prev.name || sourceTag === 'atlas' || !prev.sources.atlas)) {
      if (!prev.name || patch.name !== '未载入球员') next.name = String(patch.name);
    }
    const mergedPos = positionsFromParts(
      sourceTag === 'board' ? prev.pos || patch.pos : patch.pos || prev.pos,
      [...(patch.positions || []), ...(prev.positions || [])]
    );
    if (patch.pos && (!prev.pos || sourceTag === 'atlas')) next.pos = normalizePosCode(patch.pos);
    else if (!next.pos) next.pos = mergedPos[0] || '';
    next.positions = mergedPos;
    if (patch.team && (!prev.team || sourceTag === 'atlas'))
      next.team = String(patch.team).toUpperCase();
    if (patch.archiveTeam) next.archiveTeam = String(patch.archiveTeam).toUpperCase();
    if (patch.archivePosition) next.archivePosition = String(patch.archivePosition);
    if (typeof patch.hasAtlas === 'boolean') {
      if (sourceTag === 'atlas' || !prev.sources.atlas || patch.hasAtlas)
        next.hasAtlas = patch.hasAtlas;
    }
    if (patch.status && !prev.status) next.status = patch.status;
    if (patch.headshot) next.headshot = String(patch.headshot);
    if (patch.total !== undefined && patch.total !== null) next.total = patch.total;
    if (patch.ppg !== undefined && patch.ppg !== null) next.ppg = patch.ppg;
    if (patch.games !== undefined && patch.games !== null) next.games = patch.games;
    if (patch.seasonPosRank !== undefined && patch.seasonPosRank !== null)
      next.seasonPosRank = patch.seasonPosRank;
    if (patch.bye !== null && patch.bye !== undefined) next.bye = patch.bye;
    if (patch.boardK !== undefined) next.boardK = patch.boardK;
    if (patch.boardPosRanks !== undefined) next.boardPosRanks = patch.boardPosRanks;
    map[canonical] = next;
    return next;
  }

  /**
   * 构建当前上下文身份与字段索引。boardRows 只有在 boardAllowed=true（本地预览或获准 ok 且处于参考榜）时才并入，
   * 防止正式空态或赛季模式经关注/对比/缓存回显未授权历史排名或图鉴分片请求。
   */
  function buildCompareContext(options = {}) {
    const profiles = {};
    const aliasToCanonical = {};
    const boardAllowed = Boolean(options.boardAllowed);
    const boardRows = boardAllowed ? options.boardRows || [] : [];
    const rangeLimit = options.rangeLimit;
    const posRankMap = boardAllowed ? computeBoardPositionRanks(boardRows, rangeLimit) : {};
    const byeMap = options.byeMap && typeof options.byeMap === 'object' ? options.byeMap : {};

    for (const row of Array.isArray(options.baseRows) ? options.baseRows : []) {
      if (!row) continue;
      const canonical = canonicalKeyFor(row);
      if (!canonical) continue;
      mergeProfile(
        profiles,
        canonical,
        {
          espnId: row.espnId,
          name: row.name,
          pos: row.pos || row.position,
          positions: positionsFromParts(row.pos || row.position, row.eligiblePositions),
          team: row.team,
          hasAtlas: Boolean(row.hasAtlas),
          status: row.status,
          bye: byeMap[String(row.team || '').toUpperCase()],
        },
        'base'
      );
      for (const k of [row.playerKey, row.id, row.gsisId, row.atlasId, canonical])
        addAlias(aliasToCanonical, k, canonical);
      if (row.espnId != null && String(row.espnId).trim()) {
        addAlias(aliasToCanonical, String(row.espnId), canonical);
        addAlias(aliasToCanonical, `espn:${String(row.espnId).trim()}`, canonical);
      }
    }

    for (const row of Array.isArray(options.atlasRows) ? options.atlasRows : []) {
      if (!row) continue;
      const canonical = canonicalKeyFor({ espnId: row.espnId, playerKey: row.id || row.playerKey });
      if (!canonical) continue;
      const team = String(row.team || '').toUpperCase();
      mergeProfile(
        profiles,
        canonical,
        {
          espnId: row.espnId,
          name: row.name,
          pos: row.pos,
          positions: positionsFromParts(row.pos, row.eligiblePositions),
          team,
          hasAtlas:
            row.hasAtlas !== false && row.status !== 'base_only' && row.status !== 'team_entity',
          status: row.status,
          headshot: row.headshot || '',
          total: numOrNull(row.total),
          ppg: numOrNull(row.ppg),
          games: numOrNull(row.games),
          seasonPosRank: numOrNull(row.posRank),
          bye: row.bye != null ? row.bye : byeMap[team],
        },
        'atlas'
      );
      for (const k of [row.id, row.playerKey, row.gsisId, canonical])
        addAlias(aliasToCanonical, k, canonical);
      if (row.espnId != null && String(row.espnId).trim()) {
        addAlias(aliasToCanonical, String(row.espnId), canonical);
        addAlias(aliasToCanonical, `espn:${String(row.espnId).trim()}`, canonical);
      }
    }

    if (boardAllowed) {
      for (const row of boardRows) {
        if (!row) continue;
        const canonical = canonicalKeyFor({ espnId: row.espnId, playerKey: row.playerKey });
        if (!canonical) continue;
        const espnId = String(row.espnId || canonical.slice(5));
        mergeProfile(
          profiles,
          canonical,
          {
            espnId,
            name: row.name,
            pos: row.position || row.pos,
            positions: positionsFromParts(row.position, row.eligiblePositions),
            team: row.currentTeam && row.currentTeam !== '—' ? row.currentTeam : row.archiveTeam,
            archiveTeam: row.archiveTeam && row.archiveTeam !== '—' ? row.archiveTeam : '',
            archivePosition: row.archivePosition || '',
            hasAtlas: Boolean(row.hasAtlas),
            headshot: row.headshot || '',
            total: numOrNull(row.total),
            boardK: Number.isInteger(row.displayRank) ? row.displayRank : null,
            boardPosRanks: posRankMap[espnId] || null,
            bye: row.bye,
          },
          'board'
        );
        for (const k of [row.playerKey, row.gsisId, canonical])
          addAlias(aliasToCanonical, k, canonical);
        addAlias(aliasToCanonical, espnId, canonical);
      }
    }

    // 复盘仅补身份兜底（实际成交顺位绝不写入 boardK / 参考轮次等选秀参考字段）。
    for (const ev of Array.isArray(options.recapEvents) ? options.recapEvents : []) {
      if (!ev) continue;
      const canonical = canonicalKeyFor({
        espnId: ev.espnPlayerId,
        playerKey: ev.espnPlayerId ? '' : `event:${ev.sourceEventId || ''}`,
      });
      if (!canonical || profiles[canonical]) {
        if (canonical && ev.espnPlayerId)
          addAlias(aliasToCanonical, `espn:${ev.espnPlayerId}`, canonical);
        continue;
      }
      const team = String(ev.teamAbbrev || '').toUpperCase();
      mergeProfile(
        profiles,
        canonical,
        {
          espnId: ev.espnPlayerId,
          name: ev.playerName,
          pos: ev.position,
          positions: positionsFromParts(ev.position, null),
          team,
          hasAtlas: Boolean(ev.hasAtlas),
          bye: byeMap[team] ?? null,
        },
        'recap'
      );
      addAlias(aliasToCanonical, canonical, canonical);
      if (ev.espnPlayerId) addAlias(aliasToCanonical, String(ev.espnPlayerId), canonical);
    }

    const meta = options.meta && typeof options.meta === 'object' ? options.meta : {};
    return {
      profiles,
      profilesByKey: profiles,
      aliasToCanonical,
      boardAllowed,
      boardRows: boardRows.filter((r) => r && Number.isInteger(r.displayRank)),
      rangeLimit: limitCap(rangeLimit),
      snake: options.snake || { teams: 16, slot: 10, rounds: 21 },
      byeMap,
      meta: {
        league: String(meta.league || ''),
        leagueName: String(meta.leagueName || meta.league || ''),
        season: meta.season ?? null,
        weeksLabel: String(meta.weeksLabel || '常规赛'),
        rulesReady: meta.rulesReady !== false,
      },
    };
  }

  function resolveAlias(rawKey, ctx) {
    const raw = String(rawKey ?? '').trim();
    if (!raw) return '';
    if (ctx && ctx.aliasToCanonical && ctx.aliasToCanonical[raw]) return ctx.aliasToCanonical[raw];
    if (raw.startsWith('espn:')) return canonicalKeyFor({ espnId: raw.slice(5) }) || raw;
    return raw;
  }

  /**
   * 等数据就绪后再清理确定失效键；加载中/网络失败（ready=false）一律保留原始键，不清空也不改写存储。
   * 返回的 keys 均为统一后的规范键（ready=false 时不改写存储，由调用方仅作临时展示或原样保留）。
   */
  function reconcileCompareList(rawKeys, ctx, options = {}) {
    const raw = dedupeStrings(rawKeys);
    const ready = Boolean(options.ready);
    if (!ready) {
      // 数据未就绪：只做已知别名归一并保留所有键（含尚未解析的键），绝不按失效清理，也不回写存储。
      const out = [];
      for (const key of raw) {
        const canonical = resolveAlias(key, ctx) || key;
        if (!out.includes(canonical) && out.length < MAX_COMPARE) out.push(canonical);
      }
      return {
        keys: out,
        displayKeys: out,
        changed: out.join('\u0000') !== raw.join('\u0000'),
        removedCount: 0,
        pending: true,
      };
    }
    const out = [];
    let dropped = 0;
    for (const key of raw) {
      const canonical = resolveAlias(key, ctx);
      if (
        canonical &&
        ctx.profilesByKey &&
        ctx.profilesByKey[canonical] &&
        !out.includes(canonical)
      ) {
        if (out.length < MAX_COMPARE) out.push(canonical);
        else dropped += 1;
      } else {
        dropped += 1;
      }
    }
    return {
      keys: out,
      displayKeys: out,
      changed: out.join('\u0000') !== raw.join('\u0000'),
      removedCount: dropped,
      pending: false,
    };
  }

  /** 颜色槽位跟随球员身份：移除其他人后剩余球员沿用原色，只释放被移除者槽位给后续新增者。 */
  function assignPlayerColors(keys, prevSlots = {}) {
    const ordered = dedupeStrings(keys).slice(0, MAX_COMPARE);
    const used = new Set();
    const slots = {};
    for (const key of ordered) {
      const s = prevSlots && prevSlots[key];
      if (Number.isInteger(s) && s >= 0 && s < MAX_COMPARE && !used.has(s)) {
        slots[key] = s;
        used.add(s);
      }
    }
    for (const key of ordered) {
      if (slots[key] !== undefined) continue;
      let s = 0;
      while (used.has(s) && s < MAX_COMPARE) s += 1;
      const idx = Math.min(MAX_COMPARE - 1, s);
      slots[key] = idx;
      used.add(idx);
    }
    const colors = {};
    for (const key of ordered) colors[key] = COMPARE_PALETTE[slots[key]];
    return { slots, colors, orderedKeys: ordered };
  }

  /** 同一赛季同一已知轮空周 >=2 人时判定轮空重合；未知（null）不计入。 */
  function computeByeClashes(profiles) {
    const counts = {};
    for (const p of Array.isArray(profiles) ? profiles : []) {
      const w = validBye(p && p.bye);
      if (w !== null) counts[w] = (counts[w] || 0) + 1;
    }
    const set = new Set();
    for (const w of Object.keys(counts)) {
      if (counts[w] >= 2) set.add(Number(w));
    }
    return set;
  }

  /** 含零基准独立量尺：min(0,有效值) 到 max(0,有效值)；缺失不画条，全 0 保留零标记且无除零。 */
  function computeZeroScale(values) {
    const vals = (Array.isArray(values) ? values : []).map((v) => numOrNull(v));
    const present = vals.filter((v) => v !== null);
    const lo = Math.min(0, ...present);
    const hi = Math.max(0, ...present);
    const span = hi - lo;
    const zeroPct = span > 0 ? round4(((0 - lo) / span) * 100) : 50;
    const maxVal = present.length ? Math.max(...present) : null;
    const bars = vals.map((v) => {
      if (v === null) {
        return {
          value: null,
          missing: true,
          leftPct: zeroPct,
          widthPct: 0,
          zeroPct,
          isBest: false,
        };
      }
      let leftPct = zeroPct;
      let widthPct = 0;
      if (span > 0) {
        if (v > 0) {
          leftPct = ((0 - lo) / span) * 100;
          widthPct = (v / span) * 100;
        } else if (v < 0) {
          leftPct = ((v - lo) / span) * 100;
          widthPct = ((0 - v) / span) * 100;
        }
      }
      return {
        value: v,
        missing: false,
        leftPct: round4(leftPct),
        widthPct: round4(widthPct),
        zeroPct,
        isBest: present.length >= 2 && v === maxVal,
      };
    });
    return { lo, hi, span, zeroPct, countValid: present.length, bars };
  }

  function formatMetricNumber(v) {
    if (v === null || v === undefined || !Number.isFinite(Number(v))) return '—';
    const rounded = Math.round(Number(v) * 100) / 100;
    return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(2);
  }

  /** 纯计算模型：为每位候选人生成该上下文可核实的字段、签位关系、轮空重合与两组独立条形参数。 */
  function buildComparisonModel(keys, ctx, prevColorSlots = {}) {
    const colorPack = assignPlayerColors(keys, prevColorSlots);
    const effectiveKeys = colorPack.orderedKeys.filter((k) => ctx.profilesByKey[k]);
    const colorPack2 =
      effectiveKeys.length === colorPack.orderedKeys.length
        ? colorPack
        : assignPlayerColors(effectiveKeys, colorPack.slots);
    const profiles = effectiveKeys.map((k) => ctx.profilesByKey[k]);
    const clashSet = computeByeClashes(profiles);
    const boardOn = Boolean(ctx.boardAllowed);
    const snake = ctx.snake || {};
    const rangeLimit = ctx.rangeLimit;

    const items = effectiveKeys.map((key) => {
      const p = ctx.profilesByKey[key];
      const bye = validBye(p.bye);
      const byeClash = bye !== null && clashSet.has(bye);
      const positions =
        p.positions && p.positions.length ? p.positions : positionsFromParts(p.pos, null);
      const currentTeam = String(p.team || '').trim() || '—';
      const archiveTeam = boardOn && p.archiveTeam ? p.archiveTeam : '';
      const teamDiff = Boolean(archiveTeam && archiveTeam !== currentTeam);
      const boardK = boardOn && Number.isInteger(p.boardK) && p.boardK >= 1 ? p.boardK : null;
      const near = boardK !== null ? nearestPick(boardK, snake, rangeLimit) : null;
      const posRankFmt =
        boardK !== null && p.boardPosRanks ? formatBoardPosRanks(p) : { text: '—', entries: [] };
      return {
        key,
        espnId: p.espnId || '',
        name: p.name || '未载入球员',
        pos: p.pos || positions[0] || '—',
        positionText: positions.length ? positions.join('/') : '—',
        positions,
        team: currentTeam,
        archiveTeam,
        teamDiff,
        hasAtlas: Boolean(p.hasAtlas),
        status: p.status || '',
        headshot: p.headshot || '',
        bye,
        byeClash,
        byeLabel: bye === null ? '—' : byeClash ? `W${bye} 轮空重合` : `W${bye}`,
        draftRank: boardK,
        posRanks: posRankFmt.entries,
        posRanksText: posRankFmt.text,
        refRoundLabel: boardK !== null ? referenceRoundLabel(boardK, snake) : '—',
        nearPick: near,
        nearPickText: near ? `R${near.round} · #${near.pick}` : '—',
        relativeLabel: near ? relativePickLabel(boardK, near.pick) : '—',
        total: numOrNull(p.total),
        ppg: numOrNull(p.ppg),
        games: numOrNull(p.games),
        hasSeasonScore: numOrNull(p.total) !== null || numOrNull(p.ppg) !== null,
        color: colorPack2.colors[key],
        slot: colorPack2.slots[key],
      };
    });

    const totalScale = computeZeroScale(items.map((it) => it.total));
    const ppgScale = computeZeroScale(items.map((it) => it.ppg));
    items.forEach((it, idx) => {
      it.barTotal = totalScale.bars[idx];
      it.barPpg = ppgScale.bars[idx];
    });
    const userPicks = boardOn ? computeUserPicks(snake, rangeLimit) : [];

    return {
      count: items.length,
      canCompare: items.length >= MIN_COMPARE,
      maxCompare: MAX_COMPARE,
      boardAllowed: boardOn,
      rangeLimit,
      snake,
      userPicks,
      items,
      colorSlots: colorPack2.slots,
      scales: {
        total: { lo: totalScale.lo, hi: totalScale.hi, zeroPct: totalScale.zeroPct },
        ppg: { lo: ppgScale.lo, hi: ppgScale.hi, zeroPct: ppgScale.zeroPct },
      },
      meta: ctx.meta,
      missingScoreNames: items.filter((it) => !it.hasSeasonScore).map((it) => it.name),
      missingPpgNames: items.filter((it) => it.ppg === null).map((it) => it.name),
      missingTotalNames: items.filter((it) => it.total === null).map((it) => it.name),
    };
  }

  function renderCandidateTray(model = {}) {
    const items = Array.isArray(model.items) ? model.items : [];
    const count = items.length;
    const limit = model.limit || MAX_COMPARE;
    const need = Math.max(0, MIN_COMPARE - count);
    const chips = count
      ? `<div class="center-cmp-tray-chips" role="list" aria-label="已选对比球员（按加入顺序）">${items
          .map(
            (it) =>
              `<div class="center-cmp-chip" role="listitem" data-tray-key="${esc(it.key)}" data-compare-chip="${esc(it.key)}" style="border-color:${esc(it.color)}">` +
              `<span class="center-cmp-swatch" aria-hidden="true" style="background:${esc(it.color)}"></span>` +
              `<span class="center-cmp-chip-label">${esc(it.name)}（${esc(it.pos)}）</span>` +
              `<button type="button" class="center-cmp-chip-remove" data-center-action="toggle-compare" data-base-key="${esc(it.key)}" aria-label="移出 ${esc(it.name)}" title="移出 ${esc(it.name)}">×</button>` +
              '</div>'
          )
          .join('')}</div>`
      : '<p class="center-cmp-empty">勾选列表左侧复选框加入 2–4 名球员；也可在球员摘要中点击「加入对比」。关注与对比互不影响。</p>';
    const hint = need > 0 ? `还需选择 ${need} 人才能开始比较` : '候选已就绪，可开始横向比较';
    const notice = model.notice
      ? `<p class="center-cmp-notice" data-compare-notice="true" role="status">${esc(model.notice)}</p>`
      : '';
    return (
      `<div class="center-cmp-tray-inner" data-compare-tray-inner="1">` +
      '<div class="center-cmp-tray-head">' +
      `<div class="center-cmp-tray-title"><strong>对比候选（${count}/${limit}）</strong>` +
      `<span class="center-cmp-tray-sub" data-compare-tray-status="${count}">已选 ${count} 人${need > 0 ? ` · 还差 ${need} 人` : count >= limit ? ' · 已满员' : ''} · 顺序固定</span></div>` +
      '<button type="button" class="button ghost center-cmp-tray-close" data-center-action="close-compare" aria-label="关闭选人并收起勾选框（保留候选）">收起勾选</button>' +
      '</div>' +
      chips +
      notice +
      '<div class="center-cmp-tray-actions">' +
      `<button type="button" class="button ghost" data-center-action="clear-compare"${count ? '' : ' disabled'}>清空</button>` +
      `<button type="button" class="button center-cmp-start" data-center-action="start-compare"${count >= MIN_COMPARE ? '' : ' disabled'} aria-disabled="${count >= MIN_COMPARE ? 'false' : 'true'}">开始比较（${count}/${limit}）</button>` +
      `<span class="center-cmp-start-hint" data-compare-start-hint="true">${esc(hint)}</span>` +
      '</div></div>'
    );
  }

  function renderAvatarHtml(item) {
    if (item.headshot) {
      return `<img class="center-cmp-avatar" src="${esc(item.headshot)}" alt="" decoding="async" referrerpolicy="no-referrer">`;
    }
    // 无头像时不显示姓名缩写，也不铺圆形灰底。
    return '<span class="center-cmp-avatar center-cmp-avatar-none" aria-hidden="true"></span>';
  }

  function renderMatrixRow(metricKey, label, items, renderCell) {
    return (
      `<tr data-cmp-metric="${esc(metricKey)}"><th scope="row" class="center-cmp-sticky-th">${esc(label)}</th>` +
      items.map((it, i) => `<td data-cmp-key="${esc(it.key)}">${renderCell(it, i)}</td>`).join('') +
      '</tr>'
    );
  }

  function renderDraftTrackSection(model) {
    if (!model.boardAllowed || !model.items.some((it) => it.draftRank !== null)) return '';
    const cap = Math.max(1, model.rangeLimit);
    const denom = cap > 1 ? cap - 1 : 1;
    const ticks = model.userPicks
      .map(
        (p) =>
          `<i class="center-cmp-pick-tick" style="left:${round4(((p.pick - 1) / denom) * 100)}%" title="个人签位 #${p.pick}"></i>`
      )
      .join('');
    const s = model.snake || {};
    const rows = model.items
      .map((it) => {
        const pct =
          it.draftRank !== null
            ? Math.max(0, Math.min(100, round4(((it.draftRank - 1) / denom) * 100)))
            : null;
        const dot =
          pct === null
            ? ''
            : `<b class="center-cmp-track-dot" style="left:${pct}%;background:${esc(it.color)}" title="${esc(it.name)} K=${it.draftRank}"></b>`;
        return (
          `<div class="center-cmp-track-row" style="color:${esc(it.color)}">` +
          `<span class="center-cmp-track-name">${esc(it.name)}</span>` +
          `<div class="center-cmp-track">${ticks}${dot}</div>` +
          `<strong>${it.draftRank !== null ? `#${it.draftRank}` : '—'}</strong></div>`
        );
      })
      .join('');
    return (
      '<section class="center-cmp-draft-track" data-draft-track="1">' +
      `<h3>选秀区间 <small>有效榜单 #1–${cap} · ${esc(String(s.teams || '—'))} 队 · 第 ${esc(String(s.slot || '—'))} 顺位</small></h3>` +
      '<p class="center-source-note">短虚线刻度为你的个人签位，圆点为球员原始参考名次 K（不受筛选行号影响）；仅作位置参照，不代表届时一定可选。</p>' +
      rows +
      '</section>'
    );
  }

  function renderBarGroup(title, metricKey, items, scale) {
    const rows = items
      .map((it) => {
        const b = metricKey === 'total' ? it.barTotal : it.barPpg;
        const fill = b.missing
          ? ''
          : `<b class="center-cmp-bar-fill${b.value < 0 ? ' is-neg' : ''}" style="left:${b.leftPct}%;width:${b.widthPct}%;background:${esc(it.color)}" data-bar-value="${esc(String(b.value))}" data-left-pct="${b.leftPct}" data-width-pct="${b.widthPct}"></b>`;
        const best = b.isBest ? '<em class="center-cmp-best-badge">最高</em>' : '';
        return (
          `<div class="center-cmp-bar-row" data-bar-metric="${esc(metricKey)}" data-player-key="${esc(it.key)}" data-value="${b.missing ? '' : esc(String(b.value))}">` +
          `<span class="center-cmp-bar-name"><i class="center-cmp-swatch" aria-hidden="true" style="background:${esc(it.color)}"></i>${esc(it.name)}</span>` +
          `<div class="center-cmp-bar-track" role="img" aria-label="${esc(it.name)} ${esc(title)}：${esc(formatMetricNumber(b.value))}">` +
          `<i class="center-cmp-zero-line" style="left:${b.zeroPct}%"></i>${fill}</div>` +
          `<strong class="center-cmp-bar-val" style="color:${esc(it.color)}">${esc(formatMetricNumber(b.value))}${best}</strong>` +
          '</div>'
        );
      })
      .join('');
    return (
      `<section class="center-cmp-bar-group" data-bar-group="${esc(metricKey)}" data-zero-pct="${scale.zeroPct}" data-min-value="${scale.lo}" data-max-value="${scale.hi}">` +
      `<h4>${esc(title)}</h4>${rows}</section>`
    );
  }

  function renderScoresSection(model) {
    const meta = model.meta || {};
    const seasonText = meta.season != null ? `${meta.season} 赛季` : '当前赛季';
    const caption = `${meta.leagueName || meta.league || '当前联盟'} · ${seasonText} · 统计周 ${meta.weeksLabel || '—'} · 单位：分 · 来源：网站 Atlas 同口径赛季得分（非 ESPN 官方结算声明）`;
    const rulesNote =
      meta.rulesReady === false
        ? '<p class="center-cmp-missing-note" data-score-rules-note="loading">当前联盟计分规则尚未就绪或暂不可用，赛季得分暂不展示；已保留所有候选列。</p>'
        : '';
    const missingNotes = [];
    if (model.missingTotalNames.length) {
      missingNotes.push(`${model.missingTotalNames.join('、')} 缺少可核实的赛季总分`);
    }
    if (
      model.missingPpgNames.length &&
      model.missingPpgNames.join() !== model.missingTotalNames.join()
    ) {
      missingNotes.push(`${model.missingPpgNames.join('、')} 缺少可核实的场均分`);
    }
    const missingHtml = missingNotes.length
      ? `<p class="center-cmp-missing-note" data-score-missing-note="true">数据说明：${esc(missingNotes.join('；'))}，已显示 — 且不绘制条形、不按 0 计入。</p>`
      : '';
    const gamesText = model.items
      .map((it) => `${it.name} ${it.games === null ? '—' : `${it.games} 场`}`)
      .join('　');
    return (
      '<section class="center-cmp-scores" data-score-bars="1">' +
      `<h3>赛季表现</h3><p class="center-cmp-score-caption" data-score-caption="true">${esc(caption)}</p>` +
      rulesNote +
      renderBarGroup('赛季总分', 'total', model.items, model.scales.total) +
      renderBarGroup('场均得分', 'ppg', model.items, model.scales.ppg) +
      `<p class="center-cmp-games-line" data-games-line="true">出场数：${esc(gamesText)}</p>` +
      missingHtml +
      '<p class="center-source-note">总分与场均各自独立使用含 0 基准量尺，不共用量尺；负值向左、正值向右；得分项对并列最高全部标注「最高」（仅一名有效值时不标）。排名、轮空周不做优劣判断。</p>' +
      '</section>'
    );
  }

  function renderComparePanel(model, options = {}) {
    const n = model ? model.count : 0;
    const notice = options.notice
      ? `<p class="center-cmp-notice" data-compare-panel-notice="true" role="status">${esc(options.notice)}</p>`
      : '';
    const head =
      '<div class="center-cmp-dialog" role="dialog" aria-modal="true" aria-labelledby="center-cmp-dialog-title" tabindex="-1" data-compare-dialog="1">' +
      '<div class="center-cmp-topbar">' +
      `<div><h2 id="center-cmp-dialog-title">多人横向比较（${n}/4）</h2><p class="center-source-note">${esc((model?.meta?.leagueName || '当前联盟') + ' · 按加入顺序固定 · 关注与对比相互独立')}</p></div>` +
      '<div class="center-cmp-topbar-actions">' +
      '<button type="button" class="button ghost" data-center-action="back-to-select">返回列表选人</button>' +
      '<button type="button" class="button ghost center-cmp-close" data-center-action="close-compare-panel" aria-label="关闭多人比较并恢复列表位置与焦点">关闭 ✕</button>' +
      '</div></div>' +
      notice;

    if (!model || n < MIN_COMPARE) {
      return (
        head +
        `<div class="center-cmp-select-state" data-compare-panel-state="selecting" data-compare-count="${n}">` +
        `<p><strong>当前已选 ${n} 人，还需至少 ${Math.max(0, MIN_COMPARE - n)} 人才能开始横向比较。</strong></p>` +
        '<p>候选名单与列表筛选、搜索、排序和签位位置均已保留，未做清空。可点击下方按钮返回列表（勾选框保持开启），或按 Esc 直接关闭面板。</p>' +
        '<button type="button" class="button" data-center-action="back-to-select">返回列表继续选人</button>' +
        '</div></div>'
      );
    }

    const matrixRows =
      renderMatrixRow('team-pos', '球队 · 位置', model.items, (it) => {
        const archiveNote = it.teamDiff
          ? `<small class="center-cmp-team-note" data-team-caliber="archive-vs-current">存档队码 ${esc(it.archiveTeam)}（2026-12-20 历史存档口径，与当前球队不同）</small>`
          : '';
        return `<span>${esc(it.team)} · ${esc(it.positionText)}</span>${archiveNote}`;
      }) +
      renderMatrixRow('bye', '轮空周', model.items, (it) =>
        it.byeClash
          ? `<strong class="center-cmp-bye-clash" data-bye-clash="true">W${it.bye} 轮空重合</strong>`
          : `<span data-bye-week="${it.bye === null ? '' : it.bye}">${esc(it.byeLabel)}</span>`
      ) +
      renderMatrixRow('draftRank', '原总榜名次 K', model.items, (it) =>
        it.draftRank !== null
          ? `<span data-draft-k="${it.draftRank}">#${it.draftRank}</span>`
          : '<span data-draft-k="">—</span>'
      ) +
      renderMatrixRow('posRank', '选秀位置排名', model.items, (it) => esc(it.posRanksText)) +
      renderMatrixRow('refRound', '参考轮次', model.items, (it) => esc(it.refRoundLabel)) +
      renderMatrixRow(
        'nearPick',
        '最近签位',
        model.items,
        (it) =>
          `<span data-near-pick="${it.nearPick ? it.nearPick.pick : ''}">${esc(it.nearPickText)}</span>`
      ) +
      renderMatrixRow(
        'relativePick',
        '相对签位',
        model.items,
        (it) =>
          `<span data-relative-pick="${esc(it.relativeLabel)}">${esc(it.relativeLabel)}</span>`
      );

    const thead =
      '<tr><th scope="col" class="center-cmp-sticky-th">比较项</th>' +
      model.items
        .map(
          (it) =>
            `<th scope="col" class="center-cmp-player-th" data-compare-col="${esc(it.key)}" data-cmp-color="${esc(it.color)}" style="border-top-color:${esc(it.color)}">` +
            `<div class="center-cmp-head-name-row"><span class="center-cmp-swatch" aria-hidden="true" style="background:${esc(it.color)}"></span><strong class="center-cmp-head-name" style="color:${esc(it.color)}">${esc(it.name)}</strong></div>` +
            renderAvatarHtml(it) +
            `<div class="center-cmp-head-sub">${esc(it.pos)} · ${esc(it.team)}</div>` +
            `<button type="button" class="center-cmp-remove-btn" data-center-action="remove-compare" data-base-key="${esc(it.key)}" aria-label="移除 ${esc(it.name)}">移除</button>` +
            '</th>'
        )
        .join('') +
      '</tr>';

    const boardNote = !model.boardAllowed
      ? '<p class="center-source-note" data-draft-unavailable-note="1">当前名单/模式未启用历史选秀参考榜，原总榜名次、参考轮次与最近/相对签位显示 —，不以实际成交顺位或赛季得分排名替代。</p>'
      : '';

    return (
      head +
      '<div class="center-cmp-body">' +
      boardNote +
      '<div class="center-cmp-matrix-wrap" data-compare-matrix-wrap="1" tabindex="0" aria-label="多人横向比较矩阵，可左右横向滑动">' +
      `<table class="center-cmp-table" data-compare-table="1" aria-label="多人横向比较（一名球员一列）"><thead>${thead}</thead><tbody>${matrixRows}</tbody></table>` +
      '</div>' +
      renderDraftTrackSection(model) +
      renderScoresSection(model) +
      '<p class="center-source-note">提示：按 Esc 或点击「关闭」可恢复列表原滚动位置、签位、筛选与键盘焦点；从面板移除球员会同步更新列表复选框、球员摘要与底部候选栏。</p>' +
      '</div></div>'
    );
  }

  const api = {
    MIN_COMPARE,
    MAX_COMPARE,
    COMPARE_PALETTE,
    canonicalKeyFor,
    normalizePosCode,
    positionsFromParts,
    snakePickAt,
    computeUserPicks,
    nearestFromPicks,
    nearestPick,
    relativePickLabel,
    referenceRoundLabel,
    computeBoardPositionRanks,
    buildCompareContext,
    resolveAlias,
    reconcileCompareList,
    assignPlayerColors,
    computeByeClashes,
    computeZeroScale,
    formatMetricNumber,
    buildComparisonModel,
    renderCandidateTray,
    renderComparePanel,
  };
  root.JFFLAtlasCenterCompare = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
