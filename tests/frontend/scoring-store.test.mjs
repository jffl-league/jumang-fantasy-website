import { beforeEach, test } from 'node:test';
import assert from 'node:assert/strict';
import '../../preview-fusion/scoring/archive.js';
import store from '../../preview-fusion/scoring/store.js';
const archive = globalThis.JFFLRuleArchive;
const leagues = Object.values(archive).map(({ leagueSlug: slug, season, leagueId }) => ({
  slug,
  season,
  leagueId,
  dataDir: 'data/' + slug,
}));
const index = {
  slug: 'elite',
  source: 'default_jffl',
  rules: Object.fromEntries(Object.entries(archive.elite.rules).slice(0, 39)),
};
beforeEach(() => globalThis.sessionStorage?.clear?.());
test('both pages use the same document over stale Atlas weights, and refresh after edits', async () => {
  let ppr = 0.5;
  const s = store.createStore(async (path) =>
    path === 'data/leagues.json'
      ? { leagues }
      : { ...archive.elite, rules: { ...archive.elite.rules, 'Reception (PPR)': ppr } }
  );
  for (const value of [0.5, 0, 1]) {
    ppr = value;
    const home = await s.get(leagues[0], 2026, './', { force: true });
    const atlas = await s.get(index, 2026);
    assert.deepEqual(home.rules, atlas.rules);
    assert.equal(atlas.rules['Reception (PPR)'], value);
  }
  assert.equal(Object.keys(index.rules).length, 39);
});
test('registry outage cannot restore the 39-item default for a known archive', async () => {
  const s = store.createStore(async () => {
    throw Error('offline');
  });
  assert.deepEqual((await s.get(index, 2026)).rules, archive.elite.rules);
  assert.deepEqual((await s.get({ ...index, slug: 'rookie' }, 2026)).rules, archive.rookie.rules);
  assert.notDeepEqual((await s.get(index, 2027)).rules, archive.elite.rules);
});
test('concurrent reads share one request and foreign responses cannot replace last verified data', async () => {
  let calls = 0;
  const s = store.createStore(async () =>
    ++calls === 1 ? { ...archive.elite, rules: { 'Pass TD': 7 } } : archive.rookie
  );
  await Promise.all([s.get(leagues[0], 2026), s.get(leagues[0], 2026)]);
  assert.equal(calls, 1);
  assert.deepEqual((await s.get(leagues[0], 2026, './', { force: true })).rules, { 'Pass TD': 7 });
  assert.deepEqual((await s.get(leagues[1], 2026)).rules, archive.rookie.rules);
});
test('one registry for parallel Atlas loads, no registry for home, active leagues only', async () => {
  const paths = [];
  const s = store.createStore(async (path) => {
    paths.push(path);
    if (path === 'data/leagues.json') return { leagues };
    return archive[path.split('/')[2]];
  });
  await s.get(leagues[0], 2026, './');
  assert.deepEqual(paths, ['api/data/elite/scoring']);
  await Promise.all([s.get(index, 2026), s.get({ ...index, slug: 'rookie' }, 2026)]);
  assert.deepEqual(paths, [
    'api/data/elite/scoring',
    'data/leagues.json',
    'api/data/rookie/scoring',
  ]);
});
test('fresh hit, stale preview, ETag 304, changed 200', async () => {
  let time = 0;
  const trace = [];
  const s = store.createStore(
    async (path, signal, base, meta) => {
      trace.push(meta.etag);
      if (time === 60000) {
        meta.unchanged = true;
        return null;
      }
      meta.etag = time ? '"b"' : '"a"';
      return { ...archive.elite, rules: { 'Pass TD': time ? 4 : 6 } };
    },
    () => time
  );
  const get = () =>
    s.get(leagues[0], 2026, './', { preview: (p) => trace.push(p.rules['Pass TD']) });
  await get();
  time = 59999;
  await get();
  assert.deepEqual(trace, ['']);
  time = 60000;
  assert.match((await get()).source, /304/);
  time = 119999;
  await get();
  assert.deepEqual(trace, ['', 6, '"a"']);
  time = 120000;
  assert.equal((await get()).rules['Pass TD'], 4);
  assert.deepEqual(trace, ['', 6, '"a"', 6, '"a"']);
});
test('expired entries stop being trusted after 24 hours and never leak to other ids', async () => {
  let time = 0;
  const s = store.createStore(
    async () => {
      if (time) throw Error('offline');
      return { ...archive.elite, rules: { 'Pass TD': 7 } };
    },
    () => time
  );
  const get = () => s.get(leagues[0], 2026);
  await get();
  time = 61000;
  assert.match((await get()).source, /更新失败/);
  assert.deepEqual((await s.get({ ...leagues[0], leagueId: 999 }, 2026)).rules, {});
  time = 86400000;
  assert.match((await get()).source, /归档/);
});
test('compatibility file labelled separately when database API is absent', async () => {
  const s = store.createStore(async (path) => {
    if (path.startsWith('api/')) throw Object.assign(Error(), { status: 404 });
    return archive.elite;
  });
  assert.match((await s.get(leagues[0], 2026)).source, /兼容接口/);
});
test('structured sourceStats propagate to verified profile for seed export', async () => {
  const sourceStats = [{ statId: '3', points: 0.08, pointsOverrides: {} }];
  const s = store.createStore(async (path) =>
    path === 'data/leagues.json' ? { leagues } : { ...archive.elite, sourceStats }
  );
  const profile = await s.get(leagues[0], 2026, './', { force: true });
  assert.deepEqual(profile.sourceStats, sourceStats);
});
