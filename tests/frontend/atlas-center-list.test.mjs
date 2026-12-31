import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '../..');
const ATLAS_DATA = path.join(REPO_ROOT, 'preview-fusion', 'atlas', 'data');

const Scoring = require('../../preview-fusion/atlas/scoring.js');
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
globalThis.JFFLAtlasScoring = Scoring;
globalThis.JFFLAtlasRadar = { renderDualRadarMarkup: () => '', bindRadarInteractions: () => {} };
globalThis.JFFLAtlasKCards = { renderKickerCardsMarkup: () => '' };
globalThis.JFFLAtlasOffensePanels = {
  renderOffensePanelMarkup: () => '',
  bindOffensePanelInteractions: () => {},
};
globalThis.JFFLAtlasDefenseKPanels = {
  renderDefenseKPanelMarkup: () => '',
  bindDefenseKPanelInteractions: () => {},
};
globalThis.JFFLRuleViewer = { mount: () => {} };
const Center = require('../../preview-fusion/atlas/center-list.js');
const AtlasApp = require('../../preview-fusion/atlas/app.js');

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
    this.classList = {
      _set: new Set(),
      add: (name) => this.classList._set.add(name),
      contains: (name) => this.classList._set.has(name),
    };
  }
  set innerHTML(value) {
    this._html = String(value);
    this._childCache = {};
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
  dispatch(type, event = {}) {
    for (const fn of this.listeners[type] || []) fn(event);
  }
  querySelector() {
    return null;
  }
  querySelectorAll(selector) {
    if (!this._childCache) this._childCache = {};
    if (this._childCache[selector]) return this._childCache[selector];
    const out = [];
    const pushMatches = (regex, attr) => {
      let match;
      while ((match = regex.exec(this._html))) {
        const node = new FakeNode('', this.ownerDocument);
        node.attrs[attr] = match[1];
        out.push(node);
      }
    };
    if (selector === '[data-atlas-league]') {
      pushMatches(/data-atlas-league="([^"]+)"/g, 'data-atlas-league');
    } else if (selector === 'tr[data-player-id]') {
      pushMatches(/data-player-id="([^"]+)"/g, 'data-player-id');
    } else if (selector === '[data-pos]') {
      pushMatches(/data-pos="([^"]+)"/g, 'data-pos');
    } else if (selector === '[data-subpos]') {
      pushMatches(/data-subpos="([^"]+)"/g, 'data-subpos');
    }
    this._childCache[selector] = out;
    return out;
  }
}

