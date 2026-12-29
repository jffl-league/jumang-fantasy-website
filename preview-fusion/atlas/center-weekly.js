/* JFFL Player Data Center · WB-08 逐周得分（稳定性 / 爆发力 / 得分趋势）纯算法 + 周表/折线渲染。 */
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
  const scoring =
    root.JFFLAtlasScoring || (typeof require === 'function' ? require('./scoring.js') : null);

  const SCHEMA = 1;
  const WEEK_MIN = 1;
  const WEEK_MAX = 18;
  const WEEK_AXIS = Array.from({ length: WEEK_MAX - WEEK_MIN + 1 }, (_, i) => i + WEEK_MIN);
  const TOP5_MIN = 5;
  const TOP10_MIN = 10;
  const EPS = 1e-9;

  const TEAM_ALIASES = {
    LAR: 'LA',
    WSH: 'WAS',
    JAC: 'JAX',
    LVR: 'LV',
    ARZ: 'ARI',
    HST: 'HOU',
    CLV: 'CLE',
  };

  const STATUS_LABELS = {
    played: '出赛',
    zero: '出赛（0 分，无统计记录）',
    negative: '出赛（负分）',
    bye: '轮空',
    dnp: '未出场（无出场记录）',
    missing: '记录缺失',
    conflict: '记录冲突（已隔离）',
    unsettled: '未结算',
    future: '未来周（未结算）',
  };

  function statusLabel(entry) {
    if (!entry) return '—';
    if (entry.label) return entry.label;
    return STATUS_LABELS[entry.status] || '—';
  }

  function normalizeTeam(raw) {
    const code = String(raw ?? '')
      .trim()
      .toUpperCase();
    if (!code) return '';
    return TEAM_ALIASES[code] || code;
  }

  function validScoreNumber(v) {
    return typeof v === 'number' && Number.isFinite(v);
  }

  /** 升序分位数：q × (n − 1) 相邻线性插值（n ≥ 1；调用方对 n < 2 不展示）。 */
  function quantileSorted(sortedVals, q) {
    const n = Array.isArray(sortedVals) ? sortedVals.length : 0;
    if (!n) return null;
    if (n === 1) return sortedVals[0];
    const clamped = Math.max(0, Math.min(1, q));
    const pos = clamped * (n - 1);
    const lo = Math.floor(pos);
    const hi = Math.min(n - 1, lo + 1);
    const frac = pos - lo;
    return sortedVals[lo] * (1 - frac) + sortedVals[hi] * frac;
  }

  function meanOf(values) {
    const list = Array.isArray(values) ? values : [];
    if (!list.length) return null;
    let sum = 0;
    for (const v of list) sum += v;
    return sum / list.length;
  }

  /** 总体标准差 = √(Σ(x − μ)² / n)，要求 n ≥ 2。 */
  function populationStd(values, mu) {
    const list = Array.isArray(values) ? values : [];
    const n = list.length;
    if (n < 2) return null;
    const m = validScoreNumber(mu) ? mu : meanOf(list);
    if (m === null) return null;
    let ss = 0;
    for (const v of list) {
      const d = v - m;
      ss += d * d;
    }
    return Math.sqrt(ss / n);
  }

  function thresholdEps(threshold) {
    return Math.max(EPS, Math.abs(threshold) * 1e-12);
  }

  /** 将多种输入规范为按周号升序的有效分序列（数值数组）。 */
  function normalizeSeriesInput(input) {
    if (Array.isArray(input)) {
      if (!input.length) return { weeks: [], points: [] };
      if (typeof input[0] === 'number') {
        const points = input.filter(validScoreNumber);
        return { weeks: points.map((_, i) => i + 1), points };
      }
      const rows = input
        .map((item) => ({
          week: Number(item?.week),
          pts: Number(item?.pts ?? item?.score),
        }))
        .filter((item) => Number.isFinite(item.week) && validScoreNumber(item.pts))
        .sort((a, b) => a.week - b.week);
      return { weeks: rows.map((r) => r.week), points: rows.map((r) => r.pts) };
    }
    if (input && typeof input === 'object') {
      const rows = Object.entries(input)
        .map(([k, v]) => ({ week: Number(String(k).replace(/^W/i, '')), pts: Number(v) }))
        .filter((item) => Number.isFinite(item.week) && validScoreNumber(item.pts))
        .sort((a, b) => a.week - b.week);
      return { weeks: rows.map((r) => r.week), points: rows.map((r) => r.pts) };
    }
    return { weeks: [], points: [] };
  }

  /**
   * 周分核心统计（D05 暂定算法）：
   * 仅按周号递增的有效已结算出场计算；阈值与比例要求 n ≥ 2 且 μ > 0；分位数与标准差要求 n ≥ 2；
   * 近三/最佳三要求 n ≥ 3；近五要求 n ≥ 5；近五相对变化要求 n ≥ 5 且 μ > 0；全程不逐步舍入。
   */
  function evaluateWeekRecords(input) {
    const { weeks, points } = normalizeSeriesInput(input);
    const n = points.length;
    const out = {
      n,
      validWeeks: weeks,
      points,
      sum: null,
      mu: null,
      mean: null,
      median: null,
      sd: null,
      p25: null,
      p75: null,
      p90: null,
      max: null,
      min: null,
      latest: null,
      last3: null,
      last5: null,
      best3: null,
      diff5: null,
      hitRate: null,
      lowRate: null,
      boomRate: null,
      streak: null,
      hitCount: null,
      lowCount: null,
      boomCount: null,
      hitThreshold: null,
      lowThreshold: null,
      boomThreshold: null,
      thresholdsApplicable: false,
    };
    if (!n) return out;
    let sum = 0;
    for (const v of points) sum += v;
    const mu = sum / n;
    const sorted = points.slice().sort((a, b) => a - b);
    out.sum = sum;
    out.mu = mu;
    out.mean = mu;
    out.max = sorted[sorted.length - 1];
    out.min = sorted[0];
    out.latest = points[n - 1];
    if (n >= 2) {
      out.median = quantileSorted(sorted, 0.5);
      out.p25 = quantileSorted(sorted, 0.25);
      out.p75 = quantileSorted(sorted, 0.75);
      out.p90 = quantileSorted(sorted, 0.9);
      out.sd = populationStd(points, mu);
    }
    if (n >= 3) {
      out.last3 = meanOf(points.slice(-3));
      out.best3 = meanOf(sorted.slice(-3));
    }
    if (n >= 5) {
      out.last5 = meanOf(points.slice(-5));
    }
    if (n >= 2 && mu > 0) {
      const hitT = mu * 0.8;
      const lowT = mu * 0.5;
      const boomT = mu * 1.5;
      out.hitThreshold = hitT;
      out.lowThreshold = lowT;
      out.boomThreshold = boomT;
      out.thresholdsApplicable = true;
      let hitCount = 0;
      let lowCount = 0;
      let boomCount = 0;
      for (const v of points) {
        if (v >= hitT - thresholdEps(hitT)) hitCount += 1;
        if (v < lowT - thresholdEps(lowT)) lowCount += 1;
        if (v >= boomT - thresholdEps(boomT)) boomCount += 1;
      }
      out.hitCount = hitCount;
      out.lowCount = lowCount;
      out.boomCount = boomCount;
      out.hitRate = hitCount / n;
      out.lowRate = lowCount / n;
      out.boomRate = boomCount / n;
      let streak = 0;
      for (let i = n - 1; i >= 0; i -= 1) {
        if (points[i] >= hitT - thresholdEps(hitT)) streak += 1;
        else break;
      }
      out.streak = streak;
    }
    if (n >= 5 && mu > 0) {
      out.diff5 = (out.last5 / mu - 1) * 100;
    }
    return out;
  }

  function buildByeWeekMap(byeWeeks) {
    const map = {};
    const weeks = byeWeeks?.weeks && typeof byeWeeks.weeks === 'object' ? byeWeeks.weeks : {};
    for (const [weekKey, teams] of Object.entries(weeks)) {
      const week = Number(weekKey);
      if (!Number.isInteger(week) || week < WEEK_MIN || week > WEEK_MAX) continue;
      if (!Array.isArray(teams)) continue;
      for (const raw of teams) {
        const code = normalizeTeam(raw);
        if (code && map[code] === undefined) map[code] = week;
      }
    }
    return map;
  }

  /**
   * 逐周覆盖：以球队周记录为完整性依据。
   * 有轮空表时要求所有非轮空球队当周均有记录，且轮空球队当周无记录；无轮空表时退化为覆盖 ≥75% 球队。
   */
  function computeTeamCoverage(players, byeMap) {
    const teamsSet = new Set();
    const weekTeams = new Map();
    for (const p of Array.isArray(players) ? players : []) {
      const cur = normalizeTeam(p?.team);
      if (cur) teamsSet.add(cur);
      const weekly = Array.isArray(p?.weekly) ? p.weekly : [];
      for (const raw of weekly) {
        const week = Number(raw?.week);
        if (!Number.isInteger(week) || week < WEEK_MIN || week > WEEK_MAX) continue;
        const team = normalizeTeam(raw?.team);
        if (!team) continue;
        teamsSet.add(team);
        if (!weekTeams.has(week)) weekTeams.set(week, new Set());
        weekTeams.get(week).add(team);
      }
    }
    const teams = [...teamsSet].sort();
    const hasByeDoc = Boolean(byeMap && Object.keys(byeMap).length);
    const byWeek = {};
    const teamWeekRecords = {};
    for (const week of WEEK_AXIS) {
      const present = weekTeams.get(week) ? new Set(weekTeams.get(week)) : new Set();
      teamWeekRecords[week] = present;
      const covered = teams.filter((t) => present.has(t));
      const byeTeams = teams.filter((t) => byeMap && byeMap[t] === week);
      const expected = hasByeDoc
        ? teams.filter((t) => !byeMap[t] || byeMap[t] !== week)
        : teams.slice();
      const missingTeams = hasByeDoc ? expected.filter((t) => !present.has(t)) : [];
      const unexpectedTeams = hasByeDoc ? covered.filter((t) => byeMap[t] === week) : [];
      let complete;
      if (!teams.length) complete = false;
      else if (hasByeDoc)
        complete = expected.length > 0 && !missingTeams.length && !unexpectedTeams.length;
      else complete = covered.length >= Math.ceil(teams.length * 0.75);
      byWeek[week] = {
        coveredTeams: covered.length,
        totalTeams: teams.length,
        expectedTeams: expected.length,
        complete,
        byeTeams,
        missingTeams,
        unexpectedTeams,
      };
    }
    return { teams, hasByeDoc, byWeek, teamWeekRecords };
  }

  function sameCounts(a, b) {
    if (a === b) return true;
    if (!a || !b || typeof a !== 'object' || typeof b !== 'object') return false;
    const ka = Object.keys(a);
    const kb = Object.keys(b);
    if (ka.length !== kb.length) return false;
    for (const k of ka) {
      if (!Object.prototype.hasOwnProperty.call(b, k)) return false;
      const va = Number(a[k]);
      const vb = Number(b[k]);
      if (!(Number.isFinite(va) && Number.isFinite(vb) ? Math.abs(va - vb) <= 1e-9 : a[k] === b[k]))
        return false;
    }
    return true;
  }

  function countsIsObject(counts) {
    return Boolean(counts) && typeof counts === 'object' && !Array.isArray(counts);
  }

  /**
   * 按周号去重：完全相同（team/opp/counts）的重复记录只保留一条；
   * 同周内容冲突的记录不重复累加，标记为 conflict 并隔离（不计入有效样本）。
   */
  function dedupeWeekEntries(rawWeekly) {
    const byWeek = new Map();
    const anomalies = [];
    let duplicates = 0;
    let conflicts = 0;
    if (!Array.isArray(rawWeekly)) return { byWeek, anomalies, duplicates, conflicts };
    for (const raw of rawWeekly) {
      if (!raw || typeof raw !== 'object') {
        anomalies.push({ week: null, reason: 'invalid-record' });
        continue;
      }
      const week = Number(raw.week);
      if (!Number.isInteger(week) || week < WEEK_MIN || week > WEEK_MAX) {
        anomalies.push({ week: raw.week, reason: 'invalid-week' });
        continue;
      }
      const entry = {
        week,
        team: normalizeTeam(raw.team),
        opp: normalizeTeam(raw.opp),
        counts: countsIsObject(raw.counts) ? raw.counts : null,
      };
      const prev = byWeek.get(week);
      if (!prev) {
        byWeek.set(week, entry);
        continue;
      }
      duplicates += 1;
      const identical =
        prev.team === entry.team &&
        prev.opp === entry.opp &&
        prev.counts !== null &&
        entry.counts !== null &&
        sameCounts(prev.counts, entry.counts);
      if (identical) continue;
      conflicts += 1;
      byWeek.set(week, {
        week,
        team: prev.team || entry.team,
        opp: prev.opp || entry.opp,
        counts: null,
        conflict: true,
      });
      anomalies.push({ week, reason: 'conflict' });
    }
    return { byWeek, anomalies, duplicates, conflicts };
  }

  function sourceFor(key) {
    if (key.endsWith('_td')) return 'td';
    if (key.startsWith('pass_') || key === 'sacked') return 'pass';
    if (key.startsWith('rush_')) return 'rush';
    if (key.startsWith('rec_') || key === 'receptions') return 'catch';
    if (key.endsWith('_tackles')) return 'tackle';
    if (key === 'sacks') return 'sack';
    if (key === 'passes_defended') return 'pd';
    if (key.startsWith('fg_') || key.startsWith('pat_')) return 'kick';
    if (key === 'kr_yards' || key === 'pr_yards') return 'ret';
    return 'event';
  }
  function scoreCounts(counts, rules, rawPos, observe) {
    if (!scoring || typeof scoring.scorePlayerCounts !== 'function') return 0;
    const value = scoring.scorePlayerCounts(counts || {}, rules, rawPos || '', observe);
    return validScoreNumber(value) ? value : 0;
  }

  function canonicalKeyForPlayer(p) {
    const espnId = String(p?.espnId ?? '').trim();
    if (espnId) return `espn:${espnId}`;
    const id = String(p?.id ?? p?.playerKey ?? '').trim();
    return id ? `id:${id}` : '';
  }

  /** 严格更高人数（升序数组中首个 > v 的位置之后的数量），1e-9 内视为并列。 */
  function strictlyHigherCount(sortedAsc, value) {
    let lo = 0;
    let hi = sortedAsc.length;
    const threshold = value + 1e-9;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (sortedAsc[mid] > threshold) hi = mid;
      else lo = mid + 1;
    }
    return sortedAsc.length - lo;
  }

  /**
   * 构建逐周文档：按联盟/赛季/规则/数据版本在调用方缓存；
   * 位置周排名使用完整联盟样本（同周同主位置），不在筛选子集内重排。
   */
  function buildWeeklyDoc(options = {}) {
    const players = Array.isArray(options.players) ? options.players : [];
    const rules =
      options.rules && typeof options.rules === 'object' && !Array.isArray(options.rules)
        ? options.rules
        : {};
    const hasRules = Object.keys(rules).length > 0;
    const league = String(options.league || '');
    const leagueName = String(options.leagueName || '');
    const season = Number(options.season) || null;
    const dataVersion = String(options.dataVersion || '');
    const rulesSource = String(options.rulesSource || '');
    const sourceLabel = String(options.sourceLabel || 'Atlas 逐周分片（players-*.json）');
    const weeksReg = (Array.isArray(options.weeksReg) ? options.weeksReg : [])
      .map(Number)
      .filter((w) => Number.isInteger(w) && w >= WEEK_MIN && w <= WEEK_MAX);
    const regMax = weeksReg.length ? Math.max(...weeksReg) : 0;
    const byeMap = buildByeWeekMap(options.byeWeeks);
    const coverage = computeTeamCoverage(players, byeMap);
    const doc = {
      schema: SCHEMA,
      ok: false,
      reason: '',
      league,
      leagueName,
      season,
      dataVersion,
      rulesSource,
      sourceLabel,
      axis: WEEK_AXIS.slice(),
      weeksReg,
      settledWeeks: [],
      maxSettledWeek: 0,
      byeMap,
      coverage: {
        teams: coverage.teams,
        hasByeDoc: coverage.hasByeDoc,
        byWeek: coverage.byWeek,
      },
      totals: {
        players: players.length,
        records: 0,
        validEntries: 0,
        duplicateEntries: 0,
        conflictEntries: 0,
        emptyCountEntries: 0,
        zeroPointEntries: 0,
        negativeEntries: 0,
        missingCountEntries: 0,
        statusCounts: {},
      },
      byKey: {},
      aliases: {},
    };
    if (!hasRules) {
      doc.reason = '无可靠计分规则：未计算周分（不套用默认规则）';
      return doc;
    }
    doc.ok = true;
    const settledWeeks = WEEK_AXIS.filter(
      (w) => coverage.byWeek[w]?.complete && (weeksReg.length === 0 || weeksReg.includes(w))
    );
    const settledSet = new Set(settledWeeks);
    doc.settledWeeks = settledWeeks;
    doc.maxSettledWeek = settledWeeks.length ? Math.max(...settledWeeks) : 0;
    const statusCounts = {};

    const records = [];
    for (const p of players) {
      if (!p || typeof p !== 'object') continue;
      const key = canonicalKeyForPlayer(p);
      if (!key || doc.byKey[key]) continue;
      const pos = String(p.position || p.pos || '')
        .trim()
        .toUpperCase();
      const rawPos = String(p.rawPosition || p.rawPos || pos || '')
        .trim()
        .toUpperCase();
      const dedup = dedupeWeekEntries(p.weekly);
      const teamsInLog = new Set();
      const currentTeam = normalizeTeam(p.team);
      if (currentTeam) teamsInLog.add(currentTeam);
      for (const raw of Array.isArray(p.weekly) ? p.weekly : []) {
        const t = normalizeTeam(raw?.team);
        if (t) teamsInLog.add(t);
      }
      const entries = [];
      const validWeeks = [];
      const validPoints = [];
      const parts = {};
      function collect(key, value) {
        const group = value < 0 ? 'loss' : sourceFor(key);
        parts[group] = (parts[group] || 0) + value;
      }
      let hasRecords = Array.isArray(p.weekly);
      for (const week of WEEK_AXIS) {
        const raw = dedup.byWeek.get(week);
        let entry;
        if (!settledSet.has(week)) {
          const future = regMax > 0 ? week > regMax : week > doc.maxSettledWeek;
          entry = {
            week,
            valid: false,
            pts: null,
            opp: '',
            team: '',
            status: future ? 'future' : 'unsettled',
            label: future ? '未来周（未结算）' : '未结算',
            note: future
              ? '超出常规赛已提供周次，尚未结算，不计入统计'
              : '该周尚未结算（或数据覆盖不完整），不计入统计',
          };
        } else if (raw && raw.conflict) {
          entry = {
            week,
            valid: false,
            pts: null,
            opp: raw.opp || '',
            team: raw.team || '',
            status: 'conflict',
            label: '记录冲突（已隔离）',
            note: '同周存在冲突记录，按「冲突不重复累加」隔离，不计入统计',
          };
        } else if (raw && !raw.counts) {
          entry = {
            week,
            valid: false,
            pts: null,
            opp: raw.opp || '',
            team: raw.team || '',
            status: 'missing',
            label: '记录缺失（缺计分明细）',
            note: '周记录存在但缺少 counts 计分明细，不视作 0 分',
          };
        } else if (raw) {
          const pts = scoreCounts(raw.counts, rules, rawPos, collect);
          const emptyCount = Object.keys(raw.counts).length === 0;
          const isNeg = pts < 0;
          const isZero = !isNeg && Math.abs(pts) <= 1e-12;
          let status = 'played';
          let label = '出赛';
          let note = '';
          if (emptyCount) {
            status = 'zero';
            label = '出赛（0 分，无统计记录）';
            note = '周比赛日志记录存在但 counts 为空，按官方计分函数得 0.00 分（有出场记录证据）';
          } else if (isNeg) {
            status = 'negative';
            label = '出赛（负分）';
            note = '官方计分函数结果为负分，计入有效出场';
          } else if (isZero) {
            status = 'zero';
            label = '出赛（0 分）';
            note = '官方计分函数结果为 0.00 分，计入有效出场';
          }
          entry = {
            week,
            valid: true,
            pts,
            opp: raw.opp || '',
            team: raw.team || '',
            status,
            label,
            note,
            evidence: emptyCount ? 'log-empty' : 'log',
          };
          validWeeks.push(week);
          validPoints.push(pts);
          doc.totals.validEntries += 1;
          if (emptyCount) doc.totals.emptyCountEntries += 1;
          if (isZero) doc.totals.zeroPointEntries += 1;
          if (isNeg) doc.totals.negativeEntries += 1;
        } else {
          const teamPlays = [...teamsInLog].some((t) => coverage.teamWeekRecords[week]?.has(t));
          const allTeamsBye =
            teamsInLog.size > 0 && [...teamsInLog].every((t) => byeMap[t] === week);
          const isBye = !teamPlays || allTeamsBye;
          entry = {
            week,
            valid: false,
            pts: null,
            opp: '',
            team: '',
            status: isBye ? 'bye' : 'dnp',
            label: isBye ? '轮空' : '未出场（无出场记录）',
            note: isBye
              ? '该队当周轮空（无比赛）'
              : '该队当周有比赛但无该球员出场记录，不视作 0 分',
          };
        }
        statusCounts[entry.status] = (statusCounts[entry.status] || 0) + 1;
        entries.push(entry);
      }
      doc.totals.duplicateEntries += dedup.duplicates;
      doc.totals.conflictEntries += dedup.conflicts;
      if (!hasRecords) doc.totals.missingCountEntries += 1;
      const stats = evaluateWeekRecords(validPoints);
      const record = {
        key,
        espnId: String(p.espnId ?? '').trim(),
        id: String(p.id ?? '').trim(),
        name: String(p.name ?? '').trim() || '（未知球员）',
        pos,
        rawPos,
        team: currentTeam,
        parts: validPoints.length ? parts : null,
        special: p.totals || null,
        rawGames: Number.isFinite(Number(p.games)) ? Number(p.games) : null,
        hasRecords,
        entries,
        validWeeks,
        validPoints,
        stats,
        anomalies: dedup.anomalies,
      };
      records.push(record);
      doc.byKey[key] = record;
      doc.aliases[key] = key;
      if (record.espnId) doc.aliases[record.espnId] = key;
      if (record.id) doc.aliases[record.id] = key;
      if (p.playerKey) doc.aliases[String(p.playerKey).trim()] = key;
    }
    doc.totals.records = records.length;
    doc.totals.statusCounts = statusCounts;

    rankWeekly(records);
    return doc;
  }
  function rankWeekly(records) {
    // 位置周排名池：同周、同主位置、全联盟完整有效样本。
    const pools = new Map();
    for (const record of records) {
      for (const entry of record.entries) {
        if (!entry.valid || !record.pos) continue;
        const poolKey = `${entry.week}|${record.pos}`;
        let list = pools.get(poolKey);
        if (!list) {
          list = [];
          pools.set(poolKey, list);
        }
        list.push(entry.pts);
      }
    }
    for (const list of pools.values()) list.sort((a, b) => a - b);

    for (const record of records) {
      let top5Count = 0;
      let top5Eligible = 0;
      let top10Count = 0;
      let top10Eligible = 0;
      for (const entry of record.entries) {
        if (!entry.valid || !record.pos) continue;
        const pool = pools.get(`${entry.week}|${record.pos}`);
        if (!pool || !pool.length) continue;
        const higher = strictlyHigherCount(pool, entry.pts);
        const rank = higher + 1;
        entry.posRank = rank;
        entry.posPool = pool.length;
        if (pool.length >= TOP5_MIN) {
          top5Eligible += 1;
          if (rank <= TOP5_MIN) top5Count += 1;
        }
        if (pool.length >= TOP10_MIN) {
          top10Eligible += 1;
          if (rank <= TOP10_MIN) top10Count += 1;
        }
      }
      record.stats.top5Eligible = top5Eligible;
      record.stats.top5Count = top5Eligible > 0 ? top5Count : null;
      record.stats.top10Eligible = top10Eligible;
      record.stats.top10Count = top10Eligible > 0 ? top10Count : null;
    }
  }

  function candidateKeys(row) {
    if (!row || typeof row !== 'object') return [];
    const out = [];
    const add = (v) => {
      const s = String(v ?? '').trim();
      if (!s) return;
      if (!out.includes(s)) out.push(s);
    };
    const espn = String(row.espnId ?? '').trim();
    if (espn) {
      add(`espn:${espn}`);
      add(espn);
    }
    for (const raw of [row.playerKey, row.id, row.atlasId, row.key, row.gsisId]) {
      if (raw == null) continue;
      const s = String(raw).trim();
      if (!s) continue;
      add(s);
      if (s.startsWith('espn:')) {
        const tail = s.slice(5);
        if (tail) add(tail);
      } else if (/^\d+$/.test(s)) {
        add(`espn:${s}`);
      }
    }
    return out;
  }

  function findRecord(doc, row) {
    if (!doc || !doc.byKey) return null;
    for (const key of candidateKeys(row)) {
      if (doc.byKey[key]) return doc.byKey[key];
      const alias = doc.aliases && doc.aliases[key];
      if (alias && doc.byKey[alias]) return doc.byKey[alias];
    }
    return null;
  }

  // ===== 展示格式（仅展示舍入，计算全程使用原值） =====

  function fmtScore(v) {
    return validScoreNumber(v) ? v.toFixed(2) : '—';
  }

  function fmtPct(ratio) {
    return validScoreNumber(ratio) ? `${(ratio * 100).toFixed(1)}%` : '—';
  }

  function signedNumber(v, digits = 2) {
    if (!validScoreNumber(v)) return '—';
    const fixed = v.toFixed(digits);
    if (Number(fixed) === 0) return (0).toFixed(digits);
    return v > 0 ? `+${fixed}` : fixed;
  }

  function fmtSignedPct(v) {
    if (!validScoreNumber(v)) return '—';
    return `${signedNumber(v, 1)}%`;
  }

  function directionWord(delta) {
    if (!validScoreNumber(delta)) return '';
    if (Math.abs(delta) < 0.5 * 10 ** -2) return '持平';
    return delta > 0 ? '高于' : '低于';
  }

  function fmtDeltaText(delta) {
    if (!validScoreNumber(delta)) return '—';
    return `${signedNumber(delta, 2)}（${directionWord(delta)}）`;
  }

  function deltaVsAvgText(pts, mu) {
    if (!validScoreNumber(pts) || !validScoreNumber(mu)) return '—';
    const d = pts - mu;
    const base = `${signedNumber(d, 2)}（${directionWord(d)}周均）`;
    if (mu > 0) return `${base} · ${fmtSignedPct((d / mu) * 100)}`;
    return base;
  }

  function buildSegments(validEntries) {
    // Only connect observations. Keep their actual week coordinates and never synthesize scores.
    return validEntries.length ? [validEntries] : [];
  }

  function lineTone(valid) {
    if (valid.length < 2) return '#9eb4ce';
    return valid[valid.length - 1].pts >= valid[0].pts ? '#60dec4' : '#ff998f';
  }

  function markerHtml(kind, cx, cy, r) {
    cx = Number(cx);
    cy = Number(cy);
    if (kind === 'neg') {
      const s = r + 0.5;
      return `<polygon class="spark-pt spark-neg" points="${cx},${cy + s} ${cx - s},${cy - s * 0.8} ${cx + s},${cy - s * 0.8}" />`;
    }
    if (kind === 'zero') {
      const s = r + 0.2;
      return `<polygon class="spark-pt spark-zero" points="${cx},${cy - s} ${cx + s},${cy} ${cx},${cy + s} ${cx - s},${cy}" />`;
    }
    return `<circle class="spark-pt spark-pos" cx="${cx}" cy="${cy}" r="${r}" />`;
  }

  function pointKind(pts) {
    if (pts < 0) return 'neg';
    if (Math.abs(pts) <= 1e-12) return 'zero';
    return 'pos';
  }

  /** 小图折线（W1–W18 固定轴；跨缺周连接；零分在零线、负分在下方；形状区分正/零/负）。 */
  function renderSparkSvg(record) {
    const valid = (record?.entries || []).filter((e) => e.valid);
    if (!valid.length) return '';
    const W = 154;
    const H = 42;
    const padX = 5;
    const top = 4;
    const bottom = 37;
    const vals = valid.map((e) => e.pts);
    const lo = Math.min(0, ...vals);
    const hiRaw = Math.max(0, ...vals);
    const hi = hiRaw === lo ? hiRaw + 1 : hiRaw;
    const x = (week) => padX + ((week - WEEK_MIN) / (WEEK_MAX - WEEK_MIN)) * (W - padX * 2);
    const y = (v) => bottom - ((v - lo) / (hi - lo)) * (bottom - top);
    const zeroY = y(0);
    const segments = buildSegments(valid);
    const parts = [];
    parts.push(
      `<line class="spark-zero-line" x1="${padX}" y1="${zeroY.toFixed(2)}" x2="${W - padX}" y2="${zeroY.toFixed(2)}" />`
    );
    for (const seg of segments) {
      if (seg.length >= 2) {
        const pts = seg.map((e) => `${x(e.week).toFixed(2)},${y(e.pts).toFixed(2)}`).join(' ');
        parts.push(`<polyline class="spark-line" points="${pts}" />`);
      }
      for (const e of seg) {
        parts.push(markerHtml(pointKind(e.pts), x(e.week).toFixed(2), y(e.pts).toFixed(2), 2.9));
      }
    }
    return (
      `<svg class="center-wk-spark" style="--wk-tone:${lineTone(valid)}" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" aria-hidden="true" focusable="false">` +
      parts.join('') +
      '</svg>'
    );
  }

  /** 动态列「周分折线」单元格内容：可点击/键盘打开周表。 */
  function renderSparkCellHtml(record, opts = {}) {
    const name = String(opts.name || record?.name || '该球员');
    const stats = record?.stats || {};
    const svg = renderSparkSvg(record);
    if (!svg) return '';
    const missing = (record.entries || [])
      .filter((e) => ['bye', 'dnp', 'missing', 'conflict'].includes(e.status))
      .map((e) => `W${e.week}`);
    const label =
      `${name} 周分折线：有效 ${stats.n} 场，周均 ${fmtScore(stats.mu)}，最高 ${fmtScore(stats.max)}` +
      (missing.length ? `，缺周 ${missing.join('、')}` : '') +
      '；点击或按回车打开 W1–W18 周分明细表';
    return (
      `<button type="button" class="center-wk-spark-btn" data-center-action="weekly-open" data-center-player-key="${esc(record.key)}" aria-label="${esc(label)}" title="${esc(label)}">` +
      svg +
      '</button>'
    );
  }

  /** 周表明细折线（固定 W1–W18 周轴）。 */
  function renderWeekChartSvg(record) {
    const valid = (record?.entries || []).filter((e) => e.valid);
    const W = 340;
    const H = 156;
    const padL = 30;
    const padR = 10;
    const top = 14;
    const bottom = H - 28;
    const vals = valid.map((e) => e.pts);
    const lo = vals.length ? Math.min(0, ...vals) : 0;
    const hiRaw = vals.length ? Math.max(0, ...vals) : 0;
    const hi = hiRaw === lo ? hiRaw + 1 : hiRaw;
    const x = (week) => padL + ((week - WEEK_MIN) / (WEEK_MAX - WEEK_MIN)) * (W - padL - padR);
    const y = (v) => bottom - ((v - lo) / (hi - lo)) * (bottom - top);
    const zeroY = y(0);
    const parts = [];
    parts.push(
      `<rect class="wk-plot-bg" x="${padL}" y="${top}" width="${W - padL - padR}" height="${bottom - top}" rx="4" />`
    );
    // 水平参考线：上限 / 零线 / 下限
    for (const [val, cls] of [
      [hiRaw, 'wk-grid-line'],
      [0, 'wk-zero-line'],
      [lo, 'wk-grid-line'],
    ]) {
      const yy = y(val).toFixed(2);
      parts.push(`<line class="${cls}" x1="${padL}" y1="${yy}" x2="${W - padR}" y2="${yy}" />`);
    }
    const axisLabels = [
      [hiRaw, y(hiRaw), 'wk-axis-text'],
      [0, zeroY, 'wk-axis-text wk-zero-text'],
      [lo, y(lo), 'wk-axis-text'],
    ];
    for (const [val, yy, cls] of axisLabels) {
      parts.push(
        `<text class="${cls}" x="${padL - 4}" y="${(yy + 3).toFixed(2)}" text-anchor="end">${esc(fmtScore(val))}</text>`
      );
    }
    // 固定周轴刻度（W1–W18 全部刻度；标签按间隔显示避免重叠）
    const labeled = new Set([1, 3, 5, 7, 9, 11, 13, 15, 18]);
    for (const week of WEEK_AXIS) {
      const xx = x(week).toFixed(2);
      parts.push(
        `<line class="wk-tick" x1="${xx}" y1="${bottom}" x2="${xx}" y2="${bottom + 3.5}" />`
      );
      if (labeled.has(week)) {
        parts.push(
          `<text class="wk-axis-text" x="${xx}" y="${H - 8}" text-anchor="middle">W${week}</text>`
        );
      }
    }
    if (valid.length) {
      const segments = buildSegments(valid);
      for (const seg of segments) {
        if (seg.length >= 2) {
          const pts = seg.map((e) => `${x(e.week).toFixed(2)},${y(e.pts).toFixed(2)}`).join(' ');
          parts.push(`<polyline class="wk-line" points="${pts}" />`);
        }
        for (const e of seg) {
          const cx = x(e.week).toFixed(2);
          const cy = y(e.pts).toFixed(2);
          const kind = pointKind(e.pts);
          const title = `W${e.week}：${fmtScore(e.pts)} 分 · ${statusLabel(e)}${e.opp ? ` · 对手 ${e.opp}` : ''}`;
          parts.push(
            `<g class="wk-pt wk-pt-${kind}" data-week-point="${e.week}"><title>${esc(title)}</title>${markerHtml(kind, cx, cy, 4.4)}</g>`
          );
        }
      }
      const last = valid[valid.length - 1];
      const lx = x(last.week);
      const ly = y(last.pts);
      const anchor = last.week >= 14 ? 'end' : last.week <= 3 ? 'start' : 'middle';
      const lxText = anchor === 'end' ? lx + 4 : anchor === 'start' ? lx - 4 : lx;
      const lyText = Math.max(top + 9, ly - 8);
      parts.push(
        `<text class="wk-last-label" x="${lxText.toFixed(2)}" y="${lyText.toFixed(2)}" text-anchor="${anchor}">W${last.week} ${esc(fmtScore(last.pts))}</text>`
      );
    }
    return (
      `<svg class="center-week-chart" style="--wk-tone:${lineTone(valid)}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(weekChartAria(record))}" preserveAspectRatio="xMidYMid meet">` +
      parts.join('') +
      '</svg>'
    );
  }

  function weekChartAria(record) {
    const stats = record?.stats || {};
    if (!stats.n)
      return `${record?.name || '该球员'} 暂无有效已结算出场，周分折线为空（W1–W18 固定周轴）。`;
    const missing = (record.entries || [])
      .filter((e) => ['bye', 'dnp', 'missing', 'conflict'].includes(e.status))
      .map((e) => `W${e.week}`);
    return (
      `${record.name} W1–W18 逐周得分折线：有效 ${stats.n} 场，周均 ${fmtScore(stats.mu)}，` +
      `最高 ${fmtScore(stats.max)}，最低 ${fmtScore(stats.min)}` +
      (missing.length ? `；缺周 ${missing.join('、')}（跨周连接，不补分）` : '') +
      '；零分位于零线、负分位于零线下方。'
    );
  }

  function fmtSignedAbsAndPct(absDelta, pctDelta) {
    const absText = validScoreNumber(absDelta) ? signedNumber(absDelta, 2) : '—';
    if (!validScoreNumber(pctDelta)) return absText;
    return `${absText}（${fmtSignedPct(pctDelta)}）`;
  }

  function deltaSummaryHtml(record) {
    const stats = record?.stats || {};
    const valid = (record?.entries || []).filter((e) => e.valid);
    if (!stats.n || !valid.length) {
      return '<p class="center-week-delta" data-week-delta="1">暂无可核实的有效出场，无法计算变化。</p>';
    }
    const last = valid[valid.length - 1];
    const prev = valid.length >= 2 ? valid[valid.length - 2] : null;
    const dAvg = last.pts - stats.mu;
    let text = `最近一场 W${last.week}：${fmtScore(last.pts)} 分（${statusLabel(last)}${last.opp ? `，对手 ${last.opp}` : ''}）；较周均 μ ${fmtScore(stats.mu)}：${deltaVsAvgText(last.pts, stats.mu)}（${directionWord(dAvg)}周均）。`;
    if (prev) {
      const dPrev = last.pts - prev.pts;
      const pctPrev = Math.abs(prev.pts) > 1e-9 ? (dPrev / Math.abs(prev.pts)) * 100 : null;
      text += ` 较上一有效场（W${prev.week} ${fmtScore(prev.pts)}）：${fmtSignedAbsAndPct(dPrev, pctPrev)}（${directionWord(dPrev)}上一场）。`;
    }
    if (stats.n >= 5 && validScoreNumber(stats.diff5)) {
      text += ` 近五场相对周均变化：${fmtSignedPct(stats.diff5)}（${directionWord(stats.diff5)}周均）。`;
    }
    return `<p class="center-week-delta" data-week-delta="1">${esc(text)}</p>`;
  }

  function renderWeekTableHtml(record) {
    const stats = record?.stats || {};
    const mu = stats.mu;
    const rows = (record?.entries || [])
      .map((entry) => {
        const valid = entry.valid;
        const deltaText = valid && validScoreNumber(mu) ? deltaVsAvgText(entry.pts, mu) : '—';
        const extra =
          valid && entry.posRank ? `该周同位置第 ${entry.posRank}/${entry.posPool}` : '';
        const note = [entry.note, extra].filter(Boolean).join('；');
        return (
          `<tr class="center-week-row${valid ? ' is-valid' : ' is-invalid'}" data-week="${entry.week}" data-week-status="${esc(entry.status)}">` +
          `<th scope="row" class="wk-col-week">W${entry.week}</th>` +
          `<td class="wk-col-score">${valid ? esc(fmtScore(entry.pts)) : '—'}</td>` +
          `<td class="wk-col-status"><span class="center-wk-status center-wk-status-${esc(entry.status)}">${esc(statusLabel(entry))}</span></td>` +
          `<td class="wk-col-opp">${entry.opp ? esc(`vs ${entry.opp}`) : '—'}</td>` +
          `<td class="wk-col-delta">${esc(deltaText)}</td>` +
          `<td class="wk-col-note">${esc(note || '—')}</td>` +
          '</tr>'
        );
      })
      .join('');
    return (
      '<div class="center-week-table-scroll"><table class="center-week-table" aria-label="W1–W18 逐周得分明细表">' +
      '<thead><tr><th scope="col">周次</th><th scope="col">分数</th><th scope="col">状态</th><th scope="col">对手</th><th scope="col">相对周均</th><th scope="col">说明</th></tr></thead>' +
      `<tbody>${rows}</tbody></table></div>`
    );
  }

  /** 周分明细弹窗内容：折线（可独立缩放）+ W1–W18 周表 + 来源与口径。 */
  function renderWeekDialogHtml(record, opts = {}) {
    if (!record) return '';
    const zoomRaw = Number(opts.zoom);
    const zoom = [1, 1.5, 2, 2.5].includes(zoomRaw) ? zoomRaw : 1;
    const stats = record.stats || {};
    const season = opts.season ?? opts.docSeason ?? '';
    const source = opts.sourceLine || record.sourceLabel || 'Atlas 逐周分片 × 当前联盟计分规则';
    const settledWeeks = Array.isArray(opts.settledWeeks) ? opts.settledWeeks : [];
    const settledLabel = settledWeeks.length
      ? `${weeksRangeLabel(settledWeeks)}（已结算 ${settledWeeks.length} 周，周轴固定 W1–W18）`
      : '按已结算覆盖显示（周轴固定 W1–W18）';
    const rawGames = record.rawGames;
    const gamesDiff =
      rawGames != null && stats.n !== rawGames
        ? `；赛季汇总出场 ${rawGames} 场，差 ${rawGames - stats.n} 场（见周表状态说明）`
        : rawGames != null
          ? `；与 WB-07 汇总出场 ${rawGames} 场一致`
          : '';
    const n = stats.n || 0;
    const sub =
      `${esc(record.pos || '—')} · ${esc(record.team || '—')} · ${season ? `${esc(String(season))} 赛季` : ''} ` +
      `有效 ${n} 场 / 统计周 ${esc(settledLabel)} · 来源：${esc(source)}`;
    const zoomOutDisabled = zoom <= 1 ? ' disabled' : '';
    const zoomInDisabled = zoom >= 2.5 ? ' disabled' : '';
    const noDataNote = n
      ? ''
      : '<p class="center-week-empty" data-week-empty="1">该球员在当前联盟/赛季无有效已结算出场记录（N=0）：保留球员行并标注缺失，不绘制虚假折线，也不把缺记录当作 0 分。</p>';
    const chart = n
      ? `<div class="center-week-chart-scroll" data-week-chart-scroll="1" style="--week-zoom:${zoom}">${renderWeekChartSvg(record)}</div>` +
        deltaSummaryHtml(record)
      : '';
    return (
      '<div class="center-week-backdrop" data-center-action="weekly-backdrop" aria-hidden="true"></div>' +
      '<div class="center-week-dialog" role="dialog" aria-modal="true" aria-labelledby="center-week-title">' +
      '<div class="center-week-head">' +
      `<div><h2 id="center-week-title">${esc(record.name)} · 逐周得分明细（${esc(String(season || ''))}）</h2>` +
      `<p class="center-week-sub" data-week-sub="1">${sub}</p></div>` +
      '<button type="button" class="center-week-close" data-center-action="weekly-close" aria-label="关闭周分明细并返回列表">×</button>' +
      '</div>' +
      '<div class="center-week-toolbar">' +
      '<span class="center-week-legend">图例：● 正分　◆ 零分（零线）　▲ 负分（零线下方）　连线跨过缺周，不补分。线色比较首末场，近五场变化以周均为基准。</span>' +
      '<span class="center-week-zoom" role="group" aria-label="折线小图独立缩放">' +
      `<button type="button" class="center-week-zoom-btn" data-center-action="weekly-zoom-out" aria-label="缩小折线小图"${zoomOutDisabled}>－</button>` +
      `<span class="center-week-zoom-label" data-week-zoom-label="1">${Math.round(zoom * 100)}%</span>` +
      `<button type="button" class="center-week-zoom-btn" data-center-action="weekly-zoom-in" aria-label="放大折线小图"${zoomInDisabled}>＋</button>` +
      '<button type="button" class="center-week-zoom-btn" data-center-action="weekly-zoom-reset">重置</button>' +
      '</span></div>' +
      noDataNote +
      chart +
      renderWeekTableHtml(record) +
      '<div class="center-week-foot">' +
      `<p>口径：仅计入周号递增的已结算有效出场（n=${n}）；周均 μ = 有效分数和 ÷ n，与 WB-07 赛季场均（总分 ÷ 出场）分开口径，不回写 WB-07${esc(gamesDiff)}。</p>` +
      '<p>分位数按升序 q×(n−1) 相邻线性插值（n≥2）；总体标准差 = √(Σ(x−μ)²/n)（n≥2）；达标 ≥0.8μ、低迷 &lt;0.5μ、爆发 ≥1.5μ（n≥2 且 μ&gt;0，含边界）；连续达标自最近有效场向前计算；近五变化 = (近五均分/μ−1)×100%（n≥5 且 μ&gt;0）；全程不逐步舍入，展示才保留两位/一位百分比。</p>' +
      '</div></div>'
    );
  }

  function weeksRangeLabel(weeks) {
    const list = (Array.isArray(weeks) ? weeks : [])
      .map(Number)
      .filter((w) => Number.isFinite(w))
      .sort((a, b) => a - b);
    if (!list.length) return '—';
    return `W${list[0]}–W${list[list.length - 1]}`;
  }

  function summarizeOptions(players, rules) {
    // 供最小批量方案评估：仅统计规则可用性，不修改数据
    return {
      players: Array.isArray(players) ? players.length : 0,
      hasRules: Boolean(rules && Object.keys(rules).length),
    };
  }

  const teamKeys = {
    89: 'D/ST 0 Pts Allowed',
    90: 'D/ST 1-6 Pts Allowed',
    91: 'D/ST 7-13 Pts Allowed',
    92: 'D/ST 14-17 Pts Allowed',
    122: 'D/ST 18-27 Pts Allowed',
    123: 'D/ST 28-34 Pts Allowed',
    124: 'D/ST 35-45 Pts Allowed',
    125: 'D/ST 46+ Pts Allowed',
    128: 'D/ST <100 Yds Allowed',
    129: 'D/ST 100-199 Yds Allowed',
    130: 'D/ST 200-299 Yds Allowed',
    131: 'D/ST 300-349 Yds Allowed',
    132: 'D/ST 350-399 Yds Allowed',
    133: 'D/ST 400-449 Yds Allowed',
    134: 'D/ST 450-499 Yds Allowed',
    135: 'D/ST 500-549 Yds Allowed',
    136: 'D/ST 550+ Yds Allowed',
    99: 'D/ST Sacks',
    95: 'D/ST Def INT',
    96: 'D/ST Fumble Rec',
    106: 'D/ST Forced Fumble',
    97: 'D/ST Blocked Kick',
    98: 'D/ST Safety',
    93: 'Blocked Kick Return TD',
    101: 'KR TD',
    102: 'PR TD',
    103: 'INT Return TD',
    104: 'Fumble Return TD',
    114: 'Kickoff Return Yds',
    115: 'Punt Return Yds',
    206: 'D/ST Def 2PT Return',
    209: 'D/ST Def 1PT Safety',
  };
  function dstRecords(data, rules) {
    if (
      data?.season !== 2026 ||
      data.through !== 14 ||
      data.rows?.length !== 32 ||
      !Object.values(teamKeys).every((k) => Number.isFinite(rules[k]))
    )
      return null;
    const out = {};
    for (const row of data.rows) {
      if (!/^-[0-9]+$/.test(row.espnId) || out[row.espnId] || Object.keys(row.weeks).length !== 13)
        return null;
      const parts = {},
        special = { sacks: 0, def_int: 0, forced_fumble: 0, fumble_rec: 0, krYds: 0, prYds: 0 },
        validPoints = [];
      for (const [week, counts] of Object.entries(row.weeks)) {
        if (!Number.isInteger(+week) || +week < 1 || +week > 14) return null;
        let sum = 0,
          pa = 0,
          ya = 0;
        for (const [k, n] of Object.entries(counts)) {
          if (!teamKeys[k] || !Number.isFinite(n)) return null;
          const id = Number(k);
          if ([89, 90, 91, 92, 122, 123, 124, 125].includes(id)) pa += n;
          if (id >= 128 && id <= 136) ya += n;
          const category =
            id === 99
              ? 'sack'
              : id === 95
                ? 'pd'
                : [93, 101, 102, 103, 104].includes(id)
                  ? 'td'
                  : [114, 115].includes(id)
                    ? 'ret'
                    : teamKeys[k].endsWith('Allowed')
                      ? 'tier'
                      : 'event';
          const pts = n * rules[teamKeys[k]];
          const group = pts < 0 ? 'loss' : category;
          parts[group] = (parts[group] || 0) + pts;
          sum += pts;
          const metric = {
            99: 'sacks',
            95: 'def_int',
            106: 'forced_fumble',
            96: 'fumble_rec',
            114: 'krYds',
            115: 'prYds',
          }[k];
          if (metric) special[metric] += n;
        }
        if (pa !== 1 || ya !== 1) return null;
        validPoints.push(Math.round(sum * 10000) / 10000);
      }
      const validWeeks = Object.keys(row.weeks).map(Number);
      const entries = WEEK_AXIS.map((week) => {
        const idx = validWeeks.indexOf(week);
        const valid = idx !== -1;
        const pts = valid ? validPoints[idx] : null;
        return {
          week,
          valid,
          pts,
          team: row.team,
          opp: '',
          status: valid
            ? pts < 0
              ? 'negative'
              : pts === 0
                ? 'zero'
                : 'played'
            : week > 14
              ? 'pending'
              : 'bye',
          label: valid ? '已赛' : week > 14 ? '未纳入' : '轮空',
          note: '',
        };
      });
      out[row.espnId] = {
        team: row.team,
        pos: 'DST',
        parts,
        special,
        validPoints,
        key: 'DST:' + row.team,
        espnId: row.espnId,
        name: row.name || row.team + ' D/ST',
        validWeeks,
        entries,
        hasRecords: true,
        rawGames: validWeeks.length,
        stats: evaluateWeekRecords(validPoints),
      };
    }
    rankWeekly(Object.values(out));
    return out;
  }

  const api = {
    dstRecords,
    SCHEMA,
    WEEK_MIN,
    WEEK_MAX,
    WEEK_AXIS,
    TOP5_MIN,
    TOP10_MIN,
    STATUS_LABELS,
    TEAM_ALIASES,
    normalizeTeam,
    statusLabel,
    quantileSorted,
    meanOf,
    populationStd,
    evaluateWeekRecords,
    buildByeWeekMap,
    computeTeamCoverage,
    dedupeWeekEntries,
    strictlyHigherCount,
    buildWeeklyDoc,
    findRecord,
    candidateKeys,
    fmtScore,
    fmtPct,
    signedNumber,
    fmtSignedPct,
    directionWord,
    fmtDeltaText,
    deltaVsAvgText,
    buildSegments,
    renderSparkSvg,
    renderSparkCellHtml,
    renderWeekChartSvg,
    renderWeekDialogHtml,
    renderWeekTableHtml,
    weeksRangeLabel,
    summarizeOptions,
  };
  root.JFFLAtlasCenterWeekly = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : window);
