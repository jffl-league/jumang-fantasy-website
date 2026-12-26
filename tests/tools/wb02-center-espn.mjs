#!/usr/bin/env node
// WB-02B offline ESPN snapshot adapter · read-only, synthetic-test friendly, no network or credentials.
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const Identity = require('../../preview-fusion/atlas/center-identity.js');

export const PRIMARY_STATUSES = ['team_entity', 'invalid_id', 'conflict', 'unmatched', 'linked'];
export const EXPECTED_SOURCES = [
  {
    slug: 'elite',
    path: 'preview-fusion/data/league.json',
    leagueId: 1669256142,
  },
  {
    slug: 'rookie',
    path: 'preview-fusion/data/rookie/league.json',
    leagueId: 474092901,
  },
  {
    slug: 'salarycap',
    path: 'preview-fusion/data/salarycap/league.json',
    leagueId: 1677762573,
  },
];
const FLAG_ORDER = [
  'abnormalNegativeId',
  'missingId',
  'duplicate',
  'missingPosition',
  'missingTeam',
  'teamCodeAlias',
  'teamChanged',
  'nameMismatch',
];

function emptyCounts() {
  return {
    team_entity: 0,
    invalid_id: 0,
    conflict: 0,
    unmatched: 0,
    linked: 0,
  };
}

function sourceString(value) {
  return typeof value === 'string'
    ? value
    : value === null || value === undefined
      ? ''
      : String(value);
}

export function decodeSnapshotText(text) {
  try {
    return { ok: true, doc: JSON.parse(text) };
  } catch (err) {
    return {
      ok: false,
      status: 'unread',
      reason: 'invalid_json',
      detail: String(err?.message || err).slice(0, 160),
    };
  }
}

export function validateSnapshotDocument(doc, options = {}) {
  const expectedSeason = options.expectedSeason;
  const expectedLeagueId = options.expectedLeagueId;
  if (!doc || typeof doc !== 'object' || Array.isArray(doc)) {
    return { ok: false, status: 'unread', reason: 'corrupt_structure', detail: 'root_not_object' };
  }
  if (!Array.isArray(doc.teams)) {
    return { ok: false, status: 'unread', reason: 'corrupt_structure', detail: 'teams_not_array' };
  }
  let rowCount = 0;
  for (let teamIndex = 0; teamIndex < doc.teams.length; teamIndex += 1) {
    const team = doc.teams[teamIndex];
    if (!team || typeof team !== 'object' || Array.isArray(team) || !Array.isArray(team.roster)) {
      return {
        ok: false,
        status: 'unread',
        reason: 'corrupt_structure',
        detail: `team[${teamIndex}]_roster_not_array`,
      };
    }
    for (let rosterIndex = 0; rosterIndex < team.roster.length; rosterIndex += 1) {
      const entry = team.roster[rosterIndex];
      if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {
        return {
          ok: false,
          status: 'unread',
          reason: 'corrupt_structure',
          detail: `teams[${teamIndex}].roster[${rosterIndex}]_not_object`,
        };
      }
    }
    rowCount += team.roster.length;
  }
  if (rowCount === 0) {
    return { ok: false, status: 'unread', reason: 'empty_source', detail: 'zero_roster_rows' };
  }
  if (expectedSeason !== undefined && expectedSeason !== null) {
    if (Number(doc.season) !== Number(expectedSeason)) {
      return {
        ok: false,
        status: 'unread',
        reason: 'season_mismatch',
        detail: `source=${sourceString(doc.season)} expected=${sourceString(expectedSeason)}`,
      };
    }
  }
  if (expectedLeagueId !== undefined && expectedLeagueId !== null) {
    if (Number(doc.leagueId) !== Number(expectedLeagueId)) {
      return {
        ok: false,
        status: 'unread',
        reason: 'league_mismatch',
        detail: `source=${sourceString(doc.leagueId)} expected=${sourceString(expectedLeagueId)}`,
      };
    }
  }
  return {
    ok: true,
    meta: {
      leagueId: doc.leagueId ?? null,
      leagueName: doc.leagueName ?? '',
      season: doc.season ?? null,
      week: doc.week ?? null,
      syncedAt: doc.syncedAt ?? null,
      teamCount: doc.teams.length,
      rowCount,
    },
  };
}

