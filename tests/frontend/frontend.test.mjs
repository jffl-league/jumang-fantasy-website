import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import crypto from 'node:crypto';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '../..');
const SITE_DIR = path.join(REPO_ROOT, 'preview-fusion');
const DATA_DIR = path.join(SITE_DIR, 'data');

const SeatStatus = require('../../preview-fusion/seat-status.js');
const Weekly = require('../../preview-fusion/weekly-report.js');
const Fusion = require('../../preview-fusion/fusion.js');
const DualSync = require('../../preview-fusion/dual-sync.js');
const MatchCard = require('../../preview-fusion/match-card.js');
const ConsolationLadder = require('../../preview-fusion/consolation-ladder.js');
const Playoffs = require('../../preview-fusion/playoffs.js');
const LeagueRegistry = require('../../preview-fusion/league-registry.js');
const Pwa = require('../../preview-fusion/pwa.js');
const Utils = require('../../preview-fusion/shared/utils.js');
const SiteNav = require('../../preview-fusion/shared/site-nav.js');
globalThis.JFFLUtils = Utils;
const Standings = require('../../preview-fusion/standings.js');
globalThis.JFFLStandings = Standings;
const MatchDetail = require('../../preview-fusion/match-detail.js');
require('../../preview-fusion/pbp-chart.js');
const PbpChart = globalThis.JFFLPbpChart;

const stamp = (v) => String(v || '');

test('seat-status classifies clinched, relegation, eliminated, odds tiers, and unavailable', () => {
  assert.equal(
    SeatStatus.classify({ rank: 1, qualification: { divisionClinched: true } }).tone,
    'champion'
  );
  assert.equal(
    SeatStatus.classify({ rank: 5, qualification: { playoffClinched: true } }).tone,
    'clinched'
  );

  const relProg = SeatStatus.classify(
    { rank: 14, qualification: { eliminated: true }, playoffOdds: 0 },
    { regularSeasonComplete: false }
  );
  assert.equal(relProg.label, '暂列保级区');
  assert.equal(relProg.tone, 'relegation');

  const relFinal = SeatStatus.classify(
    { rank: 14, qualification: { eliminated: true }, playoffOdds: 0 },
    { regularSeasonComplete: true }
  );
  assert.equal(relFinal.label, '进入保级赛');

  const bubble = SeatStatus.classify(
    { rank: 12, qualification: {}, playoffOdds: 0.05 },
    { regularSeasonComplete: false }
  );
  assert.equal(bubble.label, '保级线边缘');

  assert.equal(
    SeatStatus.classify({ rank: 10, qualification: { eliminated: true }, playoffOdds: 0 }).tone,
    'eliminated'
  );
  assert.equal(SeatStatus.classify({ rank: 2, playoffOdds: 0.97 }).tone, 'secure');
  assert.equal(SeatStatus.classify({ rank: 4, playoffOdds: 0.85 }).tone, 'favorite');
  assert.equal(SeatStatus.classify({ rank: 7, playoffOdds: 0.55 }).tone, 'battle');
  assert.equal(SeatStatus.classify({ rank: 9, playoffOdds: 0.2 }).tone, 'chase');
  assert.equal(SeatStatus.classify({ rank: 11, playoffOdds: 0.05 }).tone, 'longshot');
  assert.equal(SeatStatus.classify({ rank: 6, playoffOdds: null }).tone, 'neutral');
});

test('weekly-report inline sanitizes scripts/urls and renders markdown tables', () => {
  const html = Weekly.inline(
    '**Star** `QB` <script>alert(1)</script> ![bf](assets/teams/10.jpg) ![bad](javascript:alert(1)) ![cred](https://u:p@example.com/a.png) <span style="color: #4ade80">+5.0</span>'
  );
  assert.match(html, /<strong>Star<\/strong>/);
  assert.match(html, /<code>QB<\/code>/);
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  assert.match(html, /src="assets\/teams\/10\.jpg"/);
  assert.doesNotMatch(html, /<img[^>]*javascript:/);
  assert.doesNotMatch(html, /u:p@example\.com/);
  assert.match(html, /class="weekly-positive"/);

  const md = [
    '<!-- POSTER_CUT_OFF -->',
    '## 3. 红黑榜',
    '| 排名 | 球员 |',
    '| :--- | :--- |',
    '| #1 | **Player A** |',
    '> 备注',
    '---',
  ].join('\n');
  const rendered = Weekly.render(md);
  assert.doesNotMatch(rendered, /POSTER_CUT_OFF/);
  assert.match(rendered, /<h3>红黑榜<\/h3>/);
  assert.match(rendered, /<table><thead><tr><th scope="col">排名<\/th>/);
  assert.match(rendered, /<blockquote>备注<\/blockquote>/);
  assert.match(rendered, /<hr>/);

  assert.ok(
    Weekly.valid(
      {
        season: 2026,
        week: 14,
        markdown: '# ok',
        source: 'sync',
        sourceAsOf: '2026-12-11T00:00:00Z',
        computedAt: '2026-12-11T00:00:00Z',
      },
      2026,
      14
    )
  );
  assert.equal(Weekly.valid({ season: 2026, week: 13 }, 2026, 14), false);
});

test('fusion safeCurve validates curve invariants and preserves raw points', () => {
  const validCurve = {
    computedAt: '2026-12-11T07:00:00Z',
    source: 'pbp_export',
    checkpoint: 'B',
    points: [
      { t: 0, homeScore: 0, awayScore: 0, homeProb: 0.5, awayProb: 0.5, isKeyPlay: false },
      { t: 0.25, homeScore: 7, awayScore: 3, homeProb: 0.65, awayProb: 0.35, isKeyPlay: true },
    ],
    windows: [
      {
        label: 'TNF',
        x0: 0,
        x1: 0.25,
        awayScore: 3,
        homeScore: 7,
        awayStarters: 1,
        homeStarters: 2,
        pending: false,
        live: false,
      },
    ],
  };

  const checked = Fusion.safeCurve(validCurve);
  assert.ok(checked);
  assert.equal(checked.points, validCurve.points);
  assert.equal(checked.windows.length, 1);

  // Probabilities not summing to 1 -> rejected
  assert.equal(
    Fusion.safeCurve({
      ...validCurve,
      points: [
        { t: 0, homeScore: 0, awayScore: 0, homeProb: 0.7, awayProb: 0.7, isKeyPlay: false },
        validCurve.points[1],
      ],
    }),
    null
  );

  // Invalid windows stripped without discarding valid points
  const stripped = Fusion.safeCurve({
    ...validCurve,
    windows: [{ label: 'bad', x0: 0.5, x1: 0.2 }],
  });
  assert.ok(stripped);
  assert.equal('windows' in stripped, false);

  const badge = Fusion.advancement(
    {
      rank: 14,
      advancement: {
        tier: 4,
        label: '季后赛区',
        probability: 0.82,
        computedAt: '2026-12-11T07:00:00Z',
        source: 'model',
      },
    },
    stamp
  );
  assert.match(badge, /季后赛区/);
  assert.match(badge, /暂列保级区/);
  assert.equal(Fusion.advancement({ rank: 1, advancement: { tier: 99 } }, stamp), '');
});

test('dual-sync exposes 6-checkpoint schedule and computes curve ages', () => {
  assert.equal(DualSync.schedule.length, 6);
  assert.deepEqual(
    DualSync.schedule.map((r) => r[0]),
    ['A', 'B', 'C', 'D', 'E', 'F']
  );

  const ageSummary = DualSync.ages({
    matchups: [
      {
        pbpCurve: {
          computedAt: '2026-12-11T06:00:00.000Z',
          source: 'pbp',
          checkpoint: 'B',
          points: [
            { t: 0, homeScore: 0, awayScore: 0, homeProb: 0.5, awayProb: 0.5, isKeyPlay: false },
            { t: 0.2, homeScore: 10, awayScore: 4, homeProb: 0.6, awayProb: 0.4, isKeyPlay: false },
          ],
        },
      },
      {
        pbpCurve: {
          computedAt: '2026-12-11T08:00:00.000Z',
          source: 'pbp',
          checkpoint: 'C',
          points: [
            { t: 0, homeScore: 0, awayScore: 0, homeProb: 0.5, awayProb: 0.5, isKeyPlay: false },
            {
              t: 0.4,
              homeScore: 12,
              awayScore: 14,
              homeProb: 0.45,
              awayProb: 0.55,
              isKeyPlay: true,
            },
          ],
        },
      },
    ],
  });
  assert.equal(ageSummary.count, 2);
  assert.equal(ageSummary.oldest, '2026-12-11T06:00:00.000Z');
  assert.equal(ageSummary.newest, '2026-12-11T08:00:00.000Z');
  assert.deepEqual(ageSummary.checkpoints, ['B', 'C']);
});

test('pbp-chart legacy.render generates SVG and placeholder renders safely', () => {
  assert.match(PbpChart.placeholder(), /等待比赛与数据同步/);
  assert.equal(PbpChart.legacy.render({ id: 105, pbpCurve: null }, stamp), '');

  const svgHtml = PbpChart.legacy.render(
    {
      id: 105,
      pbpCurve: {
        source: 'pbp_export',
        computedAt: '2026-12-11T07:00:00Z',
        checkpoint: 'B',
        windows: [
          {
            label: 'TNF',
            x0: 0,
            x1: 0.25,
            awayScore: 10,
            homeScore: 14,
            awayStarters: 1,
            homeStarters: 2,
            pending: false,
            live: false,
          },
        ],
        points: [
          { t: 0, homeScore: 0, awayScore: 0, homeProb: 0.5, awayProb: 0.5, isKeyPlay: false },
          { t: 0.25, homeScore: 14, awayScore: 10, homeProb: 0.6, awayProb: 0.4, isKeyPlay: true },
        ],
        keyPlays: [
          {
            seq: 1,
            t: 0.25,
            awayProb: 0.4,
            deltaAwayProb: -0.1,
            points: 6.0,
            window: 'TNF',
            label: 'TD',
            nflGame: 'DAL @ DET',
            beneficiary: 'home',
            mvp: true,
          },
        ],
      },
    },
    stamp
  );
  assert.match(svgHtml, /<svg viewBox="0 0 1120 282"/);
  assert.match(svgHtml, /TNF \(1v2\)/);
  assert.match(svgHtml, /DAL @ DET/);
});

