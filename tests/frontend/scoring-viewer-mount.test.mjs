import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
require('../../preview-fusion/scoring/seed.js');
require('../../preview-fusion/scoring/viewer.js');
const fixture = JSON.parse(
  readFileSync(new URL('../fixtures/scoring_seed_elite.json', import.meta.url), 'utf8')
);
const dictionary = JSON.parse(
  readFileSync(
    new URL('../../preview-fusion/scoring/seed-dictionary.json', import.meta.url),
    'utf8'
  )
);
const map = JSON.parse(
  readFileSync(new URL('../../preview-fusion/scoring/seed-map.json', import.meta.url), 'utf8')
);

function element(text = '') {
  const node = {
    textContent: text,
    hidden: false,
    disabled: false,
    open: false,
    value: '',
    className: '',
    dataset: {},
    attrs: {},
    children: [],
    onclick: null,
    oninput: null,
    append(...items) {
      this.children.push(...items);
    },
    replaceChildren(...items) {
      this.children = items;
    },
    querySelectorAll() {
      return [];
    },
    setAttribute(k, v) {
      this.attrs[k] = String(v);
    },
    getAttribute(k) {
      return this.attrs[k] ?? null;
    },
    focus() {},
    click() {},
    remove() {},
    close() {
      this.open = false;
      this.onclose?.();
    },
    showModal() {
      this.open = true;
    },
    addEventListener() {},
  };
  return node;
}

function setupDom() {
  const dialog = element();
  dialog.dataset = {};
  const nodes = new Map();
  for (const selector of [
    '#sr-source',
    '#sr-list',
    'input',
    '#sr-toggle',
    '#sr-seed-download',
    '#sr-seed-status',
    '#sr-seed-issues',
    '#sr-seed-retry',
    '#sr-userscript-link',
    '#sr-close',
    '#sr-title',
  ]) {
    nodes.set(selector, element());
  }
  dialog.querySelector = (selector) => nodes.get(selector) ?? element();
  let openNode = element();
  globalThis.document = {
    baseURI: 'http://localhost/',
    body: { insertAdjacentHTML() {}, append() {}, appendChild() {} },
    querySelector(selector) {
      return selector === '#sr-view' ? dialog : selector === '#sr-open' ? openNode : null;
    },
    createElement() {
      return element();
    },
  };
  globalThis.location = { origin: 'http://localhost' };
  globalThis.addEventListener = () => {};
  globalThis.fetch = async (url) => {
    const name = String(url).split('/').pop();
    return {
      ok: true,
      json: async () => (name === 'seed-dictionary.json' ? dictionary : map),
    };
  };
  return {
    dialog,
    open: openNode,
    nodes,
    setOpen(node) {
      openNode = node;
    },
  };
}

const tick = () => new Promise((r) => setImmediate(r));

test('repeated mount while dialog open keeps one viewer instance and refreshes league context', async () => {
  const { dialog, open, nodes } = setupDom();
  const loaded = [];
  const load = async (info, season) => {
    loaded.push(info.slug);
    return {
      ...fixture,
      slug: info.slug,
      leagueSlug: info.slug,
      season,
      leagueId: info.leagueId,
      source: '已核验',
    };
  };
  const elite = { slug: 'elite', name: '精英盟', leagueId: 1669256142, season: 2026 };
  const rookie = { slug: 'rookie', name: '新人盟', leagueId: 474092901, season: 2026 };
  const viewer = globalThis.JFFLRuleViewer;
  viewer.mount(() => elite, 2026, './', load);
  open.onclick();
  await tick();
  await tick();
  assert.equal(nodes.get('#sr-seed-download').disabled, false);
  assert.match(nodes.get('#sr-seed-download').getAttribute('aria-label'), /精英盟/);
  assert.equal(
    nodes.get('#sr-userscript-link').href,
    'http://localhost/userscripts/jffl-scoring.user.js'
  );

  viewer.mount(() => rookie, 2026, './', load);
  await tick();
  await tick();
  assert.deepEqual(loaded, ['elite', 'rookie']);
  assert.equal(nodes.get('#sr-seed-download').disabled, false);
  assert.match(nodes.get('#sr-seed-download').getAttribute('aria-label'), /新人盟/);
  assert.match(nodes.get('#sr-title').textContent, /新人盟/);
  assert.equal(dialog.dataset.mounted, 'true');

  // A download click must use the refreshed rookie profile, not a stale/null closure.
  nodes.get('#sr-seed-download').onclick();
  await new Promise((r) => setTimeout(r, 30));
  assert.equal(nodes.get('#sr-seed-issues').hidden, true);
  assert.match(
    nodes.get('#sr-seed-status').textContent,
    /已请求下载 · 新人盟 2026 · 网站 69 项 → 种子 157 行 · 待核对 0 项/
  );
  delete globalThis.document;
  delete globalThis.location;
  delete globalThis.fetch;
  delete globalThis.addEventListener;
});