function rawIdKey(value) {
  if (value === null || value === undefined) return '';
  if (typeof value === 'string') {
    const trimmed = value.trim();
    return trimmed ? `string:${trimmed}` : '';
  }
  if (typeof value === 'number') return Number.isFinite(value) ? `number:${value}` : '';
  if (typeof value === 'boolean') return `boolean:${value}`;
  try {
    return `other:${JSON.stringify(value)}`;
  } catch {
    return 'other:unknown';
  }
}

function rawIdDisplay(value) {
  if (value === null || value === undefined) return '';
  return String(value).trim();
}

function sortedFlags(flags) {
  return [...new Set(flags)].sort((a, b) => {
    const ia = FLAG_ORDER.indexOf(a);
    const ib = FLAG_ORDER.indexOf(b);
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
  });
}

function unreadResult(source, validation, meta = null) {
  return {
    slug: source.slug || '',
    sourcePath: source.sourcePath || source.path || '',
    status: 'unread',
    reason: validation.reason || validation.readError || 'missing_file',
    detail: validation.detail || '',
    meta,
    rowCount: null,
    statusCounts: null,
    teamEntityRowCount: null,
    nonTeamRowCount: null,
    uniqueValidEspnIdCount: null,
    uniqueRawSourceIdCount: null,
    uniqueNonTeamRawIdCount: null,
    duplicateGroupCount: null,
    duplicateRowCount: null,
    duplicateExtraRowCount: null,
    missingPositionCount: null,
    missingTeamCount: null,
    missingNameCount: null,
    teamChangedCount: null,
    teamCodeAliasCount: null,
    nameMismatchCount: null,
    nameVariantCount: null,
    unmatchedNameCandidateRowCount: null,
    linkedAtlasIdCount: null,
    duplicateGroups: [],
    records: [],
  };
}