const centerKeys = [
  'center-status',
  'center-summary',
  'center-search',
  'center-team',
  'center-clear-search',
  'center-clear-all',
  'center-scope-tabs',
  'center-base-filters',
  'center-sources',
  'center-sources-body',
  'center-head-row',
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

const oldIds = [
  '#atlas-app',
  '#atlas-league-bar',
  '#atlas-pos-tabs',
  '#atlas-subpos-pills',
  '#atlas-team-filter',
  '#atlas-roster-body',
  '#atlas-match-count',
  '#atlas-show-more',
  '#atlas-spotlight',
  '#atlas-status-banner',
  '#atlas-search',
  '#atlas-sort',
  '#atlas-controls',
  '#atlas-workspace',
  '#atlas-center',
];

function createDoc() {
  const doc = {
    activeElement: null,
    readyState: 'complete',
    listeners: {},
    _nodes: new Map(),
    addEventListener: () => {},
    getElementById(id) {
      if (!doc._nodes.has(id)) doc._nodes.set(id, new FakeNode(id, doc));
      return doc._nodes.get(id);
    },
    querySelector(selector) {
      if (typeof selector === 'string' && selector.startsWith('#') && selector.includes(' ')) {
        return null;
      }
      if (typeof selector === 'string' && selector.startsWith('#')) {
        const id = selector.slice(1);
        if (doc._nodes.has(id)) return doc._nodes.get(id);
        if (oldIds.includes(selector) || centerKeys.includes(id)) return doc.getElementById(id);
        return null;
      }
      return null;
    },
  };
  return doc;
}

function setupCenterDom() {
  const doc = createDoc();
  for (const id of oldIds) doc.getElementById(id.slice(1));
  for (const id of centerKeys) doc.getElementById(id);
  doc.getElementById('atlas-center').hidden = true;
  return doc;
}

function actionTarget(attrs) {
  const target = {
    closest: (selector) => (selector === '[data-center-action]' ? target : null),
    getAttribute: (key) => (Object.prototype.hasOwnProperty.call(attrs, key) ? attrs[key] : null),
  };
  return target;
}

function createCenterHarness(options = {}) {
  const doc = setupCenterDom();
  const rootEl = doc.getElementById('atlas-center');
  const calls = { state: [], retry: 0, nav: [] };
  const ctrl = Center.createCenterList({
    root: rootEl,
    initial: options.initial || {},
    searchDelay: 0,
    onStateChange: (params) => {
      calls.state.push(params);
      options.onStateChange?.(params);
    },
    onRetry: () => {
      calls.retry += 1;
    },
    onPlayerNavigate: (id) => {
      calls.nav.push(id);
    },
  });
  return {
    doc,
    rootEl,
    ctrl,
    calls,
    el: (id) => doc.getElementById(id),
    click(attrs) {
      rootEl.dispatch('click', { target: actionTarget(attrs) });
    },
    search(value) {
      const input = doc.getElementById('center-search');
      input.value = value;
      rootEl.dispatch('input', { target: input });
    },
    team(value) {
      const select = doc.getElementById('center-team');
      select.value = value;
      rootEl.dispatch('change', { target: select });
    },
  };
}

function player(id, name, pos, team, total, extra = {}) {
  return {
    id,
    name,
    pos,
    rawPos: extra.rawPos || pos,
    team,
    espnId: extra.espnId || '',
    headshot: extra.headshot || '',
    games: extra.games ?? 10,
    scoresByLeague: {
      elite: {
        total,
        ppg: extra.ppg ?? Math.round((total / 10) * 100) / 100,
        games: extra.games ?? 10,
        p25: 5,
        p90: 15,
      },
    },
    ...extra.raw,
  };
}

function sampleRoster() {
  return [
    player('a1', 'Jahmyr Gibbs', 'RB', 'DET', 30),
    player('b2', 'Bijan Robinson', 'RB', 'ATL', 20),
    player('c3', 'Puka Nacua', 'WR', 'LA', 10),
  ];
}

function sampleIndex(roster = sampleRoster(), overrides = {}) {
  return {
    season: 2026,
    defaultLeague: 'elite',
    weeksReg: Array.from({ length: 15 }, (_, i) => i + 1),
    positions: {
      QB: { label: '四分卫', count: 0, shard: 'players-qb.json' },
      RB: {
        label: '跑卫',
        count: roster.filter((r) => r.pos === 'RB').length,
        shard: 'players-rb.json',
      },
      WR: {
        label: '外接手',
        count: roster.filter((r) => r.pos === 'WR').length,
        shard: 'players-wr.json',
      },
      TE: { label: '近端锋', count: 0, shard: 'players-te.json' },
      DL: { label: '防守锋线', count: 0, shard: 'players-dl.json' },
      LB: { label: '线卫', count: 0, shard: 'players-lb.json' },
      DB: { label: '防守后卫', count: 0, shard: 'players-db.json' },
      K: { label: '踢球手', count: 0, shard: 'players-k.json' },
    },
    scoringByLeague: {
      elite: { slug: 'elite', shortName: '精英盟', name: '精英盟', rules: { 'Pass Yds': 0.04 } },
      rookie: { slug: 'rookie', shortName: '新人盟', name: '新人盟', rules: { 'Pass Yds': 0.04 } },
      salarycap: {
        slug: 'salarycap',
        shortName: '工资帽盟',
        name: '工资帽盟',
        rules: { 'Pass Yds': 0.04 },
      },
    },
    roster,
    ...overrides,
  };
}

function toRows(roster, league = 'elite') {
  const built = Center.buildCenterRows(roster, { league });
  return { rows: Center.assignRanks(built.rows), anomalies: built.anomalies };
}

// ---------------------------------------------------------------------------
// Pure functions
// ---------------------------------------------------------------------------

test('parseCenterState validates positions, team, query and sort params', () => {
  const parsed = Center.parseCenterState(
    '?center=1&league=elite&centerPos=rb,WR,xx,RB&centerTeam=det&q=Gibbs&centerSort=total&centerDir=desc'
  );
  assert.deepEqual(parsed.positions, ['RB', 'WR']);
  assert.equal(parsed.team, 'DET');
  assert.equal(parsed.query, 'Gibbs');
  assert.equal(parsed.sortKey, 'total');
  assert.equal(parsed.sortDir, 'desc');

  const single = Center.parseCenterState('?center=1&league=elite&pos=RB');
  assert.deepEqual(single.positions, ['RB']);
  assert.equal(single.team, 'ALL');
  assert.equal(single.sortKey, 'rank');
  assert.equal(single.sortDir, 'asc');

  const invalid = Center.parseCenterState(
    '?center=1&pos=XX&centerPos=XX&centerTeam=../../&centerSort=nope'
  );
  assert.deepEqual(invalid.positions, []);
  assert.equal(invalid.team, 'ALL');
  assert.equal(invalid.sortKey, 'rank');
  assert.equal(invalid.sortDir, 'asc');
});

test('centerParamsFor uses pos for a single position, centerPos for multi, and deletes redundancies', () => {
  const single = Center.centerParamsFor({
    positions: ['RB'],
    team: 'ALL',
    query: '  ',
    sortKey: 'rank',
    sortDir: 'asc',
  });
  assert.deepEqual(single, {
    pos: 'RB',
    centerPos: '',
    centerTeam: '',
    q: '',
    centerSort: '',
    centerDir: '',
    centerScope: '',
    centerBase: '',
  });

  const multi = Center.centerParamsFor({
    positions: ['WR', 'RB'],
    team: 'DET',
    query: 'gibbs',
    sortKey: 'total',
    sortDir: 'desc',
  });
  assert.equal(multi.pos, '');
  assert.equal(multi.centerPos, 'RB,WR');
  assert.equal(multi.centerTeam, 'DET');
  assert.equal(multi.q, 'gibbs');
  assert.equal(multi.centerSort, 'total');
  assert.equal(multi.centerDir, 'desc');

  const cleared = Center.centerParamsFor({
    positions: [],
    team: 'ALL',
    query: '',
    sortKey: 'rank',
    sortDir: 'asc',
  });
  assert.equal(cleared.pos, '');
  assert.equal(cleared.centerPos, '');
});

test('assignRanks: competition ranking with ties, zero, negative, unranked and id anomalies', () => {
  const roster = [
    player('t1', 'Top', 'RB', 'DET', 30),
    player('t3', 'TieB', 'RB', 'ATL', 20),
    player('t2', 'TieA', 'WR', 'LA', 20),
    player('t4', 'Zero', 'WR', 'LA', 0),
    player('t5', 'Neg', 'TE', 'KC', -5),
    {
      id: 't6',
      name: 'NoGames',
      pos: 'QB',
      rawPos: 'QB',
      team: 'KC',
      games: 0,
      scoresByLeague: { elite: { total: 99, ppg: 9, games: 0 } },
    },
    {
      id: 't7',
      name: 'NoScore',
      pos: 'QB',
      rawPos: 'QB',
      team: 'KC',
      games: 5,
      scoresByLeague: {},
    },
    {
      id: '',
      name: 'MissingId',
      pos: 'QB',
      rawPos: 'QB',
      team: 'KC',
      games: 5,
      scoresByLeague: { elite: { total: 50, games: 5 } },
    },
    player('t1', 'DuplicateId', 'QB', 'KC', 80),
  ];
  const { rows, anomalies } = toRows(roster);
  const byId = Object.fromEntries(rows.map((row) => [row.id, row]));
  assert.equal(rows.length, 7);
  assert.equal(anomalies.length, 2);
  assert.deepEqual(
    anomalies.map((item) => item.reason),
    ['missing-id', 'duplicate-id']
  );
  assert.equal(byId.t1.rank, 1);
  assert.equal(byId.t2.rank, 2);
  assert.equal(byId.t3.rank, 2);
  assert.equal(byId.t4.rank, 4);
  assert.equal(byId.t5.rank, 5);
  assert.equal(byId.t6.rank, null);
  assert.equal(byId.t6.valid, false);
  assert.equal(byId.t7.rank, null);
  // position ranks are computed inside each position only
  assert.equal(byId.t1.posRank, 1);
  assert.equal(byId.t2.posRank, 1);
  assert.equal(byId.t3.posRank, 2);
  assert.equal(byId.t4.posRank, 2);
  assert.equal(byId.t5.posRank, 1);
  // missing scores are rendered as dashes, real 0 keeps numeric value
  assert.equal(byId.t4.total, 0);
  assert.equal(byId.t6.total, null);
  assert.equal(Center.renderRowMarkup(byId.t4, { league: 'elite' }).includes('0.00'), true);
  assert.equal(Center.renderRowMarkup(byId.t6, { league: 'elite' }).includes('—'), true);
});

test('sortCenterRows: default rank asc, total desc, missing last in both directions, stable by id', () => {
  const roster = [
    player('a1', 'Alpha', 'RB', 'DET', 30, { ppg: 3 }),
    player('b2', 'Bravo', 'WR', 'ATL', 20, { ppg: 2 }),
    player('c3', 'Charlie', 'WR', 'LA', 10, { ppg: 1 }),
    { id: 'd4', name: 'Delta', pos: 'TE', rawPos: 'TE', team: 'KC', games: 4, scoresByLeague: {} },
    player('e5', 'Echo', 'TE', 'KC', 20, { ppg: 2 }),
  ];
  const rows = toRows(roster).rows;

  const rankAsc = Center.sortCenterRows(rows, { key: 'rank', dir: 'asc' }).map((r) => r.id);
  assert.deepEqual(rankAsc, ['a1', 'b2', 'e5', 'c3', 'd4']);

  const rankDesc = Center.sortCenterRows(rows, { key: 'rank', dir: 'desc' }).map((r) => r.id);
  assert.deepEqual(rankDesc, ['c3', 'b2', 'e5', 'a1', 'd4']);

  const totalDesc = Center.sortCenterRows(rows, { key: 'total', dir: 'desc' }).map((r) => r.id);
  assert.deepEqual(totalDesc, ['a1', 'b2', 'e5', 'c3', 'd4']);

  const totalAsc = Center.sortCenterRows(rows, { key: 'total', dir: 'asc' }).map((r) => r.id);
  assert.deepEqual(totalAsc, ['c3', 'b2', 'e5', 'a1', 'd4']);

  const ppgDesc = Center.sortCenterRows(rows, { key: 'ppg', dir: 'desc' }).map((r) => r.id);
  assert.deepEqual(ppgDesc, ['a1', 'b2', 'e5', 'c3', 'd4']);

  // sorting by name or ppg must not mutate stored ranks
  const before = rows.map((r) => [r.id, r.rank, r.posRank]);
  Center.sortCenterRows(rows, { key: 'name', dir: 'desc' });
  Center.sortCenterRows(rows, { key: 'ppg', dir: 'asc' });
  assert.deepEqual(
    rows.map((r) => [r.id, r.rank, r.posRank]),
    before
  );
});

test('filterCenterRows: multi-position union, team and query intersection, position ranks stay global', () => {
  const roster = sampleRoster();
  const rows = toRows(roster).rows;

  const rb = Center.filterCenterRows(rows, { positions: ['RB'] });
  assert.deepEqual(rb.map((r) => r.id).sort(), ['a1', 'b2']);

  const rbWr = Center.filterCenterRows(rows, { positions: ['RB', 'WR'] });
  assert.deepEqual(rbWr.map((r) => r.id).sort(), ['a1', 'b2', 'c3']);

  const wr = Center.filterCenterRows(rows, { positions: ['WR'] });
  assert.deepEqual(
    wr.map((r) => r.id),
    ['c3']
  );
  assert.equal(wr[0].rank, 3);
  assert.equal(wr[0].posRank, 1);

  const det = Center.filterCenterRows(rows, { positions: [], team: 'det' });
  assert.deepEqual(
    det.map((r) => r.id),
    ['a1']
  );

  const none = Center.filterCenterRows(rows, { positions: [], query: 'zzzz' });
  assert.equal(none.length, 0);
});

test('query matching ignores case and punctuation, supports multi-token AND and team/position terms', () => {
  const rows = toRows([
    player('a1', 'Jahmyr Gibbs', 'RB', 'DET', 30),
    player('b2', 'Bijan Robinson', 'RB', 'ATL', 20),
    player('p1', 'Puka Nacua', 'WR', 'LA', 10),
    player('x1', "Ja'Marr Chase", 'WR', 'CIN', 40),
    player('x2', 'A.J. Brown', 'WR', 'PHI', 25),
    player('x3', 'Amon-Ra St. Brown', 'WR', 'DET', 22),
  ]).rows;

  const detGibbs = Center.filterCenterRows(rows, { query: 'det gibbs' });
  assert.deepEqual(
    detGibbs.map((r) => r.id),
    ['a1']
  );

  const uppercase = Center.filterCenterRows(rows, { query: 'DET' });
  assert.deepEqual(uppercase.map((r) => r.id).sort(), ['a1', 'x3']);

  const pos = Center.filterCenterRows(rows, { query: 'wr' });
  assert.equal(pos.length, 4);

  const jamarr = Center.filterCenterRows(rows, { query: 'jamarr' });
  assert.deepEqual(
    jamarr.map((r) => r.id),
    ['x1']
  );

  const aj = Center.filterCenterRows(rows, { query: 'aj brown' });
  assert.deepEqual(
    aj.map((r) => r.id),
    ['x2']
  );

  // two-letter position query must not match inside unrelated surnames (Herbert contains "rb")
  const herbertRows = toRows([player('h1', 'Justin Herbert', 'QB', 'LAC', 300)]).rows;
  assert.equal(Center.filterCenterRows(herbertRows, { query: 'rb' }).length, 0);
});

test('sub-position filter only applies inside the salary-cap league', () => {
  const roster = [
    player('d1', 'Edge One', 'DL', 'DET', 50, { rawPos: 'DE' }),
    player('d2', 'Nose One', 'DL', 'DET', 40, { rawPos: 'DT' }),
    player('l1', 'Mike Backer', 'LB', 'DET', 60, { rawPos: 'LB' }),
  ];
  const rows = toRows(roster).rows;
  assert.equal(Center.subPosApplicable('salarycap', []), true);
  assert.equal(Center.subPosApplicable('salarycap', ['DL']), true);
  assert.equal(Center.subPosApplicable('salarycap', ['RB']), false);
  assert.equal(Center.subPosApplicable('elite', ['DL']), false);

  const de = Center.filterCenterRows(rows, { subPos: 'DE' }, { league: 'salarycap' });
  assert.deepEqual(
    de.map((r) => r.id),
    ['d1']
  );
  const dt = Center.filterCenterRows(rows, { subPos: 'DT' }, { league: 'salarycap' });
  assert.deepEqual(
    dt.map((r) => r.id),
    ['d2']
  );
  const ignored = Center.filterCenterRows(rows, { subPos: 'DE' }, { league: 'elite' });
  assert.equal(ignored.length, 3);
});

test('renderRowMarkup builds safe original-atlas links without trial params', () => {
  const row = {
    id: '00-0036442',
    name: 'Joe <script> Burrow',
    pos: 'QB',
    team: 'CIN',
    headshot: 'https://example.test/a.png?x=1&y=2',
    total: 510.61,
    ppg: 36.47,
    rank: 1,
    posRank: 1,
    bye: 7,
    valid: true,
  };
  const html = Center.renderRowMarkup(row, { league: 'elite', highlighted: true });
  assert.match(html, /class="center-row is-highlighted"/);
  assert.match(html, /href="\.\/\?league=elite&amp;player=00-0036442"/);
  assert.doesNotMatch(html, /center=1|centerPos|pos=/);
  assert.match(html, /Joe &lt;script&gt; Burrow/);
  assert.match(html, /src="https:\/\/example\.test\/a\.png\?x=1&amp;y=2"/);
  assert.match(html, /data-center-player-id="00-0036442"/);

  const noImage = Center.renderRowMarkup(
    {
      ...row,
      headshot: '',
      name: 'A',
      bye: null,
      total: null,
      ppg: null,
      rank: null,
      posRank: null,
      valid: false,
    },
    { league: 'rookie' }
  );
  assert.match(
    noImage,
    /<a class="avatar center-photo-link avatar-empty" href="\.\/\?league=rookie&amp;player=00-0036442" data-center-action="player" data-center-player-id="00-0036442" aria-label="查看A的球员图鉴"><\/a>/
  );
  assert.doesNotMatch(noImage, /center=1|centerPos|pos=/);
  assert.match(noImage, /class="center-row is-unranked"/);
  assert.match(noImage, /<td class="c-bye">—<\/td>/);
});

test('buildByeMap resolves team aliases used between roster and bye-weeks.json', () => {
  const map = Center.buildByeMap({
    season: 2026,
    weeks: { 5: ['CAR', 'KC'], 11: ['LAR', 'WSH'], 13: ['BAL'] },
  });
  assert.equal(map.KC, 5);
  assert.equal(map.LA, 11);
  assert.equal(map.LAR, 11);
  assert.equal(map.WAS, 11);
  assert.equal(map.WSH, 11);
  assert.equal(map.BAL, 13);
  assert.equal(map.XXX, undefined);
});

// ---------------------------------------------------------------------------
// Controller (DOM with delegation)
// ---------------------------------------------------------------------------

function updateWith(harness, index, opts = {}) {
  const rulesState = opts.rulesState || 'ready';
  harness.ctrl.update({
    index,
    league: opts.league || 'elite',
    leagueName: opts.leagueName || '精英盟',
    rulesState,
    rulesMode: opts.rulesMode || 'snapshot',
    byeWeeks: opts.byeWeeks || null,
    getScore:
      opts.getScore ||
      ((item) => (rulesState === 'ready' ? item.scoresByLeague?.[opts.league || 'elite'] : null)),
  });
}

test('createCenterList renders ranked snapshot rows with aria-sort, counts and paging-free body', () => {
  const harness = createCenterHarness({
    initial: { positions: [], team: 'ALL', query: '', sortKey: 'rank', sortDir: 'asc' },
  });
  updateWith(harness, sampleIndex());

  assert.equal(harness.el('center-th-rank').getAttribute('aria-sort'), 'ascending');
  assert.equal(harness.el('center-th-total').getAttribute('aria-sort'), 'none');
  assert.match(
    harness.el('center-summary').textContent,
    /精英盟 · 2026 常规赛 · 覆盖 W1–W15 · 命中 3 人 · 可排名 3 人/
  );
  assert.match(
    harness.el('center-status').textContent,
    /计分规则已就绪：精英盟 · 使用构建快照得分/
  );
  const body = harness.el('center-body').innerHTML;
  const order = [...body.matchAll(/data-center-row-id="([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(order, ['a1', 'b2', 'c3']);
  assert.match(body, /Jahmyr Gibbs/);
  assert.match(body, /href="\.\/\?league=elite&amp;player=a1"/);
  assert.equal(harness.el('center-error').hidden, true);
  assert.match(
    harness.el('center-pos-tabs').innerHTML,
    /data-center-pos="RB" aria-pressed="false"/
  );
  assert.match(harness.el('center-pos-tabs').innerHTML, /全部 <span>3<\/span>/);
});

test('position toggles emit pos / centerPos and reset sub-position filters', () => {
  const harness = createCenterHarness({});
  updateWith(harness, sampleIndex(), { league: 'salarycap', leagueName: '工资帽盟' });

  harness.click({ 'data-center-action': 'pos', 'data-center-pos': 'RB' });
  assert.equal(harness.calls.state.at(-1).pos, 'RB');
  assert.equal(harness.calls.state.at(-1).centerPos, '');
  assert.deepEqual(
    [...harness.el('center-body').innerHTML.matchAll(/data-center-row-id="([^"]+)"/g)].map(
      (m) => m[1]
    ),
    ['a1', 'b2']
  );

  harness.click({ 'data-center-action': 'pos', 'data-center-pos': 'WR' });
  assert.equal(harness.calls.state.at(-1).pos, '');
  assert.equal(harness.calls.state.at(-1).centerPos, 'RB,WR');
  assert.equal(harness.calls.state.at(-1).centerDir, '');

  harness.click({ 'data-center-action': 'pos', 'data-center-pos': 'RB' });
  assert.equal(harness.calls.state.at(-1).pos, 'WR');
  assert.equal(harness.calls.state.at(-1).centerPos, '');

  harness.click({ 'data-center-action': 'pos', 'data-center-pos': 'ALL' });
  assert.equal(harness.calls.state.at(-1).pos, '');
  assert.equal(harness.calls.state.at(-1).centerPos, '');
  assert.equal(
    [...harness.el('center-body').innerHTML.matchAll(/data-center-row-id="([^"]+)"/g)].length,
    3
  );
});

test('sort header clicks toggle direction, update aria-sort and keep missing rows last', () => {
  const roster = sampleRoster();
  roster.push({
    id: 'z9',
    name: 'No Score',
    pos: 'TE',
    rawPos: 'TE',
    team: 'KC',
    games: 2,
    scoresByLeague: {},
  });
  const harness = createCenterHarness({});
  updateWith(harness, sampleIndex(roster));

  harness.click({ 'data-center-action': 'sort', 'data-center-sort-btn': 'total' });
  assert.equal(harness.el('center-th-total').getAttribute('aria-sort'), 'descending');
  assert.equal(harness.el('center-th-rank').getAttribute('aria-sort'), 'none');
  assert.equal(harness.calls.state.at(-1).centerSort, 'total');
  assert.equal(harness.calls.state.at(-1).centerDir, 'desc');
  let order = [
    ...harness.el('center-body').innerHTML.matchAll(/data-center-row-id="([^"]+)"/g),
  ].map((m) => m[1]);
  assert.deepEqual(order, ['a1', 'b2', 'c3', 'z9']);

  harness.click({ 'data-center-action': 'sort', 'data-center-sort-btn': 'total' });
  assert.equal(harness.el('center-th-total').getAttribute('aria-sort'), 'ascending');
  order = [...harness.el('center-body').innerHTML.matchAll(/data-center-row-id="([^"]+)"/g)].map(
    (m) => m[1]
  );
  assert.deepEqual(order, ['c3', 'b2', 'a1', 'z9']);

  harness.click({ 'data-center-action': 'sort', 'data-center-sort-btn': 'rank' });
  assert.equal(harness.el('center-th-rank').getAttribute('aria-sort'), 'ascending');
  assert.equal(harness.calls.state.at(-1).centerSort, '');
  assert.equal(harness.calls.state.at(-1).centerDir, '');
});

