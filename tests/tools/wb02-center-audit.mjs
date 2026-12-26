#!/usr/bin/env node
// WB-02 offline read-only audit command: loads main atlas index + the three local league snapshots,
// writes identity audit JSON and snapshot difference CSV. No network, cookies, database or build edits.
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { createRequire } from 'node:module';
import {
  EXPECTED_SOURCES,
  PRIMARY_STATUSES,
  auditSnapshots,
  formatDifferenceCsv,
  summarizeReadResult,
  isIssueRecord,
} from './wb02-center-espn.mjs';

const require = createRequire(import.meta.url);
const Identity = require('../../preview-fusion/atlas/center-identity.js');
const POS_ORDER = ['QB', 'RB', 'WR', 'TE', 'DL', 'LB', 'DB', 'K'];

function parseArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i += 1) {
    const token = argv[i];
    if (!token.startsWith('--')) continue;
    const [key, inline] = token.slice(2).split('=', 2);
    args[key] = inline ?? argv[++i] ?? '';
  }
  return args;
}

function sha256(buffer) {
  return crypto.createHash('sha256').update(buffer).digest('hex');
}

function readJsonFile(file) {
  const raw = fs.readFileSync(file);
  return { raw, doc: JSON.parse(raw.toString('utf8')) };
}

function validateMainIndex(indexDoc) {
  if (!indexDoc || typeof indexDoc !== 'object' || !Array.isArray(indexDoc.roster)) {
    throw new Error('main atlas-index.json is missing a roster array');
  }
  if (!Array.isArray(indexDoc.weeksReg) || !indexDoc.season) {
    throw new Error('main atlas-index.json is missing season or weeksReg');
  }
}

function readSnapshotSources(root) {
  return EXPECTED_SOURCES.map((source) => {
    const file = path.join(root, source.path);
    try {
      const raw = fs.readFileSync(file);
      return {
        slug: source.slug,
        sourcePath: source.path,
        leagueId: source.leagueId,
        file,
        bytes: raw.length,
        text: raw.toString('utf8'),
        sha256: sha256(raw),
      };
    } catch (err) {
      return {
        slug: source.slug,
        sourcePath: source.path,
        leagueId: source.leagueId,
        file,
        readError: err?.code === 'ENOENT' ? 'missing_file' : 'read_error',
        readDetail: String(err?.message || err).slice(0, 160),
      };
    }
  });
}

function identityBrief(identityIndex, id) {
  const result = identityIndex.resolveAtlasId(id);
  return {
    query: id,
    status: result.status,
    atlasId: result.atlasId,
    espnId: result.espnId,
    identity: result.identity,
  };
}

function nameVariants(identityIndex, queries) {
  return queries.map((query) => {
    const candidates = identityIndex.findNameCandidates(query);
    return {
      query,
      count: candidates.length,
      atlasIds: candidates.map((candidate) => candidate.atlasId),
    };
  });
}

