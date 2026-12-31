import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));

globalThis.JFFLUtils = {
  esc: (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    ),
  fixed: (n) => (typeof n === 'number' && Number.isFinite(n) ? Number(n).toFixed(2) : '—'),
};
globalThis.JFFLAtlasCenterRange = require('../../preview-fusion/atlas/center-range.js');
const Snake = require('../../preview-fusion/atlas/center-snake.js');
const Board = require('../../preview-fusion/atlas/center-board.js');
globalThis.JFFLAtlasCenterSnake = Snake;
globalThis.JFFLAtlasCenterBoard = Board;
const Center = require('../../preview-fusion/atlas/center-list.js');

function archiveFixture(count = 400) {
  const rows = [];
  for (let i = 1; i <= count; i += 1) {
    rows.push({
      displayRank: i,
      name: i === 166 ? 'Travis Hunter' : `存档球员${i}`,
      archiveTeam: i === 166 ? 'JAX' : 'JAX',
      archivePosition: i === 166 ? 'WR, CB' : 'WR',
      position: i === 166 ? 'WR' : i % 20 === 0 ? 'DST' : 'WR',
      eligiblePositions: i === 166 ? ['DB', 'WR'] : i % 20 === 0 ? ['DST'] : ['WR'],
      archiveKey: `key${i}`,
      espnId: i % 20 === 0 ? String(-16000 - i) : String(3900000 + i),
    });
  }
  return { rows };
}

test('snake: 蛇形公式与严格整数边界（6–18 队、1–30 轮）', () => {
  assert.deepEqual(Snake.DEFAULT_SNAKE, { teams: 16, slot: 10, rounds: 21, jump: 1 });
  assert.equal(Snake.pickAt(1, 16, 10), 10);
  assert.equal(Snake.pickAt(2, 16, 10), 23);
  assert.equal(Snake.pickAt(3, 16, 10), 42);
  assert.equal(Snake.pickAt(4, 16, 10), 55);
  assert.equal(Snake.pickAt(5, 16, 10), 74);
  assert.equal(Snake.pickAt(21, 16, 10), 330);
  assert.equal(Snake.roundAt(16, 16, 21), 1);
  assert.equal(Snake.roundAt(17, 16, 21), 2);
  assert.equal(Snake.roundAt(337, 16, 21), null); // 轮外

  const invalid = [
    { teams: 5 },
    { teams: 19 },
    { teams: 7.5 },
    { teams: '3.2' },
    { teams: '' },
    { rounds: 0 },
    { rounds: 31 },
    { rounds: '20.4' },
    { slot: 0 },
  ];
  for (const patch of invalid) {
    const res = Snake.validateSnakePatch(patch, Snake.DEFAULT_SNAKE);
    assert.equal(res.ok, false, JSON.stringify(patch));
  }
  // 支持奇数队数 7、9、13、17 与人数缩小收拢顺位
  assert.equal(Snake.validateSnakePatch({ teams: 7 }, Snake.DEFAULT_SNAKE).settings.teams, 7);
  const shrink = Snake.validateSnakePatch({ teams: 6 }, { teams: 18, slot: 18, rounds: 1 });
  assert.deepEqual(shrink, {
    ok: true,
    settings: { teams: 6, slot: 6, rounds: 1, jump: 1 },
    clampedSlot: true,
  });
  assert.equal(Snake.pickAt(1, 6, 6), 6);
  assert.equal(Snake.roundAt(7, 6, 1), null);
});

test('snake: 自定义 1–30 轮签位条长度、末轮、轮外与不重复', () => {
  for (let rounds = 1; rounds <= 30; rounds += 1) {
    for (let teams = 6; teams <= 18; teams += 2) {
      const slot = Math.min(teams, 7);
      const s = { teams, slot, rounds, jump: 1 };
      const rail = Snake.buildPickRail(s, 500);
      assert.equal(rail.buttons.length, rounds);
      assert.equal(new Set(rail.buttons.map((b) => b.round)).size, rounds);
      assert.equal(rail.buttons[rounds - 1].pick, Snake.pickAt(rounds, teams, slot));
      for (const b of rail.buttons) {
        assert.equal(b.pick, Snake.pickAt(b.round, teams, slot));
        assert.equal(b.label, `R${b.round} #${b.pick}`);
        assert.equal(b.disabled, b.pick > 500);
      }
    }
  }
});