test('search input, clear-search and clear-all filter without rebinding listeners', () => {
  const harness = createCenterHarness({});
  updateWith(harness, sampleIndex());
  assert.equal(harness.rootEl.listeners.click.length, 1);
  assert.equal(harness.rootEl.listeners.input.length, 1);

  harness.search('det gibbs');
  assert.equal(harness.calls.state.at(-1).q, 'det gibbs');
  let ids = [...harness.el('center-body').innerHTML.matchAll(/data-center-row-id="([^"]+)"/g)].map(
    (m) => m[1]
  );
  assert.deepEqual(ids, ['a1']);
  assert.equal(harness.el('center-clear-search').disabled, false);
  assert.equal(harness.el('center-clear-all').disabled, false);

  harness.click({ 'data-center-action': 'clear-search' });
  assert.equal(harness.calls.state.at(-1).q, '');
  assert.equal(harness.el('center-search').value, '');
  assert.equal(harness.el('center-clear-search').disabled, true);
  ids = [...harness.el('center-body').innerHTML.matchAll(/data-center-row-id="([^"]+)"/g)].map(
    (m) => m[1]
  );
  assert.equal(ids.length, 3);

  harness.search('gibbs');
  harness.team('DET');
  harness.click({ 'data-center-action': 'pos', 'data-center-pos': 'RB' });
  assert.equal(harness.el('center-clear-all').disabled, false);
  harness.click({ 'data-center-action': 'clear-all' });
  const cleared = harness.calls.state.at(-1);
  assert.deepEqual(cleared, {
    pos: '',
    centerPos: '',
    centerTeam: '',
    q: '',
    centerSort: '',
    centerDir: '',
    centerScope: '',
    centerBase: '',
  });
  assert.equal(harness.el('center-team').value, 'ALL');
  ids = [...harness.el('center-body').innerHTML.matchAll(/data-center-row-id="([^"]+)"/g)].map(
    (m) => m[1]
  );
  assert.equal(ids.length, 3);
  harness.search('zzzz');
  assert.match(harness.el('center-body').innerHTML, /没有找到符合条件的球员/);
  assert.equal(harness.rootEl.listeners.click.length, 1);
});

test('dataSelector escapes attribute values when building CSS selector', () => {
  const h = createCenterHarness();
  const target = actionTarget({ 'data-center-action': 'pos', 'data-center-pos': 'QB"\\X' });
  h.doc.activeElement = target;
  const seen = [];
  h.rootEl.querySelector = (selector) => {
    seen.push(selector);
    return null;
  };
  h.rootEl.dispatch('click', { target });
  assert.equal(seen.length, 1);
  assert.equal(seen[0], '[data-center-action="pos"][data-center-pos="QB\\"\\\\X"]');
});

test('rules states hide scores and ranks, keep identity rows and expose a single retry hook', () => {
  const harness = createCenterHarness({});
  const index = sampleIndex();

  updateWith(harness, index, { rulesState: 'loading' });
  assert.match(harness.el('center-status').textContent, /正在读取计分规则/);
  assert.match(harness.el('center-body').innerHTML, /Jahmyr Gibbs/);
  assert.match(harness.el('center-body').innerHTML, /<td class="c-total">—<\/td>/);
  assert.match(harness.el('center-body').innerHTML, /<td class="c-rank">—<\/td>/);
  assert.equal(harness.el('center-error').hidden, true);

  updateWith(harness, index, { rulesState: 'computing' });
  assert.match(harness.el('center-status').textContent, /计算中/);
  assert.match(harness.el('center-body').innerHTML, /<td class="c-ppg">—<\/td>/);
  assert.doesNotMatch(harness.el('center-body').innerHTML, /30\.00/);

  updateWith(harness, index, { rulesState: 'unavailable' });
  assert.equal(harness.el('center-error').hidden, false);
  assert.match(harness.el('center-error').innerHTML, /data-center-action="retry"/);
  assert.match(harness.el('center-body').innerHTML, /Jahmyr Gibbs/);

  updateWith(harness, index, { rulesState: 'error' });
  assert.match(harness.el('center-error').innerHTML, /重试/);
  assert.match(harness.el('center-body').innerHTML, /Puka Nacua/);

  harness.click({ 'data-center-action': 'retry' });
  harness.click({ 'data-center-action': 'retry' });
  assert.equal(harness.calls.retry, 2);
  assert.equal(harness.rootEl.listeners.click.length, 1);

  updateWith(harness, index, { rulesState: 'ready' });
  assert.equal(harness.el('center-error').hidden, true);
  assert.match(harness.el('center-body').innerHTML, />30\.00</);
});

test('highlight shows valid linked rows and reports unknown ids without selecting anyone', () => {
  const harness = createCenterHarness({ initial: { highlight: { id: 'b2' } } });
  updateWith(harness, sampleIndex());
  assert.match(harness.el('center-body').innerHTML, /class="center-row is-highlighted"/);
  assert.match(harness.el('center-highlight-note').textContent, /Bijan Robinson/);
  assert.equal(harness.el('center-highlight-note').hidden, false);
  assert.equal(harness.calls.nav.length, 0);

  const unknown = createCenterHarness({ initial: { highlight: { unknownId: 'nope-123' } } });
  updateWith(unknown, sampleIndex());
  assert.match(unknown.el('center-highlight-note').textContent, /nope-123/);
  assert.doesNotMatch(unknown.el('center-body').innerHTML, /is-highlighted/);
  assert.equal(unknown.el('center-highlight-note').hidden, false);
});

test('player link navigation calls onPlayerNavigate without preventing default', () => {
  const harness = createCenterHarness({});
  updateWith(harness, sampleIndex());
  harness.click({ 'data-center-action': 'player', 'data-center-player-id': 'a1' });
  assert.deepEqual(harness.calls.nav, ['a1']);
});

test('restore scrolls and focuses the matching player link', () => {
  const harness = createCenterHarness({});
  updateWith(harness, sampleIndex());
  const focused = [];
  harness.el('center-body').querySelector = (selector) => {
    assert.equal(selector, '[data-center-player-id="b2"]');
    return { focus: (opts) => focused.push(opts) };
  };
  const scrolled = [];
  globalThis.scrollTo = (x, y) => scrolled.push([x, y]);
  harness.ctrl.restore({ scrollY: 420, focusId: 'b2' });
  assert.deepEqual(scrolled, [[0, 420]]);
  assert.deepEqual(focused, [{ preventScroll: true }]);
  delete globalThis.scrollTo;
});

test('re-render keeps keyboard focus on the same player link after rows are replaced', () => {
  const harness = createCenterHarness({});
  updateWith(harness, sampleIndex());
  const body = harness.el('center-body');
  const sentinelBody = { tagName: 'BODY' };
  harness.doc.body = sentinelBody;
  const activeLink = new FakeNode('', harness.doc);
  activeLink.attrs['data-center-action'] = 'player';
  activeLink.attrs['data-center-player-id'] = 'b2';
  let contained = true;
  body.contains = (node) => contained && node === activeLink;
  const focused = [];
  const nextLink = { focus: (opts) => focused.push(opts) };
  const baseSetter = Object.getOwnPropertyDescriptor(FakeNode.prototype, 'innerHTML').set;
  Object.defineProperty(body, 'innerHTML', {
    configurable: true,
    get: () => body._html,
    set: (value) => {
      baseSetter.call(body, value);
      contained = false;
      harness.doc.activeElement = sentinelBody;
    },
  });
  body.querySelector = (selector) =>
    selector === '[data-center-action="player"][data-center-player-id="b2"]' ? nextLink : null;
  harness.doc.activeElement = activeLink;
  updateWith(harness, sampleIndex());
  assert.deepEqual(focused, [{ preventScroll: true }]);
});

test('salary-cap sub-position pills show only for salarycap and clear when switching leagues', () => {
  const roster = [
    player('d1', 'Edge One', 'DL', 'DET', 50, { rawPos: 'DE' }),
    player('d2', 'Nose One', 'DL', 'DET', 40, { rawPos: 'DT' }),
  ];
  const harness = createCenterHarness({});
  updateWith(harness, sampleIndex(roster), { league: 'salarycap', leagueName: '工资帽盟' });
  assert.equal(harness.el('center-subpos-pills').hidden, false);
  assert.match(harness.el('center-subpos-pills').innerHTML, /data-center-subpos="DE"/);

  harness.click({ 'data-center-action': 'subpos', 'data-center-subpos': 'DE' });
  let ids = [...harness.el('center-body').innerHTML.matchAll(/data-center-row-id="([^"]+)"/g)].map(
    (m) => m[1]
  );
  assert.deepEqual(ids, ['d1']);

  updateWith(harness, sampleIndex(roster), { league: 'elite', leagueName: '精英盟' });
  assert.equal(harness.el('center-subpos-pills').hidden, true);
  ids = [...harness.el('center-body').innerHTML.matchAll(/data-center-row-id="([^"]+)"/g)].map(
    (m) => m[1]
  );
  assert.equal(ids.length, 2);
});

test('baseline atlas-index.json keeps 890 players with expected positions and reachable rows', () => {
  const index = JSON.parse(fs.readFileSync(path.join(ATLAS_DATA, 'atlas-index.json'), 'utf8'));
  assert.equal(index.schemaVersion, 1);
  assert.equal(index.season, 2026);
  assert.deepEqual(
    index.weeksReg,
    Array.from({ length: 15 }, (_, i) => i + 1)
  );
  assert.equal(index.roster.length, 890);
  assert.equal(new Set(index.roster.map((r) => r.id)).size, 890);

  const rows = toRows(index.roster, 'elite').rows;
  assert.equal(rows.length, 890);
  const counts = {};
  for (const row of rows) counts[row.pos] = (counts[row.pos] || 0) + 1;
  assert.deepEqual(counts, { QB: 40, RB: 82, WR: 107, TE: 50, DL: 265, LB: 86, DB: 226, K: 34 });
  assert.equal(rows.filter((row) => row.valid).length, 890);

  const sorted = Center.sortCenterRows(rows, { key: 'rank', dir: 'asc' });
  assert.equal(sorted.length, 890);
  assert.equal(sorted[0].rank, 1);
  assert.equal(sorted[0].posRank, 1);
  assert.ok(sorted.every((row) => Number.isInteger(row.rank) && row.rank >= 1));
  assert.ok(sorted[60], 'row 61 must exist');
  assert.ok(sorted[889], 'last row must exist');
  assert.equal(
    Center.renderRowMarkup(sorted[60], { league: 'elite' }).includes('data-center-row-id'),
    true
  );
  assert.equal(
    Center.renderRowMarkup(sorted[889], { league: 'elite' }).includes('data-center-row-id'),
    true
  );

  // multi-league snapshot switching keeps each league rankable
  for (const slug of ['elite', 'rookie', 'salarycap']) {
    const leagueRows = toRows(index.roster, slug).rows;
    assert.equal(leagueRows.filter((row) => row.valid).length, 890, `${slug} rankable`);
  }
});

