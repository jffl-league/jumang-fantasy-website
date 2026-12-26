import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';

import {
  auditSnapshotDocument,
  auditSnapshots,
  decodeSnapshotText,
  formatDifferenceCsv,
  isIssueRecord,
  validateSnapshotDocument,
} from '../tools/wb02-center-espn.mjs';
import { runAudit } from '../tools/wb02-center-audit.mjs';

const require = createRequire(import.meta.url);
const Identity = require('../../preview-fusion/atlas/center-identity.js');

function p(id, name, pos, team, espnId) {
  return { id, name, pos, rawPos: pos, team, espnId };
}

const ROSTER = [
  p('00-0000001', 'Joe Burrow', 'QB', 'CIN', '1001'),
  p('00-0000002', 'Byron Young', 'DL', 'LA', '1002'),
  p('00-0000003', 'Byron Young', 'DL', 'PHI', '1003'),
  p('00-0000004', 'Drew Stevens', 'K', 'WAS', '1004'),
  p('00-0000005', 'Puka Nacua', 'WR', 'LA', '1005'),
  p('00-0000006', 'Conflict A', 'RB', 'DET', '9001'),
  p('00-0000007', 'Conflict B', 'WR', 'DET', '9001'),
  p('00-0000009', 'Positive 16004', 'QB', 'BUF', '16004'),
];
const identityIndex = Identity.buildIdentityIndex(ROSTER);

function row(id, name, position, nflTeam, extra = {}) {
  return {
    id,
    name,
    position,
    nflTeam,
    slot: 'BE',
    group: 'bench',
    injuryStatus: 'ACTIVE',
    points: null,
    projected: 0,
    scoringContributions: {},
    photo: '',
    ...extra,
  };
}

function snapshotDoc(teams, overrides = {}) {
  return {
    schemaVersion: 1,
    leagueId: 1669256142,
    leagueName: '测试盟',
    season: 2026,
    week: 15,
    syncedAt: '2026-12-16T00:00:00+00:00',
    teams,
    ...overrides,
  };
}

function syntheticEliteDoc() {
  return snapshotDoc([
    {
      id: 1,
      abbrev: 'SECRET_TEAM_A',
      name: 'Secret Team Name',
      managers: ['Secret Manager'],
      owner: 'Secret Owner',
      roster: [
        row(1001, 'Joe Burrow', 'QB', 'CIN', { slot: 'QB', group: 'starter' }),
        row(1002, 'Byron Young', 'DL', 'LAR', { slot: 'DL' }),
        row(1004, 'Drew Stevens', 'K', 'WSH', { slot: 'K' }),
        row(-16004, 'Bengals D/ST', 'D/ST', 'CIN', { slot: 'D/ST' }),
        row(-9999, 'Ghost Rusher', 'RB', 'CIN'),
        row('', 'Blank Id', 'RB', 'CIN'),
        row(9001, 'Conflict Player', 'RB', 'DET'),
      ],
    },
    {
      id: 2,
      abbrev: 'SECRET_TEAM_B',
      name: 'Another Secret Team',
      managers: ['Another Secret Manager'],
      owner: 'Another Secret Owner',
      roster: [
        row(1004, 'Drew Stevens', 'K', 'WSH'),
        row(1003, 'Byron Young', null, ''),
        row(1005, 'Puka Nacua', 'WR', 'NYG'),
        row(16004, 'Wrong Name', null, null),
        row(7777, 'Byron Young', 'DL', 'PHI'),
        row(-16005, 'Browns D/ST', null, 'CLE', { slot: 'D/ST' }),
      ],
    },
  ]);
}