test('snake: Case 05 18队第1位30轮 400/500 可跳范围与禁用原因', () => {
  const s = { teams: 18, slot: 1, rounds: 30, jump: 1 };
  const r400 = Snake.buildPickRail(s, 400);
  const r500 = Snake.buildPickRail(s, 500);
  const byRound = (rail, r) => rail.buttons[r - 1];
  assert.equal(byRound(r400, 23).pick, 397);
  assert.equal(byRound(r400, 23).disabled, false);
  assert.equal(byRound(r400, 24).pick, 432);
  assert.equal(byRound(r400, 24).disabled, true);
  assert.equal(byRound(r400, 27).pick, 469);
  assert.equal(byRound(r400, 27).disabled, true);
  assert.equal(byRound(r400, 28).pick, 504);
  assert.equal(byRound(r400, 28).disabled, true);
  assert.equal(byRound(r400, 30).pick, 540);
  assert.equal(byRound(r400, 30).disabled, true);

  assert.equal(byRound(r500, 23).disabled, false);
  assert.equal(byRound(r500, 24).disabled, false);
  assert.equal(byRound(r500, 27).disabled, false);
  assert.equal(byRound(r500, 28).disabled, true);
  assert.match(byRound(r500, 28).reason, /500/);
  assert.equal(byRound(r500, 30).disabled, true);
});

test('snake: 标记 K 用原始 displayRank、反排支持、#74 筛除与整轮无结果、非排名排序隐藏', () => {
  const full = Array.from({ length: 340 }, (_, i) => ({ displayRank: i + 1 }));
  const s = { teams: 16, slot: 10, rounds: 21, jump: 1 };
  const m0 = Snake.computePickMarkers(full, s, {
    sortKey: 'rank',
    sortDir: 'asc',
    rangeLimit: 400,
  });
  assert.equal(m0.active, true);
  assert.equal(m0.positions.size, 21);
  assert.deepEqual(
    [1, 2, 3, 4, 5].map((r) => Snake.pickAt(r, s.teams, s.slot)),
    [10, 23, 42, 55, 74]
  );
  const firstMarker = m0.byIndex.get(9)[0];
  assert.equal(firstMarker.label, '我的第 1 轮 · 总第 10 签');
  assert.equal(firstMarker.exact, true);
  assert.ok(m0.exactRanks.has(10));

  // 反排（displayRank 降序）
  const rev = [...full].reverse();
  const mDesc = Snake.computePickMarkers(rev, s, {
    sortKey: 'rank',
    sortDir: 'desc',
    rangeLimit: 400,
  });
  assert.equal(mDesc.positions.size, 21);
  assert.ok(mDesc.exactRanks.has(74));
  const at74 = mDesc.positions.get(5);
  assert.equal(rev[at74].displayRank, 74);

  // 筛除 #74（总第 5 轮第 10 签），同轮 65–80 其余球员仍在
  const no74 = full.filter((r) => r.displayRank !== 74);
  const mF = Snake.computePickMarkers(no74, s, {
    sortKey: 'rank',
    sortDir: 'asc',
    rangeLimit: 400,
  });
  assert.equal(mF.exactRanks.has(74), false);
  assert.equal(mF.exactRanks.has(73), false);
  assert.equal(mF.exactRanks.has(75), false);
  assert.equal(mF.positions.has(5), true);
  const allMarkers = [...mF.byIndex.values()].flat();
  const m5 = allMarkers.find((x) => x.round === 5);
  assert.equal(m5.exact, false);
  assert.equal(m5.note, '该名次已筛除');

  // 反排下筛除 #74 同样在应处标记
  const revNo74 = [...no74].reverse();
  const mRevF = Snake.computePickMarkers(revNo74, s, {
    sortKey: 'rank',
    sortDir: 'desc',
    rangeLimit: 400,
  });
  assert.equal([...mRevF.byIndex.values()].flat().find((x) => x.round === 5)?.note, '该名次已筛除');

  // 整轮（K=65..80）全部被筛除 → 不画第 5 轮假线，其他轮不受影响
  const round5Gone = full.filter((r) => r.displayRank < 65 || r.displayRank > 80);
  const mGone = Snake.computePickMarkers(round5Gone, s, {
    sortKey: 'rank',
    sortDir: 'asc',
    rangeLimit: 400,
  });
  assert.equal(mGone.positions.has(5), false);
  assert.equal(
    [...mGone.byIndex.values()].flat().some((x) => x.round === 5),
    false
  );

  // 按得分排序隐藏定位
  const mTotal = Snake.computePickMarkers(full, s, {
    sortKey: 'total',
    sortDir: 'desc',
    rangeLimit: 400,
  });
  assert.equal(mTotal.active, false);
  assert.equal(mTotal.byIndex.size, 0);
});

