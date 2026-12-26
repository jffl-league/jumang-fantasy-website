import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const seed = require('../../preview-fusion/scoring/seed.js');
const dictionary = JSON.parse(
  readFileSync(
    new URL('../../preview-fusion/scoring/seed-dictionary.json', import.meta.url),
    'utf8'
  )
);
const map = JSON.parse(
  readFileSync(new URL('../../preview-fusion/scoring/seed-map.json', import.meta.url), 'utf8')
);
const fixture = JSON.parse(
  readFileSync(new URL('../fixtures/scoring_seed_elite.json', import.meta.url), 'utf8')
);
const mapping = {
  dictionaryVersion: map.dictionaryVersion,
  dictionary,
  candidateMap: map.candidateMap,
  statMapping: map.statMapping,
};
const context = {
  slug: fixture.slug,
  season: fixture.season,
  name: fixture.name,
  leagueId: fixture.leagueId,
};

test('real verified source maps 69 flat rules and fills 79 unread dictionary rows as disabled zero', () => {
  const out = seed.buildScoringSeed(context, fixture, mapping);
  assert.equal(out.stats.sourceRules, fixture.expected.sourceRules);
  assert.equal(out.stats.outputRows, fixture.expected.rows);
  assert.equal(out.stats.unresolved, fixture.expected.issues);
  assert.equal(out.issues.length, fixture.expected.issues);
  assert.equal(out.filename, fixture.expected.filename);
  assert.equal(out.stats.confirmed, 78);
  assert.equal(out.stats.unreadDisabled, 79);
  assert.equal(out.stats.zeroDisabled, 4);
  assert.equal(out.stats.enabledRows, 74);
  assert.equal(out.seed.format, 'JFFL-Seed');
  assert.equal(out.seed.version, 1);
  assert.equal(out.seed.dictionaryVersion, '0.2.1');
  assert.equal(out.seed.source, 'ESPN');
  assert.equal(out.seed.sport, 'NFL');
  assert.equal(out.seed.coverage, 'partial');
  assert.equal(out.seed.hidden, 0);
  assert.equal(out.seed.folds, 0);
  assert.ok(out.seed.meta.name.length <= 60);
  assert.ok(out.seed.meta.description.length <= 180);
  assert.match(out.seed.meta.description, /待核对 0 项/);
  assert.match(out.seed.meta.description, /未读取补 0 79 行/);
  assert.deepEqual(out.issues, []);
  const byId = new Map(out.seed.rules.map((r) => [r.key + '@' + r.scope, r]));
  assert.equal(byId.size, out.seed.rules.length);
  assert.deepEqual(byId.get('pass.py@ALL'), {
    key: 'pass.py',
    group: 'Passing',
    code: 'PY',
    subject: 'pass',
    scope: 'ALL',
    unit: 'yard',
    per: 1,
    condition: null,
    options: ['1'],
    points: 0.08,
    enabled: true,
  });
  assert.equal(byId.get('pass.ptd@ALL').points, 6);
  assert.equal(byId.get('pass.p400@ALL').points, 5);
  assert.deepEqual(byId.get('pass.p400@ALL').condition, {
    metric: 'pass_yards',
    period: 'game',
    min: 400,
    max: null,
  });
  assert.equal(byId.get('pass.2pc@ALL').points, 4);
  assert.equal(byId.get('pass.int@ALL').points, -3.5);
  assert.equal(byId.get('pass.sk@ALL').points, -0.75);
  assert.equal(byId.get('rush.ry@RB').points, 0.2);
  assert.equal(byId.get('rush.ry@OTHER').points, 0.16);
  assert.equal(byId.get('rush.rtd@RB').points, 4);
  assert.equal(byId.get('rush.rtd@OTHER').points, 4);
  assert.equal(byId.get('idp.sk@UNSPECIFIED').points, 5);
  assert.equal(byId.get('dst.sk@UNSPECIFIED').points, 1);
  assert.equal(byId.get('misc.pr@UNSPECIFIED').points, 0);
  assert.equal(byId.get('dst.pr@UNSPECIFIED').points, 0.05);
  for (const id of [
    'dst.pa18@UNSPECIFIED',
    'dst.pa22@UNSPECIFIED',
    'dst.ya349@UNSPECIFIED',
    'dst.pa@UNSPECIFIED',
    'dst.ya@UNSPECIFIED',
    'pass.pc@ALL',
    'pass.inc@ALL',
    'rush.ra@RB',
    'rush.ra@OTHER',
    'team.tw@UNSPECIFIED',
    'punt.pt@UNSPECIFIED',
  ]) {
    assert.equal(byId.get(id)?.enabled, false, id + ' must be disabled');
    assert.equal(byId.get(id)?.points, 0, id + ' must be zero');
  }
  // 5 项达阵规则按 statId=93/101/102/103/104 的 D/ST 位置覆写（6 分）输出，不得落入未读取补 0。
  for (const key of ['dst.inttd', 'dst.frtd', 'dst.krtd', 'dst.prtd', 'dst.blkkrtd']) {
    assert.equal(byId.get(key + '@UNSPECIFIED')?.enabled, true, key + ' must be enabled');
    assert.equal(byId.get(key + '@UNSPECIFIED')?.points, 6, key + ' must be 6');
    assert.equal(byId.get('misc.' + key.slice(4) + '@UNSPECIFIED')?.enabled, true);
    assert.equal(byId.get('misc.' + key.slice(4) + '@UNSPECIFIED')?.points, 6);
  }
  assert.equal(byId.get('dst.pa18@UNSPECIFIED').condition.min, 18);
  assert.equal(byId.get('dst.pa18@UNSPECIFIED').condition.max, 21);
  assert.equal(byId.get('dst.pa22@UNSPECIFIED').condition.min, 22);
  assert.equal(byId.get('dst.pa22@UNSPECIFIED').condition.max, 27);
  assert.equal(byId.get('dst.ya349@UNSPECIFIED').condition.min, 300);
  assert.equal(byId.get('dst.ya349@UNSPECIFIED').condition.max, 349);
  assert.deepEqual(out.seed.modes, [
    { group: 'Passing', value: 'Same for All Positions' },
    { group: 'Rushing', value: 'By Position' },
    { group: 'Receiving', value: 'Same for All Positions' },
  ]);
  assert.equal(Object.keys(out.seed).length, 11);
  assert.equal(out.audit.length, out.seed.rules.length);
  assert.equal(out.audit.filter((a) => a.basis === 'unread→disabled 0').length, 79);
  for (const key of ['dst.inttd', 'dst.frtd', 'dst.krtd', 'dst.prtd', 'dst.blkkrtd']) {
    const entry = out.audit.find((a) => a.key === key);
    assert.equal(entry.enabled, true);
    assert.equal(entry.points, 6);
    assert.match(entry.basis, /pointsOverrides\[16\]/);
  }
});

