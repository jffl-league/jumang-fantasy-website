/* JFFL Player Data Center · 关注与对比（本地轻量记忆，不新增常驻名单页面）。 */
(function (root) {
  'use strict';

  const FOLLOW_STORAGE_KEY = 'jfflAtlasFollow';
  const COMPARE_STORAGE_KEY = 'jfflAtlasCompare';
  const META_STORAGE_KEY = 'jfflAtlasFollowMeta';
  const MAX_COMPARE = 4;
  const UNKNOWN_NAME = '未载入球员';
  const UNKNOWN_POS = '—';

  function normalizeKeys(raw) {
    const list = Array.isArray(raw) ? raw : [];
    const out = [];
    for (const item of list) {
      const key = String(item ?? '').trim();
      if (key && !out.includes(key)) out.push(key);
    }
    return out;
  }

  function normalizeMeta(raw) {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
    const out = {};
    for (const key of Object.keys(raw)) {
      const item = raw[key];
      if (!item || typeof item !== 'object') continue;
      const name = String(item.name ?? '').trim();
      const position = String(item.position ?? '')
        .trim()
        .toUpperCase();
      if (!name && !position) continue;
      out[String(key)] = { name: name || UNKNOWN_NAME, position: position || UNKNOWN_POS };
    }
    return out;
  }

  function toggleKey(rawList, key, max = 0) {
    const target = String(key ?? '').trim();
    const list = normalizeKeys(rawList);
    if (!target) return list;
    if (list.includes(target)) return list.filter((item) => item !== target);
    if (max > 0 && list.length >= max) return list;
    return [...list, target];
  }

  /** 托盘展示用：只给姓名与位置，永不回显内部 ID。 */
  function describeKey(key, meta, lookup) {
    const id = String(key ?? '').trim();
    const stored = meta && typeof meta === 'object' ? meta[id] : null;
    const known = lookup && typeof lookup === 'object' ? lookup[id] : null;
    const name =
      String((known && known.name) || (stored && stored.name) || '').trim() || UNKNOWN_NAME;
    const position = String(
      (known && (known.position || known.pos)) || (stored && stored.position) || ''
    )
      .trim()
      .toUpperCase();
    return { name, position: position || UNKNOWN_POS };
  }

  function createFollowStore(storageLike) {
    const storage = storageLike || null;
    let memoryFollow = [];
    let memoryCompare = [];
    let memoryMeta = {};

    function read(key, fallback) {
      if (!storage || typeof storage.getItem !== 'function') return fallback;
      try {
        const text = storage.getItem(key);
        if (!text) return fallback;
        return JSON.parse(text);
      } catch (_err) {
        return fallback;
      }
    }

    function readList(key) {
      const parsed = read(key, null);
      return Array.isArray(parsed) ? normalizeKeys(parsed) : null;
    }

    function write(key, value) {
      if (storage && typeof storage.setItem === 'function') {
        try {
          storage.setItem(key, JSON.stringify(value));
        } catch (_err) {
          /* 存储不可用时退化为内存状态 */
        }
      }
    }

    function meta() {
      const parsed = normalizeMeta(read(META_STORAGE_KEY, null));
      if (Object.keys(parsed).length) memoryMeta = { ...memoryMeta, ...parsed };
      return { ...memoryMeta };
    }

    function remember(key, info) {
      const id = String(key ?? '').trim();
      if (!id || !info || typeof info !== 'object') return;
      const name = String(info.name ?? info.playerName ?? '').trim();
      const position = String(info.position ?? info.pos ?? '')
        .trim()
        .toUpperCase();
      if (!name && !position) return;
      memoryMeta[id] = { name: name || UNKNOWN_NAME, position: position || UNKNOWN_POS };
      write(META_STORAGE_KEY, memoryMeta);
    }

    function follows() {
      const stored = readList(FOLLOW_STORAGE_KEY);
      if (stored) memoryFollow = stored;
      return [...memoryFollow];
    }

    function compares() {
      const stored = readList(COMPARE_STORAGE_KEY);
      if (stored) memoryCompare = stored;
      return [...memoryCompare];
    }

    function toggleFollow(key, info) {
      if (info) remember(key, info);
      memoryFollow = toggleKey(follows(), key, 0);
      write(FOLLOW_STORAGE_KEY, memoryFollow);
      return memoryFollow;
    }

    function toggleCompare(key, info) {
      if (info) remember(key, info);
      const current = compares();
      const next = toggleKey(current, key, MAX_COMPARE);
      memoryCompare = next;
      write(COMPARE_STORAGE_KEY, memoryCompare);
      return {
        list: memoryCompare,
        limitReached:
          !current.includes(String(key ?? '').trim()) &&
          next.length === current.length &&
          current.length >= MAX_COMPARE,
      };
    }

    function clearCompare() {
      for (const key of compares()) toggleCompare(key);
      memoryCompare = [];
      write(COMPARE_STORAGE_KEY, []);
      return [];
    }

    function isFollowed(key) {
      return follows().includes(String(key ?? '').trim());
    }

    function isCompared(key) {
      return compares().includes(String(key ?? '').trim());
    }

    return {
      follows,
      compares,
      toggleFollow,
      toggleCompare,
      clearCompare,
      isFollowed,
      isCompared,
      remember,
      meta,
      describe: (key, lookup) => describeKey(key, meta(), lookup),
    };
  }

  const api = {
    FOLLOW_STORAGE_KEY,
    COMPARE_STORAGE_KEY,
    META_STORAGE_KEY,
    MAX_COMPARE,
    normalizeKeys,
    normalizeMeta,
    toggleKey,
    describeKey,
    createFollowStore,
  };
  root.JFFLAtlasCenterFollow = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
