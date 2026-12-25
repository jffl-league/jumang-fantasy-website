import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { execFileSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const seed = require('../../preview-fusion/scoring/seed.js');
const calibrate = await import('../../../output/seed_export/calibrate.mjs');
const read = (url) => JSON.parse(readFileSync(new URL(url, import.meta.url), 'utf8'));
const dictionary = read('../../preview-fusion/scoring/seed-dictionary.json');
const map = read('../../preview-fusion/scoring/seed-map.json');
const fixture = read('../fixtures/scoring_seed_elite.json');
const baseline = read('../fixtures/match-c1-elite-baseline.seed.json');
const report = read('../fixtures/match-c1-migration-check.json');
const mapping = {
  dictionaryVersion: map.dictionaryVersion,
  dictionary,
  candidateMap: map.candidateMap,
  statMapping: map.statMapping,
  optionsByKey: map.optionsByKey,
};
const context = {
  slug: fixture.slug,
  season: fixture.season,
  name: fixture.name,
  leagueId: fixture.leagueId,
};
const fmt = (row) => {
  let text =
    (row.enabled ? '启用' : '停用') +
    ' · ' +
    String(row.points) +
    ' 分 / ' +
    row.per +
    ' ' +
    row.unit;
  if (row.options.length) text += ' · 选项 ' + row.options.join(' ');
  const c = row.condition;
  if (c) {
    const lo = c.min === null ? '−∞' : String(c.min);
    const hi = c.max === null ? '∞' : String(c.max);
    text += ' · ' + c.metric + ' ' + lo + ' 至 ' + hi + ' · ' + c.period;
  }
  return text;
};
const rowId = (r) => [r.group, r.key, r.scope].join('|');
const validatePath = fileURLToPath(
  new URL('../../../output/seed_kit/validate.mjs', import.meta.url)
);
const calibratePath = fileURLToPath(
  new URL('../../../output/seed_export/calibrate.mjs', import.meta.url)
);

test('C.1 baseline reproduces 73 source rows = 26 same + 41 diff + 6 conflict-group rows', () => {
  assert.equal(report.sourceRows, 73);
  assert.equal(report.currentRows, 148);
  assert.equal(baseline.rules.length, 73);
  const reportRows = new Map(report.rows.map((r) => [rowId(r), r]));
  const conflictGroups = new Set(report.conflicts.map((c) => c.group));
  let diff = 0;
  let same = 0;
  let pos = 0;
  for (const row of baseline.rules) {
    if (conflictGroups.has(row.group)) {
      pos++;
      continue;
    }
    const hit = reportRows.get(rowId(row));
    if (hit) {
      assert.equal(fmt(row), hit.target, 'baseline row must match report target: ' + row.key);
      diff++;
    } else {
      same++;
    }
  }
  assert.equal(pos, 6);
  assert.equal(diff, 41);
  assert.equal(same, 26);
});

test('C.1 fixes 4 options and 4 zero-point rows, splits 5 D/ST TD rows, and fills 79 unread rows as disabled zero', () => {
  const out = seed.buildScoringSeed(context, fixture, mapping);
  assert.equal(out.seed.rules.length, 157);
  assert.equal(out.stats.zeroDisabled, 4);
  assert.equal(out.stats.unreadDisabled, 79);
  assert.equal(out.stats.enabledRows, 74);
  assert.equal(out.stats.confirmed, 78);
  assert.deepEqual(out.seed.modes, baseline.modes);
  const before = new Map(baseline.rules.map((r) => [rowId(r), r]));
  const after = new Map(out.seed.rules.map((r) => [rowId(r), r]));
  for (const id of before.keys()) assert.ok(after.has(id), 'baseline row missing: ' + id);
  const added = [...after.keys()].filter((id) => !before.has(id));
  assert.equal(added.length, 84);
  const dstTdIds = [
    'D/ST|dst.inttd|UNSPECIFIED',
    'D/ST|dst.frtd|UNSPECIFIED',
    'D/ST|dst.krtd|UNSPECIFIED',
    'D/ST|dst.prtd|UNSPECIFIED',
    'D/ST|dst.blkkrtd|UNSPECIFIED',
  ];
  for (const id of added) {
    if (dstTdIds.includes(id)) {
      assert.equal(after.get(id).enabled, true, id + ' must be enabled');
      assert.equal(after.get(id).points, 6, id + ' must be 6');
      continue;
    }
    assert.equal(after.get(id).enabled, false, id + ' must be disabled');
    assert.equal(after.get(id).points, 0, id + ' must be zero');
  }
  const changed = [...before.keys()].filter(
    (id) => JSON.stringify(before.get(id)) !== JSON.stringify(after.get(id))
  );
  assert.equal(changed.length, 7);
  assert.deepEqual(changed.map((id) => after.get(id).key).sort(), [
    'dst.pd',
    'dst.sk',
    'dst.tk',
    'idp.sk',
    'idp.tk',
    'misc.kr',
    'misc.pr',
  ]);
  for (const key of ['dst.sk', 'dst.tk', 'idp.sk', 'idp.tk'])
    assert.deepEqual(
      after.get('D/ST|' + key + '|UNSPECIFIED')?.options ??
        after.get('Defensive Players|' + key + '|UNSPECIFIED')?.options,
      ['1']
    );
  for (const id of [
    'D/ST|dst.tk|UNSPECIFIED',
    'D/ST|dst.pd|UNSPECIFIED',
    'Miscellaneous|misc.kr|UNSPECIFIED',
    'Miscellaneous|misc.pr|UNSPECIFIED',
  ]) {
    assert.equal(after.get(id).enabled, false);
    assert.equal(after.get(id).points, 0);
  }
  const cmp = calibrate.compareSeeds(baseline, out.seed);
  assert.equal(cmp.counts.相同, 66);
  assert.equal(cmp.counts.仅选项不同, 3);
  assert.equal(cmp.counts.明确差异, 4);
  assert.equal(cmp.counts.仅候选, 84);
});

test('C.1 convergence against target ESPN current values: 31 same, 36 diff, 6 conflict-group rows', () => {
  const out = seed.buildScoringSeed(context, fixture, mapping);
  const after = new Map(out.seed.rules.map((r) => [rowId(r), r]));
  const reportRows = new Map(report.rows.map((r) => [rowId(r), r]));
  const conflictGroups = new Set(report.conflicts.map((c) => c.group));
  let pos = 0;
  let aligned = 0;
  let diff = 0;
  for (const baseRow of baseline.rules) {
    const row = after.get(rowId(baseRow));
    if (conflictGroups.has(row.group)) {
      pos++;
      continue;
    }
    const hit = reportRows.get(rowId(row));
    if (hit && fmt(row) === hit.current) aligned++;
    else if (hit) diff++;
  }
  // 26 行本就不在差异表中（与目标一致），加上本次由差异转为一致的 5 行。
  const same = 26 + aligned;
  assert.equal(aligned, 5);
  assert.equal(same, 31);
  assert.equal(diff, 36);
  assert.equal(pos, 6);
  assert.equal(same + diff + pos, 73);
});

test('V0.6-C original validator accepts the regenerated C.1 seed', () => {
  const out = seed.buildScoringSeed(context, fixture, mapping);
  const dir = mkdtempSync(join(tmpdir(), 'jffl-seed-c1-'));
  try {
    const file = join(dir, 'candidate.seed.json');
    writeFileSync(file, JSON.stringify(out.seed, null, 2) + '\n', 'utf8');
    const stdout = execFileSync(process.execPath, [validatePath, file], { encoding: 'utf8' });
    assert.match(stdout, /^PASS .* 157 rows 74 enabled/m);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('calibration CLI refuses missing manual identity or forbidden fields', () => {
  const empty = join(tmpdir(), 'jffl-empty-seed.json');
  writeFileSync(empty, JSON.stringify({ ...baseline, rules: [] }), 'utf8');
  assert.throws(() => calibrate.loadSeed(empty, '源种子'), /缺少规则行/);
  const dir = mkdtempSync(join(tmpdir(), 'jffl-cal-'));
  try {
    const bad = join(dir, 'bad.seed.json');
    writeFileSync(
      bad,
      JSON.stringify({ ...baseline, meta: { name: 'SWID leak', description: '' } }),
      'utf8'
    );
    assert.throws(() => calibrate.loadSeed(bad, '源种子'), /疑似凭据/);
    assert.throws(
      () =>
        execFileSync(
          process.execPath,
          [
            calibratePath,
            '--source',
            bad,
            '--candidate',
            bad,
            '--league',
            'elite',
            '--season',
            '2026',
            '--confirm',
            'test',
          ],
          { encoding: 'utf8', stdio: 'pipe' }
        ),
      /疑似凭据/
    );
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
