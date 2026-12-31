import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '../..');

globalThis.JFFLUtils = {
  esc: (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    ),
  fixed: (n) => (typeof n === 'number' && Number.isFinite(n) ? Number(n).toFixed(2) : '—'),
  debounce: (fn) => fn,
  images: () => {},
};
globalThis.JFFLAtlasScoring = require('../../preview-fusion/atlas/scoring.js');
globalThis.JFFLAtlasCenterIdentity = require('../../preview-fusion/atlas/center-identity.js');
globalThis.JFFLAtlasCenterIdp = require('../../preview-fusion/atlas/center-idp.js');

const Identity = globalThis.JFFLAtlasCenterIdentity;
const Idp = globalThis.JFFLAtlasCenterIdp;
const Center = require('../../preview-fusion/atlas/center-list.js');

const vectors = JSON.parse(
  fs.readFileSync(path.join(REPO_ROOT, 'tests', 'fixtures', 'wb03_shared_vectors.json'), 'utf8')
);
const atlasIndex = JSON.parse(
  fs.readFileSync(
    path.join(REPO_ROOT, 'preview-fusion', 'atlas', 'data', 'atlas-index.json'),
    'utf8'
  )
);

function pick(source, keys) {
  return Object.fromEntries(keys.map((key) => [key, source[key]]));
}

test('03-08 shared vectors: ESPN id / team entity / team alias / name compare match Python contract', () => {
  for (const item of vectors.classifyEspnId) {
    assert.deepEqual(Identity.classifyEspnId(item.input), item.expected, item.label);
  }
  for (const item of vectors.classifySourceId) {
    assert.deepEqual(Identity.classifySourceId(item.input, item.record), item.expected, item.label);
  }
  for (const item of vectors.teamCompare) {
    assert.equal(Identity.teamCompareKind(item.source, item.atlas), item.expected, item.label);
  }
  for (const item of vectors.nameCompare) {
    assert.equal(Identity.nameCompareKind(item.source, item.atlas), item.expected, item.label);
  }
});

test('03-08 shared vectors: identity index conflicts, same names and resolution', () => {
  const index = Identity.buildIdentityIndex(vectors.identityIndex.roster);
  // 同一冲突 espn_id 会为两个 atlasId 各记录一条诊断（与 Python 侧一致）
  assert.equal(index.diagnostics.conflictCount, 2);
  assert.equal(index.diagnostics.sameNameGroupCount, 3);
  for (const item of vectors.identityIndex.cases) {
    if (item.method === 'resolveEspnId') {
      const result = Identity.resolveEspnId(
        index,
        item.input,
        item.record ? { record: item.record } : {}
      );
      assert.equal(result.status, item.expected.status, item.label);
      if (item.expected.atlasId) assert.equal(result.atlasId, item.expected.atlasId, item.label);
      if (item.expected.candidateAtlasIds) {
        assert.deepEqual(
          (result.candidates || []).map((c) => c.atlasId).sort(),
          item.expected.candidateAtlasIds,
          item.label
        );
      }
    } else if (item.method === 'findNameCandidates') {
      assert.deepEqual(
        Identity.findNameCandidates(index, item.input).map((c) => c.atlasId),
        item.expected.atlasIds,
        item.label
      );
    } else if (item.method === 'resolveAtlasId') {
      const result = Identity.resolveAtlasId(index, item.input);
      assert.equal(result.status, item.expected.status, item.label);
      if (item.expected.espnId) assert.equal(result.espnId, item.expected.espnId, item.label);
    }
  }
});