test('repository data snapshot and manifest integrity regression check', () => {
  const league = JSON.parse(fs.readFileSync(path.join(DATA_DIR, 'league.json'), 'utf8'));
  const manifest = JSON.parse(fs.readFileSync(path.join(DATA_DIR, 'pbp-manifest.json'), 'utf8'));
  const snapBytes = fs.readFileSync(path.join(DATA_DIR, 'pbp-snapshot.json'));
  const snapSha = crypto.createHash('sha256').update(snapBytes).digest('hex');
  const report = JSON.parse(fs.readFileSync(path.join(DATA_DIR, 'friend-report.json'), 'utf8'));

  assert.equal(league.teams.length, 16);
  const isPlayoffs = league.matchups.some(
    (m) => m?.playoffTierType && m.playoffTierType !== 'NONE'
  );
  if (isPlayoffs) {
    assert.ok(league.matchups.length >= 1 && league.matchups.length <= league.teams.length);
  } else {
    assert.equal(league.matchups.length, league.teams.length / 2);
  }
  assert.equal(manifest.snapshotSha256, snapSha);
  assert.ok(Weekly.valid(report, report.season, report.week));
});

test('legacy workbuddy analytics script and unused html-to-image asset are removed', () => {
  const indexHtml = fs.readFileSync(path.join(SITE_DIR, 'index.html'), 'utf8');
  assert.doesNotMatch(indexHtml, /workbuddy-analytics/);
  assert.equal(fs.existsSync(path.join(SITE_DIR, 'assets', 'html-to-image.js')), false);
});

test('pbp-chart resolveBands prefers pbpCurve.windows and falls back to winTrend.windows', () => {
  const curveWindows = [
    {
      label: '周四夜赛',
      x0: 0.025,
      x1: 0.25,
      awayScore: 23.94,
      homeScore: 15.64,
      awayStarters: 2,
      homeStarters: 1,
      pending: false,
      live: false,
    },
    {
      label: '周一夜赛',
      x0: 0.75,
      x1: 1.0,
      awayScore: 23.94,
      homeScore: 15.64,
      awayStarters: 1,
      homeStarters: 2,
      pending: true,
      live: false,
    },
  ];
  const curveChecked = Fusion.safeCurve({
    computedAt: '2026-12-11T07:00:00Z',
    source: 'nflverse-ffl-fit-v1',
    points: [
      { t: 0, homeScore: 0, awayScore: 0, homeProb: 0.5, awayProb: 0.5, isKeyPlay: false },
      {
        t: 0.25,
        homeScore: 15.64,
        awayScore: 23.94,
        homeProb: 0.4,
        awayProb: 0.6,
        isKeyPlay: false,
      },
    ],
    windows: curveWindows,
  });
  assert.ok(curveChecked);
  assert.equal(curveChecked.windows.length, 2);

  const preferred = PbpChart.resolveBands(
    {
      winTrend: { windows: [{ label: '旧窗口', games: ['g1'], completed: true }] },
    },
    { windows: curveWindows }
  );
  assert.equal(preferred.length, 2);
  assert.deepEqual(preferred[0], {
    label: '周四夜赛',
    x0: 0.025,
    x1: 0.25,
    completed: true,
    live: false,
    awayStarters: 2,
    homeStarters: 1,
  });
  assert.equal(preferred[1].completed, false);

  const fallback = PbpChart.resolveBands(
    {
      winTrend: {
        windows: [
          { label: '周四夜赛', games: ['g1'], completed: true },
          { label: '周日早场', games: ['g2', 'g3'], completed: false },
        ],
      },
    },
    {}
  );
  assert.equal(fallback.length, 2);
  assert.equal(fallback[0].label, '周四夜赛');
  assert.equal(fallback[0].completed, true);
  assert.equal(fallback[1].x1, 1);

  assert.deepEqual(PbpChart.resolveBands({}, {}), []);
});

test('dual-sync summarizeHealth and renderHealth format healthy, failed, and invalid status', () => {
  assert.equal(DualSync.summarizeHealth(null), null);
  assert.equal(DualSync.summarizeHealth({ schemaVersion: 2 }), null);
  assert.equal(DualSync.renderHealth(null, stamp), '');

  const okSummary = DualSync.summarizeHealth({
    schemaVersion: 1,
    updatedAt: '2026-12-15T13:37:00+08:00',
    lastSuccessAt: '2026-12-15T13:37:00+08:00',
    latest: {
      trigger: 'schedule',
      startedAt: '2026-12-15T13:37:00+08:00',
      finishedAt: '2026-12-15T13:39:10+08:00',
      durationSec: 130.4,
      status: 'SYNCED',
      exitCode: 0,
      checkpoint: 'E',
      scheduleDriftMin: 7.0,
    },
  });
  assert.ok(okSummary);
  assert.equal(okSummary.ok, true);
  assert.equal(okSummary.triggerLabel, '定时');
  assert.equal(okSummary.checkpoint, 'E');
  assert.equal(okSummary.history.length, 1);

  const okHtml = DualSync.renderHealth(
    {
      schemaVersion: 1,
      lastSuccessAt: '2026-12-15T13:37:00+08:00',
      latest: {
        trigger: 'schedule',
        finishedAt: '2026-12-15T13:39:10+08:00',
        durationSec: 130.4,
        status: 'SYNCED',
        exitCode: 0,
        checkpoint: 'E',
        scheduleDriftMin: 7.0,
      },
    },
    stamp
  );
  assert.match(okHtml, /sync-health-dot is-ok/);
  assert.match(okHtml, /云端同步正常 · 检查点 E/);
  assert.match(okHtml, /已同步/);

  const errHtml = DualSync.renderHealth(
    {
      schemaVersion: 1,
      lastSuccessAt: '2026-12-14T13:00:00+08:00',
      latest: {
        trigger: 'workflow_dispatch',
        finishedAt: '2026-12-15T14:00:00+08:00',
        durationSec: 12.0,
        status: 'FETCH_FAILED',
        exitCode: 4,
        checkpoint: 'E',
        failedStage: 'fetch',
      },
    },
    stamp
  );
  assert.match(errHtml, /sync-health-dot is-err/);
  assert.match(errHtml, /最近同步异常/);
  assert.match(errHtml, /失败阶段 fetch/);
});

test('match-card renders BYE playoff matchups and tier labels safely', () => {
  const teamsById = new Map([
    [1, { id: 1, name: '头号种子', abbrev: 'T1', logo: '', managers: [{ name: 'Owner' }] }],
    [8, { id: 8, name: '保级队A', abbrev: 'T8', logo: '', managers: [{ name: 'A' }] }],
    [9, { id: 9, name: '保级队B', abbrev: 'T9', logo: '', managers: [{ name: 'B' }] }],
  ]);
  const ctx = {
    byId: (id) => teamsById.get(id),
    avatar: (_u, n) => `<span>${n.slice(0, 1)}</span>`,
    manager: (t) => t.managers.map((m) => m.name).join('/'),
    nickname: () => '',
    week: 15,
    stamp,
  };

  const byeHtml = MatchCard.render(
    {
      id: 201,
      winner: 'UNDECIDED',
      status: 'progress',
      playoffTierType: 'WINNERS_BRACKET',
      sides: {
        home: { teamId: 1, points: 0, projected: 240, projectionChange: { delta: null } },
        away: null,
      },
    },
    ctx
  );
  assert.match(byeHtml, /W15 · 季后赛/);
  assert.match(byeHtml, /轮空晋级/);
  assert.doesNotMatch(byeHtml, /等待 ESPN 胜率数据/);

  const loserHtml = MatchCard.render(
    {
      id: 205,
      winner: 'UNDECIDED',
      status: 'progress',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: {
        home: { teamId: 8, points: 10, projected: 180, projectionChange: { delta: null } },
        away: { teamId: 9, points: 12, projected: 175, projectionChange: { delta: null } },
      },
    },
    ctx
  );
  assert.match(loserHtml, /W15 · 保级赛/);

  const pregameHtml = MatchCard.render(
    {
      id: 116,
      winner: 'UNDECIDED',
      status: 'progress',
      playoffTierType: 'WINNERS_BRACKET',
      sides: {
        home: {
          teamId: 1,
          points: 41.14,
          projected: 272.07,
          projectionChange: { delta: 11.73, previous: 260.34, baselineAt: null },
        },
        away: {
          teamId: 8,
          points: 49.05,
          projected: 261.64,
          projectionChange: { delta: 3.36, previous: 258.28, baselineAt: null },
        },
      },
    },
    ctx
  );
  assert.match(pregameHtml, /对比本周赛前预计 258\.28/);
  assert.match(pregameHtml, /▲ \+3\.36/);

  const finalHtml = MatchCard.render(
    {
      id: 117,
      winner: 'HOME',
      status: 'final',
      playoffTierType: 'WINNERS_BRACKET',
      sides: {
        home: { teamId: 1, points: 225.554, projected: 215.0, projectionChange: { delta: 10.55 } },
        away: { teamId: 8, points: 210.446, projected: 220.0, projectionChange: { delta: -9.55 } },
      },
    },
    ctx
  );
  // 225.55 - 210.45 = 15.10 (not 225.554 - 210.446 = 15.108 -> 15.11)
  assert.match(finalHtml, /分差 15\.10/);
});

test('standingsRow computes PF - PA net diff from displayed tenths', () => {
  const prevSeat = globalThis.JFFLSeatStatus;
  const prevFusion = globalThis.JFFLFusion;
  globalThis.JFFLSeatStatus = SeatStatus;
  globalThis.JFFLFusion = Fusion;
  try {
    const team = {
      id: 12,
      rank: 3,
      name: 'Fatking',
      abbrev: 'fat',
      divisionId: 0,
      wins: 10,
      losses: 4,
      ties: 0,
      winRate: 10 / 14,
      pointsFor: 3557.24,
      pointsAgainst: 3328.97,
      projectedRecord: { wins: 10, losses: 4, ties: 0 },
      playoffOdds: 0.99,
      divisionTitleOdds: 0.4,
      qualification: {},
      managers: [{ name: 'Fat' }],
    };
    const html = Standings.standingsRow(team, {
      league: { divisions: [{ id: 0, name: 'Main' }], playoffs: { teamCount: 7 } },
      teams: Array.from({ length: 16 }, (_, i) => ({ id: i + 1 })),
      manager: (t) => t.managers.map((m) => m.name).join(' / '),
    });
    assert.match(html, /<strong>3557\.2<\/strong> \/ 3329\.0/);
    assert.match(html, /净胜 \+228\.2/);
  } finally {
    globalThis.JFFLSeatStatus = prevSeat;
    globalThis.JFFLFusion = prevFusion;
  }
});

