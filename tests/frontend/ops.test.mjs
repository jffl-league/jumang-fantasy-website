import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '../..');
const SITE_DIR = path.join(REPO_ROOT, 'preview-fusion');
const OPS_DIR = path.join(SITE_DIR, 'ops');

const OpsFmt = require('../../preview-fusion/ops/format.js');
const OpsNet = require('../../preview-fusion/ops/network.js');
const SharedUtils = require('../../preview-fusion/shared/utils.js');

const CREDENTIAL_PATTERNS = [
  'espn_s2',
  'ESPN_S2',
  'ESPN_SWID',
  'SWID=',
  'cookie',
  'Cookie',
  'EDGEONE_API_TOKEN',
];

test('Ops formatters handle timestamps, countdowns, sizes, and durations cleanly', () => {
  assert.equal(OpsFmt.formatBjt(null), '—');
  assert.match(OpsFmt.formatBjt('2026-12-21T02:00:05Z'), /2026\/12\/21\s+10:00:05/);
  assert.equal(
    OpsFmt.formatLocal('2026-12-21T02:00:05Z', { timeZone: 'America/Los_Angeles' }),
    '2026/12/20 18:00:05'
  );

  const base = Date.parse('2026-12-21T02:00:00Z');
  assert.equal(OpsFmt.formatRelativeTime('2026-12-21T01:59:45Z', base), '刚刚');
  assert.equal(OpsFmt.formatRelativeTime('2026-12-21T01:55:00Z', base), '5 分钟前');
  assert.equal(OpsFmt.formatRelativeTime('2026-12-20T23:00:00Z', base), '3 小时前');

  assert.equal(OpsFmt.formatCountdown('2026-12-21T01:59:00Z', base), '已到达检查时间');
  assert.equal(OpsFmt.formatCountdown('2026-12-21T04:15:08Z', base), '2 小时 15 分 08 秒后');
  assert.equal(OpsFmt.formatCountdown('2026-12-21T02:00:42Z', base), '42 秒后');

  assert.equal(OpsFmt.formatBytes(0), '0 B');
  assert.equal(OpsFmt.formatBytes(512), '512 B');
  assert.equal(OpsFmt.formatBytes(2048), '2.0 KB');
  assert.equal(OpsFmt.formatBytes(5 * 1024 * 1024), '5.00 MB');

  assert.equal(OpsFmt.formatDuration(18.4), '18.4s');
  assert.equal(OpsFmt.formatDuration(135), '2m 15s');
  assert.equal(OpsFmt.formatDuration(3840), '1h 04m');
});

test('Ops phase/status descriptors and log filtering work as expected', () => {
  assert.equal(OpsFmt.describePhase('waiting_window', true, true).tone, 'warn');
  assert.equal(OpsFmt.describePhase('probing', false, true).tone, 'ok');
  assert.equal(OpsFmt.describePhase('syncing', false, true).tone, 'warn');
  assert.equal(OpsFmt.describePhase('disabled', false, false).tone, 'muted');
  assert.equal(OpsFmt.describePhase('cooldown_auth_hold', false, true).tone, 'error');
  assert.equal(OpsFmt.describePhase('week_rollover', false, true).tone, 'ok');
  assert.equal(OpsFmt.describePhase('week_rollover', false, true).label, '已完成周二翻周收官');
  assert.equal(OpsFmt.describePhase('atlas_syncing', false, true).tone, 'warn');
  assert.equal(OpsFmt.describePhase('atlas_synced', false, true).tone, 'ok');
  assert.equal(OpsFmt.describePhase('stat_correction_synced', false, true).tone, 'ok');
  assert.equal(
    OpsFmt.describePhase('stat_correction_synced', false, true).label,
    '已完成周四勘误补跑'
  );
  assert.equal(OpsFmt.describeRunStatus('SYNCED', 0).tone, 'ok');
  assert.equal(OpsFmt.describeRunStatus('NO_CHANGE', 0).label, '无变化');
  assert.equal(OpsFmt.describeRunStatus('SYNC_FAILED', 1).tone, 'error');
  assert.equal(OpsFmt.describeRunStatus('DRY_RUN', 0).tone, 'muted');

  const entries = [
    { level: 'INFO', message: 'start', raw: '[INFO] start' },
    { level: 'WARN', message: 'retry probe', raw: '[WARN] retry probe' },
    { level: 'ERROR', message: 'probe failed', raw: '[ERROR] probe failed' },
  ];
  assert.deepEqual(
    OpsFmt.filterLogEntries(entries, { level: 'ALL', newestFirst: true }).map((e) => e.level),
    ['ERROR', 'WARN', 'INFO']
  );
  assert.deepEqual(
    OpsFmt.filterLogEntries(entries, { level: 'WARN', newestFirst: false }).map((e) => e.message),
    ['retry probe']
  );
  assert.deepEqual(
    OpsFmt.filterLogEntries(entries, { query: 'PROBE', newestFirst: false }).map((e) => e.level),
    ['WARN', 'ERROR']
  );
});