test('source verification blocks unverified, cross-league, cross-season and missing structured source', () => {
  assert.equal(seed.sourceProblem(fixture, context), null);
  assert.match(
    seed.sourceProblem({ ...fixture, sourceStats: undefined }, context),
    /结构化计分来源/
  );
  assert.match(
    seed.sourceProblem({ ...fixture, source: '图鉴默认规则，未核实为联盟完整配置' }, context),
    /未核验/
  );
  assert.match(seed.sourceProblem(fixture, { ...context, slug: 'rookie' }), /联盟或赛季上下文/);
  assert.match(seed.sourceProblem(fixture, { ...context, season: 2025 }), /联盟或赛季上下文/);
  assert.match(seed.sourceProblem(fixture, { ...context, leagueId: 999 }), /联盟身份冲突/);
  assert.throws(
    () => seed.buildScoringSeed(context, { ...fixture, sourceStats: [] }, mapping),
    /结构化计分来源/
  );
});

test('protocol and importer guards reject bad dictionary, duplicate key/scope, illegal points and mode conflict', () => {
  assert.throws(
    () => seed.buildScoringSeed(context, fixture, { ...mapping, dictionaryVersion: '0.1.0' }),
    /字典版本不支持/
  );
  assert.throws(
    () => seed.buildScoringSeed(context, { ...fixture, rules: {} }, mapping),
    /缺少本盟规则/
  );
  const dup = { ...fixture, sourceStats: [...fixture.sourceStats, { ...fixture.sourceStats[0] }] };
  assert.throws(() => seed.buildScoringSeed(context, dup, mapping), /重复 statId/);
  const badPoints = {
    ...fixture,
    sourceStats: fixture.sourceStats.map((x) => (x.statId === '3' ? { ...x, points: '0.08' } : x)),
  };
  assert.throws(() => seed.buildScoringSeed(context, badPoints, mapping), /结构化计分来源分值异常/);
  const conflictMap = {
    ...mapping,
    candidateMap: {
      ...mapping.candidateMap,
      'Pass Yds': [{ key: 'pass.py' }, { key: 'dst.sk' }],
    },
  };
  assert.throws(
    () => seed.buildScoringSeed(context, fixture, conflictMap),
    /位置与分组模式冲突|字典字段不一致/
  );
});

test('downloadSeed writes UTF-8 JSON blob, triggers anchor and revokes URL', async () => {
  const out = seed.buildScoringSeed(context, fixture, mapping);
  let clicked = 0;
  let revoked = '';
  const anchors = [];
  const fakeDoc = {
    body: { appendChild: (a) => anchors.push(a) },
    createElement: (tag) => ({
      tag,
      click: () => clicked++,
      remove: () => {},
    }),
  };
  const result = seed.downloadSeed(out.seed, out.filename, {
    document: fakeDoc,
    createObjectURL: () => 'blob:fake',
    revokeObjectURL: (url) => {
      revoked = url;
    },
    delayMs: 1,
  });
  assert.equal(clicked, 1);
  assert.equal(anchors[0].download, out.filename);
  assert.equal(result.filename, out.filename);
  assert.ok(result.bytes > 0 && result.bytes < 1500000);
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(revoked, 'blob:fake');
});

test('status message reports dynamic counts and distinguishes download from ESPN save', () => {
  const out = seed.buildScoringSeed(context, fixture, mapping);
  assert.equal(
    seed.seedStatusMessage('精英盟', 2026, out.stats),
    '已请求下载 · 精英盟 2026 · 网站 69 项 → 种子 157 行 · 待核对 0 项'
  );
});