test('consolation-ladder builds decoupled #8-BYE staggered bracket with exact-pair guard', () => {
  const mkTeams = (n) =>
    Array.from({ length: n }, (_, i) => ({
      id: 100 + i + 1,
      rank: i + 1,
      name: `Team ${i + 1}`,
      managers: [{ name: `M${i + 1}` }],
      logo: '',
    }));
  const teams16 = mkTeams(16);
  const baseSettings = {
    teamCount: 7,
    regularSeasonWeeks: 14,
    matchupPeriods: { 15: [15], 16: [16], 17: [17] },
    consolationMatchups: [],
  };

  assert.equal(ConsolationLadder.buildPlan(mkTeams(15), baseSettings, 13), null);
  assert.equal(ConsolationLadder.buildPlan(teams16, { ...baseSettings, teamCount: 6 }, 13), null);

  // 1) Projected mode: #8 BYE + 9v10/11v12/13v14/15v16, W16 保级半决赛 yellow (climax)
  const projected = ConsolationLadder.buildPlan(teams16, baseSettings, 13);
  assert.ok(projected);
  assert.equal(projected.projected, true);
  assert.equal(projected.pendingSync, false);
  assert.deepEqual(projected.weeks, [15, 16, 17]);
  assert.equal(projected.rounds[0][0].kind, 'bye');
  assert.equal(projected.rounds[0][0].top.team.rank, 8);
  assert.equal(projected.rounds[0][1].top.team.rank, 9);
  assert.equal(projected.rounds[0][1].bottom.team.rank, 10);
  assert.equal(projected.rounds[0][4].top.team.rank, 15);
  assert.equal(projected.rounds[0][4].bottom.team.rank, 16);
  assert.equal(projected.rounds[1][0].top.team.rank, 8);
  assert.equal(projected.rounds[1][3].tone, 'climax');
  assert.equal(projected.rounds[1][4].tone, 'relegation');
  assert.equal(projected.rounds[2][0].tone, 'bye');
  assert.equal(projected.rounds[2][3].tone, 'climax');
  assert.equal(projected.rounds[2][4].tone, 'relegation');
  const flattenRanks = (round) =>
    round.flatMap((c) => (c.bottom ? [c.top.ladderRank, c.bottom.ladderRank] : [c.top.ladderRank]));
  assert.deepEqual(flattenRanks(projected.rounds[0]), [8, 9, 10, 11, 12, 13, 14, 15, 16]);
  assert.deepEqual(flattenRanks(projected.rounds[1]), [8, 9, 10, 11, 12, 13, 14, 15, 16]);
  assert.deepEqual(flattenRanks(projected.rounds[2]), [8, 9, 10, 11, 12, 13, 14, 15, 16]);

  // 2) Anti-timing-gap hold-back: mismatched ESPN W15 (#16 BYE + 8v9/10v11/12v13/14v15) holds back cleanly
  const mismatchedW15 = {
    ...baseSettings,
    consolationMatchups: [
      {
        id: 301,
        matchupPeriod: 15,
        winner: 'HOME',
        playoffTierType: 'LOSERS_CONSOLATION_LADDER',
        sides: { home: { teamId: 108, points: 200 }, away: { teamId: 109, points: 180 } },
      },
      {
        id: 302,
        matchupPeriod: 15,
        winner: 'HOME',
        playoffTierType: 'LOSERS_CONSOLATION_LADDER',
        sides: { home: { teamId: 110, points: 210 }, away: { teamId: 111, points: 190 } },
      },
      {
        id: 303,
        matchupPeriod: 15,
        winner: 'HOME',
        playoffTierType: 'LOSERS_CONSOLATION_LADDER',
        sides: { home: { teamId: 112, points: 220 }, away: { teamId: 113, points: 170 } },
      },
      {
        id: 304,
        matchupPeriod: 15,
        winner: 'HOME',
        playoffTierType: 'LOSERS_CONSOLATION_LADDER',
        sides: { home: { teamId: 114, points: 230 }, away: { teamId: 115, points: 160 } },
      },
      {
        id: 305,
        matchupPeriod: 15,
        winner: 'HOME',
        playoffTierType: 'LOSERS_CONSOLATION_LADDER',
        sides: { home: { teamId: 116, points: 0 }, away: null },
      },
    ],
  };
  const heldW15 = ConsolationLadder.buildPlan(teams16, mismatchedW15, 15);
  assert.ok(heldW15);
  assert.equal(heldW15.projected, false);
  assert.equal(heldW15.hasLiveW15, false);
  assert.equal(heldW15.pendingSync, true);
  assert.equal(heldW15.rounds[0][0].top.team.id, 108);
  assert.equal(heldW15.rounds[0][1].top.points, null);
  assert.equal(heldW15.rounds[0][1].top.isWinner, false);
  assert.match(heldW15.rounds[0][1].note, /暂不更新/);
  assert.equal(heldW15.rounds[1][0].bottom.team, null);

  // 3) Live W15 exact-pair match with reversed home/away (#10 home vs #9 away) auto-populates W16
  const w15Matchups = [
    {
      id: 301,
      matchupPeriod: 15,
      winner: 'UNDECIDED',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 108, points: 0 }, away: null },
    },
    {
      id: 302,
      matchupPeriod: 15,
      winner: 'AWAY',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 110, points: 162.1 }, away: { teamId: 109, points: 188.4 } },
    },
    {
      id: 303,
      matchupPeriod: 15,
      winner: 'AWAY',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 111, points: 140.0 }, away: { teamId: 112, points: 175.5 } },
    },
    {
      id: 304,
      matchupPeriod: 15,
      winner: 'HOME',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 113, points: 190.25 }, away: { teamId: 114, points: 178.5 } },
    },
    {
      id: 305,
      matchupPeriod: 15,
      winner: 'HOME',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 115, points: 165.0 }, away: { teamId: 116, points: 149.2 } },
    },
  ];
  const liveW15 = ConsolationLadder.buildPlan(
    teams16,
    { ...baseSettings, consolationMatchups: w15Matchups },
    15
  );
  assert.ok(liveW15);
  assert.equal(liveW15.hasLiveW15, true);
  assert.equal(liveW15.pendingSync, false);
  // Seed #9 stays on top, #10 on bottom despite reversed ESPN home/away
  assert.equal(liveW15.rounds[0][1].top.team.id, 109);
  assert.equal(liveW15.rounds[0][1].top.points, 188.4);
  assert.equal(liveW15.rounds[0][1].top.isWinner, true);
  assert.equal(liveW15.rounds[0][1].bottom.team.id, 110);
  assert.equal(liveW15.rounds[0][1].bottom.points, 162.1);
  // W16 auto-populated from W15 outcomes
  assert.equal(liveW15.rounds[1][0].top.team.id, 108);
  assert.equal(liveW15.rounds[1][0].bottom.team.id, 109);
  assert.equal(liveW15.rounds[1][1].top.team.id, 110);
  assert.equal(liveW15.rounds[1][1].bottom.team.id, 112);
  assert.equal(liveW15.rounds[1][2].top.team.id, 111);
  assert.equal(liveW15.rounds[1][2].bottom.team.id, 113);
  assert.equal(liveW15.rounds[1][3].top.team.id, 114);
  assert.equal(liveW15.rounds[1][3].bottom.team.id, 115);
  assert.equal(liveW15.rounds[1][4].top.team.id, 116);

  // 4) At W16 before ESPN updates W16 schedule: W16 holds back scores/winners cleanly
  const heldW16 = ConsolationLadder.buildPlan(
    teams16,
    { ...baseSettings, consolationMatchups: w15Matchups },
    16
  );
  assert.equal(heldW16.pendingSync, true);
  assert.equal(heldW16.rounds[1][0].pendingSync, true);
  assert.equal(heldW16.rounds[1][0].top.points, null);
  assert.match(heldW16.rounds[1][0].note, /暂不更新/);
  assert.equal(heldW16.rounds[2][0].top.team, null);

  // 5) Full W15 + W16 + W17 exact-pair matches populate all 3 rounds cleanly
  const w16AndW17 = [
    ...w15Matchups,
    {
      id: 311,
      matchupPeriod: 16,
      winner: 'AWAY',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 108, points: 210.0 }, away: { teamId: 109, points: 225.0 } },
    },
    {
      id: 312,
      matchupPeriod: 16,
      winner: 'HOME',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 110, points: 205.0 }, away: { teamId: 112, points: 198.0 } },
    },
    {
      id: 313,
      matchupPeriod: 16,
      winner: 'AWAY',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 111, points: 185.0 }, away: { teamId: 113, points: 202.0 } },
    },
    {
      id: 314,
      matchupPeriod: 16,
      winner: 'HOME',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 114, points: 212.0 }, away: { teamId: 115, points: 195.0 } },
    },
    {
      id: 321,
      matchupPeriod: 17,
      winner: 'HOME',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 108, points: 240.0 }, away: { teamId: 110, points: 220.0 } },
    },
    {
      id: 322,
      matchupPeriod: 17,
      winner: 'AWAY',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 112, points: 201.0 }, away: { teamId: 113, points: 215.0 } },
    },
    {
      id: 323,
      matchupPeriod: 17,
      winner: 'HOME',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 111, points: 233.0 }, away: { teamId: 114, points: 218.0 } },
    },
    {
      id: 324,
      matchupPeriod: 17,
      winner: 'AWAY',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 115, points: 190.0 }, away: { teamId: 116, points: 209.0 } },
    },
  ];
  const fullLive = ConsolationLadder.buildPlan(
    teams16,
    { ...baseSettings, consolationMatchups: w16AndW17 },
    17
  );
  assert.equal(fullLive.pendingSync, false);
  assert.deepEqual(fullLive.matchedCounts, [4, 4, 4]);
  assert.equal(fullLive.rounds[2][0].top.team.id, 109);
  assert.equal(fullLive.rounds[2][1].top.team.id, 108);
  assert.equal(fullLive.rounds[2][1].top.isWinner, true);
  assert.equal(fullLive.rounds[2][3].top.team.id, 111);
  assert.equal(fullLive.rounds[2][3].top.isWinner, true);
  assert.equal(fullLive.rounds[2][4].top.team.id, 115);
  assert.equal(fullLive.rounds[2][4].bottom.team.id, 116);
  assert.equal(fullLive.rounds[2][4].bottom.isWinner, true);
  assert.deepEqual(flattenRanks(fullLive.rounds[0]), [8, 9, 10, 11, 12, 13, 14, 15, 16]);
  assert.deepEqual(flattenRanks(fullLive.rounds[1]), [8, 9, 10, 11, 12, 13, 14, 15, 16]);
  assert.deepEqual(flattenRanks(fullLive.rounds[2]), [8, 9, 10, 11, 12, 13, 14, 15, 16]);
  assert.equal(fullLive.rounds[2][0].top.ladderRank, 8);
  assert.equal(fullLive.rounds[2][1].top.ladderRank, 9);

  // 6) Align with backend tier whitelist: LOSERS_BRACKET and CONSOLATION_LADDER advance normally
  const altTierMatchups = w15Matchups.map((m, idx) =>
    idx === 1
      ? { ...m, playoffTierType: 'LOSERS_BRACKET' }
      : idx === 2
        ? { ...m, playoffTierType: 'CONSOLATION_LADDER' }
        : m
  );
  const altLive = ConsolationLadder.buildPlan(
    teams16,
    { ...baseSettings, consolationMatchups: altTierMatchups },
    15
  );
  assert.ok(altLive);
  assert.equal(altLive.hasLiveW15, true);
  assert.equal(altLive.pendingSync, false);
  assert.equal(altLive.rounds[1][0].bottom.team.id, 109);
  assert.equal(altLive.rounds[1][1].top.team.id, 110);
  assert.equal(altLive.rounds[1][1].bottom.team.id, 112);
  assert.equal(altLive.rounds[1][2].top.team.id, 111);
});

