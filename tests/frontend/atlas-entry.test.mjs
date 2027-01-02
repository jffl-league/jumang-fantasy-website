import test from 'node:test';
import assert from 'node:assert/strict';

test('atlas page entry requests the index exactly once without manual initialization', async () => {
  const requests = [];
  const prevDocument = globalThis.document;
  const prevFetch = globalThis.fetch;
  globalThis.document = {
    readyState: 'interactive',
    querySelector: (selector) => (selector === '#atlas-app' ? {} : null),
    querySelectorAll: () => [],
    addEventListener() {},
  };
  globalThis.fetch = async (url) => {
    requests.push(String(url));
    return new Response('', { status: 404 });
  };

  try {
    await import('../../preview-fusion/entries/atlas.js');
    assert.deepEqual(
      requests.filter((url) => url.endsWith('/atlas-index.json')),
      ['./data/atlas-index.json']
    );
  } finally {
    globalThis.document = prevDocument;
    globalThis.fetch = prevFetch;
  }
});