test('Ops network and active-job helpers format states, tables, and escape HTML', () => {
  assert.deepEqual(OpsNet.describeRoute('direct'), { label: '直连', tone: 'ok' });
  assert.deepEqual(OpsNet.describeRoute('tunnel'), { label: '隧道', tone: 'warn' });
  assert.deepEqual(OpsNet.describeRoute('mirror'), { label: '镜像', tone: 'ok' });
  assert.deepEqual(OpsNet.describeRoute('env_proxy'), { label: '环境代理', tone: 'warn' });

  assert.deepEqual(OpsNet.describeOutcome('ok'), { label: '成功', tone: 'ok' });
  assert.deepEqual(OpsNet.describeOutcome('not_modified'), { label: '304 命中', tone: 'muted' });
  assert.deepEqual(OpsNet.describeOutcome('timeout'), { label: '超时', tone: 'error' });
  assert.deepEqual(OpsNet.describeOutcome('stall'), { label: '低速断流', tone: 'error' });

  assert.deepEqual(OpsNet.describeActiveJobState('running'), { label: '运行中', tone: 'ok' });
  assert.deepEqual(OpsNet.describeActiveJobState('stalled'), { label: '心跳超时', tone: 'warn' });
  assert.deepEqual(OpsNet.describeActiveJobState('orphan'), { label: '进程已退出', tone: 'error' });

  assert.equal(OpsNet.formatSpeed(null), '—');
  assert.equal(OpsNet.formatSpeed(256.34), '256.3 KB/s');
  assert.equal(OpsNet.formatSpeed(2048), '2.00 MB/s');

  const pol = OpsNet.describeTunnelPolicy({
    tunnelConfigured: true,
    envProxyActive: false,
    directTimeoutSec: 20,
    tunnelRangeWorkers: 1,
  });
  assert.equal(pol.tone, 'ok');
  assert.match(pol.detail, /直连超时 20s/);

  const idleHtml = OpsNet.renderActiveJobHtml(
    {
      exists: true,
      state: 'idle',
      lastJob: 'sync_atlas',
      lastStatus: 'completed',
      finishedAtUtc: '2026-12-31T10:00:00Z',
    },
    OpsFmt,
    SharedUtils.esc
  );
  assert.match(idleHtml, /空闲/);
  assert.match(idleHtml, /sync_atlas/);

  const runningHtml = OpsNet.renderActiveJobHtml(
    {
      exists: true,
      state: 'running',
      job: 'sync_pbp',
      stage: 'download',
      route: 'tunnel',
      bytesDone: 5 * 1024 * 1024,
      bytesTotal: 10 * 1024 * 1024,
      progressPct: 50,
      speedKBps: 512,
      etaSec: 12,
      elapsedSec: 30,
      updatedAtUtc: '2026-12-31T10:05:00Z',
      message: '<script>alert(1)</script>',
    },
    OpsFmt,
    SharedUtils.esc
  );
  assert.match(runningHtml, /50\.0%/);
  assert.match(runningHtml, /隧道/);
  assert.match(runningHtml, /&lt;script&gt;/);
  assert.doesNotMatch(runningHtml, /<script>/);

  const sampleNet = {
    exists: true,
    totals: {
      totalEvents: 2,
      successRatePct: 50,
      switchedCount: 1,
      directFailedCount: 1,
      totalBytes: 2048,
    },
    byRoute: [
      {
        host: 'lm-api-reads.fantasy.espn.com',
        route: 'tunnel',
        count: 2,
        failed: 1,
        switchedToTunnel: 1,
        successRatePct: 50,
        p50Sec: 4.2,
        p95Sec: 20.1,
        totalBytes: 2048,
        avgKBps: 128.4,
      },
    ],
    events: [
      {
        atUtc: '2026-12-31T10:00:00Z',
        module: 'espn.league',
        host: 'lm-api-reads.fantasy.espn.com',
        finalRoute: 'tunnel',
        switchedToTunnel: true,
        outcome: 'ok',
        httpStatus: 200,
        durationSec: 4.2,
        bytes: 2048,
        speedKBps: 128.4,
        attempts: [{ route: 'direct', outcome: 'timeout', durationSec: 20 }],
        error: '<b>oops</b>',
      },
    ],
  };
  const sumBar = OpsNet.renderNetworkSummaryBarHtml(sampleNet, OpsFmt, SharedUtils.esc);
  assert.match(sumBar, /50\.0%/);
  assert.match(sumBar, /2\.0 KB/);

  const sumTable = OpsNet.renderNetworkTableHtml(sampleNet, 'summary', OpsFmt, SharedUtils.esc);
  assert.match(sumTable, /lm-api-reads\.fantasy\.espn\.com/);
  assert.match(sumTable, /隧道/);

  const evTable = OpsNet.renderNetworkTableHtml(sampleNet, 'events', OpsFmt, SharedUtils.esc);
  assert.match(evTable, /已切隧道 · 详情/);
  assert.match(evTable, /&lt;b&gt;oops&lt;\/b&gt;/);
  assert.doesNotMatch(evTable, /<b>oops<\/b>/);
});

