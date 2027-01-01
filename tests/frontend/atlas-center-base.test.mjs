import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '../..');
const require = createRequire(import.meta.url);
globalThis.JFFLUtils = {
  esc: (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    ),
};
const Base = require('../../preview-fusion/atlas/center-base.js');
const Center = require('../../preview-fusion/atlas/center-list.js');

function baseRow(playerKey, name, extra = {}) {
  return {
    playerKey,
    entityType: 'player',
    status: 'base_only',
    hasAtlas: false,
    name,
    position: 'WR',
    rawPosition: 'WR',
    positionMissing: false,
    positionNote: null,
    team: 'BAL',
    teamState: 'active',
    teamNote: null,
    espnId: '100',
    gsisId: playerKey,
    atlasId: null,
    atlasRank: null,
    evidence: ['league_roster_snapshot'],
    ...extra,
  };
}

function sampleDoc(overrides = {}) {
  const rows = overrides.rows || [
    baseRow('00-0001', 'Byron Young', {
      status: 'atlas',
      hasAtlas: true,
      position: 'DL',
      rawPosition: 'DE',
      team: 'LAR',
      atlasId: '00-0001',
      atlasRank: 32,
      evidence: ['atlas_index'],
    }),
    baseRow('00-0002', 'Byron Young', {
      status: 'atlas',
      hasAtlas: true,
      position: 'DL',
      rawPosition: 'DT',
      team: 'PHI',
      atlasId: '00-0002',
      atlasRank: 113,
      evidence: ['atlas_index'],
    }),
    baseRow('00-0003', 'Lamar Jackson', { position: 'QB', rawPosition: 'QB', team: 'BAL' }),
    baseRow('00-0004', 'Derwin James Jr.', {
      position: '',
      rawPosition: 'FS',
      positionMissing: true,
      positionNote: 'nflverse 位置：FS',
      team: 'LAC',
    }),
    baseRow('00-0005', 'Tyreek Hill', {
      position: 'WR',
      team: '',
      teamState: 'free_agent',
      teamNote: 'nflverse 历史名录：MIA',
    }),
    baseRow('DST:SF', '49ers D/ST', {
      entityType: 'team_entity',
      status: 'team_entity',
      position: 'D/ST',
      rawPosition: 'D/ST',
      team: 'SF',
      espnId: '-16025',
    }),
  ];
  const doc = {
    schema: 'wb04a-base-list-1',
    generatedAt: '2026-12-26T10:00:00Z',
    season: 2026,
    week: 15,
    weekLabel: 'W15',
    scope: 'verified_identity',
    dataVersion: 'v-test-1',
    counts: { all: 6, atlas: 2, baseOnly: 3, dst: 1, missingPosition: 1 },
    sources: [
      {
        id: 'atlas_index',
        type: 'atlas_index',
        label: '球员图鉴索引（atlas-index.json）',
        appliesTo: ['elite', 'rookie', 'salarycap'],
        appliesToLabel: '精英盟 / 新人盟 / 工资帽盟',
        season: 2026,
        weeks: [1, 2, 3, 4, 5],
        observedAt: null,
        timeNote: '时间未提供',
        note: '图鉴说明',
      },
      {
        id: 'snapshot:elite',
        type: 'league_roster_snapshot',
        label: '精英盟 W15 名册快照',
        appliesTo: ['elite'],
        appliesToLabel: '精英盟',
        season: 2026,
        weeks: [],
        week: 15,
        coverage: 'W15 · 名册快照 40 行',
        observedAt: '2026-12-16T07:30:08.227778+00:00',
        note: '快照说明',
      },
    ],
    exclusions: {
      parquetOnlyNotListed: 12,
      conflictRecords: 0,
      pendingRecords: 1,
      marketArchive: 'W13 ESPN 市场归档未纳入基础名单',
    },
    ...overrides,
  };
  if (!overrides.rows) doc.rows = rows;
  return doc;
}

function jsonResponse(doc) {
  const text = typeof doc === 'string' ? doc : JSON.stringify(doc);
  return {
    ok: true,
    status: 200,
    text: async () => text,
    json: async () => JSON.parse(text),
  };
}