// ---------------------------------------------------------------------------
// App integration (center=1 on app.js lifecycle)
// ---------------------------------------------------------------------------

function makeAppIndex(overrides = {}) {
  const roster = [
    {
      id: '00-0036442',
      name: 'Joe Burrow',
      pos: 'QB',
      rawPos: 'QB',
      team: 'CIN',
      games: 14,
      headshot: '',
      scoresByLeague: {
        elite: { total: 510.61, ppg: 36.47, games: 14, p25: 25.3, p90: 58.13 },
        rookie: { total: 480.0, ppg: 34.29, games: 14, p25: 22.0, p90: 55.0 },
        salarycap: { total: 505.0, ppg: 36.07, games: 14, p25: 25.0, p90: 57.0 },
      },
    },
    {
      id: '00-0039139',
      name: 'Jahmyr Gibbs',
      pos: 'RB',
      rawPos: 'RB',
      team: 'DET',
      games: 13,
      headshot: '',
      scoresByLeague: {
        elite: { total: 532.98, ppg: 41.0, games: 13, p25: 32.18, p90: 61.39 },
        rookie: { total: 532.98, ppg: 41.0, games: 13, p25: 32.18, p90: 61.39 },
        salarycap: { total: 532.98, ppg: 41.0, games: 13, p25: 32.18, p90: 61.39 },
      },
    },
    {
      id: '00-0038542',
      name: 'Bijan Robinson',
      pos: 'RB',
      rawPos: 'RB',
      team: 'ATL',
      games: 14,
      headshot: '',
      scoresByLeague: {
        elite: { total: 396.76, ppg: 28.34, games: 14, p25: 19.28, p90: 42.55 },
        rookie: { total: 380.0, ppg: 27.14, games: 14, p25: 18.0, p90: 40.0 },
        salarycap: { total: 390.0, ppg: 27.86, games: 14, p25: 19.0, p90: 42.0 },
      },
    },
    {
      id: '00-0039075',
      name: 'Puka Nacua',
      pos: 'WR',
      rawPos: 'WR',
      team: 'LA',
      games: 7,
      headshot: '',
      scoresByLeague: {
        elite: { total: 233.26, ppg: 33.32, games: 7, p25: 24.12, p90: 48.63 },
        rookie: { total: 233.26, ppg: 33.32, games: 7, p25: 24.12, p90: 48.63 },
        salarycap: { total: 233.26, ppg: 33.32, games: 7, p25: 24.12, p90: 48.63 },
      },
    },
  ];
  return {
    season: 2026,
    defaultLeague: 'elite',
    weeksReg: Array.from({ length: 15 }, (_, i) => i + 1),
    positions: {
      QB: { shard: 'players-qb.json', count: 1, label: '四分卫' },
      RB: { shard: 'players-rb.json', count: 2, label: '跑卫' },
      WR: { shard: 'players-wr.json', count: 1, label: '外接手' },
    },
    scoringByLeague: {
      elite: {
        slug: 'elite',
        shortName: '精英盟',
        name: '精英盟',
        rules: {
          'Pass Yds': 0.04,
          'Pass TD': 12,
          'Pass INT': -2,
          'Rush Yds (RB)': 0.1,
          'Rec Yds': 0.1,
        },
      },
      rookie: {
        slug: 'rookie',
        shortName: '新人盟',
        name: '新人盟',
        rules: {
          'Pass Yds': 0.04,
          'Pass TD': 6,
          'Pass INT': -2,
          'Rush Yds (RB)': 0.1,
          'Rec Yds': 0.1,
        },
      },
      salarycap: {
        slug: 'salarycap',
        shortName: '工资帽盟',
        name: '工资帽盟',
        rules: {
          'Pass Yds': 0.04,
          'Pass TD': 12,
          'Pass INT': -2,
          'Rush Yds (RB)': 0.1,
          'Rec Yds': 0.1,
        },
      },
    },
    roster,
    ...overrides,
  };
}

function weeklyCounts(pos) {
  const weeks = [];
  for (let week = 1; week <= 10; week += 1) {
    const counts =
      pos === 'QB'
        ? { pass_yards: 250, pass_td: 2 }
        : pos === 'RB'
          ? { rush_yards: 100 }
          : { rec_yards: 80 };
    weeks.push({ week, opp: 'BAL', counts });
  }
  return weeks;
}

function makeAppShards() {
  return {
    QB: {
      season: 2026,
      position: 'QB',
      axes: [{ key: 'pass_yds_pg', label: '传球码', group: 'basic' }],
      players: [
        {
          id: '00-0036442',
          name: 'Joe Burrow',
          position: 'QB',
          rawPosition: 'QB',
          team: 'CIN',
          games: 10,
          weekly: weeklyCounts('QB'),
        },
      ],
    },
    RB: {
      season: 2026,
      position: 'RB',
      axes: [{ key: 'rush_yds_pg', label: '冲球', group: 'basic' }],
      players: [
        {
          id: '00-0039139',
          name: 'Jahmyr Gibbs',
          position: 'RB',
          rawPosition: 'RB',
          team: 'DET',
          games: 10,
          weekly: weeklyCounts('RB'),
        },
        {
          id: '00-0038542',
          name: 'Bijan Robinson',
          position: 'RB',
          rawPosition: 'RB',
          team: 'ATL',
          games: 10,
          weekly: weeklyCounts('RB'),
        },
      ],
    },
    WR: {
      season: 2026,
      position: 'WR',
      axes: [{ key: 'rec_yds_pg', label: '接球', group: 'basic' }],
      players: [
        {
          id: '00-0039075',
          name: 'Puka Nacua',
          position: 'WR',
          rawPosition: 'WR',
          team: 'LA',
          games: 10,
          weekly: weeklyCounts('WR'),
        },
      ],
    },
  };
}

function flush(ms = 0) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function flushAll(rounds = 8) {
  for (let i = 0; i < rounds; i += 1) await flush();
}

function createAppHarness(options = {}) {
  const {
    search = '?center=1&league=elite',
    index = makeAppIndex(),
    shards = makeAppShards(),
    storeGet,
    fetchHook,
    historyState,
  } = options;
  const doc = setupCenterDom();
  doc.readyState = 'complete';
  // seed the atlas table header from the real index.html so scope switches can be verified
  const atlasHtml = fs.readFileSync(
    path.join(REPO_ROOT, 'preview-fusion', 'atlas', 'index.html'),
    'utf8'
  );
  const atlasHead = /<tr id="center-head-row">([\s\S]*?)<\/tr>/.exec(atlasHtml);
  doc.getElementById('center-head-row').innerHTML = atlasHead ? atlasHead[1] : '';
  globalThis.document = doc;

  const baseHref = `http://127.0.0.1:8765/atlas/${search}`;
  const loc = { search, href: baseHref };
  globalThis.location = loc;
  const historyCalls = [];
  globalThis.history = {
    state: historyState ?? null,
    replaceState(state, title, url) {
      historyCalls.push({ state, url });
      if (url) {
        const next = new URL(String(url), globalThis.location.href);
        globalThis.location.href = next.toString();
        globalThis.location.search = next.search;
      }
      globalThis.history.state = state;
    },
  };
  const scrollCalls = [];
  globalThis.scrollY = 0;
  globalThis.scrollTo = (x, y) => scrollCalls.push([x, y]);

  const fetchCalls = [];
  globalThis.fetch = async (url) => {
    const text = String(url);
    fetchCalls.push(text);
    if (fetchHook) {
      const hooked = await fetchHook(text);
      if (hooked) return hooked;
    }
    if (text.includes('atlas-index.json'))
      return { ok: true, status: 200, json: async () => index };
    if (text.includes('bye-weeks.json')) return { ok: false, status: 404, json: async () => ({}) };
    const match = /players-([a-z]+)\.json/.exec(text);
    if (match) {
      const shard = shards[match[1].toUpperCase()];
      if (!shard) return { ok: false, status: 404, json: async () => ({}) };
      return { ok: true, status: 200, json: async () => shard };
    }
    return { ok: false, status: 404, json: async () => ({}) };
  };

  const focusHandlers = [];
  const windowListeners = {};
  globalThis.addEventListener = (type, fn) => {
    (windowListeners[type] ||= []).push(fn);
    if (type === 'focus') focusHandlers.push(fn);
  };

  const storeCalls = [];
  globalThis.JFFLScoringStore = {
    get:
      storeGet ||
      (async (info) => {
        storeCalls.push(info.slug);
        const entry = index.scoringByLeague?.[info.slug];
        return { slug: info.slug, season: index.season, rules: entry?.rules || {}, source: 'test' };
      }),
  };
  globalThis.JFFLRuleViewer = { mount: () => {} };

  AtlasApp.initAtlas();

  const el = (id) => doc.getElementById(id);
  return {
    doc,
    el,
    bySelector: (selector) => doc.querySelector(selector),
    location: loc,
    fetchCalls,
    historyCalls,
    scrollCalls,
    storeCalls,
    focusHandlers,
    windowListeners,
    get index() {
      return index;
    },
    flush: flushAll,
    async clickLeague(slug) {
      const bar = el('atlas-league-bar');
      const btn = bar
        .querySelectorAll('[data-atlas-league]')
        .find((node) => node.getAttribute('data-atlas-league') === slug);
      assert.ok(btn, `league tab ${slug} exists`);
      btn.dispatch('click');
      await flushAll();
    },
    centerClick(attrs) {
      el('atlas-center').dispatch('click', { target: actionTarget(attrs) });
    },
    async searchCenter(value) {
      const input = el('center-search');
      input.value = value;
      el('atlas-center').dispatch('input', { target: input });
      await flush(160);
    },
  };
}

test('app center=1 boots the list without auto-selecting a player or fetching shards', async () => {
  const h = createAppHarness({ search: '?center=1&league=elite' });
  await h.flush();
  assert.equal(h.el('atlas-center').hidden, false);
  assert.equal(h.el('atlas-controls').hidden, true);
  assert.equal(h.el('atlas-workspace').hidden, true);
  assert.equal(h.el('atlas-app').classList.contains('is-center-mode'), true);

  const body = h.el('center-body').innerHTML;
  assert.match(body, /Joe Burrow/);
  assert.match(body, /Jahmyr Gibbs/);
  assert.match(body, /href="\.\/\?league=elite&amp;player=00-0036442"/);
  assert.doesNotMatch(h.el('atlas-spotlight').innerHTML, /atlas-profile-head/);
  assert.doesNotMatch(h.el('atlas-roster-body').innerHTML, /data-player-id/);
  assert.equal(
    h.fetchCalls.filter((url) => url.includes('atlas-index.json')).length,
    1,
    'index fetched once'
  );
  assert.equal(
    h.fetchCalls.filter((url) => url.includes('players-')).length,
    0,
    'snapshot first paint must not request player shards'
  );
  assert.match(h.el('center-summary').textContent, /2026 常规赛 · 覆盖 W1–W15/);
  assert.match(h.el('center-status').textContent, /计分规则已就绪：精英盟 · 使用构建快照得分/);
  assert.equal(h.location.search.includes('player='), false);
  assert.equal(h.historyCalls.at(-1).url.includes('center=1'), true);
});

