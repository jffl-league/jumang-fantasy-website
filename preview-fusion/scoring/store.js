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
  async function read(path, signal, base) {
    const url = new URL(base + path, document.baseURI);
    if (url.origin !== location.origin || !url.pathname.endsWith('.json'))
      throw Error('Invalid path');
    const response = await fetch(url, { signal, cache: 'no-cache' });
    if (!response.ok) throw Error('Unavailable');
    return response.json();
  }

  // Both pages resolve the same league document. Never combine partial rule sets.
  function createStore(fetchJson = read) {
    const pending = new Map();
    const lastLive = new Map();
    let manifest;
    async function load(info, season, base) {
      const archive = root.JFFLRuleArchive?.[info.slug];
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 5000);
      let entry = info.leagueId != null ? info : null;
      let doc;
      try {
        if (!entry) {
          manifest ??= await fetchJson('data/leagues.json', controller.signal, base);
          entry = manifest.leagues.find((l) => l.slug === info.slug && l.season === season);
        }
        const path = entry?.scoring || (entry?.dataDir && entry.dataDir + '/scoring.json');
        if (path) doc = await fetchJson(path, controller.signal, base);
      } catch {
        // Only use the bundled identity if the registry itself was unavailable.
        if (!entry && !manifest && archive?.season === season && archive.leagueSlug === info.slug)
          entry = { slug: info.slug, season, leagueId: archive.leagueId };
      } finally {
        clearTimeout(timer);
      }
      const key = JSON.stringify([season, info.slug, entry?.leagueId]);
      let result = resolve(info, season, entry, doc, archive);
      if (doc && result.rules === doc.rules) lastLive.set(key, result.rules);
      else if (
        lastLive.has(key) &&
        String(entry?.leagueId) === String(info.leagueId ?? entry?.leagueId)
      )
        result = { rules: lastLive.get(key), source: '上次验证的联盟配置 · 本次更新失败' };
      return { ...result, slug: info.slug, season };
    }
    function get(info, season, base = '../') {
      const key = JSON.stringify([season, info.slug, info.leagueId, base]);
      if (!pending.has(key))
        pending.set(
          key,
          load(info, season, base).finally(() => pending.delete(key))
        );
      return pending.get(key);
    }
    return { get };
  }
  root.JFFLScoringStore = { ...createStore(), createStore, select, resolve };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.JFFLScoringStore;
})(globalThis);