test('WB-02 02-05 team entities are recognized first; invalid ids never merge or abs negative values', () => {
  const doc = snapshotDoc([
    {
      id: 1,
      abbrev: 'SECRET',
      managers: ['SECRET'],
      roster: [
        row(-16004, 'Bengals D/ST', 'D/ST', 'CIN'),
        row(-16004, 'Plain Negative', 'RB', 'CIN'),
        row(null, 'Null Id', 'RB', 'CIN'),
        row('', 'Empty Id', 'WR', 'CIN'),
        row('   ', 'Whitespace Id', 'WR', 'CIN'),
        row(0, 'Zero Id', 'RB', 'CIN'),
        row(true, 'Boolean Id', 'RB', 'CIN'),
        row(1.5, 'Decimal Number', 'RB', 'CIN'),
        row('1.5', 'Decimal String', 'RB', 'CIN'),
        row('1e3', 'Scientific String', 'RB', 'CIN'),
        row('123abc', 'Prefix String', 'RB', 'CIN'),
        row(Number.MAX_SAFE_INTEGER + 1, 'Unsafe Integer', 'RB', 'CIN'),
      ],
    },
  ]);
  const result = auditSnapshotDocument(
    { slug: 'elite', sourcePath: 'synthetic.json', doc },
    identityIndex,
    { expectedSeason: 2026, expectedLeagueId: 1669256142 }
  );
  assert.equal(result.status, 'read');
  assert.equal(result.rowCount, 12);
  assert.equal(result.statusCounts.team_entity, 1);
  assert.equal(result.statusCounts.invalid_id, 11);
  assert.equal(result.statusCounts.linked, 0);
  assert.equal(result.statusCounts.conflict, 0);
  assert.equal(result.statusCounts.unmatched, 0);
  assert.equal(
    Object.values(result.statusCounts).reduce((sum, value) => sum + value, 0),
    result.rowCount
  );

  const team = result.records[0];
  assert.equal(team.category, 'team_entity');
  assert.equal(team.sourceEspnId, -16004);
  assert.equal(team.sourceEspnIdCanonical, '');
  const plainNegative = result.records[1];
  assert.equal(plainNegative.category, 'invalid_id');
  assert.ok(plainNegative.flags.includes('abnormalNegativeId'));
  assert.equal(plainNegative.sourceEspnId, -16004);
  assert.equal(plainNegative.resolvedEspnId, '');
  for (const invalid of result.records.slice(1)) {
    assert.equal(invalid.category, 'invalid_id');
    assert.equal(invalid.atlasId, '');
  }
  const blankRows = result.records.filter((record) =>
    ['Null Id', 'Empty Id', 'Whitespace Id'].includes(record.sourceName)
  );
  assert.equal(blankRows.length, 3);
  for (const blank of blankRows) {
    assert.equal(blank.category, 'invalid_id');
    assert.equal(blank.flags.includes('duplicate'), false, 'blank ids are never merged');
    assert.equal(blank.flags.includes('missingId'), true);
  }
  assert.equal(identityIndex.resolveEspnId(-16004).status, 'invalid');
  assert.equal(identityIndex.resolveEspnId(null).status, 'missing');
  assert.equal(identityIndex.resolveEspnId(true).status, 'invalid');
  assert.equal(identityIndex.resolveEspnId('1e3').status, 'invalid');
  assert.equal(identityIndex.resolveEspnId(9007199254740992).status, 'invalid');
  assert.equal(identityIndex.resolveEspnId('16004').atlasId, '00-0000009');
  assert.equal(identityIndex.resolveAtlasId('00-0000009').identity.team, 'BUF');
});

test('WB-02 02-04 and primary status order: duplicate Drew Stevens rows stay two source rows with one identity', () => {
  const doc = syntheticEliteDoc();
  const result = auditSnapshotDocument(
    { slug: 'elite', sourcePath: 'synthetic.json', doc },
    identityIndex,
    { expectedSeason: 2026 }
  );
  assert.equal(result.status, 'read');
  assert.equal(result.rowCount, 13);
  assert.deepEqual(result.statusCounts, {
    team_entity: 2,
    invalid_id: 2,
    conflict: 1,
    unmatched: 1,
    linked: 7,
  });
  assert.equal(
    Object.values(result.statusCounts).reduce((sum, value) => sum + value, 0),
    result.rowCount
  );
  assert.equal(result.uniqueValidEspnIdCount, 8);
  assert.equal(result.uniqueRawSourceIdCount, 11);
  assert.equal(result.duplicateGroupCount, 1);
  assert.equal(result.duplicateRowCount, 2);
  assert.equal(result.duplicateExtraRowCount, 1);
  assert.equal(result.missingPositionCount, 3);
  assert.equal(result.missingTeamCount, 2);
  assert.equal(result.teamChangedCount, 1);
  assert.equal(result.teamCodeAliasCount, 3);
  assert.equal(result.nameMismatchCount, 1);
  assert.equal(result.nameVariantCount, 0);
  assert.equal(result.linkedAtlasIdCount, 6);
  assert.equal(result.unmatchedNameCandidateRowCount, 1);

  const drew = result.records.filter((record) => record.sourceEspnId === 1004);
  assert.equal(drew.length, 2);
  assert.deepEqual(
    drew.map((record) => [record.category, record.atlasId, record.flags]),
    [
      ['linked', '00-0000004', ['duplicate', 'teamCodeAlias']],
      ['linked', '00-0000004', ['duplicate', 'teamCodeAlias']],
    ]
  );
  assert.deepEqual(drew[0].duplicateRosterPaths, ['teams[0].roster[2]', 'teams[1].roster[0]']);
  assert.equal(drew[0].duplicateGroupSize, 2);
  assert.equal(result.duplicateGroups.length, 1);
  assert.equal(result.duplicateGroups[0].sourceEspnId, 1004);
  assert.equal(result.duplicateGroups[0].atlasId, '00-0000004');
  assert.equal(result.duplicateGroups[0].rowCount, 2);
  assert.equal(identityIndex.byAtlasId.size, 8);
  assert.equal(identityIndex.resolveEspnId(1004).atlasId, '00-0000004');
  assert.equal(identityIndex.resolveAtlasId('00-0000004').identity.team, 'WAS');
  assert.equal(Object.hasOwn(drew[0], 'sourceFantasyTeam'), false);
  assert.equal(Object.hasOwn(drew[0], 'id'), false);
  assert.equal(Object.hasOwn(drew[0], 'espnId'), false);
});

