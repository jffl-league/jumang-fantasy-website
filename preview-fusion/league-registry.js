/* Registry and path resolver for multi-league static data isolation. */
(function (root) {
  'use strict';

  const STORAGE_KEY = 'jfflActiveLeague';
  const DEFAULT_ENTRY = Object.freeze({
    slug: 'elite',
    name: '巨蟒橄榄球范特西精英盟',
    shortName: '精英盟',
    leagueId: 1669256142,
    dataDir: 'data',
    longReport: '周报长图.png',
    buildInfo: 'build-info.json',
    syncStatus: 'data/sync-status.json',
    brand: {
      title: '巨蟒橄榄球范特西联盟',
      code: 'JFFL',
      established: 2026,
      logo: 'assets/jffl-logo.webp',
      qrcode: 'assets/jffl-qrcode.png',
    },
    capabilities: { pbp: true, report: true, longReport: true },
  });

  let currentManifest = {
    schemaVersion: 1,
    defaultLeague: 'elite',
    leagues: [DEFAULT_ENTRY],
  };
  let activeEntry = DEFAULT_ENTRY;

  function cleanRel(raw, fallback) {
    const val = typeof raw === 'string' && raw.trim() ? raw.trim() : fallback;
    return val.replace(/^\/+|\/+$/g, '');
  }

  function parseRequestedSlug(searchStr) {
    try {
      const q = new URLSearchParams(
        typeof searchStr === 'string' ? searchStr : root.location?.search || ''
      );
      const raw = (q.get('league') || q.get('slot') || '').trim().toLowerCase();
      return /^[a-z0-9_-]+$/.test(raw) ? raw : '';
    } catch {
      return '';
    }
  }

  function readSavedSlug() {
    try {
      const raw = (root.localStorage?.getItem(STORAGE_KEY) || '').trim().toLowerCase();
      return /^[a-z0-9_-]+$/.test(raw) ? raw : '';
    } catch {
      return '';
    }
  }

  function saveSlug(slug) {
    try {
      root.localStorage?.setItem(STORAGE_KEY, String(slug || ''));
    } catch {}
  }

  function resolveActiveEntry(manifest, requestedSlug, savedSlug) {
    const list =
      manifest && Array.isArray(manifest.leagues) && manifest.leagues.length
        ? manifest.leagues
        : [DEFAULT_ENTRY];
    const findBySlug = (s) =>
      s ? list.find((item) => item && String(item.slug).toLowerCase() === s) : null;
    const picked =
      findBySlug(requestedSlug) ||
      findBySlug(savedSlug) ||
      findBySlug(manifest?.defaultLeague) ||
      list[0] ||
      DEFAULT_ENTRY;
    return {
      ...DEFAULT_ENTRY,
      ...picked,
      dataDir: cleanRel(picked.dataDir, DEFAULT_ENTRY.dataDir),
      longReport: cleanRel(picked.longReport, DEFAULT_ENTRY.longReport),
      buildInfo: cleanRel(picked.buildInfo, DEFAULT_ENTRY.buildInfo),
      syncStatus: cleanRel(picked.syncStatus, DEFAULT_ENTRY.syncStatus),
      brand: { ...DEFAULT_ENTRY.brand, ...(picked.brand || {}) },
    };
  }

  function dataUrl(entry, fileName) {
    const dir = cleanRel(entry?.dataDir, DEFAULT_ENTRY.dataDir);
    const file = String(fileName || '').replace(/^\/+/, '');
    return `${dir}/${file}`;
  }

  function longReportUrl(entry) {
    return cleanRel(entry?.longReport, DEFAULT_ENTRY.longReport);
  }

  function buildInfoUrl(entry) {
    return cleanRel(entry?.buildInfo, DEFAULT_ENTRY.buildInfo);
  }

  function syncStatusUrl(entry) {
    return cleanRel(entry?.syncStatus, DEFAULT_ENTRY.syncStatus);
  }

  function byeWeeksUrls(entry) {
    const primary = dataUrl(entry, 'bye-weeks.json');
    const fallback = 'data/bye-weeks.json';
    return primary === fallback ? [primary] : [primary, fallback];
  }

  async function loadManifest() {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), 3000);
    try {
      const r = await fetch('data/leagues.json', { cache: 'no-cache', signal: ctl.signal });
      if (r.ok) {
        const data = await r.json();
        if (data && Array.isArray(data.leagues) && data.leagues.length) {
          currentManifest = data;
        }
      }
    } catch {
      /* Fallback to single-league DEFAULT_ENTRY when leagues.json is absent. */
    } finally {
      clearTimeout(timer);
    }
    const req = parseRequestedSlug();
    const saved = req ? '' : readSavedSlug();
    activeEntry = resolveActiveEntry(currentManifest, req, saved);
    if (req) saveSlug(activeEntry.slug);
    return { manifest: currentManifest, active: activeEntry };
  }

  function setActive(entryOrSlug) {
    if (typeof entryOrSlug === 'string') {
      activeEntry = resolveActiveEntry(currentManifest, entryOrSlug.toLowerCase(), '');
    } else if (entryOrSlug && typeof entryOrSlug === 'object') {
      activeEntry = resolveActiveEntry(currentManifest, entryOrSlug.slug, '');
    }
    saveSlug(activeEntry.slug);
    return activeEntry;
  }

  function updateUrl(slug) {
    try {
      if (!root.history?.replaceState || !root.location) return;
      const u = new URL(root.location.href);
      u.searchParams.delete('slot');
      if (slug && slug !== currentManifest.defaultLeague) {
        u.searchParams.set('league', slug);
      } else {
        u.searchParams.delete('league');
      }
      root.history.replaceState(null, '', u.toString());
    } catch {}
  }

  const api = {
    DEFAULT_ENTRY,
    parseRequestedSlug,
    resolveActiveEntry,
    dataUrl,
    longReportUrl,
    buildInfoUrl,
    syncStatusUrl,
    byeWeeksUrls,
    loadManifest,
    getManifest: () => currentManifest,
    getActive: () => activeEntry,
    setActive,
    updateUrl,
  };
  root.JFFLLeagueRegistry = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
