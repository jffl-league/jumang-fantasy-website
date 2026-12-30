import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '../..');
const SITE_DIR = path.join(REPO_ROOT, 'preview-fusion');
const SiteNav = require('../../preview-fusion/shared/site-nav.js');

test('PR-0: 三个页面同时保留周报下拉、AI 情报包和 center=1 球员数据中心入口', () => {
  const cases = [
    ['index.html', 'atlas/?center=1', 'intel/'],
    ['atlas/index.html', './?center=1', '../intel/'],
    ['intel/index.html', '../atlas/?center=1', './'],
  ];
  for (const [file, atlasHref, intelHref] of cases) {
    const html = fs.readFileSync(path.join(SITE_DIR, file), 'utf8');
    assert.match(html, /class="nav-dropdown"/, `${file} keeps the weekly dropdown`);
    assert.match(html, /周报首页/, `${file} keeps the weekly trigger`);
    assert.ok(html.includes(`href="${atlasHref}"`), `${file} atlas entry uses ${atlasHref}`);
    assert.ok(html.includes(`href="${intelHref}"`), `${file} intel entry uses ${intelHref}`);
    assert.match(html, /球员数据中心/, `${file} labels the atlas entry as 球员数据中心`);
    assert.doesNotMatch(
      html,
      /href="(?:\.\.\/)?atlas\/">球员图鉴/,
      `${file} has no legacy atlas link`
    );
  }
});

test('PR-0: SiteNav combines dropdown helpers, intel entry and center=1 atlas entry', () => {
  assert.equal(typeof SiteNav.bindNavDropdowns, 'function');
  const items = SiteNav.buildSiteNavItems({
    basePath: '../',
    includeAtlas: true,
    includeIntel: true,
  });
  assert.equal(items.length, 6);
  assert.deepEqual(items[4], {
    id: 'atlas',
    label: '球员数据中心',
    href: '../atlas/?center=1',
  });
  assert.deepEqual(items[5], { id: 'intel', label: 'AI 情报包', href: '../intel/' });
});

test('PR-0: Vite keeps intel and atlas entries after merge', () => {
  const vite = fs.readFileSync(path.join(REPO_ROOT, 'vite.config.mjs'), 'utf8');
  assert.match(vite, /\['atlas', 'ops', 'intel'\]/);
  for (const entry of ['atlas', 'intel', 'ops']) {
    assert.ok(
      fs.existsSync(path.join(SITE_DIR, entry, 'index.html')),
      `preview-fusion/${entry}/index.html should exist`
    );
  }
});

test('PR-0: merged sources carry no conflict markers', () => {
  const roots = ['src', 'scripts', 'tests', 'preview-fusion'];
  const marker = /^(<<<<<<< |=======|>>>>>>> )/m;
  const files = [];
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      if (['node_modules', 'dist', 'data'].includes(entry.name)) continue;
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (/\.(py|js|mjs|cjs|html|sh|css|md|json)$/.test(entry.name)) files.push(full);
    }
  };
  roots.forEach((rel) => walk(path.join(REPO_ROOT, rel)));
  const offenders = files.filter((file) => marker.test(fs.readFileSync(file, 'utf8')));
  assert.deepEqual(offenders, []);
});