test('consolation-ladder uses dynamic W16-W18 labels for 15-week rookie regular season', () => {
  const mkTeams = (n) =>
    Array.from({ length: n }, (_, i) => ({
      id: 200 + i + 1,
      rank: i + 1,
      name: `Rookie ${i + 1}`,
      managers: [{ name: `RM${i + 1}` }],
      logo: '',
    }));
  const teams16 = mkTeams(16);
  const rookieSettings = {
    teamCount: 7,
    regularSeasonWeeks: 15,
    matchupPeriods: { 16: [16], 17: [17], 18: [18] },
    consolationMatchups: [],
  };

  const projected = ConsolationLadder.buildPlan(teams16, rookieSettings, 15);
  assert.ok(projected);
  assert.equal(projected.projected, true);
  assert.deepEqual(projected.weeks, [16, 17, 18]);
  assert.match(projected.rounds[0][0].note, /W17/);
  assert.match(projected.rounds[0][1].note, /W17/);
  assert.match(projected.rounds[1][0].note, /W18/);
  assert.match(projected.rounds[1][4].note, /W18/);
  assert.match(projected.rounds[2][0].top.placeholder, /W17/);
  assert.match(projected.rounds[2][4].top.placeholder, /W17/);
  assert.doesNotMatch(JSON.stringify(projected.rounds), /W15/);
  assert.doesNotMatch(projected.intro, /W15/);
  assert.doesNotMatch(projected.badge, /W15/);

  const w16Matchups = [
    {
      id: 401,
      matchupPeriod: 16,
      winner: 'UNDECIDED',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 208, points: 0 }, away: null },
    },
    {
      id: 402,
      matchupPeriod: 16,
      winner: 'HOME',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 209, points: 180.5 }, away: { teamId: 210, points: 160.2 } },
    },
    {
      id: 403,
      matchupPeriod: 16,
      winner: 'HOME',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 211, points: 170.0 }, away: { teamId: 212, points: 155.0 } },
    },
    {
      id: 404,
      matchupPeriod: 16,
      winner: 'HOME',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 213, points: 165.0 }, away: { teamId: 214, points: 150.0 } },
    },
    {
      id: 405,
      matchupPeriod: 16,
      winner: 'HOME',
      playoffTierType: 'LOSERS_CONSOLATION_LADDER',
      sides: { home: { teamId: 215, points: 160.0 }, away: { teamId: 216, points: 145.0 } },
    },
  ];
  const liveW16 = ConsolationLadder.buildPlan(
    teams16,
    { ...rookieSettings, consolationMatchups: w16Matchups },
    16
  );
  assert.ok(liveW16);
  assert.equal(liveW16.projected, false);
  assert.equal(liveW16.pendingSync, false);
  assert.match(liveW16.intro, /W16–W18/);
  assert.equal(liveW16.rounds[1][0].top.team.id, 208);
  assert.equal(liveW16.rounds[1][0].bottom.team.id, 209);
  assert.equal(liveW16.rounds[1][1].top.team.id, 210);
  assert.equal(liveW16.rounds[1][1].bottom.team.id, 211);

  const mismatchedW17 = ConsolationLadder.buildPlan(
    teams16,
    { ...rookieSettings, consolationMatchups: w16Matchups },
    17
  );
  assert.equal(mismatchedW17.pendingSync, true);
  assert.equal(mismatchedW17.rounds[1][0].pendingSync, true);
  assert.equal(mismatchedW17.rounds[1][0].top.points, null);
});

test('pwa install state hides when installed or standalone and handles native/iOS flows', () => {
  // Standalone detection across iOS navigator.standalone, display-mode media queries, and TWA referrer.
  assert.equal(Pwa.isStandalone({ standalone: true }), true);
  assert.equal(Pwa.isStandalone({ navigator: { standalone: true } }), true);
  assert.equal(
    Pwa.isStandalone({
      matchMedia: (q) => ({ matches: q === '(display-mode: standalone)' }),
    }),
    true
  );
  assert.equal(
    Pwa.isStandalone({
      matchMedia: (q) => ({ matches: q === '(display-mode: minimal-ui)' }),
    }),
    true
  );
  assert.equal(Pwa.isStandalone({ referrer: 'android-app://com.example.jffl' }), true);
  assert.equal(Pwa.isStandalone({ matchMedia: () => ({ matches: false }), referrer: '' }), false);

  // iOS Safari detection vs third-party iOS browsers, webviews, and desktop Safari.
  const iphoneSafariUa =
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1';
  const iphoneChromeUa =
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/131.0.6778.73 Mobile/15E148 Safari/604.1';
  const iphoneWechatUa =
    'Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 MicroMessenger/8.0.54 Safari/604.1';
  const macSafariUa =
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15';

  assert.equal(Pwa.isIosSafari({ userAgent: iphoneSafariUa, platform: 'iPhone' }), true);
  assert.equal(
    Pwa.isIosSafari({ userAgent: macSafariUa, platform: 'MacIntel', maxTouchPoints: 5 }),
    true
  );
  assert.equal(Pwa.isIosSafari({ userAgent: iphoneChromeUa, platform: 'iPhone' }), false);
  assert.equal(Pwa.isIosSafari({ userAgent: iphoneWechatUa, platform: 'iPhone' }), false);
  assert.equal(
    Pwa.isIosSafari({ userAgent: macSafariUa, platform: 'MacIntel', maxTouchPoints: 0 }),
    false
  );

  // Install button state machine: installed / standalone ALWAYS wins and hides.
  assert.deepEqual(
    Pwa.computeInstallState({
      standalone: true,
      installed: false,
      hasDeferredPrompt: true,
      iosSafari: true,
    }),
    { visible: false, mode: 'installed', label: '' }
  );
  assert.deepEqual(
    Pwa.computeInstallState({
      standalone: false,
      installed: true,
      hasDeferredPrompt: true,
      iosSafari: false,
    }),
    { visible: false, mode: 'installed', label: '' }
  );
  assert.deepEqual(
    Pwa.computeInstallState({
      standalone: false,
      installed: false,
      hasDeferredPrompt: true,
      iosSafari: false,
    }),
    { visible: true, mode: 'native', label: '安装应用' }
  );
  assert.deepEqual(
    Pwa.computeInstallState({
      standalone: false,
      installed: false,
      hasDeferredPrompt: false,
      iosSafari: true,
    }),
    { visible: true, mode: 'ios', label: '添加到主屏幕' }
  );
  assert.deepEqual(
    Pwa.computeInstallState({
      standalone: false,
      installed: false,
      hasDeferredPrompt: false,
      iosSafari: false,
    }),
    { visible: false, mode: 'unsupported', label: '' }
  );

  // Multi-browser guide target detection: desktop/iOS/Android Chrome and macOS Safari.
  const macChromeUa =
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36';
  const winChromeUa =
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36';
  const winEdgeUa =
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0';
  const androidChromeUa =
    'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.6778.135 Mobile Safari/537.36';
  const androidEdgeUa =
    'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.6778.135 Mobile Safari/537.36 EdgA/131.0.2903.77';
  const androidWebViewUa =
    'Mozilla/5.0 (Linux; Android 14; Pixel 8 Build/AP2A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/131.0.6778.135 Mobile Safari/537.36';
  const desktopFirefoxUa =
    'Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:133.0) Gecko/20100101 Firefox/133.0';

  assert.equal(
    Pwa.detectGuideTarget({ userAgent: iphoneSafariUa, platform: 'iPhone' }),
    'ios-safari'
  );
  assert.equal(
    Pwa.detectGuideTarget({ userAgent: macSafariUa, platform: 'MacIntel', maxTouchPoints: 5 }),
    'ios-safari'
  );
  assert.equal(
    Pwa.detectGuideTarget({ userAgent: iphoneChromeUa, platform: 'iPhone' }),
    'ios-chrome'
  );
  assert.equal(
    Pwa.detectGuideTarget({ userAgent: macSafariUa, platform: 'MacIntel', maxTouchPoints: 0 }),
    'macos-safari'
  );
  assert.equal(
    Pwa.detectGuideTarget({ userAgent: macChromeUa, platform: 'MacIntel', maxTouchPoints: 0 }),
    'desktop-chrome'
  );
  assert.equal(
    Pwa.detectGuideTarget({ userAgent: winChromeUa, platform: 'Win32' }),
    'desktop-chrome'
  );
  assert.equal(
    Pwa.detectGuideTarget({ userAgent: winEdgeUa, platform: 'Win32' }),
    'desktop-chrome'
  );
  assert.equal(
    Pwa.detectGuideTarget({ userAgent: androidChromeUa, platform: 'Linux armv8l' }),
    'android-chrome'
  );
  assert.equal(
    Pwa.detectGuideTarget({ userAgent: androidEdgeUa, platform: 'Linux armv8l' }),
    'android-chrome'
  );
  assert.equal(Pwa.detectGuideTarget({ userAgent: iphoneWechatUa, platform: 'iPhone' }), null);
  assert.equal(
    Pwa.detectGuideTarget({ userAgent: androidWebViewUa, platform: 'Linux armv8l' }),
    null
  );
  assert.equal(Pwa.detectGuideTarget({ userAgent: desktopFirefoxUa, platform: 'MacIntel' }), null);

  // Standalone/installed always hides even with guideTarget; deferredPrompt always prefers native mode.
  assert.deepEqual(
    Pwa.computeInstallState({
      standalone: true,
      installed: false,
      hasDeferredPrompt: true,
      guideTarget: 'desktop-chrome',
    }),
    { visible: false, mode: 'installed', label: '' }
  );
  assert.deepEqual(
    Pwa.computeInstallState({
      standalone: false,
      installed: false,
      hasDeferredPrompt: true,
      guideTarget: 'desktop-chrome',
    }),
    { visible: true, mode: 'native', label: '安装应用' }
  );
  assert.deepEqual(Pwa.computeInstallState({ guideTarget: 'ios-chrome' }), {
    visible: true,
    mode: 'ios-chrome',
    label: '添加到主屏幕',
  });
  assert.deepEqual(Pwa.computeInstallState({ guideTarget: 'macos-safari' }), {
    visible: true,
    mode: 'macos-safari',
    label: '添加到程序坞',
  });
  assert.deepEqual(Pwa.computeInstallState({ guideTarget: 'android-chrome' }), {
    visible: true,
    mode: 'android-chrome',
    label: '安装应用',
  });
  assert.deepEqual(Pwa.computeInstallState({ guideTarget: 'desktop-chrome' }), {
    visible: true,
    mode: 'desktop-chrome',
    label: '安装应用',
  });

  // Install guide copy completeness across all supported guide modes.
  for (const mode of ['ios', 'ios-chrome', 'macos-safari', 'android-chrome', 'desktop-chrome']) {
    const guide = Pwa.getInstallGuide(mode);
    assert.ok(
      guide && guide.title && guide.intro && guide.note,
      `missing guide fields for ${mode}`
    );
    assert.ok(Array.isArray(guide.steps) && guide.steps.length >= 2, `missing steps for ${mode}`);
  }
  assert.equal(Pwa.getInstallGuide('native'), null);
  assert.equal(Pwa.getInstallGuide('unsupported'), null);
});

