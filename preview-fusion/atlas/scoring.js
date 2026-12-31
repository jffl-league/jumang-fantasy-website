/* Client-side mirror of src/scoring/calculator.py & src/atlas/ratings.py for live multi-league Atlas scoring. */
(function (root) {
  'use strict';

  const TIERS = ['N/A', 'E', 'D', 'C', 'B', 'A', 'S', 'S+'];
  const TIER_COLORS = [
    '#98a5b9',
    '#ff8989',
    '#ffb16e',
    '#c7d6eb',
    '#ace577',
    '#54deba',
    '#ffce66',
    '#fff49b',
  ];

  const SIMPLE_COUNT_TO_RULE = [
    ['pass_yards', 'Pass Yds'],
    ['pass_td', 'Pass TD'],
    ['pass_2pt', 'Pass 2PT'],
    ['pass_int', 'Pass INT'],
    ['sacked', 'QB Sacked'],
    ['rush_td', 'Rush TD'],
    ['rush_2pt', 'Rush 2PT'],
    ['receptions', 'Reception (PPR)'],
    ['rec_yards', 'Rec Yds'],
    ['rec_td', 'Rec TD'],
    ['rec_2pt', 'Rec 2PT'],
    ['fumble', 'Fumble'],
    ['fumble_lost', 'Fumble Lost'],
    ['fumble_rec_td', 'Fumble Rec TD'],
    ['kr_td', 'KR TD'],
    ['pr_td', 'PR TD'],
    ['kr_yards', 'Kickoff Return Yds'],
    ['pr_yards', 'Punt Return Yds'],
    ['pat_made', 'PAT Made'],
    ['pat_missed', 'PAT Missed'],
    ['fg_missed', 'FG Missed'],
    ['fg_0_39', 'FG Made (0-39 yds)'],
    ['fg_40_49', 'FG Made (40-49 yds)'],
    ['fg_50_59', 'FG Made (50-59 yds)'],
    ['fg_60_plus', 'FG Made (60+ yds)'],
    ['solo_tackles', 'Solo Tackles'],
    ['assisted_tackles', 'Assisted Tackles'],
    ['sacks', 'Sacks'],
    ['passes_defended', 'Passes Defended'],
    ['def_int', 'Def INT'],
    ['forced_fumble', 'Forced Fumble'],
    ['fumble_rec', 'Fumble Rec'],
    ['safety', 'Safety'],
    ['blocked_kick', 'Blocked Kick'],
    ['int_ret_td', 'INT Return TD'],
    ['fum_ret_td', 'Fumble Return TD'],
    ['blk_ret_td', 'Blocked Kick Return TD'],
    ['def_2pt_ret', 'Def 2PT Return'],
    ['def_1pt_safety', 'Def 1PT Safety'],
  ];

  const SALARYCAP_SUBPOS_GROUPS = {
    DT: 'DL',
    DE: 'DL',
    LB: 'LB',
    CB: 'DB',
    S: 'DB',
  };

  function num(v) {
    return typeof v === 'number' && Number.isFinite(v) ? v : Number(v) || 0;
  }

  function hasKey(obj, key) {
    return obj != null && Object.prototype.hasOwnProperty.call(obj, key);
  }

  function rushYardWeight(rules, position) {
    const pos = String(position || '')
      .trim()
      .toUpperCase();
    if (pos === 'RB' && hasKey(rules, 'Rush Yds (RB)')) return num(rules['Rush Yds (RB)']);
    if (pos !== 'RB' && hasKey(rules, 'Rush Yds (Other)')) return num(rules['Rush Yds (Other)']);
    if (hasKey(rules, 'Rush Yds')) return num(rules['Rush Yds']);
    if (hasKey(rules, 'Rush Yds (RB)')) return num(rules['Rush Yds (RB)']);
    return 0;
  }

  function scorePlayerCounts(counts, rules, position = '', observe = null) {
    if (!counts || !rules) return 0;
    let total = 0;
    function add(key, value) {
      total += value;
      if (value && typeof observe === 'function') observe(key, value);
    }
    for (let i = 0; i < SIMPLE_COUNT_TO_RULE.length; i += 1) {
      const [fieldKey, ruleKey] = SIMPLE_COUNT_TO_RULE[i];
      if (hasKey(rules, ruleKey)) {
        add(fieldKey, num(counts[fieldKey]) * num(rules[ruleKey]));
      }
    }
    const rushYds = num(counts.rush_yards);
    if (rushYds) add('rush_yards', rushYds * rushYardWeight(rules, position));

    if (hasKey(rules, 'Total Tackles')) {
      const totTackles =
        counts.total_tackles != null
          ? num(counts.total_tackles)
          : num(counts.solo_tackles) + num(counts.assisted_tackles);
      add('total_tackles', totTackles * num(rules['Total Tackles']));
    }
    if (hasKey(rules, 'Pass 400+ Bonus')) {
      const b400 =
        counts.pass_400_bonus != null
          ? num(counts.pass_400_bonus)
          : num(counts.pass_yards) >= 400
            ? 1
            : 0;
      add('pass_400_bonus', b400 * num(rules['Pass 400+ Bonus']));
    }
    if (hasKey(rules, 'Rec 200+ Bonus')) {
      const b200 =
        counts.rec_200_bonus != null
          ? num(counts.rec_200_bonus)
          : num(counts.rec_yards) >= 200
            ? 1
            : 0;
      add('rec_200_bonus', b200 * num(rules['Rec 200+ Bonus']));
    }
    return Math.round(total * 10000) / 10000;
  }

  function quantile(sortedVals, q) {
    const n = sortedVals.length;
    if (!n) return null;
    if (n === 1) return sortedVals[0];
    const clamped = Math.max(0, Math.min(1, q));
    const pos = clamped * (n - 1);
    const lo = Math.floor(pos);
    const hi = Math.min(n - 1, lo + 1);
    const frac = pos - lo;
    return sortedVals[lo] * (1 - frac) + sortedVals[hi] * frac;
  }

  function computeFloorCeiling(weeklyPoints) {
    const vals = (weeklyPoints || []).map((x) => Number(x) || 0).sort((a, b) => a - b);
    const n = vals.length;
    if (!n) return { games: 0, mean: null, p25: null, p50: null, p90: null };
    const sum = vals.reduce((acc, x) => acc + x, 0);
    return {
      games: n,
      mean: Math.round((sum / n) * 100) / 100,
      p25: Math.round(quantile(vals, 0.25) * 100) / 100,
      p50: Math.round(quantile(vals, 0.5) * 100) / 100,
      p90: Math.round(quantile(vals, 0.9) * 100) / 100,
    };
  }

  function computePlayerLeagueScore(player, rules) {
    const weekly = Array.isArray(player?.weekly) ? player.weekly : [];
    const pos = player?.rawPosition || player?.rawPos || player?.position || player?.pos || '';
    const weeklyPoints = weekly.map((w) => scorePlayerCounts(w?.counts || {}, rules, pos));
    const dist = computeFloorCeiling(weeklyPoints);
    const total = Math.round(weeklyPoints.reduce((acc, x) => acc + x, 0) * 100) / 100;
    const games = weeklyPoints.length;
    return {
      total,
      ppg: games ? Math.round((total / games) * 100) / 100 : 0,
      games,
      p25: dist.p25,
      p50: dist.p50,
      p90: dist.p90,
      weeklyPoints,
    };
  }

  function tierFromPercentile(pct, value, opts) {
    if (pct < 20) return [1, 0];
    if (pct < 40) return [2, 0];
    if (pct < 60) return [3, 0];
    if (pct < 80) return [4, 0];
    if (pct < 95) return [5, 0];
    if (pct >= 99 && opts.qualifiedCount >= opts.sPlusMinPool) {
      const denom = Math.abs(opts.p95 - opts.p50);
      const exceed = opts.lowerIsBetter ? opts.p95 - value : value - opts.p95;
      const over = denom <= 1e-12 ? 0 : Math.max(0, Math.min(1, exceed / denom));
      return [7, Math.round(over * 10000) / 10000];
    }
    return [6, 0];
  }

  function rateMetricPool(entries, opts = {}) {
    const minSample = opts.minSample ?? 1;
    const lowerIsBetter = Boolean(opts.lowerIsBetter);
    const sPlusMinPool = opts.sPlusMinPool ?? 50;

    const qualified = entries.filter(
      (e) => typeof e.value === 'number' && Number.isFinite(e.value) && (e.sample || 0) >= minSample
    );
    const valsAsc = qualified.map((e) => e.value).sort((a, b) => a - b);
    const n = valsAsc.length;
    const out = {};

    if (!n) {
      entries.forEach((e) => {
        out[e.id] = {
          tierIndex: 0,
          tier: TIERS[0],
          value: typeof e.value === 'number' && Number.isFinite(e.value) ? e.value : null,
          sample: Number(e.sample) || 0,
          minSample,
          rank: null,
          total: 0,
          percentile: null,
          median: null,
          isBest: false,
          overBoundary: 0,
        };
      });
      return out;
    }

    const p50 = quantile(valsAsc, 0.5);
    const p95 = quantile(valsAsc, lowerIsBetter ? 0.05 : 0.95);
    entries.forEach((e) => {
      const raw = typeof e.value === 'number' && Number.isFinite(e.value) ? e.value : null;
      const sample = Number(e.sample) || 0;
      if (raw === null || sample < minSample) {
        out[e.id] = {
          tierIndex: 0,
          tier: TIERS[0],
          value: raw,
          sample,
          minSample,
          rank: null,
          total: n,
          percentile: null,
          median: Math.round(p50 * 10000) / 10000,
          isBest: false,
          overBoundary: 0,
        };
        return;
      }
      let below = 0;
      let above = 0;
      for (let i = 0; i < n; i += 1) {
        const v = valsAsc[i];
        if (lowerIsBetter ? v > raw : v < raw) below += 1;
        else if (lowerIsBetter ? v < raw : v > raw) above += 1;
      }
      const pct = n === 1 ? 100 : (below / (n - 1)) * 100;
      const rank = 1 + above;
      const [tierIdx, over] = tierFromPercentile(pct, raw, {
        qualifiedCount: n,
        p50,
        p95,
        lowerIsBetter,
        sPlusMinPool,
      });
      out[e.id] = {
        tierIndex: tierIdx,
        tier: TIERS[tierIdx],
        value: Math.round(raw * 10000) / 10000,
        sample,
        minSample,
        rank,
        total: n,
        percentile: Math.round(pct * 10) / 10,
        median: Math.round(p50 * 10000) / 10000,
        isBest: rank === 1 && tierIdx > 0,
        overBoundary: over,
      };
    });
    return out;
  }

  function recomputeDynamicRatings(players, rules, opts = {}) {
    const minGames = opts.minGames ?? 8;
    const sPlusMinPool = opts.sPlusMinPool ?? 50;
    const computedById = {};
    const p25Entries = [];
    const p90Entries = [];

    (players || []).forEach((p) => {
      const score = computePlayerLeagueScore(p, rules);
      computedById[p.id] = score;
      p25Entries.push({ id: p.id, value: score.p25, sample: score.games });
      p90Entries.push({ id: p.id, value: score.p90, sample: score.games });
    });

    const p25Ratings = rateMetricPool(p25Entries, { minSample: minGames, sPlusMinPool });
    const p90Ratings = rateMetricPool(p90Entries, { minSample: minGames, sPlusMinPool });

    const out = {};
    (players || []).forEach((p) => {
      out[p.id] = {
        score: computedById[p.id],
        fantasy_p25: p25Ratings[p.id],
        fantasy_p90: p90Ratings[p.id],
      };
    });
    return out;
  }

  function normalizeSubPos(rawPos) {
    const s = String(rawPos || '')
      .trim()
      .toUpperCase();
    if (s === 'NT') return 'DT';
    if (s === 'DL' || s === 'EDGE') return 'DE';
    if (s === 'ILB' || s === 'MLB' || s === 'OLB') return 'LB';
    if (s === 'SS' || s === 'FS' || s === 'SAF' || s === 'DB') return 'S';
    return s;
  }

  function matchesSubPositionFilter(player, posFilter, subPosFilter) {
    const pos = String(player?.pos || player?.position || '').toUpperCase();
    if (posFilter && posFilter !== 'ALL' && pos !== posFilter) return false;
    if (!subPosFilter || subPosFilter === 'ALL') return true;
    const parentPos = SALARYCAP_SUBPOS_GROUPS[subPosFilter];
    if (parentPos && pos !== parentPos) return false;
    const raw = normalizeSubPos(player?.rawPos || player?.rawPosition || pos);
    return raw === subPosFilter;
  }

  const api = {
    TIERS,
    TIER_COLORS,
    SIMPLE_COUNT_TO_RULE,
    SALARYCAP_SUBPOS_GROUPS,
    scorePlayerCounts,
    computeFloorCeiling,
    computePlayerLeagueScore,
    rateMetricPool,
    recomputeDynamicRatings,
    normalizeSubPos,
    matchesSubPositionFilter,
  };

  root.JFFLAtlasScoring = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
