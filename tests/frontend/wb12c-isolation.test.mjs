import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SW_PATH = path.resolve(__dirname, '../../preview-fusion/sw.js');
const SOURCE = fs.readFileSync(SW_PATH, 'utf8');

function loadServiceWorker() {
  const handlers = new Map();
  const cacheStores = new Map();
  const cacheList = new Set();
  const ensureCache = (name) => {
    if (!cacheStores.has(name)) cacheStores.set(name, new Map());
    cacheList.add(name);
    return cacheStores.get(name);
  };
  const cacheApi = {
    async open(name) {
      const store = ensureCache(name);
      return {
        async addAll() {},
        async match(request) {
          return store.get(typeof request === 'string' ? request : request.url);
        },
        async put(request, response) {
          store.set(typeof request === 'string' ? request : request.url, response);
        },
      };
    },
    async keys() {
      return [...cacheList];
    },
    async delete(name) {
      cacheList.delete(name);
      cacheStores.delete(name);
      return true;
    },
  };
  const sandbox = {
    URL,
    decodeURIComponent,
    Promise,
    console,
    caches: cacheApi,
    fetchCalls: [],
    fetch: async (request) => {
      sandbox.fetchCalls.push(request.url || request);
      return {
        ok: true,
        type: 'basic',
        body: '{"state":"preview"}',
        clone() {
          return { ...this };
        },
      };
    },
    self: null,
  };
  sandbox.self = sandbox;
  sandbox.location = { origin: 'https://example.test' };
  sandbox.addEventListener = (type, fn) => {
    handlers.set(type, fn);
  };
  sandbox.skipWaiting = async () => {};
  sandbox.clients = { claim: async () => {} };
  vm.createContext(sandbox);
  vm.runInContext(SOURCE, sandbox, { filename: 'sw.js' });
  return { handlers, cacheStores, cacheList, sandbox };
}

test('WB12.1C Service Worker 不再缓存历史参考榜并升级缓存版本清理旧缓存', async () => {
  assert.match(SOURCE, /CACHE_NAME\s*=\s*'jffl-pwa-v4'/);
  const { handlers, cacheStores, cacheList, sandbox } = loadServiceWorker();

  // 预置旧版本缓存，验证 activate 会清理。
  cacheList.add('jffl-pwa-v3');
  cacheStores.set('jffl-pwa-v3', new Map([['https://example.test/old', { ok: true }]]));
  cacheList.add('jffl-pwa-v4');
  cacheStores.set('jffl-pwa-v4', new Map());

  let activateDone;
  handlers.get('activate')({
    waitUntil(promise) {
      activateDone = promise;
    },
  });
  await activateDone;
  assert.equal(cacheList.has('jffl-pwa-v3'), false);
  assert.equal(cacheList.has('jffl-pwa-v4'), true);

  const fetchHandler = handlers.get('fetch');

  // 参考榜请求（含预览开关变化前后）直接走网络，不进入 respondWith，也不写入任何缓存。
  for (const suffix of ['', '?season=2026']) {
    let responded = false;
    fetchHandler({
      request: {
        url: `https://example.test/data/center/draft-reference-2026.json${suffix}`,
        method: 'GET',
        mode: 'cors',
      },
      respondWith() {
        responded = true;
      },
    });
    assert.equal(responded, false);
  }
  await Promise.resolve();
  assert.equal(cacheStores.get('jffl-pwa-v4').size, 0);
  assert.equal(sandbox.fetchCalls.length, 0);

  // 其他 /atlas/data/ 静态数据仍按原 stale-while-revalidate 缓存。
  let atlasResponsePromise;
  fetchHandler({
    request: {
      url: 'https://example.test/atlas/data/players-qb.json',
      method: 'GET',
      mode: 'cors',
    },
    respondWith(promise) {
      atlasResponsePromise = promise;
    },
  });
  const atlasResponse = await atlasResponsePromise;
  assert.equal(atlasResponse.ok, true);
  assert.equal(cacheStores.get('jffl-pwa-v4').size, 1);
  assert.ok(cacheStores.get('jffl-pwa-v4').has('https://example.test/atlas/data/players-qb.json'));
});