test('03-08 JS identity keeps team_entity classification; backend DST key is separately derived', () => {
  for (const item of vectors.teamEntity) {
    const record = item.record;
    const classification = Identity.classifySourceId(record.id, record);
    const resolved = Idp.resolveTeamEntity(record);
    const expected = item.expected;
    assert.equal(resolved.entityType, expected.entityType, item.label);
    assert.equal(resolved.isDst, expected.isDst, item.label);
    assert.equal(resolved.status, expected.status, item.label);
    assert.equal(resolved.playerKey, expected.playerKey, item.label);
    if (expected.teamCode !== undefined)
      assert.equal(resolved.teamCode, expected.teamCode, item.label);
    if (expected.originalEspnId !== undefined) {
      assert.equal(resolved.originalEspnId, expected.originalEspnId, item.label);
    }
    if (expected.reason) assert.equal(resolved.reason, expected.reason, item.label);
    if (expected.entityType === 'team_entity') {
      assert.equal(classification.status, 'team_entity', item.label);
    } else {
      assert.equal(classification.status, 'invalid', item.label);
      assert.equal(classification.reason, 'negative', item.label);
    }
  }
});

test('03-08 shared vectors: personal key GSIS priority / ESPN fallback / pending', () => {
  for (const item of vectors.personalKey) {
    const resolved = Idp.derivePersonalKey(item.gsisId, item.espnId);
    assert.deepEqual(
      pick(resolved, ['status', 'keyKind', 'playerKey', 'aliases']),
      item.expected,
      item.label
    );
  }
});

test('03B shared vectors: slot classification separates direct position, lineup-only, non-position and unknown', () => {
  for (const item of vectors.slotClassification) {
    const result = Idp.annotateEligibility(item.slots);
    assert.deepEqual(
      pick(result, [
        'positions',
        'positionGroups',
        'teamEntitySlot',
        'lineupOnlySlots',
        'nonPositionSlots',
        'unknownSlots',
        'unknownCount',
        'multiPosition',
      ]),
      item.expected,
      item.label
    );
  }
});

test('03-06 eligibility filter: DE/LB multi-select union returns one row per player without cross-league mixing', () => {
  const fixture = vectors.eligibilityFilter;
  for (const item of fixture.cases) {
    const filtered = Idp.filterByEligibility(fixture.rows, item.selected, fixture.scope);
    assert.deepEqual(
      filtered.map((row) => row.id),
      item.expectedIds,
      JSON.stringify(item.selected)
    );
  }
  assert.deepEqual(
    Idp.filterByEligibility(fixture.rows, ['DE'], null).map((row) => row.id),
    fixture.rows.map((row) => row.id)
  );
  const centerFiltered = Center.filterCenterRows(
    fixture.rows.map((row) => ({ ...row, pos: 'DL', team: 'MIN', searchWords: [] })),
    { eligibility: ['DE', 'LB'], positions: [], team: 'ALL', subPos: 'ALL', query: '' },
    { league: 'elite', eligibilityScope: fixture.scope }
  );
  assert.deepEqual(
    centerFiltered.map((row) => row.id),
    ['syn-1', 'syn-2']
  );
  const noScope = Center.filterCenterRows(
    fixture.rows.map((row) => ({ ...row, pos: 'DL', team: 'MIN', searchWords: [] })),
    { eligibility: ['DE'], positions: [], team: 'ALL', subPos: 'ALL', query: '' },
    { league: 'elite' }
  );
  assert.equal(noScope.length, fixture.rows.length);
});

test('03-06 two Byron Young players remain separately locatable; same name different ids never deduped', () => {
  const byron = atlasIndex.roster.filter((row) => row.name === 'Byron Young');
  assert.equal(byron.length, 2);
  assert.notEqual(byron[0].id, byron[1].id);
  const index = Identity.buildIdentityIndex(atlasIndex.roster);
  const resolved = byron.map((row) => Identity.resolveEspnId(index, row.espnId));
  assert.deepEqual(
    resolved.map((item) => item.status),
    ['resolved', 'resolved']
  );
  assert.deepEqual(resolved.map((item) => item.atlasId).sort(), byron.map((row) => row.id).sort());
  assert.deepEqual(
    Identity.findNameCandidates(index, 'Byron Young')
      .map((item) => item.atlasId)
      .sort(),
    byron.map((row) => row.id).sort()
  );

  const rows = Center.buildCenterRows(
    [
      {
        id: byron[0].id,
        name: 'Byron Young',
        pos: byron[0].pos,
        rawPos: byron[0].rawPos,
        team: byron[0].team,
        hasAtlas: true,
      },
      {
        id: byron[1].id,
        name: 'Byron Young',
        pos: byron[1].pos,
        rawPos: byron[1].rawPos,
        team: byron[1].team,
        hasAtlas: true,
      },
    ],
    { league: 'elite', getScore: () => null }
  );
  assert.equal(rows.rows.length, 2);
  assert.notEqual(rows.rows[0].id, rows.rows[1].id);
});

