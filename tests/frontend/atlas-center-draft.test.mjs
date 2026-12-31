import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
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

const Range = require('../../preview-fusion/atlas/center-range.js');
globalThis.JFFLAtlasCenterRange = Range;
const Follow = require('../../preview-fusion/atlas/center-follow.js');
globalThis.JFFLAtlasCenterFollow = Follow;
const Recap = require('../../preview-fusion/atlas/center-recap.js');
const Center = require('../../preview-fusion/atlas/center-list.js');

function posFor(i) {
  if (i % 5 === 0) return 'QB';
  if (i % 5 === 1) return 'RB';
  if (i % 5 === 2) return 'WR';
  if (i % 5 === 3) return 'TE';
  return 'DL';
}

function build501() {
  const rows = [];
  for (let i = 1; i <= 501; i += 1) {
    rows.push({
      sourcePlayerId: `p${i}`,
      name: `Player ${String(i).padStart(3, '0')}`,
      position: posFor(i),
      eligiblePositions: [posFor(i)],
      teamAtCaptured: i % 2 === 0 ? 'AAA' : 'BBB',
      rawRank: i,
      displayRank: i,
      adp: i === 1 ? 0 : null,
      referencePrice: null,
      missingReason: null,
      marketMissingReason: i > 1 ? 'no_adp' : null,
    });
  }
  // 多位置资格：p401 同时具备 WR/TE
  rows[400].eligiblePositions = ['WR', 'TE'];
  rows.push(
    {
      sourcePlayerId: 'u1',
      name: 'Rookie Free One',
      position: 'WR',
      eligiblePositions: ['WR'],
      teamAtCaptured: '',
      displayRank: null,
    },
    {
      sourcePlayerId: 'u2',
      name: 'Rookie Free Two',
      position: 'RB',
      eligiblePositions: ['RB'],
      teamAtCaptured: '',
      displayRank: null,
    },
    {
      sourcePlayerId: 'u3',
      name: 'Georgia Rookie',
      position: 'WR',
      eligiblePositions: ['WR'],
      teamAtCaptured: '',
      displayRank: null,
    }
  );
  return rows;
}

test('range: 默认前 400，可切 500 / 核心库内全部有排名，不重新编号', () => {
  const rows = Range.normalizeRows(build501());
  const def = Range.buildBoard(rows, {});
  assert.equal(def.range, 400);
  assert.equal(def.rankedTotal, 501);
  assert.equal(def.unrankedTotal, 3);
  assert.equal(def.matched.length, 400);
  assert.equal(def.matched[399].displayRank, 400);
  assert.equal(def.truncated, true);
  assert.equal(
    def.matched.some((r) => r.displayRank > 400),
    false
  );
  const r500 = Range.buildBoard(rows, { range: 500 });
  assert.equal(r500.matched.length, 500);
  assert.equal(r500.matched[499].displayRank, 500);
  const all = Range.buildBoard(rows, { range: 'all' });
  assert.equal(all.matched.length, 501);
  assert.equal(all.matched[500].displayRank, 501);
  assert.equal(
    all.matched.some((r) => r.rankStatus === 'unranked'),
    false
  );
  assert.equal(Range.normalizeRange('bogus'), 400);
});

test('range: 核心名单内搜索可命中第 401 / 501 与未排名并标注', () => {
  const rows = Range.normalizeRows(build501());
  const s401 = Range.buildBoard(rows, { query: 'Player 401' });
  assert.equal(s401.queryActive, true);
  assert.equal(s401.matched.length, 1);
  assert.equal(s401.matched[0].rangeLabel, '范围外');
  assert.equal(s401.matched[0].inRange, false);
  assert.equal(s401.matched[0].displayRank, 401);
  const s501 = Range.buildBoard(rows, { query: 'Player 501' });
  assert.equal(s501.matched[0].displayRank, 501);
  assert.equal(s501.matched[0].rangeLabel, '范围外');
  const sUnranked = Range.buildBoard(rows, { query: 'Rookie Free' });
  assert.equal(sUnranked.matched.length, 2);
  assert.ok(sUnranked.matched.every((r) => r.rangeLabel === '未排名'));
  const inRange = Range.buildBoard(rows, { query: 'Player 001' });
  assert.equal(inRange.matched.length, 1);
  assert.equal(inRange.matched[0].rangeLabel, '');
  assert.equal(inRange.matched[0].inRange, true);
});

test('range: 清空搜索恢复范围与筛选；位置筛选在范围截取之后', () => {
  const rows = Range.normalizeRows(build501());
  const state = { range: 400, query: 'Player 401', positions: ['TE'] };
  const searched = Range.buildBoard(rows, state);
  assert.equal(searched.matched.length, 1);
  assert.equal(searched.matched[0].rangeLabel, '范围外');
  const cleared = Range.buildBoard(rows, { ...state, query: '' });
  assert.equal(cleared.queryActive, false);
  assert.equal(cleared.matched.length, 80);
  assert.ok(
    cleared.matched.every((r) => r.displayRank <= 400 && r.eligiblePositions.includes('TE'))
  );
  assert.equal(
    cleared.matched.some((r) => r.displayRank > 400),
    false
  );
  const withPos = Range.buildBoard(rows, { range: 400, positions: ['WR'] });
  assert.ok(withPos.matched.length > 0);
  assert.ok(
    withPos.matched.every((r) => r.eligiblePositions.includes('WR') && r.displayRank <= 400)
  );
  assert.equal(
    withPos.matched.some((r) => r.id === 'p401'),
    false
  );
});