test('app center=1 restores scroll and focus when back navigation is served from bfcache', async () => {
  const h = createAppHarness({ search: '?center=1&league=elite' });
  await h.flush();
  assert.equal(h.windowListeners.pageshow?.length, 1);
  globalThis.scrollY = 320;
  h.centerClick({
    'data-center-action': 'player',
    'data-center-player-id': '00-0036442',
  });
  const focused = [];
  h.el('center-body').querySelector = (selector) => ({
    focus: (opts) => focused.push([selector, opts]),
  });
  h.windowListeners.pageshow[0]({ persisted: true });
  assert.deepEqual(focused, [['[data-center-player-id="00-0036442"]', { preventScroll: true }]]);
  assert.deepEqual(h.scrollCalls.at(-1), [0, 320]);
  h.windowListeners.pageshow[0]({ persisted: false });
  assert.equal(focused.length, 1);
});

test('app center=1 keeps player param for highlight, blocks auto-detail and reports unknown ids', async () => {
  const valid = createAppHarness({ search: '?center=1&league=elite&player=00-0036442' });
  await valid.flush();
  assert.match(
    valid.el('center-body').innerHTML,
    /class="center-row is-highlighted"[^>]*data-center-row-id="00-0036442"/
  );
  assert.match(valid.el('center-highlight-note').textContent, /Joe Burrow/);
  assert.match(valid.location.search, /player=00-0036442/);
  assert.equal(valid.fetchCalls.filter((url) => url.includes('players-')).length, 0);
  assert.doesNotMatch(valid.el('atlas-spotlight').innerHTML, /atlas-profile-head/);

  const unknown = createAppHarness({ search: '?center=1&league=elite&player=99-0000000' });
  await unknown.flush();
  assert.match(unknown.el('center-highlight-note').textContent, /99-0000000/);
  assert.doesNotMatch(unknown.el('center-body').innerHTML, /is-highlighted/);
  assert.equal(unknown.fetchCalls.filter((url) => url.includes('players-')).length, 0);
  assert.match(unknown.location.search, /player=99-0000000/);
});

test('app center=1 single pos from URL filters rows and league switch keeps center params', async () => {
  const h = createAppHarness({ search: '?center=1&league=elite&pos=RB' });
  await h.flush();
  let ids = [...h.el('center-body').innerHTML.matchAll(/data-center-row-id="([^"]+)"/g)].map(
    (m) => m[1]
  );
  assert.deepEqual(ids, ['00-0039139', '00-0038542']);
  assert.match(h.el('center-summary').textContent, /命中 2 人/);

  h.centerClick({ 'data-center-action': 'pos', 'data-center-pos': 'WR' });
  ids = [...h.el('center-body').innerHTML.matchAll(/data-center-row-id="([^"]+)"/g)].map(
    (m) => m[1]
  );
  assert.deepEqual(ids, ['00-0039139', '00-0038542', '00-0039075']);
  assert.match(h.el('center-summary').textContent, /命中 3 人/);
  assert.match(h.location.search, /centerPos=RB%2CWR/);
  assert.doesNotMatch(h.location.search, /[?&]pos=/);

  await h.clickLeague('rookie');
  assert.match(h.location.search, /league=rookie/);
  assert.match(h.location.search, /center=1/);
  assert.match(h.location.search, /centerPos=RB%2CWR/);
  assert.match(h.el('center-status').textContent, /计分规则已就绪：新人盟 · 使用构建快照得分/);
  ids = [...h.el('center-body').innerHTML.matchAll(/data-center-row-id="([^"]+)"/g)].map(
    (m) => m[1]
  );
  assert.deepEqual(ids, ['00-0039139', '00-0038542', '00-0039075']);
  assert.equal(
    h.fetchCalls.filter((url) => url.includes('atlas-index.json')).length,
    1,
    'league switching must not refetch index'
  );
  assert.equal(h.focusHandlers.length, 1);
});

