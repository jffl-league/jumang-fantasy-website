import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);

function saveGlobals(keys) {
  const saved = {};
  for (const key of keys) {
    saved[key] = Object.prototype.hasOwnProperty.call(globalThis, key)
      ? { exists: true, value: globalThis[key] }
      : { exists: false };
  }
  return () => {
    for (const key of keys) {
      if (saved[key].exists) globalThis[key] = saved[key].value;
      else delete globalThis[key];
    }
  };
}

function makeEl(extra = {}) {
  return {
    hidden: false,
    textContent: '',
    innerHTML: '',
    dataset: {},
    addEventListener() {},
    removeEventListener() {},
    ...extra,
  };
}

test('direct require of app modules does not auto-boot', () => {
  const restore = saveGlobals(['document', 'fetch', 'setInterval']);
  const requests = [];
  const intervals = [];

  globalThis.document = {
    readyState: 'interactive',
    querySelector: () => makeEl(),
    getElementById: () => makeEl(),
    querySelectorAll: () => [],
    addEventListener() {},
  };
  globalThis.fetch = async (url) => {
    requests.push(String(url));
    return new Response('', { status: 404 });
  };
  globalThis.setInterval = (...args) => {
    intervals.push(args);
    return 1;
  };

  try {
    require('../../preview-fusion/shared/utils.js');
    require('../../preview-fusion/scoring/archive.js');
    require('../../preview-fusion/intel/scoring-compact.js');
    require('../../preview-fusion/intel/compiler.js');
    require('../../preview-fusion/ops/format.js');
    require('../../preview-fusion/ops/network.js');

    const mainApp = require('../../preview-fusion/app.js');
    const intelApp = require('../../preview-fusion/intel/app.js');
    const opsApp = require('../../preview-fusion/ops/app.js');

    assert.equal(typeof mainApp.init, 'function');
    assert.equal(typeof intelApp.init, 'function');
    assert.equal(typeof opsApp.init, 'function');
    assert.deepEqual(requests, []);
    assert.deepEqual(intervals, []);
  } finally {
    restore();
  }
});

test('main page entry boots once without manual initialization', async () => {
  const restore = saveGlobals(['document', 'location', 'fetch']);
  const requests = [];
  const elements = {
    '#matches': makeEl(),
    '#data-banner': makeEl(),
  };

  globalThis.document = {
    readyState: 'interactive',
    querySelector: (selector) => elements[selector] || null,
    getElementById: () => null,
    querySelectorAll: () => [],
    addEventListener() {},
  };
  globalThis.location = { search: '?longreport=1', href: 'http://localhost/' };
  globalThis.fetch = async (url) => {
    requests.push(String(url));
    return new Response('', { status: 404 });
  };

  try {
    await import('../../preview-fusion/entries/main.js');
    await new Promise((resolve) => setTimeout(resolve, 20));
    assert.deepEqual(
      requests.filter((u) => u === 'data/leagues.json'),
      ['data/leagues.json']
    );
    assert.ok(
      requests.includes('data/league.json'),
      `expected data/league.json request, got: ${requests.join(', ')}`
    );
  } finally {
    restore();
  }
});

test('intel page entry boots once without manual initialization', async () => {
  const restore = saveGlobals(['document', 'location', 'fetch']);
  const requests = [];

  globalThis.document = {
    readyState: 'interactive',
    querySelector: () => null,
    getElementById: () => makeEl(),
    querySelectorAll: () => [],
    addEventListener() {},
  };
  globalThis.location = { search: '' };
  globalThis.fetch = async (url) => {
    requests.push(String(url));
    return new Response('', { status: 404 });
  };

  try {
    await import('../../preview-fusion/entries/intel.js');
    assert.deepEqual(requests, [
      '../data/leagues.json',
      '../data/bye-weeks.json',
      '../atlas/data/atlas-index.json',
    ]);
  } finally {
    restore();
  }
});

test('ops page entry boots once without manual initialization', async () => {
  const restore = saveGlobals(['document', 'setInterval']);
  const intervals = [];
  const gate = makeEl({ hidden: true });
  const dash = makeEl({ hidden: false });
  const errEl = makeEl({ hidden: true });
  const logoutBtn = makeEl({ hidden: false });
  const refreshBtn = makeEl({ hidden: false });
  const elements = {
    '#ops-root': makeEl(),
    '#ops-auth-gate': gate,
    '#ops-dashboard': dash,
    '#ops-auth-error': errEl,
    '#ops-logout-btn': logoutBtn,
    '#ops-refresh-btn': refreshBtn,
  };

  globalThis.document = {
    readyState: 'interactive',
    querySelector: (selector) => elements[selector] || null,
    getElementById: () => null,
    querySelectorAll: () => [],
    addEventListener() {},
  };
  globalThis.setInterval = (...args) => {
    intervals.push(args);
    return 1;
  };

  try {
    await import('../../preview-fusion/entries/ops.js');
    assert.equal(gate.hidden, false);
    assert.equal(dash.hidden, true);
    assert.equal(intervals.length, 1);
  } finally {
    restore();
  }
});