function mainIndexAudit(indexDoc, identityIndex, indexMeta) {
  const roster = indexDoc.roster;
  const identities = identityIndex.byAtlasId;
  let headshotMissing = 0;
  const positionCounts = Object.fromEntries(POS_ORDER.map((pos) => [pos, 0]));
  const fieldCoverage = {};
  for (const key of [
    'id',
    'name',
    'pos',
    'rawPos',
    'team',
    'espnId',
    'headshot',
    'games',
    'scoresByLeague',
  ]) {
    fieldCoverage[key] = 0;
  }
  for (const row of roster) {
    if (!String(row.headshot ?? '').trim()) headshotMissing += 1;
    const pos = String(row.pos ?? '').toUpperCase();
    if (pos in positionCounts) positionCounts[pos] += 1;
    for (const key of Object.keys(fieldCoverage)) {
      const value = row[key];
      const present =
        value !== null &&
        value !== undefined &&
        (typeof value === 'object' ? Object.keys(value).length > 0 : String(value).trim() !== '');
      if (present) fieldCoverage[key] += 1;
    }
  }
  const roundTrip = {
    total: roster.length,
    passed: 0,
    conflicts: 0,
    missing: 0,
    failed: 0,
    failureSamples: [],
  };
  for (const row of roster) {
    const atlasId = Identity.normalizeAtlasId(row.id);
    const identity = identities.get(atlasId);
    if (!identity) {
      roundTrip.failed += 1;
      if (roundTrip.failureSamples.length < 10) {
        roundTrip.failureSamples.push({ atlasId, reason: 'identity_missing' });
      }
      continue;
    }
    if (identity.espnStatus === 'missing' || identity.espnStatus === 'invalid') {
      roundTrip.missing += 1;
      continue;
    }
    const forward = identityIndex.resolveAtlasId(atlasId);
    const backward = identityIndex.resolveEspnId(identity.espnId || '');
    if (forward.status === 'conflict' || backward.status === 'conflict') {
      roundTrip.conflicts += 1;
      continue;
    }
    if (!identity.espnId || backward.status === 'missing' || backward.status === 'not_found') {
      roundTrip.missing += 1;
      continue;
    }
    if (
      forward.status === 'resolved' &&
      backward.status === 'resolved' &&
      forward.atlasId === atlasId &&
      backward.atlasId === atlasId &&
      forward.espnId === identity.espnId &&
      backward.espnId === identity.espnId
    ) {
      roundTrip.passed += 1;
    } else {
      roundTrip.failed += 1;
      if (roundTrip.failureSamples.length < 10) {
        roundTrip.failureSamples.push({
          atlasId,
          espnId: identity.espnId,
          forwardStatus: forward.status,
          backwardStatus: backward.status,
          backwardAtlasId: backward.atlasId,
        });
      }
    }
  }
  const byronYoung = identityIndex.findNameCandidates('Byron Young').map((candidate) => ({
    ...candidate,
    detailLookup: identityBrief(identityIndex, candidate.atlasId),
  }));
  return {
    sourcePath: indexMeta.sourcePath,
    sha256: indexMeta.sha256,
    bytes: indexMeta.bytes,
    schemaVersion: indexDoc.schemaVersion ?? null,
    season: indexDoc.season,
    weeksReg: indexDoc.weeksReg,
    defaultLeague: indexDoc.defaultLeague ?? null,
    inputsSha256: indexDoc.inputsSha256 ?? null,
    rosterRowCount: roster.length,
    uniqueAtlasIdCount: identities.size,
    uniqueEspnIdCount: identityIndex.byEspnId.size,
    missingEspnIdCount: identityIndex.diagnostics.missingEspnIdCount,
    invalidEspnIdCount: identityIndex.diagnostics.invalidEspnIdCount,
    teamEntityCount: identityIndex.diagnostics.teamEntityCount,
    missingAtlasIdRowCount: identityIndex.diagnostics.missingAtlasIdRows,
    duplicateAtlasGroupCount: identityIndex.diagnostics.duplicateAtlasGroupCount,
    duplicateAtlasExtraRowCount: identityIndex.diagnostics.duplicateAtlasExtraRowCount,
    conflictCount: identityIndex.diagnostics.conflictCount,
    sameNameGroupCount: identityIndex.diagnostics.sameNameGroupCount,
    headshotMissingCount: headshotMissing,
    fieldCoverage,
    positionCounts,
    positionsMeta: Object.fromEntries(
      POS_ORDER.filter((pos) => indexDoc.positions?.[pos]).map((pos) => [
        pos,
        {
          label: indexDoc.positions[pos].label ?? '',
          indexCount: indexDoc.positions[pos].count ?? null,
        },
      ])
    ),
    roundTrip,
    conflicts: identityIndex.diagnostics.conflicts,
    duplicateAtlasGroups: identityIndex.diagnostics.duplicateAtlasGroups,
    sameNameGroups: identityIndex.diagnostics.sameNameGroups.map((group) => ({
      normalizedName: group.normalizedName,
      atlasIds: group.atlasIds,
      candidates: group.atlasIds.map((id) => identityBrief(identityIndex, id)),
    })),
    specialCases: {
      joeBurrow: identityBrief(identityIndex, '00-0036442'),
      byronYoungCandidates: byronYoung,
      drewStevens: identityBrief(identityIndex, '00-0041182'),
      pukaNacua: identityBrief(identityIndex, '00-0039075'),
      jaMarrChase: identityBrief(identityIndex, '00-0036900'),
      jaMarrNameQueries: nameVariants(identityIndex, ['Ja’Marr', "Ja'Marr", 'Jamarr']),
    },
  };
}

