import store from '../../preview-fusion/scoring/store.js';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import viewer from '../../preview-fusion/scoring/viewer.js';
const info = { slug: 'elite', source: 'default_jffl', rules: { 'Pass TD': 6 } };
const doc = { leagueSlug: 'elite', season: 2026, rules: { 'Pass TD': 4 } };
test('read-only league snapshot distinguishes drift', () => {
  const selected = store.select(info, 2026, doc);
  assert.equal(selected.rules['Pass TD'], 4);
  assert.match(selected.source, /不一致/);
  assert.equal(info.rules['Pass TD'], 6);
  assert.doesNotMatch(store.select(info, 2026, { ...doc, rules: info.rules }).source, /不一致/);
});
test('missing, foreign, stale or malformed snapshots retain Atlas source', () => {
  for (const data of [
    null,
    { ...doc, leagueSlug: 'other' },
    { ...doc, season: 2025 },
    { ...doc, rules: { x: null } },
    { ...doc, rules: {} },
  ]) {
    const result = store.select(info, 2026, data);
    assert.equal(result.rules, info.rules);
    assert.match(result.source, /默认/);
  }
});
test('bilingual search preserves unknown, zero and negative weights', () => {
  const rules = { 'Pass INT': -3.5, 'Reception (PPR)': 1, new: 0 };
  assert.equal(viewer.groups(rules, '被抄截').get('传球')[0].value, -3.5);
  assert.equal(viewer.groups(rules, 'ppr').get('接球')[0].value, 1);
  assert.equal(viewer.groups(rules).get('其他')[0].value, 0);
});
import '../../preview-fusion/scoring/archive.js';
test('each 2026 archive stays tied to its league and preserves scoring differences', () => {
  const archive = globalThis.JFFLRuleArchive;
  for (const [slug, leagueId, punt, def] of [
    ['elite', 1669256142, 0.05, -1],
    ['rookie', 474092901, 0.05, -2],
    ['salarycap', 1677762573, 0.02, -1],
  ]) {
    const entry = { slug, leagueId, season: 2026 };
    const result = store.resolve({ slug }, 2026, entry, null, archive[slug]);
    assert.equal(Object.keys(result.rules).length, 69);
    assert.equal(result.rules['Punt Return Yds'], punt);
    assert.equal(result.rules['D/ST 350-399 Yds Allowed'], def);
    assert.match(result.source, /归档/);
    assert.deepEqual(
      store.resolve({ slug }, 2026, { ...entry, leagueId: 0 }, null, archive[slug]).rules,
      {}
    );
    const live = { ...archive[slug], rules: { 'Pass TD': 7 } };
    assert.deepEqual(store.resolve({ slug }, 2026, entry, live, archive[slug]).rules, live.rules);
  }
});

test('2026 snapshots have independent rule maps and only the two expected overrides', () => {
  const { elite, rookie, salarycap } = globalThis.JFFLRuleArchive;
  assert.notStrictEqual(elite.rules, rookie.rules);
  assert.notStrictEqual(elite.rules, salarycap.rules);
  assert.notStrictEqual(rookie.rules, salarycap.rules);
  assert.deepEqual(rookie.rules, { ...elite.rules, 'D/ST 350-399 Yds Allowed': -2 });
  assert.deepEqual(salarycap.rules, { ...elite.rules, 'Punt Return Yds': 0.02 });
});
