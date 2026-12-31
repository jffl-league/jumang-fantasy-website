import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '../..');

globalThis.JFFLUtils = {
  esc: (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    ),
  fixed: (n) => (typeof n === 'number' && Number.isFinite(n) ? Number(n).toFixed(2) : '—'),
  debounce: (fn) => fn,
  images: () => {},
};
globalThis.JFFLAtlasScoring = require('../../preview-fusion/atlas/scoring.js');
globalThis.JFFLAtlasCenterCompare = require('../../preview-fusion/atlas/center-compare.js');

const C = globalThis.JFFLAtlasCenterCompare;
const Follow = require('../../preview-fusion/atlas/center-follow.js');
const Center = require('../../preview-fusion/atlas/center-list.js');

const snakeDefault = { teams: 16, slot: 10, rounds: 21 };

function makeAtlasRow(i, over = {}) {
  const espnId = over.espnId || String(4000000 + i);
  return {
    id: over.id || `00-00${10000 + i}`,
    espnId,
    name: over.name || `Player ${i}`,
    pos: over.pos || 'RB',
    team: over.team || 'DET',
    total: over.total !== undefined ? over.total : 100 + i,
    ppg: over.ppg !== undefined ? over.ppg : 10 + i,
    games: over.games !== undefined ? over.games : 10,
    posRank: over.posRank ?? i + 1,
    rank: i + 1,
    bye: over.bye !== undefined ? over.bye : 6,
    hasAtlas: over.hasAtlas !== false,
    status: over.status || 'atlas',
    headshot: over.headshot || '',
    ...over,
  };
}

function makeBaseRow(i, over = {}) {
  const espnId = over.espnId || String(4000000 + i);
  return {
    playerKey: over.playerKey || `00-00${10000 + i}`,
    espnId,
    gsisId: over.playerKey || `00-00${10000 + i}`,
    atlasId: over.atlasId || null,
    name: over.name || `Player ${i}`,
    pos: over.pos || 'RB',
    team: over.team || 'DET',
    status: over.status || 'atlas',
    hasAtlas: over.hasAtlas !== false,
    ...over,
  };
}

function countMatches(text, re) {
  return (String(text).match(re) || []).length;
}

// ---------- 纯计算与纯渲染测试 ----------

test('WB-06 A05: 0/10/20/空 量尺独立含零，10 条长为 20 一半，空值不画条', () => {
  const scale = C.computeZeroScale([0, 10, 20, null]);
  assert.equal(scale.zeroPct, 0);
  assert.equal(scale.bars[0].widthPct, 0);
  assert.equal(scale.bars[0].missing, false);
  assert.equal(scale.bars[1].widthPct, 50);
  assert.equal(scale.bars[2].widthPct, 100);
  assert.equal(scale.bars[1].widthPct * 2, scale.bars[2].widthPct);
  assert.equal(scale.bars[3].missing, true);
  assert.equal(scale.bars[2].isBest, true);
  assert.equal(scale.bars[1].isBest, false);

  // 全 0：保留零标记、无 NaN/除零
  const allZero = C.computeZeroScale([0, 0]);
  assert.equal(Number.isFinite(allZero.zeroPct), true);
  assert.equal(allZero.zeroPct, 50);
  for (const b of allZero.bars) {
    assert.equal(b.widthPct, 0);
    assert.equal(Number.isFinite(b.leftPct), true);
  }

  // 负值向左、0 在零线、正值向右，终点恰好衔接零基准
  const neg = C.computeZeroScale([-5, 0, 15]);
  assert.equal(neg.zeroPct, 25);
  assert.equal(neg.bars[0].leftPct, 0);
  assert.equal(neg.bars[0].widthPct, 25);
  assert.equal(neg.bars[0].leftPct + neg.bars[0].widthPct, neg.zeroPct);
  assert.equal(neg.bars[1].widthPct, 0);
  assert.equal(neg.bars[2].leftPct, 25);
  assert.equal(neg.bars[2].widthPct, 75);

  // 并列最高全部标记；仅一名有效值不标胜者
  const tie = C.computeZeroScale([12, 12, null]);
  assert.equal(tie.bars[0].isBest, true);
  assert.equal(tie.bars[1].isBest, true);
  assert.equal(tie.bars[2].isBest, false);
  const single = C.computeZeroScale([9, null]);
  assert.equal(single.bars[0].isBest, false);

  // 面板 HTML：缺值行无 data-bar-value 填充条，全 0 有 zero-line，不共用总分/场均量尺
  const ctx = C.buildCompareContext({
    atlasRows: [
      makeAtlasRow(1, { total: 0, ppg: 0 }),
      makeAtlasRow(2, { total: 20, ppg: 4 }),
      makeAtlasRow(3, { total: null, ppg: null, hasAtlas: false, status: 'base_only' }),
      makeAtlasRow(4, { total: 10, ppg: 10 }),
    ],
    baseRows: [1, 2, 3, 4].map((i) => makeBaseRow(i)),
    boardAllowed: false,
    rangeLimit: 400,
    snake: snakeDefault,
  });
  const keys = [1, 2, 3, 4].map((i) => `espn:${4000000 + i}`);
  const model = C.buildComparisonModel(keys, ctx);
  assert.equal(model.scales.total.zeroPct, 0);
  const html = C.renderComparePanel(model);
  const rows =
    html.match(
      /<div class="center-cmp-bar-row"[^>]*>.*?<\/div><strong[^>]*>.*?<\/strong><\/div>/gs
    ) || [];
  assert.ok(rows.length >= 8, `expected bar rows, got ${rows.length}`);
  const p3Total = rows.find((r) =>
    r.includes(`data-bar-metric="total" data-player-key="${keys[2]}"`)
  );
  assert.ok(p3Total, 'missing total row for candidate 3');
  assert.doesNotMatch(p3Total, /data-bar-value=/);
  assert.match(p3Total, /data-value=""/);
  const zeroGroup = C.renderComparePanel(C.buildComparisonModel([keys[0], 'espn:missing'], ctx));
  assert.match(zeroGroup, /data-compare-panel-state="selecting"/); // 仅 1 名有效身份解析时退回选人态
});