export function auditSnapshotDocument(source = {}, identityIndex, options = {}) {
  let doc = source.doc;
  if (doc === undefined && typeof source.text === 'string') {
    const decoded = decodeSnapshotText(source.text);
    if (!decoded.ok) return unreadResult(source, decoded);
    doc = decoded.doc;
  }
  if (doc === undefined) {
    return unreadResult(source, {
      reason: source.readError || 'missing_file',
      detail: source.readDetail || '',
    });
  }
  const validation = validateSnapshotDocument(doc, {
    expectedSeason: options.expectedSeason,
    expectedLeagueId: options.expectedLeagueId ?? source.leagueId,
  });
  const partialMeta =
    doc && typeof doc === 'object' && !Array.isArray(doc)
      ? {
          leagueId: doc.leagueId ?? null,
          season: doc.season ?? null,
          week: doc.week ?? null,
          syncedAt: doc.syncedAt ?? null,
        }
      : null;
  if (!validation.ok) return unreadResult(source, validation, partialMeta);
  if (!identityIndex || !identityIndex.byAtlasId) {
    return unreadResult(
      source,
      { reason: 'identity_index_unavailable', detail: 'main index identity not loaded' },
      partialMeta
    );
  }
  const meta = validation.meta;
  const slug = source.slug || '';
  const sourcePath = source.sourcePath || source.path || '';
  const rawRows = [];
  doc.teams.forEach((team, teamIndex) => {
    team.roster.forEach((entry, rosterIndex) => {
      const teamEntity = Identity.isTeamEntityRecord(entry);
      const idClass = teamEntity
        ? { status: 'team_entity', espnId: '', reason: 'explicit_team_marker' }
        : Identity.classifyEspnId(entry.id);
      rawRows.push({
        entry,
        teamIndex,
        rosterIndex,
        rosterPath: `teams[${teamIndex}].roster[${rosterIndex}]`,
        teamEntity,
        idClass,
        dupKey: rawIdKey(entry.id),
      });
    });
  });

  const dupGroups = new Map();
  for (const row of rawRows) {
    if (!row.dupKey) continue;
    if (!dupGroups.has(row.dupKey)) dupGroups.set(row.dupKey, []);
    dupGroups.get(row.dupKey).push(row);
  }
  for (const [key, rows] of [...dupGroups.entries()]) {
    if (rows.length <= 1) dupGroups.delete(key);
  }

  const statusCounts = emptyCounts();
  const validIds = new Set();
  const rawIds = new Set();
  const nonTeamRawIds = new Set();
  const linkedAtlasIds = new Set();
  const flagCounts = Object.fromEntries(FLAG_ORDER.map((flag) => [flag, 0]));
  const records = [];

  for (const row of rawRows) {
    const entry = row.entry;
    const sourceEspnId = entry.id === undefined ? null : entry.id;
    const rawDisplay = rawIdDisplay(sourceEspnId);
    if (rawDisplay) {
      rawIds.add(rawDisplay);
      if (!row.teamEntity) nonTeamRawIds.add(rawDisplay);
    }
    if (row.idClass.status === 'ok') validIds.add(row.idClass.espnId);
    const flags = [];
    const addFlag = (flag) => {
      if (flag && !flags.includes(flag)) flags.push(flag);
    };
    const sourceName = sourceString(entry.name);
    const sourcePosition = sourceString(entry.position);
    const sourceNflTeam = sourceString(entry.nflTeam);
    if (!sourcePosition.trim()) addFlag('missingPosition');
    if (!sourceNflTeam.trim()) addFlag('missingTeam');
    const duplicateRows = row.dupKey ? dupGroups.get(row.dupKey) || [] : [];
    if (duplicateRows.length > 1) addFlag('duplicate');
    let primaryStatus = '';
    let detail = '';
    let identity = null;
    let conflictCandidates = [];
    let nameCandidates = [];
    let nameCompare = '';
    if (row.teamEntity) {
      primaryStatus = 'team_entity';
      detail = 'explicit_team_marker';
    } else if (row.idClass.status !== 'ok') {
      primaryStatus = 'invalid_id';
      if (row.idClass.status === 'missing') addFlag('missingId');
      if (
        row.idClass.reason === 'negative' ||
        (typeof sourceEspnId === 'string' && sourceEspnId.trim().startsWith('-'))
      ) {
        addFlag('abnormalNegativeId');
      }
      detail = `id_${row.idClass.status}:${row.idClass.reason}`;
    } else {
      const result = identityIndex.resolveEspnId(sourceEspnId, {
        team: sourceNflTeam || null,
        name: sourceName || null,
      });
      if (result.status === 'resolved') {
        primaryStatus = 'linked';
        identity = result.identity;
        nameCompare = result.nameCompare || '';
        for (const flag of result.flags || []) addFlag(flag);
        detail = (result.flags || []).length ? result.flags.join('+') : 'linked';
        linkedAtlasIds.add(identity.atlasId);
      } else if (result.status === 'not_found') {
        primaryStatus = 'unmatched';
        detail = 'no_main_index_espn_id';
        nameCandidates = identityIndex.findNameCandidates(sourceName).map((candidate) => ({
          atlasId: candidate.atlasId,
          name: candidate.name,
          pos: candidate.pos,
          team: candidate.team,
          espnId: candidate.espnId,
        }));
      } else if (result.status === 'conflict') {
        primaryStatus = 'conflict';
        detail = 'espn_id_or_identity_conflict';
        conflictCandidates = (result.candidates || []).map((candidate) => candidate.atlasId);
      } else {
        primaryStatus = 'conflict';
        detail = `unexpected_${result.status}`;
      }
    }
    statusCounts[primaryStatus] += 1;
    const orderedFlags = sortedFlags(flags);
    for (const flag of orderedFlags) {
      if (flag in flagCounts) flagCounts[flag] += 1;
    }
    records.push({
      league: slug,
      season: meta.season,
      week: meta.week,
      syncedAt: meta.syncedAt,
      sourcePath,
      sourceRosterPath: row.rosterPath,
      sourceTeamIndex: row.teamIndex,
      sourceSlot: sourceString(entry.slot),
      sourceGroup: sourceString(entry.group),
      sourceInjuryStatus: sourceString(entry.injuryStatus),
      sourceEspnId,
      sourceEspnIdCanonical: row.idClass.espnId || '',
      sourceIdStatus: row.idClass.status,
      sourceIdReason: row.idClass.reason || '',
      sourceName,
      sourcePosition,
      sourceNflTeam,
      category: primaryStatus,
      flags: orderedFlags,
      atlasId: identity?.atlasId || '',
      atlasName: identity?.name || '',
      atlasTeam: identity?.team || '',
      atlasPosition: identity?.pos || '',
      atlasRawPosition: identity?.rawPos || '',
      nameCompare,
      resolvedEspnId: row.idClass.status === 'ok' ? row.idClass.espnId : '',
      conflictCandidates,
      nameCandidates,
      duplicateGroupSize: duplicateRows.length > 1 ? duplicateRows.length : 0,
      duplicateRosterPaths:
        duplicateRows.length > 1 ? duplicateRows.map((item) => item.rosterPath).sort() : [],
      detail,
    });
  }

  const sum = PRIMARY_STATUSES.reduce((total, key) => total + statusCounts[key], 0);
  if (sum !== records.length) {
    throw new Error(`status invariant failed: ${sum} !== ${records.length}`);
  }
  const duplicateGroups = [...dupGroups.entries()]
    .map(([key, rows]) => {
      const sample = records.find((record) => record.sourceRosterPath === rows[0].rosterPath);
      return {
        key,
        rowCount: rows.length,
        rosterPaths: rows.map((row) => row.rosterPath).sort(),
        sourceEspnId: sample?.sourceEspnId ?? null,
        sourceName: sample?.sourceName || '',
        category: sample?.category || '',
        atlasId: sample?.atlasId || '',
      };
    })
    .sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
  const countFlag = (flag) => records.filter((record) => record.flags.includes(flag)).length;

  return {
    slug,
    sourcePath,
    status: 'read',
    reason: null,
    detail: '',
    meta,
    rowCount: records.length,
    statusCounts,
    teamEntityRowCount: statusCounts.team_entity,
    nonTeamRowCount: records.length - statusCounts.team_entity,
    uniqueValidEspnIdCount: validIds.size,
    uniqueRawSourceIdCount: rawIds.size,
    uniqueNonTeamRawIdCount: nonTeamRawIds.size,
    duplicateGroupCount: duplicateGroups.length,
    duplicateRowCount: duplicateGroups.reduce((total, group) => total + group.rowCount, 0),
    duplicateExtraRowCount: duplicateGroups.reduce((total, group) => total + group.rowCount - 1, 0),
    missingPositionCount: countFlag('missingPosition'),
    missingTeamCount: countFlag('missingTeam'),
    nameMismatchCount: countFlag('nameMismatch'),
    nameVariantCount: records.filter((record) => record.nameCompare === 'variant').length,
    teamChangedCount: countFlag('teamChanged'),
    teamCodeAliasCount: countFlag('teamCodeAlias'),
    unmatchedNameCandidateRowCount: records.filter(
      (record) => record.category === 'unmatched' && record.nameCandidates.length > 0
    ).length,
    linkedAtlasIdCount: linkedAtlasIds.size,
    invalidIdReasonCounts: records
      .filter((record) => record.category === 'invalid_id')
      .reduce((acc, record) => {
        acc[record.sourceIdReason || 'unknown'] =
          (acc[record.sourceIdReason || 'unknown'] || 0) + 1;
        return acc;
      }, {}),
    flagCounts,
    duplicateGroups,
    records,
  };
}