test('snake: 持久化按赛季/联盟隔离，非法存储回默认，存储不可用内存降级', () => {
  const map = new Map();
  const storage = {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, v),
  };
  assert.equal(Snake.loadPrefs(storage, 2026, 'elite').settingsOpen, false);
  assert.equal(
    Snake.savePrefs(storage, 2026, 'elite', { teams: 7, slot: 4, rounds: 3 }, true),
    true
  );
  const loaded = Snake.loadPrefs(storage, 2026, 'elite');
  assert.deepEqual(loaded.settings, { teams: 7, slot: 4, rounds: 3, jump: 1 });
  assert.equal(loaded.settingsOpen, true);
  // 隔离：不同赛季与不同联盟互不影响
  assert.equal(Snake.loadPrefs(storage, 2027, 'elite').settings.teams, 16);
  assert.equal(Snake.loadPrefs(storage, 2026, 'salarycap').settings.teams, 16);
  // 非法 JSON 回默认
  map.set(Snake.prefsKey(2026, 'broken'), '{bad json');
  assert.equal(Snake.loadPrefs(storage, 2026, 'broken').settings.teams, 16);
  // 存储抛错降级为内存
  const broken = {
    getItem: () => {
      throw new Error('denied');
    },
    setItem: () => {
      throw new Error('denied');
    },
  };
  assert.equal(
    Snake.savePrefs(broken, 2026, 'mem', { teams: 12, slot: 1, rounds: 2 }, true),
    false
  );
  const mem = Snake.loadPrefs(broken, 2026, 'mem');
  assert.equal(mem.persistent, false);
  assert.equal(mem.settings.teams, 12);
  assert.equal(mem.settings.slot, 1);
});

test('board: 范围 100/200/300/400/500 与「仅有400条」vs「主动选前400」分开提示、all 兼容 500 上限', () => {
  const rows = Board.enrichRows(archiveFixture(400));
  assert.equal(rows.length, 400);
  assert.equal(rows[19].displayRank, 20);
  assert.ok(String(rows[19].espnId).startsWith('-')); // 负 ID DST 字符串保留
  assert.equal(rows[19].positionLabel, 'D/ST');

  const def = Board.buildBoardView(rows, {});
  assert.equal(def.range, 400);
  assert.equal(def.rows.length, 400);
  assert.equal(def.rangeNotice.kind, 'user_selected_400');

  const r500 = Board.buildBoardView(rows, { range: 500 });
  assert.equal(r500.rows.length, 400);
  assert.equal(r500.rangeNotice.kind, 'insufficient_data');
  assert.match(r500.rangeNotice.text, /仅有 400 条/);

  const all = Board.buildBoardView(rows, { range: 'all' });
  assert.equal(all.rangeLimit, 500);

  const r100 = Board.buildBoardView(rows, { range: 100 });
  assert.equal(r100.rows.length, 100);
  assert.equal(r100.rows[99].displayRank, 100);
});

test('board: synthetic 501 隔离夹具边界（只测纯函数，不落盘不进产物）', () => {
  const fixturePath = path.resolve(__dirname, '../../../_wb05_kit/WB05/tests/synthetic_501.json');
  if (fs.existsSync(fixturePath)) {
    const raw = JSON.parse(fs.readFileSync(fixturePath, 'utf8'));
    const arr = Array.isArray(raw) ? raw : raw.rows || raw.players || [];
    assert.ok(arr.length >= 500);
    // 仅验证测试夹具边界公式，不使用其冒充正式数据
    assert.ok(arr.length >= 501);
  }
  const rows = Board.enrichRows({
    rows: Array.from({ length: 501 }, (_, i) => ({
      displayRank: i + 1,
      name: `隔离样例${i + 1}`,
      archiveTeam: 'TST',
      archivePosition: 'RB',
      position: 'RB',
      eligiblePositions: ['RB'],
      archiveKey: `s${i + 1}`,
      espnId: String(900000 + i),
    })).concat([
      {
        displayRank: null,
        name: '未排名样例',
        archiveTeam: 'TST',
        archivePosition: 'QB',
        position: 'QB',
        eligiblePositions: ['QB'],
        espnId: '999999',
      },
    ]),
  });
  // enrichRows 保留未排名行（displayRank=null），buildBoardView 排除未排名、不伪造名次
  const v400 = Board.buildBoardView(rows, { range: 400 });
  assert.equal(v400.rows.length, 400);
  assert.equal(v400.rankedTotal, 501);
  assert.equal(v400.unrankedTotal, 1);
  const v500 = Board.buildBoardView(rows, { range: 500 });
  assert.equal(v500.rows.length, 500);
  assert.equal(v500.rows[499].displayRank, 500);
  assert.equal(
    v500.rows.some((r) => r.displayRank === 501 || r.name === '未排名样例'),
    false
  );
  assert.equal(v500.rangeNotice.kind, 'range_500');
  // 最大展示上限 500
  const all = Board.buildBoardView(rows, { range: 'all' });
  assert.equal(all.rangeLimit, 500);
});