test('app center=1 dynamic rules path loads shards once and recomputes instead of using snapshots', async () => {
  const index = makeAppIndex();
  const dynamicRules = {
    'Pass Yds': 0.04,
    'Pass TD': 6,
    'Pass INT': -2,
    'Rush Yds (RB)': 0.1,
    'Rec Yds': 0.1,
  };
  const h = createAppHarness({
    search: '?center=1&league=elite',
    index,
    storeGet: async (info) => {
      const base = index.scoringByLeague[info.slug].rules;
      return {
        slug: info.slug,
        season: index.season,
        rules: info.slug === 'elite' ? dynamicRules : base,
        source: 'test',
      };
    },
  });
  await h.flush();
  await flush(10);

  const shardCalls = h.fetchCalls.filter((url) => url.includes('players-'));
  assert.deepEqual(
    shardCalls.map((url) => /players-([a-z]+)\.json/.exec(url)[1]).sort(),
    ['qb', 'rb', 'wr'],
    'each needed shard requested once'
  );
  assert.equal(h.fetchCalls.filter((url) => url.includes('atlas-index.json')).length, 1);
  assert.match(
    h.el('center-status').textContent,
    /计分规则已就绪：精英盟 · 按当前规则实时重算得分eminence|按当前规则实时重算得分/
  );

  const body = h.el('center-body').innerHTML;
  // QB: 10 weeks * (250*0.04 + 2*6) = 220.00, must not fall back to snapshot 510.61
  assert.match(body, />220\.00</);
  assert.doesNotMatch(body, /510\.61/);
  assert.match(body, />100\.00</, 'RB recomputed total');
  assert.match(body, />80\.00</, 'WR recomputed total');
  const order = [...body.matchAll(/data-center-row-id="([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(order, ['00-0036442', '00-0038542', '00-0039139', '00-0039075']);
});

test('app center=1 surfaces rules error with working retry and keeps identity rows', async () => {
  const index = makeAppIndex();
  const dynamicRules = { ...index.scoringByLeague.elite.rules, 'Pass TD': 9 };
  let failRb = true;
  let storeCalls = 0;
  const h = createAppHarness({
    search: '?center=1&league=elite',
    index,
    fetchHook: async (url) => {
      if (url.includes('players-rb.json') && failRb)
        return { ok: false, status: 500, json: async () => ({}) };
      return null;
    },
    storeGet: async (info) => {
      storeCalls += 1;
      return {
        slug: info.slug,
        season: index.season,
        rules: info.slug === 'elite' ? dynamicRules : index.scoringByLeague[info.slug].rules,
        source: 'test',
      };
    },
  });
  await h.flush();
  await flush(10);

  assert.equal(h.el('center-error').hidden, false);
  assert.match(h.el('center-body').innerHTML, /Joe Burrow/);
  assert.match(h.el('center-body').innerHTML, /—/);

  const byeBefore = h.fetchCalls.filter((url) => url.includes('bye-weeks.json')).length;
  assert.equal(byeBefore, 1);

  failRb = false;
  h.centerClick({ 'data-center-action': 'retry' });
  await flush(10);
  assert.equal(storeCalls, 2);
  assert.equal(h.fetchCalls.filter((url) => url.includes('bye-weeks.json')).length, byeBefore + 1);
  assert.equal(h.el('center-error').hidden, true);
  assert.match(h.el('center-body').innerHTML, />280\.00</);
  assert.equal(h.el('atlas-center').listeners.click.length, 1);
});

test('app center=1 marks rules unavailable when store returns empty rules and allows retry', async () => {
  const index = makeAppIndex();
  let empty = true;
  const h = createAppHarness({
    search: '?center=1&league=elite',
    index,
    storeGet: async (info) => {
      if (empty) return { slug: info.slug, season: index.season, rules: {}, source: 'test' };
      return {
        slug: info.slug,
        season: index.season,
        rules: index.scoringByLeague[info.slug].rules,
        source: 'test',
      };
    },
  });
  await h.flush();
  assert.equal(h.el('center-error').hidden, false);
  assert.match(h.el('center-body').innerHTML, /Jahmyr Gibbs/);
  assert.match(h.el('center-body').innerHTML, /<td class="c-total">—<\/td>/);
  assert.equal(h.fetchCalls.filter((url) => url.includes('players-')).length, 0);

  empty = false;
  h.centerClick({ 'data-center-action': 'retry' });
  await flush(10);
  assert.equal(h.el('center-error').hidden, true);
  assert.match(h.el('center-body').innerHTML, />510\.61</);
});

test('app center=1 loads bye weeks for the same season and ignores mismatched or missing files', async () => {
  const byeDoc = { schemaVersion: 1, season: 2026, weeks: { 5: ['CAR', 'CIN'], 11: ['LAR'] } };
  const withBye = createAppHarness({
    search: '?center=1&league=elite',
    fetchHook: async (url) => {
      if (url.includes('bye-weeks.json'))
        return { ok: true, status: 200, json: async () => byeDoc };
      return null;
    },
  });
  await withBye.flush();
  await flush(10);
  const body = withBye.el('center-body').innerHTML;
  assert.match(body, /data-center-row-id="00-0036442"[\s\S]*?<td class="c-bye">5<\/td>/);
  assert.match(body, /data-center-row-id="00-0039075"[\s\S]*?<td class="c-bye">11<\/td>/);
  assert.equal(withBye.fetchCalls.filter((url) => url.includes('bye-weeks.json')).length, 1);

  const mismatch = createAppHarness({
    search: '?center=1&league=elite',
    fetchHook: async (url) => {
      if (url.includes('bye-weeks.json'))
        return {
          ok: true,
          status: 200,
          json: async () => ({ season: 2025, weeks: { 5: ['CAR'] } }),
        };
      return null;
    },
  });
  await mismatch.flush();
  await flush(10);
  assert.doesNotMatch(mismatch.el('center-body').innerHTML, /<td class="c-bye">5<\/td>/);
  assert.match(mismatch.el('center-body').innerHTML, /Joe Burrow/);

  const missing = createAppHarness({ search: '?center=1&league=elite' });
  await missing.flush();
  assert.match(missing.el('center-body').innerHTML, /Joe Burrow/);
});

test('legacy entry without center=1 keeps original atlas behavior and hides the trial view', async () => {
  const h = createAppHarness({ search: '?league=elite&player=00-0036442' });
  await h.flush();
  assert.equal(h.el('atlas-center').hidden, true);
  assert.equal(h.el('atlas-controls').hidden, false);
  assert.equal(h.el('atlas-workspace').hidden, false);
  assert.match(h.el('atlas-roster-body').innerHTML, /data-player-id="00-0036442"/);
  assert.match(h.el('atlas-spotlight').innerHTML, /Joe Burrow/);
  assert.equal(h.fetchCalls.filter((url) => url.includes('bye-weeks.json')).length, 0);
  assert.equal(h.el('center-body').innerHTML, '');
});

// ---------------------------------------------------------------------------
// WB-04A base list scope (center=1 trial)
// ---------------------------------------------------------------------------

// 统一列表仅在视图模块就绪时启用；这四个用例临时启用真实统一视图，结束后恢复原测试作用域。
function enableUnifiedView() {
  const previous = {
    views: globalThis.JFFLAtlasCenterViews,
    base: globalThis.JFFLAtlasCenterBase,
  };
  globalThis.JFFLAtlasCenterViews =
    globalThis.JFFLAtlasCenterViews || require('../../preview-fusion/atlas/center-views.js');
  globalThis.JFFLAtlasCenterBase =
    globalThis.JFFLAtlasCenterBase || require('../../preview-fusion/atlas/center-base.js');
  return () => {
    if (previous.views === undefined) delete globalThis.JFFLAtlasCenterViews;
    else globalThis.JFFLAtlasCenterViews = previous.views;
    if (previous.base === undefined) delete globalThis.JFFLAtlasCenterBase;
    else globalThis.JFFLAtlasCenterBase = previous.base;
  };
}

function baseFixtureRows() {
  const row = (extra) => ({
    entityType: 'player',
    status: 'base_only',
    hasAtlas: false,
    position: 'WR',
    rawPosition: 'WR',
    positionMissing: false,
    positionNote: null,
    team: '',
    teamState: 'active',
    teamNote: null,
    espnId: '1',
    gsisId: null,
    atlasId: null,
    atlasRank: null,
    evidence: ['league_roster_snapshot'],
    ...extra,
  });
  return [
    row({
      playerKey: 'DST:SF',
      entityType: 'team_entity',
      status: 'team_entity',
      name: '49ers D/ST',
      position: 'D/ST',
      rawPosition: 'D/ST',
      team: 'SF',
      espnId: '-16025',
    }),
    row({
      playerKey: '00-0036442',
      status: 'atlas',
      hasAtlas: true,
      name: 'Joe Burrow',
      position: 'QB',
      rawPosition: 'QB',
      team: 'CIN',
      espnId: '3915511',
      atlasId: '00-0036442',
      atlasRank: 4,
    }),
    row({
      playerKey: '00-0039139',
      status: 'atlas',
      hasAtlas: true,
      name: 'Jahmyr Gibbs',
      position: 'RB',
      rawPosition: 'RB',
      team: 'DET',
      atlasId: '00-0039139',
      atlasRank: 2,
    }),
    row({
      playerKey: '00-0038542',
      status: 'atlas',
      hasAtlas: true,
      name: 'Bijan Robinson',
      position: 'RB',
      rawPosition: 'RB',
      team: 'ATL',
      atlasId: '00-0038542',
      atlasRank: 7,
    }),
    row({
      playerKey: '00-0039075',
      status: 'atlas',
      hasAtlas: true,
      name: 'Puka Nacua',
      position: 'WR',
      rawPosition: 'WR',
      team: 'LA',
      atlasId: '00-0039075',
      atlasRank: 11,
    }),
    row({
      playerKey: '00-0034796',
      name: 'Lamar Jackson',
      position: 'QB',
      rawPosition: 'QB',
      team: 'BAL',
    }),
    row({
      playerKey: '00-0035676',
      name: 'A.J. Brown',
      position: 'WR',
      rawPosition: 'WR',
      team: 'NE',
    }),
    row({
      playerKey: '00-0034790',
      name: 'Derwin James Jr.',
      position: '',
      rawPosition: 'FS',
      positionMissing: true,
      positionNote: 'nflverse 位置：FS',
      team: 'LAC',
    }),
    row({
      playerKey: '00-0033040',
      name: 'Tyreek Hill',
      position: 'WR',
      rawPosition: 'WR',
      team: '',
      teamState: 'free_agent',
      teamNote: 'nflverse 历史名录：MIA',
    }),
    row({
      playerKey: '00-0039137',
      name: 'Byron Young',
      position: 'DL',
      rawPosition: 'EDGE',
      team: 'LAR',
    }),
    row({
      playerKey: '00-0038978',
      name: 'Byron Young',
      position: 'DL',
      rawPosition: 'DL',
      team: 'PHI',
    }),
  ];
}

function baseListFixture(overrides = {}) {
  const rows = overrides.rows || baseFixtureRows();
  const counts = {
    all: rows.length,
    atlas: rows.filter((row) => row.status === 'atlas').length,
    baseOnly: rows.filter((row) => row.status === 'base_only').length,
    dst: rows.filter((row) => row.status === 'team_entity').length,
    missingPosition: rows.filter((row) => row.positionMissing).length,
    freeAgentTeam: rows.filter((row) => row.teamState === 'free_agent').length,
    missingTeam: rows.filter((row) => row.teamState === 'missing').length,
  };
  return {
    schema: 'wb04a-base-list-1',
    generatedAt: '2026-12-26T10:00:00Z',
    season: 2026,
    week: 15,
    weekLabel: 'W15',
    scope: 'verified_identity',
    dataVersion: 'dv-elite-1',
    counts,
    sources: [
      {
        id: 'atlas_index',
        type: 'atlas_index',
        label: '球员图鉴索引（atlas-index.json）',
        appliesTo: ['elite', 'rookie', 'salarycap'],
        appliesToLabel: '精英盟 / 新人盟 / 工资帽盟',
        season: 2026,
        weeks: [1, 2, 3, 4, 5],
        observedAt: null,
        timeNote: '时间未提供',
        note: '图鉴球员沿用原索引',
      },
      {
        id: 'snapshot:elite',
        type: 'league_roster_snapshot',
        label: '精英盟 W15 名册快照',
        appliesTo: ['elite'],
        appliesToLabel: '精英盟',
        season: 2026,
        week: 15,
        coverage: 'W15 · 名册快照 40 行',
        observedAt: '2026-12-16T07:30:08.227778+00:00',
        note: '仅确认身份、位置与 D/ST 团队实体',
      },
    ],
    exclusions: {
      parquetOnlyNotListed: 12,
      conflictRecords: 0,
      pendingRecords: 1,
      marketArchive:
        'W13 ESPN 市场归档未纳入基础名单：不展示 ADP、持有率、拍卖价或预计得分，也不参与当前图鉴计分，不得标注为今日更新。',
    },
    rows,
    ...Object.fromEntries(
      Object.entries(overrides).filter(([key]) => key !== 'rows' && key !== 'counts')
    ),
  };
}

function baseResponse(body, status = 200) {
  const isString = typeof body === 'string';
  const text = isString ? body : JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: {},
    text: async () => text,
    json: async () => (isString ? JSON.parse(text) : body),
  };
}

function rowHtml(body, id) {
  const match = new RegExp(
    `<tr[^>]*data-center-row-id="${id.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}"[\\s\\S]*?<\\/tr>`
  ).exec(body);
  return match ? match[0] : '';
}

function bodyIds(html) {
  return [...html.matchAll(/data-center-row-id="([^"]+)"/g)].map((match) => match[1]);
}

test('parseCenterState / centerParamsFor support base scope, filters and base-only sort keys', () => {
  const baseState = Center.parseCenterState(
    '?center=1&centerScope=base&centerBase=dst&pos=D%2FST&centerSort=status&centerDir=desc'
  );
  assert.equal(baseState.scope, 'base');
  assert.deepEqual(baseState.positions, ['D/ST']);
  assert.equal(baseState.baseFilter, 'dst');
  assert.equal(baseState.sortKey, 'status');
  assert.equal(baseState.sortDir, 'desc');

  const baseDefault = Center.parseCenterState('?center=1&centerScope=base');
  assert.equal(baseDefault.scope, 'base');
  assert.equal(baseDefault.sortKey, 'name');
  assert.equal(baseDefault.sortDir, 'asc');
  assert.equal(baseDefault.baseFilter, 'all');
  assert.deepEqual(baseDefault.positions, []);

  const invalid = Center.parseCenterState(
    '?centerScope=weird&centerBase=weird&centerSort=nope&pos=D%2FST'
  );
  assert.equal(invalid.scope, 'atlas');
  assert.equal(invalid.sortKey, 'rank');
  assert.equal(invalid.baseFilter, 'all');
  // WB-09 起图鉴球员（含非法 scope 回退 atlas）正式允许 D/ST，合法的 D/ST 筛选保留
  assert.deepEqual(invalid.positions, ['D/ST']);

  const params = Center.centerParamsFor({
    scope: 'base',
    baseFilter: 'base',
    positions: ['D/ST'],
    team: 'ALL',
    query: 'byron',
    sortKey: 'total',
    sortDir: 'asc',
  });
  assert.deepEqual(params, {
    pos: 'D/ST',
    centerPos: '',
    centerTeam: '',
    q: 'byron',
    centerSort: '',
    centerDir: '',
    centerScope: 'base',
    centerBase: 'base',
  });

  const atlasParams = Center.centerParamsFor({
    scope: 'base',
    baseFilter: 'dst',
    positions: [],
    query: '',
    sortKey: 'name',
    sortDir: 'asc',
  });
  assert.equal(atlasParams.centerScope, 'base');
  assert.equal(atlasParams.centerBase, 'dst');
  assert.equal(atlasParams.centerSort, '');

  const backToAtlas = Center.centerParamsFor({
    scope: 'atlas',
    baseFilter: 'dst',
    positions: ['RB'],
    query: '',
    sortKey: 'name',
    sortDir: 'desc',
  });
  assert.equal(backToAtlas.centerScope, '');
  assert.equal(backToAtlas.centerBase, '');
  assert.equal(backToAtlas.centerSort, 'name');
  assert.equal(backToAtlas.centerDir, 'desc');
});

test('WB-09 D/ST scope regression: atlas accepts D/ST while invalid positions stay empty', () => {
  // 默认 atlas（未指定 centerScope）支持 D/ST，兼容 pos 与 centerPos 两种入口
  const defaultPos = Center.parseCenterState('?center=1&pos=D%2FST');
  assert.equal(defaultPos.scope, 'atlas');
  assert.deepEqual(defaultPos.positions, ['D/ST']);
  const defaultCenterPos = Center.parseCenterState('?center=1&centerPos=D%2FST');
  assert.equal(defaultCenterPos.scope, 'atlas');
  assert.deepEqual(defaultCenterPos.positions, ['D/ST']);
  assert.deepEqual(Center.parseCenterState('?center=1&centerPos=DST').positions, ['D/ST']);

  // 明确指定 atlas 支持 D/ST
  const explicitAtlas = Center.parseCenterState('?centerScope=atlas&pos=D%2FST');
  assert.equal(explicitAtlas.scope, 'atlas');
  assert.deepEqual(explicitAtlas.positions, ['D/ST']);
  const explicitAtlasCenterPos = Center.parseCenterState('?centerScope=atlas&centerPos=D%2FST');
  assert.equal(explicitAtlasCenterPos.scope, 'atlas');
  assert.deepEqual(explicitAtlasCenterPos.positions, ['D/ST']);

  // 非法 scope 回退 atlas 后保留合法 D/ST
  const fallbackPos = Center.parseCenterState('?centerScope=weird&pos=D%2FST');
  assert.equal(fallbackPos.scope, 'atlas');
  assert.deepEqual(fallbackPos.positions, ['D/ST']);
  const fallbackCenterPos = Center.parseCenterState('?centerScope=weird&centerPos=D%2FST');
  assert.equal(fallbackCenterPos.scope, 'atlas');
  assert.deepEqual(fallbackCenterPos.positions, ['D/ST']);

  // 非法位置仍然返回空数组（不因放宽 D/ST 而接受任意值）
  const invalidPos = Center.parseCenterState('?centerScope=atlas&centerPos=XYZ');
  assert.equal(invalidPos.scope, 'atlas');
  assert.deepEqual(invalidPos.positions, []);
  const invalidPosFallback = Center.parseCenterState('?centerScope=weird&pos=XYZ');
  assert.equal(invalidPosFallback.scope, 'atlas');
  assert.deepEqual(invalidPosFallback.positions, []);
  assert.deepEqual(Center.parseCenterState('?center=1&centerPos=XX').positions, []);

  // 基础名单原有 D/ST 功能保持正常
  const basePos = Center.parseCenterState('?centerScope=base&pos=D%2FST');
  assert.equal(basePos.scope, 'base');
  assert.deepEqual(basePos.positions, ['D/ST']);
  const baseFilter = Center.parseCenterState('?centerScope=base&centerBase=dst');
  assert.equal(baseFilter.scope, 'base');
  assert.equal(baseFilter.baseFilter, 'dst');
  assert.deepEqual(baseFilter.positions, []);
});

test('app center=1 base scope loads once on unified entry and renders read-only rows with sources', async (t) => {
  t.after(enableUnifiedView());
  const doc = baseListFixture();
  let baseCalls = 0;
  const h = createAppHarness({
    search: '?center=1&league=elite',
    fetchHook: async (url) => {
      if (!url.includes('center/base-list.json')) return null;
      baseCalls += 1;
      return baseResponse(doc);
    },
  });
  await h.flush();
  assert.equal(baseCalls, 1);
  assert.equal(h.fetchCalls.filter((url) => url.includes('center/base-list.json')).length, 1);
  assert.doesNotMatch(h.el('center-scope-tabs').innerHTML, /data-center-scope="(atlas|base)"/);
  assert.equal(h.el('center-base-filters').hidden, false);
  assert.match(h.el('center-base-filters').innerHTML, /data-center-base-filter="all"/);
  assert.match(h.el('center-summary').textContent, /命中 11 人 · 可排名 4 人/);
  const body = h.el('center-body').innerHTML;
  assert.equal(new Set(bodyIds(body)).size, 11);

  const burrowRow = rowHtml(body, '00-0036442');
  assert.match(burrowRow, /<td class="c-rank">2<\/td>/);
  assert.match(burrowRow, /href="\.\/\?league=elite&amp;player=00-0036442"/);
  assert.match(burrowRow, /data-center-action="player"/);
  assert.doesNotMatch(burrowRow, /data-center-action="base-detail"/);

  for (const row of doc.rows.filter((r) => r.status !== 'atlas')) {
    const html = rowHtml(body, row.playerKey);
    assert.ok(html);
    assert.doesNotMatch(html, /data-center-action="player"|href="[^"]*player=/);
  }

  // non-atlas rows keep rank — and open a read-only base summary instead of an atlas link
  const lamarRow = rowHtml(body, '00-0034796');
  assert.match(lamarRow, /<td class="c-rank">—<\/td>/);
  assert.match(lamarRow, /data-center-action="base-detail" data-center-player-id="00-0034796"/);

  const dstRow = rowHtml(body, 'DST:SF');
  assert.match(dstRow, /data-center-row-status="team_entity"/);
  assert.match(dstRow, /data-center-entity="team_entity"/);
  assert.match(dstRow, /<td class="c-rank">—<\/td>/);
  assert.match(dstRow, /49ers D\/ST/);
  assert.match(dstRow, /D\/ST 团队/);
  assert.match(dstRow, /<span class="atlas-pos-badge">D\/ST<\/span>/);

  // both Byron Young rows remain independent (base_only in fixture); non-atlas rows open a base summary, not an atlas link
  const byronRams = rowHtml(body, '00-0039137');
  const byronEagles = rowHtml(body, '00-0038978');
  assert.match(byronRams, /data-center-action="base-detail" data-center-player-id="00-0039137"/);
  assert.match(byronEagles, /data-center-action="base-detail" data-center-player-id="00-0038978"/);
  assert.notEqual(byronRams, byronEagles);
  assert.doesNotMatch(
    body,
    /data-center-action="player"[^>]*00-0039137|00-0039137[^>]*data-center-action="player"/
  );

  // missing-position, free-agent and base-only status notes stay reachable via the read-only base summary
  h.centerClick({ 'data-center-action': 'base-detail', 'data-center-player-id': '00-0034796' });
  assert.equal(h.el('center-base-detail').hidden, false);
  assert.match(h.el('center-base-detail').innerHTML, /<dt>资料状态<\/dt><dd>仅基础资料<\/dd>/);
  h.centerClick({ 'data-center-action': 'base-detail', 'data-center-player-id': '00-0034790' });
  assert.match(h.el('center-base-detail').innerHTML, /Derwin James Jr\./);
  assert.match(h.el('center-base-detail').innerHTML, /位置缺失（nflverse 位置：FS）/);
  assert.match(h.el('center-base-detail').innerHTML, /data-base-detail="no-atlas"/);
  h.centerClick({ 'data-center-action': 'base-detail', 'data-center-player-id': '00-0033040' });
  assert.match(h.el('center-base-detail').innerHTML, /Tyreek Hill/);
  assert.match(h.el('center-base-detail').innerHTML, /<dt>球队<\/dt><dd>FA<\/dd>/);
  assert.match(h.el('center-base-detail').innerHTML, /自由球员；nflverse 历史名录：MIA/);
  h.centerClick({ 'data-center-action': 'close-base-detail' });
  assert.equal(h.el('center-base-detail').hidden, true);

  const sources = h.el('center-sources-body').innerHTML;
  assert.match(sources, /来源类型：图鉴索引/);
  assert.match(sources, /适用联盟：精英盟 \/ 新人盟 \/ 工资帽盟/);
  assert.match(sources, /观测时间：时间未提供/);
  assert.match(sources, /2026-12-16 07:30:08 UTC/);
  assert.match(sources, /W13 ESPN 市场归档未纳入/);
  assert.match(sources, /资料状态：图鉴可用 4 · 仅基础资料 6 · D\/ST 团队 1 · 总计 11/);
  assert.match(sources, /数据版本 dv-elite-1/);
  assert.match(sources, /未并入：12 条历史名录/);
  // privacy guard: fantasy team names and manager names from league.json never enter the base list UI
  const leagueCfg = JSON.parse(
    fs.readFileSync(path.join(REPO_ROOT, 'preview-fusion', 'data', 'league.json'), 'utf8')
  );
  const privateNames = (leagueCfg.teams || []).flatMap((team) => [
    team?.name,
    ...(team?.managers || []).map((manager) => manager?.name),
  ]);
  for (const name of privateNames.filter(Boolean)) {
    assert.equal(sources.includes(name), false, `base sources must not leak ${name}`);
    assert.equal(body.includes(name), false, `base rows must not leak ${name}`);
  }

  // material filters reuse the cached base document and never clear legacy scope params into the URL
  for (const choice of ['atlas', 'base', 'all']) {
    h.centerClick({ 'data-center-action': 'base-filter', 'data-center-base-filter': choice });
    await h.flush();
    if (choice === 'atlas') {
      assert.equal(bodyIds(h.el('center-body').innerHTML).length, 4);
      assert.match(h.location.search, /centerBase=atlas/);
      assert.doesNotMatch(h.location.search, /centerScope=base/);
    }
    if (choice === 'base') {
      const baseOnlyIds = bodyIds(h.el('center-body').innerHTML);
      assert.equal(baseOnlyIds.length, 6);
      assert.ok(baseOnlyIds.includes('00-0034790'));
      assert.doesNotMatch(h.el('center-body').innerHTML, /data-center-action="player"/);
      assert.match(h.location.search, /centerBase=base/);
    }
  }
  assert.equal(baseCalls, 1);
  assert.deepEqual(bodyIds(h.el('center-body').innerHTML), bodyIds(body));
});