test('seed guide links hosted userscript for home and atlas bases and ships V0.6.5', () => {
  const { nodes } = setupDom();
  const elite = { slug: 'elite', name: '精英盟', leagueId: 1669256142, season: 2026 };
  const viewer = globalThis.JFFLRuleViewer;
  viewer.mount(
    () => elite,
    2026,
    './',
    async () => fixture
  );
  assert.equal(
    nodes.get('#sr-userscript-link').href,
    'http://localhost/userscripts/jffl-scoring.user.js'
  );

  globalThis.document.baseURI = 'http://localhost/atlas/index.html';
  viewer.mount(
    () => elite,
    2026,
    '../',
    async () => fixture
  );
  assert.equal(
    nodes.get('#sr-userscript-link').href,
    'http://localhost/userscripts/jffl-scoring.user.js'
  );

  const viewerSrc = readFileSync(
    new URL('../../preview-fusion/scoring/viewer.js', import.meta.url),
    'utf8'
  );
  assert.match(viewerSrc, /<summary>如何运行种子<\/summary>/);
  assert.match(viewerSrc, /id="sr-seed-download"/);
  assert.match(viewerSrc, /id="sr-userscript-link"/);
  assert.match(viewerSrc, /下载油猴脚本 V\$\{USERSCRIPT_VERSION\}/);
  assert.match(viewerSrc, /const USERSCRIPT_VERSION = '0\.6\.5';/);

  const userJs = readFileSync(
    new URL('../../preview-fusion/userscripts/jffl-scoring.user.js', import.meta.url),
    'utf8'
  );
  assert.match(userJs, /\/\/ @name\s+JFFL · ESPN 计分种子与批量编辑/);
  assert.match(userJs, /\/\/ @version\s+0\.6\.5\b/);
  assert.match(userJs, /\/\/ @grant\s+GM_registerMenuCommand/);

  delete globalThis.document;
  delete globalThis.location;
  delete globalThis.fetch;
  delete globalThis.addEventListener;
});

test('remount after league switch rebinds the recreated disabled #sr-open button', async () => {
  const { dialog, nodes, setOpen } = setupDom();
  const loaded = [];
  const load = async (info, season) => {
    loaded.push(info.slug);
    return {
      ...fixture,
      slug: info.slug,
      leagueSlug: info.slug,
      season,
      leagueId: info.leagueId,
      source: '已核验',
    };
  };
  const elite = { slug: 'elite', name: '精英盟', leagueId: 1669256142, season: 2026 };
  const rookie = { slug: 'rookie', name: '新人盟', leagueId: 474092901, season: 2026 };
  const viewer = globalThis.JFFLRuleViewer;
  viewer.mount(() => elite, 2026, './', load);

  // 首页 renderLeagueSwitch 切换联盟时重建 #league-switch，生成新的禁用按钮。
  const fresh = element();
  fresh.disabled = true;
  setOpen(fresh);
  viewer.mount(() => rookie, 2026, './', load);
  assert.equal(dialog.dataset.mounted, 'true');
  assert.equal(fresh.disabled, false);
  assert.equal(typeof fresh.onclick, 'function');

  fresh.onclick();
  await tick();
  await tick();
  assert.equal(dialog.open, true);
  assert.deepEqual(loaded, ['rookie']);
  assert.match(nodes.get('#sr-title').textContent, /新人盟/);

  delete globalThis.document;
  delete globalThis.location;
  delete globalThis.fetch;
  delete globalThis.addEventListener;
});