test('range: 多位置可分别命中但全榜仅一行；重复 ID 去重', () => {
  const raw = build501();
  raw.push({ ...raw[400] });
  const rows = Range.normalizeRows(raw);
  const te = Range.buildBoard(rows, { range: 400, query: 'Player 401', positions: ['TE'] });
  assert.equal(te.matched.length, 1);
  const wr = Range.buildBoard(rows, { range: 400, query: 'Player 401', positions: ['WR'] });
  assert.equal(wr.matched.length, 1);
  const all = Range.buildBoard(rows, { range: 'all' });
  assert.equal(all.matched.filter((r) => r.id === 'p401').length, 1);
  assert.equal(all.matched.length, 501);
});

test('range: 缺失显示 —，真实零显示 0', () => {
  const rows = Range.normalizeRows(build501());
  assert.equal(rows[0].adp, 0);
  assert.equal(rows[1].adp, null);
  assert.equal(Recap.displayNumber(0), '0');
  assert.equal(Recap.displayNumber(null), '—');
  assert.equal(Recap.displayNumber(undefined), '—');
  assert.equal(Recap.displayNumber(12.5), '12.5');
  const row = rows[1];
  assert.match(Range.missingLabel(row), /市场缺失：no_adp/);
  assert.equal(Range.missingLabel(rows[0]), '—');
});

function recapDoc() {
  return {
    schema: 'wb04b3-recap-1',
    leagues: {
      elite: {
        leagueId: '1669256142',
        name: '测试精英盟',
        draftType: 'SNAKE',
        pickCount: 3,
        teamCount: 2,
        rounds: 2,
        startAtUTC: '2026-08-26T04:00:00.000Z',
        completeAtUTC: '2026-08-26T05:57:52.696Z',
        timeNote: '开选时间取自原 draftSettings.date（UTC）',
        reconciliation: { reconciled: true, diffs: [] },
        events: [
          {
            sourceEventId: 'e1',
            sourceOrder: 1,
            overallPickNumber: 1,
            roundId: 1,
            roundPickNumber: 1,
            playerName: 'Bijan Robinson',
            position: 'RB',
            teamName: 'Team One',
            teamAbbrev: 'T1',
            espnPlayerId: '1',
            bidAmount: null,
          },
          {
            sourceEventId: 'e2',
            sourceOrder: 2,
            overallPickNumber: 2,
            roundId: 1,
            roundPickNumber: 2,
            playerName: 'JaMarr Chase',
            position: 'WR',
            teamName: 'Team Two',
            teamAbbrev: 'T2',
            espnPlayerId: '2',
            bidAmount: null,
          },
          {
            sourceEventId: 'e3',
            sourceOrder: 3,
            overallPickNumber: 3,
            roundId: 2,
            roundPickNumber: 1,
            playerName: 'Bijan Robinson',
            position: 'RB',
            teamName: 'Team Two',
            teamAbbrev: 'T2',
            espnPlayerId: '3',
            bidAmount: null,
          },
        ],
      },
      salarycap: {
        leagueId: '1677762573',
        name: '测试工资帽盟',
        draftType: 'AUCTION',
        pickCount: 3,
        teamCount: 2,
        rounds: 2,
        startAtUTC: null,
        completeAtUTC: '2026-08-30T15:08:23.969Z',
        timeNote: '仅取得结束时间（draftDetail.completeDate）；不反推开选时间，页面只显示结束时间',
        totalBid: 65,
        maxBid: 50,
        reconciliation: { reconciled: true, diffs: [] },
        events: [
          {
            sourceEventId: 'a1',
            sourceOrder: 1,
            overallPickNumber: 1,
            roundId: null,
            roundPickNumber: null,
            playerName: 'DJ Moore',
            position: 'WR',
            teamName: 'Team One',
            teamAbbrev: 'T1',
            espnPlayerId: '4',
            bidAmount: 10,
          },
          {
            sourceEventId: 'a2',
            sourceOrder: 2,
            overallPickNumber: 2,
            roundId: null,
            roundPickNumber: null,
            playerName: 'Big Bid Back',
            position: 'RB',
            teamName: 'Team Two',
            teamAbbrev: 'T2',
            espnPlayerId: '5',
            bidAmount: 50,
          },
          {
            sourceEventId: 'a3',
            sourceOrder: 3,
            overallPickNumber: 3,
            roundId: null,
            roundPickNumber: null,
            playerName: 'Bench Guy',
            position: 'TE',
            teamName: 'Team One',
            teamAbbrev: 'T1',
            espnPlayerId: '6',
            bidAmount: 5,
          },
        ],
      },
    },
    searchPool: [
      {
        sourcePlayerId: '1',
        name: 'Bijan Robinson',
        position: 'RB',
        eligiblePositions: ['RB'],
        teamAtRead: 'ATL',
      },
      {
        sourcePlayerId: '9',
        name: 'Undrafted Guy',
        position: 'WR',
        eligiblePositions: ['WR'],
        teamAtRead: 'FA',
      },
      {
        sourcePlayerId: '10',
        name: 'Undrafted Rookie',
        position: 'RB',
        eligiblePositions: ['RB'],
        teamAtRead: '',
      },
    ],
  };
}

