import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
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
globalThis.JFFLAtlasRadar = {
  renderDualRadarMarkup: () => '<div class="radar-stub">radar</div>',
  bindRadarInteractions: () => {},
};
globalThis.JFFLAtlasKCards = { renderKickerCardsMarkup: () => '<div class="k-stub">k</div>' };
globalThis.JFFLAtlasOffensePanels = {
  renderOffensePanelMarkup: () => '<div class="off-stub">off</div>',
  bindOffensePanelInteractions: () => {},
};
globalThis.JFFLAtlasDefenseKPanels = {
  renderDefenseKPanelMarkup: () => '<div class="def-stub">def</div>',
  bindDefenseKPanelInteractions: () => {},
};
globalThis.JFFLRuleViewer = { mount: () => {} };
globalThis.location = { search: '', href: 'http://localhost/atlas/' };
globalThis.history = { replaceState: () => {} };
globalThis.addEventListener = () => {};
globalThis.document = {
  readyState: 'loading',
  addEventListener: () => {},
  querySelector: () => null,
};
let nav,
  updates = 0,
  restored,
  pop;
globalThis.JFFLAtlasCenterList = {
  createCenterList(options) {
    nav = options.onPlayerNavigate;
    return {
      update() {
        updates++;
      },
      restore(v) {
        restored = v;
      },
    };
  },
};
const AtlasApp = require('../../preview-fusion/atlas/app.js');

class FakeEl {
  constructor() {
    this._html = '';
    this._text = '';
    this.hidden = false;
    this.value = '';
    this.listeners = {};
    this.attrs = {};
    this._childCache = {};
  }
  set innerHTML(value) {
    this._html = String(value);
    this._text = '';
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
  addEventListener(type, fn) {
    (this.listeners[type] ||= []).push(fn);
  }
  dispatch(type, event = {}) {
    for (const fn of this.listeners[type] || []) fn(event);
  }
  setAttribute(name, value) {
    this.attrs[name] = String(value);
  }
  getAttribute(name) {
    return this.attrs[name] ?? null;
  }
  querySelector() {
    return new FakeEl();
  }
  querySelectorAll(selector) {
    if (this._childCache[selector]) return this._childCache[selector];
    const out = [];
    const pushMatches = (regex, attr) => {
      let match;
      while ((match = regex.exec(this._html))) {
        const el = new FakeEl();
        el.attrs[attr] = match[1];
        out.push(el);
      }
    };
    if (selector === 'tr[data-player-id]')
      pushMatches(/data-player-id="([^"]+)"/g, 'data-player-id');
    else if (selector === '[data-atlas-league]')
      pushMatches(/data-atlas-league="([^"]+)"/g, 'data-atlas-league');
    else if (selector === '[data-pos]') pushMatches(/data-pos="([^"]+)"/g, 'data-pos');
    else if (selector === '[data-subpos]') pushMatches(/data-subpos="([^"]+)"/g, 'data-subpos');
    this._childCache[selector] = out;
    return out;
  }
}

const IDS = [
  '#atlas-center',
  '#atlas-controls',
  '#atlas-workspace',
  '#atlas-list-panel',
  '#atlas-list-toggle',
  '#atlas-prev',
  '#atlas-next',
  '#atlas-counter',
  '#atlas-return',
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
];

const RULES_ELITE = { 'Pass Yds': 0.04, 'Pass TD': 12.345, 'Pass INT': -2, 'Rec Yds': 0.1 };
const RULES_ROOKIE = { 'Pass Yds': 0.04, 'Pass TD': 6, 'Pass INT': -2, 'Rec Yds': 0.1 };
const RULES_CAP = { 'Pass Yds': 0.04, 'Pass TD': 0, 'Pass INT': -3, 'Rec Yds': 0.1 };

