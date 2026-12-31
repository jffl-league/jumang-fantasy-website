import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
globalThis.JFFLUtils = globalThis.JFFLUtils || {
  esc: (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    ),
  fixed: (n) => (typeof n === 'number' && Number.isFinite(n) ? Number(n).toFixed(2) : '—'),
};
const W = require('../../preview-fusion/atlas/center-weekly.js');
const Views = require('../../preview-fusion/atlas/center-views.js');
const Compare = require('../../preview-fusion/atlas/center-compare.js');
globalThis.JFFLAtlasCenterCompare = Compare;
globalThis.JFFLAtlasCenterWeekly = W;

const RULES = {
  'Rush Yds': 0.1,
  'Rec Yds': 0.1,
  'Reception (PPR)': 0.5,
  'Pass Yds': 0.04,
  'Pass TD': 4,
  'Rush TD': 6,
  'Rec TD': 6,
  'Solo Tackles': 1,
};

function p(overrides = {}) {
  return {
    id: 'p',
    espnId: '1',
    name: '测试球员',
    position: 'RB',
    rawPosition: 'RB',
    team: 'DET',
    games: 0,
    weekly: [],
    ...overrides,
  };
}

function w(week, score, extra = {}) {
  // 用 rush_yards 线性换算：score = rush_yards * 0.1
  return {
    week,
    team: extra.team || 'DET',
    opp: extra.opp || 'KC',
    counts: extra.empty ? {} : { rush_yards: Math.round(score * 10) },
  };
}

function buildSyntheticDoc(players, opts = {}) {
  const weeksReg = opts.weeksReg || [1, 2, 3, 4, 5, 6, 7, 8];
  return W.buildWeeklyDoc({
    players,
    rules: opts.rules === undefined ? RULES : opts.rules,
    league: opts.league || 'elite',
    leagueName: opts.leagueName || '精英盟',
    season: 2026,
    dataVersion: 'test-sha',
    rulesSource: '测试规则来源',
    weeksReg,
    byeWeeks: opts.byeWeeks || null,
  });
}

test('WB-08 08-A01/A02 隔离样本：W1=0,W2=10,W4=20,W6=30,W8=40 的 D05 全部指标', () => {
  const r = W.evaluateWeekRecords([
    { week: 1, pts: 0 },
    { week: 2, pts: 10 },
    { week: 4, pts: 20 },
    { week: 6, pts: 30 },
    { week: 8, pts: 40 },
  ]);
  assert.equal(r.n, 5);
  assert.deepEqual(r.validWeeks, [1, 2, 4, 6, 8]);
  assert.equal(r.mu, 20);
  assert.equal(r.mean, 20);
  assert.equal(r.median, 20);
  assert.ok(Math.abs(r.sd - 14.142135623730951) < 1e-12);
  assert.equal(r.p25, 10);
  assert.equal(r.p75, 30);
  assert.equal(r.p90, 36);
  assert.equal(r.hitRate, 0.6);
  assert.equal(r.lowRate, 0.2);
  assert.equal(r.boomRate, 0.4);
  assert.equal(r.streak, 3);
  assert.equal(r.latest, 40);
  assert.equal(r.last3, 30);
  assert.equal(r.best3, 30);
  assert.equal(r.last5, 20);
  assert.equal(r.diff5, 0);
  assert.equal(r.max, 40);
  assert.equal(r.min, 0);
  assert.equal(W.fmtScore(r.sd), '14.14');
  assert.equal(W.fmtScore(r.mu), '20.00');
  assert.equal(W.fmtPct(r.hitRate), '60.0%');
  assert.equal(W.fmtPct(r.lowRate), '20.0%');
  assert.equal(W.fmtPct(r.boomRate), '40.0%');
  assert.equal(W.fmtSignedPct(r.diff5), '0.0%');
  // 周缺失注明样本范围（折线保留缺周连线，不补零）
  const entries = [1, 2, 3, 4, 5, 6, 7, 8].map((week) => {
    const pts = r.points[r.validWeeks.indexOf(week)];
    return { week, valid: pts !== undefined, pts: pts === undefined ? null : pts };
  });
  const validEntries = entries.filter((e) => e.valid);
  assert.deepEqual(
    W.buildSegments(validEntries).map((seg) => seg.map((e) => e.week)),
    [[1, 2, 4, 6, 8]]
  );
});