test('03-07 D/ST classification: Bengals and Vikings map to team entities; [16,20,21] is not three player positions', () => {
  const bengals = Idp.resolveTeamEntity({
    id: -16004,
    name: 'Bengals D/ST',
    position: 'D/ST',
    nflTeam: 'CIN',
  });
  const vikings = Idp.resolveTeamEntity({
    id: -16016,
    name: 'Vikings D/ST',
    position: 'D/ST',
    nflTeam: 'MIN',
  });
  assert.equal(bengals.playerKey, 'DST:CIN');
  assert.equal(vikings.playerKey, 'DST:MIN');
  assert.equal(bengals.originalEspnId, -16004);
  assert.equal(vikings.originalEspnId, -16016);
  const slots = Idp.annotateEligibility([16, 20, 21]);
  assert.deepEqual(slots.positions, []);
  assert.equal(slots.teamEntitySlot, true);
  assert.deepEqual(slots.nonPositionSlots, ['BE', 'IR']);
  assert.equal(slots.multiPosition, false);
  const unknownNegative = Idp.resolveTeamEntity({
    id: -12345,
    name: 'Mystery Player',
    position: 'RB',
  });
  assert.equal(unknownNegative.entityType, 'not_team_entity');
  assert.equal(unknownNegative.playerKey, '');
  const unknownDst = Idp.resolveTeamEntity({
    id: -99999,
    name: 'Mystery D/ST',
    position: 'D/ST',
    nflTeam: 'ZZZ',
  });
  assert.equal(unknownDst.status, 'pending_review');
  assert.equal(unknownDst.playerKey, '');
});

test('03-03/03-11 base-only rows never produce fake rank/score/link; three offline states render with synthetic data', () => {
  const synthetic = [
    {
      id: '00-0099001',
      name: 'Atlas Sample',
      pos: 'QB',
      rawPos: 'QB',
      team: 'CIN',
      espnId: '900001',
      hasAtlas: true,
    },
    {
      id: 'espn:900002',
      name: 'Base Only Sample',
      pos: 'QB',
      rawPos: 'QB',
      team: 'BAL',
      espnId: '900002',
      hasAtlas: false,
      entityType: 'player',
    },
    {
      id: '-16016',
      name: 'Vikings D/ST',
      pos: 'D/ST',
      rawPos: '',
      team: 'MIN',
      espnId: null,
      entityType: 'team_entity',
      hasAtlas: false,
      playerKey: 'DST:MIN',
    },
  ];
  const score = () => ({ total: 123.45, ppg: 12.34, games: 10, p25: 5, p90: 20 });
  const built = Center.buildCenterRows(synthetic, { league: 'elite', getScore: score });
  const ranked = Center.assignRanks(built.rows);
  const atlasRow = ranked.find((row) => row.id === '00-0099001');
  const baseRow = ranked.find((row) => row.id === 'espn:900002');
  const teamRow = ranked.find((row) => row.id === '-16016');
  assert.equal(atlasRow.valid, true);
  assert.equal(atlasRow.rank, 1);
  assert.equal(atlasRow.total, 123.45);
  assert.equal(baseRow.valid, false);
  assert.equal(baseRow.rank, null);
  assert.equal(baseRow.total, null);
  assert.equal(baseRow.ppg, null);
  assert.equal(teamRow.valid, false);
  assert.equal(teamRow.rank, null);
  assert.equal(teamRow.status, 'team_entity');
  assert.equal(Center.entityStateLabel(atlasRow), '图鉴可用');
  assert.equal(Center.entityStateLabel(baseRow), '仅基础资料');
  assert.equal(Center.entityStateLabel(teamRow), '球队防守组');

  const atlasHtml = Center.renderRowMarkup(atlasRow, { league: 'elite' });
  const baseHtml = Center.renderRowMarkup(baseRow, { league: 'elite' });
  const teamHtml = Center.renderRowMarkup(teamRow, { league: 'elite' });
  assert.match(atlasHtml, /<a class="center-player-link"/);
  assert.match(atlasHtml, /data-center-action="player"/);
  assert.doesNotMatch(baseHtml, /<a\b|center-player-link|data-center-action="player"/);
  assert.match(baseHtml, /暂无完整图鉴/);
  assert.match(baseHtml, /data-center-row-state="仅基础资料"/);
  assert.doesNotMatch(teamHtml, /<a\b|center-player-link|data-center-action="player"/);
  assert.match(teamHtml, /球队防守组/);
  assert.match(teamHtml, /data-center-row-state="球队防守组"/);
});