test('recap: 两盟真实记录视图，搜索区分实际选中与未选中', () => {
  const doc = recapDoc();
  assert.equal(Recap.validateRecapDoc(doc), true);
  assert.equal(Recap.validateRecapDoc({ schema: 'x' }), false);
  const elite = Recap.buildRecapView(doc, { league: 'elite' });
  assert.equal(elite.draftType, 'SNAKE');
  assert.deepEqual(
    elite.events.map((e) => e.overallPickNumber),
    [1, 2, 3]
  );
  const auction = Recap.buildRecapView(doc, { league: 'salarycap' });
  assert.deepEqual(
    auction.events.map((e) => e.sourceOrder),
    [1, 2, 3]
  );
  const desc = Recap.buildRecapView(doc, { league: 'salarycap', priceSort: 'desc' });
  assert.deepEqual(
    desc.events.map((e) => e.bidAmount),
    [50, 10, 5]
  );
  const asc = Recap.buildRecapView(doc, { league: 'salarycap', priceSort: 'asc' });
  assert.deepEqual(
    asc.events.map((e) => e.bidAmount),
    [5, 10, 50]
  );
  const hit = Recap.buildRecapView(doc, { league: 'elite', query: 'Bijan' });
  assert.equal(hit.selectedCount, 2);
  assert.equal(hit.unselectedTotal, 0);
  const miss = Recap.buildRecapView(doc, { league: 'elite', query: 'Undrafted' });
  assert.equal(miss.selectedCount, 0);
  assert.equal(miss.events.length, 0);
  assert.equal(miss.unselectedTotal, 2);
  assert.ok(miss.unselected.every((item) => item.name.includes('Undrafted')));
  const missingLeague = Recap.buildRecapView(
    { schema: 'wb04b3-recap-1', leagues: {} },
    { league: 'salarycap' }
  );
  assert.equal(missingLeague.missing, true);
});

test('recap: 时间显示 UTC 与本地偏移，工资帽不显示开选时间', () => {
  assert.match(
    Recap.formatUtcWithOffset('2026-08-26T04:00:00.000Z', { timeZone: 'Asia/Shanghai' }),
    /2026\/08\/26 04:00 UTC/
  );
  assert.match(
    Recap.formatUtcWithOffset('2026-08-26T04:00:00.000Z', { timeZone: 'Asia/Shanghai' }),
    /2026\/08\/26 12:00 UTC\+8/
  );
  assert.match(
    Recap.formatUtcWithOffset('2026-08-26T04:00:00.000Z', { timeZone: 'America/Los_Angeles' }),
    /2026\/08\/25 21:00 UTC-7/
  );
  assert.equal(Recap.formatUtcWithOffset(null), '—');
  const html = Recap.renderRecapPanel({
    status: 'ready',
    doc: recapDoc(),
    league: 'salarycap',
    query: '',
    priceSort: '',
  });
  assert.match(html, /实际成交价/);
  assert.doesNotMatch(html, /轮内顺位/);
  assert.doesNotMatch(html, /开选时间：/);
  assert.match(html, /结束时间：/);
  assert.match(html, /不反推开选时间/);
  const eliteHtml = Recap.renderRecapPanel({
    status: 'ready',
    doc: recapDoc(),
    league: 'elite',
    query: '',
    priceSort: '',
  });
  assert.match(eliteHtml, /总顺位/);
  assert.match(eliteHtml, /轮次/);
  assert.match(eliteHtml, /轮次与轮内签/);
  assert.match(eliteHtml, /开选时间：2026\/08\/26 04:00 UTC/);
  assert.doesNotMatch(eliteHtml, /实际成交价/);
});

test('recap: 空态与未选中提示不写入成交记录', () => {
  const unavailable = Recap.renderRecapPanel({
    status: 'ready',
    doc: {
      schema: 'wb04b3-recap-1',
      state: 'empty',
      reason: 'recap_not_provided',
      leagues: {},
    },
  });
  assert.match(unavailable, /2026 选秀复盘数据尚未接入/);
  const failed = Recap.renderRecapPanel({
    status: 'error',
    error: new Error('服务暂不可用（HTTP 503）'),
  });
  assert.match(failed, /读取失败/);
  assert.doesNotMatch(failed, /尚未接入/);
  assert.match(failed, /data-center-action="retry-recap"/);
  const missing = Recap.renderRecapPanel({
    status: 'ready',
    doc: { schema: 'wb04b3-recap-1', leagues: { elite: recapDoc().leagues.elite } },
    league: 'salarycap',
  });
  assert.match(missing, /该联盟复盘数据缺失/);
  const searched = Recap.renderRecapPanel({
    status: 'ready',
    doc: recapDoc(),
    league: 'elite',
    query: 'Undrafted',
  });
  assert.match(searched, /实际选中 0 条/);
  assert.match(searched, /未选中（仅池内匹配，共 2 人，不插入成交记录）/);
  assert.doesNotMatch(searched, /data-recap-event=/);
});