function makeIndex(overrides = {}) {
  return {
    season: 2026,
    defaultLeague: 'elite',
    weeksReg: [1],
    positions: {
      QB: { shard: 'players-qb.json', count: 3, label: '四分卫', axes: [] },
      RB: { shard: 'players-rb.json', count: 1, label: '跑卫', axes: [] },
    },
    scoringByLeague: {
      elite: { slug: 'elite', name: '精英盟', shortName: '精英', rules: RULES_ELITE },
      rookie: { slug: 'rookie', name: '新人盟', shortName: '新人', rules: RULES_ROOKIE },
      salarycap: { slug: 'salarycap', name: '工资帽盟', shortName: '工资帽', rules: RULES_CAP },
    },
    roster: [
      {
        id: 'p1',
        name: 'Alpha',
        pos: 'QB',
        rawPos: 'QB',
        team: 'KC',
        games: 10,
        scoresByLeague: {
          elite: { total: 123.45, ppg: 12.35, p25: 10, p90: 20, games: 10 },
          rookie: { total: 50, ppg: 5, p25: 4, p90: 8, games: 10 },
          salarycap: { total: 0, ppg: 0, p25: 0, p90: 0, games: 10 },
        },
      },
      {
        id: 'p2',
        name: 'Bravo',
        pos: 'QB',
        rawPos: 'QB',
        team: 'KC',
        games: 10,
        scoresByLeague: {
          elite: { total: 90, ppg: 9, p25: 8, p90: 12, games: 10 },
          rookie: { total: 30, ppg: 3, p25: 2, p90: 5, games: 10 },
          salarycap: { total: -3, ppg: -0.3, p25: -1, p90: 0, games: 10 },
        },
      },
      {
        id: 'p3',
        name: 'Charlie',
        pos: 'QB',
        rawPos: 'QB',
        team: 'KC',
        games: 10,
        scoresByLeague: {
          elite: { total: 80, ppg: 8, p25: 7, p90: 10, games: 10 },
          rookie: { total: -2, ppg: -0.2, p25: -1, p90: 0, games: 10 },
        },
      },
    ],
    ...overrides,
  };
}

function makeShardQb(overrides = {}) {
  return {
    season: 2026,
    position: 'QB',
    axes: [{ key: 'pass_yds_pg', label: '传球码', group: 'basic' }],
    players: [
      {
        id: 'p1',
        name: 'Alpha',
        position: 'QB',
        rawPosition: 'QB',
        team: 'KC',
        games: 10,
        weekly: Array.from({ length: 10 }, () => ({
          week: 1,
          opp: 'BAL',
          counts: { pass_td: 1 },
        })),
      },
      {
        id: 'p2',
        name: 'Bravo',
        position: 'QB',
        rawPosition: 'QB',
        team: 'KC',
        games: 10,
        weekly: [{ week: 1, opp: 'BAL', counts: { pass_int: 1 } }],
      },
      {
        id: 'p3',
        name: 'Charlie',
        position: 'QB',
        rawPosition: 'QB',
        team: 'KC',
        games: 0,
        weekly: [],
      },
    ],
    ...overrides,
  };
}

function makeShardRb() {
  return {
    season: 2026,
    position: 'RB',
    axes: [{ key: 'carries_pg', label: '冲球', group: 'basic' }],
    players: [
      {
        id: 'r1',
        name: 'Delta',
        position: 'RB',
        rawPosition: 'RB',
        team: 'KC',
        games: 10,
        weekly: [{ week: 1, opp: 'BAL', counts: { rush_yards: 10 } }],
      },
    ],
  };
}

function flush() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

async function flushAll(rounds = 6) {
  for (let i = 0; i < rounds; i += 1) await flush();
}