test('parseBaseListText rejects HTML, empty and malformed payloads', () => {
  assert.throws(
    () => Base.parseBaseListText('<!DOCTYPE html><html>404</html>'),
    (err) => err.code === 'format'
  );
  assert.throws(
    () => Base.parseBaseListText('   '),
    (err) => err.code === 'format'
  );
  assert.throws(
    () => Base.parseBaseListText('{"schema":'),
    (err) => err.code === 'format'
  );
  assert.equal(Base.parseBaseListText(JSON.stringify(sampleDoc())).schema, 'wb04a-base-list-1');
});

test('validateBaseListDoc enforces schema, season, rows and row shape', () => {
  const bad = [
    null,
    [],
    { schema: 'other', season: 2026, rows: [] },
    { schema: 'wb04a-base-list-1', rows: [] },
    { schema: 'wb04a-base-list-1', season: 2026, rows: {} },
    { schema: 'wb04a-base-list-1', season: 2026, rows: [{ playerKey: '', status: 'atlas' }] },
    {
      schema: 'wb04a-base-list-1',
      season: 2026,
      rows: [{ playerKey: 'x', status: 'mystery' }],
    },
  ];
  for (const doc of bad) {
    assert.throws(
      () => Base.validateBaseListDoc(doc),
      (err) => err.code === 'schema'
    );
  }
  assert.equal(Base.validateBaseListDoc(sampleDoc()).rows.length, 6);
});

test('readBaseListResponse handles text(), json() and rejects HTML strings', async () => {
  const doc = sampleDoc();
  assert.equal((await Base.readBaseListResponse(jsonResponse(doc))).schema, doc.schema);
  const jsonOnly = { ok: true, status: 200, json: async () => doc };
  assert.equal((await Base.readBaseListResponse(jsonOnly)).schema, doc.schema);
  await assert.rejects(
    () => Base.readBaseListResponse(jsonResponse('<html><body>404</body></html>')),
    (err) => err.code === 'format'
  );
  const throwingJson = {
    ok: true,
    status: 200,
    json: async () => {
      throw new SyntaxError('Unexpected token <');
    },
  };
  await assert.rejects(
    () => Base.readBaseListResponse(throwingJson),
    (err) => err.code === 'format'
  );
});

test('buildBaseRows derives status, ranks, labels and notes without inventing data', () => {
  const built = Base.buildBaseRows(sampleDoc());
  assert.equal(built.rows.length, 6);
  const byKey = Object.fromEntries(built.rows.map((row) => [row.id, row]));
  assert.equal(byKey['00-0001'].rank, 32);
  assert.equal(byKey['00-0001'].status, 'atlas');
  assert.equal(byKey['00-0001'].statusLabel, '图鉴可用');
  assert.equal(byKey['00-0003'].rank, null);
  assert.equal(byKey['00-0003'].statusLabel, '仅基础资料');
  assert.equal(byKey['00-0004'].pos, '');
  assert.equal(byKey['00-0004'].positionMissing, true);
  assert.match(byKey['00-0004'].note, /位置缺失/);
  assert.match(byKey['00-0004'].note, /nflverse 位置：FS/);
  assert.equal(byKey['00-0004'].rawPos, 'FS');
  assert.equal(byKey['00-0005'].teamLabel, 'FA');
  assert.equal(byKey['00-0005'].teamState, 'free_agent');
  assert.match(byKey['00-0005'].note, /自由球员/);
  assert.match(byKey['00-0005'].note, /nflverse 历史名录：MIA/);
  assert.equal(byKey['DST:SF'].status, 'team_entity');
  assert.equal(byKey['DST:SF'].pos, 'D/ST');
  assert.equal(byKey['DST:SF'].rawPos, 'D/ST');
  assert.equal(byKey['DST:SF'].espnId, '-16025');
  assert.equal(byKey['DST:SF'].rank, null);
  assert.equal(byKey['DST:SF'].statusLabel, 'D/ST 团队');
  assert.equal(byKey['00-0001'].name === byKey['00-0002'].name, true);
  assert.notEqual(byKey['00-0001'].playerKey, byKey['00-0002'].playerKey);
  assert.equal(built.meta.dataVersion, 'v-test-1');
  assert.equal(built.meta.counts.all, 6);
  assert.equal(built.meta.counts.atlas, 2);
});

