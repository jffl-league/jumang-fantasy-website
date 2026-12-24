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
const ATLAS_DIR = path.join(SITE_DIR, 'atlas');
const ATLAS_DATA = path.join(ATLAS_DIR, 'data');

const Scoring = require('../../preview-fusion/atlas/scoring.js');
const Radar = require('../../preview-fusion/atlas/radar.js');
const KCards = require('../../preview-fusion/atlas/k-cards.js');
const OffensePanels = require('../../preview-fusion/atlas/panels-offense.js');
const DefenseKPanels = require('../../preview-fusion/atlas/panels-defense-k.js');
const AtlasApp = require('../../preview-fusion/atlas/app.js');

test('Atlas JS scoring engine matches Python backend across ALL 858 2026 players and leagues within 0.02', () => {
  const indexDoc = JSON.parse(fs.readFileSync(path.join(ATLAS_DATA, 'atlas-index.json'), 'utf8'));
  const leagueEntries = Object.entries(indexDoc.scoringByLeague || {});
  assert.ok(leagueEntries.length >= 1, 'expected at least one scoring league in atlas-index.json');

  let checkedPlayers = 0;
  for (const pos of ['qb', 'rb', 'wr', 'te', 'dl', 'lb', 'db', 'k']) {
    const rawShardText = fs.readFileSync(path.join(ATLAS_DATA, `players-${pos}.json`), 'utf8');
    assert.doesNotMatch(
      rawShardText,
      /\b(?:NaN|Infinity)\b/,
      `players-${pos}.json contains NaN/Infinity`
    );
    const shard = JSON.parse(rawShardText);
    assert.ok(shard.players.length > 0, `expected players in players-${pos}.json`);
    checkedPlayers += shard.players.length;

    const allowSPlus = shard.players.length >= 50;
    for (const player of shard.players) {
      if (player.games < 8) {
        assert.equal(player.ratings.fantasy_p25?.tier, 'N/A', `${player.name} <8g p25 must be N/A`);
        assert.equal(player.ratings.fantasy_p90?.tier, 'N/A', `${player.name} <8g p90 must be N/A`);
      }
      for (const metric of Object.values(player.ratings || {})) {
        if (!allowSPlus) {
          assert.notEqual(
            metric.tier,
            'S+',
            `${player.name} (${pos}) must cap at S when pool < 50`
          );
        }
        if (metric.tier === 'S+') {
          assert.ok(metric.overBoundary >= 0 && metric.overBoundary <= 1);
        }
      }

      for (const [slug, leagueInfo] of leagueEntries) {
        const expected = player.scoresByLeague[slug];
        const actual = Scoring.computePlayerLeagueScore(player, leagueInfo.rules);
        assert.equal(actual.games, expected.games);
        assert.ok(
          Math.abs(actual.total - expected.total) <= 0.02,
          `${player.name} (${slug}) total mismatch: js=${actual.total} vs py=${expected.total}`
        );
        assert.ok(
          Math.abs(actual.ppg - expected.ppg) <= 0.02,
          `${player.name} (${slug}) ppg mismatch: js=${actual.ppg} vs py=${expected.ppg}`
        );
        assert.ok(
          Math.abs((actual.p25 ?? 0) - (expected.p25 ?? 0)) <= 0.02,
          `${player.name} (${slug}) p25 mismatch: js=${actual.p25} vs py=${expected.p25}`
        );
        assert.ok(
          Math.abs((actual.p50 ?? 0) - (expected.p50 ?? 0)) <= 0.02,
          `${player.name} (${slug}) p50 mismatch: js=${actual.p50} vs py=${expected.p50}`
        );
        assert.ok(
          Math.abs((actual.p90 ?? 0) - (expected.p90 ?? 0)) <= 0.02,
          `${player.name} (${slug}) p90 mismatch: js=${actual.p90} vs py=${expected.p90}`
        );
      }
    }
  }
  assert.equal(checkedPlayers, indexDoc.roster.length);
});

