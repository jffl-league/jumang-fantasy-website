import test from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const ecosystem = require('../../ecosystem.config.cjs');

test('PM2 prod and dev receive isolated base list runtime dirs from the shared root', () => {
  const prod = ecosystem.apps.find((app) => app.name === 'jffl-prod');
  const dev = ecosystem.apps.find((app) => app.name === 'jffl-dev');
  assert.ok(prod && dev);
  const baseRoot = process.env.JFFL_BASE_LIST_ROOT || '/var/lib/jffl/base-list';
  assert.equal(prod.env.JFFL_BASE_LIST_DIR, path.join(baseRoot, 'prod'));
  assert.equal(dev.env.JFFL_BASE_LIST_DIR, path.join(baseRoot, 'dev'));
  assert.notEqual(prod.env.JFFL_BASE_LIST_DIR, dev.env.JFFL_BASE_LIST_DIR);
  assert.equal(prod.env.JFFL_AUTO_SYNC, '1');
  assert.equal(dev.env.JFFL_AUTO_SYNC, '0');
});