export function summarizeReadResult(result) {
  if (!result || result.status !== 'read') return null;
  const summary = { ...result };
  delete summary.records;
  return summary;
}

export function auditSnapshots(sources, identityIndex, options = {}) {
  const list = Array.isArray(sources) ? sources : [];
  const results = list.map((source) =>
    auditSnapshotDocument(source, identityIndex, {
      expectedSeason: options.expectedSeason,
      expectedLeagueId: options.expectedLeagueId,
    })
  );
  const readResults = results.filter((result) => result.status === 'read');
  const unreadResults = results.filter((result) => result.status !== 'read');
  let totals = null;
  if (readResults.length) {
    const statusCounts = emptyCounts();
    const validIds = new Set();
    const rawIds = new Set();
    const nonTeamRawIds = new Set();
    const atlasIds = new Set();
    const idLeagueCount = new Map();
    const flagKeys = new Set(readResults.flatMap((result) => Object.keys(result.flagCounts || {})));
    const flagCounts = Object.fromEntries([...flagKeys].sort().map((key) => [key, 0]));
    let rowCount = 0;
    let duplicateGroupCount = 0;
    let duplicateRowCount = 0;
    let duplicateExtraRowCount = 0;
    let missingPositionCount = 0;
    let missingTeamCount = 0;
    let teamChangedCount = 0;
    let teamCodeAliasCount = 0;
    let nameMismatchCount = 0;
    let nameVariantCount = 0;
    let unmatchedNameCandidateRowCount = 0;
    for (const result of readResults) {
      rowCount += result.rowCount;
      for (const key of PRIMARY_STATUSES) statusCounts[key] += result.statusCounts[key];
      duplicateGroupCount += result.duplicateGroupCount;
      duplicateRowCount += result.duplicateRowCount;
      duplicateExtraRowCount += result.duplicateExtraRowCount;
      missingPositionCount += result.missingPositionCount;
      missingTeamCount += result.missingTeamCount;
      teamChangedCount += result.teamChangedCount;
      teamCodeAliasCount += result.teamCodeAliasCount;
      nameMismatchCount += result.nameMismatchCount;
      nameVariantCount += result.nameVariantCount;
      unmatchedNameCandidateRowCount += result.unmatchedNameCandidateRowCount;
      for (const [key, value] of Object.entries(result.flagCounts || {})) {
        if (key in flagCounts) flagCounts[key] += value;
      }
      for (const record of result.records) {
        if (record.sourceIdStatus === 'ok') {
          validIds.add(record.sourceEspnIdCanonical);
          if (!idLeagueCount.has(record.sourceEspnIdCanonical)) {
            idLeagueCount.set(record.sourceEspnIdCanonical, new Set());
          }
          idLeagueCount.get(record.sourceEspnIdCanonical).add(result.slug);
        }
        const raw = rawIdDisplay(record.sourceEspnId);
        if (raw) {
          rawIds.add(raw);
          if (record.category !== 'team_entity') nonTeamRawIds.add(raw);
        }
        if (record.atlasId) atlasIds.add(record.atlasId);
      }
    }
    const statusSum = PRIMARY_STATUSES.reduce((total, key) => total + statusCounts[key], 0);
    if (statusSum !== rowCount) {
      throw new Error(`total status invariant failed: ${statusSum} !== ${rowCount}`);
    }
    totals = {
      partial: unreadResults.length > 0,
      expectedSourceCount: list.length,
      readSourceCount: readResults.length,
      unreadSourceCount: unreadResults.length,
      rowCount,
      statusCounts,
      teamEntityRowCount: statusCounts.team_entity,
      nonTeamRowCount: rowCount - statusCounts.team_entity,
      uniqueValidEspnIdCount: validIds.size,
      uniqueRawSourceIdCount: rawIds.size,
      uniqueNonTeamRawIdCount: nonTeamRawIds.size,
      uniqueLinkedAtlasIdCount: atlasIds.size,
      crossLeagueSharedValidIdCount: [...idLeagueCount.values()].filter((set) => set.size > 1)
        .length,
      duplicateGroupCount,
      duplicateRowCount,
      duplicateExtraRowCount,
      missingPositionCount,
      missingTeamCount,
      teamChangedCount,
      teamCodeAliasCount,
      nameMismatchCount,
      nameVariantCount,
      unmatchedNameCandidateRowCount,
      flagCounts,
    };
  }
  return {
    complete: list.length > 0 && unreadResults.length === 0,
    expectedSourceCount: list.length,
    readSourceCount: readResults.length,
    unreadSourceCount: unreadResults.length,
    sources: results,
    totals,
  };
}