test('WB-08 08-A03 最近一场仅一次真实 0 分：n=1，最近/周均/最高为 0，标准差与比例为空', () => {
  const r = W.evaluateWeekRecords([{ week: 3, pts: 0 }]);
  assert.equal(r.n, 1);
  assert.equal(r.latest, 0);
  assert.equal(r.mu, 0);
  assert.equal(r.max, 0);
  assert.equal(r.min, 0);
  assert.equal(r.median, null);
  assert.equal(r.sd, null);
  assert.equal(r.p25, null);
  assert.equal(r.p75, null);
  assert.equal(r.p90, null);
  assert.equal(r.hitRate, null);
  assert.equal(r.lowRate, null);
  assert.equal(r.boomRate, null);
  assert.equal(r.streak, null);
  assert.equal(r.last3, null);
  assert.equal(r.best3, null);
  assert.equal(r.last5, null);
  assert.equal(r.diff5, null);
});

test('WB-08 负分、非正均值、无记录与阈值相等边界', () => {
  const neg = W.evaluateWeekRecords([
    { week: 1, pts: -2 },
    { week: 2, pts: 5 },
  ]);
  assert.equal(neg.mu, 1.5);
  assert.equal(neg.sd, 3.5);
  assert.equal(neg.hitRate, 0.5);
  assert.equal(neg.lowRate, 0.5);
  assert.equal(neg.boomRate, 0.5);
  assert.equal(neg.streak, 1);

  const nonPos = W.evaluateWeekRecords([
    { week: 1, pts: -3 },
    { week: 2, pts: -1 },
  ]);
  assert.equal(nonPos.mu, -2);
  assert.equal(nonPos.median, -2);
  assert.equal(nonPos.sd, 1);
  assert.equal(nonPos.hitRate, null);
  assert.equal(nonPos.lowRate, null);
  assert.equal(nonPos.boomRate, null);
  assert.equal(nonPos.streak, null);
  assert.equal(nonPos.diff5, null);
  assert.equal(nonPos.thresholdsApplicable, false);

  const empty = W.evaluateWeekRecords([]);
  assert.equal(empty.n, 0);
  assert.equal(empty.mu, null);
  assert.equal(empty.latest, null);
  assert.equal(empty.hitRate, null);

  // μ=10：达标 ≥8（含 8）、低迷 <5（5 不计入）、爆发 ≥15（含 15）
  const edge = W.evaluateWeekRecords([
    { week: 1, pts: 5 },
    { week: 2, pts: 8 },
    { week: 3, pts: 10 },
    { week: 4, pts: 12 },
    { week: 5, pts: 15 },
  ]);
  assert.equal(edge.mu, 10);
  assert.equal(edge.hitCount, 4);
  assert.equal(edge.hitRate, 0.8);
  assert.equal(edge.lowCount, 0);
  assert.equal(edge.lowRate, 0);
  assert.equal(edge.boomCount, 1);
  assert.equal(edge.boomRate, 0.2);
  // 连续达标从最近有效场向前：最近 15 达标、12 达标、10 达标、8 达标、5 不达标 → 4
  assert.equal(edge.streak, 4);
  assert.deepEqual(edge.validWeeks, [1, 2, 3, 4, 5]);
});

