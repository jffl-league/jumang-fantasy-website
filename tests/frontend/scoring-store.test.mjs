import { test } from 'node:test';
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
test('both pages use the same document over stale Atlas weights, and refresh after edits', async () => {
  let ppr = 0.5;
  const s = store.createStore(async (path) =>
    path === 'data/leagues.json'
      ? { leagues }
      : { ...archive.elite, rules: { ...archive.elite.rules, 'Reception (PPR)': ppr } }
  );
  for (const value of [0.5, 0, 1]) {
    ppr = value;
    const home = await s.get(leagues[0], 2026, './');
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
  assert.deepEqual((await s.get(leagues[0], 2026)).rules, { 'Pass TD': 7 });
  assert.deepEqual((await s.get(leagues[1], 2026)).rules, archive.rookie.rules);
});
