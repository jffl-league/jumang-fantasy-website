'use strict';

const CACHE_PREFIX = 'jffl-pwa-';
const CACHE_NAME = 'jffl-pwa-v4';
const CORE_SHELL = [
  './',
  './index.html',
  './manifest.json',
  './favicon.ico',
  './assets/icons/icon-192.png',
  './assets/icons/icon-512.png',
];

function decodePathname(url) {
  let pathname = url.pathname;
  try {
    pathname = decodeURIComponent(pathname);
  } catch (_err) {
    /* keep raw pathname */
  }
  return pathname;
}

function isImmutableBundle(url) {
  return decodePathname(url).includes('/bundles/');
}

function isAtlasStaticData(url) {
  const pathname = decodePathname(url);
  return pathname.includes('/atlas/data/') && pathname.endsWith('.json');
}

// 历史参考榜随预览开关与正式授权状态变化，禁止 Service Worker 缓存或离线回退旧候选行。
function isArchiveReferenceData(url) {
  return decodePathname(url).endsWith('/data/center/draft-reference-2026.json');
}

function isNavigationOrDynamicData(request, url) {
  if (request.mode === 'navigate') return true;
  const pathname = decodePathname(url);
  if (pathname === '/' || pathname.endsWith('/') || pathname.endsWith('/index.html')) return true;
  if (pathname.includes('/atlas/data/')) return false;
  if (pathname.includes('/data/') || pathname.endsWith('/build-info.json')) return true;
  if (pathname.endsWith('.json')) return true;
  if (pathname.endsWith('/周报长图.png')) return true;
  return false;
}

async function cacheFirst(request) {
  const cache = await caches.open(CACHE_NAME);
  const cached = await cache.match(request);
  if (cached) return cached;
  const response = await fetch(request);
  if (response && response.ok && response.type === 'basic') {
    cache.put(request, response.clone()).catch(() => {});
  }
  return response;
}

async function networkFirst(request, url) {
  const cache = await caches.open(CACHE_NAME);
  try {
    const response = await fetch(request);
    if (response && response.ok && response.type === 'basic') {
      cache.put(request, response.clone()).catch(() => {});
    }
    return response;
  } catch (err) {
    const cached = await cache.match(request);
    if (cached) return cached;
    const pathname = url ? decodePathname(url) : '';
    if (request.mode === 'navigate' && !pathname.includes('/atlas/')) {
      const fallback = (await cache.match('./index.html')) || (await cache.match('./'));
      if (fallback) return fallback;
    }
    throw err;
  }
}

async function staleWhileRevalidate(request) {
  const cache = await caches.open(CACHE_NAME);
  const cached = await cache.match(request);
  const networkPromise = fetch(request)
    .then((response) => {
      if (response && response.ok && response.type === 'basic') {
        cache.put(request, response.clone()).catch(() => {});
      }
      return response;
    })
    .catch(() => null);
  if (cached) return cached;
  const fresh = await networkPromise;
  if (fresh) return fresh;
  return fetch(request);
}

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll(CORE_SHELL))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key.startsWith(CACHE_PREFIX) && key !== CACHE_NAME)
            .map((key) => caches.delete(key))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  const decodedPath = decodePathname(url);
  if (
    decodedPath.startsWith('/api/') ||
    decodedPath === '/ops' ||
    decodedPath.startsWith('/ops/') ||
    decodedPath.includes('/ops/')
  ) {
    return;
  }
  if (url.pathname.toLowerCase().endsWith('.pdf')) return;

  // 参考榜始终直连网络（浏览器按响应 Cache-Control: no-store 处理），不读缓存也不写缓存。
  if (isArchiveReferenceData(url)) return;

  if (isImmutableBundle(url)) {
    event.respondWith(cacheFirst(request));
    return;
  }

  if (isAtlasStaticData(url)) {
    event.respondWith(staleWhileRevalidate(request));
    return;
  }

  if (isNavigationOrDynamicData(request, url)) {
    event.respondWith(networkFirst(request, url));
    return;
  }

  event.respondWith(staleWhileRevalidate(request));
});