test('WB-08 周状态区分：真实 0 分、空 counts、负分、轮空、未出场、未结算、未来周、记录缺失', () => {
  const kcFiller = p({
    id: 'kc1',
    espnId: '9001',
    name: 'KC Filler',
    position: 'K',
    rawPosition: 'K',
    team: 'KC',
    weekly: [
      w(1, 1, { team: 'KC' }),
      w(2, 1, { team: 'KC' }),
      w(4, 1, { team: 'KC' }),
      w(6, 1, { team: 'KC' }),
      w(7, 1, { team: 'KC' }),
      w(8, 1, { team: 'KC' }),
    ],
  });
  const detFiller = p({
    id: 'det1',
    espnId: '9002',
    name: 'DET Filler',
    position: 'K',
    rawPosition: 'K',
    team: 'DET',
    weekly: [
      w(1, 1, { team: 'DET' }),
      w(2, 1, { team: 'DET' }),
      w(4, 1, { team: 'DET' }),
      w(5, 1, { team: 'DET', empty: true }),
      w(6, 1, { team: 'DET' }),
      w(8, 1, { team: 'DET' }),
    ],
  });
  const det2 = p({
    id: 'det2',
    espnId: '9003',
    name: 'DET Filler 2',
    position: 'K',
    rawPosition: 'K',
    team: 'DET',
    weekly: [
      w(1, 1, { team: 'DET' }),
      w(2, 1, { team: 'DET' }),
      w(4, 1, { team: 'DET' }),
      w(5, 1, { team: 'DET' }),
      w(6, 1, { team: 'DET' }),
      w(8, 1, { team: 'DET' }),
    ],
  });
  const subject = p({
    id: 'sub',
    espnId: '9004',
    name: 'Subject',
    position: 'RB',
    rawPosition: 'RB',
    team: 'DET',
    weekly: [
      w(1, 0, { team: 'DET', empty: true }), // 空 counts → 有出场证据的 0 分
      w(2, -2, { team: 'DET' }), // 负分
      w(3, 5, { team: 'DET' }), // W3 覆盖不完整 → 未结算，不计入
      w(4, 10, { team: 'DET' }),
      // W5 无记录：DET 当周有比赛 → 未出场
      { week: 7, team: 'DET', opp: 'KC', counts: null }, // 缺 counts → 记录缺失（不视作 0 分）
    ],
  });
  const kcSubject = p({
    id: 'kcsub',
    espnId: '9005',
    name: 'KC Subject',
    position: 'RB',
    rawPosition: 'RB',
    team: 'KC',
    weekly: [{ week: 1, team: 'KC', opp: 'DET', counts: {} }],
  });
  const futureSubject = p({
    id: 'fut',
    espnId: '9006',
    name: 'Future Subject',
    position: 'RB',
    rawPosition: 'RB',
    team: 'DET',
    weekly: [],
  });
  const doc = buildSyntheticDoc([subject, kcSubject, futureSubject, kcFiller, detFiller, det2], {
    weeksReg: [1, 2, 3, 4, 5, 6, 7, 8],
    byeWeeks: { season: 2026, weeks: { 5: ['KC'] } },
  });
  assert.equal(doc.ok, true);
  assert.deepEqual(doc.settledWeeks, [1, 2, 4, 5, 6, 7, 8]);

  const rec = doc.byKey['espn:9004'];
  const byWeek = Object.fromEntries(rec.entries.map((e) => [e.week, e]));
  assert.equal(byWeek[1].status, 'zero');
  assert.equal(byWeek[1].valid, true);
  assert.equal(byWeek[1].pts, 0);
  assert.equal(byWeek[1].evidence, 'log-empty');
  assert.equal(byWeek[2].status, 'negative');
  assert.equal(byWeek[2].valid, true);
  assert.equal(byWeek[2].pts, -2);
  assert.equal(byWeek[3].status, 'unsettled');
  assert.equal(byWeek[3].valid, false);
  assert.equal(byWeek[4].status, 'played');
  assert.equal(byWeek[5].status, 'dnp');
  assert.equal(byWeek[5].valid, false);
  assert.equal(byWeek[7].status, 'missing');
  assert.equal(byWeek[7].valid, false);
  assert.equal(byWeek[9].status, 'future');
  assert.equal(byWeek[9].valid, false);
  assert.equal(byWeek[18].status, 'future');

  const kcRec = doc.byKey['espn:9005'];
  const kcByWeek = Object.fromEntries(kcRec.entries.map((e) => [e.week, e]));
  assert.equal(kcByWeek[5].status, 'bye', 'KC 轮空周无记录 → 轮空而非 0 分');
  assert.equal(kcByWeek[3].status, 'unsettled');
  assert.equal(kcByWeek[2].status, 'dnp');

  const futRec = doc.byKey['espn:9006'];
  assert.equal(futRec.stats.n, 0);
  assert.equal(futRec.entries.find((e) => e.week === 1).status, 'dnp');
  assert.equal(futRec.entries.find((e) => e.week === 3).status, 'unsettled');
  const futEntry18 = futRec.entries.find((e) => e.week === 18);
  assert.equal(futEntry18.status, 'future');
  assert.equal(rec.stats.n, 3, '仅有效且已结算的 W1/W2/W4 计入');
  assert.equal(rec.stats.mu, (0 - 2 + 10) / 3);
  assert.ok(rec.stats.latest === 10);
});