test('site icons, manifest, sw.js, and index.html PWA entry are wired and intact', () => {
  const html = fs.readFileSync(path.join(SITE_DIR, 'index.html'), 'utf8');
  const manifest = JSON.parse(fs.readFileSync(path.join(SITE_DIR, 'manifest.json'), 'utf8'));
  const swSource = fs.readFileSync(path.join(SITE_DIR, 'sw.js'), 'utf8');

  assert.equal(manifest.display, 'standalone');
  assert.equal(manifest.start_url, './');
  assert.ok(Array.isArray(manifest.icons) && manifest.icons.length >= 3);
  for (const icon of manifest.icons) {
    assert.ok(fs.existsSync(path.join(SITE_DIR, icon.src)), `missing manifest icon: ${icon.src}`);
  }

  const icoHeader = fs.readFileSync(path.join(SITE_DIR, 'favicon.ico')).subarray(0, 4);
  assert.deepEqual([...icoHeader], [0x00, 0x00, 0x01, 0x00]);
  assert.ok(fs.existsSync(path.join(SITE_DIR, 'assets/icons/favicon-32x32.png')));
  assert.ok(fs.existsSync(path.join(SITE_DIR, 'assets/icons/apple-touch-icon.png')));

  assert.match(html, /<link rel="manifest" href="manifest\.json">/);
  assert.match(html, /<link rel="icon" href="favicon\.ico"/);
  assert.match(
    html,
    /<link rel="apple-touch-icon"[^>]+href="assets\/icons\/apple-touch-icon\.png"/
  );
  assert.match(html, /<script\b[^>]*type="module"[^>]*src="\.\/entries\/main\.js"[^>]*><\/script>/);
  const entrySource = fs.readFileSync(path.join(SITE_DIR, 'entries/main.js'), 'utf8');
  assert.match(entrySource, /['"]\.\.\/pwa\.js['"]/);
  assert.match(html, /id="pwa-ios-dialog"/);
  const headHtml = html.split('</head>')[0];
  assert.match(headHtml, /beforeinstallprompt/);
  assert.match(headHtml, /__jfflDeferredPrompt/);

  const actionsMatch = html.match(/<div class="fusion-version-actions">([\s\S]*?)<\/div>/);
  assert.ok(actionsMatch, 'missing .fusion-version-actions container');
  const installIdx = actionsMatch[1].indexOf('id="pwa-install"');
  const skinIdx = actionsMatch[1].indexOf('id="skin-toggle"');
  assert.ok(
    installIdx >= 0 && skinIdx >= 0 && installIdx < skinIdx,
    'pwa-install must be left of skin-toggle'
  );
  assert.match(actionsMatch[1], /id="pwa-install"[^>]*\bhidden\b/);

  assert.match(swSource, /cacheFirst/);
  assert.match(swSource, /\/bundles\//);
  assert.match(swSource, /\/atlas\/data\//);
  assert.match(swSource, /networkFirst/);
  assert.match(swSource, /\.pdf/);
});

test('openMatch renders detail-score and detail-rosters with away on left and home on right', () => {
  const detailSource = fs.readFileSync(path.join(SITE_DIR, 'match-detail.js'), 'utf8');
  const openMatchBlock = detailSource.match(/function openMatch\(id\) \{[\s\S]*?\n\s*\}/);
  assert.ok(openMatchBlock, 'missing openMatch(id) in match-detail.js');
  const body = openMatchBlock[0];

  const awayScoreIdx = body.indexOf('side(m.sides.away)');
  const homeScoreIdx = body.indexOf('side(m.sides.home)');
  assert.ok(
    awayScoreIdx >= 0 && homeScoreIdx > awayScoreIdx,
    'detail-score must render away team on the left and home team on the right'
  );

  const awayRosterIdx = body.indexOf('roster(a)');
  const homeRosterIdx = body.indexOf('roster(h)');
  assert.ok(
    awayRosterIdx >= 0 && homeRosterIdx > awayRosterIdx,
    'detail-rosters must render away roster on the left and home roster on the right'
  );
});

test('seat-status respects relegation toggle, single-division copy, and custom thresholds', () => {
  const noRel = SeatStatus.classify(
    { rank: 14, qualification: { eliminated: false }, playoffOdds: 0.25 },
    {
      teamCount: 16,
      playoffPlaces: 7,
      relegation: null,
      multiDivision: false,
    }
  );
  assert.equal(noRel.label, '逆袭追赶');
  assert.notEqual(noRel.tone, 'relegation');

  const singleDivLeader = SeatStatus.classify(
    { rank: 1, qualification: { divisionClinched: true } },
    { multiDivision: false, relegation: { enabled: false } }
  );
  assert.equal(singleDivLeader.label, '锁定常规赛头名');

  const customThresh = SeatStatus.classify(
    { rank: 3, qualification: {}, playoffOdds: 0.88, divisionTitleOdds: 0.5 },
    {
      multiDivision: false,
      relegation: { enabled: false },
      thresholds: { secure: 0.85 },
    }
  );
  assert.equal(customThresh.label, '席位稳固');
  assert.equal(customThresh.detail, '争夺常规赛头名');
});

test('playoffs resolveFormat handles elite, rookie single-division, and 4/6/8 team formats', () => {
  const eliteFmt = Playoffs.resolveFormat(
    {
      divisions: [{ id: 0 }, { id: 1 }, { id: 2 }, { id: 3 }],
      playoffs: { teamCount: 7, regularSeasonWeeks: 14 },
    },
    Array.from({ length: 16 }, (_, i) => ({ id: i + 1 }))
  );
  assert.equal(eliteFmt.multiDivision, true);
  assert.equal(eliteFmt.relegationEnabled, true);
  assert.equal(eliteFmt.hasSeparatePlayoffPeriods, true);
  assert.equal(eliteFmt.teamCount, 7);

  const rookieFmt = Playoffs.resolveFormat(
    {
      divisions: [{ id: 0, name: 'League Standings' }],
      playoffs: { teamCount: 7, regularSeasonWeeks: 15, hasSeparatePlayoffPeriods: false },
      rules: { divisions: 1, relegation: null, hasSeparatePlayoffPeriods: false },
    },
    Array.from({ length: 16 }, (_, i) => ({ id: i + 1 }))
  );
  assert.equal(rookieFmt.multiDivision, false);
  assert.equal(rookieFmt.relegationEnabled, false);
  assert.equal(rookieFmt.hasSeparatePlayoffPeriods, false);
  assert.equal(rookieFmt.regularSeasonWeeks, 15);

  const rookieLockedFmt = Playoffs.resolveFormat(
    {
      divisions: [{ id: 0, name: 'League Standings' }],
      playoffs: { teamCount: 7, regularSeasonWeeks: 15, hasSeparatePlayoffPeriods: true },
      rules: {
        divisions: 1,
        regularSeasonWeeks: 15,
        hasSeparatePlayoffPeriods: true,
        relegation: { enabled: true, teams: 4, relegated: 3, ladder: 'jffl-16-9' },
      },
    },
    Array.from({ length: 16 }, (_, i) => ({ id: i + 1 }))
  );
  assert.equal(rookieLockedFmt.multiDivision, false);
  assert.equal(rookieLockedFmt.hasSeparatePlayoffPeriods, true);
  assert.equal(rookieLockedFmt.regularSeasonWeeks, 15);
  assert.equal(rookieLockedFmt.relegationEnabled, true);
  assert.equal(rookieLockedFmt.ladder, 'jffl-16-9');

  const sixFmt = Playoffs.resolveFormat(
    {
      divisions: [{ id: 0 }, { id: 1 }],
      playoffs: { teamCount: 6, regularSeasonWeeks: 14 },
      rules: { divisions: 2, relegation: { enabled: false } },
    },
    Array.from({ length: 12 }, (_, i) => ({ id: i + 1 }))
  );
  assert.equal(sixFmt.teamCount, 6);
  assert.equal(sixFmt.relegationEnabled, false);

  const salaryCapFmt = Playoffs.resolveFormat(
    {
      divisions: [{ id: 0, name: 'League Standings' }],
      playoffs: {
        teamCount: 7,
        regularSeasonWeeks: 14,
        hasSeparatePlayoffPeriods: true,
        reseed: false,
      },
      rules: {
        divisions: 1,
        playoffTeams: 7,
        regularSeasonWeeks: 14,
        hasSeparatePlayoffPeriods: true,
        reseed: false,
        relegation: null,
      },
    },
    Array.from({ length: 14 }, (_, i) => ({ id: i + 1 }))
  );
  assert.equal(salaryCapFmt.multiDivision, false);
  assert.equal(salaryCapFmt.relegationEnabled, false);
  assert.equal(salaryCapFmt.hasSeparatePlayoffPeriods, true);
  assert.equal(salaryCapFmt.teamCount, 7);
  assert.equal(salaryCapFmt.regularSeasonWeeks, 14);
});

test('app.js lifts hardcoded 16-team check and split modules wire slotDuel/standings to resolveLeagueRules', () => {
  const appSource = fs.readFileSync(path.join(SITE_DIR, 'app.js'), 'utf8');
  const standingsSource = fs.readFileSync(path.join(SITE_DIR, 'standings.js'), 'utf8');
  const detailSource = fs.readFileSync(path.join(SITE_DIR, 'match-detail.js'), 'utf8');
  assert.doesNotMatch(appSource, /data\.teams\.length\s*!==\s*16/);
  assert.match(appSource, /data\.teams\.length\s*<\s*2/);
  assert.match(
    detailSource,
    /const slots = root\.JFFLStandings\.resolveLeagueRules\(root\.league\)\.rosterSlots/
  );
  assert.match(standingsSource, /relegation:\s*rules\.relegation/);
});

test('league-registry parses query params, resolves active entry, and isolates per-league paths', () => {
  assert.equal(LeagueRegistry.parseRequestedSlug('?league=rookie&skin=classic'), 'rookie');
  assert.equal(LeagueRegistry.parseRequestedSlug('?slot=ROOKIE'), 'rookie');
  assert.equal(LeagueRegistry.parseRequestedSlug('?league=bad/../path'), '');

  const manifest = {
    defaultLeague: 'elite',
    leagues: [
      {
        slug: 'elite',
        name: 'Elite',
        dataDir: 'data',
        longReport: '周报长图.png',
        buildInfo: 'build-info.json',
      },
      {
        slug: 'rookie',
        name: 'Rookie',
        dataDir: 'data/rookie',
        longReport: 'data/rookie/周报长图.png',
        buildInfo: 'data/rookie/build-info.json',
        syncStatus: 'data/rookie/sync-status.json',
      },
    ],
  };

  const rookie = LeagueRegistry.resolveActiveEntry(manifest, 'rookie', 'elite');
  assert.equal(rookie.slug, 'rookie');
  assert.equal(LeagueRegistry.dataUrl(rookie, 'league.json'), 'data/rookie/league.json');
  assert.equal(LeagueRegistry.longReportUrl(rookie), 'data/rookie/周报长图.png');
  assert.equal(LeagueRegistry.buildInfoUrl(rookie), 'data/rookie/build-info.json');
  assert.equal(LeagueRegistry.syncStatusUrl(rookie), 'data/rookie/sync-status.json');
  assert.deepEqual(LeagueRegistry.byeWeeksUrls(rookie), [
    'data/rookie/bye-weeks.json',
    'data/bye-weeks.json',
  ]);

  const elite = LeagueRegistry.resolveActiveEntry(manifest, '', '');
  assert.equal(elite.slug, 'elite');
  assert.deepEqual(LeagueRegistry.byeWeeksUrls(elite), ['data/bye-weeks.json']);
});

test('frontend modules route fetches via JFFLLeagueRegistry and longreport uses pipe mode', () => {
  const html = fs.readFileSync(path.join(SITE_DIR, 'index.html'), 'utf8');
  const entrySrc = fs.readFileSync(path.join(SITE_DIR, 'entries/main.js'), 'utf8');
  const pbpSrc = fs.readFileSync(path.join(SITE_DIR, 'pbp-chart.js'), 'utf8');
  const weeklySrc = fs.readFileSync(path.join(SITE_DIR, 'weekly-report.js'), 'utf8');
  const fusionSrc = fs.readFileSync(path.join(SITE_DIR, 'fusion.js'), 'utf8');
  const appSrc = fs.readFileSync(path.join(SITE_DIR, 'app.js'), 'utf8');
  const buildLongSrc = fs.readFileSync(path.join(SITE_DIR, 'build-long.cjs'), 'utf8');
  const longReportSrc = fs.readFileSync(path.join(SITE_DIR, 'longreport.cjs'), 'utf8');

  assert.match(html, /id="league-switch"/);
  assert.match(entrySrc, /['"]\.\.\/league-registry\.js['"]/);
  assert.match(html, /id="espn-league-link"/);

  assert.match(pbpSrc, /JFFLLeagueRegistry/);
  assert.match(pbpSrc, /\$\{dataDir\}\/pbp-manifest\.json/);
  assert.match(weeklySrc, /JFFLLeagueRegistry/);
  assert.match(fusionSrc, /JFFLLeagueRegistry/);
  assert.match(appSrc, /renderLeagueSwitch/);
  assert.match(appSrc, /switchLeague/);

  assert.match(buildLongSrc, /arg\('league'\)/);
  assert.match(buildLongSrc, /\?league=/);
  assert.match(buildLongSrc, /sharp\.cache\(false\)/);
  assert.match(buildLongSrc, /sharp\.concurrency\(1\)/);
  assert.match(longReportSrc, /pipe:\s*true/);
  assert.match(longReportSrc, /os\.tmpdir\(\)/);
  assert.match(longReportSrc, /sharp\.cache\(false\)/);
  assert.match(longReportSrc, /sharp\.concurrency\(1\)/);
  assert.match(longReportSrc, /--disable-dev-shm-usage/);
  assert.match(fusionSrc, /capabilities\.longReport !== false/);
  assert.match(fusionSrc, /周报长图待生成/);

  const playoffsSrc = fs.readFileSync(path.join(SITE_DIR, 'playoffs.js'), 'utf8');
  const styleSrc = fs.readFileSync(path.join(SITE_DIR, 'style.css'), 'utf8');
  assert.match(playoffsSrc, /league\.matchupPeriod\s*\|\|\s*league\.week/);
  assert.match(playoffsSrc, /bracket-seeds-grid/);
  assert.match(playoffsSrc, /espn-consolation-grid/);
  assert.match(playoffsSrc, /直接同步 ESPN 官方季后赛排位赛程/);
  assert.match(styleSrc, /\.bracket-seeds-grid/);
  assert.match(styleSrc, /\.espn-consolation-grid/);
});

test('build-long --dry-run allows cross-week pre-game W15 playoff league with W14 PBP snapshot', () => {
  const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'jffl-crossweek-dryrun-'));
  try {
    const tmpDataDir = path.join(tmpRoot, 'preview-fusion', 'data');
    fs.mkdirSync(tmpDataDir, { recursive: true });
    for (const file of [
      'bye-weeks.json',
      'friend-report.json',
      'matchup-history.json',
      'pbp-manifest.json',
      'pbp-seed.json',
      'pbp-snapshot.json',
    ]) {
      fs.copyFileSync(path.join(DATA_DIR, file), path.join(tmpDataDir, file));
    }

    const baseLeague = JSON.parse(fs.readFileSync(path.join(DATA_DIR, 'league.json'), 'utf8'));
    const teamIds = baseLeague.teams.map((t) => t.id);
    const w15Matchups = [
      {
        id: 113,
        winner: 'UNDECIDED',
        status: 'progress',
        playoffTierType: 'WINNERS_BRACKET',
        sides: { home: { teamId: teamIds[0], points: 0, projection: 200 }, away: null },
      },
      ...[
        [114, 1, 2],
        [115, 3, 4],
        [116, 5, 6],
        [117, 7, 8],
        [118, 9, 10],
        [119, 11, 12],
        [120, 13, 14],
      ].map(([id, h, a]) => ({
        id,
        winner: 'UNDECIDED',
        status: 'progress',
        playoffTierType: id <= 116 ? 'WINNERS_BRACKET' : 'LOSERS_CONSOLATION_LADDER',
        sides: {
          home: { teamId: teamIds[h], points: 0, projection: 190 },
          away: { teamId: teamIds[a], points: 0, projection: 185 },
        },
      })),
      {
        id: 121,
        winner: 'UNDECIDED',
        status: 'progress',
        playoffTierType: 'LOSERS_CONSOLATION_LADDER',
        sides: { home: { teamId: teamIds[15], points: 0, projection: 170 }, away: null },
      },
    ];
    fs.writeFileSync(
      path.join(tmpDataDir, 'league.json'),
      JSON.stringify({ ...baseLeague, week: 15, matchups: w15Matchups }),
      'utf8'
    );

    const out = execFileSync(
      process.execPath,
      [path.join(SITE_DIR, 'build-long.cjs'), `--root=${tmpRoot}`, '--dry-run'],
      { encoding: 'utf8' }
    );
    assert.match(out, /数据校验通过：/);
  } finally {
    fs.rmSync(tmpRoot, { recursive: true, force: true });
  }
});

test('build-long.cjs and fusion.js resolve defaultLeague dynamically without hardcoded elite check', () => {
  const buildLongSrc = fs.readFileSync(path.join(SITE_DIR, 'build-long.cjs'), 'utf8');
  const fusionSrc = fs.readFileSync(path.join(SITE_DIR, 'fusion.js'), 'utf8');
  assert.match(buildLongSrc, /resolveDefaultLeague/);
  assert.doesNotMatch(buildLongSrc, /LEAGUE_SLUG === 'elite'/);
  assert.match(fusionSrc, /defaultLeague/);
  assert.doesNotMatch(fusionSrc, /active\.slug !== 'elite'/);
});

test('pbp-chart nearestPointIndex performs exact and midpoint binary search over monotonic points', () => {
  assert.equal(PbpChart.nearestPointIndex([], 0.5), 0);
  assert.equal(PbpChart.nearestPointIndex([{ t: 0.2 }], 0.9), 0);

  const pts = [{ t: 0 }, { t: 0.2 }, { t: 0.5 }, { t: 1.0 }];
  assert.equal(PbpChart.nearestPointIndex(pts, -1), 0);
  assert.equal(PbpChart.nearestPointIndex(pts, 0), 0);
  assert.equal(PbpChart.nearestPointIndex(pts, 0.2), 1);
  assert.equal(PbpChart.nearestPointIndex(pts, 0.1), 1); // exact midpoint picks later index (<= semantics)
  assert.equal(PbpChart.nearestPointIndex(pts, 0.09), 0);
  assert.equal(PbpChart.nearestPointIndex(pts, 0.74), 2);
  assert.equal(PbpChart.nearestPointIndex(pts, 0.76), 3);
  assert.equal(PbpChart.nearestPointIndex(pts, 2.5), 3);

  const dense = Array.from({ length: 800 }, (_, i) => ({ t: i / 799 }));
  assert.equal(PbpChart.nearestPointIndex(dense, 400 / 799), 400);
  assert.equal(PbpChart.nearestPointIndex(dense, 0.5001), 400);
});

test('fusion safeCurve supports _verifiedStatic fast path while still validating windows', () => {
  const verified = Fusion.safeCurve({
    _verifiedStatic: true,
    computedAt: '2026-12-11T07:00:00Z',
    source: 'nflverse-ffl-fit-v1',
    points: [
      { t: 0, homeScore: 0, awayScore: 0, homeProb: 0.5, awayProb: 0.5 },
      { t: 1, homeScore: 10, awayScore: 7, homeProb: 0.6, awayProb: 0.4 },
    ],
    windows: [{ label: 'bad', x0: 0.8, x1: 0.2 }],
  });
  assert.ok(verified);
  assert.equal('windows' in verified, false);
});

test('frontend performance optimizations: static-first fetch, cache policy, deferred PBP, rAF, and module entry', () => {
  const html = fs.readFileSync(path.join(SITE_DIR, 'index.html'), 'utf8');
  const utilsSrc = fs.readFileSync(path.join(SITE_DIR, 'shared/utils.js'), 'utf8');
  const appSrc = fs.readFileSync(path.join(SITE_DIR, 'app.js'), 'utf8');
  const standingsSrc = fs.readFileSync(path.join(SITE_DIR, 'standings.js'), 'utf8');
  const detailSrc = fs.readFileSync(path.join(SITE_DIR, 'match-detail.js'), 'utf8');
  const pbpSrc = fs.readFileSync(path.join(SITE_DIR, 'pbp-chart.js'), 'utf8');
  const pbpSvgSrc = fs.readFileSync(path.join(SITE_DIR, 'pbp-svg.js'), 'utf8');
  const weeklySrc = fs.readFileSync(path.join(SITE_DIR, 'weekly-report.js'), 'utf8');
  const fusionSrc = fs.readFileSync(path.join(SITE_DIR, 'fusion.js'), 'utf8');
  const registrySrc = fs.readFileSync(path.join(SITE_DIR, 'league-registry.js'), 'utf8');
  const longReportSrc = fs.readFileSync(path.join(SITE_DIR, 'longreport.cjs'), 'utf8');

  for (const [name, src] of [
    ['app.js', appSrc],
    ['pbp-chart.js', pbpSrc],
    ['weekly-report.js', weeklySrc],
    ['fusion.js', fusionSrc],
    ['league-registry.js', registrySrc],
  ]) {
    assert.doesNotMatch(
      src,
      /cache:\s*['"]no-store['"]/,
      `${name} must not bypass HTTP cache with no-store`
    );
    assert.match(src, /cache:\s*['"]no-cache['"]/, `${name} should use no-cache revalidation`);
  }

  assert.match(utilsSrc, /edgeApiEnabled/);
  assert.match(appSrc, /Promise\.all\(\[\s*loadLeague\(/);
  assert.match(appSrc, /scheduleBackgroundPbpLoad/);
  assert.match(appSrc, /debounce\([\s\S]*?renderRanks[\s\S]*?,\s*120\)/);
  assert.match(standingsSrc, /if\s*\(_standingsView === 'divisions'\)/);
  assert.match(detailSrc, /if\s*\(!\$\('#detail'\)\?\.open\)\s*return;/);
  assert.match(appSrc, /requestAnimationFrame/);

  assert.match(weeklySrc, /const edgeApi = Boolean\(root\.JFFL_ENABLE_EDGE_API\)/);
  assert.match(pbpSvgSrc, /resolveBands/);
  assert.match(pbpSrc, /nearestPointIndex\(points,\s*t\)/);
  assert.match(pbpSrc, /requestAnimationFrame/);
  assert.match(pbpSrc, /adaptedCurveCache/);
  assert.match(longReportSrc, /loadSnapshot/);

  const bodyHtml = html.split('</head>')[1] || '';
  const moduleEntry = bodyHtml.match(
    /<script\b[^>]*type="module"[^>]*src="\.\/entries\/main\.js"[^>]*><\/script>/
  );
  assert.ok(moduleEntry, 'expected Vite module entry script ./entries/main.js in index.html body');

  assert.ok(appSrc.split('\n').length <= 420, 'app.js must stay compact after split');
  assert.ok(pbpSrc.split('\n').length <= 420, 'pbp-chart.js must stay compact after split');
});

test('shared/utils and shared/site-nav expose reusable helpers for MPA pages', () => {
  assert.equal(Utils.esc('<a&"b">'), '&lt;a&amp;&quot;b&quot;&gt;');
  assert.equal(Utils.fixed(12.345, 2), '12.35');
  assert.equal(
    Utils.stamp('2026-12-16T01:30:00Z', { timeZone: 'Asia/Shanghai' }),
    '2026/12/16 09:30'
  );
  assert.equal(
    Utils.stamp('2026-12-16T01:30:00Z', { timeZone: 'America/Los_Angeles' }),
    '2026/12/15 17:30'
  );
  assert.equal(Utils.stamp(''), '未提供');
  assert.equal(SiteNav.resolveSkin('?skin=classic'), 'classic');
  assert.equal(SiteNav.resolveSkin(''), 'glory');
  const items = SiteNav.buildSiteNavItems({ basePath: '../', includeAtlas: true });
  assert.equal(items.length, 5);
  assert.equal(items[4].href, '../atlas/?center=1');
  const withIntel = SiteNav.buildSiteNavItems({
    basePath: '../',
    includeAtlas: true,
    includeIntel: true,
  });
  assert.equal(withIntel.length, 6);
  assert.equal(withIntel[5].id, 'intel');
  assert.equal(withIntel[5].href, '../intel/');
});

test('index.html and atlas/index.html collapse homepage anchors into hover dropdown nav', () => {
  const indexHtml = fs.readFileSync(path.join(SITE_DIR, 'index.html'), 'utf8');
  const atlasHtml = fs.readFileSync(path.join(SITE_DIR, 'atlas', 'index.html'), 'utf8');

  for (const [name, html, prefix] of [
    ['index.html', indexHtml, '#'],
    ['atlas/index.html', atlasHtml, '../index.html#'],
  ]) {
    assert.match(html, /class="nav-dropdown"/, `${name} should wrap anchors in .nav-dropdown`);
    assert.match(html, /周报首页/, `${name} should render 周报首页 trigger`);
    const menuMatch = html.match(/<div class="nav-menu"[\s\S]*?<\/div>/);
    assert.ok(menuMatch, `${name} should define .nav-menu`);
    for (const anchor of ['overview', 'matchups', 'standings', 'league']) {
      assert.ok(
        menuMatch[0].includes(`href="${prefix}${anchor}"`),
        `${name} .nav-menu should contain ${prefix}${anchor}`
      );
    }
    assert.match(html, /球员数据中心/, `${name} should label the atlas entry 球员数据中心`);
    const atlasHref = name === 'index.html' ? 'atlas/?center=1' : './?center=1';
    const intelHref = name === 'index.html' ? 'intel/' : '../intel/';
    assert.ok(html.includes(`href="${atlasHref}"`), `${name} atlas entry should use ${atlasHref}`);
    assert.ok(html.includes(`href="${intelHref}"`), `${name} should keep AI 情报站 link`);
  }
});

test('SiteNav.bindNavDropdowns handles touch click, Escape, and outside click', () => {
  function makeEmitter() {
    const map = new Map();
    return {
      attrs: new Map(),
      classes: new Set(),
      getAttribute(k) {
        return this.attrs.get(k) ?? null;
      },
      setAttribute(k, v) {
        this.attrs.set(k, String(v));
      },
      classList: {
        add(c) {
          this.parent.classes.add(c);
        },
        remove(c) {
          this.parent.classes.delete(c);
        },
        contains(c) {
          return this.parent.classes.has(c);
        },
      },
      addEventListener(type, fn) {
        if (!map.has(type)) map.set(type, []);
        map.get(type).push(fn);
      },
      emit(type, ev = {}) {
        for (const fn of map.get(type) || []) fn(ev);
      },
    };
  }
  const dd = makeEmitter();
  dd.classList.parent = dd;
  const trigger = makeEmitter();
  trigger.classList.parent = trigger;
  dd.querySelector = (sel) => (sel === '.nav-trigger' ? trigger : null);
  dd.contains = (node) => node === trigger || node === dd;

  const doc = makeEmitter();
  doc.documentElement = makeEmitter();
  doc.documentElement.classList.parent = doc.documentElement;
  doc.querySelectorAll = (sel) => (sel === '.nav-dropdown' ? [dd] : []);

  SiteNav.bindNavDropdowns(doc);

  // Desktop hover toggles aria-expanded
  dd.emit('mouseenter');
  assert.equal(trigger.getAttribute('aria-expanded'), 'true');
  dd.emit('mouseleave');
  assert.equal(trigger.getAttribute('aria-expanded'), 'false');

  // First touch click opens menu and prevents navigation
  let prevented = false;
  trigger.emit('pointerdown', { pointerType: 'touch' });
  trigger.emit('click', {
    preventDefault() {
      prevented = true;
    },
  });
  assert.equal(prevented, true);
  assert.equal(dd.classList.contains('is-open'), true);
  assert.equal(trigger.getAttribute('aria-expanded'), 'true');

  // Escape closes menu
  doc.emit('keydown', { key: 'Escape' });
  assert.equal(dd.classList.contains('is-open'), false);
  assert.equal(trigger.getAttribute('aria-expanded'), 'false');

  // Open again and close via outside click
  trigger.emit('pointerdown', { pointerType: 'touch' });
  trigger.emit('click', { preventDefault() {} });
  assert.equal(dd.classList.contains('is-open'), true);
  doc.emit('click', { target: { closest: () => null } });
  assert.equal(dd.classList.contains('is-open'), false);
  assert.equal(trigger.getAttribute('aria-expanded'), 'false');

  // Calling bindNavDropdowns twice is idempotent
  SiteNav.bindNavDropdowns(doc);
  trigger.emit('pointerdown', { pointerType: 'touch' });
  trigger.emit('click', { preventDefault() {} });
  assert.equal(dd.classList.contains('is-open'), true);
});

test('match-detail slotDuel computes cents-rounded diffs, mixed actual/projected, and slot ordering', () => {
  const prevLeague = globalThis.league;
  const prevBye = globalThis.byeTeams;
  globalThis.byeTeams = new Set(['DAL']);
  globalThis.league = {
    teams: Array.from({ length: 16 }, (_, i) => ({ id: i + 1 })),
    rules: {
      rosterSlots: ['QB', 'RB', 'RB', 'K'],
    },
  };
  try {
    const away = {
      id: 1,
      abbrev: 'AWY',
      name: 'Away',
      roster: [
        {
          group: 'starter',
          slot: 'QB',
          name: 'Cam Ward',
          nflTeam: 'TEN',
          position: 'QB',
          points: null,
          projected: 27.85682475,
          scoringContributions: {},
        },
        {
          group: 'starter',
          slot: 'RB',
          name: 'RB Two',
          nflTeam: 'BUF',
          position: 'RB',
          points: 30.0,
          projected: 15.0,
          scoringContributions: {},
        },
        {
          group: 'starter',
          slot: 'RB',
          name: 'RB One',
          nflTeam: 'DET',
          position: 'RB',
          points: null,
          projected: 25.0,
          scoringContributions: {},
        },
      ],
    };
    const home = {
      id: 2,
      abbrev: 'HME',
      name: 'Home',
      roster: [
        {
          group: 'starter',
          slot: 'QB',
          name: 'Dak Prescott',
          nflTeam: 'DAL',
          position: 'QB',
          points: null,
          projected: 26.93183353,
          scoringContributions: {},
        },
        {
          group: 'starter',
          slot: 'RB',
          name: 'Home RB',
          nflTeam: 'KC',
          position: 'RB',
          points: null,
          projected: 18.0,
          scoringContributions: {},
        },
        {
          group: 'starter',
          slot: 'K',
          name: 'Home K',
          nflTeam: 'BAL',
          position: 'K',
          points: 11.5,
          projected: 9.0,
          scoringContributions: {},
        },
      ],
    };
    const html = MatchDetail.slotDuel(home, away);
    // 27.86 vs 26.93 -> +0.93 (not +0.92)
    assert.match(html, /<em>\+0\.93<\/em><span class="sd-verdict-tag">预计<\/span>/);
    // RB One (25.00 projected) pairs first against Home RB (18.00 projected) -> +7.00 预计
    assert.match(html, /<em>\+7\.00<\/em><span class="sd-verdict-tag">预计<\/span>/);
    // RB Two (30.00 actual) vs empty Home RB slot (0.00) -> +30.00 预计
    assert.match(html, /<em>\+30\.00<\/em><span class="sd-verdict-tag">预计<\/span>/);
    // Empty Away K slot (0.00) vs Home K (11.50 actual) -> +11.50 预计
    assert.match(html, /<em>\+11\.50<\/em><span class="sd-verdict-tag">预计<\/span>/);

    // Mixed actual vs projected in same slot: 30.00 actual vs 18.00 projected -> AWY +12.00 预计
    const mixedAway = {
      id: 1,
      abbrev: 'AWY',
      name: 'Away',
      roster: [
        {
          group: 'starter',
          slot: 'QB',
          name: 'QB A',
          nflTeam: 'TEN',
          position: 'QB',
          points: 30.0,
          projected: 15.0,
          scoringContributions: {},
        },
      ],
    };
    const mixedHome = {
      id: 2,
      abbrev: 'HME',
      name: 'Home',
      roster: [
        {
          group: 'starter',
          slot: 'QB',
          name: 'QB H',
          nflTeam: 'KC',
          position: 'QB',
          points: null,
          projected: 18.0,
          scoringContributions: {},
        },
      ],
    };
    globalThis.league.rules.rosterSlots = ['QB'];
    const mixedHtml = MatchDetail.slotDuel(mixedHome, mixedAway);
    assert.match(
      mixedHtml,
      /<b>AWY<\/b><em>\+12\.00<\/em><span class="sd-verdict-tag">预计<\/span>/
    );
  } finally {
    globalThis.league = prevLeague;
    globalThis.byeTeams = prevBye;
  }
});

test('match-detail orderStarters aligns slots for 15-slot and 14-slot leagues and roster avoids dangling separators', () => {
  const scrambled15 = [
    { group: 'starter', slot: 'K', name: 'K1', projected: 9 },
    { group: 'starter', slot: 'DB', name: 'DB_low', projected: 10 },
    { group: 'starter', slot: 'FLEX', name: 'FLX', projected: 15 },
    { group: 'starter', slot: 'QB', name: 'QB1', projected: 28 },
    { group: 'starter', slot: 'DB', name: 'DB_high', projected: 16 },
    { group: 'starter', slot: 'TE', name: 'TE1', projected: 12 },
  ];
  const slots15 = [
    'QB',
    'RB',
    'RB',
    'WR',
    'WR',
    'TE',
    'FLEX',
    'LB',
    'DL',
    'DL',
    'DB',
    'DB',
    'DP',
    'D/ST',
    'K',
  ];
  assert.deepEqual(
    MatchDetail.orderStarters(scrambled15, slots15).map((p) => p.name),
    ['QB1', 'TE1', 'FLX', 'DB_high', 'DB_low', 'K1']
  );

  const slots14 = [
    'QB',
    'RB',
    'RB',
    'WR',
    'WR',
    'TE',
    'FLEX',
    'DT',
    'DE',
    'LB',
    'CB',
    'S',
    'D/ST',
    'K',
  ];
  const scrambled14 = [
    { group: 'starter', slot: 'S', name: 'S1', projected: 14 },
    { group: 'starter', slot: 'CB', name: 'CB1', projected: 13 },
    { group: 'starter', slot: 'QB', name: 'QB1', projected: 26 },
  ];
  assert.deepEqual(
    MatchDetail.orderStarters(scrambled14, slots14).map((p) => p.name),
    ['QB1', 'CB1', 'S1']
  );

  const rosterHtml = MatchDetail.roster({
    name: 'Test Team',
    managers: [{ name: 'Mgr' }],
    roster: [
      {
        group: 'bench',
        slot: 'BE',
        name: 'NoPos Player',
        nflTeam: null,
        position: null,
        points: null,
        projected: null,
        scoringContributions: null,
      },
    ],
  });
  assert.match(rosterHtml, /<small>FA<\/small>/);
  assert.doesNotMatch(rosterHtml, /FA · /);
  assert.doesNotMatch(rosterHtml, /null/);
});

test('pbp-chart sha256Hex matches Node SHA-256 across empty, multi-block, and UTF-8 inputs', () => {
  const cases = ['', 'abc', 'a'.repeat(64), 'jffl-block-'.repeat(20), '巨蟒范特西季后赛W15'];
  const enc = new TextEncoder();
  for (const input of cases) {
    const bytes = enc.encode(input);
    const expected = crypto.createHash('sha256').update(bytes).digest('hex');
    assert.equal(PbpChart.sha256Hex(bytes), expected);
  }
});

test('standings oddsLabel shows 100%/0% when locked and preserves >99%/<1% otherwise', () => {
  assert.equal(Standings.oddsLabel(1), '>99%');
  assert.equal(Standings.oddsLabel(0), '<1%');
  assert.equal(Standings.oddsLabel(1, { locked: true }), '100%');
  assert.equal(Standings.oddsLabel(0, { locked: true }), '0%');
  assert.equal(Standings.oddsLabel(0.994, { locked: true }), '>99%');
  assert.equal(Standings.oddsLabel(0.004, { locked: true }), '<1%');

  const leagueData = {
    playoffs: { teamCount: 7 },
    divisions: [{ id: 1, name: 'Division A' }],
    rules: { divisions: 4, relegation: { enabled: true, teams: 4, relegated: 3 } },
    oddsModel: { status: 'ready', remainingGames: 0 },
  };
  const teams = Array.from({ length: 16 }, (_, i) => ({
    id: i + 1,
    rank: i + 1,
    name: `Team ${i + 1}`,
  }));
  const clinchedRow = Standings.standingsRow(
    {
      id: 1,
      rank: 1,
      name: 'Top Seed',
      divisionId: 1,
      wins: 12,
      losses: 2,
      ties: 0,
      pointsFor: 2500,
      pointsAgainst: 2100,
      playoffOdds: 1.0,
      divisionTitleOdds: 1.0,
      qualification: { divisionClinched: true, playoffClinched: true, eliminated: false },
    },
    { league: leagueData, teams, manager: () => 'Mgr' }
  );
  assert.match(clinchedRow, />100%<\/strong>/);
  assert.match(clinchedRow, /分区冠 100%/);

  const elimRow = Standings.standingsRow(
    {
      id: 8,
      rank: 8,
      name: 'Out Seed',
      divisionId: 1,
      wins: 5,
      losses: 9,
      ties: 0,
      pointsFor: 1900,
      pointsAgainst: 2200,
      playoffOdds: 0.0,
      divisionTitleOdds: 0.0,
      qualification: { divisionClinched: false, playoffClinched: false, eliminated: true },
    },
    { league: leagueData, teams, manager: () => 'Mgr' }
  );
  assert.match(elimRow, />0%<\/strong>/);
  assert.match(elimRow, /分区冠 0%/);
});

test('integrated navigation separates search, roster and local intel downloads', () => {
  for (const prefix of ['', 'atlas/', 'intel/']) {
    const html = fs.readFileSync(path.join(SITE_DIR, prefix, 'index.html'), 'utf8');
    assert.match(html, /AI 情报站/);
    assert.match(html, /\?center=1" role="menuitem">球员搜索引擎/);
    assert.match(html, /\?roster=1" role="menuitem">球员图鉴/);
    assert.equal(html.includes('<jffl-nfl-intel>'), prefix === 'intel/');
    if (prefix === 'intel/') {
      assert.ok(html.indexOf('intel-preview-code') < html.indexOf('<jffl-nfl-intel>'));
      assert.ok(html.indexOf('<jffl-nfl-intel>') < html.indexOf('<footer>'));
    }
  }
});