test('WB-02 02-05 and 02-07 linked flags keep main team, explicit alias and review details', () => {
  const doc = syntheticEliteDoc();
  const result = auditSnapshotDocument(
    { slug: 'elite', sourcePath: 'synthetic.json', doc },
    identityIndex,
    { expectedSeason: 2026 }
  );
  const joe = result.records.find((record) => record.sourceEspnId === 1001);
  assert.equal(joe.category, 'linked');
  assert.equal(joe.atlasId, '00-0000001');
  assert.deepEqual(joe.flags, []);
  const byronAlias = result.records.find((record) => record.sourceEspnId === 1002);
  assert.equal(byronAlias.category, 'linked');
  assert.deepEqual(byronAlias.flags, ['teamCodeAlias']);
  assert.equal(byronAlias.atlasTeam, 'LA');
  assert.equal(byronAlias.sourceNflTeam, 'LAR');

  const missingByron = result.records.find((record) => record.sourceEspnId === 1003);
  assert.deepEqual(missingByron.flags, ['missingPosition', 'missingTeam']);
  assert.equal(missingByron.atlasId, '00-0000003');
  assert.equal(missingByron.atlasPosition, 'DL');

  const puka = result.records.find((record) => record.sourceEspnId === 1005);
  assert.equal(puka.category, 'linked');
  assert.equal(puka.atlasId, '00-0000005');
  assert.equal(puka.atlasTeam, 'LA');
  assert.equal(puka.sourceNflTeam, 'NYG');
  assert.deepEqual(puka.flags, ['teamChanged']);
  assert.equal(identityIndex.resolveAtlasId('00-0000005').identity.team, 'LA');

  const mismatch = result.records.find((record) => record.sourceEspnId === 16004);
  assert.equal(mismatch.category, 'linked');
  assert.equal(mismatch.atlasId, '00-0000009');
  assert.deepEqual(mismatch.flags, ['missingPosition', 'missingTeam', 'nameMismatch']);
  assert.equal(mismatch.atlasTeam, 'BUF');

  const unmatched = result.records.find((record) => record.sourceEspnId === 7777);
  assert.equal(unmatched.category, 'unmatched');
  assert.equal(unmatched.atlasId, '');
  assert.deepEqual(
    unmatched.nameCandidates.map((candidate) => candidate.atlasId),
    ['00-0000002', '00-0000003']
  );
  assert.equal(unmatched.nameCandidates.length, 2);

  const conflict = result.records.find((record) => record.sourceEspnId === 9001);
  assert.equal(conflict.category, 'conflict');
  assert.deepEqual(conflict.conflictCandidates, ['00-0000006', '00-0000007']);
  assert.equal(conflict.atlasId, '');

  const namedTeamEntity = result.records.find((record) => record.sourceEspnId === -16005);
  assert.equal(namedTeamEntity.category, 'team_entity');
  assert.deepEqual(namedTeamEntity.flags, ['missingPosition']);
});

test('offline adapter excludes manager, owner and fantasy team identity fields from records and CSV', () => {
  const doc = syntheticEliteDoc();
  const result = auditSnapshotDocument(
    { slug: 'elite', sourcePath: 'synthetic.json', doc },
    identityIndex,
    { expectedSeason: 2026 }
  );
  const serialized = JSON.stringify(result);
  assert.doesNotMatch(serialized, /Secret Team|Secret Manager|Secret Owner|SECRET_TEAM/);
  const csv = formatDifferenceCsv({
    complete: true,
    sources: [result],
  });
  assert.doesNotMatch(csv, /Secret Team|Secret Manager|Secret Owner|SECRET_TEAM/);
  assert.match(
    csv.split('\r\n')[0],
    /^category,flags,league,season,week,sourceRosterPath,sourceSlot,sourceEspnId,sourceName,sourcePosition,sourceNflTeam,atlasId,atlasName,atlasTeam,atlasPosition,nameCandidates,detail$/
  );
  const issueRowNames = result.records.filter(isIssueRecord).map((record) => record.sourceName);
  assert.equal(issueRowNames.includes('Joe Burrow'), false, 'clean linked row is omitted');
  assert.equal(issueRowNames.includes('Drew Stevens'), true);
  assert.match(csv, /duplicate;teamCodeAlias/);
  assert.match(csv, /00-0000002\|Byron Young\|DL\|LA; 00-0000003\|Byron Young\|DL\|PHI/);
  assert.match(csv, /teamChanged/);
});