test('recomputeDynamicRatings shifts ranks/tiers live when league scoring rules change', () => {
  const players = [
    {
      id: 'P_PASS_HEAVY',
      rawPosition: 'WR',
      weekly: Array.from({ length: 10 }, () => ({
        counts: { receptions: 8, rec_yards: 60 },
      })),
    },
    {
      id: 'P_YARD_HEAVY',
      rawPosition: 'WR',
      weekly: Array.from({ length: 10 }, () => ({
        counts: { receptions: 3, rec_yards: 100 },
      })),
    },
  ];

  const fullPpr = Scoring.recomputeDynamicRatings(players, {
    'Reception (PPR)': 1.0,
    'Rec Yds': 0.1,
  });
  // Full PPR: 8+6=14 vs 3+10=13 -> P_PASS_HEAVY leads
  assert.equal(fullPpr.P_PASS_HEAVY.score.p90, 14);
  assert.equal(fullPpr.P_YARD_HEAVY.score.p90, 13);
  assert.equal(fullPpr.P_PASS_HEAVY.fantasy_p90.rank, 1);
  assert.equal(fullPpr.P_PASS_HEAVY.fantasy_p90.tier, 'S');

  const noPpr = Scoring.recomputeDynamicRatings(players, {
    'Reception (PPR)': 0.0,
    'Rec Yds': 0.1,
  });
  // 0 PPR: 6 vs 10 -> P_YARD_HEAVY leads
  assert.equal(noPpr.P_YARD_HEAVY.score.p90, 10);
  assert.equal(noPpr.P_PASS_HEAVY.score.p90, 6);
  assert.equal(noPpr.P_YARD_HEAVY.fantasy_p90.rank, 1);
});

test('matchesSubPositionFilter handles both 8-pos pools and salarycap sub-positions', () => {
  const dt = { pos: 'DL', rawPos: 'NT' };
  const de = { pos: 'DL', rawPos: 'DE' };
  const edge = { pos: 'DL', rawPos: 'EDGE' };
  const lb = { pos: 'LB', rawPos: 'ILB' };
  const safety = { pos: 'DB', rawPos: 'FS' };
  const cb = { pos: 'DB', rawPos: 'CB' };

  assert.equal(Scoring.matchesSubPositionFilter(dt, 'DL', 'DT'), true);
  assert.equal(Scoring.matchesSubPositionFilter(de, 'DL', 'DT'), false);
  assert.equal(Scoring.matchesSubPositionFilter(de, 'ALL', 'DE'), true);
  assert.equal(Scoring.matchesSubPositionFilter(edge, 'DL', 'DE'), true);
  assert.equal(Scoring.matchesSubPositionFilter(edge, 'ALL', 'DE'), true);
  assert.equal(Scoring.matchesSubPositionFilter(edge, 'ALL', 'LB'), false);
  assert.equal(Scoring.matchesSubPositionFilter(lb, 'LB', 'LB'), true);
  assert.equal(Scoring.matchesSubPositionFilter(safety, 'DB', 'S'), true);
  assert.equal(Scoring.matchesSubPositionFilter(cb, 'DB', 'S'), false);
  assert.equal(Scoring.matchesSubPositionFilter(cb, 'DB', 'CB'), true);
});