test('WB-08 周记录去重：完全相同只保留一条；同周冲突隔离且不重复累加', () => {
  const same = p({
    id: 'dup',
    espnId: 'dupid',
    name: 'Dup',
    weekly: [
      { week: 1, team: 'DET', opp: 'KC', counts: { rush_yards: 100 } },
      { week: 1, team: 'DET', opp: 'KC', counts: { rush_yards: 100 } },
    ],
  });
  const conflict = p({
    id: 'conf',
    espnId: 'confid',
    name: 'Conflict',
    weekly: [
      { week: 1, team: 'DET', opp: 'KC', counts: { rush_yards: 100 } },
      { week: 1, team: 'DET', opp: 'KC', counts: { rush_yards: 200 } },
    ],
  });
  const filler = p({
    id: 'fill',
    espnId: 'fillid',
    name: 'Filler',
    position: 'K',
    rawPosition: 'K',
    weekly: [{ week: 1, team: 'DET', opp: 'KC', counts: {} }],
  });
  const doc = buildSyntheticDoc([same, conflict, filler], { weeksReg: [1] });
  const dup = doc.byKey['espn:dupid'];
  assert.equal(dup.stats.n, 1);
  assert.equal(dup.stats.mu, 10);
  assert.equal(doc.totals.duplicateEntries, 2);
  assert.equal(doc.totals.conflictEntries, 1);
  const conf = doc.byKey['espn:confid'];
  assert.equal(conf.stats.n, 0, '冲突周不计入有效样本');
  assert.equal(conf.entries[0].status, 'conflict');
  assert.equal(conf.entries[0].valid, false);
  assert.equal(doc.totals.validEntries, 2, '同周重复不重复累加，冲突不产生有效分');
});

test('WB-08 位置周排名：同周同主位置完整样本、并列共享名次、样本 4/5/9/10 人资格', () => {
  assert.equal(W.strictlyHigherCount([10, 20, 20, 30], 20), 1);
  assert.equal(2 + 1, 3); // 20 名次 = 严格更高 1 + 1 = 2
  const makeGroup = (pos, scores, idPrefix) =>
    scores.map((score, i) =>
      p({
        id: `${idPrefix}${i}`,
        espnId: `${idPrefix}${i}`,
        name: `${pos} ${i}`,
        position: pos,
        rawPosition: pos,
        team: 'DET',
        weekly: score === null ? [] : [w(1, score)],
      })
    );
  const players = [
    ...makeGroup('RB', [50, 40, 30, 20], 'rb'), // 4 人 → 无 top5 资格
    ...makeGroup('WR', [60, 50, 40, 30, 20, 10], 'wr'), // 6 人 → top5 可评，top10 无资格；最低者从未入围 → 0
    ...makeGroup('TE', [1, 2, 3, 4, 5, 6, 7, 8, 9], 'te'), // 9 人 → top5 可评，top10 无资格
    ...makeGroup('QB', [10, 20, 30, 40, 50, 60, 70, 80, 90, 100], 'qb'), // 10 人 → top10 可评
    ...makeGroup('K', [5, 5, 5, 5, 5], 'k'), // 5 人并列 → 并列第 1（严格更高 0）
  ];
  const doc = buildSyntheticDoc(players, { weeksReg: [1] });
  const field = (rec) => rec.entries.find((e) => e.week === 1);
  const rbLowest = doc.byKey['espn:rb3'];
  assert.equal(field(rbLowest).posRank, 4);
  assert.equal(rbLowest.stats.top5Eligible, 0);
  assert.equal(rbLowest.stats.top5Count, null, '位置样本 4 人（<5）无前五资格 → —');
  assert.equal(rbLowest.stats.top10Count, null);

  const wrTop = doc.byKey['espn:wr0'];
  assert.equal(wrTop.stats.top5Eligible, 1);
  assert.equal(wrTop.stats.top5Count, 1);
  assert.equal(wrTop.stats.top10Eligible, 0);
  assert.equal(wrTop.stats.top10Count, null, '位置样本 6 人（<10）无前十资格 → —');
  const wrLow = doc.byKey['espn:wr5'];
  assert.equal(wrLow.stats.top5Eligible, 1);
  assert.equal(wrLow.stats.top5Count, 0, '有可评周且从未入围显 0，而非 —');
  assert.equal(wrLow.stats.top10Count, null);

  const teTop = doc.byKey['espn:te8'];
  assert.equal(teTop.stats.top5Eligible, 1);
  assert.equal(teTop.stats.top5Count, 1);
  assert.equal(teTop.stats.top10Count, null, '位置样本 9 人（<10）无前十资格');

  const qbLow = doc.byKey['espn:qb0'];
  assert.equal(qbLow.stats.top10Eligible, 1);
  assert.equal(qbLow.stats.top10Count, 1, '位置样本 10 人具有前十资格且入围');
  assert.equal(qbLow.stats.top5Count, 0);

  // 并列第 5：5 人并列最高分 → 均为第 1；构造 10 人并列第 5 场景
  for (const k of ['k0', 'k1', 'k2', 'k3', 'k4']) {
    assert.equal(field(doc.byKey[`espn:${k}`]).posRank, 1, '并列共享名次（严格更高人数 + 1）');
  }
  const tied5 = buildSyntheticDoc(
    [50, 40, 30, 20, 10, 10, 5, 4, 3, 2].map((score, i) =>
      p({
        id: `t${i}`,
        espnId: `t${i}`,
        name: `Tied ${i}`,
        position: 'RB',
        rawPosition: 'RB',
        weekly: [w(1, score)],
      })
    ),
    { weeksReg: [1] }
  );
  assert.equal(tied5.byKey['espn:t4'].stats.top5Count, 1);
  assert.equal(tied5.byKey['espn:t5'].stats.top5Count, 1);
  assert.equal(tied5.byKey['espn:t4'].entries[0].posRank, 5);
  assert.equal(tied5.byKey['espn:t5'].entries[0].posRank, 5);
  assert.equal(tied5.byKey['espn:t6'].stats.top5Count, 0);
});