function createHarness({ index = makeIndex(), shards = {}, storeGet, fetchHook } = {}) {
  const els = Object.fromEntries(IDS.map((id) => [id, new FakeEl()]));
  const doc = {
    readyState: 'complete',
    addEventListener: () => {},
    querySelector: (sel) => els[sel] || null,
  };
  globalThis.document = doc;
  const fetchCalls = [];
  globalThis.fetch = async (url) => {
    fetchCalls.push(String(url));
    if (fetchHook) {
      const hooked = await fetchHook(String(url));
      if (hooked) return hooked;
    }
    if (String(url).includes('atlas-index.json'))
      return { ok: true, status: 200, json: async () => index };
    const m = /players-([a-z]+)\.json/.exec(String(url));
    if (m) {
      const key = m[1].toUpperCase();
      const shard = shards[key];
      if (!shard) return { ok: false, status: 404, json: async () => ({}) };
      return { ok: true, status: 200, json: async () => shard };
    }
    return { ok: false, status: 404, json: async () => ({}) };
  };
  const focusHandlers = [];
  globalThis.addEventListener = (type, fn) => {
    if (type === 'focus') focusHandlers.push(fn);
    if (type === 'popstate') pop = fn;
  };
  globalThis.JFFLScoringStore = {
    get:
      storeGet ||
      (async (info) => {
        const entry = index.scoringByLeague?.[info.slug];
        return {
          slug: info.slug,
          season: index.season,
          rules: entry?.rules || {},
          source: 'test',
        };
      }),
  };
  AtlasApp.initAtlas();
  return {
    els,
    index,
    fetchCalls,
    flush: flushAll,
    clickLeague(slug) {
      const btn = els['#atlas-league-bar']
        .querySelectorAll('[data-atlas-league]')
        .find((el) => el.getAttribute('data-atlas-league') === slug);
      assert.ok(btn, `league tab ${slug} exists`);
      btn.dispatch('click');
    },
    selectRow(id) {
      const row = els['#atlas-roster-body']
        .querySelectorAll('tr[data-player-id]')
        .find((el) => el.getAttribute('data-player-id') === id);
      assert.ok(row, `roster row ${id} exists`);
      row.dispatch('click');
    },
    triggerFocus() {
      for (const fn of focusHandlers) fn();
    },
  };
}

test('first open selects default league and renders its own score', async () => {
  const h = createHarness({ shards: { QB: makeShardQb() } });
  await h.flush();
  h.els['#atlas-list-toggle'].dispatch('click');
  assert.match(
    h.els['#atlas-league-bar'].innerHTML,
    /class="ls-tab active"[^>]*data-atlas-league="elite"/
  );
  assert.match(h.els['#atlas-roster-body'].innerHTML, /123\.45/);
  assert.match(h.els['#atlas-spotlight'].innerHTML, /Alpha/);
  assert.match(h.els['#atlas-spotlight'].innerHTML, /123\.45/);
});

test('missing rookie scores never fall back to elite 123.45 and keep roster usable', async () => {
  const index = makeIndex();
  index.roster[0].scoresByLeague = { elite: { total: 123.45, games: 10 } };
  const h = createHarness({
    index,
    shards: { QB: makeShardQb() },
    storeGet: async (info) => ({
      slug: info.slug,
      season: 2026,
      rules: info.slug === 'rookie' ? {} : index.scoringByLeague[info.slug]?.rules || {},
      source: 'test',
    }),
  });
  await h.flush();
  h.els['#atlas-list-toggle'].dispatch('click');
  h.clickLeague('rookie');
  await h.flush();
  assert.doesNotMatch(h.els['#atlas-roster-body'].innerHTML, /123\.45/);
  assert.match(h.els['#atlas-roster-body'].innerHTML, /Alpha/);
  assert.match(h.els['#atlas-roster-body'].innerHTML, /—/);
  assert.match(h.els['#atlas-spotlight'].innerHTML, /当前联盟计分规则暂不可用/);
  h.selectRow('p1');
  await h.flush();
  assert.match(h.els['#atlas-spotlight'].innerHTML, /Alpha/);
  assert.match(h.els['#atlas-spotlight'].innerHTML, /KC/);
  assert.doesNotMatch(h.els['#atlas-spotlight'].innerHTML, /123\.45/);
  assert.doesNotMatch(h.els['#atlas-spotlight'].innerHTML, /radar-stub/);
  assert.doesNotMatch(h.els['#atlas-spotlight'].innerHTML, /atlas-weekly-strip/);
});