test('dual radar SVG and K 6-card renderer handle S+, BEST, and N/A gaps cleanly', () => {
  const axes = [
    ...Array.from({ length: 8 }, (_, i) => ({
      key: `b${i}`,
      label: `基础${i}`,
      group: 'basic',
      unit: i === 5 ? 'pct' : 'num',
      minSample: 5,
      description: `基础说明${i}`,
    })),
    ...Array.from({ length: 8 }, (_, i) => ({
      key: `a${i}`,
      label: `高阶${i}`,
      group: 'advanced',
      unit: i === 0 ? 'pct' : 'num',
      minSample: 10,
      description: `高阶说明${i}`,
    })),
  ];
  const ratings = {};
  for (let i = 0; i < 8; i += 1) {
    ratings[`b${i}`] = {
      tierIndex: i === 0 ? 7 : i === 3 ? 0 : 5,
      tier: i === 0 ? 'S+' : i === 3 ? 'N/A' : 'A',
      value: 12.34,
      sample: i === 3 ? 2 : 14,
      minSample: 5,
      rank: i === 0 ? 1 : 4,
      total: 60,
      percentile: i === 0 ? 99.5 : 82,
      median: 8.5,
      isBest: i === 0,
      overBoundary: i === 0 ? 0.6 : 0,
    };
    ratings[`a${i}`] = {
      tierIndex: 6,
      tier: 'S',
      value: 0.456,
      sample: 30,
      minSample: 10,
      rank: 2,
      total: 60,
      percentile: 96,
      median: 0.3,
      isBest: false,
      overBoundary: 0,
    };
  }
  const svgHtml = Radar.renderDualRadarMarkup({ ratings }, axes);
  assert.match(svgHtml, /基础表现/);
  assert.match(svgHtml, /高阶效率/);
  assert.match(svgHtml, /S\+/);
  assert.match(svgHtml, /BEST/);
  assert.match(svgHtml, /stroke-dasharray="4 5"/);

  const kAxes = Array.from({ length: 6 }, (_, i) => ({
    key: `k${i}`,
    label: `踢球${i}`,
    group: 'card',
    unit: i < 3 ? 'pct' : 'num',
    minSample: 5,
    description: '测试',
  }));
  const kRatings = Object.fromEntries(
    kAxes.map((a, i) => [
      a.key,
      {
        tierIndex: 6,
        tier: 'S',
        value: i < 3 ? 0.91 : 12.5,
        sample: 13,
        rank: 1,
        total: 34,
        percentile: 98,
        median: 0.82,
        isBest: i === 0,
      },
    ])
  );
  const kHtml = KCards.renderKickerCardsMarkup({ ratings: kRatings }, kAxes);
  assert.match(kHtml, /91\.0%/);
  assert.match(kHtml, /★BEST/);
});

test('Atlas roster filter, weekly bar strip, and MPA HTML integration are wired cleanly', () => {
  const roster = [
    {
      id: '1',
      name: 'Joe Burrow',
      pos: 'QB',
      rawPos: 'QB',
      team: 'CIN',
      scoresByLeague: { elite: { total: 482, ppg: 37, p25: 25, p90: 59 } },
    },
    {
      id: '2',
      name: 'Nick Bosa',
      pos: 'DL',
      rawPos: 'DE',
      team: 'SF',
      scoresByLeague: { elite: { total: 190, ppg: 14, p25: 9, p90: 23 } },
    },
  ];
  assert.equal(AtlasApp.filterRoster(roster, { query: 'burrow' }).length, 1);
  assert.equal(AtlasApp.filterRoster(roster, { pos: 'DL', subPos: 'DE' }).length, 1);
  const frozenRoster = [Object.freeze({ ...roster[0] }), Object.freeze({ ...roster[1] })];
  assert.equal(AtlasApp.filterRoster(frozenRoster, { query: 'bosa' }).length, 1);
  assert.equal(AtlasApp.filterRoster(frozenRoster, { query: 'cin' }).length, 1);
  const bars = AtlasApp.renderWeeklyBarsMarkup(
    [{ week: 1, opp: 'BAL', counts: { pass_yards: 300, pass_td: 3 } }],
    { 'Pass Yds': 0.04, 'Pass TD': 4 },
    'QB'
  );
  assert.match(bars, /24\.0/);

  const mainHtml = fs.readFileSync(path.join(SITE_DIR, 'index.html'), 'utf8');
  const atlasHtml = fs.readFileSync(path.join(ATLAS_DIR, 'index.html'), 'utf8');
  assert.match(mainHtml, /href="atlas\/">球员图鉴<\/a>/);
  assert.match(atlasHtml, /src="\.\.\/entries\/atlas\.js"/);
  assert.match(atlasHtml, /CC BY 4\.0/);
  assert.match(atlasHtml, /CC BY-SA 4\.0/);
  assert.match(atlasHtml, /MIT License/);
  assert.match(atlasHtml, /class="legal-note"/);
});