function snapshotSpecialCases(snapshotAudit, identityIndex) {
  const allRecords = snapshotAudit.sources
    .filter((source) => source.status === 'read')
    .flatMap((source) => source.records);
  const brief = (record) => ({
    league: record.league,
    sourceEspnId: record.sourceEspnId,
    sourceName: record.sourceName,
    atlasId: record.atlasId,
    category: record.category,
    flags: record.flags,
    sourceRosterPath: record.sourceRosterPath,
    duplicateGroupSize: record.duplicateGroupSize,
    duplicateRosterPaths: record.duplicateRosterPaths,
    atlasTeam: record.atlasTeam,
    sourceNflTeam: record.sourceNflTeam,
  });
  const drewRecords = allRecords.filter(
    (record) => record.atlasId === '00-0041182' || record.sourceEspnIdCanonical === '5081335'
  );
  const burrowRecords = allRecords.filter(
    (record) => record.atlasId === '00-0036442' || record.sourceEspnIdCanonical === '3915511'
  );
  const byronRecords = allRecords.filter(
    (record) => record.atlasId === '00-0039137' || record.atlasId === '00-0038978'
  );
  const bengals = allRecords.filter((record) => String(record.sourceEspnId) === '-16004');
  const teamChangedRows = allRecords.filter((record) => record.flags.includes('teamChanged'));
  const aliasRows = allRecords.filter((record) => record.flags.includes('teamCodeAlias'));
  const pukaTransfer = identityIndex.resolveEspnId('4426515', {
    team: 'NYG',
    name: 'Puka Nacua',
  });
  return {
    joeBurrow: {
      index: identityBrief(identityIndex, '00-0036442'),
      sourceRowCount: burrowRecords.length,
      sourceRows: burrowRecords.map(brief),
      leagues: [...new Set(burrowRecords.map((record) => record.league))].sort(),
      numericAndStringResolveEqual:
        identityIndex.resolveEspnId('3915511')?.atlasId ===
        identityIndex.resolveEspnId(3915511)?.atlasId,
    },
    byronYoung: {
      candidates: identityIndex.findNameCandidates('Byron Young').map((candidate) => ({
        atlasId: candidate.atlasId,
        espnId: candidate.espnId,
        team: candidate.team,
      })),
      sourceRowCount: byronRecords.length,
      sourceRows: byronRecords.map(brief),
      detailsByAtlasId: {
        '00-0039137': identityIndex.resolveAtlasId('00-0039137').atlasId,
        '00-0038978': identityIndex.resolveAtlasId('00-0038978').atlasId,
      },
      distinctAtlasIdsResolved: [
        ...new Set([
          ...identityIndex.findNameCandidates('Byron Young').map((candidate) => candidate.atlasId),
          ...byronRecords.map((record) => identityIndex.resolveAtlasId(record.atlasId).atlasId),
        ]),
      ].sort(),
    },
    drewStevens: {
      index: identityBrief(identityIndex, '00-0041182'),
      sourceRowCount: drewRecords.length,
      distinctAtlasIds: [...new Set(drewRecords.map((record) => record.atlasId))].sort(),
      duplicateGroupSizes: [...new Set(drewRecords.map((record) => record.duplicateGroupSize))],
      sourceRows: drewRecords.map(brief),
      ownerTeamInferred: false,
    },
    bengalsDST: {
      sourceRowCount: bengals.length,
      categories: [...new Set(bengals.map((record) => record.category))].sort(),
      sourceRows: bengals.map(brief),
    },
    teamChanges: {
      actualTeamChangedRowCount: teamChangedRows.length,
      actualTeamChangedRows: teamChangedRows.map(brief),
      teamCodeAliasRowCount: aliasRows.length,
      teamCodeAliasSamples: aliasRows.slice(0, 3).map(brief),
      simulatedTransfer: {
        input: { espnId: '4426515', sourceTeam: 'NYG', sourceName: 'Puka Nacua' },
        status: pukaTransfer.status,
        atlasId: pukaTransfer.atlasId,
        mainTeam: pukaTransfer.identity?.team,
        sourceTeam: pukaTransfer.sourceTeam,
        flags: pukaTransfer.flags,
        needsReview: pukaTransfer.needsReview,
      },
    },
  };
}

function buildSnapshotReport(snapshotAudit) {
  const sources = snapshotAudit.sources.map((source) => {
    if (source.status !== 'read') {
      return {
        slug: source.slug,
        sourcePath: source.sourcePath,
        status: source.status,
        reason: source.reason,
        detail: source.detail,
        meta: source.meta,
        rowCount: null,
        statusCounts: null,
      };
    }
    return summarizeReadResult(source);
  });
  const invariants = snapshotAudit.sources
    .filter((source) => source.status === 'read')
    .map((source) => ({
      slug: source.slug,
      rowCount: source.rowCount,
      statusSum: PRIMARY_STATUSES.reduce((total, key) => total + source.statusCounts[key], 0),
      matches: true,
    }));
  for (const invariant of invariants) {
    invariant.matches = invariant.statusSum === invariant.rowCount;
  }
  return {
    complete: snapshotAudit.complete,
    expectedSourceCount: snapshotAudit.expectedSourceCount,
    readSourceCount: snapshotAudit.readSourceCount,
    unreadSourceCount: snapshotAudit.unreadSourceCount,
    sources,
    totals: snapshotAudit.totals,
    invariants,
    totalStatusSumEqualsRows:
      snapshotAudit.totals !== null &&
      PRIMARY_STATUSES.reduce((total, key) => total + snapshotAudit.totals.statusCounts[key], 0) ===
        snapshotAudit.totals.rowCount,
    differenceRowCount: snapshotAudit.sources
      .filter((source) => source.status === 'read')
      .reduce(
        (total, source) => total + source.records.filter((record) => isIssueRecord(record)).length,
        0
      ),
  };
}