test('buildBaseRows drops duplicate player keys deterministically and records anomalies', () => {
  const doc = sampleDoc({
    rows: [
      baseRow('00-0009', 'First'),
      baseRow('00-0009', 'Duplicate'),
      baseRow('00-0010', 'Other'),
    ],
  });
  const built = Base.buildBaseRows(doc);
  assert.deepEqual(
    built.rows.map((row) => row.name),
    ['First', 'Other']
  );
  assert.equal(built.anomalies.length, 1);
  assert.equal(built.anomalies[0].reason, 'duplicate-key');
});

test('same-name players keep independent rows and deterministic id tie-break in name sort', () => {
  const built = Base.buildBaseRows(sampleDoc());
  const sorted = Center.sortCenterRows(built.rows, { key: 'name', dir: 'asc' });
  const byrons = sorted.filter((row) => row.name === 'Byron Young');
  assert.deepEqual(
    byrons.map((row) => row.playerKey),
    ['00-0001', '00-0002']
  );
  assert.equal(new Set(sorted.map((row) => row.id)).size, built.rows.length);
});

test('filterBaseRows supports all / atlas / base / D/ST and combined filters', () => {
  const { rows } = Base.buildBaseRows(sampleDoc());
  const ids = (filters) =>
    Base.filterBaseRows(rows, filters)
      .map((row) => row.id)
      .sort();
  assert.equal(Base.filterBaseRows(rows, {}).length, 6);
  assert.deepEqual(ids({ baseFilter: 'atlas' }), ['00-0001', '00-0002']);
  assert.deepEqual(ids({ baseFilter: 'base' }), ['00-0003', '00-0004', '00-0005']);
  assert.deepEqual(ids({ baseFilter: 'dst' }), ['DST:SF']);
  assert.deepEqual(ids({ positions: ['D/ST'] }), ['DST:SF']);
  assert.deepEqual(ids({ positions: ['DL'], baseFilter: 'atlas' }), ['00-0001', '00-0002']);
  assert.deepEqual(ids({ team: 'PHI' }), ['00-0002']);
  assert.deepEqual(ids({ query: 'byron' }), ['00-0001', '00-0002']);
  assert.deepEqual(ids({ query: 'FS' }), ['00-0004']);
  assert.deepEqual(ids({ query: 'lamar bal' }), ['00-0003']);
  assert.deepEqual(ids({ query: 'zzz' }), []);
  assert.equal(Base.normalizeBaseFilter('DST'), 'dst');
  assert.equal(Base.normalizeBaseFilter('weird'), 'all');
  assert.deepEqual(Base.normalizeBasePositions('dl,d/st,xx'), ['DL', 'D/ST']);
});

test('formatSource marks missing observation time as 时间未提供 and formats observedAt', () => {
  const doc = sampleDoc();
  const atlasInfo = Base.formatSource(doc.sources[0]);
  assert.equal(atlasInfo.observedAt, '时间未提供');
  assert.equal(atlasInfo.typeLabel, '图鉴索引');
  assert.equal(atlasInfo.appliesTo, '精英盟 / 新人盟 / 工资帽盟');
  assert.equal(atlasInfo.season, '2026');
  assert.equal(atlasInfo.coverage, 'W1–W5');
  const snapInfo = Base.formatSource(doc.sources[1]);
  assert.equal(snapInfo.typeLabel, '联盟名册快照');
  assert.equal(snapInfo.coverage, 'W15 · 名册快照 40 行');
  assert.equal(snapInfo.observedAt, '2026-12-16 07:30:08 UTC');
  const empty = Base.formatSource({});
  assert.equal(empty.observedAt, '时间未提供');
  assert.equal(empty.coverage, '覆盖周未提供');
  assert.equal(empty.typeLabel, '未知来源');
});

test('error messages stay actionable in Chinese for each failure code', () => {
  assert.match(Base.errorMessage(Base.makeError('unavailable', 'HTTP 404')), /基础名单暂未接入/);
  assert.match(Base.errorMessage(Base.makeError('format', 'HTML')), /数据格式异常/);
  assert.match(Base.errorMessage(Base.makeError('schema', 'bad')), /字段不符合约定/);
  assert.match(Base.errorMessage(Base.makeError('timeout', 'slow')), /超时/);
  assert.match(Base.errorMessage(new Error('boom')), /基础名单读取失败/);
});