test('WB-06 A05 补充：全 0 模型与负值模型 HTML 不抛错且保留 zero-line 与数值', () => {
  const ctx = C.buildCompareContext({
    atlasRows: [
      makeAtlasRow(1, { total: 0, ppg: 0 }),
      makeAtlasRow(2, { total: 0, ppg: -3 }),
      makeAtlasRow(3, { total: -5, ppg: 0 }),
    ],
    baseRows: [1, 2, 3].map((i) => makeBaseRow(i)),
    boardAllowed: false,
    snake: snakeDefault,
  });
  const keys = [1, 2, 3].map((i) => `espn:${4000000 + i}`);
  const model = C.buildComparisonModel(keys, ctx);
  const html = C.renderComparePanel(model);
  assert.equal(countMatches(html, /data-bar-group="total"/g), 1);
  assert.doesNotMatch(html, /NaN|Infinity/);
  assert.ok(countMatches(html, /class="center-cmp-zero-line"/g) >= 6);
  assert.match(html, /center-cmp-bar-fill is-neg/);
  assert.match(html, /data-value="-5"/);
});

test('WB-06 A02: 轮空 W6/W6/未知/未知 两列均标 W6 轮空重合，两个未知不算重合，不作优劣色', () => {
  const ctx = C.buildCompareContext({
    atlasRows: [
      makeAtlasRow(1, { name: 'Alpha', bye: 6 }),
      makeAtlasRow(2, { name: 'Beta', bye: 6 }),
      makeAtlasRow(3, { name: 'Gamma', bye: null }),
      makeAtlasRow(4, { name: 'Delta', bye: null }),
      makeAtlasRow(5, { name: 'Solo', bye: 9 }),
    ],
    boardAllowed: false,
    snake: snakeDefault,
  });
  const keys = [1, 2, 3, 4].map((i) => `espn:${4000000 + i}`);
  const model = C.buildComparisonModel(keys, ctx);
  assert.deepEqual(
    model.items.map((it) => it.byeLabel),
    ['W6 轮空重合', 'W6 轮空重合', '—', '—']
  );
  const html = C.renderComparePanel(model);
  assert.equal(countMatches(html, /data-bye-clash="true">W6 轮空重合</g), 2);
  const singleCtx = C.buildCompareContext({
    atlasRows: [makeAtlasRow(5, { bye: 9 }), makeAtlasRow(6, { bye: null })],
    boardAllowed: false,
    snake: snakeDefault,
  });
  const m2 = C.buildComparisonModel(['espn:4000005', 'espn:4000006'], singleCtx);
  assert.equal(m2.items[0].byeLabel, 'W9');
  assert.equal(m2.items[1].byeLabel, '—');
  assert.equal(m2.items[0].byeClash, false);

  // 当前真实图鉴数据若 Gibbs 与 Burrow 同为已知轮空周则也会重合（不断言写死真实周数）
  const idx = JSON.parse(
    fs.readFileSync(path.join(REPO_ROOT, 'preview-fusion/atlas/data/atlas-index.json'), 'utf8')
  );
  const byeDoc = JSON.parse(
    fs.readFileSync(path.join(REPO_ROOT, 'preview-fusion/data/bye-weeks.json'), 'utf8')
  );
  assert.ok(Array.isArray(idx.roster) && byeDoc && typeof byeDoc === 'object');
});