test('app center=1 base scope filters, search, team and D/ST tabs stay deterministic', async (t) => {
  t.after(enableUnifiedView());
  let baseCalls = 0;
  const h = createAppHarness({
    search: '?center=1&league=elite&centerScope=base',
    fetchHook: async (url) => {
      if (!url.includes('center/base-list.json')) return null;
      baseCalls += 1;
      return baseResponse(baseListFixture());
    },
  });
  await h.flush();
  assert.equal(baseCalls, 1);
  // legacy centerScope=base alone opens the unified list ("all"); explicit centerBase=base filters base-only rows
  const ids = () => bodyIds(h.el('center-body').innerHTML);
  const filter = (v) =>
    h.centerClick({
      'data-center-action': 'base-filter',
      'data-center-base-filter': v,
    });
  const reset = () => h.centerClick({ 'data-center-action': 'clear-all' });
  const rows = baseListFixture().rows;
  assert.doesNotMatch(h.location.search, /centerScope=base|centerBase=/);
  // default unified rank order with deterministic id tie-break for the two Byron Young rows and D/ST
  assert.deepEqual(ids(), [
    '00-0039139',
    '00-0036442',
    '00-0038542',
    '00-0039075',
    '00-0033040',
    '00-0034790',
    '00-0034796',
    '00-0035676',
    '00-0038978',
    '00-0039137',
    'DST:SF',
  ]);
  for (const [v, status] of [
    ['dst', 'team_entity'],
    ['base', 'base_only'],
    ['atlas', 'atlas'],
  ]) {
    filter(v);
    assert.deepEqual(
      ids().sort(),
      rows
        .filter((r) => r.status === status)
        .map((r) => r.playerKey)
        .sort()
    );
    assert.match(h.location.search, new RegExp('centerBase=' + v));
    if (v !== 'atlas')
      assert.doesNotMatch(h.el('center-body').innerHTML, /data-center-action="player"/);
    else
      for (const id of ids())
        assert.match(rowHtml(h.el('center-body').innerHTML, id), /data-center-action="player"/);
  }
  filter('dst');
  assert.match(h.el('center-body').innerHTML, /49ers D\/ST/);
  assert.match(h.el('center-body').innerHTML, /D\/ST 团队/);
  assert.match(h.el('center-summary').textContent, /D\/ST · 团队独立排名 · 1 支球队/);
  await h.searchCenter('byron');
  filter('base');
  assert.deepEqual(ids().sort(), ['00-0038978', '00-0039137']);
  filter('atlas');
  assert.deepEqual(ids(), []);
  reset();
  assert.equal(ids().length, 11);
  assert.doesNotMatch(h.location.search, /centerBase=|[?&]q=/);
  const teamSelect = h.el('center-team');
  teamSelect.value = 'PHI';
  h.el('atlas-center').dispatch('change', { target: teamSelect });
  assert.deepEqual(ids(), ['00-0038978']);
  reset();
  h.centerClick({ 'data-center-action': 'pos', 'data-center-pos': 'D/ST' });
  assert.deepEqual(ids(), ['DST:SF']);
  assert.equal(baseCalls, 1);
});

test('app center=1 base failure modes degrade without breaking atlas and retry recovers', async () => {
  let mode = '404';
  let baseCalls = 0;
  const doc = baseListFixture();
  const h = createAppHarness({
    search: '?center=1&league=elite',
    fetchHook: async (url) => {
      if (!url.includes('center/base-list.json')) return null;
      baseCalls += 1;
      if (mode === '404') return baseResponse('base list not provisioned\n', 404);
      if (mode === 'html') return baseResponse('<html><body>not json</body></html>');
      if (mode === 'schema') return baseResponse({ schema: 'wrong', season: 2026, rows: [] });
      return baseResponse(doc);
    },
  });
  await h.flush();
  h.centerClick({ 'data-center-action': 'scope', 'data-center-scope': 'base' });
  await h.flush();
  assert.equal(baseCalls, 1);
  assert.equal(h.el('center-error').hidden, false);
  assert.match(h.el('center-error').innerHTML, /基础名单暂未接入/);
  assert.match(h.el('center-error').innerHTML, /data-center-action="retry-base"/);
  assert.match(h.el('center-body').innerHTML, /基础名单暂未接入/);
  assert.match(h.el('center-summary').textContent, /基础名单尚未就绪/);
  assert.equal(h.el('center-base-filters').hidden, true);

  // returning to atlas stays fully functional
  h.centerClick({ 'data-center-action': 'scope', 'data-center-scope': 'atlas' });
  await h.flush();
  assert.equal(h.el('center-error').hidden, true);
  assert.match(h.el('center-body').innerHTML, /Joe Burrow/);
  assert.doesNotMatch(h.el('center-body').innerHTML, /基础名单/);

  // switching back keeps the error (no automatic retry loop)
  h.centerClick({ 'data-center-action': 'scope', 'data-center-scope': 'base' });
  await h.flush();
  assert.equal(baseCalls, 1);

  // HTML and schema errors are rejected instead of being parsed as data
  mode = 'html';
  h.centerClick({ 'data-center-action': 'retry-base' });
  await h.flush();
  assert.equal(baseCalls, 2);
  assert.match(h.el('center-error').innerHTML, /数据格式异常/);
  assert.match(h.el('center-body').innerHTML, /数据格式异常/);
  assert.equal(h.el('center-error').hidden, false);

  mode = 'schema';
  h.centerClick({ 'data-center-action': 'retry-base' });
  await h.flush();
  assert.equal(baseCalls, 3);
  assert.match(h.el('center-error').innerHTML, /字段不符合约定/);

  mode = 'ok';
  h.centerClick({ 'data-center-action': 'retry-base' });
  await h.flush();
  assert.equal(baseCalls, 4);
  assert.equal(h.el('center-error').hidden, true);
  assert.equal(h.el('center-base-filters').hidden, false);
  assert.match(h.el('center-body').innerHTML, /Lamar Jackson/);
  assert.match(h.el('center-status').textContent, /基础名单已加载：11 条/);
});

test('app center=1 base scope league switch isolates data and drops stale responses', async (t) => {
  t.after(enableUnifiedView());
  const rookieRows = [
    {
      playerKey: '00-0099999',
      entityType: 'player',
      status: 'base_only',
      hasAtlas: false,
      name: 'Rookie Only',
      position: 'QB',
      rawPosition: 'QB',
      team: 'NYJ',
      teamState: 'active',
      espnId: '999',
    },
  ];
  let baseCalls = 0;
  let releaseElite = null;
  const h = createAppHarness({
    search: '?center=1&league=elite&centerScope=base',
    fetchHook: (url) => {
      if (!url.includes('center/base-list.json')) return null;
      baseCalls += 1;
      if (baseCalls === 1) {
        return new Promise((resolve) => {
          releaseElite = () =>
            resolve(baseResponse(baseListFixture({ dataVersion: 'dv-elite-1' })));
        });
      }
      return Promise.resolve(
        baseResponse(baseListFixture({ dataVersion: 'dv-rookie-1', rows: rookieRows }))
      );
    },
  });
  await h.flush();
  assert.equal(baseCalls, 1);
  assert.match(h.el('center-base-filters').innerHTML, /正在加载资料分类/);
  assert.doesNotMatch(h.el('center-base-filters').innerHTML, /data-center-base-filter=/);
  assert.match(h.el('center-body').innerHTML, /Joe Burrow/);

  await h.clickLeague('rookie');
  assert.equal(baseCalls, 2);
  assert.match(h.el('center-body').innerHTML, /Rookie Only/);
  assert.match(h.el('center-sources-body').innerHTML, /数据版本 dv-rookie-1/);
  assert.match(h.location.search, /league=rookie/);
  assert.doesNotMatch(h.location.search, /centerScope=base/);

  // late elite response must not overwrite the rookie view
  assert.equal(typeof releaseElite, 'function');
  releaseElite();
  await h.flush();
  await flush(10);
  assert.match(h.el('center-body').innerHTML, /Rookie Only/);
  assert.doesNotMatch(h.el('center-body').innerHTML, /Lamar Jackson/);
  assert.match(h.el('center-sources-body').innerHTML, /数据版本 dv-rookie-1/);
  assert.doesNotMatch(h.el('center-sources-body').innerHTML, /dv-elite-1/);
  assert.match(h.location.search, /league=rookie/);
});

