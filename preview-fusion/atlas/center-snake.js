/* JFFL Player Data Center · WB-05 蛇形签位纯计算与个人偏好存储（V1.1.3 口径）。 */
(function (root) {
  'use strict';

  const TEAMS_MIN = 6;
  const TEAMS_MAX = 18;
  const ROUNDS_MIN = 1;
  const ROUNDS_MAX = 30;
  const DEFAULT_SNAKE = { teams: 16, slot: 10, rounds: 21, jump: 1 };
  const PREFS_PREFIX = 'jffl:draft-board-snake:v1';
  const memoryPrefs = new Map();

  function toStrictInt(value) {
    if (typeof value === 'number') return Number.isInteger(value) ? value : null;
    if (typeof value !== 'string') return null;
    const text = value.trim();
    if (!/^[+-]?\d+$/.test(text)) return null;
    const num = Number(text);
    return Number.isInteger(num) ? num : null;
  }

  function intIn(value, min, max) {
    const num = toStrictInt(value);
    return num !== null && num >= min && num <= max ? num : null;
  }

  /** 第 r 轮第 s 顺位的总签位 P = (r-1)*N + (奇数轮 s，偶数轮 N+1-s)。非法输入返回 null。 */
  function pickAt(round, teams, slot) {
    const r = toStrictInt(round);
    const n = toStrictInt(teams);
    const s = toStrictInt(slot);
    if (r === null || r < 1 || n === null || n < 1 || s === null || s < 1 || s > n) return null;
    return (r - 1) * n + (r % 2 === 1 ? s : n + 1 - s);
  }

  /** 原始名次 K 的参考轮次 ceil(K/N)；超出用户设定轮数 rounds 时返回 null（轮外）。 */
  function roundAt(rank, teams, rounds) {
    const k = toStrictInt(rank);
    const n = toStrictInt(teams);
    const r = toStrictInt(rounds);
    if (k === null || k < 1 || n === null || n < 1 || r === null || r < 1) return null;
    return k <= n * r ? Math.ceil(k / n) : null;
  }

  /** 由持久化/URL 原始值恢复合法状态：非法值回默认，超界顺位收至 N。 */
  function normalizeSnakeSettings(raw) {
    const src = raw && typeof raw === 'object' ? raw : {};
    const teams = intIn(src.teams, TEAMS_MIN, TEAMS_MAX) ?? DEFAULT_SNAKE.teams;
    const slot = intIn(src.slot, 1, teams) ?? Math.min(DEFAULT_SNAKE.slot, teams);
    const rounds = intIn(src.rounds, ROUNDS_MIN, ROUNDS_MAX) ?? DEFAULT_SNAKE.rounds;
    const jump = intIn(src.jump, 1, rounds) ?? DEFAULT_SNAKE.jump;
    return { teams, slot, rounds, jump };
  }

  /** 用户编辑校验：非法输入拒绝；人数缩小时超界顺位收至 N。 */
  function validateSnakePatch(patch, current) {
    const base = normalizeSnakeSettings(current);
    const src = patch && typeof patch === 'object' ? patch : {};
    const next = { ...base };
    let clampedSlot = false;
    if (Object.prototype.hasOwnProperty.call(src, 'teams')) {
      const teams = intIn(src.teams, TEAMS_MIN, TEAMS_MAX);
      if (teams === null)
        return { ok: false, error: `联盟人数须为 ${TEAMS_MIN}–${TEAMS_MAX} 的整数` };
      next.teams = teams;
    }
    if (Object.prototype.hasOwnProperty.call(src, 'slot')) {
      const slot = intIn(src.slot, 1, next.teams);
      if (slot === null) {
        return { ok: false, error: `个人顺位须为 1–${next.teams} 的整数` };
      }
      next.slot = slot;
    } else if (next.slot > next.teams) {
      next.slot = next.teams;
      clampedSlot = true;
    }
    if (Object.prototype.hasOwnProperty.call(src, 'rounds')) {
      const rounds = intIn(src.rounds, ROUNDS_MIN, ROUNDS_MAX);
      if (rounds === null) {
        return { ok: false, error: `选秀轮次须为 ${ROUNDS_MIN}–${ROUNDS_MAX} 的整数` };
      }
      next.rounds = rounds;
    }
    if (next.jump > next.rounds) next.jump = next.rounds;
    return { ok: true, settings: next, clampedSlot };
  }

  function allPicks(settings) {
    const s = normalizeSnakeSettings(settings);
    const out = [];
    for (let r = 1; r <= s.rounds; r += 1) out.push({ round: r, pick: pickAt(r, s.teams, s.slot) });
    return out;
  }

  function normalizeRangeCap(rangeLimit) {
    if (rangeLimit === 'all') return 500;
    const num = toStrictInt(rangeLimit);
    return num !== null && num >= 1 ? Math.min(500, num) : 400;
  }

  /** 横向个人签位条：全部 rounds 签位都计算，超出当前范围上限的签位禁用并给出原因。 */
  function buildPickRail(settings, rangeLimit) {
    const s = normalizeSnakeSettings(settings);
    const cap = normalizeRangeCap(rangeLimit);
    const buttons = [];
    for (let r = 1; r <= s.rounds; r += 1) {
      const pick = pickAt(r, s.teams, s.slot);
      const disabled = pick === null || pick > cap;
      const reason = disabled ? `超出当前前 ${cap} 展示范围（当前上限 ${cap} 名）` : '';
      buttons.push({
        round: r,
        pick,
        disabled,
        reason,
        selected: r === s.jump,
        label: `R${r} #${pick}`,
      });
    }
    return {
      buttons,
      rangeLimit: cap,
      enabledCount: buttons.filter((b) => !b.disabled).length,
      disabledCount: buttons.filter((b) => b.disabled).length,
    };
  }

  /**
   * 计算全轮签位标记：K 永远取原始 displayRank，绝不用筛选后行号。
   * 支持排名正序与倒序；非排名排序时 active=false（隐藏红线）。
   * 目标被筛除但同轮有可见球员时插入「该名次已筛除」行，且不为相邻球员打高亮；
   * 整轮无可见球员时不画假线。
   */
  function computePickMarkers(displayRows, settings, options = {}) {
    const s = normalizeSnakeSettings(settings);
    const byIndex = new Map();
    const positions = new Map();
    const exactRanks = new Set();
    const rows = Array.isArray(displayRows) ? displayRows : [];
    if (options.sortKey && options.sortKey !== 'rank') {
      return {
        active: false,
        reason: 'non_rank_sort',
        dir: 1,
        byIndex,
        positions,
        exactRanks,
        count: 0,
      };
    }
    const dir = options.sortDir === 'desc' || options.sortDir === -1 ? -1 : 1;
    const hi = normalizeRangeCap(options.rangeLimit);
    let at = 0;
    for (let i = 0; i < s.rounds; i += 1) {
      const r = dir === 1 ? i + 1 : s.rounds - i;
      const p = pickAt(r, s.teams, s.slot);
      if (p === null || p > hi) continue;
      while (at < rows.length && (Number(rows[at] && rows[at].displayRank) - p) * dir < 0) {
        at += 1;
      }
      const exact = Boolean(rows[at]) && Number(rows[at].displayRank) === p;
      if (!exact) {
        const roundVisible = rows.some((row) => roundAt(row.displayRank, s.teams, s.rounds) === r);
        if (!roundVisible) continue;
      }
      const marker = {
        round: r,
        pick: p,
        exact,
        id: `board-pick-${r}`,
        label: `我的第 ${r} 轮 · 总第 ${p} 签`,
        note: exact ? '' : '该名次已筛除',
      };
      const list = byIndex.get(at) || [];
      list.push(marker);
      byIndex.set(at, list);
      positions.set(r, at);
      if (exact) exactRanks.add(p);
    }
    return { active: true, dir, byIndex, positions, exactRanks, count: positions.size };
  }

  function prefsKey(season, league) {
    return `${PREFS_PREFIX}:${String(season || 'unknown')}:${String(league || 'unknown')}`;
  }

  function resolveStorage(storage) {
    if (storage) return storage;
    try {
      return root.localStorage || null;
    } catch (_err) {
      return null;
    }
  }

  /** 读取本地偏好（按赛季+联盟隔离）；存储不可用时使用内存降级。 */
  function loadPrefs(storage, season, league) {
    const key = prefsKey(season, league);
    const store = resolveStorage(storage);
    let rawText = null;
    let persistent = false;
    if (store && typeof store.getItem === 'function') {
      try {
        rawText = store.getItem(key);
        persistent = true;
      } catch (_err) {
        rawText = null;
      }
    }
    if (rawText === null && memoryPrefs.has(key)) rawText = memoryPrefs.get(key);
    let parsed = {};
    if (rawText) {
      try {
        const obj = JSON.parse(rawText);
        if (obj && typeof obj === 'object') parsed = obj;
      } catch (_err) {
        parsed = {};
      }
    }
    const settings = normalizeSnakeSettings(parsed.settings || parsed);
    // 首次默认折叠（直接展示「展开选秀设置 · N队 · 第S顺位 · R轮」摘要），用户展开状态持久化记忆
    const settingsOpen = parsed.settingsOpen === true;
    return { settings, settingsOpen, persistent };
  }

  /** 写入偏好：同时更新会话内存副本；localStorage 不可写时返回 persistent=false。 */
  function savePrefs(storage, season, league, settings, settingsOpen) {
    const key = prefsKey(season, league);
    const normalized = normalizeSnakeSettings(settings);
    const payload = JSON.stringify({
      settings: normalized,
      settingsOpen: settingsOpen !== false,
    });
    memoryPrefs.set(key, payload);
    const store = resolveStorage(storage);
    if (store && typeof store.setItem === 'function') {
      try {
        store.setItem(key, payload);
        return true;
      } catch (_err) {
        return false;
      }
    }
    return false;
  }

  const api = {
    TEAMS_MIN,
    TEAMS_MAX,
    ROUNDS_MIN,
    ROUNDS_MAX,
    DEFAULT_SNAKE,
    toStrictInt,
    pickAt,
    roundAt,
    normalizeSnakeSettings,
    validateSnakePatch,
    allPicks,
    buildPickRail,
    computePickMarkers,
    prefsKey,
    loadPrefs,
    savePrefs,
  };
  root.JFFLAtlasCenterSnake = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