test('base list store fetches once per league+season, dedupes concurrent loads and force refreshes', async () => {
  let calls = 0;
  const store = Base.createBaseListStore({
    fetchImpl: async () => {
      calls += 1;
      await new Promise((resolve) => setTimeout(resolve, 5));
      return jsonResponse(sampleDoc());
    },
  });
  const [a, b] = await Promise.all([
    store.load({ league: 'elite', season: 2026 }),
    store.load({ league: 'elite', season: 2026 }),
  ]);
  assert.equal(calls, 1);
  assert.equal(a.dataVersion, b.dataVersion);
  assert.equal(store.stats.fetches, 1);
  assert.equal(store.stats.cacheHits, 1);
  await store.load({ league: 'elite', season: 2026 });
  assert.equal(calls, 1);
  assert.equal(store.stats.cacheHits, 2);
  await store.load({ league: 'rookie', season: 2026 });
  assert.equal(calls, 2);
  await store.load({ league: 'elite', season: 2026, force: true });
  assert.equal(calls, 3);
  assert.equal(store.peek({ league: 'elite', season: 2026 }).dataVersion, 'v-test-1');
});

test('base list store rejects 404/HTML/schema and clears failures for retry', async () => {
  let mode = '404';
  const store = Base.createBaseListStore({
    fetchImpl: async () => {
      if (mode === '404') return { ok: false, status: 404, text: async () => 'Not Found' };
      if (mode === 'html') return jsonResponse('<html>oops</html>');
      if (mode === 'schema') return jsonResponse({ schema: 'wrong', season: 2026, rows: [] });
      return jsonResponse(sampleDoc());
    },
  });
  await assert.rejects(
    () => store.load({ league: 'elite', season: 2026 }),
    (err) => err.code === 'unavailable'
  );
  assert.equal(store.peek({ league: 'elite', season: 2026 }), null);
  mode = 'html';
  await assert.rejects(
    () => store.load({ league: 'elite', season: 2026 }),
    (err) => err.code === 'format'
  );
  mode = 'schema';
  await assert.rejects(
    () => store.load({ league: 'elite', season: 2026 }),
    (err) => err.code === 'schema'
  );
  mode = 'ok';
  const doc = await store.load({ league: 'elite', season: 2026 });
  assert.equal(doc.schema, 'wb04a-base-list-1');
  assert.equal(store.stats.fetches, 4);
});

test('base list store times out hanging requests and normalizes the error code', async () => {
  const store = Base.createBaseListStore({
    timeoutMs: 20,
    fetchImpl: () => new Promise(() => {}),
  });
  await assert.rejects(
    () => store.load({ league: 'elite', season: 2026 }),
    (err) => err.code === 'timeout'
  );
});

test('base list store drops stale out-of-order responses without polluting newer league cache', async () => {
  let releaseElite = null;
  let calls = 0;
  const store = Base.createBaseListStore({
    fetchImpl: () => {
      calls += 1;
      if (calls === 1) {
        return new Promise((resolve) => {
          releaseElite = () => resolve(jsonResponse(sampleDoc({ dataVersion: 'old-1' })));
        });
      }
      return Promise.resolve(jsonResponse(sampleDoc({ dataVersion: 'new-2' })));
    },
  });
  const elitePromise = store.load({ league: 'elite', season: 2026 });
  const rookieDoc = await store.load({ league: 'rookie', season: 2026 });
  assert.equal(rookieDoc.dataVersion, 'new-2');
  releaseElite();
  const staleElite = await elitePromise;
  assert.equal(staleElite.dataVersion, 'old-1');
  assert.equal(store.peek({ league: 'rookie', season: 2026 }).dataVersion, 'new-2');
  assert.equal(store.peek({ league: 'elite', season: 2026 }), null);
  assert.equal(store.stats.staleDropped, 1);
});