test('board: Travis Hunter WR/DB 资格并集、存档队码与现队码分列、无图鉴不挂图鉴链接', () => {
  const doc = archiveFixture(400);
  const enriched = Board.enrichRows(doc, {
    atlasByEspn: {
      3900001: {
        id: '00-1',
        espnId: '3900001',
        name: '存档球员1',
        pos: 'WR',
        team: 'IND',
        total: 300.5,
        hasAtlas: true,
        status: 'atlas',
      },
    },
    baseByEspn: {
      3900001: { espnId: '3900001', name: '存档球员1', team: 'IND', pos: 'WR' },
      4362478: { espnId: '4362478', name: '仅基础', team: 'WAS', pos: 'RB' },
    },
  });
  // 构造 Daniel Jones 类似队码变化样本
  const sample = enriched[0];
  assert.equal(sample.archiveTeam, 'JAX');
  assert.equal(sample.currentTeam, 'IND');
  assert.equal(sample.total, 300.5);

  const hunter = enriched.find((r) => r.name === 'Travis Hunter');
  assert.equal(hunter.position, 'WR');
  assert.ok(hunter.eligiblePositions.includes('WR') && hunter.eligiblePositions.includes('DB'));
  assert.equal(
    Board.buildBoardView(enriched, { positions: ['DB'] }).rows.some(
      (r) => r.name === 'Travis Hunter'
    ),
    true
  );
  assert.equal(
    Board.buildBoardView(enriched, { positions: ['WR'] }).rows.some(
      (r) => r.name === 'Travis Hunter'
    ),
    true
  );
  assert.equal(
    Board.buildBoardView(enriched, { positions: ['QB'] }).rows.some(
      (r) => r.name === 'Travis Hunter'
    ),
    false
  );

  // 无图鉴行 hasAtlas=false，详情卡给基础摘要且不发图鉴链接
  const noAtlasRow = {
    ...enriched[5],
    hasAtlas: false,
    gsisId: '',
    total: null,
    refRoundLabel: 'R1',
  };
  const panel = Board.renderBoardPanel({
    status: 'ready',
    doc: { state: 'preview', previewOnly: true, availableCount: 400, rows: doc.rows },
    view: Board.buildBoardView(enriched, { sortKey: 'total', sortDir: 'desc' }),
    visibleRows: [noAtlasRow],
    markers: { active: false, byIndex: new Map(), exactRanks: new Set(), count: 0 },
    rail: Snake.buildPickRail(Snake.DEFAULT_SNAKE, 400),
    snake: Snake.DEFAULT_SNAKE,
    detailRow: noAtlasRow,
  });
  assert.match(panel, /data-base-detail="no-atlas"/);
  assert.doesNotMatch(
    panel.slice(panel.indexOf('data-board-detail-card')),
    /data-center-action="player"/
  );
  assert.match(panel, /data-board-sort-notice="total"/);
});

test('center-list: board URL 参数解析/回写与既有入口保护', () => {
  const draftUrl = Center.parseCenterState('?mode=draft');
  assert.equal(draftUrl.scope, 'board');
  const explicit = Center.parseCenterState(
    '?center=1&centerScope=board&centerRange=all&centerPos=D/ST&centerBoardN=7&centerBoardS=4&centerBoardRounds=3'
  );
  assert.equal(explicit.scope, 'board');
  assert.equal(explicit.boardRange, 'all');
  assert.deepEqual(explicit.positions, ['D/ST']);
  assert.deepEqual(explicit.snakeDraft, { teams: 7, slot: 4, rounds: 3, jump: 1 });
  assert.equal(explicit.snakeDraftFromUrl, true);
  const params = Center.centerParamsFor(explicit);
  assert.equal(params.centerScope, 'board');
  assert.equal(params.centerRange, 'all');
  assert.equal(params.centerBoardN, '7');
  assert.equal(params.centerBoardS, '4');
  assert.equal(params.centerBoardRounds, '3');
  assert.equal(params.pos, 'D/ST');

  assert.equal(Center.parseCenterState('?center=1&pos=RB').scope, 'atlas');
  assert.equal(Center.centerParamsFor(Center.parseCenterState('?center=1&pos=RB')).centerScope, '');
  assert.equal(Center.parseCenterState('?center=1&centerScope=recap').scope, 'recap');
  assert.equal(Center.parseCenterState('?center=1&centerScope=rank').scope, 'rank');
  assert.equal(Center.parseCenterState('?center=1&centerScope=atlas').scope, 'atlas');
});

