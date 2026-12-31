import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '../..');
const Identity = require('../../preview-fusion/atlas/center-identity.js');
const Center = require('../../preview-fusion/atlas/center-list.js');

const actualIndex = JSON.parse(
  fs.readFileSync(
    path.join(REPO_ROOT, 'preview-fusion', 'atlas', 'data', 'atlas-index.json'),
    'utf8'
  )
);
const actualIdentity = Identity.getIdentityIndex(actualIndex.roster);

function sampleRoster() {
  return [
    {
      id: '00-0000001',
      name: 'Joe Burrow',
      pos: 'QB',
      rawPos: 'QB',
      team: 'CIN',
      espnId: '1001',
    },
    {
      id: '00-0000002',
      name: 'Byron Young',
      pos: 'DL',
      rawPos: 'DL',
      team: 'LA',
      espnId: 1002,
    },
    {
      id: '00-0000003',
      name: 'Byron Young',
      pos: 'DL',
      rawPos: 'DL',
      team: 'PHI',
      espnId: '1003',
    },
    { id: '00-0000004', name: 'No External', pos: 'TE', rawPos: 'TE', team: 'KC' },
    { id: '00-0000005', name: 'Bad External', pos: 'WR', rawPos: 'WR', team: 'DET', espnId: 1.5 },
  ];
}

test('atlas id normalization trims strings and preserves hyphens and leading zeros', () => {
  assert.equal(Identity.normalizeAtlasId(' 00-0036442 '), '00-0036442');
  assert.equal(Identity.normalizeAtlasId('\t00-0000123\n'), '00-0000123');
  assert.equal(Identity.normalizeAtlasId(''), '');
  assert.equal(Identity.normalizeAtlasId('   '), '');
  assert.equal(Identity.normalizeAtlasId(123), '');
  assert.equal(Identity.normalizeAtlasId(null), '');
  assert.equal(Identity.normalizeAtlasId(undefined), '');
});

test('ESPN id accepts safe positive integers and canonical decimal strings only', () => {
  for (const [input, expected] of [
    [3915511, '3915511'],
    ['3915511', '3915511'],
    ['0003915511', '3915511'],
    [1, '1'],
  ]) {
    const result = Identity.classifyEspnId(input);
    assert.equal(result.status, 'ok');
    assert.equal(result.espnId, expected);
  }
  const rejected = [
    null,
    undefined,
    '',
    '   ',
    true,
    false,
    0,
    '0',
    '-1',
    -1,
    1.5,
    '1.5',
    '1.0',
    '1e3',
    '1E3',
    '123abc',
    ' 123',
    '123 ',
    '+123',
    Number.MAX_SAFE_INTEGER + 1,
    '9007199254740992',
    {},
    [],
  ];
  for (const input of rejected) {
    const result = Identity.classifyEspnId(input);
    assert.notEqual(result.status, 'ok', `should reject ${String(input)}`);
    assert.equal(result.espnId, '');
  }
});

test('team entity recognition happens before negative ids and negative values are never absolute', () => {
  assert.equal(Identity.isTeamEntityRecord({ position: 'D/ST', name: 'Bengals D/ST' }), true);
  assert.equal(Identity.isTeamEntityRecord({ name: 'Browns D/ST' }), true);
  assert.equal(Identity.isTeamEntityRecord({ entityType: 'team' }), true);
  assert.equal(Identity.isTeamEntityRecord({ position: 'RB', name: 'Player' }), false);
  assert.equal(
    Identity.classifySourceId(-16004, { position: 'D/ST', name: 'Bengals D/ST' }).status,
    'team_entity'
  );
  const plainNegative = Identity.classifySourceId(-16004, { position: 'RB', name: 'Not A Team' });
  assert.equal(plainNegative.status, 'invalid');
  assert.equal(plainNegative.reason, 'negative');
  const index = Identity.buildIdentityIndex([
    { id: '00-0000009', name: 'Positive', pos: 'QB', team: 'BUF', espnId: '16004' },
  ]);
  assert.equal(index.resolveEspnId(-16004).status, 'invalid');
  assert.equal(index.resolveEspnId('16004').atlasId, '00-0000009');
});