test('snapshot panel: 无数据时显示选秀快照尚未录入，不回落 2026/赛季得分', () => {
  const idle = Recap.renderSnapshotPanel({
    status: 'ready',
    doc: {
      schema: 'wb04b3-snapshot-query-1',
      state: 'empty',
      reason: 'no_snapshot_for_query',
      rows: [],
    },
  });
  assert.match(idle, /选秀快照尚未录入/);
  assert.doesNotMatch(idle, /2026 选秀复盘/);
  assert.doesNotMatch(idle, /赛季得分/);
  const failed = Recap.renderSnapshotPanel({
    status: 'error',
    error: new Error('服务暂不可用（HTTP 503）'),
  });
  assert.match(failed, /读取失败/);
  assert.doesNotMatch(failed, /尚未录入/);
  assert.match(failed, /data-center-action="retry-snapshot"/);
  const emptyDoc = Recap.renderSnapshotPanel({
    status: 'ready',
    doc: {
      schema: 'wb04b3-snapshot-query-1',
      state: 'empty',
      reason: 'no_snapshot_for_query',
      rows: [],
    },
  });
  assert.match(emptyDoc, /选秀快照尚未录入/);
  const okDoc = {
    schema: 'wb04b3-snapshot-query-1',
    state: 'ok',
    snapshotId: 'snap-1',
    header: {
      season: 2027,
      leagueId: 'L1',
      draftType: 'SNAKE',
      scoringProfile: 'PPR_1QB',
      capturedAtUTC: '2027-08-01T10:00:00Z',
      sourceAsOf: '2027-08-01T09:00:00Z',
    },
    rows: Range.normalizeRows(build501()),
  };
  const html = Recap.renderSnapshotPanel({ status: 'ready', doc: okDoc, range: 400, query: '' });
  assert.match(html, /前 400/);
  assert.match(html, /核心库内全部有排名（501）/);
  assert.match(html, /displayRank|展示排名/);
  const searched = Recap.renderSnapshotPanel({
    status: 'ready',
    doc: okDoc,
    range: 400,
    query: 'Player 401',
  });
  assert.match(searched, /data-range-flag="范围外"|范围外/);
  assert.match(searched, /核心名单搜索/);
});

test('snapshot panel: 位置筛选在范围截取后生效，多位置各行仅一次', () => {
  const doc = {
    schema: 'wb04b3-snapshot-query-1',
    state: 'ok',
    snapshotId: 'snap-1',
    header: {
      season: 2027,
      leagueId: 'L1',
      draftType: 'SNAKE',
      scoringProfile: 'PPR_1QB',
      capturedAtUTC: '2027-08-01T10:00:00Z',
      sourceAsOf: '2027-08-01T09:00:00Z',
    },
    rows: build501(),
  };
  const te = Recap.renderSnapshotPanel({ status: 'ready', doc, range: 400, positions: ['TE'] });
  assert.match(te, /data-center-pos="TE" aria-pressed="true"/);
  assert.match(te, /位置筛选 TE/);
  const teRows = te.match(/class="center-row center-snapshot-row"/g) || [];
  assert.equal(teRows.length, 80);
  assert.match(te, /data-center-pos="ALL" aria-pressed="false"/);
  const wrAll = Recap.renderSnapshotPanel({
    status: 'ready',
    doc,
    range: 'all',
    positions: ['WR'],
  });
  const wrRows = wrAll.match(/class="center-row center-snapshot-row"/g) || [];
  assert.equal(wrRows.length, 101);
  assert.equal((wrAll.match(/data-snapshot-row-id="p401"/g) || []).length, 1);
  const none = Recap.renderSnapshotPanel({ status: 'ready', doc, range: 400 });
  assert.match(none, /data-center-pos="ALL" aria-pressed="true"/);
  assert.equal((none.match(/class="center-row center-snapshot-row"/g) || []).length, 400);
});

test('center list: rank 范围的位置参数解析、回写与 D/ST', () => {
  const multi = Center.parseCenterState(
    '?center=1&centerScope=rank&centerRange=500&centerPos=WR,TE'
  );
  assert.deepEqual(multi.positions, ['WR', 'TE']);
  assert.equal(multi.range, 500);
  const multiParams = Center.centerParamsFor(multi);
  assert.equal(multiParams.centerPos, 'WR,TE');
  assert.equal(multiParams.pos, '');
  const single = Center.parseCenterState('?center=1&centerScope=rank&pos=RB');
  assert.deepEqual(single.positions, ['RB']);
  assert.equal(Center.centerParamsFor(single).pos, 'RB');
  assert.equal(Center.centerParamsFor(single).centerPos, '');
  const dst = Center.parseCenterState('?center=1&centerScope=rank&centerPos=DST');
  assert.deepEqual(dst.positions, ['D/ST']);
  const backwards = Center.parseCenterState('?center=1&centerScope=rank&centerPos=TE,WR');
  assert.deepEqual(backwards.positions, ['WR', 'TE']);
});