export function buildAuditDocument(root, options = {}) {
  const indexRel = 'preview-fusion/atlas/data/atlas-index.json';
  const indexFile = path.join(root, indexRel);
  const { raw: indexRaw, doc: indexDoc } = readJsonFile(indexFile);
  validateMainIndex(indexDoc);
  const identityIndex = Identity.buildIdentityIndex(indexDoc.roster);
  const snapshotInputs = options.snapshotSources || readSnapshotSources(root);
  const snapshotAudit = auditSnapshots(snapshotInputs, identityIndex, {
    expectedSeason: indexDoc.season,
  });
  const mainAudit = mainIndexAudit(indexDoc, identityIndex, {
    sourcePath: indexRel,
    sha256: sha256(indexRaw),
    bytes: indexRaw.length,
  });
  const specialCases = snapshotSpecialCases(snapshotAudit, identityIndex);
  const document = {
    schema: 'wb02-identity-audit-1',
    generatedAt: new Date().toISOString(),
    baseline: {
      auditHead: 'ceca7db2096b1dca308a4b9c7b3abc423de892f2',
      scope: 'WB-02A + WB-02B offline read-only; WB-01 six files inherited',
      externalSources: EXPECTED_SOURCES,
      mainIndexRole: '唯一球员主表（state.index.roster）',
      espnRawCheckedIn: false,
      realEspnRequests: 0,
    },
    mainIndex: mainAudit,
    snapshotAudit: buildSnapshotReport(snapshotAudit),
    specialCases,
  };
  return {
    document,
    snapshotAudit,
    identityIndex,
    csv: formatDifferenceCsv(snapshotAudit),
  };
}

function writeFileAtomic(dest, content) {
  const dir = path.dirname(dest);
  fs.mkdirSync(dir, { recursive: true });
  const temp = path.join(dir, `.${path.basename(dest)}.${globalThis.process.pid}.tmp`);
  fs.writeFileSync(temp, content, 'utf8');
  fs.renameSync(temp, dest);
}

export function runAudit(options = {}) {
  const root = path.resolve(options.root || '.');
  const outJson = path.resolve(options.outJson || path.join(root, 'wb02-identity-audit.json'));
  const outCsv = path.resolve(options.outCsv || path.join(root, 'wb02-differences.csv'));
  const built = buildAuditDocument(root);
  if (!built.snapshotAudit.complete) {
    const failures = built.snapshotAudit.sources
      .filter((source) => source.status !== 'read')
      .map((source) => ({ league: source.slug, reason: source.reason }));
    return {
      ok: false,
      exitCode: 2,
      wrote: false,
      failures,
      sources: built.document.snapshotAudit.sources,
    };
  }
  const jsonText = `${JSON.stringify(built.document, null, 2)}\n`;
  writeFileAtomic(outJson, jsonText);
  writeFileAtomic(outCsv, built.csv);
  return {
    ok: true,
    exitCode: 0,
    wrote: true,
    outJson,
    outCsv,
    rowCount: built.document.snapshotAudit.totals.rowCount,
    differenceRowCount: built.document.snapshotAudit.differenceRowCount,
    uniqueValidEspnIdCount: built.document.snapshotAudit.totals.uniqueValidEspnIdCount,
    uniqueRawSourceIdCount: built.document.snapshotAudit.totals.uniqueRawSourceIdCount,
    mainRoundTrip: built.document.mainIndex.roundTrip,
  };
}

const isMain =
  globalThis.process.argv[1] && import.meta.url === pathToFileURL(globalThis.process.argv[1]).href;
if (isMain) {
  const args = parseArgs(globalThis.process.argv.slice(2));
  try {
    const result = runAudit({
      root: args.root || '.',
      outJson: args['out-json'],
      outCsv: args['out-csv'],
    });
    globalThis.process.stdout.write(`${JSON.stringify(result, null, 2)}\n`);
    globalThis.process.exitCode = result.exitCode;
  } catch (err) {
    globalThis.process.stdout.write(
      `${JSON.stringify({ ok: false, exitCode: 1, wrote: false, error: String(err?.message || err) }, null, 2)}\n`
    );
    globalThis.process.exitCode = 1;
  }
}

export const __filename = fileURLToPath(import.meta.url);