test('buildIdentityIndex builds linear maps, keeps players with missing or invalid ESPN ids viewable by atlas id', () => {
  const index = Identity.buildIdentityIndex(sampleRoster());
  assert.equal(index.totalRows, 5);
  assert.equal(index.byAtlasId.size, 5);
  assert.equal(index.byEspnId.size, 3);
  assert.equal(index.diagnostics.uniqueAtlasIdCount, 5);
  assert.equal(index.diagnostics.uniqueEspnIdCount, 3);
  assert.equal(index.diagnostics.missingEspnIdCount, 1);
  assert.equal(index.diagnostics.invalidEspnIdCount, 1);
  assert.equal(index.diagnostics.conflictCount, 0);
  assert.equal(index.resolveAtlasId('00-0000004').status, 'resolved');
  assert.equal(index.resolveAtlasId('00-0000004').espnStatus, 'missing');
  assert.equal(index.resolveEspnId('').status, 'missing');
  assert.equal(index.resolveEspnId(1.5).status, 'invalid');
  assert.equal(index.resolveAtlasId('00-0000005').identity.espnStatus, 'invalid');
});

test('getIdentityIndex caches by roster reference and rebuilds for a new index object', () => {
  const roster = sampleRoster();
  const first = Identity.getIdentityIndex(roster);
  assert.equal(Identity.getIdentityIndex(roster), first);
  const replacement = sampleRoster();
  const second = Identity.getIdentityIndex(replacement);
  assert.notEqual(second, first);
  assert.deepEqual(second.diagnostics.uniqueEspnIdCount, first.diagnostics.uniqueEspnIdCount);
});

test('WB-02 02-01 fixed main snapshot round-trips all 890 official and ESPN ids', () => {
  assert.equal(actualIndex.season, 2026);
  assert.equal(actualIndex.weeksReg.length, 15);
  assert.equal(actualIndex.roster.length, 890);
  assert.equal(actualIdentity.byAtlasId.size, 890);
  assert.equal(actualIdentity.byEspnId.size, 890);
  assert.equal(actualIdentity.diagnostics.missingEspnIdCount, 0);
  assert.equal(actualIdentity.diagnostics.invalidEspnIdCount, 0);
  assert.equal(actualIdentity.diagnostics.conflictCount, 0);
  assert.equal(actualIdentity.diagnostics.teamEntityCount, 0);
  assert.equal(actualIdentity.diagnostics.duplicateAtlasGroupCount, 0);
  let passed = 0;
  let conflicts = 0;
  let missing = 0;
  for (const row of actualIndex.roster) {
    const forward = actualIdentity.resolveAtlasId(row.id);
    if (forward.status === 'conflict') conflicts += 1;
    else if (forward.status !== 'resolved' || forward.espnId !== String(row.espnId)) {
      missing += 1;
      continue;
    }
    const backward = actualIdentity.resolveEspnId(row.espnId);
    if (backward.status === 'conflict') conflicts += 1;
    else if (backward.status !== 'resolved' || backward.atlasId !== row.id) missing += 1;
    else passed += 1;
  }
  assert.equal(passed, 890);
  assert.equal(conflicts, 0);
  assert.equal(missing, 0);
  assert.equal(Identity.getIdentityIndex(actualIndex.roster), actualIdentity);
});

test('WB-02 02-02 Joe Burrow resolves both ways with numeric or string ESPN id and three-league occurrences do not add rows', () => {
  const byAtlas = actualIdentity.resolveAtlasId(' 00-0036442 ');
  assert.equal(byAtlas.status, 'resolved');
  assert.equal(byAtlas.atlasId, '00-0036442');
  assert.equal(byAtlas.espnId, '3915511');
  assert.equal(byAtlas.identity.name, 'Joe Burrow');
  assert.equal(byAtlas.identity.pos, 'QB');
  assert.equal(byAtlas.identity.team, 'CIN');
  const byNumber = actualIdentity.resolveEspnId(3915511);
  const byString = actualIdentity.resolveEspnId('3915511');
  assert.equal(byNumber.status, 'resolved');
  assert.equal(byNumber.atlasId, '00-0036442');
  assert.deepEqual(byNumber, byString);
  assert.equal(actualIndex.roster.filter((row) => row.id === '00-0036442').length, 1);
  assert.equal(actualIdentity.byAtlasId.size, 890);
});

test('WB-02 02-03 Byron Young name search returns both people and each id opens its own identity', () => {
  const candidates = actualIdentity.findNameCandidates('Byron Young');
  assert.equal(candidates.length, 2);
  assert.deepEqual(
    candidates.map((item) => [item.atlasId, item.espnId, item.team, item.pos]),
    [
      ['00-0038978', '4567123', 'PHI', 'DL'],
      ['00-0039137', '4875196', 'LA', 'DL'],
    ]
  );
  const la = actualIdentity.resolveEspnId('4875196');
  assert.equal(la.atlasId, '00-0039137');
  assert.equal(la.identity.team, 'LA');
  assert.equal(actualIdentity.resolveAtlasId('00-0039137').identity.team, 'LA');
  const phi = actualIdentity.resolveEspnId('4567123');
  assert.equal(phi.atlasId, '00-0038978');
  assert.equal(phi.identity.team, 'PHI');
  assert.equal(actualIdentity.resolveAtlasId('00-0038978').identity.team, 'PHI');
  assert.equal(actualIdentity.findNameCandidates('').length, 0);
});