test('base detail: 无图鉴显示暂无球员图鉴且不发起图鉴链接；有图鉴保留入口', () => {
  const baseRow = {
    playerKey: 'espn:999',
    name: 'No Atlas Guy',
    pos: 'WR',
    team: 'FA',
    teamLabel: 'FA',
    status: 'base_only',
    statusLabel: '仅基础资料',
    hasAtlas: false,
    espnId: '999',
    atlasId: null,
    note: '自由球员',
  };
  const html = Recap.renderBaseDetail({
    row: baseRow,
    league: 'elite',
    followList: [],
    compareList: [],
  });
  assert.match(html, /暂无球员图鉴/);
  assert.doesNotMatch(html, /data-center-action="player"/);
  assert.match(html, /data-center-action="toggle-follow"/);
  assert.match(html, /data-center-action="toggle-compare"/);
  assert.match(html, /已关注 0 人/);
  assert.match(html, /对比中 0\/4 人/);
  const followed = Recap.renderBaseDetail({
    row: baseRow,
    league: 'elite',
    followList: ['espn:999'],
    compareList: ['espn:999'],
    notice: '已加入关注',
  });
  assert.match(followed, /取消关注/);
  assert.match(followed, /移出对比/);
  assert.match(followed, /data-base-detail="no-atlas"/);
  const atlasRow = {
    ...baseRow,
    playerKey: '00-0001',
    status: 'atlas',
    statusLabel: '图鉴可用',
    hasAtlas: true,
    atlasId: 'atlas-1',
  };
  const atlasHtml = Recap.renderBaseDetail({
    row: atlasRow,
    league: 'elite',
    followList: [],
    compareList: [],
  });
  assert.match(atlasHtml, /打开球员图鉴/);
  assert.match(atlasHtml, /data-center-action="player"/);
  assert.doesNotMatch(atlasHtml, /暂无球员图鉴/);
});

test('follow store: 关注无限、对比上限 4，持久化到存储', () => {
  const map = new Map();
  const storage = {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
  };
  const store = Follow.createFollowStore(storage);
  assert.deepEqual(store.toggleFollow('a'), ['a']);
  assert.equal(store.isFollowed('a'), true);
  assert.deepEqual(store.toggleFollow('a'), []);
  for (const key of ['k1', 'k2', 'k3', 'k4']) {
    const res = store.toggleCompare(key);
    assert.equal(res.limitReached, false);
  }
  const fifth = store.toggleCompare('k5');
  assert.equal(fifth.limitReached, true);
  assert.equal(store.compares().length, 4);
  assert.equal(store.isCompared('k5'), false);
  const reloaded = Follow.createFollowStore(storage);
  assert.deepEqual(reloaded.compares(), ['k1', 'k2', 'k3', 'k4']);
  assert.equal(JSON.parse(map.get('jfflAtlasCompare')).length, 4);
  const memoryOnly = Follow.createFollowStore(null);
  assert.deepEqual(memoryOnly.toggleFollow('x'), ['x']);
  assert.deepEqual(Follow.toggleKey(['a', 'b'], 'a'), ['b']);
  assert.deepEqual(Follow.toggleKey(['a'], ''), ['a']);
});

test('center list: 新范围参数解析与 URL 回写', () => {
  const recap = Center.parseCenterState(
    '?center=1&centerScope=recap&centerLeague=salarycap&centerPriceSort=desc&q=abc&pos=RB'
  );
  assert.equal(recap.scope, 'recap');
  assert.equal(recap.league, 'salarycap');
  assert.equal(recap.priceSort, 'desc');
  assert.equal(recap.query, 'abc');
  assert.deepEqual(recap.positions, ['RB']);
  const params = Center.centerParamsFor(recap);
  assert.equal(params.centerScope, 'recap');
  assert.equal(params.centerLeague, 'salarycap');
  assert.equal(params.centerPriceSort, 'desc');
  assert.equal('centerRange' in params, false);
  const rank = Center.parseCenterState('?center=1&centerScope=rank&centerRange=500&q=Player+401');
  assert.equal(rank.scope, 'rank');
  assert.equal(rank.range, 500);
  const rankParams = Center.centerParamsFor(rank);
  assert.equal(rankParams.centerScope, 'rank');
  assert.equal(rankParams.centerRange, '500');
  assert.equal(rankParams.centerTeam, '');
  assert.equal('centerLeague' in rankParams, false);
  assert.equal(
    'centerRange' in Center.centerParamsFor(Center.parseCenterState('?center=1&centerScope=rank')),
    false
  );
  const invalid = Center.parseCenterState(
    '?center=1&centerScope=weird&centerLeague=bad&centerPriceSort=sideways&centerRange=999'
  );
  assert.equal(invalid.scope, 'atlas');
  assert.equal(invalid.league, 'elite');
  assert.equal(invalid.priceSort, '');
  assert.equal(invalid.range, 400);
  const atlasParams = Center.centerParamsFor(Center.parseCenterState('?center=1&pos=RB'));
  assert.equal(atlasParams.centerScope, '');
  assert.equal('centerLeague' in atlasParams, false);
  assert.equal('centerRange' in atlasParams, false);
});