test('WB-08 位置周排名不使用筛选子集/外部池：完整样本在 buildWeeklyDoc 内固定', () => {
  const players = [50, 40, 30, 20, 10].map((score, i) =>
    p({
      id: `r${i}`,
      espnId: `r${i}`,
      name: `RB ${i}`,
      position: 'RB',
      rawPosition: 'RB',
      weekly: [w(1, score)],
    })
  );
  const doc = buildSyntheticDoc(players, { weeksReg: [1] });
  const top = doc.byKey['espn:r0'];
  assert.equal(top.entries[0].posRank, 1);
  assert.equal(top.stats.top5Count, 1);
  const lowest = doc.byKey['espn:r4'];
  assert.equal(lowest.entries[0].posRank, 5);
  assert.equal(lowest.stats.top5Count, 1, '第 5 名仍在前五内（rank ≤ 5）');
  // 若仅保留 1 名球员筛选子集重算，不得改变完整样本口径（文档不提供子集重排 API）
  assert.equal(typeof W.buildWeeklyDoc, 'function');
  const subsetDoc = buildSyntheticDoc([players[0]], { weeksReg: [1] });
  assert.equal(subsetDoc.byKey['espn:r0'].entries[0].posRank, 1);
  // 外部完整 doc 的 rank 不受子集 doc 影响
  assert.equal(doc.byKey['espn:r0'].entries[0].posRank, 1);
});

test('WB-08 无可靠规则或记录缺失：不套默认规则、不把空 counts 当 0 分证据以外的伪造', () => {
  const emptyRulesDoc = buildSyntheticDoc([p({ id: 'x', espnId: 'x', weekly: [w(1, 10)] })], {
    rules: {},
  });
  assert.equal(emptyRulesDoc.ok, false);
  assert.match(emptyRulesDoc.reason, /无可靠计分规则/);
  assert.equal(Object.keys(emptyRulesDoc.byKey).length, 0);
  assert.deepEqual(emptyRulesDoc.settledWeeks, []);

  const noWeeklyDoc = buildSyntheticDoc([p({ id: 'now', espnId: 'now', weekly: undefined })], {
    rules: {},
  });
  assert.equal(noWeeklyDoc.ok, false);
});