test('Offense panels render interactive QB/RB/WR/TE views on real 2026 shards', () => {
  const qbShard = JSON.parse(fs.readFileSync(path.join(ATLAS_DATA, 'players-qb.json'), 'utf8'));
  const rbShard = JSON.parse(fs.readFileSync(path.join(ATLAS_DATA, 'players-rb.json'), 'utf8'));
  const wrShard = JSON.parse(fs.readFileSync(path.join(ATLAS_DATA, 'players-wr.json'), 'utf8'));
  const teShard = JSON.parse(fs.readFileSync(path.join(ATLAS_DATA, 'players-te.json'), 'utf8'));

  const qb = qbShard.players[0];
  const qbHtml = OffensePanels.renderOffensePanelMarkup(qb, { metric: 'epa' });
  assert.match(qbHtml, /15 区域传球落点热图/);
  assert.match(qbHtml, /30\+ 码/);
  assert.match(qbHtml, /假跑真传 Play Action/);
  assert.match(qbHtml, /头号接球手连线/);

  const rb = rbShard.players[0];
  const rbHtml = OffensePanels.renderOffensePanelMarkup(rb, { metric: 'ypc' });
  assert.match(rbHtml, /七方向冲球通道热图/);
  assert.match(rbHtml, /左外端 LE/);
  assert.match(rbHtml, /轻箱 ≤6 人/);
  assert.match(rbHtml, /重箱 8\+ 人/);
  assert.match(rbHtml, /门线 ≤5 码/);

  for (const rec of [wrShard.players[0], teShard.players[0]]) {
    const recHtml = OffensePanels.renderOffensePanelMarkup(rec, { metric: 'tar' });
    assert.match(recHtml, /15 区域接球目标热图/);
    assert.match(recHtml, /超预期 YAC/);
    assert.match(recHtml, /FTN 漏接率/);
    assert.match(recHtml, /pbp_participation/);
  }
});

test('Defense IDP and Kicker panels render interactive visuals and single-kick scoring on 2026 shards', () => {
  const indexDoc = JSON.parse(fs.readFileSync(path.join(ATLAS_DATA, 'atlas-index.json'), 'utf8'));
  const rules = Object.values(indexDoc.scoringByLeague)[0].rules;

  for (const pos of ['dl', 'lb', 'db']) {
    const shard = JSON.parse(fs.readFileSync(path.join(ATLAS_DATA, `players-${pos}.json`), 'utf8'));
    const idpHtml = DefenseKPanels.renderDefenseKPanelMarkup(shard.players[0]);
    assert.match(idpHtml, /IDP 出勤率与百档产出效率/);
    assert.match(idpHtml, /工资帽细类/);
    assert.match(idpHtml, /防跑 vs 防传事件分布/);
    assert.match(idpHtml, /三档关键事件合计/);
    assert.match(idpHtml, /pbp_participation/);
  }

  const kShard = JSON.parse(fs.readFileSync(path.join(ATLAS_DATA, 'players-k.json'), 'utf8'));
  const kicker = kShard.players[0];
  const kHtml = DefenseKPanels.renderDefenseKPanelMarkup(kicker, { rules });
  assert.match(kHtml, /交互球门落点图/);
  assert.match(kHtml, /data-kick-idx="0"/);
  assert.match(kHtml, /五档射程命中率/);
  assert.match(kHtml, /室内穹顶 FG/);
  assert.match(kHtml, /逐脚 FG 明细/);

  const k50Html = DefenseKPanels.renderDefenseKPanelMarkup(kicker, { band: '50_59', rules });
  assert.match(k50Html, /50–59 码/);
  assert.equal(
    DefenseKPanels.scoreSingleFgKick({ dist: 55, result: 'made' }, rules),
    rules['FG Made (50-59 yds)']
  );
  assert.equal(
    DefenseKPanels.scoreSingleFgKick({ dist: 62, result: 'made' }, rules),
    rules['FG Made (60+ yds)']
  );
  assert.equal(
    DefenseKPanels.scoreSingleFgKick({ dist: 45, result: 'missed' }, rules),
    rules['FG Missed']
  );
});

