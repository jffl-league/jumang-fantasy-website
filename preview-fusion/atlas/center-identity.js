/* JFFL Player Data Center · WB-02A read-only dual identity index (official atlas id <-> ESPN id). */
(function (root) {
  'use strict';

  const SCHEMA = 'wb02-identity-index-1';
  const SOURCE_TEAM_ALIASES = Object.freeze({
    LAR: 'LA',
    WSH: 'WAS',
    JAC: 'JAX',
    LVR: 'LV',
    ARZ: 'ARI',
    HST: 'HOU',
    CLV: 'CLE',
  });
  const TEAM_ENTITY_POSITIONS = new Set(['D/ST', 'DST', 'DEF']);
  const GENERATIONAL_SUFFIXES = new Set(['jr', 'sr', 'ii', 'iii', 'iv', 'v']);
  const rosterCache = new WeakMap();

  function normalizeAtlasId(value) {
    if (typeof value !== 'string') return '';
    return value.trim();
  }

  function isTeamEntityRecord(record) {
    if (!record || typeof record !== 'object') return false;
    if (
      record.isTeamEntity === true ||
      record.entityType === 'team' ||
      record.entityType === 'team_entity'
    )
      return true;
    const pos = String(record.position ?? record.pos ?? record.rawPos ?? '')
      .trim()
      .toUpperCase();
    if (TEAM_ENTITY_POSITIONS.has(pos)) return true;
    const name = String(record.name ?? '')
      .trim()
      .toUpperCase();
    return name === 'D/ST' || /\bD\/ST\s*$/.test(name);
  }

  function classifyEspnId(value) {
    if (value === null || value === undefined) {
      return { status: 'missing', espnId: '', reason: 'missing' };
    }
    if (typeof value === 'boolean') {
      return { status: 'invalid', espnId: '', reason: 'boolean' };
    }
    if (typeof value === 'number') {
      if (Number.isNaN(value)) return { status: 'invalid', espnId: '', reason: 'not_a_number' };
      if (!Number.isFinite(value)) return { status: 'invalid', espnId: '', reason: 'not_finite' };
      if (value === 0) return { status: 'invalid', espnId: '', reason: 'zero' };
      if (value < 0) return { status: 'invalid', espnId: '', reason: 'negative' };
      if (!Number.isInteger(value)) return { status: 'invalid', espnId: '', reason: 'decimal' };
      if (!Number.isSafeInteger(value))
        return { status: 'invalid', espnId: '', reason: 'out_of_safe_range' };
      return { status: 'ok', espnId: String(value), reason: '' };
    }
    if (typeof value === 'string') {
      if (!value.trim()) {
        return { status: 'missing', espnId: '', reason: 'blank' };
      }
      if (value !== value.trim()) {
        return { status: 'invalid', espnId: '', reason: 'surrounding_whitespace' };
      }
      if (/^[+-]/.test(value)) return { status: 'invalid', espnId: '', reason: 'sign_prefix' };
      if (/^\d+[eE][+-]?\d+$/.test(value))
        return { status: 'invalid', espnId: '', reason: 'scientific_notation' };
      if (/^\d*\.\d+$|^\d+\.\d*$/.test(value))
        return { status: 'invalid', espnId: '', reason: 'decimal' };
      if (!/^\d+$/.test(value)) return { status: 'invalid', espnId: '', reason: 'non_decimal' };
      const numeric = Number(value);
      if (numeric === 0) return { status: 'invalid', espnId: '', reason: 'zero' };
      if (!Number.isFinite(numeric) || !Number.isSafeInteger(numeric)) {
        return { status: 'invalid', espnId: '', reason: 'out_of_safe_range' };
      }
      return { status: 'ok', espnId: String(numeric), reason: '' };
    }
    return { status: 'invalid', espnId: '', reason: 'unsupported_type' };
  }

  function classifySourceId(value, record) {
    if (isTeamEntityRecord(record)) {
      return { status: 'team_entity', espnId: '', reason: 'explicit_team_marker' };
    }
    return classifyEspnId(value);
  }

  function normalizeName(value) {
    return String(value ?? '')
      .normalize('NFKD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .replace(/[’'`.]/g, '')
      .replace(/[^\p{L}\p{N}]+/gu, ' ')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function normalizeTeam(value) {
    return String(value ?? '')
      .trim()
      .toUpperCase();
  }

  function stripSuffixTokens(tokens) {
    const out = tokens.slice();
    while (out.length > 1 && GENERATIONAL_SUFFIXES.has(out[out.length - 1])) out.pop();
    return out;
  }

  function nameCompareKind(sourceName, atlasName) {
    const source = normalizeName(sourceName);
    const atlas = normalizeName(atlasName);
    if (!source || !atlas) return 'missing';
    if (source === atlas) return 'same';
    const sourceTokens = stripSuffixTokens(source.split(' '));
    const atlasTokens = stripSuffixTokens(atlas.split(' '));
    if (sourceTokens.join(' ') === atlasTokens.join(' ')) return 'variant';
    if (sourceTokens.length === atlasTokens.length) {
      const compatible = sourceTokens.every((token, index) => {
        const other = atlasTokens[index];
        if (token === other) return true;
        return (
          Math.min(token.length, other.length) >= 3 &&
          (token.startsWith(other) || other.startsWith(token))
        );
      });
      if (compatible) return 'variant';
    }
    return 'mismatch';
  }

  function teamCompareKind(sourceTeam, atlasTeam) {
    const source = normalizeTeam(sourceTeam);
    const atlas = normalizeTeam(atlasTeam);
    if (!source || !atlas) return 'missing';
    if (source === atlas) return 'same';
    if (SOURCE_TEAM_ALIASES[source] === atlas || SOURCE_TEAM_ALIASES[atlas] === source) {
      return 'alias';
    }
    return 'changed';
  }

  function publicIdentity(identity) {
    if (!identity) return null;
    return {
      atlasId: identity.atlasId,
      espnId: identity.espnId || null,
      espnStatus: identity.espnStatus,
      name: identity.name,
      team: identity.team,
      pos: identity.pos,
      rawPos: identity.rawPos,
      conflict: identity.conflict,
      conflictReasons: identity.conflictReasons.slice(),
      duplicateRowCount: identity.duplicateRowCount,
    };
  }

  function normalizeRowInfo(raw, index) {
    const teamEntity = isTeamEntityRecord(raw);
    const espnClass = teamEntity
      ? { status: 'team_entity', espnId: '', reason: 'explicit_team_marker' }
      : classifyEspnId(raw.espnId);
    return {
      index,
      raw,
      teamEntity,
      espnClass,
      name: String(raw.name ?? '').trim(),
      team: String(raw.team ?? '').trim(),
      pos: String(raw.pos ?? '').trim(),
      rawPos: String(raw.rawPos ?? '').trim(),
    };
  }

  function rowSignature(info) {
    return JSON.stringify([
      info.espnClass.status,
      info.espnClass.espnId,
      info.name,
      info.team,
      info.pos,
      info.rawPos,
    ]);
  }

  function buildIdentityIndex(roster) {
    const list = Array.isArray(roster) ? roster : [];
    const grouped = new Map();
    let missingAtlasIdCount = 0;
    const missingAtlasRows = [];
    list.forEach((item, index) => {
      const raw = item && typeof item === 'object' ? item : {};
      const atlasId = normalizeAtlasId(raw.id);
      if (!atlasId) {
        missingAtlasIdCount += 1;
        missingAtlasRows.push(index);
        return;
      }
      if (!grouped.has(atlasId)) grouped.set(atlasId, []);
      grouped.get(atlasId).push(index);
    });

    const byAtlasId = new Map();
    const espnBuckets = new Map();
    const diagnostics = {
      totalRows: list.length,
      missingAtlasIdRows: missingAtlasIdCount,
      missingAtlasRowIndexes: missingAtlasRows,
      duplicateAtlasGroups: [],
      conflicts: [],
      sameNameGroups: [],
    };
    const atlasIds = [...grouped.keys()].sort();

    for (const atlasId of atlasIds) {
      const infos = grouped
        .get(atlasId)
        .map((index) => normalizeRowInfo(list[index] || {}, index))
        .sort((a, b) => {
          const sa = rowSignature(a);
          const sb = rowSignature(b);
          return sa < sb ? -1 : sa > sb ? 1 : 0;
        });
      const primary = infos[0];
      const duplicateRowCount = infos.length;
      if (duplicateRowCount > 1) {
        diagnostics.duplicateAtlasGroups.push({
          atlasId,
          rowCount: duplicateRowCount,
          extraRowCount: duplicateRowCount - 1,
          sourceIndexes: infos.map((info) => info.index).sort((a, b) => a - b),
        });
      }
      const signatures = new Set(infos.map(rowSignature));
      const teamEntity = primary.teamEntity;
      const validEspnIds = [
        ...new Set(
          infos
            .filter((info) => !info.teamEntity && info.espnClass.status === 'ok')
            .map((info) => info.espnClass.espnId)
        ),
      ].sort();
      const invalidReasons = [
        ...new Set(
          infos
            .filter((info) => info.espnClass.status === 'invalid')
            .map((info) => info.espnClass.reason)
        ),
      ].sort();
      const hasMissingEspn = infos.some((info) => info.espnClass.status === 'missing');
      const conflictReasons = [];
      if (teamEntity) {
        if (!infos.every((info) => info.teamEntity)) conflictReasons.push('mixed_team_entity_rows');
      } else {
        if (validEspnIds.length > 1) conflictReasons.push('atlas_id_multiple_espn_ids');
        if (signatures.size > 1) conflictReasons.push('duplicate_atlas_id_rows_disagree');
        if (validEspnIds.length && (invalidReasons.length || hasMissingEspn)) {
          const extra = 'atlas_id_espn_presence_disagrees';
          if (!conflictReasons.includes(extra)) conflictReasons.push(extra);
        }
      }
      let espnStatus = 'missing';
      let espnId = '';
      if (teamEntity) espnStatus = 'team_entity';
      else if (validEspnIds.length > 1) espnStatus = 'conflict';
      else if (validEspnIds.length === 1) {
        espnStatus = conflictReasons.length ? 'conflict' : 'ok';
        espnId = validEspnIds[0];
      } else if (invalidReasons.length) espnStatus = 'invalid';
      const conflict = conflictReasons.length > 0;
      const identity = {
        atlasId,
        name: primary.name,
        team: primary.team,
        pos: primary.pos,
        rawPos: primary.rawPos,
        espnId,
        espnIds: validEspnIds,
        espnStatus,
        conflict,
        conflictReasons,
        duplicateRowCount,
        sourceIndexes: infos.map((info) => info.index).sort((a, b) => a - b),
        teamEntity,
      };
      byAtlasId.set(atlasId, identity);
      if (!teamEntity) {
        for (const id of validEspnIds) {
          if (!espnBuckets.has(id)) espnBuckets.set(id, new Set());
          espnBuckets.get(id).add(atlasId);
        }
      }
      if (conflict) {
        diagnostics.conflicts.push({
          type: 'atlas_id',
          atlasId,
          reasons: conflictReasons.slice(),
          espnIds: validEspnIds.slice(),
        });
      }
    }

    const byEspnId = new Map();
    for (const espnId of [...espnBuckets.keys()].sort()) {
      const atlasIdsForEspn = [...espnBuckets.get(espnId)].sort();
      const identities = atlasIdsForEspn.map((id) => byAtlasId.get(id));
      if (atlasIdsForEspn.length > 1) {
        for (const identity of identities) {
          if (!identity.conflictReasons.includes('espn_id_multiple_atlas_ids')) {
            identity.conflictReasons.push('espn_id_multiple_atlas_ids');
          }
          identity.conflict = true;
          identity.espnStatus = 'conflict';
          diagnostics.conflicts.push({
            type: 'espn_id',
            espnId,
            atlasIds: atlasIdsForEspn.slice(),
            reasons: ['espn_id_multiple_atlas_ids'],
          });
        }
      }
      const isConflict = identities.some((identity) => identity.conflict);
      if (isConflict) {
        for (const identity of identities) {
          identity.conflict = true;
          if (identity.espnStatus !== 'team_entity') identity.espnStatus = 'conflict';
        }
        byEspnId.set(espnId, {
          status: 'conflict',
          espnId,
          atlasIds: atlasIdsForEspn,
          candidates: identities.map(publicIdentity),
        });
      } else {
        byEspnId.set(espnId, {
          status: 'resolved',
          espnId,
          atlasId: atlasIdsForEspn[0],
          atlasIds: atlasIdsForEspn,
        });
      }
    }

    const nameWordIndex = new Map();
    const sameNameBuckets = new Map();
    for (const atlasId of atlasIds) {
      const identity = byAtlasId.get(atlasId);
      const normalizedName = normalizeName(identity.name);
      if (!normalizedName) continue;
      if (!sameNameBuckets.has(normalizedName)) sameNameBuckets.set(normalizedName, []);
      sameNameBuckets.get(normalizedName).push(atlasId);
      for (const word of normalizedName.split(' ')) {
        if (!nameWordIndex.has(word)) nameWordIndex.set(word, new Set());
        nameWordIndex.get(word).add(atlasId);
      }
    }
    for (const [normalizedName, ids] of [...sameNameBuckets.entries()].sort((a, b) =>
      a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0
    )) {
      if (ids.length > 1) {
        diagnostics.sameNameGroups.push({
          normalizedName,
          atlasIds: ids.slice().sort(),
        });
      }
    }

    let uniqueEspnIdCount = 0;
    let missingEspnIdCount = 0;
    let invalidEspnIdCount = 0;
    let teamEntityCount = 0;
    for (const identity of byAtlasId.values()) {
      if (identity.teamEntity) teamEntityCount += 1;
      else if (identity.espnStatus === 'missing') missingEspnIdCount += 1;
      else if (identity.espnStatus === 'invalid') invalidEspnIdCount += 1;
    }
    for (const bucket of byEspnId.values()) {
      if (bucket.atlasIds.length) uniqueEspnIdCount += 1;
    }

    const conflicts = diagnostics.conflicts.slice().sort((a, b) => {
      const ka = `${a.type}|${a.atlasId || a.espnId || ''}|${(a.reasons || []).join(',')}`;
      const kb = `${b.type}|${b.atlasId || b.espnId || ''}|${(b.reasons || []).join(',')}`;
      return ka < kb ? -1 : ka > kb ? 1 : 0;
    });
    diagnostics.conflicts = conflicts;
    diagnostics.uniqueAtlasIdCount = byAtlasId.size;
    diagnostics.uniqueEspnIdCount = uniqueEspnIdCount;
    diagnostics.missingEspnIdCount = missingEspnIdCount;
    diagnostics.invalidEspnIdCount = invalidEspnIdCount;
    diagnostics.teamEntityCount = teamEntityCount;
    diagnostics.duplicateAtlasGroupCount = diagnostics.duplicateAtlasGroups.length;
    diagnostics.duplicateAtlasExtraRowCount = diagnostics.duplicateAtlasGroups.reduce(
      (sum, group) => sum + group.extraRowCount,
      0
    );
    diagnostics.conflictCount = diagnostics.conflicts.length;
    diagnostics.sameNameGroupCount = diagnostics.sameNameGroups.length;

    return {
      schema: SCHEMA,
      totalRows: list.length,
      byAtlasId,
      byEspnId,
      nameWordIndex,
      nameWords: [...nameWordIndex.keys()].sort(),
      diagnostics,
      resolveAtlasId(id) {
        return resolveAtlasId(this, id);
      },
      resolveEspnId(value, opts) {
        return resolveEspnId(this, value, opts);
      },
      findNameCandidates(query) {
        return findNameCandidates(this, query);
      },
    };
  }

  function getIdentityIndex(roster) {
    if (!Array.isArray(roster)) return buildIdentityIndex(roster);
    const cached = rosterCache.get(roster);
    if (cached) return cached;
    const built = buildIdentityIndex(roster);
    rosterCache.set(roster, built);
    return built;
  }

  function resolveAtlasId(index, id) {
    const atlasId = normalizeAtlasId(id);
    const emptyResult = {
      status: 'invalid',
      atlasId: '',
      espnId: null,
      conflict: false,
      conflictReasons: [],
      identity: null,
    };
    if (!atlasId) return emptyResult;
    const identity = index?.byAtlasId?.get?.(atlasId);
    if (!identity) {
      return {
        status: 'not_found',
        atlasId,
        espnId: null,
        conflict: false,
        conflictReasons: [],
        identity: null,
      };
    }
    return {
      status: identity.conflict ? 'conflict' : 'resolved',
      atlasId: identity.atlasId,
      espnId: identity.espnId || null,
      espnStatus: identity.espnStatus,
      conflict: identity.conflict,
      conflictReasons: identity.conflictReasons.slice(),
      identity: publicIdentity(identity),
    };
  }

  function reviewFlags(identity, opts = {}) {
    const flags = [];
    const teamProvided = opts.team !== undefined && opts.team !== null && opts.team !== '';
    const nameProvided = opts.name !== undefined && opts.name !== null && opts.name !== '';
    let sourceTeam = null;
    let teamKind = null;
    if (teamProvided) {
      sourceTeam = normalizeTeam(opts.team);
      teamKind = teamCompareKind(sourceTeam, identity.team);
      if (teamKind === 'alias') flags.push('teamCodeAlias');
      else if (teamKind === 'changed') flags.push('teamChanged');
    }
    let nameKind = 'missing';
    if (nameProvided) {
      nameKind = nameCompareKind(opts.name, identity.name);
      if (nameKind === 'mismatch') flags.push('nameMismatch');
    }
    return { flags, sourceTeam, teamKind, nameKind };
  }

  function resolveEspnId(index, value, opts = {}) {
    const record = opts && typeof opts === 'object' ? opts.record || null : null;
    const espnClass = classifySourceId(value, record);
    if (espnClass.status === 'team_entity') {
      return {
        status: 'team_entity',
        espnId: null,
        atlasId: null,
        conflict: false,
        reason: espnClass.reason,
        candidates: [],
        identity: null,
        flags: [],
      };
    }
    if (espnClass.status === 'missing' || espnClass.status === 'invalid') {
      return {
        status: espnClass.status,
        espnId: null,
        atlasId: null,
        conflict: false,
        reason: espnClass.reason,
        candidates: [],
        identity: null,
        flags: [],
      };
    }
    const espnId = espnClass.espnId;
    const bucket = index?.byEspnId?.get?.(espnId);
    if (!bucket) {
      return {
        status: 'not_found',
        espnId,
        atlasId: null,
        conflict: false,
        candidates: [],
        identity: null,
        flags: [],
      };
    }
    if (bucket.status === 'conflict') {
      return {
        status: 'conflict',
        espnId,
        atlasId: null,
        conflict: true,
        candidates: bucket.candidates.map((candidate) =>
          candidate
            ? {
                ...candidate,
                conflictReasons: candidate.conflictReasons.slice(),
              }
            : null
        ),
        identity: null,
        flags: [],
      };
    }
    const identity = index.byAtlasId?.get?.(bucket.atlasId);
    if (!identity || identity.conflict) {
      const candidates = (bucket.atlasIds || [])
        .map((id) => publicIdentity(index.byAtlasId.get(id)))
        .filter(Boolean);
      return {
        status: 'conflict',
        espnId,
        atlasId: null,
        conflict: true,
        candidates,
        identity: null,
        flags: [],
      };
    }
    const context = { ...opts };
    if (record) {
      if (context.team === undefined) context.team = record.nflTeam ?? record.team ?? null;
      if (context.name === undefined) context.name = record.name ?? null;
    }
    const review = reviewFlags(identity, context);
    return {
      status: 'resolved',
      espnId,
      atlasId: identity.atlasId,
      conflict: false,
      identity: publicIdentity(identity),
      flags: review.flags,
      needsReview: review.flags.includes('teamChanged') || review.flags.includes('nameMismatch'),
      sourceTeam: review.sourceTeam,
      teamCompare: review.teamKind,
      nameCompare: review.nameKind,
    };
  }

  function findNameCandidates(index, query) {
    if (!index || !Array.isArray(index.nameWords)) return [];
    const tokens = normalizeName(query).split(' ').filter(Boolean);
    if (!tokens.length) return [];
    let matchedIds = null;
    for (const token of tokens) {
      const ids = new Set();
      for (const word of index.nameWords) {
        if (word.startsWith(token) || (token.length >= 3 && word.includes(token))) {
          for (const atlasId of index.nameWordIndex.get(word) || []) ids.add(atlasId);
        }
      }
      if (!ids.size) return [];
      if (!matchedIds) matchedIds = ids;
      else matchedIds = new Set([...matchedIds].filter((id) => ids.has(id)));
      if (!matchedIds.size) return [];
    }
    return [...matchedIds]
      .sort()
      .map((atlasId) => publicIdentity(index.byAtlasId.get(atlasId)))
      .filter(Boolean);
  }

  const api = {
    SCHEMA,
    SOURCE_TEAM_ALIASES,
    normalizeAtlasId,
    normalizeName,
    normalizeTeam,
    teamCompareKind,
    nameCompareKind,
    isTeamEntityRecord,
    classifyEspnId,
    classifySourceId,
    buildIdentityIndex,
    getIdentityIndex,
    resolveAtlasId,
    resolveEspnId,
    findNameCandidates,
  };
  root.JFFLAtlasCenterIdentity = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