test('base list store invalidates other league caches when dataVersion changes', async () => {
  let version = 'v1';
  const store = Base.createBaseListStore({
    fetchImpl: async () => jsonResponse(sampleDoc({ dataVersion: version })),
  });
  await store.load({ league: 'elite', season: 2026 });
  version = 'v2';
  await store.load({ league: 'rookie', season: 2026 });
  assert.equal(store.peek({ league: 'elite', season: 2026 }), null);
  assert.equal(store.peek({ league: 'rookie', season: 2026 }).dataVersion, 'v2');
  assert.equal(store.stats.versionChanges, 1);
  await store.load({ league: 'elite', season: 2026 });
  assert.equal(store.stats.fetches, 3);
});

test('base list store separates memory cache from HTTP revalidation and force gets new version', async () => {
  const seenOptions = [];
  let current = sampleDoc({ dataVersion: 'v1' });
  const store = Base.createBaseListStore({
    fetchImpl: async (_url, options) => {
      seenOptions.push(options || {});
      return jsonResponse(current);
    },
  });
  const first = await store.load({ league: 'elite', season: 2026 });
  assert.equal(first.dataVersion, 'v1');
  assert.equal(seenOptions.length, 1);
  assert.equal(seenOptions[0].cache, 'no-cache');
  assert.ok(seenOptions[0].signal);

  const cached = await store.load({ league: 'elite', season: 2026 });
  assert.equal(cached.dataVersion, 'v1');
  assert.equal(seenOptions.length, 1);
  assert.equal(store.stats.fetches, 1);
  assert.equal(store.stats.cacheHits, 1);

  current = sampleDoc({ dataVersion: 'v2' });
  const refreshed = await store.load({ league: 'elite', season: 2026, force: true });
  assert.equal(refreshed.dataVersion, 'v2');
  assert.equal(seenOptions.length, 2);
  assert.equal(seenOptions[1].cache, 'no-cache');
  assert.equal(store.peek({ league: 'elite', season: 2026 }).dataVersion, 'v2');
  assert.equal(store.stats.versionChanges, 1);
});

test('base list note keeps historical W13 archive wording without a hardcoded current week', () => {
  assert.match(Base.MARKET_ARCHIVE_NOTE, /W13 ESPN 市场归档/);
  assert.match(Base.MARKET_ARCHIVE_NOTE, /当前图鉴计分/);
  assert.doesNotMatch(Base.MARKET_ARCHIVE_NOTE, /W15/);
});

test('center modules stay on-demand behind center=1 and never load from the default atlas entry', () => {
  const indexHtml = fs.readFileSync(
    path.join(REPO_ROOT, 'preview-fusion', 'atlas', 'index.html'),
    'utf8'
  );
  const entryJs = fs.readFileSync(
    path.join(REPO_ROOT, 'preview-fusion', 'entries', 'atlas.js'),
    'utf8'
  );
  const appJs = fs.readFileSync(path.join(REPO_ROOT, 'preview-fusion', 'atlas', 'app.js'), 'utf8');
  const bridgeJs = fs.readFileSync(
    path.join(REPO_ROOT, 'preview-fusion', 'atlas', 'center-bridge.js'),
    'utf8'
  );
  assert.match(indexHtml, /<section id="atlas-center"[^>]*hidden/);
  assert.match(indexHtml, /<script type="module" src="\.\.\/entries\/atlas\.js"><\/script>/);
  assert.doesNotMatch(indexHtml, /center-(?:base|list|identity|idp)\.js/);
  for (const name of ['center-base.js', 'center-identity.js', 'center-idp.js', 'center-list.js']) {
    assert.doesNotMatch(entryJs, new RegExp(name.replace('.', '\\.')));
  }
  assert.match(
    appJs,
    /let centerMode =\s*qParams\.get\('center'\) === '1' \|\| \['season', 'draft'\]\.includes\(qParams\.get\('mode'\)\)/
  );
  assert.match(bridgeJs, /await import\('\.\/center-base\.js'\)/);
  assert.match(
    bridgeJs,
    /if \(!ctx\.isCenterMode\(\) \|\| !state\.index \|\| !baseStore\) return;/
  );
  assert.match(bridgeJs, /url: centerBaseMod\.BASE_LIST_URL/);
  assert.match(bridgeJs, /fetchImpl: \(url, opts\) => fetch\(url, opts\)/);
});