test('03-11 default atlas data stays 890 rows / 577 IDP main positions and old direct link works', () => {
  assert.equal(atlasIndex.roster.length, 890);
  const counts = {};
  for (const row of atlasIndex.roster) counts[row.pos] = (counts[row.pos] || 0) + 1;
  assert.equal(counts.DL, 265);
  assert.equal(counts.LB, 86);
  assert.equal(counts.DB, 226);
  assert.equal(counts.DL + counts.LB + counts.DB, 577);
  const uniqueIds = new Set(atlasIndex.roster.map((row) => row.id));
  assert.equal(uniqueIds.size, 890);
  const burrow = atlasIndex.roster.find((row) => row.name === 'Joe Burrow');
  assert.ok(burrow);
  const built = Center.buildCenterRows(atlasIndex.roster, {
    league: 'elite',
    getScore: (item) => item.scoresByLeague?.elite ?? null,
  });
  assert.equal(built.rows.length, 890);
  assert.equal(built.anomalies.length, 0);
  const ranked = Center.assignRanks(built.rows);
  const row = ranked.find((item) => item.id === burrow.id);
  assert.equal(row.status, 'atlas');
  assert.ok(row.rank > 0);
  const html = Center.renderRowMarkup(row, { league: 'elite' });
  assert.match(html, /<a class="center-player-link"/);
  assert.match(html, new RegExp(`player=${encodeURIComponent(burrow.id)}`));
});

test('03B parseCenterState / centerParamsFor keep centerElig optional and validate codes', () => {
  const parsed = Center.parseCenterState(
    '?center=1&league=elite&centerElig=de,lb,xx,DE&centerPos=DL'
  );
  assert.deepEqual(parsed.eligibility, ['DE', 'LB']);
  const defaults = Center.parseCenterState('?center=1&league=elite');
  assert.deepEqual(defaults.eligibility, []);
  const params = Center.centerParamsFor({
    positions: [],
    eligibility: ['DE', 'LB'],
    team: 'ALL',
    query: '',
    sortKey: 'rank',
    sortDir: 'asc',
  });
  assert.equal(params.centerElig, 'DE,LB');
  const without = Center.centerParamsFor({
    positions: ['RB'],
    team: 'ALL',
    query: '',
    sortKey: 'rank',
    sortDir: 'asc',
  });
  assert.equal(Object.prototype.hasOwnProperty.call(without, 'centerElig'), false);
});