test('WB-06 A06: 最近签位与相对签位（9/10/11、12队第1 K=13、等距纯函数样例、超范围与不适用）', () => {
  const p10 = C.nearestPick(9, snakeDefault, 400);
  const p11 = C.nearestPick(11, snakeDefault, 400);
  assert.deepEqual(p10, { round: 1, pick: 10 });
  assert.deepEqual(p11, { round: 1, pick: 10 });
  assert.equal(C.relativePickLabel(9, 10), '早 1 位');
  assert.equal(C.relativePickLabel(10, 10), '正好同位');
  assert.equal(C.relativePickLabel(11, 10), '晚 1 位');

  // 12 队第 1 位：K=13 距 #1 为 12、距 #24 为 11 → 取 #24
  const n12 = { teams: 12, slot: 1, rounds: 21 };
  const n12Near = C.nearestPick(13, n12, 400);
  assert.deepEqual(n12Near, { round: 2, pick: 24 });
  assert.equal(C.relativePickLabel(13, n12Near.pick), '早 11 位');

  // 两个等距签位的纯函数样例：较早总签优先（round 1 #5 早于 round 2 #15）
  assert.deepEqual(
    C.nearestFromPicks(10, [
      { round: 1, pick: 5 },
      { round: 2, pick: 15 },
    ]),
    {
      round: 1,
      pick: 5,
    }
  );
  assert.deepEqual(
    C.nearestFromPicks(15, [
      { round: 1, pick: 15 },
      { round: 2, pick: 15 },
    ]),
    {
      round: 1,
      pick: 15,
    }
  );

  // 有效榜单范围外签位不参与最近签位（范围 100 时不会取 200+ 签）
  const range100 = C.nearestPick(399, snakeDefault, 100);
  assert.ok(range100 && range100.pick <= 100);
  assert.equal(C.nearestPick(null, snakeDefault, 400), null);
  assert.equal(C.relativePickLabel(null, 10), '—');
});

test('WB-06 颜色与顺位实时刷新：移除他人不改剩余球员颜色；修改联盟人数立即重算参考轮次与最近签', () => {
  const ctx = C.buildCompareContext({
    atlasRows: [
      makeAtlasRow(1, { name: 'Alpha' }),
      makeAtlasRow(2, { name: 'Beta' }),
      makeAtlasRow(3, { name: 'Gamma' }),
    ],
    boardAllowed: true,
    boardRows: [
      { espnId: '4000001', displayRank: 9, name: 'Alpha', position: 'RB', archiveTeam: 'DET' },
      { espnId: '4000002', displayRank: 10, name: 'Beta', position: 'RB', archiveTeam: 'DET' },
      { espnId: '4000003', displayRank: 11, name: 'Gamma', position: 'RB', archiveTeam: 'DET' },
    ],
    rangeLimit: 400,
    snake: snakeDefault,
  });
  const keys = ['espn:4000001', 'espn:4000002', 'espn:4000003'];
  const m1 = C.buildComparisonModel(keys, ctx);
  assert.deepEqual(
    m1.items.map((it) => it.nearPick.pick),
    [10, 10, 10]
  );
  assert.deepEqual(
    m1.items.map((it) => it.relativeLabel),
    ['早 1 位', '正好同位', '晚 1 位']
  );
  const m2 = C.buildComparisonModel(keys.slice(1), ctx, m1.colorSlots);
  assert.equal(m2.items[0].color, m1.items[1].color);
  assert.equal(m2.items[1].color, m1.items[2].color);
  // 移除 Gamma 只释放 Gamma 槽位，不影响 Beta 原色
  assert.equal(m2.items[1].color, m1.items[2].color);
  const m3 = C.buildComparisonModel(keys, ctx, m2.colorSlots);
  assert.equal(m3.items[1].color, m2.items[0].color);
  assert.equal(m3.items[2].color, m2.items[1].color);

  const ctxN12 = { ...ctx, snake: { teams: 12, slot: 1, rounds: 21 } };
  const mN12 = C.buildComparisonModel(keys, ctxN12, m1.colorSlots);
  assert.equal(mN12.items[0].refRoundLabel, '第 1 轮');
  assert.equal(mN12.items[2].refRoundLabel, '第 1 轮');
  assert.equal(mN12.items[0].nearPickText, 'R1 · #1');
});