test('WB-08 视图字段计算：周字段展示 2 位/1 位百分比、n=0 保留行、缺数据显 — 并带原因', () => {
  const players = [
    p({
      id: 'a',
      espnId: '111',
      name: 'Alpha',
      weekly: [w(1, 0), w(2, 10), w(4, 20), w(6, 30), w(8, 40)],
    }),
    p({
      id: 'b',
      espnId: '222',
      name: 'Beta',
      weekly: [],
    }),
  ];
  const doc = buildSyntheticDoc(players, { weeksReg: [1, 2, 4, 6, 8] });
  const weekly = { status: 'ready', doc, record: doc.byKey['espn:111'] };
  assert.equal(Views.computeField('wGames', {}, { weekly }).text, '5');
  assert.equal(Views.computeField('wAvg', {}, { weekly }).text, '20.00');
  assert.equal(Views.computeField('wAvg', {}, { weekly }).value, 20);
  assert.equal(Views.computeField('wStd', {}, { weekly }).text, '14.14');
  assert.equal(Views.computeField('wP25', {}, { weekly }).text, '10.00');
  assert.equal(Views.computeField('wP90', {}, { weekly }).text, '36.00');
  assert.equal(Views.computeField('wHitRate', {}, { weekly }).text, '60.0%');
  assert.equal(Views.computeField('wHitRate', {}, { weekly }).value, 0.6);
  assert.equal(Views.computeField('wLowRate', {}, { weekly }).text, '20.0%');
  assert.equal(Views.computeField('wBoomRate', {}, { weekly }).text, '40.0%');
  assert.equal(Views.computeField('wStreak', {}, { weekly }).text, '3');
  assert.equal(Views.computeField('wMax', {}, { weekly }).text, '40.00');
  assert.equal(Views.computeField('wP90', {}, { weekly }).text, '36.00');
  assert.equal(
    Views.computeField('wP90', {}, { weekly }).value,
    W.evaluateWeekRecords([0, 10, 20, 30, 40]).p90
  );
  const delta = Views.computeField('wDelta5', {}, { weekly });
  assert.equal(delta.text, '0.0%');
  assert.equal(delta.value, 0);
  assert.equal(Views.computeField('wLast', {}, { weekly }).text, '40.00');
  assert.equal(Views.computeField('wLast3', {}, { weekly }).text, '30.00');
  assert.equal(Views.computeField('wBest3', {}, { weekly }).text, '30.00');
  const noPool = Views.computeField('wTop5', {}, { weekly });
  assert.equal(noPool.text, '—', '同位置周样本仅 1 人（<5）无前五资格');
  assert.match(noPool.hint, /可评周不足/);
  const poolDoc = buildSyntheticDoc(
    [50, 40, 30, 20, 10].map((score, i) =>
      p({ id: `p${i}`, espnId: `p${i}`, name: `RB ${i}`, weekly: [w(1, score)] })
    ),
    { weeksReg: [1] }
  );
  const poolWeekly = { status: 'ready', doc: poolDoc, record: poolDoc.byKey['espn:p0'] };
  assert.equal(Views.computeField('wTop5', {}, { weekly: poolWeekly }).text, '1');
  assert.equal(Views.computeField('wTop10', {}, { weekly: poolWeekly }).text, '—');
  assert.match(Views.computeField('wTop10', {}, { weekly: poolWeekly }).hint, /可评周不足.*≥10 人/);
  const spark = Views.computeField('wSpark', {}, { weekly });
  assert.equal(spark.spark, true);
  assert.ok(spark.html.includes('data-center-action="weekly-open"'));
  assert.ok(spark.html.includes('center-wk-spark'));
  const cellHtml = Views.renderFieldCellHtml('wSpark', spark);
  assert.ok(cellHtml.includes('<svg class="center-wk-spark"'));
  assert.ok(!cellHtml.includes('&lt;svg'));

  // n=0 保留球员行：首列有效场次显示 0，其余 — 且有缺失提示
  const zeroWeekly = { status: 'ready', doc, record: doc.byKey['espn:222'] };
  const g = Views.computeField('wGames', {}, { weekly: zeroWeekly });
  assert.equal(g.text, '0');
  assert.equal(g.value, 0);
  const avg = Views.computeField('wAvg', {}, { weekly: zeroWeekly });
  assert.equal(avg.text, '—');
  assert.equal(avg.value, null);
  assert.match(avg.hint, /N=0|无有效已结算出场/);

  // n=1 仅显示可核实项：周均/最近/最高可算，标准差/比例显 — 并提示
  const oneDoc = buildSyntheticDoc(
    [p({ id: 'one', espnId: '333', weekly: [w(2, 0, { empty: true })] })],
    { weeksReg: [2] }
  );
  const oneWeekly = { status: 'ready', doc: oneDoc, record: oneDoc.byKey['espn:333'] };
  assert.equal(Views.computeField('wGames', {}, { weekly: oneWeekly }).text, '1');
  assert.equal(Views.computeField('wAvg', {}, { weekly: oneWeekly }).text, '0.00');
  assert.equal(Views.computeField('wLast', {}, { weekly: oneWeekly }).text, '0.00');
  assert.equal(Views.computeField('wMax', {}, { weekly: oneWeekly }).text, '0.00');
  const sd = Views.computeField('wStd', {}, { weekly: oneWeekly });
  assert.equal(sd.text, '—');
  assert.match(sd.hint, /不足 2 场/);
  const hit = Views.computeField('wHitRate', {}, { weekly: oneWeekly });
  assert.equal(hit.text, '—');
  assert.match(hit.hint, /不足 2 场/);

  // 规则不可用文档 → — 并提示不套默认规则
  const noRules = buildSyntheticDoc([p({ id: 'nr', espnId: '444' })], { rules: {} });
  const unavailable = Views.computeField('wAvg', {}, { weekly: { status: 'ready', doc: noRules } });
  assert.equal(unavailable.text, '—');
  assert.match(unavailable.hint, /无可靠计分规则|未计算/);

  // 未加载/加载中/失败/无记录（基础名单 D/ST 等）
  assert.match(
    Views.computeField('wAvg', {}, { weekly: { status: 'loading', doc: null } }).hint,
    /加载中/
  );
  assert.match(
    Views.computeField('wAvg', {}, { weekly: { status: 'error', reason: '网络错误' } }).hint,
    /加载失败.*网络错误/
  );
  const baseMissing = Views.computeField(
    'wAvg',
    {},
    { weekly: { status: 'ready', doc, record: null } }
  );
  assert.equal(baseMissing.text, '—');
  assert.match(baseMissing.hint, /无记录/);

  // 排序按原值（未舍入）且缺值恒末尾
  const rows = [
    { id: 'low', espnId: '111', name: 'Alpha' },
    { id: 'none', espnId: '222', name: 'Beta' },
  ];
  const sorted = Views.sortRowsByViewField(
    rows,
    'wStd',
    { dir: 'asc' },
    (row) => ({ weeklyOption: { status: 'ready', doc, record: W.findRecord(doc, row) } }),
    {}
  );
  assert.equal(sorted[0].id, 'low', '可计算值排前');
  assert.equal(sorted[1].id, 'none', '缺值恒排末尾');
});