test('missing rookie summary recovers from trusted rookie rules and weekly stats only', async () => {
  const index = makeIndex();
  index.roster[0].scoresByLeague = { elite: { total: 123.45, games: 10 } };
  const h = createHarness({ index, shards: { QB: makeShardQb() } });
  await h.flush();
  h.els['#atlas-list-toggle'].dispatch('click');
  h.clickLeague('rookie');
  await h.flush();
  assert.doesNotMatch(h.els['#atlas-roster-body'].innerHTML, /123\.45/);
  assert.match(h.els['#atlas-roster-body'].innerHTML, /60\.00/);
  h.selectRow('p1');
  await h.flush();
  assert.match(h.els['#atlas-spotlight'].innerHTML, /60\.00/);
  assert.doesNotMatch(h.els['#atlas-spotlight'].innerHTML, /123\.45/);
});

test('salarycap keeps zero and negative scores while missing stays last', async () => {
  const index = makeIndex();
  index.roster[0].scoresByLeague = { elite: { total: 123.45, games: 10 } };
  index.roster[1].scoresByLeague = { elite: { total: 90, games: 10 } };
  index.roster[2].scoresByLeague = { elite: { total: 80, games: 10 } };
  const h = createHarness({ index, shards: { QB: makeShardQb() } });
  await h.flush();
  h.els['#atlas-list-toggle'].dispatch('click');
  h.clickLeague('salarycap');
  await h.flush();
  const html = h.els['#atlas-roster-body'].innerHTML;
  const order = [...html.matchAll(/data-player-id="([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(order, ['p1', 'p2', 'p3']);
  assert.match(html, /0\.00/);
  assert.match(html, /-3\.00/);
  assert.match(html, /—/);
});

test('rule revision hides old summary while recomputing and recovers when shards load', async () => {
  const index = makeIndex();
  index.roster.push({
    id: 'r1',
    name: 'Delta',
    pos: 'RB',
    rawPos: 'RB',
    team: 'KC',
    games: 10,
    scoresByLeague: { elite: { total: 40, games: 10 } },
  });
  let phase = 0;
  const rbShard = makeShardRb();
  let releaseRb;
  const rbReady = new Promise((resolve) => {
    releaseRb = resolve;
  });
  const h = createHarness({
    index,
    shards: { QB: makeShardQb(), RB: rbShard },
    fetchHook: async (url) => {
      if (url.includes('players-rb.json') && phase === 1) {
        await rbReady;
        return { ok: true, status: 200, json: async () => rbShard };
      }
      return null;
    },
    storeGet: async (info) => ({
      slug: info.slug,
      season: 2026,
      rules: info.slug === 'elite' && phase === 1 ? { ...RULES_ELITE, 'Pass TD': 9 } : RULES_ELITE,
      source: 'test',
    }),
  });
  await h.flush();
  h.els['#atlas-list-toggle'].dispatch('click');
  assert.match(h.els['#atlas-roster-body'].innerHTML, /123\.45/);
  phase = 1;
  h.triggerFocus();
  await h.flush();
  assert.match(h.els['#atlas-spotlight'].innerHTML, /计算中/);
  assert.doesNotMatch(h.els['#atlas-roster-body'].innerHTML, /123\.45/);
  releaseRb();
  await h.flush();
  assert.match(h.els['#atlas-roster-body'].innerHTML, /90\.00/);
});

test('dynamic recompute failure shows unavailable and keeps switching usable', async () => {
  const index = makeIndex();
  index.roster[0].scoresByLeague = { elite: { total: 123.45, games: 10 } };
  index.roster.push({
    id: 'r1',
    name: 'Delta',
    pos: 'RB',
    rawPos: 'RB',
    team: 'KC',
    games: 10,
    scoresByLeague: { elite: { total: 40, games: 10 } },
  });
  const h = createHarness({
    index,
    shards: { QB: makeShardQb() },
    storeGet: async (info) => ({
      slug: info.slug,
      season: 2026,
      rules:
        info.slug === 'rookie'
          ? { ...RULES_ROOKIE, 'Pass TD': 9 }
          : index.scoringByLeague[info.slug]?.rules || {},
      source: 'test',
    }),
    fetchHook: async (url) => {
      if (url.includes('players-rb.json'))
        return { ok: false, status: 500, json: async () => ({}) };
      return null;
    },
  });
  await h.flush();
  h.els['#atlas-list-toggle'].dispatch('click');
  h.clickLeague('rookie');
  await h.flush();
  assert.match(h.els['#atlas-spotlight'].innerHTML, /当前联盟得分暂不可用/);
  assert.doesNotMatch(h.els['#atlas-roster-body'].innerHTML, /123\.45/);
  h.clickLeague('elite');
  await h.flush();
  assert.match(h.els['#atlas-roster-body'].innerHTML, /123\.45/);
});

test('rapid league switching ignores late responses and keeps list/detail consistent', async () => {
  let resolveRookie;
  const rookiePending = new Promise((resolve) => {
    resolveRookie = resolve;
  });
  const index = makeIndex();
  const h = createHarness({
    index,
    shards: { QB: makeShardQb() },
    storeGet: async (info) => {
      if (info.slug === 'rookie') await rookiePending;
      return {
        slug: info.slug,
        season: 2026,
        rules: index.scoringByLeague[info.slug]?.rules || {},
        source: 'test',
      };
    },
  });
  await h.flush();
  h.els['#atlas-list-toggle'].dispatch('click');
  h.clickLeague('rookie');
  await h.flush();
  h.clickLeague('salarycap');
  await h.flush();
  resolveRookie();
  await h.flush();
  assert.match(
    h.els['#atlas-league-bar'].innerHTML,
    /class="ls-tab active"[^>]*data-atlas-league="salarycap"/
  );
  assert.match(h.els['#atlas-roster-body'].innerHTML, /-3\.00/);
  assert.doesNotMatch(h.els['#atlas-roster-body'].innerHTML, /50\.00/);
  h.selectRow('p1');
  await h.flush();
  assert.match(h.els['#atlas-spotlight'].innerHTML, /工资帽/);
});

test('same-league rule revision does not reuse old position cache', async () => {
  let revision = 1;
  const index = makeIndex();
  const h = createHarness({
    index,
    shards: { QB: makeShardQb() },
    storeGet: async (info) => ({
      slug: info.slug,
      season: 2026,
      rules:
        revision === 1
          ? index.scoringByLeague[info.slug].rules
          : { ...index.scoringByLeague[info.slug].rules, 'Pass TD': info.slug === 'elite' ? 9 : 6 },
      source: 'test',
    }),
  });
  await h.flush();
  h.els['#atlas-list-toggle'].dispatch('click');
  assert.match(h.els['#atlas-roster-body'].innerHTML, /123\.45/);
  revision = 2;
  h.triggerFocus();
  await h.flush();
  assert.match(h.els['#atlas-roster-body'].innerHTML, /90\.00/);
  h.selectRow('p1');
  await h.flush();
  assert.match(h.els['#atlas-spotlight'].innerHTML, /90\.00/);
});

test('Roster navigation starts with the list expanded', async (t) => {
  const previous = globalThis.location;
  t.after(() => {
    globalThis.location = previous;
  });
  globalThis.location = new URL('http://localhost/atlas/?roster=1');
  const h = createHarness({ shards: { QB: makeShardQb() } });
  await h.flush();
  assert.equal(h.els['#atlas-list-panel'].hidden, false);
  assert.equal(h.els['#atlas-list-toggle'].getAttribute('aria-expanded'), 'true');
  assert.match(h.els['#atlas-roster-body'].innerHTML, /Alpha/);
});

test('WB12 profile starts wide, toggles roster and navigates within the list', async () => {
  const h = createHarness({ shards: { QB: makeShardQb() } });
  await h.flush();
  const el = h.els,
    button = el['#atlas-list-toggle'];
  assert.equal(el['#atlas-list-panel'].hidden, true);
  assert.equal(button.getAttribute('aria-expanded'), 'false');
  assert.doesNotMatch(el['#atlas-roster-body'].innerHTML, /Alpha/);
  button.dispatch('click');
  assert.match(el['#atlas-roster-body'].innerHTML, /Alpha/);
  assert.equal(el['#atlas-list-panel'].hidden, false);
  button.dispatch('click');
  assert.equal(el['#atlas-list-panel'].hidden, true);
  assert.equal(el['#atlas-prev'].disabled, true);
  el['#atlas-next'].dispatch('click');
  await h.flush();
  assert.match(el['#atlas-counter'].textContent, /^2 /);
  el['#atlas-prev'].dispatch('click');
  await h.flush();
  assert.match(el['#atlas-spotlight'].innerHTML, /Alpha/);
});

test('WB12 R1.1 three inline trips reuse one index, shard and center table', async () => {
  const location = (globalThis.location = new URL('http://localhost/atlas/?center=1&league=elite'));
  globalThis.scrollTo = () => {};
  globalThis.scrollY = 680;
  globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 0);
  let prev;
  const history = (globalThis.history = {
    length: 1,
    replaceState(s, _, u) {
      this.state = s;
      location.href = u;
    },
    pushState(s, k, u) {
      prev = [this.state, location.href];
      this.length++;
      this.replaceState(s, k, u);
    },
    back() {
      this.replaceState(prev[0], '', prev[1]);
      pop({ state: this.state });
    },
  });
  const h = createHarness({ shards: { QB: makeShardQb() } });
  await h.flush();
  assert.ok(updates > 0);
  const initial = updates;
  const link = { href: 'http://localhost/atlas/?league=elite&player=p1' };
  const context = { candidates: ['p1', 'p2'], offset: 12 };
  nav(
    'p1',
    context,
    {
      button: 0,
      ctrlKey: true,
      preventDefault() {
        assert.fail();
      },
    },
    link
  );
  assert.equal(location.searchParams.get('center'), '1');
  for (let i = 0; i < 3; i++) {
    let intercepted = false;
    nav(
      'p1',
      context,
      {
        button: 0,
        preventDefault() {
          intercepted = true;
        },
      },
      link
    );
    assert.ok(intercepted);
    await h.flush();
    assert.equal(h.els['#atlas-list-panel'].hidden, true);
    assert.equal(h.els['#atlas-center'].hidden, true);
    assert.match(h.els['#atlas-spotlight'].innerHTML, /Alpha/);
    assert.equal(h.els['#atlas-roster-body'].innerHTML, '');
    const forward = [history.state, location.href];
    history.back();
    await h.flush();
    assert.equal(restored.scrollY, 680);
    assert.equal(restored.offset, 12);
    assert.equal(h.els['#atlas-center'].hidden, false);
    assert.equal(updates, initial);
    if (i === 0) {
      history.replaceState(forward[0], '', forward[1]);
      pop({ state: history.state });
      await h.flush();
      assert.equal(h.els['#atlas-center'].hidden, true);
      history.back();
      await h.flush();
    }
  }
  for (const file of ['atlas-index.json', 'players-qb.json'])
    assert.equal(h.fetchCalls.filter((x) => x.includes(file)).length, 1);
});