class FakeNode {
  constructor(id = '', doc = null) {
    this.id = id;
    this.ownerDocument = doc;
    this._html = '';
    this._text = '';
    this.value = '';
    this.hidden = false;
    this.disabled = false;
    this.attrs = {};
    this.listeners = {};
  }
  set innerHTML(value) {
    this._html = String(value);
  }
  get innerHTML() {
    return this._html;
  }
  set textContent(value) {
    this._text = String(value);
    this._html = String(value);
  }
  get textContent() {
    return this._text || this._html.replace(/<[^>]+>/g, '');
  }
  setAttribute(name, value) {
    this.attrs[name] = String(value);
  }
  getAttribute(name) {
    return Object.prototype.hasOwnProperty.call(this.attrs, name) ? this.attrs[name] : null;
  }
  addEventListener(type, fn) {
    (this.listeners[type] ||= []).push(fn);
  }
  contains() {
    return false;
  }
  querySelector() {
    return null;
  }
}

function createHarness(initial = {}, options = {}) {
  const nodes = new Map();
  const doc = {
    activeElement: null,
    getElementById(id) {
      if (!nodes.has(id)) nodes.set(id, new FakeNode(id, doc));
      return nodes.get(id);
    },
  };
  const keys = [
    'center-status',
    'center-summary',
    'center-search',
    'center-team',
    'center-clear-search',
    'center-clear-all',
    'center-pos-tabs',
    'center-subpos-pills',
    'center-highlight-note',
    'center-error',
    'center-body',
    ...['rank', 'name', 'pos', 'team', 'total', 'ppg', 'posRank', 'bye'].flatMap((key) => [
      `center-th-${key}`,
      `center-arrow-${key}`,
    ]),
  ];
  for (const key of keys) doc.getElementById(key);
  const rootEl = new FakeNode('atlas-center', doc);
  rootEl.ownerDocument = doc;
  rootEl.querySelector = () => null;
  const calls = [];
  const api = Center.createCenterList({
    root: rootEl,
    initial,
    searchDelay: 0,
    onStateChange: (params) => calls.push(params),
    ...options,
  });
  return { api, doc, calls, node: (id) => doc.getElementById(id) };
}

test('03-10 league switch clears eligibility and sub-position filters; rows never inherit another league scope', () => {
  const eliteScope = {
    league: 'elite',
    season: 2026,
    observedAt: '2026-12-16T07:30:08.227778+00:00',
  };
  const syntheticRoster = [
    {
      id: '00-0088001',
      name: 'Edge Sample',
      pos: 'DL',
      rawPos: 'DE',
      team: 'MIN',
      espnId: '880001',
      hasAtlas: true,
      eligibility: { complete: true, scope: eliteScope, positions: ['DE', 'LB'] },
    },
    {
      id: '00-0088002',
      name: 'Linebacker Sample',
      pos: 'LB',
      rawPos: 'LB',
      team: 'CIN',
      espnId: '880002',
      hasAtlas: true,
      eligibility: { complete: true, scope: eliteScope, positions: ['LB'] },
    },
  ];
  const index = {
    season: 2026,
    weeksReg: [1],
    defaultLeague: 'elite',
    scoringByLeague: { elite: { shortName: '精英盟' }, rookie: { shortName: '新人盟' } },
    positions: {},
    roster: syntheticRoster,
  };
  const score = () => ({ total: 10, ppg: 1, games: 5 });
  const harness = createHarness({ eligibility: ['DE'] }, {});
  harness.api.update({
    index,
    league: 'elite',
    rulesState: 'ready',
    rulesMode: 'snapshot',
    getScore: score,
    eligibilityScope: eliteScope,
  });
  const countRows = () =>
    (harness.node('center-body').innerHTML.match(/data-center-row-id="/g) || []).length;
  assert.equal(countRows(), 1);
  assert.match(harness.node('center-body').innerHTML, /00-0088001/);
  harness.api.update({
    index,
    league: 'rookie',
    rulesState: 'ready',
    rulesMode: 'snapshot',
    getScore: score,
    eligibilityScope: null,
  });
  assert.equal(countRows(), 2);
  assert.equal(Center.subPosApplicable('salarycap', ['DL']), true);
  assert.equal(Center.subPosApplicable('elite', ['DL']), false);
  assert.equal(Center.subPosApplicable('rookie', ['DL']), false);
});
