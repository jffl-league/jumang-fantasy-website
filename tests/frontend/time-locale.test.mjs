import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const Utils = require('../../preview-fusion/shared/utils.js');
const DualSync = require('../../preview-fusion/dual-sync.js');
const OpsFmt = require('../../preview-fusion/ops/format.js');
const IntelCompiler = require('../../preview-fusion/intel/compiler.js');
const Recap = require('../../preview-fusion/atlas/center-recap.js');

test('JFFLUtils formats unified YYYY/MM/DD HH:mm across timezones and DST transitions', () => {
  const winterIso = '2026-12-16T01:30:00Z';
  assert.equal(
    Utils.formatLocalStamp(winterIso, { timeZone: 'Asia/Shanghai' }),
    '2026/12/16 09:30'
  );
  assert.equal(
    Utils.formatLocalStamp(winterIso, { timeZone: 'America/Los_Angeles' }),
    '2026/12/15 17:30'
  );
  assert.equal(
    Utils.formatLocalStamp(winterIso, { timeZone: 'America/New_York' }),
    '2026/12/15 20:30'
  );
  assert.equal(
    Utils.formatLocalStamp(winterIso, { timeZone: 'UTC', includeTz: true }),
    '2026/12/16 01:30 UTC'
  );
  assert.equal(
    Utils.formatLocalStamp(winterIso, { timeZone: 'Asia/Kolkata', includeTz: true }),
    '2026/12/16 07:00 UTC+5:30'
  );

  // Midnight normalization: must be 00:05, never 24:05
  assert.equal(
    Utils.formatLocalStamp('2026-12-15T16:05:00Z', { timeZone: 'Asia/Shanghai' }),
    '2026/12/16 00:05'
  );

  // DST checks for America/Los_Angeles (summer UTC-7 vs winter UTC-8)
  const summerIso = '2026-08-26T04:00:00Z';
  assert.equal(Utils.tzLabel(summerIso, 'America/Los_Angeles'), 'UTC-7');
  assert.equal(Utils.tzLabel(winterIso, 'America/Los_Angeles'), 'UTC-8');
  assert.equal(
    Utils.formatLocalStamp(summerIso, { timeZone: 'America/Los_Angeles', seconds: true }),
    '2026/08/25 21:00:00'
  );
  assert.equal(Utils.tzDisplay(summerIso, 'America/Los_Angeles'), 'America/Los_Angeles (UTC-7)');
  assert.equal(Utils.tzDisplay(summerIso, 'UTC'), 'UTC');
});

test('JFFLUtils validates ?tz= and falls back cleanly on invalid timezone', () => {
  assert.equal(Utils.isValidTimeZone('America/Los_Angeles'), true);
  assert.equal(Utils.isValidTimeZone('Not/A_Real_Zone'), false);
  assert.equal(Utils.isValidTimeZone(''), false);

  const prevForce = globalThis.JFFL_FORCE_TZ;
  try {
    globalThis.JFFL_FORCE_TZ = 'Invalid/Timezone';
    const resolved = Utils.resolveTimeZone();
    assert.equal(Utils.isValidTimeZone(resolved), true);

    globalThis.JFFL_FORCE_TZ = 'America/Chicago';
    assert.equal(Utils.resolveTimeZone(), 'America/Chicago');
    assert.equal(Utils.stamp('2026-12-16T01:30:00Z'), '2026/12/15 19:30');
  } finally {
    if (prevForce === undefined) delete globalThis.JFFL_FORCE_TZ;
    else globalThis.JFFL_FORCE_TZ = prevForce;
  }
});

test('DualSync.buildSchedule converts recurring checkpoints across timezones', () => {
  const bjt = DualSync.buildSchedule('Asia/Shanghai');
  assert.equal(bjt[0][1], '周四 18:00 / 19:00');
  assert.equal(bjt[1][1], '周五 11:55 / 12:55');
  assert.equal(bjt[1][2], '周五 14:30');
  assert.equal(bjt[5][1], '周二 20:00');

  const pt = DualSync.buildSchedule('America/Los_Angeles');
  // US Pacific shifts DST together with ET, so ESPN B collapses to a single local time
  assert.equal(pt[1][1], '周四 20:55');
  assert.equal(pt[1][2], '周四 23:30 / 22:30');
  assert.equal(pt[0][1], '周四 03:00');

  const et = DualSync.buildSchedule('America/New_York');
  assert.equal(et[0][1], '周四 06:00');
  assert.equal(et[1][1], '周四 23:55');
});

test('OpsFmt, IntelCompiler, and Recap localize timestamps consistently', () => {
  const iso = '2026-12-21T02:00:05Z';
  assert.equal(OpsFmt.formatBjt(iso), '2026/12/21 10:00:05');
  assert.equal(OpsFmt.formatLocal(iso, { timeZone: 'America/Los_Angeles' }), '2026/12/20 18:00:05');
  assert.equal(
    OpsFmt.formatLogEntryTime(
      { utc: iso, bjt: '2026-12-21 10:00:05 BJT' },
      { timeZone: 'America/Los_Angeles' }
    ),
    '2026/12/20 18:00:05'
  );
  assert.equal(
    OpsFmt.formatLogEntryTime(
      { bjt: '2026-12-21 10:00:05 BJT' },
      { timeZone: 'America/Los_Angeles' }
    ),
    '2026/12/20 18:00:05'
  );
  assert.equal(
    OpsFmt.localizeLogMessage(`nextCheck=${iso}`, { timeZone: 'America/Los_Angeles' }),
    'nextCheck=2026/12/20 18:00:05 UTC-8'
  );

  assert.equal(
    IntelCompiler.formatLocalStamp('2026-12-16T01:30:00Z', { timeZone: 'America/Los_Angeles' }),
    '2026/12/15 17:30 UTC-8 (2026/12/16 01:30 UTC)'
  );
  assert.equal(
    IntelCompiler.formatLocalStamp('2026-12-16T01:30:00Z', { timeZone: 'UTC' }),
    '2026/12/16 01:30 UTC'
  );

  assert.equal(
    Recap.formatUtcWithOffset('2026-08-26T04:00:00.000Z', { timeZone: 'Asia/Shanghai' }),
    '2026/08/26 04:00 UTC（2026/08/26 12:00 UTC+8）'
  );
  assert.equal(
    Recap.formatUtcWithOffset('2026-08-26T04:00:00.000Z', { timeZone: 'America/Los_Angeles' }),
    '2026/08/26 04:00 UTC（2026/08/25 21:00 UTC-7）'
  );
  assert.equal(
    Recap.formatUtcWithOffset('2026-08-26T04:00:00.000Z', { timeZone: 'UTC' }),
    '2026/08/26 04:00 UTC'
  );
});