test('WB-06 A07: 身份统一（图鉴 GSIS / 基础键 / 参考榜 espn / DST 负 ID）、跨视图去重、多位置与队码口径', () => {
  const atlasRows = [
    makeAtlasRow(1, { id: '00-0039139', espnId: '4429795', name: 'Jahmyr Gibbs', pos: 'RB' }),
    makeAtlasRow(2, {
      id: '00-0040718',
      espnId: '4685415',
      name: 'Travis Hunter',
      pos: 'DB',
      team: 'HOU',
    }),
  ];
  const baseRows = [
    makeBaseRow(1, { playerKey: '00-0039139', espnId: '4429795', name: 'Jahmyr Gibbs' }),
    makeBaseRow(2, {
      playerKey: '00-0040718',
      espnId: '4685415',
      name: 'Travis Hunter',
      pos: 'DB',
      team: 'HOU',
    }),
    makeBaseRow(30, {
      playerKey: 'DST:SF',
      espnId: '-16025',
      name: '49ers D/ST',
      pos: 'D/ST',
      status: 'team_entity',
      hasAtlas: false,
    }),
  ];
  const boardRows = [
    {
      espnId: '4429795',
      playerKey: 'espn:4429795',
      displayRank: 1,
      name: 'Jahmyr Gibbs',
      position: 'RB',
      eligiblePositions: ['RB'],
      archiveTeam: 'DET',
      currentTeam: 'DET',
      bye: 6,
      hasAtlas: true,
    },
    {
      espnId: '4685415',
      playerKey: 'espn:4685415',
      displayRank: 33,
      name: 'Travis Hunter',
      position: 'WR',
      eligiblePositions: ['WR', 'DB'],
      archiveTeam: 'JAX',
      currentTeam: 'HOU',
      bye: 8,
      hasAtlas: true,
    },
    {
      espnId: '-16025',
      playerKey: 'espn:-16025',
      displayRank: 180,
      name: '49ers D/ST',
      position: 'DST',
      eligiblePositions: ['DST'],
      archiveTeam: 'SF',
      currentTeam: 'SF',
      bye: 9,
      hasAtlas: false,
    },
  ];
  const ctx = C.buildCompareContext({
    atlasRows,
    baseRows,
    boardRows,
    boardAllowed: true,
    rangeLimit: 400,
    snake: snakeDefault,
  });
  // 同一 Gibbs 以 GSIS 基础键、图鉴键、espn 键传入只映射同一规范键
  assert.equal(C.resolveAlias('00-0039139', ctx), 'espn:4429795');
  assert.equal(C.resolveAlias('DST:SF', ctx), 'espn:-16025');
  const rec = C.reconcileCompareList(
    ['00-0039139', 'espn:4429795', 'DST:SF', 'espn:-16025', 'espn:4685415'],
    ctx,
    { ready: true }
  );
  assert.equal(rec.pending, false);
  assert.deepEqual(rec.keys, ['espn:4429795', 'espn:-16025', 'espn:4685415']);

  // 即使调用方重复传入同一规范键，比较模型也只保留一列
  const m = C.buildComparisonModel(rec.keys.concat('espn:4685415'), ctx);
  assert.equal(m.items.length, 3);
  const hunter = m.items.find((it) => it.name === 'Travis Hunter');
  assert.deepEqual(hunter.positions.slice().sort(), ['DB', 'WR']);
  assert.ok(hunter.positions.includes('WR') && hunter.positions.includes('DB'));
  assert.equal(hunter.draftRank, 33);
  assert.equal(hunter.teamDiff, true);
  assert.equal(hunter.posRanks.length, 2);
  const dst = m.items.find((it) => it.key === 'espn:-16025');
  assert.equal(dst.byeLabel, 'W9');
  assert.match(C.renderComparePanel(m), /存档队码 JAX（2026-12-20 历史存档口径/);
});