test('app center=1 base scope keeps rules retry separate from base retry', async (t) => {
  t.after(enableUnifiedView());
  const index = makeAppIndex();
  const doc = baseListFixture();
  let failBase = true;
  let baseCalls = 0;
  const h = createAppHarness({
    search: '?center=1&league=elite&centerScope=base',
    index,
    fetchHook: async (url) => {
      if (!url.includes('center/base-list.json')) return null;
      baseCalls += 1;
      if (failBase) return baseResponse('down', 500);
      return baseResponse(doc);
    },
  });
  await h.flush();
  assert.equal(baseCalls, 1);
  assert.match(h.el('center-base-filters').innerHTML, /基础资料暂不可用.*retry-base/);
  assert.match(h.el('center-body').innerHTML, /Joe Burrow/);
  assert.doesNotMatch(h.el('center-error').innerHTML, /data-center-action="retry"/);
  const rulesCallsBefore = h.storeCalls.length;
  failBase = false;
  h.centerClick({ 'data-center-action': 'retry-base' });
  h.centerClick({ 'data-center-action': 'retry-base' });
  await h.flush();
  assert.equal(baseCalls, 2);
  assert.equal(h.storeCalls.length, rulesCallsBefore);
  assert.doesNotMatch(h.el('center-base-filters').innerHTML, /retry-base/);
  assert.match(h.el('center-base-filters').innerHTML, /data-center-base-filter="all"/);
  assert.equal(bodyIds(h.el('center-body').innerHTML).length, 11);
  assert.equal(h.el('center-error').hidden, true);
  assert.match(h.el('center-body').innerHTML, /Joe Burrow/);
  assert.match(h.el('center-body').innerHTML, /Lamar Jackson/);
});

test('draft mode controller: 两级视图、按需比较勾选、托盘显示姓名位置与渐进渲染', () => {
  const harness = createCenterHarness({
    initial: {
      scope: 'recap',
      league: 'elite',
      positions: [],
      query: '',
      sortKey: 'rank',
      sortDir: 'asc',
    },
  });
  const rows = [];
  for (let i = 1; i <= 300; i += 1) {
    rows.push({
      sourcePlayerId: `p${i}`,
      name: `Prospect ${i}`,
      position: i % 2 ? 'QB' : 'WR',
      eligiblePositions: [i % 2 ? 'QB' : 'WR'],
      teamAtCaptured: 'CIN',
      rawRank: i,
      displayRank: i,
      adp: i === 1 ? 0 : null,
      referencePrice: null,
      currency: 'USD',
    });
  }
  const recapDoc = {
    schema: 'wb04b3-recap-1',
    state: 'ok',
    leagues: {
      elite: {
        leagueId: '101',
        name: '精英盟',
        draftType: 'SNAKE',
        pickCount: 2,
        teamCount: 2,
        rounds: 1,
        reconciliation: { reconciled: true, diffs: [] },
        events: [
          {
            sourceEventId: 'e1',
            sourceOrder: 1,
            overallPickNumber: 1,
            roundId: 1,
            roundPickNumber: 1,
            playerName: 'Bijan Robinson',
            position: 'RB',
            teamName: 'Team One',
            espnPlayerId: '1',
            hasAtlas: false,
          },
          {
            sourceEventId: 'e2',
            sourceOrder: 2,
            overallPickNumber: 2,
            roundId: 1,
            roundPickNumber: 2,
            playerName: 'JaMarr Chase',
            position: 'WR',
            teamName: 'Team Two',
            espnPlayerId: '2',
            hasAtlas: false,
          },
        ],
      },
    },
  };
  const updateDraft = (scope) => {
    harness.ctrl.update({
      index: sampleIndex(),
      league: 'elite',
      leagueName: '精英盟',
      rulesState: 'ready',
      rulesMode: 'snapshot',
      recap: { status: 'ready', doc: recapDoc },
      snapshot: {
        status: 'ready',
        doc: {
          schema: 'wb04b3-snapshot-query-1',
          state: 'ok',
          snapshotId: 'snap-1',
          header: {
            season: 2027,
            leagueId: '101',
            draftType: 'SNAKE',
            scoringProfile: 'PPR_1QB',
            capturedAtUTC: '2027-08-01T10:00:00Z',
            sourceAsOf: '2027-08-01T09:00:00Z',
            displayScope: { surfaces: ['public-center'], fields: ['displayRank', 'adp'] },
          },
          rows,
        },
      },
    });
    harness.click({ 'data-center-action': 'scope', 'data-center-scope': scope });
  };

  updateDraft('recap');
  const tabs = harness.el('center-scope-tabs').innerHTML;
  assert.match(tabs, /data-center-action="mode" data-center-mode="draft" aria-pressed="true"/);
  assert.match(tabs, /data-center-mode="season" aria-pressed="false"/);
  assert.match(tabs, /data-center-scope="recap" aria-pressed="true"/);
  assert.match(tabs, /data-center-scope="rank" aria-pressed="false"/);
  assert.match(harness.el('center-recap-panel').innerHTML, /Bijan Robinson/);
  // 比较托盘关闭时不显示左侧勾选框
  assert.doesNotMatch(harness.el('center-recap-panel').innerHTML, /compare-check/);
  harness.click({ 'data-center-action': 'compare-toggle' });
  assert.equal(harness.el('center-compare-tray').hidden, false);
  harness.click({
    'data-center-action': 'compare-check',
    'data-base-key': 'espn:1',
    'data-name': 'Bijan Robinson',
    'data-pos': 'RB',
  });
  assert.match(harness.el('center-recap-panel').innerHTML, /data-center-action="compare-check"/);
  assert.match(harness.el('center-compare-tray').innerHTML, /Bijan Robinson/);
  assert.match(harness.el('center-compare-tray').textContent, /Bijan Robinson（RB）/);
  assert.doesNotMatch(harness.el('center-compare-tray').textContent, /espn:1/);
  harness.click({ 'data-center-action': 'clear-compare' });
  assert.doesNotMatch(harness.el('center-compare-tray').textContent, /Bijan Robinson/);
  harness.click({ 'data-center-action': 'close-compare' });
  assert.equal(harness.el('center-compare-tray').hidden, true);

  // 2027 排名：默认渐进渲染前 120 行，DOM 不一次生成 300 行；滚动后追加
  harness.click({ 'data-center-action': 'scope', 'data-center-scope': 'rank' });
  const rankHtml = harness.el('center-recap-panel').innerHTML;
  assert.match(rankHtml, /蛇形选秀设置/);
  assert.match(rankHtml, /data-snake-pick="5"[^>]*>第 5 轮 · #65/);
  const rowCount = (rankHtml.match(/center-snapshot-row/g) || []).length;
  assert.ok(rowCount > 0 && rowCount <= 120, `expected <=120 rows, got ${rowCount}`);
  assert.match(rankHtml, /data-progressive-more="true"/);
  assert.match(rankHtml, /data-snake-line="1"/);
  assert.match(
    harness.el('center-scope-tabs').innerHTML,
    /data-center-scope="rank" aria-pressed="true"/
  );

  // 切换回赛季模式保留共享搜索与位置筛选
  harness.search('Prospect');
  harness.click({ 'data-center-action': 'pos', 'data-center-pos': 'QB' });
  harness.click({ 'data-center-action': 'mode', 'data-center-mode': 'season' });
  assert.equal(harness.calls.state.at(-1).centerScope, '');
  assert.equal(harness.calls.state.at(-1).q, 'Prospect');
  assert.equal(harness.calls.state.at(-1).pos, 'QB');
  assert.match(
    harness.el('center-scope-tabs').innerHTML,
    /data-center-mode="season" aria-pressed="true"/
  );
  assert.match(
    harness.el('center-scope-tabs').innerHTML,
    /data-center-scope="atlas" aria-pressed="true"/
  );
});

test('app draft mode requests recap by league/q, snapshot by league, and never loads base-list for draft scopes', async () => {
  const recapDoc = {
    schema: 'wb04b3-recap-1',
    state: 'ok',
    leagues: {
      salarycap: {
        leagueId: '1677762573',
        draftType: 'AUCTION',
        pickCount: 0,
        teamCount: 14,
        rounds: 19,
        reconciliation: { reconciled: true, diffs: [] },
        events: [],
      },
      elite: {
        leagueId: '1669256142',
        draftType: 'SNAKE',
        pickCount: 0,
        teamCount: 16,
        rounds: 21,
        reconciliation: { reconciled: true, diffs: [] },
        events: [],
      },
    },
  };
  const snapDoc = {
    schema: 'wb04b3-snapshot-query-1',
    state: 'empty',
    reason: 'no_snapshot_for_query',
    rows: [],
  };
  const h = createAppHarness({
    search: '?center=1&league=elite&centerScope=recap&centerLeague=salarycap',
    fetchHook: async (text) => {
      if (text.includes('draft-recap-2026.json'))
        return { ok: true, status: 200, text: async () => JSON.stringify(recapDoc) };
      if (text.includes('draft-snapshot-2027.json'))
        return { ok: true, status: 200, text: async () => JSON.stringify(snapDoc) };
      return null;
    },
  });
  await h.flush();
  const recapCalls = () => h.fetchCalls.filter((u) => u.includes('draft-recap-2026.json'));
  assert.equal(recapCalls().length, 1);
  assert.match(recapCalls()[0], /league=salarycap/);
  assert.equal(h.fetchCalls.filter((u) => u.includes('center/base-list.json')).length, 0);
  assert.match(h.el('center-recap-panel').innerHTML, /全盟合计/);

  await h.searchCenter('Josh');
  await h.flush();
  assert.ok(recapCalls().some((u) => u.includes('league=salarycap') && u.includes('q=Josh')));
  assert.equal(h.fetchCalls.filter((u) => u.includes('center/base-list.json')).length, 0);

  // 复盘内切联盟应按新联盟重新请求
  h.centerClick({
    'data-center-action': 'recap-league',
    'data-recap-league': 'elite',
  });
  await h.flush();
  assert.ok(recapCalls().some((u) => u.includes('league=elite')));

  // 切 2027 排名：仅快照请求，按当前联盟；不请求整份基础名单
  h.centerClick({ 'data-center-action': 'scope', 'data-center-scope': 'rank' });
  await h.flush();
  assert.ok(h.fetchCalls.some((u) => u.includes('draft-snapshot-2027.json?league=elite')));
  assert.equal(h.fetchCalls.filter((u) => u.includes('center/base-list.json')).length, 0);
  assert.match(h.el('center-recap-panel').innerHTML, /选秀快照尚未录入/);
});

test('Season search combines aliases, initials, team and position filters', () => {
  const rows = [
    { name: 'Jaxon Smith-Njigba', team: 'SEA', pos: 'WR' },
    { name: 'Jahmyr Gibbs', team: 'DET', pos: 'RB' },
  ];
  for (const query of ['SEA JSN', '恩吉巴', 'JSN WR']) {
    assert.deepEqual(Center.filterCenterRows(rows, { query }), [rows[0]]);
  }
  assert.deepEqual(Center.filterCenterRows(rows, { query: '吉布斯 DET' }), [rows[1]]);
  assert.deepEqual(Center.filterCenterRows(rows, { query: 'JSN', team: 'DET' }), []);
});