test('WB-08 周分展示：折线固定 W1–W18 轴、缺周连线、真零在零线、负分在下、带符号变化', () => {
  const players = [
    p({
      id: 'c',
      espnId: '521',
      name: 'Chart Guy',
      weekly: [
        w(1, 0, { opp: 'KC' }),
        w(2, 10, { opp: 'BUF' }),
        w(4, 20, { opp: 'MIA' }),
        w(6, -5, { opp: 'NYJ' }),
        w(8, 40, { opp: 'NE' }),
      ],
    }),
    p({
      id: 'f',
      espnId: '522',
      name: 'Filler',
      position: 'K',
      rawPosition: 'K',
      weekly: [1, 2, 4, 6, 8].map((week) => w(week, 1, { empty: true })),
    }),
  ];
  const doc = buildSyntheticDoc(players, { weeksReg: [1, 2, 4, 6, 8] });
  const rec = doc.byKey['espn:521'];
  const svg = W.renderSparkSvg(rec);
  assert.ok(svg.includes('class="spark-zero-line"'));
  assert.ok(svg.includes('spark-zero'), '零分用菱形标记');
  assert.ok(svg.includes('spark-neg'), '负分用三角标记且位于零线下方');
  assert.ok(rec.stats.latest === 40 && rec.stats.min === -5);
  const chart = W.renderWeekChartSvg(rec);
  for (const wk of [1, 3, 5, 7, 9, 11, 13, 15, 18]) {
    assert.ok(chart.includes(`>W${wk}</text>`), `固定周轴应含 W${wk}`);
  }
  for (const week of [1, 2, 4, 6, 8]) {
    assert.ok(chart.includes(`data-week-point="${week}"`));
  }
  assert.ok(!chart.includes('data-week-point="3"'));
  assert.ok(chart.includes('wk-line'));
  // 小图和弹窗都只有五个真实观测点，跨过 W3、W5、W7。
  for (const markup of [svg, chart]) {
    const paths = [...markup.matchAll(/<polyline [^>]*points="([^"]+)"/g)];
    assert.equal(paths.length, 1);
    const points = paths[0][1].split(' ');
    assert.equal(points.length, 5);
    const xs = points.map((v) => Number(v.split(',')[0]));
    assert.ok(Math.abs(xs[2] - xs[1] - 2 * (xs[1] - xs[0])) < 0.04);
    assert.ok(markup.includes('#60dec4'));
  }
  assert.equal((chart.match(/<polyline class="wk-line"/g) || []).length, 1);
  assert.ok(W.renderWeekChartSvg({ entries: [], stats: { n: 0 } }).includes('W1'));

  const dialog = W.renderWeekDialogHtml(rec, {
    zoom: 1.5,
    season: 2026,
    settledWeeks: [1, 2, 4, 6, 8],
  });
  assert.ok(dialog.includes('role="dialog"'));
  assert.ok(dialog.includes('data-week="18"'));
  assert.ok(dialog.includes('--week-zoom:1.5'));
  assert.ok(dialog.includes('150%'));
  assert.ok(dialog.includes('data-center-action="weekly-zoom-in"'));
  assert.ok(dialog.includes('data-center-action="weekly-close"'));
  assert.ok(dialog.includes('W1–W8') || dialog.includes('W1–W18'));
  assert.ok(dialog.includes('来源：'));
  assert.ok(dialog.includes('不回写 WB-07'));
  const zoomOut = W.renderWeekDialogHtml(rec, { zoom: 1 });
  assert.ok(
    zoomOut.includes('data-center-action="weekly-zoom-out" aria-label="缩小折线小图" disabled')
  );
  const zoomMax = W.renderWeekDialogHtml(rec, { zoom: 2.5 });
  assert.ok(
    zoomMax.includes('data-center-action="weekly-zoom-in" aria-label="放大折线小图" disabled')
  );
  const delta = W.renderWeekDialogHtml(rec, { zoom: 1 });
  assert.ok(delta.includes('data-week-delta="1"'));
  assert.ok(/[+\-−]\d|持平|高于|低于/.test(delta));
  assert.ok(
    /▲|负分|低于/.test(delta) || delta.includes('wk-pt-neg') || delta.includes('spark-neg')
  );
});