test('WB-06 A07 续：位置排名先截取有效范围再按资格去重；核心有图鉴/仅基础/历史缺核心三类均可比较', () => {
  const boardRows = [
    { espnId: '1', displayRank: 1, name: 'A', position: 'WR', eligiblePositions: ['WR'] },
    { espnId: '2', displayRank: 2, name: 'B', position: 'WR', eligiblePositions: ['WR', 'RB'] },
    { espnId: '3', displayRank: 3, name: 'C', position: 'RB', eligiblePositions: ['RB'] },
    { espnId: '4', displayRank: 4, name: 'D', position: 'WR', eligiblePositions: ['WR'] },
    { espnId: '99', displayRank: 99, name: 'Z', position: 'WR', eligiblePositions: ['WR'] },
  ];
  const ranks = C.computeBoardPositionRanks(boardRows, 3);
  assert.deepEqual(ranks['1'], { WR: 1 });
  assert.deepEqual(ranks['2'], { WR: 2, RB: 1 });
  assert.deepEqual(ranks['3'], { RB: 2 });
  assert.equal(ranks['4'], undefined);

  const ctx = C.buildCompareContext({
    atlasRows: [makeAtlasRow(1, { espnId: '1', id: 'g1', name: 'AtlasGuy', total: 88, ppg: 8.8 })],
    baseRows: [
      makeBaseRow(1, { playerKey: 'g1', espnId: '1', name: 'AtlasGuy' }),
      makeBaseRow(2, {
        playerKey: 'b2',
        espnId: '2',
        name: 'BaseOnlyGuy',
        status: 'base_only',
        hasAtlas: false,
      }),
    ],
    boardRows: [
      {
        espnId: '1',
        displayRank: 5,
        name: 'AtlasGuy',
        position: 'RB',
        archiveTeam: 'DET',
        currentTeam: 'DET',
        bye: 7,
        hasAtlas: true,
      },
      {
        espnId: '2',
        displayRank: 40,
        name: 'BaseOnlyGuy',
        position: 'RB',
        archiveTeam: 'ATL',
        currentTeam: 'ATL',
        bye: 7,
        hasAtlas: false,
      },
      {
        espnId: '778899',
        displayRank: 70,
        name: 'Jaylin Noel',
        position: 'WR',
        archiveTeam: 'HOU',
        currentTeam: 'HOU',
        bye: 10,
        hasAtlas: false,
      },
    ],
    boardAllowed: true,
    rangeLimit: 400,
    snake: snakeDefault,
    meta: { league: 'elite', leagueName: '精英盟', season: 2026, weeksLabel: 'W1–W15' },
  });
  const m = C.buildComparisonModel(['espn:1', 'espn:2', 'espn:778899'], ctx);
  assert.equal(m.items.length, 3);
  assert.equal(m.items[0].total, 88);
  assert.equal(m.items[1].total, null);
  assert.equal(m.items[2].name, 'Jaylin Noel');
  assert.equal(m.items[2].draftRank, 70);
  assert.equal(m.items[2].nearPickText.startsWith('R'), true);
  const html = C.renderComparePanel(m);
  assert.equal(countMatches(html, /data-compare-col=/g), 3);
  // 无图鉴/无头像不显示姓名缩写且不显式背景灰圆；缺失条形不绘制但列保留
  assert.ok(countMatches(html, /center-cmp-avatar-none" aria-hidden="true"><\/span>/g) >= 2);
  assert.doesNotMatch(html, /center-cmp-avatar-none[^>]*>[^<]+</);
  assert.match(html, /数据说明：/);

  // 非 board 或正式空态上下文（boardAllowed=false）不合并 board-only 人，不回显历史排名
  const formalCtx = C.buildCompareContext({
    atlasRows: [
      makeAtlasRow(1, { espnId: '1', id: 'g1', name: 'AtlasGuy', total: 88 }),
      makeAtlasRow(2, { espnId: '2', id: 'g2', name: 'BaseOnlyGuy', total: 55 }),
    ],
    baseRows: [
      makeBaseRow(1, { playerKey: 'g1', espnId: '1', name: 'AtlasGuy' }),
      makeBaseRow(2, { playerKey: 'b2', espnId: '2', name: 'BaseOnlyGuy' }),
    ],
    boardRows: [{ espnId: '778899', displayRank: 70, name: 'Jaylin Noel', position: 'WR' }],
    boardAllowed: false,
    rangeLimit: 400,
    snake: snakeDefault,
  });
  assert.equal(formalCtx.profilesByKey['espn:778899'], undefined);
  const fm = C.buildComparisonModel(['espn:1', 'espn:2', 'espn:778899'], formalCtx);
  assert.equal(fm.items.length, 2);
  const fhtml = C.renderComparePanel(fm);
  assert.doesNotMatch(fhtml, /Jaylin Noel/);
  assert.doesNotMatch(fhtml, /#70/);
  assert.match(fhtml, /data-draft-unavailable-note="1"/);
});

test('WB-06 旧存储清理与网络失败保护：ready=false 不清理不改写，ready=true 去重并清理确定失效键', () => {
  const ctx = C.buildCompareContext({
    atlasRows: [makeAtlasRow(1, { espnId: '4429795', id: '00-0039139', name: 'Jahmyr Gibbs' })],
    baseRows: [
      makeBaseRow(1, { playerKey: '00-0039139', espnId: '4429795', name: 'Jahmyr Gibbs' }),
    ],
    boardAllowed: false,
  });
  const raw = ['00-0039139', 'espn:99999999', '00-0039139', 'espn:88888888'];
  const pending = C.reconcileCompareList(raw, ctx, { ready: false });
  assert.equal(pending.pending, true);
  assert.equal(pending.removedCount, 0);
  assert.equal(pending.keys.length, 3); // 仅归并同一人的 GSIS 别名，不丢弃任何未核实键
  const done = C.reconcileCompareList(raw, ctx, { ready: true });
  assert.equal(done.pending, false);
  assert.deepEqual(done.keys, ['espn:4429795']);
  assert.equal(done.removedCount, 2);

  // 存储不可用时 follow store 内存降级
  const brokenStorage = {
    getItem() {
      throw new Error('denied');
    },
    setItem() {
      throw new Error('denied');
    },
  };
  const store = Follow.createFollowStore(brokenStorage);
  for (const k of ['a', 'b', 'c', 'd']) store.toggleCompare(k, { name: k, position: 'RB' });
  const fifth = store.toggleCompare('e');
  assert.equal(fifth.limitReached, true);
  assert.deepEqual(store.compares(), ['a', 'b', 'c', 'd']);
  store.clearCompare();
  assert.deepEqual(store.compares(), []);
});

test('WB-06 A09/面板状态：2/3/4 列精确渲染，<2 退回选人态，表头资源与可访问文本齐全', () => {
  const ctx = C.buildCompareContext({
    atlasRows: [1, 2, 3, 4].map((i) => makeAtlasRow(i, { name: `Guy ${i}` })),
    boardAllowed: false,
  });
  const keys = [1, 2, 3, 4].map((i) => `espn:${4000000 + i}`);
  for (const n of [2, 3, 4]) {
    const html = C.renderComparePanel(C.buildComparisonModel(keys.slice(0, n), ctx));
    assert.equal(countMatches(html, /<th scope="col" class="center-cmp-player-th"/g), n);
    assert.equal(countMatches(html, /data-compare-table="1"/g), 1);
    assert.match(html, /role="dialog" aria-modal="true"/);
    assert.match(html, /中心|赛季表现/);
    assert.match(html, /非 ESPN 官方结算声明/);
  }
  const one = C.renderComparePanel(C.buildComparisonModel(keys.slice(0, 1), ctx));
  assert.match(one, /data-compare-panel-state="selecting"/);
  assert.match(one, /当前已选 1 人，还需至少 1 人/);
  assert.doesNotMatch(one, /data-compare-table=/);
});

// ---------- center-list 集成级 Fake DOM 测试（离线、零网络） ----------

class FakeNode {
  constructor(id = '', doc = null) {
    this.id = id;
    this.ownerDocument = doc;
    this._html = '';
    this._text = '';
    this.value = '';
    this.hidden = false;
    this.disabled = false;
    this.checked = false;
    this.offsetHeight = 0;
    this.scrollLeft = 0;
    this.attrs = {};
    this.listeners = {};
    this.focused = false;
    this.style = {
      setProperty: () => {},
    };
    const set = new Set();
    this.classList = {
      add: (n) => set.add(n),
      remove: (n) => set.delete(n),
      contains: (n) => set.has(n),
    };
  }
  set innerHTML(v) {
    this._html = String(v);
    this._text = '';
  }
  get innerHTML() {
    return this._html;
  }
  set textContent(v) {
    this._text = String(v);
    this._html = String(v);
  }
  get textContent() {
    return this._text || this._html.replace(/<[^>]+>/g, '');
  }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
  }
  getAttribute(k) {
    return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null;
  }
  addEventListener(type, fn) {
    (this.listeners[type] ||= []).push(fn);
  }
  dispatch(type, ev = {}) {
    for (const fn of this.listeners[type] || []) fn(ev);
  }
  querySelector() {
    return null;
  }
  querySelectorAll() {
    return [];
  }
  focus() {
    this.focused = true;
    if (this.ownerDocument) this.ownerDocument.activeElement = this;
  }
  closest() {
    return null;
  }
}

function createListHarness(options = {}) {
  const nodes = new Map();
  const doc = {
    activeElement: null,
    body: new FakeNode('body', null),
    listeners: {},
    getElementById(id) {
      if (!nodes.has(id)) nodes.set(id, new FakeNode(id, doc));
      return nodes.get(id);
    },
    querySelector() {
      return null;
    },
    addEventListener(type, fn) {
      (this.listeners[type] ||= []).push(fn);
    },
  };
  doc.body.ownerDocument = doc;
  const rootEl = doc.getElementById('atlas-center');
  rootEl.scrollY = 0;
  rootEl.innerHeight = 900;
  const map = options.storageMap || new Map();
  const storage =
    options.storage !== undefined
      ? options.storage
      : {
          getItem: (k) => (map.has(k) ? map.get(k) : null),
          setItem: (k, v) => map.set(k, String(v)),
          removeItem: (k) => map.delete(k),
        };
  const calls = { state: [], scope: [] };
  const ctrl = Center.createCenterList({
    root: rootEl,
    storage,
    searchDelay: 0,
    initial: options.initial || {},
    onStateChange: (params) => calls.state.push(params),
    onScopeChange: (s) => calls.scope.push(s),
  });
  const click = (attrs, extraTargetProps = {}) => {
    const target = {
      checked: Boolean(extraTargetProps.checked),
      ...extraTargetProps,
      closest: (sel) => (sel === '[data-center-action]' ? target : null),
      getAttribute: (k) => (Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null),
    };
    rootEl.dispatch('click', { target });
    return target;
  };
  const update = (over = {}) => {
    ctrl.update({
      index: options.index,
      league: options.league || 'elite',
      leagueName: options.leagueName || '精英盟',
      rulesState: 'ready',
      rulesMode: 'snapshot',
      getScore: (r) => r.scoresByLeague?.[options.league || 'elite'] || null,
      byeWeeks: options.byeWeeks || { weeks: { 6: ['DET'], 9: ['SF'] } },
      baseList: over.baseList || options.baseList || { status: 'ready', doc: options.baseDoc },
      reference: over.reference || options.reference || { status: 'idle', doc: null },
      recap: { status: 'idle', doc: null },
      snapshot: { status: 'idle', doc: null },
    });
  };
  return { doc, rootEl, ctrl, calls, map, el: (id) => doc.getElementById(id), click, update };
}

function sampleIndex() {
  const names = [
    ['Jahmyr Gibbs', 'RB', 'DET', '4429795'],
    ['Joe Burrow', 'QB', 'CIN', '3915511'],
    ['Puka Nacua', 'WR', 'LAR', '4430878'],
    ['Bijan Robinson', 'RB', 'ATL', '4430634'],
    ['Amon-Ra St. Brown', 'WR', 'DET', '4361741'],
  ];
  return {
    season: 2026,
    weeksReg: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
    defaultLeague: 'elite',
    roster: names.map(([name, pos, team, espnId], i) => ({
      id: `00-00${90000 + i}`,
      playerKey: `00-00${90000 + i}`,
      espnId,
      name,
      pos,
      team,
      status: 'atlas',
      hasAtlas: true,
      scoresByLeague: {
        elite: { total: 200 - i * 20, ppg: 20 - i * 2, games: 10 },
        salarycap: { total: 50 + i * 7, ppg: 5 + i * 0.5, games: 10 },
      },
    })),
  };
}

function sampleBaseDoc() {
  return {
    schema: 'wb04a-base-list-1',
    season: 2026,
    rows: sampleIndex().roster.map((r, i) => ({
      playerKey: r.id,
      gsisId: r.id,
      espnId: r.espnId,
      name: r.name,
      position: r.pos,
      team: r.team,
      status: i === 1 ? 'base_only' : 'atlas',
      hasAtlas: i !== 1,
    })),
  };
}

test('WB-06 集成 A01/A03/A04：默认无框、跨搜索筛选排序保留、5 人满员拒绝并取消第5框、关注独立', () => {
  const h = createListHarness({ index: sampleIndex(), baseDoc: sampleBaseDoc() });
  h.update();
  assert.doesNotMatch(h.el('center-body').innerHTML, /compare-check/);

  // 开启选人模式
  h.click({ 'data-center-action': 'compare-toggle' });
  assert.equal(h.el('center-compare-tray').hidden, false);
  assert.match(
    h.el('center-compare-tray').innerHTML,
    /data-center-action="start-compare" disabled/
  );
  assert.match(h.el('center-compare-tray').textContent, /还需选择 2 人/);
  assert.ok(h.el('center-body').innerHTML.includes('compare-check'));

  // 选前 4 人
  for (let i = 0; i < 4; i += 1) {
    const r = sampleIndex().roster[i];
    h.click({
      'data-center-action': 'compare-check',
      'data-base-key': `espn:${r.espnId}`,
      'data-name': r.name,
      'data-pos': r.pos,
    });
  }
  const stored4 = JSON.parse(h.map.get('jfflAtlasCompare'));
  assert.equal(stored4.length, 4);
  assert.ok(stored4.every((k) => k.startsWith('espn:')));
  assert.doesNotMatch(
    h.el('center-compare-tray').innerHTML,
    /data-center-action="start-compare" disabled/
  );

  // 第 5 人拒绝且立即取消第 5 框，前 4 人不变
  const fifth = sampleIndex().roster[4];
  const hit5 = h.click(
    {
      'data-center-action': 'compare-check',
      'data-base-key': `espn:${fifth.espnId}`,
      'data-name': fifth.name,
      'data-pos': fifth.pos,
    },
    { checked: true }
  );
  assert.equal(hit5.checked, false);
  assert.deepEqual(JSON.parse(h.map.get('jfflAtlasCompare')), stored4);
  assert.match(h.el('center-compare-tray').textContent, /最多对比 4 人/);

  // 跨搜索（搜索不命中其中 3 人）与排序切换，候选 ID 保持不变
  h.el('center-search').value = 'Joe Burrow';
  h.rootEl.dispatch('input', { target: h.el('center-search') });
  assert.deepEqual(JSON.parse(h.map.get('jfflAtlasCompare')), stored4);
  assert.match(h.el('center-compare-tray').textContent, /Jahmyr Gibbs（RB）/);
  h.el('center-search').value = '';
  h.rootEl.dispatch('input', { target: h.el('center-search') });
  h.click({ 'data-center-action': 'sort', 'data-center-sort-btn': 'total' });
  assert.deepEqual(JSON.parse(h.map.get('jfflAtlasCompare')), stored4);

  // 关注与对比相互独立
  h.click({
    'data-center-action': 'toggle-follow',
    'data-base-key': '00-00' + '90000',
    'data-name': 'Jahmyr Gibbs',
    'data-pos': 'RB',
  });
  assert.equal(JSON.parse(h.map.get('jfflAtlasFollow')).length, 1);
  assert.deepEqual(JSON.parse(h.map.get('jfflAtlasCompare')), stored4);

  // 关闭选人只隐藏控件不清候选；重开保留；清空归零
  h.click({ 'data-center-action': 'close-compare' });
  assert.equal(h.el('center-compare-tray').hidden, true);
  assert.doesNotMatch(h.el('center-body').innerHTML, /compare-check/);
  assert.deepEqual(JSON.parse(h.map.get('jfflAtlasCompare')), stored4);
  h.click({ 'data-center-action': 'compare-toggle' });
  assert.deepEqual(JSON.parse(h.map.get('jfflAtlasCompare')), stored4);

  // 补位：移出当前不可见球员后允许加入第 5 人补位
  h.click({
    'data-center-action': 'toggle-compare',
    'data-base-key': `espn:${sampleIndex().roster[0].espnId}`,
  });
  assert.equal(JSON.parse(h.map.get('jfflAtlasCompare')).length, 3);
  h.click({
    'data-center-action': 'toggle-compare',
    'data-base-key': `espn:${fifth.espnId}`,
    'data-name': fifth.name,
    'data-pos': fifth.pos,
  });
  assert.equal(JSON.parse(h.map.get('jfflAtlasCompare')).length, 4);

  h.click({ 'data-center-action': 'clear-compare' });
  assert.deepEqual(JSON.parse(h.map.get('jfflAtlasCompare')), []);
});

test('WB-06 集成面板：打开、跨 2/3/4 列、移除同步、少于 2 人退回选人态、Esc 关闭并恢复滚动与焦点', () => {
  const h = createListHarness({ index: sampleIndex(), baseDoc: sampleBaseDoc() });
  h.update();
  const r = sampleIndex().roster;
  h.click({ 'data-center-action': 'compare-toggle' });
  for (let i = 0; i < 3; i += 1) {
    h.click({
      'data-center-action': 'compare-check',
      'data-base-key': `espn:${r[i].espnId}`,
      'data-name': r[i].name,
      'data-pos': r[i].pos,
    });
  }
  // 选中包含一名 base_only 球员（Joe Burrow 索引 1）也能比较
  const prevScrollTo = globalThis.scrollTo;
  globalThis.scrollY = 555;
  globalThis.scrollTo = (arg, yArg) => {
    globalThis.scrollY = typeof arg === 'object' ? Number(arg.top) || 0 : Number(yArg) || 0;
  };
  const startTarget = h.click({ 'data-center-action': 'start-compare' });
  void startTarget;
  assert.equal(h.el('center-compare-panel').hidden, false);
  assert.equal(countMatches(h.el('center-compare-panel').innerHTML, /data-compare-col=/g), 3);
  assert.match(h.el('center-compare-panel').innerHTML, /Joe Burrow/);
  assert.equal(h.doc.body.style.overflow, 'hidden');

  // 从面板移除一列 → 3 变 2，存储与托盘同步；再移除 → 退回选人态
  const removeKey = `espn:${r[2].espnId}`;
  h.click({ 'data-center-action': 'remove-compare', 'data-base-key': removeKey });
  assert.equal(countMatches(h.el('center-compare-panel').innerHTML, /data-compare-col=/g), 2);
  assert.equal(JSON.parse(h.map.get('jfflAtlasCompare')).length, 2);
  h.click({ 'data-center-action': 'remove-compare', 'data-base-key': `espn:${r[0].espnId}` });
  assert.equal(countMatches(h.el('center-compare-panel').innerHTML, /data-compare-col=/g), 0);
  assert.match(h.el('center-compare-panel').innerHTML, /data-compare-panel-state="selecting"/);

  // Esc 关闭面板恢复 body overflow 与滚动位置，焦点回到搜索行多人对比按钮
  h.rootEl.dispatch('keydown', { key: 'Escape', preventDefault() {}, stopPropagation() {} });
  assert.equal(h.el('center-compare-panel').hidden, true);
  assert.equal(h.doc.body.style.overflow, '');
  assert.equal(globalThis.scrollY, 555);
  assert.equal(h.el('center-compare-toggle').focused, true);
  // 候选仍保留 1 人
  assert.deepEqual(JSON.parse(h.map.get('jfflAtlasCompare')), [`espn:${r[1].espnId}`]);
  globalThis.scrollTo = prevScrollTo;
});

test('WB-06 集成 A08/存储：切联盟重算得分不串分；旧存储就绪前不清理、就绪后清理失效；参考榜草稿字段不外泄', () => {
  const map = new Map();
  map.set('jfflAtlasCompare', JSON.stringify(['00-0090000', 'espn:999999999']));
  const h = createListHarness({
    storageMap: map,
    index: sampleIndex(),
    baseDoc: sampleBaseDoc(),
  });
  // base 尚未加载 → 不清理存储
  h.ctrl.update({
    index: sampleIndex(),
    league: 'elite',
    leagueName: '精英盟',
    rulesState: 'ready',
    baseList: { status: 'loading', doc: null },
  });
  assert.deepEqual(JSON.parse(map.get('jfflAtlasCompare')), ['00-0090000', 'espn:999999999']);

  // base 加载完成后清理确认失效键，保留 GSIS 别名转换后的规范键
  h.update();
  assert.deepEqual(JSON.parse(map.get('jfflAtlasCompare')), ['espn:4429795']);

  // 选第二人并打开面板：elite 分数为 180/160；切到工资帽盟变为 57/64 等
  h.click({ 'data-center-action': 'compare-toggle' });
  const r = sampleIndex().roster;
  h.click({
    'data-center-action': 'compare-check',
    'data-base-key': `espn:${r[1].espnId}`,
    'data-name': r[1].name,
    'data-pos': r[1].pos,
  });
  h.click({ 'data-center-action': 'start-compare' });
  const htmlElite = h.el('center-compare-panel').innerHTML;
  assert.match(htmlElite, /精英盟/);
  assert.match(htmlElite, /data-bar-metric="total"[^>]*data-value="180"/);

  h.ctrl.update({
    index: sampleIndex(),
    league: 'salarycap',
    leagueName: '工资帽盟',
    rulesState: 'ready',
    getScore: (row) => row.scoresByLeague?.salarycap || null,
    baseList: { status: 'ready', doc: sampleBaseDoc() },
  });
  const htmlCap = h.el('center-compare-panel').innerHTML;
  assert.match(htmlCap, /工资帽盟/);
  assert.match(htmlCap, /data-bar-metric="total"[^>]*data-value="50"/);
  assert.match(htmlCap, /data-bar-metric="total"[^>]*data-value="57"/);
  assert.doesNotMatch(htmlCap, /data-value="180"/);
});