test('WB-02 02-08 empty, corrupted, mismatched, malformed and missing sources are unread and never count as zero', () => {
  assert.equal(
    validateSnapshotDocument({ teams: [] }, { expectedSeason: 2026 }).reason,
    'empty_source'
  );
  assert.equal(
    validateSnapshotDocument({ teams: [{ roster: [] }] }, { expectedSeason: 2026 }).reason,
    'empty_source'
  );
  assert.equal(
    validateSnapshotDocument({ teams: 'bad' }, { expectedSeason: 2026 }).reason,
    'corrupt_structure'
  );
  assert.equal(
    validateSnapshotDocument({ teams: [{ roster: [null] }] }, { expectedSeason: 2026 }).reason,
    'corrupt_structure'
  );
  const season = validateSnapshotDocument(
    snapshotDoc([{ roster: [row(1001, 'Joe Burrow', 'QB', 'CIN')] }], { season: 2025 }),
    { expectedSeason: 2026 }
  );
  assert.equal(season.reason, 'season_mismatch');
  assert.equal(season.status, 'unread');
  assert.equal(decodeSnapshotText('{broken').ok, false);
  assert.equal(decodeSnapshotText('{broken').reason, 'invalid_json');

  const failures = [
    { slug: 'empty', sourcePath: 'empty.json', doc: { teams: [] } },
    { slug: 'corrupt-doc', sourcePath: 'corrupt.json', doc: { teams: 'bad' } },
    { slug: 'corrupt-text', sourcePath: 'corrupt-text.json', text: '{bad json' },
    {
      slug: 'season',
      sourcePath: 'season.json',
      doc: snapshotDoc([{ roster: [row(1001, 'Joe Burrow', 'QB', 'CIN')] }], { season: 2025 }),
    },
    { slug: 'missing', sourcePath: 'missing.json' },
  ];
  const audit = auditSnapshots(failures, identityIndex, { expectedSeason: 2026 });
  assert.equal(audit.complete, false);
  assert.equal(audit.readSourceCount, 0);
  assert.equal(audit.unreadSourceCount, 5);
  assert.equal(audit.totals, null);
  assert.deepEqual(
    audit.sources.map((source) => [
      source.slug,
      source.status,
      source.reason,
      source.rowCount,
      source.statusCounts,
    ]),
    [
      ['empty', 'unread', 'empty_source', null, null],
      ['corrupt-doc', 'unread', 'corrupt_structure', null, null],
      ['corrupt-text', 'unread', 'invalid_json', null, null],
      ['season', 'unread', 'season_mismatch', null, null],
      ['missing', 'unread', 'missing_file', null, null],
    ]
  );
  assert.equal(identityIndex.resolveEspnId(1001).atlasId, '00-0000001');

  const partial = auditSnapshots(
    [
      { slug: 'good', sourcePath: 'good.json', doc: syntheticEliteDoc() },
      { slug: 'missing', sourcePath: 'missing.json' },
    ],
    identityIndex,
    { expectedSeason: 2026 }
  );
  assert.equal(partial.complete, false);
  assert.equal(partial.readSourceCount, 1);
  assert.equal(partial.unreadSourceCount, 1);
  assert.equal(partial.totals.partial, true);
  assert.equal(partial.totals.rowCount, 13);
  assert.equal(partial.sources[1].rowCount, null);
});