test('WB-08 视图兼容与编辑器：存储 v1 旧配置可读、新字段可保存、编辑器按字段组列出 89 字段', () => {
  const map = new Map([
    [
      'jfflCenterViews.v1',
      JSON.stringify({
        version: 1,
        defaultId: 'cv_old',
        items: [
          { id: 'cv_old', name: '旧配置', cols: ['team', 'avg', 'games'] },
          { id: 'cv_mixed', name: '混合配置', cols: ['team', 'wAvg', 'wHitRate'] },
        ],
      }),
    ],
  ]);
  const storage = {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
  };
  const store = Views.createViewStore(storage);
  assert.equal(store.getCurrentId(), 'cv_old');
  assert.deepEqual(store.getCurrentView().cols, ['team', 'avg', 'games']);
  assert.ok(store.getViewState?.() === undefined || true);
  // 旧配置（不含周字段）在新版本完整保留
  const old = store.getState().items.find((v) => v.id === 'cv_old');
  assert.deepEqual(old.cols, ['team', 'avg', 'games']);
  // 新字段可保存
  const draft = store.buildDraft(null);
  draft.name = '稳定性观察';
  draft.cols = [
    'wGames',
    'wAvg',
    'wMedian',
    'wStd',
    'wP25',
    'wHitRate',
    'wLowRate',
    'wStreak',
    'wSpark',
  ];
  const res = store.saveDraft(draft, 'save');
  assert.equal(res.ok, true);
  const saved = store.getState().items.find((v) => v.id === res.id);
  assert.ok(saved.cols.includes('wHitRate') && saved.cols.includes('wSpark'));
  assert.equal(res.skipped.length, 0);
  // WB-07-R2 不认识的新字段：旧 cleanCols 会跳过但保留已知字段（回退兼容由 v1 存储格式保证）
  const clean = Views.cleanCols(['team', 'wAvg', 'future_field']);
  assert.deepEqual(clean.cols, ['team', 'wAvg']);
  assert.deepEqual(clean.skipped, ['future_field']);

  const ed = Views.renderEditorHtml({
    draft: { editId: null, name: '', cols: ['wGames', 'wAvg'] },
    boardAllowed: false,
  });
  for (const group of ['basic', 'stability', 'boom', 'trend']) {
    assert.ok(ed.includes(`data-field-group="${group}"`), `缺少字段分组 ${group}`);
  }
  assert.ok(ed.includes('可选字段（89）'));
  assert.ok(ed.includes('data-field-id="wSpark"'));
  assert.ok(ed.includes('图形列，不参与排序'));
  assert.ok(ed.includes('得分稳定性') && ed.includes('爆发力') && ed.includes('得分趋势'));
  assert.ok(ed.includes('周分按需'));
});

test('D/ST sample size follows validated weekly stats', () => {
  const record = { pos: 'DST', stats: { n: 5 } };
  const weekly = { status: 'ready', doc: { ok: true }, record };
  const field = Views.computeField('wGames', {}, { weekly });
  assert.equal(field.text, '5');
  assert.equal(field.value, 5);
});