test('Ops page is hidden, noindex, credential-clean, and built into dist/ops/', () => {
  const opsHtml = fs.readFileSync(path.join(OPS_DIR, 'index.html'), 'utf8');
  assert.match(opsHtml, /name="robots"\s+content="noindex,nofollow"/i);
  assert.match(opsHtml, /id="ops-active-job"/);
  assert.match(opsHtml, /id="ops-net-body"/);
  assert.match(opsHtml, /id="ops-net-policy-badge"/);
  assert.match(opsHtml, /id="ops-health-badge"/);
  assert.match(opsHtml, /id="ops-health-copy"/);
  assert.match(opsHtml, /id="ops-health-body"/);

  const opsAppJs = fs.readFileSync(path.join(OPS_DIR, 'app.js'), 'utf8');
  assert.match(opsAppJs, /fetch\(['"]\/api\/health['"]/);
  assert.match(opsAppJs, /AbortController/);
  assert.match(opsAppJs, /function reportFailure\(/);
  assert.match(opsAppJs, /showGate\(message,\s*'error'\)/);

  // Public pages must NOT expose links to /ops/
  for (const rel of ['index.html', 'atlas/index.html', 'shared/site-nav.js']) {
    const content = fs.readFileSync(path.join(SITE_DIR, rel), 'utf8');
    assert.doesNotMatch(content, /['"./]ops\//i, `${rel} must not link to hidden /ops/ page`);
  }

  // Credential guard (mirrors src/deploy/pack.py)
  const opsFiles = [
    ...fs.readdirSync(OPS_DIR).map((f) => path.join(OPS_DIR, f)),
    path.join(SITE_DIR, 'entries', 'ops.js'),
  ];
  for (const filePath of opsFiles) {
    const text = fs.readFileSync(filePath, 'utf8');
    for (const pat of CREDENTIAL_PATTERNS) {
      assert.ok(!text.includes(pat), `${path.basename(filePath)} contains forbidden token: ${pat}`);
    }
  }

  // Service worker must bypass /api/ and /ops/
  const swText = fs.readFileSync(path.join(SITE_DIR, 'sw.js'), 'utf8');
  assert.match(swText, /decodedPath\.startsWith\('\/api\/'\)/);
  assert.match(swText, /decodedPath\.startsWith\('\/ops\/'\)/);

  // Built artifact check (exists after vite build)
  const distOpsHtml = path.join(REPO_ROOT, 'dist', 'ops', 'index.html');
  assert.ok(fs.existsSync(distOpsHtml), 'expected dist/ops/index.html from npm run build:web');
});