test('WB-02 02-06 shared ESPN id, shared atlas id and exact duplicates report deterministic conflicts', () => {
  const sharedEspn = [
    { id: 'x1', name: 'Alpha', pos: 'RB', team: 'DET', espnId: '9001' },
    { id: 'x2', name: 'Beta', pos: 'WR', team: 'DET', espnId: 9001 },
  ];
  const forward = Identity.buildIdentityIndex(sharedEspn);
  const reversed = Identity.buildIdentityIndex(sharedEspn.slice().reverse());
  for (const index of [forward, reversed]) {
    const result = index.resolveEspnId(9001);
    assert.equal(result.status, 'conflict');
    assert.equal(result.atlasId, null);
    assert.deepEqual(
      result.candidates.map((item) => item.atlasId),
      ['x1', 'x2']
    );
    assert.equal(index.resolveAtlasId('x1').status, 'conflict');
    assert.equal(index.resolveAtlasId('x2').status, 'conflict');
    assert.equal(index.resolveAtlasId('x1').identity.conflict, true);
    assert.ok(index.resolveAtlasId('x1').conflictReasons.includes('espn_id_multiple_atlas_ids'));
    assert.equal(index.byAtlasId.size, 2);
  }
  assert.deepEqual(forward.resolveEspnId(9001), reversed.resolveEspnId(9001));
  assert.equal(forward.diagnostics.conflictCount, 2);

  const sharedAtlas = [
    { id: 'dup', name: 'Same Person', pos: 'QB', team: 'BUF', espnId: '2001' },
    { id: 'dup', name: 'Same Person', pos: 'QB', team: 'BUF', espnId: '2002' },
  ];
  const a = Identity.buildIdentityIndex(sharedAtlas);
  const b = Identity.buildIdentityIndex(sharedAtlas.slice().reverse());
  for (const index of [a, b]) {
    assert.equal(index.byAtlasId.size, 1);
    const identity = index.byAtlasId.get('dup');
    assert.equal(identity.conflict, true);
    assert.deepEqual(identity.espnIds, ['2001', '2002']);
    assert.equal(index.resolveAtlasId('dup').status, 'conflict');
    assert.equal(index.resolveEspnId('2001').status, 'conflict');
    assert.equal(index.resolveEspnId('2002').status, 'conflict');
  }
  assert.deepEqual(a.resolveAtlasId('dup'), b.resolveAtlasId('dup'));
  assert.deepEqual(a.resolveEspnId(2001).candidates, b.resolveEspnId(2001).candidates);

  const exactDuplicates = [
    { id: 'p1', name: 'Exact Person', pos: 'WR', team: 'SF', espnId: '3001' },
    { id: 'p1', name: 'Exact Person', pos: 'WR', team: 'SF', espnId: 3001 },
    { id: 'p1', name: 'Exact Person', pos: 'WR', team: 'SF', espnId: '003001' },
  ];
  const dup = Identity.buildIdentityIndex(exactDuplicates.slice().reverse());
  assert.equal(dup.byAtlasId.size, 1);
  assert.equal(dup.byEspnId.size, 1);
  assert.equal(dup.diagnostics.conflictCount, 0);
  assert.equal(dup.diagnostics.duplicateAtlasGroupCount, 1);
  assert.equal(dup.diagnostics.duplicateAtlasExtraRowCount, 2);
  assert.equal(dup.resolveAtlasId('p1').status, 'resolved');
  assert.equal(dup.resolveAtlasId('p1').identity.duplicateRowCount, 3);
  assert.equal(dup.resolveEspnId('3001').atlasId, 'p1');
});

test('WB-02 02-07 apostrophe and spacing variants match the same name set without writing mappings', () => {
  const queries = ['Ja’Marr', "Ja'Marr", 'Jamarr', 'JAMARR chase'];
  const sets = queries.map((query) =>
    actualIdentity.findNameCandidates(query).map((candidate) => candidate.atlasId)
  );
  for (const ids of sets) {
    assert.deepEqual(ids, ['00-0036900']);
  }
  assert.deepEqual(
    actualIdentity.findNameCandidates('  byron   young ').map((item) => item.atlasId),
    ['00-0038978', '00-0039137']
  );
  assert.equal(actualIdentity.byAtlasId.size, 890);
  assert.equal(actualIdentity.byEspnId.size, 890);
});

