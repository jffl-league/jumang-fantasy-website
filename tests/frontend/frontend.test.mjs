import test from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import { createRequire } from 'node:module';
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
  assert.equal(league.matchups.length, 8);
  assert.equal(manifest.snapshotSha256, snapSha);
  assert.ok(Weekly.valid(report, report.season, report.week));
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
});

test('consolation-ladder builds #8-BYE adjacent bracket in projected and live modes', () => {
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

  const projected = ConsolationLadder.buildPlan(teams16, baseSettings, 13);
  assert.ok(projected);
  assert.equal(projected.projected, true);
  assert.deepEqual(projected.weeks, [15, 16, 17]);
  assert.equal(projected.rounds[0][0].kind, 'bye');
  assert.equal(projected.rounds[0][0].top.team.rank, 8);
  assert.equal(projected.rounds[0][1].top.team.rank, 9);
  assert.equal(projected.rounds[0][1].bottom.team.rank, 10);
  assert.equal(projected.rounds[0][4].top.team.rank, 15);
  assert.equal(projected.rounds[0][4].bottom.team.rank, 16);
  assert.equal(projected.rounds[1][0].top.team.rank, 8);
  assert.equal(projected.rounds[1][4].tone, 'relegation');
  assert.equal(projected.rounds[2][0].tone, 'bye');
  assert.equal(projected.rounds[2][3].tone, 'climax');
  assert.equal(projected.rounds[2][4].tone, 'relegation');

  const liveSettings = {
    ...baseSettings,
    consolationMatchups: [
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
        winner: 'HOME',
        playoffTierType: 'LOSERS_CONSOLATION_LADDER',
        sides: { home: { teamId: 109, points: 188.4 }, away: { teamId: 110, points: 162.1 } },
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
        winner: 'UNDECIDED',
        playoffTierType: 'LOSERS_CONSOLATION_LADDER',
        sides: { home: { teamId: 113, points: 121.25 }, away: { teamId: 114, points: 118.5 } },
      },
      {
        id: 305,
        matchupPeriod: 15,
        winner: 'HOME',
        playoffTierType: 'LOSERS_CONSOLATION_LADDER',
        sides: { home: { teamId: 115, points: 165.0 }, away: { teamId: 116, points: 149.2 } },
      },
    ],
  };

  const live = ConsolationLadder.buildPlan(teams16, liveSettings, 15);
  assert.ok(live);
  assert.equal(live.projected, false);
  assert.equal(live.hasLiveW15, true);
  assert.equal(live.rounds[0][0].top.team.id, 108);
  assert.equal(live.rounds[0][1].top.points, 188.4);
  assert.equal(live.rounds[0][1].top.isWinner, true);
  assert.equal(live.rounds[0][3].top.points, 121.25);
  assert.equal(live.rounds[1][0].bottom.team.id, 109);
  assert.equal(live.rounds[1][1].top.team.id, 110);
  assert.equal(live.rounds[1][1].bottom.team.id, 112);
  assert.equal(live.rounds[1][2].top.team.id, 111);
  assert.equal(live.rounds[1][3].bottom.team.id, 115);
  assert.equal(live.rounds[1][4].top.team.id, 116);
});