test('board: 标题、来源说明、正式空态与折叠详情门禁、红虚线 CSS 规范', () => {
  const doc = {
    state: 'empty',
    reason: 'reference_publish_blocked',
    archiveTotal: 400,
    availableCount: 0,
    source: 'JFFL V1.3.2 历史存档及补充排名 · 原榜参考 ESPN Live Draft Trends · 非选秀日核验快照',
    gates: {
      G1: { status: 'pass', reason: 'ok' },
      G2: { status: 'fail', reason: 'no published' },
      G3: { status: 'fail', reason: 'offline_only' },
      G4: { status: 'pass', reason: '2026' },
      missingEvidence: ['需补 published 发布记录'],
    },
  };
  const empty = Board.renderBoardPanel({ status: 'ready', doc });
  assert.match(empty, /<h2>2026 选秀历史参考榜<\/h2>/);
  assert.match(
    empty,
    /data-board-source-text="true">历史存档及补充排名，非选秀日核验快照，非ADP。<\/p>/
  );
  assert.doesNotMatch(empty, /2026 选秀参考排名/);
  assert.match(empty, /data-board-state="empty"/);
  assert.match(empty, /2026 选秀历史参考榜暂未开放展示。/);
  assert.match(empty, /数据来源、排名形成方式与审核状态见「数据来源、覆盖时间与资料状态说明」/);
  // 正常浏览不显示大段技术性门禁文字。
  assert.doesNotMatch(empty, /data-gate=/);
  assert.doesNotMatch(empty, /data-board-gates/);
  assert.doesNotMatch(empty, /未通过/);

  // 门禁与来源说明移入现有折叠区（数据来源、覆盖时间与资料状态说明）。
  const details = Board.renderReferenceDetails(doc);
  assert.match(details, /2026 选秀历史参考榜（archive_reference）/);
  assert.match(
    details,
    /来源：JFFL V1\.3\.2 历史存档及补充排名 · 原榜参考 ESPN Live Draft Trends · 非选秀日核验快照/
  );
  assert.match(details, /data-gate="G1" data-gate-status="pass"/);
  assert.match(details, /data-gate="G2" data-gate-status="fail"/);
  assert.match(details, /data-gate="G3" data-gate-status="fail"/);
  assert.match(details, /data-gate="G4" data-gate-status="pass"/);
  assert.match(details, /需补 published 发布记录/);
  assert.match(details, /data-source="status"/);
  assert.match(details, /不适用于 2027 正式快照/);

  const css = fs.readFileSync(
    path.resolve(__dirname, '../../preview-fusion/atlas/atlas.css'),
    'utf8'
  );
  assert.match(css, /border-top:\s*2px dashed #ff6377/i);
  assert.match(css, /color:\s*#ff909e/i);
});

test('WB12.1B 500人榜保持默认400，范围按名次截取，搜索不越过500', () => {
  const rows = Board.enrichRows(archiveFixture(500));
  const first = Board.buildBoardView(rows, {});
  assert.equal(first.rows.length, 400);
  assert.match(first.rangeNotice.text, /共 500 条/);
  assert.equal(Board.buildBoardView(rows, { range: 500 }).rows.length, 500);
  assert.equal(Board.buildBoardView(rows.slice(1), { range: 400 }).rows.length, 399);
  assert.equal(
    Board.buildBoardView(rows.slice(1), { range: 500 }).rangeNotice.kind,
    'insufficient_data'
  );
  assert.equal(
    Board.buildBoardView(rows, { query: rows[499].name }).rows.some((r) => r.displayRank === 500),
    true
  );
  const rail = Snake.buildPickRail({ teams: 18, slot: 1, rounds: 30 }, 500).buttons;
  assert.equal(rail.length, 30);
  assert.equal(rail[29].pick, 540);
  assert.equal(rail[29].disabled, true);
});

function previewModel(doc, extra = {}) {
  const rows = Board.enrichRows({ rows: doc.rows || [] });
  const view = Board.buildBoardView(rows, { range: 400 });
  return {
    status: 'ready',
    doc: {
      state: 'preview',
      previewOnly: true,
      availableCount: rows.length,
      expectedCount: 500,
      notice: '',
      completeNotice: '',
      ...doc,
    },
    view,
    visibleRows: view.rows.slice(0, 2),
    markers: { byIndex: new Map(), exactRanks: new Set(), active: false },
    followList: [],
    compareList: [],
    compareOpen: false,
    snake: { teams: 16, slot: 10, rounds: 21 },
    ...extra,
  };
}

test('WB12.1C 扩展来源说明仅在存在 401–500 行时显示于数据来源折叠区', () => {
  const rows500 = archiveFixture(500).rows;
  const rows400 = archiveFixture(400).rows;
  const shownDoc = {
    state: 'preview',
    previewOnly: true,
    expectedCount: 500,
    availableCount: 500,
    rows: rows500,
  };
  const shown = Board.renderReferenceDetails(shownDoc);
  assert.match(shown, /data-extension-note="true"/);
  assert.match(shown, /401–500名按2026年12月27日 ESPN STANDARD 排序扩展/);
  // 正常浏览面板不显示扩展技术说明。
  const panel = Board.renderBoardPanel(previewModel({ rows: rows500, expectedCount: 500 }));
  assert.doesNotMatch(panel, /data-extension-note/);
  assert.doesNotMatch(panel, /401–500名按2026年12月27日/);
  assert.match(panel, /data-board-source-text="true"/);
  // expectedCount=500 但实际只有前 400 行时不显示扩展说明
  const noRows = Board.renderReferenceDetails({ ...shownDoc, rows: rows400 });
  assert.doesNotMatch(noRows, /401–500名按2026年12月27日/);
  // 空榜（被阻止）、加载中、错误三种状态面板均不显示扩展说明
  const blockedDoc = {
    state: 'empty',
    reason: 'reference_publish_blocked',
    expectedCount: 500,
    archiveTotal: 500,
    availableCount: 0,
    rows: [],
    gates: { G1: { status: 'pass', reason: 'ok' } },
  };
  const blocked = Board.renderBoardPanel({ status: 'ready', doc: blockedDoc });
  assert.match(blocked, /data-board-state="empty"/);
  assert.doesNotMatch(blocked, /401–500名按2026年12月27日/);
  assert.doesNotMatch(blocked, /data-extension-note/);
  // 折叠区在空态、加载中、错误态均不显示扩展说明
  assert.doesNotMatch(Board.renderReferenceDetails(blockedDoc), /data-extension-note/);
  const loading = Board.renderBoardPanel({
    status: 'loading',
    doc: { expectedCount: 500, rows: rows500 },
  });
  assert.match(loading, /data-board-state="loading"/);
  assert.doesNotMatch(loading, /401–500名按2026年12月27日/);
  const error = Board.renderBoardPanel({
    status: 'error',
    doc: { expectedCount: 500, rows: rows500 },
    error: { message: 'boom' },
  });
  assert.match(error, /data-board-state="error"/);
  assert.doesNotMatch(error, /401–500名按2026年12月27日/);
});

test('WB12.1C 缺少门禁证据显示未检查或隐藏，不误报全部失败', () => {
  const partialDoc = {
    state: 'empty',
    reason: 'reference_publish_blocked',
    gates: {
      G1: { status: 'pass', reason: 'ok' },
      G2: { status: 'fail', reason: '仅 0/500 行具备 published=true' },
      G4: { reason: '缺少检查记录' },
    },
  };
  const partial = Board.renderReferenceDetails(partialDoc);
  assert.match(partial, /data-gate="G1" data-gate-status="pass"/);
  assert.match(partial, /data-gate="G2" data-gate-status="fail"/);
  assert.match(partial, /仅 0\/500 行具备 published=true/);
  assert.match(partial, /data-gate="G3" data-gate-status="unchecked"/);
  assert.match(partial, /G3 未检查/);
  assert.match(partial, /data-gate="G4" data-gate-status="unchecked"/);
  assert.match(partial, /缺少检查记录/);
  assert.doesNotMatch(partial, /G3 未通过/);
  // 正常浏览面板本体不含门禁内容，仅在折叠区呈现。
  const panel = Board.renderBoardPanel({ status: 'ready', doc: partialDoc });
  assert.doesNotMatch(panel, /data-board-gates/);
  assert.doesNotMatch(panel, /data-gate=/);
  assert.doesNotMatch(panel, /未通过/);
  // 完全没有 gates 证据时隐藏门禁块，不渲染成四项未通过。
  const hidden = Board.renderReferenceDetails({
    state: 'empty',
    reason: 'reference_publish_blocked',
    gates: {},
  });
  assert.doesNotMatch(hidden, /data-board-gates/);
  assert.doesNotMatch(hidden, /未通过/);
  assert.match(Board.renderReferenceDetails(null), /数据尚未载入/);
});

function approvalFixture(overrides = {}) {
  return {
    schema: 'jffl-draft-reference-approval-1',
    approvalId: 'WB-12.1-F-2026-HIST-REF-001',
    season: 2026,
    dataType: 'historical_reference',
    dataVersion: 'WB-12.1-B-frozen-500',
    sha256: '6e2e8882a53d9e8bee90e8be894728c283ec0259fa7759a8e2cb0c6a726455dc',
    approvedUsage: 'internal_test_display',
    approvedScope: '明确非官方；仅内部测试与受控验收',
    approvedFields: [
      'name',
      'espnId',
      'team',
      'position',
      'displayRank',
      'refRound',
      'pickAssociation',
      'sourceNote',
    ],
    approvedDerivedFields: ['referenceRound', 'pickAssociation', 'sourceNote', 'versionNote'],
    allowedEnvironments: ['dev'],
    publicDisplayAllowed: false,
    approvedBy: '项目负责人（WB-12.1-F 授权）',
    approvedAt: '2026-12-30',
    expiresAt: '2027-03-31',
    status: 'active',
    ...overrides,
  };
}

function approvedDoc(overrides = {}) {
  const rows = archiveFixture(500).rows;
  return {
    state: 'approved',
    approvalOnly: true,
    previewOnly: false,
    publishable: false,
    archiveTotal: 500,
    expectedCount: 500,
    availableCount: 500,
    archiveDate: '2026-12-20',
    dataVersion: 'WB-12.1-B-frozen-500',
    sha256: '6e2e8882a53d9e8bee90e8be894728c283ec0259fa7759a8e2cb0c6a726455dc',
    source: 'JFFL V1.3.2 历史存档及补充排名 · 原榜参考 ESPN Live Draft Trends · 非选秀日核验快照',
    draftDayVerified: false,
    candidateOnly: true,
    notice: '2026 选秀历史参考榜：项目内部历史参考版本（批次批准）',
    completeNotice: '',
    approval: approvalFixture(),
    gates: {
      G1: { status: 'pass', reason: 'ok' },
      G2: { status: 'fail', reason: '仅 0/500 行具备 published=true' },
      G3: { status: 'fail', reason: 'offline_only' },
      G4: { status: 'pass', reason: '2026' },
    },
    rows,
    ...overrides,
  };
}

test('WB12.1F validateReferenceDoc 接受 approved 状态并拒绝未知状态', () => {
  assert.equal(
    Board.validateReferenceDoc({ mode: 'archive_reference', rows: [], state: 'approved' }),
    true
  );
  assert.equal(
    Board.validateReferenceDoc({ mode: 'archive_reference', rows: [], state: 'expired' }),
    false
  );
  assert.equal(
    Board.validateReferenceDoc({ mode: 'archive_reference', rows: [], state: 'preview' }),
    true
  );
  assert.equal(
    Board.validateReferenceDoc({ mode: 'archive_reference', rows: [], state: 'unknown' }),
    false
  );
});

test('WB12.1F 批准版本显示简短标题说明与内部批准横幅，不展示门禁长文', () => {
  const doc = approvedDoc();
  const panel = Board.renderBoardPanel(previewModel(doc));
  assert.match(panel, /<h2>2026 选秀历史参考榜<\/h2>/);
  assert.match(
    panel,
    /data-board-source-text="true">历史存档及补充排名，非选秀日核验快照，非ADP。<\/p>/
  );
  assert.match(panel, /data-preview-banner="approved"/);
  assert.match(panel, /data-approval-only="true"/);
  assert.match(panel, /项目内部批准版本（仅限内部测试与受控验收）/);
  assert.match(panel, /已加载 500 人/);
  assert.match(panel, /aria-label="2026 选秀历史参考榜"/);
  assert.match(panel, /data-board-footer-note="true"/);
  assert.doesNotMatch(panel, /data-gate=/);
  assert.doesNotMatch(panel, /未通过/);
  assert.doesNotMatch(panel, /data-preview-only/);
  // 未批准预览横幅保持原语义。
  const previewPanel = Board.renderBoardPanel(
    previewModel({ state: 'preview', previewOnly: true, availableCount: 400 })
  );
  assert.match(previewPanel, /data-preview-banner="true"/);
  assert.match(previewPanel, /data-preview-only="true"/);
  assert.match(previewPanel, /本地隔离预览（未正式发布）/);
});

test('WB12.1F 数据来源折叠区展示批次批准记录、范围、字段与有效期', () => {
  const details = Board.renderReferenceDetails(approvedDoc());
  assert.match(details, /data-source="approval"/);
  assert.match(details, /2026 历史参考榜批次批准记录/);
  assert.match(details, /WB-12\.1-F-2026-HIST-REF-001/);
  assert.match(details, /internal_test_display/);
  assert.match(details, /仅限内部测试与受控验收；非外部公开再发布授权/);
  assert.match(details, /season 2026 · historical_reference · WB-12\.1-B-frozen-500/);
  assert.match(details, /6e2e8882a53d9e8bee90e8be894728c283ec0259fa7759a8e2cb0c6a726455dc/);
  assert.match(details, /displayRank/);
  assert.match(details, /pickAssociation/);
  assert.match(details, /适用环境：dev/);
  assert.match(details, /批准日期：2026-12-30/);
  assert.match(details, /有效期至：2027-03-31/);
  assert.match(details, /原始 ESPN published 标记保持真实值/);
  assert.match(details, /draftDayVerified=false/);
  assert.match(details, /data-gate="G2" data-gate-status="fail"/);
  assert.match(details, /data-gate="G3" data-gate-status="fail"/);
  assert.match(details, /data-source="status"/);
  assert.match(details, /不适用于 2027 正式快照/);
  // 无 approval 字段时不出现审批块。
  const noApproval = Board.renderReferenceDetails(approvedDoc({ approval: null }));
  assert.doesNotMatch(noApproval, /data-source="approval"/);
  assert.match(noApproval, /data-source="gates"/);
});

test('WB12.1F 批准到期/未提供/未知原因空态与加载错误文案', () => {
  const expired = Board.renderBoardPanel({
    status: 'ready',
    doc: {
      state: 'empty',
      reason: 'reference_approval_expired',
      approval: approvalFixture({ status: 'expired' }),
    },
  });
  assert.match(expired, /data-board-state="empty"/);
  assert.match(expired, /data-board-reason="reference_approval_expired"/);
  assert.match(expired, /2026 选秀历史参考榜临时批准已到期，等待重新审核。/);
  assert.match(expired, /data-board-action="goto-scope" data-board-scope="recap"/);
  assert.match(expired, /data-board-action="goto-scope" data-board-scope="rank"/);
  assert.doesNotMatch(expired, /data-gate=/);

  const notProvided = Board.renderBoardPanel({
    status: 'ready',
    doc: { state: 'empty', reason: 'reference_not_provided' },
  });
  assert.match(notProvided, /2026 选秀历史参考榜数据暂未提供。/);

  const blocked = Board.renderBoardPanel({
    status: 'ready',
    doc: { state: 'empty', reason: 'reference_publish_blocked' },
  });
  assert.match(blocked, /2026 选秀历史参考榜暂未开放展示。/);

  const unknown = Board.renderBoardPanel({
    status: 'ready',
    doc: { state: 'empty', reason: 'whatever_reason' },
  });
  assert.match(unknown, /2026 选秀历史参考榜当前不可用（whatever_reason）。/);

  const loading = Board.renderBoardPanel({ status: 'idle' });
  assert.match(loading, /正在读取 2026 选秀历史参考榜…/);
  const error = Board.renderBoardPanel({ status: 'error', error: { message: 'net::ERR' } });
  assert.match(error, /2026 选秀历史参考榜读取失败：net::ERR/);
  assert.match(error, /data-board-action="retry"/);
});

test('WB12.1G 正式公开展示批准 state=ok 复用正常榜单并展示公开展示批准记录', () => {
  const publicApproval = approvalFixture({
    approvalId: 'TEST-PUBLIC-FIXTURE-DO-NOT-DEPLOY',
    approvedUsage: 'public_historical_reference',
    publicDisplayAllowed: true,
    allowedEnvironments: ['dev'],
    approvalBasis: '负责人确认的正式公开展示批准（测试夹具）',
  });
  const doc = approvedDoc({
    state: 'ok',
    approvalOnly: true,
    approval: publicApproval,
    notice:
      '2026 选秀历史参考榜：历史存档及补充排名，非选秀日核验快照，非ADP；已通过项目正式公开展示批准，不代表 ESPN 官方发布。',
  });
  const panel = Board.renderBoardPanel(previewModel(doc));
  assert.match(panel, /<h2>2026 选秀历史参考榜<\/h2>/);
  assert.match(
    panel,
    /data-board-source-text="true">历史存档及补充排名，非选秀日核验快照，非ADP。<\/p>/
  );
  assert.match(panel, /data-preview-banner="false"/);
  assert.doesNotMatch(panel, /data-preview-banner="approved"/);
  assert.doesNotMatch(panel, /项目内部批准版本/);
  assert.doesNotMatch(panel, /data-gate=/);
  const details = Board.renderReferenceDetails(doc);
  assert.match(details, /data-approval-public="true"/);
  assert.match(details, /2026 历史参考榜正式公开展示批准记录/);
  assert.match(details, /public_historical_reference/);
  assert.match(details, /已获准公开展示；不代表 ESPN 官方发布/);
  assert.match(details, /批准依据：负责人确认的正式公开展示批准（测试夹具）/);
  assert.doesNotMatch(details, /仅限内部测试与受控验收/);
  assert.match(details, /data-gate="G2" data-gate-status="fail"/);
  assert.match(details, /data-gate="G3" data-gate-status="fail"/);
  assert.match(details, /data-source="status"/);
  assert.match(details, /不适用于 2027 正式快照/);
  // 400/500 切换继续复用既有榜单渲染能力
  assert.match(
    Board.renderBoardPanel(previewModel({ ...doc, availableCount: 400 })),
    /已加载 400 人/
  );
  assert.match(
    Board.renderBoardPanel(previewModel({ ...doc, availableCount: 500 })),
    /已加载 500 人/
  );
  // 内部测试批准仍走内部文案与内部横幅
  const internalDetails = Board.renderReferenceDetails(approvedDoc());
  assert.match(internalDetails, /2026 历史参考榜批次批准记录/);
  assert.match(internalDetails, /仅限内部测试与受控验收；非外部公开再发布授权/);
  assert.doesNotMatch(internalDetails, /data-approval-public="true"/);
});