export function isIssueRecord(record) {
  if (!record) return false;
  if (record.category !== 'linked') return true;
  return record.flags.some((flag) => flag !== 'teamCodeAlias');
}

export const CSV_COLUMNS = [
  'category',
  'flags',
  'league',
  'season',
  'week',
  'sourceRosterPath',
  'sourceSlot',
  'sourceEspnId',
  'sourceName',
  'sourcePosition',
  'sourceNflTeam',
  'atlasId',
  'atlasName',
  'atlasTeam',
  'atlasPosition',
  'nameCandidates',
  'detail',
];

function csvCell(value) {
  const text = value === null || value === undefined ? '' : String(value);
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

export function formatDifferenceCsv(snapshotAudit) {
  const lines = [CSV_COLUMNS.join(',')];
  for (const result of snapshotAudit?.sources || []) {
    if (result.status !== 'read') continue;
    for (const record of result.records) {
      if (!isIssueRecord(record)) continue;
      const candidates = (record.nameCandidates || [])
        .map(
          (candidate) => `${candidate.atlasId}|${candidate.name}|${candidate.pos}|${candidate.team}`
        )
        .join('; ');
      const row = {
        category: record.category,
        flags: record.flags.join(';'),
        league: record.league,
        season: record.season,
        week: record.week,
        sourceRosterPath: record.sourceRosterPath,
        sourceSlot: record.sourceSlot,
        sourceEspnId: record.sourceEspnId,
        sourceName: record.sourceName,
        sourcePosition: record.sourcePosition,
        sourceNflTeam: record.sourceNflTeam,
        atlasId: record.atlasId,
        atlasName: record.atlasName,
        atlasTeam: record.atlasTeam,
        atlasPosition: record.atlasPosition,
        nameCandidates: candidates,
        detail: record.detail,
      };
      lines.push(CSV_COLUMNS.map((column) => csvCell(row[column])).join(','));
    }
  }
  return `${lines.join('\r\n')}\r\n`;
}