test('WB-02 02-07 simulated transfer keeps main team and flags review; explicit team aliases do not rewrite team', () => {
  const transfer = actualIdentity.resolveEspnId('4426515', {
    team: 'NYG',
    name: 'Puka Nacua',
  });
  assert.equal(transfer.status, 'resolved');
  assert.equal(transfer.atlasId, '00-0039075');
  assert.equal(transfer.identity.team, 'LA');
  assert.equal(transfer.sourceTeam, 'NYG');
  assert.equal(transfer.teamCompare, 'changed');
  assert.deepEqual(transfer.flags, ['teamChanged']);
  assert.equal(transfer.needsReview, true);
  assert.equal(actualIdentity.resolveAtlasId('00-0039075').identity.team, 'LA');

  const alias = actualIdentity.resolveEspnId('4875196', {
    team: 'LAR',
    name: 'Byron Young',
  });
  assert.equal(alias.identity.team, 'LA');
  assert.equal(alias.sourceTeam, 'LAR');
  assert.equal(alias.teamCompare, 'alias');
  assert.deepEqual(alias.flags, ['teamCodeAlias']);
  assert.equal(alias.needsReview, false);
  assert.equal(Identity.teamCompareKind('LAR', 'LA'), 'alias');
  assert.equal(Identity.teamCompareKind('LA', 'NYG'), 'changed');
  assert.equal(Identity.normalizeTeam('LA'), 'LA', 'alias comparison must not rewrite LA');
  assert.equal(Identity.normalizeTeam('LAR'), 'LAR', 'alias comparison must not rewrite LAR');
});

test('name comparison keeps suffixes and distinguishes variants from obvious mismatches', () => {
  assert.equal(Identity.normalizeName('Ja’Marr Chase'), 'jamarr chase');
  assert.equal(Identity.normalizeName("Ja'Marr Chase"), 'jamarr chase');
  assert.equal(Identity.normalizeName('A.J. Brown'), 'aj brown');
  assert.equal(Identity.nameCompareKind('James Cook III', 'James Cook'), 'variant');
  assert.equal(Identity.nameCompareKind('Joshua Metellus', 'Josh Metellus'), 'variant');
  assert.equal(Identity.nameCompareKind('Joe Burrow', 'Joe Burrow'), 'same');
  assert.equal(Identity.nameCompareKind('Joe Burrow', 'Someone Else'), 'mismatch');
  const suffix = actualIdentity.resolveEspnId('4379399', {
    team: 'BUF',
    name: 'James Cook III',
  });
  assert.equal(suffix.status, 'resolved');
  assert.equal(suffix.nameCompare, 'variant');
  assert.equal(suffix.flags.includes('nameMismatch'), false);
  const mismatch = actualIdentity.resolveEspnId('3915511', {
    team: 'CIN',
    name: 'Not Joe Burrow',
  });
  assert.deepEqual(mismatch.flags, ['nameMismatch']);
  assert.equal(mismatch.needsReview, true);
  assert.equal(mismatch.identity.name, 'Joe Burrow');
});

test('center list links pass canonical official atlas id and never replace it with ESPN id', () => {
  const row = {
    id: '00-0000001',
    name: 'Joe Burrow',
    pos: 'QB',
    rawPos: 'QB',
    team: 'CIN',
    espnId: '1001',
    valid: true,
    rank: 1,
    posRank: 1,
    total: 10,
    ppg: 10,
    bye: null,
  };
  const index = Identity.buildIdentityIndex([
    { id: '00-0000001', name: 'Joe Burrow', pos: 'QB', team: 'CIN', espnId: '1001' },
  ]);
  const html = Center.renderRowMarkup(row, { league: 'elite', identityIndex: index });
  assert.match(html, /href="\.\/\?league=elite&amp;player=00-0000001"/);
  assert.doesNotMatch(html, /player=1001/);
  assert.match(html, /data-center-player-id="00-0000001"/);
  const calls = [];
  globalThis.fetch = async (...args) => {
    calls.push(args);
    throw new Error('render must not fetch');
  };
  const again = Center.renderRowMarkup(row, { league: 'elite', identityIndex: index });
  assert.equal(again, html);
  assert.equal(calls.length, 0);
});