test('WB-02 02-08 audit CLI failure leaves previous valid reports untouched', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'jffl-wb02-'));
  try {
    const indexDir = path.join(tmp, 'preview-fusion', 'atlas', 'data');
    fs.mkdirSync(indexDir, { recursive: true });
    fs.writeFileSync(
      path.join(indexDir, 'atlas-index.json'),
      JSON.stringify({
        schemaVersion: 1,
        season: 2026,
        weeksReg: [1, 2],
        defaultLeague: 'elite',
        positions: {},
        roster: [p('00-0000001', 'Joe Burrow', 'QB', 'CIN', '1001')],
      })
    );
    const outJson = path.join(tmp, 'out', 'audit.json');
    const outCsv = path.join(tmp, 'out', 'diff.csv');
    fs.mkdirSync(path.dirname(outJson), { recursive: true });
    fs.writeFileSync(outJson, 'PREVIOUS_VALID_JSON');
    fs.writeFileSync(outCsv, 'PREVIOUS_VALID_CSV');
    const result = runAudit({ root: tmp, outJson, outCsv });
    assert.equal(result.ok, false);
    assert.equal(result.exitCode, 2);
    assert.equal(result.wrote, false);
    assert.equal(result.failures.length, 3);
    assert.equal(fs.readFileSync(outJson, 'utf8'), 'PREVIOUS_VALID_JSON');
    assert.equal(fs.readFileSync(outCsv, 'utf8'), 'PREVIOUS_VALID_CSV');
    const indexDoc = JSON.parse(fs.readFileSync(path.join(indexDir, 'atlas-index.json'), 'utf8'));
    const localIdentity = Identity.buildIdentityIndex(indexDoc.roster);
    assert.equal(localIdentity.resolveAtlasId('00-0000001').espnId, '1001');
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test('WB-02 02-09 aggregate recomputes cross-league unique ids and keeps within-league duplicate counts', () => {
  const elite = snapshotDoc([
    {
      roster: [
        row(1001, 'Joe Burrow', 'QB', 'CIN'),
        row(1004, 'Drew Stevens', 'K', 'WSH'),
        row(1004, 'Drew Stevens', 'K', 'WSH'),
      ],
    },
  ]);
  const rookie = snapshotDoc(
    [
      {
        roster: [
          row(1001, 'Joe Burrow', 'QB', 'CIN'),
          row(1005, 'Puka Nacua', 'WR', 'LAR'),
          row(-16004, 'Bengals D/ST', 'D/ST', 'CIN'),
        ],
      },
    ],
    { leagueId: 474092901 }
  );
  const salarycap = snapshotDoc([{ roster: [row(1001, 'Joe Burrow', 'QB', 'CIN')] }], {
    leagueId: 1677762573,
  });
  const audit = auditSnapshots(
    [
      { slug: 'elite', sourcePath: 'e.json', doc: elite },
      { slug: 'rookie', sourcePath: 'r.json', doc: rookie },
      { slug: 'salarycap', sourcePath: 's.json', doc: salarycap },
    ],
    identityIndex,
    { expectedSeason: 2026 }
  );
  assert.equal(audit.complete, true);
  assert.equal(audit.totals.rowCount, 7);
  assert.deepEqual(audit.totals.statusCounts, {
    team_entity: 1,
    invalid_id: 0,
    conflict: 0,
    unmatched: 0,
    linked: 6,
  });
  assert.equal(
    Object.values(audit.totals.statusCounts).reduce((sum, value) => sum + value, 0),
    audit.totals.rowCount
  );
  assert.equal(audit.totals.uniqueValidEspnIdCount, 3);
  assert.equal(audit.totals.uniqueRawSourceIdCount, 4);
  assert.equal(audit.totals.uniqueLinkedAtlasIdCount, 3);
  assert.equal(audit.totals.crossLeagueSharedValidIdCount, 1);
  assert.equal(audit.totals.duplicateGroupCount, 1);
  assert.equal(audit.totals.duplicateExtraRowCount, 1);
  assert.equal(audit.sources[0].uniqueValidEspnIdCount, 2);
  assert.equal(audit.sources[1].uniqueValidEspnIdCount, 2);
  assert.equal(audit.sources[2].uniqueValidEspnIdCount, 1);
  assert.equal(audit.sources[0].duplicateGroupCount, 1);
  assert.equal(audit.sources[1].duplicateGroupCount, 0);
  assert.equal(audit.sources[2].duplicateGroupCount, 0);
  assert.equal(
    audit.sources.filter((source) => source.status === 'read').length,
    audit.expectedSourceCount
  );
});

test('offline identity and snapshot audit never call the network', () => {
  const calls = [];
  const previousFetch = globalThis.fetch;
  globalThis.fetch = async (...args) => {
    calls.push(args);
    throw new Error('offline audit must not fetch');
  };
  try {
    const result = auditSnapshotDocument(
      { slug: 'elite', sourcePath: 'synthetic.json', doc: syntheticEliteDoc() },
      identityIndex,
      { expectedSeason: 2026 }
    );
    assert.equal(result.status, 'read');
    assert.equal(calls.length, 0);
  } finally {
    globalThis.fetch = previousFetch;
  }
});
