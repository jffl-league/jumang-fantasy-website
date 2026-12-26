(function (root) {
  'use strict';
  function valid(rules) {
    return (
      rules &&
      typeof rules === 'object' &&
      !Array.isArray(rules) &&
      Object.keys(rules).length > 0 &&
      Object.values(rules).every(Number.isFinite)
    );
  }
  function select(info, season, doc) {
    if (doc && doc.leagueSlug === info.slug && doc.season === season && valid(doc.rules)) {
      const different =
        !valid(info.rules) ||
        Object.keys(info.rules).length !== Object.keys(doc.rules).length ||
        Object.entries(doc.rules).some(([k, v]) => info.rules[k] !== v);
      return {
        rules: doc.rules,
        source:
          '联盟配置 · scoring.json' +
          (different && info.rules ? ' ｜与图鉴原索引不一致，已采用当前规则。' : ''),
      };
    }
    return {
      rules: valid(info.rules) ? info.rules : {},
      source:
        info.source === 'default_jffl'
          ? '图鉴默认规则，未核实为联盟完整配置'
          : '图鉴索引快照，未加载独立联盟配置',
    };
  }
  function resolve(info, season, entry, doc, archive) {
    const matches = (d) =>
      d &&
      d.leagueSlug === info.slug &&
      d.season === season &&
      entry?.slug === info.slug &&
      entry.season === season &&
      entry.leagueId != null &&
      String(d.leagueId) === String(entry.leagueId) &&
      valid(d.rules);
    if (info.leagueId != null && String(info.leagueId) !== String(entry?.leagueId))
      return { rules: {}, source: '联盟身份不匹配' };
    if (matches(doc)) return select(info, season, doc);
    if (matches(archive)) {
      const result = select(info, season, archive);
      result.source = result.source.replace('联盟配置 · scoring.json', '仓库归档 · 非实时');
      return result;
    }
    if (!info.rules) return { rules: {}, source: '未获取到本联盟规则' };
    return select(info, season, null);
  }
  async function read(path, signal, base, meta = {}) {
    const url = new URL(base + path, document.baseURI);
    if (url.origin !== location.origin) throw Error('Invalid path');
    const headers = meta.etag ? { 'If-None-Match': meta.etag } : {};
    const response = await fetch(url, { signal, headers, cache: 'no-store' });
    if (response.status === 304 && meta.etag) {
      meta.unchanged = true;
      return null;
    }
    if (!response.ok) throw Object.assign(Error('Unavailable'), { status: response.status });
    meta.etag = response.headers.get('ETag') || '';
    return response.json();
  }
  function createStore(fetchJson = read, now = Date.now) {
    const pending = new Map(),
      memory = new Map();
    let registry;
    async function request(path, base, meta) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 5000);
      try {
        return await fetchJson(path, controller.signal, base, meta);
      } finally {
        clearTimeout(timer);
      }
    }
    async function identity(info, season, base, archive) {
      if (info.leagueId != null) return info;
      try {
        registry ??= request('data/leagues.json', base)
          .then((m) => {
            if (!Array.isArray(m?.leagues)) throw Error('Invalid registry');
            return m.leagues;
          })
          .catch((err) => {
            registry = null;
            throw err;
          });
        return (await registry).find((l) => l.slug === info.slug && l.season === season);
      } catch {
        if (archive?.season === season && archive.leagueSlug === info.slug)
          return { slug: info.slug, season, leagueId: archive.leagueId };
      }
    }
    function matches(entry, doc) {
      return valid(doc?.rules) && resolve(entry, entry.season, entry, doc).rules === doc.rules;
    }
    function cached(key, entry) {
      let row = memory.get(key);
      if (!row) {
        try {
          row = JSON.parse(root.sessionStorage?.getItem(key) || 'null');
        } catch {
          return null;
        }
      }
      if (
        !Number.isFinite(row?.time) ||
        now() < row.time ||
        now() - row.time >= 86400000 ||
        typeof row.etag !== 'string' ||
        !matches(entry, row.doc)
      )
        return null;
      memory.set(key, row);
      return row;
    }
    function save(key, row) {
      memory.set(key, row);
      try {
        root.sessionStorage?.setItem(key, JSON.stringify(row));
      } catch {
        // Storage disabled or full. Continue using memory.
      }
    }
    async function update(key, entry, base, old) {
      const meta = { etag: old?.etag || '' };
      let doc;
      try {
        doc = await request('api/data/' + encodeURIComponent(entry.slug) + '/scoring', base, meta);
      } catch (err) {
        const path = entry.scoring || (entry.dataDir && entry.dataDir + '/scoring.json');
        if (old || !path || ![404, 503].includes(err.status)) throw err;
        const fallback = await request(path, base);
        if (!matches(entry, fallback)) throw Error('Invalid snapshot');
        return { doc: fallback, label: '兼容接口 · scoring.json' };
      }
      if (meta.unchanged && old) doc = old.doc;
      if (!matches(entry, doc)) throw Error('Invalid scoring');
      const { leagueId, leagueSlug, season, rules, sourceStats } = doc;
      const clean = { leagueId, leagueSlug, season, rules };
      if (Array.isArray(sourceStats)) clean.sourceStats = sourceStats;
      save(key, { time: now(), etag: meta.etag, doc: clean });
      return {
        doc: clean,
        label: meta.unchanged ? '数据库缓存 · 304 已校验' : '数据库 API · 已核验',
      };
    }
    async function get(info, season, base = '../', options = {}) {
      const archive = root.JFFLRuleArchive?.[info.slug];
      const entry = await identity(info, season, base, archive);
      function profile(doc, label) {
        const result = resolve(info, season, entry, doc, archive);
        if (label && doc && result.rules === doc.rules)
          result.source = result.source.replace('联盟配置 · scoring.json', label);
        if (doc && result.rules === doc.rules && Array.isArray(doc.sourceStats))
          result.sourceStats = doc.sourceStats;
        return { ...result, slug: info.slug, season };
      }
      if (!entry || entry.season !== season || entry.leagueId == null) return profile(null);
      const key = 'jffl:scoring:v2:' + JSON.stringify([season, entry.slug, String(entry.leagueId)]);
      const old = cached(key, entry);
      if (old && !pending.has(key) && !options.force && now() - old.time < 60000)
        return profile(
          old.doc,
          old.failed ? '上次验证的缓存 · 更新失败，非实时' : '已验证缓存 · 60 秒内'
        );
      if (old) options.preview?.(profile(old.doc, '上次验证的缓存 · 正在校验'));
      if (!pending.has(key))
        pending.set(
          key,
          update(key, entry, base, old).finally(() => pending.delete(key))
        );
      try {
        const { doc, label } = await pending.get(key);
        return profile(doc, label);
      } catch {
        if (old) save(key, { ...old, failed: true });
        return old ? profile(old.doc, '上次验证的缓存 · 更新失败，非实时') : profile(null);
      }
    }
    return { get };
  }
  root.JFFLScoringStore = { ...createStore(), createStore, select, resolve };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.JFFLScoringStore;
})(globalThis);
