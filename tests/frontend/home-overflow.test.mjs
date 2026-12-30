import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '../..');
const SITE_DIR = path.join(REPO_ROOT, 'preview-fusion');
const readCss = (name) => fs.readFileSync(path.join(SITE_DIR, name), 'utf8');
const count = (text, needle) => text.split(needle).length - 1;

test('首页手机端：荣耀版桌面两列规则不覆盖 1000/700px 响应式规则', () => {
  const css = readCss('skin-friend.css');
  assert.equal(count(css, 'body.skin-friend .week-bar{grid-template-columns:180px 220px}'), 1);
  assert.ok(
    css.includes(
      '@media(min-width:1001px){body.skin-friend .week-bar{grid-template-columns:180px 220px}}'
    )
  );
  assert.ok(
    css.includes(
      '@media(max-width:1000px){body.skin-friend .week-bar{grid-template-columns:180px minmax(0,1fr)}'
    )
  );
  assert.ok(
    css.includes(
      '@media(max-width:700px){body.skin-friend .week-bar{grid-template-columns:1fr;gap:16px}body.skin-friend .week-stats{justify-content:flex-start;gap:30px}'
    )
  );
});

test('首页手机端：经典版同步收窄两列规则并在 700px 下恢复单列与隐藏 emblem', () => {
  const css = readCss('skin-classic.css');
  const rule = 'body.skin-friend.skin-classic .week-bar{grid-template-columns:180px 220px}';
  assert.equal(count(css, rule), 1);
  assert.ok(css.includes(`@media(min-width:1001px){${rule}}`));
  assert.ok(
    css.includes(
      '@media(max-width:700px){body.skin-friend.skin-classic .week-bar{grid-template-columns:1fr;gap:16px}body.skin-friend.skin-classic .week-stats{justify-content:flex-start;gap:30px}body.skin-friend.skin-classic .fusion-emblem{display:none}}'
    )
  );
});

test('首页响应式修复不使用全局 overflow-x:hidden 掩盖溢出', () => {
  for (const file of ['style.css', 'theme.css', 'skin-friend.css', 'skin-classic.css']) {
    assert.doesNotMatch(
      readCss(file),
      /overflow-x\s*:\s*hidden/,
      `${file} should not mask horizontal overflow globally`
    );
  }
});