test('center list: 无图鉴基础行可点击查看摘要，图鉴行仍为链接', () => {
  const baseRow = {
    playerKey: 'espn:999',
    status: 'base_only',
    hasAtlas: false,
    name: 'No Atlas Guy',
    pos: 'WR',
    team: 'FA',
    teamLabel: 'FA',
    statusLabel: '仅基础资料',
    note: '',
    initial: 'N',
  };
  const html = Center.renderBaseRowMarkup(baseRow, { league: 'elite' });
  assert.match(html, /data-center-action="base-detail"/);
  assert.match(html, /data-center-player-id="espn:999"/);
  assert.doesNotMatch(html, /data-center-action="player"/);
  assert.doesNotMatch(html, /href="\.\?league=/);
  const atlasRow = {
    ...baseRow,
    playerKey: 'atlas-key',
    status: 'atlas',
    hasAtlas: true,
    atlasId: 'atlas-1',
    atlasRank: 12,
  };
  const atlasHtml = Center.renderBaseRowMarkup(atlasRow, { league: 'elite' });
  assert.match(atlasHtml, /data-center-action="player"/);
  assert.match(atlasHtml, /href="\.\/\?league=elite&amp;player=atlas-1"/);
  assert.equal(Center.isPanelScope('recap'), true);
  assert.equal(Center.isPanelScope('rank'), true);
  assert.equal(Center.isPanelScope('base'), false);
});

test('snake settings: 第 r 轮公式与 16 队第 10 顺位 10/23/42/55/74；非法参数拒绝', () => {
  const settings = { teams: 16, slot: 10, rounds: 5 };
  const picks = Recap.snakePicks(settings);
  assert.deepEqual(
    picks.map((item) => item.pick),
    [10, 23, 42, 55, 74]
  );
  assert.equal(Recap.snakePick(1, { teams: 16, slot: 10 }), 10);
  assert.equal(Recap.snakePick(2, { teams: 16, slot: 10 }), 23);
  assert.equal(Recap.snakePick(0, { teams: 16, slot: 10 }), null);
  assert.equal(Recap.snakePick(1, { teams: 16, slot: 0 }), null);
  assert.equal(Recap.snakePick(1, { teams: 16, slot: 17 }), null);
  const bad = Recap.normalizeSnakeSettings({ teams: 16, slot: 17, rounds: 5 });
  assert.equal(bad.valid, false);
  assert.ok(bad.errors.includes('slot'));
  assert.deepEqual(Recap.snakePicks({ teams: 16, slot: 17, rounds: 5 }), []);
  assert.equal(Recap.snakeAllowedFor({ draftType: 'AUCTION' }, 'elite'), false);
  assert.equal(Recap.snakeAllowedFor({ draftType: 'SNAKE' }, 'salarycap'), false);
  assert.equal(Recap.snakeAllowedFor({ draftType: 'SNAKE' }, 'elite'), true);
});

function snapshotOk(rows, overrides = {}) {
  return {
    schema: 'wb04b3-snapshot-query-1',
    state: 'ok',
    snapshotId: 'snap-1',
    header: {
      season: 2027,
      leagueId: '101',
      draftType: 'SNAKE',
      scoringProfile: 'PPR_1QB',
      capturedAtUTC: '2027-08-01T10:00:00Z',
      sourceAsOf: '2027-08-01T09:00:00Z',
      teamCount: 16,
      displayScope: {
        surfaces: ['public-center'],
        fields: ['displayRank', 'adp', 'referencePrice', 'currency'],
      },
      ...(overrides.header || {}),
    },
    rows,
    ...overrides,
  };
}

test('snapshot: 蛇形设置可折叠、显示各轮签位，排序升序时目标签位显示红色虚线', () => {
  const rows = Range.normalizeRows(build501().slice(0, 30));
  const doc = snapshotOk(rows);
  const html = Recap.renderSnapshotPanel({
    status: 'ready',
    doc,
    range: 400,
    snake: { teams: 16, slot: 10, rounds: 5, jump: 1 },
  });
  assert.match(html, /<details class="center-snake-settings"/);
  assert.match(html, /data-snake-field="teams"/);
  assert.match(html, /data-snake-field="slot"/);
  assert.match(html, /data-snake-pick="5"[^>]*>第 5 轮 · #74/);
  assert.match(html, /data-snake-line="10"/);
  assert.match(html, /目标签位 #10/);
  // 目标行隐藏（位置筛选不含 QB）时明确提示，不把下一名当作实际签位
  const hidden = Recap.renderSnapshotPanel({
    status: 'ready',
    doc,
    range: 400,
    snake: { teams: 16, slot: 10, rounds: 5, jump: 1 },
    positions: ['TE'],
  });
  assert.doesNotMatch(hidden, /data-snake-line="10"/);
  assert.match(hidden, /data-snake-hidden="true"/);
  assert.match(hidden, /目标签位 #10 已被当前筛选隐藏/);
  // 非法顺位显示错误，不生成红线
  const invalid = Recap.renderSnapshotPanel({
    status: 'ready',
    doc,
    range: 400,
    snake: { teams: 16, slot: 17, rounds: 5, jump: 1 },
  });
  assert.match(invalid, /data-snake-invalid="true"/);
  assert.doesNotMatch(invalid, /data-snake-line=/);
  // 工资帽模式不显示蛇形控件与红线
  const auction = Recap.renderSnapshotPanel({
    status: 'ready',
    doc: snapshotOk(rows, { header: { draftType: 'AUCTION' } }),
    league: 'salarycap',
    range: 400,
    snake: { teams: 16, slot: 10, rounds: 5, jump: 1 },
  });
  assert.doesNotMatch(auction, /data-snake-settings/);
  assert.doesNotMatch(auction, /data-snake-line=/);
});

test('snapshot: ADP/参考价仅在授权且具备来源时间时展示；缺失显示 —、真实零显示 0', () => {
  const rows = [
    {
      sourcePlayerId: 'p1',
      name: 'Zero ADP',
      position: 'RB',
      eligiblePositions: ['RB'],
      teamAtCaptured: 'BUF',
      rawRank: 1,
      displayRank: 1,
      adp: 0,
      referencePrice: null,
      currency: 'USD',
    },
    {
      sourcePlayerId: 'p2',
      name: 'Hidden Market',
      position: 'WR',
      eligiblePositions: ['WR'],
      teamAtCaptured: 'MIA',
      rawRank: 2,
      displayRank: 2,
    },
  ];
  const shown = Recap.renderSnapshotPanel({ status: 'ready', doc: snapshotOk(rows), range: 400 });
  assert.match(shown, /<th scope="col">ADP<\/th>/);
  assert.match(shown, /<th scope="col">参考价<\/th>/);
  assert.match(shown, /<td>0<\/td>/);
  assert.match(shown, /<td>—<\/td>/);
  const unauthorized = Recap.renderSnapshotPanel({
    status: 'ready',
    doc: snapshotOk(rows, {
      header: {
        displayScope: { surfaces: ['public-center'], fields: ['displayRank'] },
      },
    }),
    range: 400,
  });
  assert.doesNotMatch(unauthorized, /<th scope="col">ADP<\/th>/);
  assert.doesNotMatch(unauthorized, /<th scope="col">参考价<\/th>/);
  assert.match(unauthorized, /data-market-gate="true"/);
  const noTime = Recap.renderSnapshotPanel({
    status: 'ready',
    doc: snapshotOk(rows, { header: { sourceAsOf: null } }),
    range: 400,
  });
  assert.doesNotMatch(noTime, /<th scope="col">ADP<\/th>/);
  assert.match(noTime, /来源时间缺失/);
});

test('recap auction: 筛选/成交价范围/全盟与筛选小计、高亮队伍与成交价排序', () => {
  const doc = recapDoc();
  doc.leagues.salarycap.name = '工资帽盟';
  doc.leagues.salarycap.teamCount = 14;
  const base = Recap.buildRecapView(doc, { league: 'salarycap' });
  assert.equal(base.events.length, 3);
  assert.equal(base.teamOptions.length, 2);
  assert.equal(base.leagueTotalBid, 65);
  const filtered = Recap.buildRecapView(doc, {
    league: 'salarycap',
    team: 'Team One',
    bidMin: 5,
    bidMax: 10,
  });
  assert.equal(filtered.events.length, 2);
  assert.equal(filtered.filteredBidCount, 2);
  assert.equal(filtered.filteredBidTotal, 15);
  const ranged = Recap.buildRecapView(doc, { league: 'salarycap', bidMin: 20 });
  assert.equal(ranged.events.length, 1);
  assert.equal(ranged.events[0].playerName, 'Big Bid Back');
  const html = Recap.renderRecapPanel({
    status: 'ready',
    doc,
    league: 'salarycap',
    team: 'Team One',
    highlightTeam: 'Team One',
    bidMin: 5,
    bidMax: 10,
  });
  assert.match(html, /全盟合计 \$65/);
  assert.match(html, /当前筛选 2 条 · 小计 \$15/);
  assert.match(html, /data-recap-highlight="true"/);
  assert.match(html, /实际成交价/);
  assert.match(html, /按成交价：高→低|成交价高→低/);
  assert.doesNotMatch(html, /data-snake-settings|蛇形选秀设置/);
});

test('recap elite: 轮次/位置/队伍筛选、指定队伍高亮、共享位置跨模式与按需搜索块', () => {
  const doc = recapDoc();
  doc.search = {
    query: 'Undrafted',
    unselectedTotal: 2,
    poolAvailable: true,
    unselected: [
      { sourcePlayerId: '9', name: 'Undrafted Guy', position: 'WR', teamAtRead: 'FA' },
      { sourcePlayerId: '10', name: 'Undrafted Rookie', position: 'RB', teamAtRead: '' },
    ],
  };
  doc.searchPool = [{ sourcePlayerId: 'x', name: 'Should Not Use', position: 'QB' }];
  const hit = Recap.buildRecapView(doc, { league: 'elite', query: 'Undrafted' });
  assert.equal(hit.selectedCount, 0);
  assert.equal(hit.unselectedTotal, 2);
  assert.ok(hit.unselected.every((item) => item.name.startsWith('Undrafted')));
  assert.equal(hit.poolAvailable, true);
  const round2 = Recap.buildRecapView(doc, { league: 'elite', round: 2, positions: ['RB'] });
  assert.equal(round2.events.length, 1);
  assert.equal(round2.events[0].roundId, 2);
  const html = Recap.renderRecapPanel({
    status: 'ready',
    doc,
    league: 'elite',
    query: '',
    highlightTeam: 'Team Two',
    compareOpen: true,
    followList: ['espn:1'],
    compareList: ['espn:2'],
    detailKey: 'espn:2',
    meta: { 'espn:1': { name: 'Bijan Robinson', position: 'RB' } },
  });
  assert.match(html, /轮次与轮内签/);
  assert.match(html, /data-center-action="compare-check"/);
  assert.match(html, /data-recap-highlight="true"/);
  assert.match(html, /data-recap-detail-key="espn:2"/);
  assert.match(html, /当前 NFL 球队/);
});

test('follow store: 托盘显示姓名与位置，绝不展示内部 ID；旧键兼容、内存降级', () => {
  const map = new Map();
  const storage = {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
  };
  const store = Follow.createFollowStore(storage);
  store.toggleFollow('espn:999', { name: 'No Atlas Guy', position: 'WR' });
  store.toggleCompare('espn:999', { name: 'No Atlas Guy', position: 'WR' });
  assert.deepEqual(store.follows(), ['espn:999']);
  assert.deepEqual(store.compares(), ['espn:999']);
  assert.deepEqual(store.describe('espn:999'), { name: 'No Atlas Guy', position: 'WR' });
  assert.equal(store.describe('espn:404').name, '未载入球员');
  assert.doesNotMatch(JSON.stringify(store.describe('espn:404')), /espn:404/);
  assert.equal(map.get('jfflAtlasFollow'), JSON.stringify(['espn:999']));
  assert.equal(map.get('jfflAtlasCompare'), JSON.stringify(['espn:999']));
  const legacy = Follow.createFollowStore({
    getItem: (k) => (k === 'jfflAtlasFollow' ? '["00-0001"]' : null),
    setItem: () => {},
  });
  assert.deepEqual(legacy.follows(), ['00-0001']);
  const html = Recap.renderBaseDetail({
    row: {
      playerKey: 'espn:999',
      name: 'No Atlas Guy',
      pos: 'WR',
      team: 'FA',
      status: 'base_only',
      hasAtlas: false,
    },
    followList: ['espn:999'],
    compareList: ['espn:999'],
    meta: { 'espn:999': { name: 'No Atlas Guy', position: 'WR' } },
  });
  assert.match(html, /已关注 1 人：No Atlas Guy（WR）/);
  assert.match(html, /对比中 1\/4 人：No Atlas Guy（WR）/);
  const memory = Follow.createFollowStore(null);
  assert.deepEqual(memory.toggleCompare('a', { name: 'A', position: 'QB' }).list, ['a']);
});

test('draft store: 按联盟/搜索词构造 URL，404 与 5xx 不当作空态', async () => {
  const urls = [];
  const store = Recap.createDraftStore({
    fetchImpl: async (url) => {
      urls.push(url);
      if (String(url).includes('draft-recap')) {
        return {
          ok: true,
          status: 200,
          text: async () =>
            JSON.stringify({
              schema: 'wb04b3-recap-1',
              state: 'ok',
              leagues: { elite: { events: [] } },
            }),
        };
      }
      return { ok: false, status: 503, text: async () => '' };
    },
  });
  const recap = await store.loadRecap({ league: 'salarycap', query: 'Josh Allen' });
  assert.equal(recap.schema, 'wb04b3-recap-1');
  assert.match(urls[0], /draft-recap-2026\.json\?league=salarycap&q=Josh%20Allen/);
  await assert.rejects(
    () => store.loadSnapshot({ league: 'elite' }),
    (err) => err.code === 'server' && err.status === 503 && /服务暂不可用/.test(err.message)
  );
  assert.match(urls[1], /draft-snapshot-2027\.json\?league=elite/);
  const missing = Recap.createDraftStore({
    fetchImpl: async () => ({ ok: false, status: 404, text: async () => '' }),
  });
  await assert.rejects(
    () => missing.loadRecap({ league: 'elite' }),
    (err) => err.code === 'route_missing' && err.status === 404
  );
});

test('range: 首次进入默认前 400，全量为可选范围，手动选择被保留', () => {
  // 首次进入（无 centerRange 参数）默认前 400
  const fresh = Center.parseCenterState('?center=1&centerScope=rank');
  assert.equal(fresh.range, 400);
  assert.equal(Range.DEFAULT_RANGE, 400);
  // 用户已保存的手动选择不得被默认值覆盖
  for (const saved of [100, 200, 300, 500, 'all']) {
    const state = Center.parseCenterState(`?center=1&centerScope=rank&centerRange=${saved}`);
    assert.equal(String(state.range), String(saved));
  }
  // 默认值不回写 URL；非默认值可回写，便于分享与刷新后保留
  assert.equal('centerRange' in Center.centerParamsFor(fresh), false);
  const manual = Center.parseCenterState('?center=1&centerScope=rank&centerRange=500');
  assert.equal(Center.centerParamsFor(manual).centerRange, '500');
  // 「核心库内全部有排名」仅作为可选范围存在
  assert.ok(Range.RANGE_OPTIONS.includes('all'));
  assert.equal(Range.RANGE_LABELS.all, '核心库内全部有排名');
});

test('range: 核心名单降级 / 跨赛季提示文案', () => {
  assert.equal(Range.coreNoticeText(null), '');
  assert.equal(Range.coreNoticeText({}), '');
  assert.equal(Range.coreNoticeText({ coreStatus: { source: 'core', degraded: false } }), '');
  assert.match(
    Range.coreNoticeText({
      coreStatus: { source: 'previous', degraded: true, reason: 'core_file_missing' },
    }),
    /核心名单降级：当前使用上一份有效核心名单/
  );
  assert.match(
    Range.coreNoticeText({
      coreStatus: {
        source: 'base_list',
        degraded: true,
        reason: 'core_unavailable_using_base_list',
      },
    }),
    /已验证的精简基础名单/
  );
  assert.match(
    Range.coreNoticeText({ coreStatus: { source: 'unavailable', degraded: true } }),
    /核心名单暂不可用/
  );
  assert.match(
    Range.coreNoticeText({
      coreStatus: {
        source: 'core',
        degraded: false,
        crossSeason: true,
        projectionSeason: 2027,
        rookieRankLimit: 500,
        rolledIn: 3,
      },
    }),
    /跨赛季投影：已并入 2027 赛季前 500 名已验证新秀 3 人/
  );
});
