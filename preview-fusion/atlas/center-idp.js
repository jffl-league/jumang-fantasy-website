/* JFFL Player Data Center · WB-03B IDP / multi-position eligibility / DST team-entity helpers. */
(function (root) {
  'use strict';

  const identity =
    root.JFFLAtlasCenterIdentity ||
    (typeof require === 'function' ? require('./center-identity.js') : null);

  const SCHEMA = 'wb03-position-map-1';
  const SLOT_MAP = Object.freeze({
    0: 'QB',
    2: 'RB',
    3: 'RB/WR',
    4: 'WR',
    5: 'WR/TE',
    6: 'TE',
    7: 'OP',
    8: 'DT',
    9: 'DE',
    10: 'LB',
    11: 'DL',
    12: 'CB',
    13: 'S',
    14: 'DB',
    15: 'DP',
    16: 'D/ST',
    17: 'K',
    20: 'BE',
    21: 'IR',
    23: 'FLEX',
  });
  const POSITION_SLOTS = Object.freeze({
    0: 'QB',
    2: 'RB',
    4: 'WR',
    6: 'TE',
    8: 'DT',
    9: 'DE',
    10: 'LB',
    11: 'DL',
    12: 'CB',
    13: 'S',
    14: 'DB',
    16: 'D/ST',
    17: 'K',
  });
  const LINEUP_ONLY_SLOTS = Object.freeze({
    3: 'RB/WR',
    5: 'WR/TE',
    7: 'OP',
    15: 'DP',
    23: 'FLEX',
  });
  const NON_POSITION_SLOTS = Object.freeze({ 20: 'BE', 21: 'IR' });
  const DETAIL_TO_GROUP = Object.freeze({
    QB: 'QB',
    RB: 'RB',
    WR: 'WR',
    TE: 'TE',
    DT: 'DL',
    DE: 'DL',
    DL: 'DL',
    LB: 'LB',
    CB: 'DB',
    S: 'DB',
    DB: 'DB',
    K: 'K',
    'D/ST': 'D/ST',
  });
  const ELIGIBILITY_CODES = Object.freeze([
    'QB',
    'RB',
    'WR',
    'TE',
    'DT',
    'DE',
    'DL',
    'LB',
    'CB',
    'S',
    'DB',
    'K',
    'D/ST',
  ]);
  const PRO_TEAM = Object.freeze({
    1: 'ATL',
    2: 'BUF',
    3: 'CHI',
    4: 'CIN',
    5: 'CLE',
    6: 'DAL',
    7: 'DEN',
    8: 'DET',
    9: 'GB',
    10: 'TEN',
    11: 'IND',
    12: 'KC',
    13: 'LV',
    14: 'LAR',
    15: 'MIA',
    16: 'MIN',
    17: 'NE',
    18: 'NO',
    19: 'NYG',
    20: 'NYJ',
    21: 'PHI',
    22: 'ARI',
    23: 'PIT',
    24: 'LAC',
    25: 'SF',
    26: 'SEA',
    27: 'TB',
    28: 'WSH',
    29: 'CAR',
    30: 'JAX',
    33: 'BAL',
    34: 'HOU',
  });
  const NFL_TEAM_CODES = new Set(Object.values(PRO_TEAM));
  const TEAM_CODE_ALIASES = Object.freeze({
    LA: 'LAR',
    WAS: 'WSH',
    LVR: 'LV',
    ARZ: 'ARI',
    HST: 'HOU',
    CLV: 'CLE',
    JAC: 'JAX',
  });
  const GSIS_PATTERN = /^00-\d{7}$/;
  const NEGATIVE_INT_PATTERN = /^-\d+$/;

  function toSlotInt(value) {
    if (typeof value === 'boolean' || value === null || value === undefined) return null;
    if (typeof value === 'number') return Number.isInteger(value) ? value : null;
    if (typeof value === 'string' && /^\d+$/.test(value.trim())) return Number(value.trim());
    return null;
  }

  function annotateEligibility(eligibleSlots) {
    const rawInput = Array.isArray(eligibleSlots)
      ? eligibleSlots
      : typeof eligibleSlots === 'string' && eligibleSlots.trim()
        ? eligibleSlots.split(',').map((item) => item.trim())
        : [];
    const positions = new Set();
    const groups = new Set();
    const lineupOnlySlots = new Set();
    const nonPositionSlots = new Set();
    const unknownSlots = new Set();
    let teamEntitySlot = false;
    const raw = [];
    for (const item of rawInput) {
      const slot = toSlotInt(item);
      if (slot === null) {
        unknownSlots.add(String(item));
        raw.push(item);
        continue;
      }
      raw.push(slot);
      if (slot === 16) {
        teamEntitySlot = true;
        groups.add('D/ST');
        continue;
      }
      if (POSITION_SLOTS[slot]) {
        positions.add(POSITION_SLOTS[slot]);
        groups.add(DETAIL_TO_GROUP[POSITION_SLOTS[slot]] || POSITION_SLOTS[slot]);
        continue;
      }
      if (LINEUP_ONLY_SLOTS[slot]) {
        lineupOnlySlots.add(LINEUP_ONLY_SLOTS[slot]);
        continue;
      }
      if (NON_POSITION_SLOTS[slot]) {
        nonPositionSlots.add(NON_POSITION_SLOTS[slot]);
        continue;
      }
      unknownSlots.add(String(slot));
    }
    return {
      raw,
      positions: [...positions].sort(),
      positionGroups: [...groups].sort(),
      teamEntitySlot,
      lineupOnlySlots: [...lineupOnlySlots].sort(),
      nonPositionSlots: [...nonPositionSlots].sort(),
      unknownSlots: [...unknownSlots].sort(),
      unknownCount: unknownSlots.size,
      multiPosition: positions.size > 1,
    };
  }

  function normalizeEligibilityCodes(value) {
    const list = Array.isArray(value)
      ? value
      : value === null || value === undefined
        ? []
        : String(value)
            .split(',')
            .map((item) => item.trim());
    const chosen = new Set();
    for (const item of list) {
      const code = String(item || '')
        .trim()
        .toUpperCase();
      if (ELIGIBILITY_CODES.includes(code)) chosen.add(code);
    }
    return ELIGIBILITY_CODES.filter((code) => chosen.has(code)).sort();
  }

  function slugScope(scope) {
    if (!scope || typeof scope !== 'object') return null;
    const league = String(scope.league || '').trim();
    const season = scope.season === null || scope.season === undefined ? '' : String(scope.season);
    const observedAt = String(scope.observedAt || '').trim();
    if (!league || !season || !observedAt) return null;
    return `${league}|${season}|${observedAt}`;
  }

  function filterByEligibility(rows, selectedPositions, eligibilityScope) {
    const chosen = normalizeEligibilityCodes(selectedPositions);
    const wantedScope = slugScope(eligibilityScope);
    const list = Array.isArray(rows) ? rows : [];
    if (!chosen.length || !wantedScope) return list.slice();
    const seen = new Set();
    const out = [];
    for (const row of list) {
      if (!row || typeof row !== 'object') continue;
      const eligibility = row.eligibility;
      if (!eligibility || eligibility.complete !== true) continue;
      if (slugScope(eligibility.scope) !== wantedScope) continue;
      const positions = Array.isArray(eligibility.positions)
        ? eligibility.positions.map((item) => String(item || '').toUpperCase())
        : [];
      if (!positions.some((pos) => chosen.includes(pos))) continue;
      const key = String(row.id ?? '');
      if (key && seen.has(key)) continue;
      if (key) seen.add(key);
      out.push(row);
    }
    return out;
  }

  function canonicalTeamCode(value) {
    const code = String(value ?? '')
      .trim()
      .toUpperCase();
    if (!code) return '';
    if (NFL_TEAM_CODES.has(code)) return code;
    return TEAM_CODE_ALIASES[code] || '';
  }

  function teamCodeFromProTeamId(value) {
    if (typeof value === 'boolean' || value === null || value === undefined) return '';
    const numeric = Number(value);
    return Number.isInteger(numeric) ? PRO_TEAM[numeric] || '' : '';
  }

  function negativeTeamId(value) {
    if (typeof value === 'boolean' || value === null || value === undefined) return null;
    if (typeof value === 'number') return Number.isInteger(value) && value < 0 ? value : null;
    if (typeof value === 'string' && NEGATIVE_INT_PATTERN.test(value.trim())) {
      return Number(value.trim());
    }
    return null;
  }

  function resolveTeamEntity(record) {
    const raw = record && typeof record === 'object' ? record : {};
    if (!identity || !identity.isTeamEntityRecord(raw)) {
      return {
        entityType: 'not_team_entity',
        isDst: false,
        playerKey: '',
        teamCode: '',
        originalEspnId: null,
        status: 'not_team_entity',
        reason: '',
      };
    }
    let teamRaw = '';
    for (const key of ['nflTeam', 'team', 'proTeam']) {
      if (raw[key] !== undefined && raw[key] !== null && raw[key] !== '') {
        teamRaw = String(raw[key]);
        break;
      }
    }
    if (!teamRaw) teamRaw = teamCodeFromProTeamId(raw.proTeamId);
    const teamCode = canonicalTeamCode(teamRaw);
    const negativeId = negativeTeamId(raw.id);
    if (negativeId === null) {
      return {
        entityType: 'team_entity',
        isDst: true,
        playerKey: '',
        teamCode,
        originalEspnId: raw.id === undefined ? null : raw.id,
        status: 'pending_review',
        reason: 'team_id_not_negative_integer',
      };
    }
    if (!teamCode) {
      return {
        entityType: 'team_entity',
        isDst: true,
        playerKey: '',
        teamCode: '',
        originalEspnId: negativeId,
        status: 'pending_review',
        reason: 'unknown_or_missing_team_code',
      };
    }
    return {
      entityType: 'team_entity',
      isDst: true,
      playerKey: `DST:${teamCode}`,
      teamCode,
      originalEspnId: negativeId,
      status: 'ok',
      reason: '',
    };
  }

  function derivePersonalKey(gsisId, espnId) {
    const gsis =
      typeof gsisId === 'string' && GSIS_PATTERN.test(gsisId.trim()) ? gsisId.trim() : '';
    const espnClass = identity
      ? identity.classifyEspnId(espnId)
      : { status: 'invalid', espnId: '', reason: 'identity_module_unavailable' };
    const espnOk = espnClass.status === 'ok';
    if (gsis) {
      return {
        status: 'ok',
        keyKind: 'gsis',
        playerKey: gsis,
        gsisId: gsis,
        espnId: espnOk ? espnClass.espnId : '',
        aliases: espnOk ? [`espn:${espnClass.espnId}`] : [],
        reason: '',
      };
    }
    if (espnOk) {
      return {
        status: 'ok',
        keyKind: 'espn',
        playerKey: `espn:${espnClass.espnId}`,
        gsisId: '',
        espnId: espnClass.espnId,
        aliases: [],
        reason: 'gsis_missing',
      };
    }
    const reasons = [];
    reasons.push(gsisId && String(gsisId).trim() ? 'gsis_invalid_format' : 'gsis_missing');
    reasons.push(`espn_${espnClass.status}:${espnClass.reason}`);
    return {
      status: 'pending',
      keyKind: 'pending',
      playerKey: '',
      gsisId: '',
      espnId: '',
      aliases: [],
      reason: reasons.join(';'),
    };
  }

  function entityStatus(row) {
    if (!row || typeof row !== 'object') return 'atlas';
    if (row.status === 'team_entity' || row.status === 'base_only' || row.status === 'atlas') {
      return row.status;
    }
    if (row.entityType === 'team_entity' || row.isTeamEntity === true) return 'team_entity';
    if (row.hasAtlas === false) return 'base_only';
    return 'atlas';
  }

  function canDeepLink(row) {
    return entityStatus(row) === 'atlas';
  }

  const api = {
    SCHEMA,
    SLOT_MAP,
    POSITION_SLOTS,
    LINEUP_ONLY_SLOTS,
    NON_POSITION_SLOTS,
    ELIGIBILITY_CODES,
    PRO_TEAM,
    annotateEligibility,
    normalizeEligibilityCodes,
    filterByEligibility,
    canonicalTeamCode,
    resolveTeamEntity,
    derivePersonalKey,
    entityStatus,
    canDeepLink,
  };
  root.JFFLAtlasCenterIdp = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