test('Atlas status banner formats season and degraded notes dynamically', () => {
  const readyHtml = AtlasApp.formatStatusBannerMarkup({
    season: 2027,
    weeksReg: [1, 2, 3, 15],
    roster: [{ id: 'a' }, { id: 'b' }],
    degradedFeatures: [],
    capabilities: {},
  });
  assert.match(readyHtml, /2027 常规赛/);
  assert.match(readyHtml, /已载入 2 名合格球员（W1–W15）/);
  assert.doesNotMatch(readyHtml, /注：/);

  const missingUpstreamHtml = AtlasApp.formatStatusBannerMarkup({
    season: 2026,
    weeksReg: [1, 14],
    roster: [{ id: 'a' }],
    degradedFeatures: ['participation_coverage_and_routes'],
    capabilities: {
      participation_coverage_and_routes: {
        status: 'degraded',
        note: 'pbp_participation 暂缺（missing_upstream），自动降级为 pbp + ftn_charting + snap_counts 联合统计',
      },
    },
  });
  assert.match(missingUpstreamHtml, /2026 Participation 上游未发布，已降级至 pbp\+ftn\+snap/);

  const missingLocalHtml = AtlasApp.formatStatusBannerMarkup({
    season: 2026,
    weeksReg: [1, 14],
    roster: [{ id: 'a' }],
    degradedFeatures: ['participation_coverage_and_routes'],
    capabilities: {
      participation_coverage_and_routes: {
        status: 'degraded',
        note: 'pbp_participation 暂缺（missing_local），自动降级为 pbp + ftn_charting + snap_counts 联合统计',
      },
    },
  });
  assert.match(missingLocalHtml, /2026 Participation 本地缓存缺失，已降级至 pbp\+ftn\+snap/);

  const customDegHtml = AtlasApp.formatStatusBannerMarkup({
    season: 2026,
    weeksReg: [1, 15],
    roster: [{ id: 'a' }],
    degradedFeatures: ['ftn_charting_tags'],
    capabilities: {
      ftn_charting_tags: {
        status: 'degraded',
        note: 'ftn_charting 暂缺（unavailable），仅隐藏 FTN 细分标签并降级展示',
      },
    },
  });
  assert.match(
    customDegHtml,
    /注：ftn_charting 暂缺（unavailable），仅隐藏 FTN 细分标签并降级展示/
  );
});

test('Atlas roster scoring never borrows another league and keeps missing last', () => {
  const roster = [
    {
      id: 'a',
      name: 'Alpha',
      scoresByLeague: {
        elite: { total: 123.45 },
        rookie: { total: 50 },
        salarycap: { total: 0 },
      },
    },
    {
      id: 'b',
      name: 'Bravo',
      scoresByLeague: { elite: { total: 123.45 }, salarycap: { total: -3 } },
    },
    {
      id: 'c',
      name: 'Charlie',
      scoresByLeague: { elite: { total: 123.45 }, rookie: { total: -2 } },
    },
  ];
  assert.deepEqual(
    AtlasApp.sortRoster(roster, 'rookie', 'total', {}).map((x) => x.id),
    ['a', 'c', 'b']
  );
  assert.deepEqual(
    AtlasApp.sortRoster(roster, 'salarycap', 'total', {}).map((x) => x.id),
    ['a', 'b', 'c']
  );
});

test('Atlas weekly bars hide scoring when rules are unavailable', () => {
  const html = AtlasApp.renderWeeklyBarsMarkup(
    [{ week: 1, opp: 'BAL', counts: { pass_yards: 300, pass_td: 3 } }],
    {},
    'QB'
  );
  assert.doesNotMatch(html, /0\.0/);
  assert.match(html, /暂不可用/);
});

test('Atlas sorting keeps missing last in both directions and never uses snapshot in dynamic-only mode', () => {
  const roster = [
    { id: 'zero', name: 'Zero', scoresByLeague: { rookie: { total: 0 } } },
    { id: 'neg', name: 'Neg', scoresByLeague: { rookie: { total: -4 } } },
    { id: 'miss', name: 'Miss', scoresByLeague: { rookie: { total: null } } },
    { id: 'bad', name: 'Bad', scoresByLeague: { rookie: { total: Number.NaN } } },
    { id: 'empty', name: 'Empty', scoresByLeague: {} },
  ];
  const desc = AtlasApp.sortRoster(roster, 'rookie', 'total', {}).map((x) => x.id);
  assert.deepEqual(desc, ['zero', 'neg', 'bad', 'empty', 'miss']);
  const asc = AtlasApp.sortRoster(roster, 'rookie', 'total', {}, { direction: 'asc' }).map(
    (x) => x.id
  );
  assert.deepEqual(asc, ['neg', 'zero', 'bad', 'empty', 'miss']);
  const dynamicOnly = AtlasApp.sortRoster(
    roster,
    'rookie',
    'total',
    { zero: { score: { total: 5 } }, neg: { score: { total: -1 } } },
    { allowSnapshot: false }
  ).map((x) => x.id);
  assert.deepEqual(dynamicOnly, ['zero', 'neg', 'bad', 'empty', 'miss']);
});
