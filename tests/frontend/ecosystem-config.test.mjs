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
  // 核心名单守卫与复盘目录双环境对称开启并按环境隔离。
  assert.equal(prod.env.JFFL_CORE_ROSTER_ENABLED, '1');
  assert.equal(dev.env.JFFL_CORE_ROSTER_ENABLED, '1');
  assert.equal(prod.env.JFFL_CORE_RECAP_DIR, path.join(baseRoot, 'prod', 'recap'));
  assert.equal(dev.env.JFFL_CORE_RECAP_DIR, path.join(baseRoot, 'dev', 'recap'));
  assert.notEqual(prod.env.JFFL_CORE_RECAP_DIR, dev.env.JFFL_CORE_RECAP_DIR);
  // 历史参考榜运行时目录按环境分离，Prod 显式配置，禁止回退读取 Dev。
  assert.equal(prod.env.JFFL_DRAFT_DATA_DIR, path.join(baseRoot, 'prod', 'draft'));
  assert.equal(dev.env.JFFL_DRAFT_DATA_DIR, path.join(baseRoot, 'dev', 'draft'));
  assert.notEqual(prod.env.JFFL_DRAFT_DATA_DIR, dev.env.JFFL_DRAFT_DATA_DIR);
  // 共享进程配置不得默认开启预览开关。
  assert.equal(prod.env.JFFL_ARCHIVE_REFERENCE_PREVIEW, undefined);
  assert.equal(dev.env.JFFL_ARCHIVE_REFERENCE_PREVIEW, undefined);
});
