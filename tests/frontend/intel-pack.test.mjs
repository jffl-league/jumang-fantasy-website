import assert from 'node:assert/strict';
import fs from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..', '..');
const SITE_DIR = path.join(ROOT, 'preview-fusion');

require(path.join(SITE_DIR, 'scoring', 'archive.js'));
const IntelScoring = require(path.join(SITE_DIR, 'intel', 'scoring-compact.js'));
const IntelCompiler = require(path.join(SITE_DIR, 'intel', 'compiler.js'));

const leaguesDoc = JSON.parse(fs.readFileSync(path.join(SITE_DIR, 'data', 'leagues.json'), 'utf8'));
const eliteEntry = leaguesDoc.leagues.find((l) => l.slug === 'elite');
const eliteLeague = JSON.parse(fs.readFileSync(path.join(SITE_DIR, 'data', 'league.json'), 'utf8'));
const byeDoc = JSON.parse(fs.readFileSync(path.join(SITE_DIR, 'data', 'bye-weeks.json'), 'utf8'));
const atlasIndex = JSON.parse(
  fs.readFileSync(path.join(SITE_DIR, 'atlas', 'data', 'atlas-index.json'), 'utf8')
);

test('formatCompactScoring losslessly compresses all 69 real 2026 rules into 7 lines', () => {
  for (const slug of ['elite', 'rookie', 'salarycap']) {
    const snap = globalThis.JFFLRuleArchive[slug];
    const res = IntelScoring.formatCompactScoring(snap.rules);
    assert.equal(res.expectedCount, 69, `${slug} expected key count`);
    assert.equal(res.count, 69, `${slug} encoded count`);
    assert.equal(res.missingCount, 0, `${slug} missing count`);
    assert.equal(res.lines.length, 7, `${slug} should compress into 7 compact lines`);
  }

  const rookieRes = IntelScoring.formatCompactScoring(globalThis.JFFLRuleArchive.rookie.rules);
  assert.match(rookieRes.lines[6], /350-399=-2/, 'rookie override must be preserved');

  const capRes = IntelScoring.formatCompactScoring(globalThis.JFFLRuleArchive.salarycap.rules);
  assert.match(capRes.lines[5], /PRYd=0\.02/, 'salarycap override must be preserved');

  const extraRes = IntelScoring.formatCompactScoring({
    ...globalThis.JFFLRuleArchive.elite.rules,
    'Custom Bonus': 3.5,
  });
  assert.equal(extraRes.count, 70);
  assert.match(extraRes.lines[7], /EXTRA\(1\): Custom Bonus=3\.5/);
});

test('buildLeagueFacts handles espnId dedup, 32-team D/ST set difference, and playoff BYE', () => {
  const facts = IntelCompiler.buildLeagueFacts({
    leagueDoc: eliteLeague,
    leagueEntry: eliteEntry,
    atlasIndex,
    byeDoc,
    scoringRules: globalThis.JFFLRuleArchive.elite.rules,
    scoringSource: 'test-archive',
  });

  // 32 NFL teams partition cleanly between rostered and available D/ST
  assert.equal(facts.totalNflTeams, 32);
  const availDst = facts.availableByPos['D/ST'];
  assert.equal(facts.rosteredDstCount + availDst.length, 32);
  const rosteredDstSet = new Set(facts.occupiedByPos['D/ST']);
  for (const item of availDst) {
    assert.equal(rosteredDstSet.has(item.team), false, `${item.team} should not overlap`);
  }

  // Zero rostered players appear in any personal position available pool
  const rosteredIds = new Set();
  for (const team of eliteLeague.teams) {
    for (const pl of team.roster || []) {
      if (pl.id != null) rosteredIds.add(String(pl.id));
    }
  }
  for (const pos of ['QB', 'RB', 'WR', 'TE', 'DL', 'LB', 'DB', 'K']) {
    for (const cand of facts.availableByPos[pos]) {
      if (cand.espnId) {
        assert.equal(
          rosteredIds.has(cand.espnId),
          false,
          `${pos} candidate ${cand.name} (${cand.espnId}) is already rostered`
        );
      }
    }
  }

  // Playoff BYE team (#1 seed) compiles cleanly
  const byeTeam = eliteLeague.teams.find((t) => {
    const m = facts.matchupByTeamId.get(t.id);
    return m && m.oppSide === null;
  });
  assert.ok(byeTeam, 'expected at least one BYE team in week 15 elite league fixture');
  const byeOut = IntelCompiler.compileIntelMarkdown(facts, {
    teamId: byeTeam.id,
    mode: 'preset',
    presetId: 'lineup',
  });
  assert.match(byeOut.markdown, /BYE \(轮空无对手\)/);
});

test('compileIntelMarkdown enforces mutual exclusion, custom depths, and size guard', () => {
  const facts = IntelCompiler.buildLeagueFacts({
    leagueDoc: eliteLeague,
    leagueEntry: eliteEntry,
    atlasIndex,
    byeDoc,
    scoringRules: globalThis.JFFLRuleArchive.elite.rules,
    scoringSource: 'test-archive',
  });
  const sampleTeam = eliteLeague.teams[0];

  // Mode A: lineup ignores Mode B custom toggles
  const lineup = IntelCompiler.compileIntelMarkdown(facts, {
    teamId: sampleTeam.id,
    mode: 'preset',
    presetId: 'lineup',
    includeBlacklist: true,
    positions: { RB: { enabled: true, depth: 'ALL' } },
  });
  assert.match(lineup.markdown, /Mode=A\(lineup\)/);
  assert.doesNotMatch(lineup.markdown, /TASK:/);
  assert.doesNotMatch(lineup.markdown, /AI_RULE:/);
  assert.match(lineup.markdown, /数据快照时间：/);
  assert.match(lineup.markdown, /## 0\. Glossary & Scope/);
  assert.match(lineup.markdown, /Scope:/);
  assert.match(
    lineup.markdown,
    /FORMAT: Teams=16 Div=4 Reg=14W Playoffs=Top7\(reseed\) Relegation=Bottom4\(drop3\)/
  );
  assert.match(lineup.markdown, /## 1\. League Format & Scoring Rules \(69\/69 Items/);
  assert.match(lineup.markdown, /PPG\(25-90\)/);
  assert.match(lineup.markdown, /\d+(?:\.\d+)?\(\d+(?:\.\d+)?-\d+(?:\.\d+)?\)/);
  assert.match(lineup.markdown, /Pts [\d.-]+\/Proj [\d.-]+/);
  assert.match(lineup.markdown, /Δ[+-]?[\d.]+/);
  assert.match(lineup.markdown, /\|(?:DE|DT|EDGE|CB|S)\|/);
  assert.match(lineup.markdown, /Rk\|Team\|W-L-T\|PF\|PA\|ExpW\|PO%\|St/);
  assert.doesNotMatch(lineup.markdown, /## 4\. Occupied Blacklist/);
  assert.doesNotMatch(lineup.markdown, /## 5\. Available Pools/);

  // Mode A: waiver includes blacklist + all 9 pools without prompt bloat
  const waiver = IntelCompiler.compileIntelMarkdown(facts, {
    teamId: sampleTeam.id,
    mode: 'preset',
    presetId: 'waiver',
  });
  assert.match(waiver.markdown, /Mode=A\(waiver\)/);
  assert.doesNotMatch(waiver.markdown, /TASK:/);
  assert.doesNotMatch(waiver.markdown, /AI_RULE:/);
  assert.match(waiver.markdown, /## 4\. Occupied Blacklist/);
  assert.match(waiver.markdown, /## 5\. Available Pools/);
  assert.match(waiver.markdown, /POOL_DST\(/);
  assert.equal(waiver.warnLargeCopy, waiver.bytes > IntelCompiler.COPY_WARN_BYTES);

  // Mode B: custom independently toggles standings/blacklist and per-position depths
  const custom = IntelCompiler.compileIntelMarkdown(facts, {
    teamId: sampleTeam.id,
    mode: 'custom',
    includeStandings: false,
    includeBlacklist: true,
    positions: {
      RB: { enabled: true, depth: 5 },
      'D/ST': { enabled: true, depth: 'ALL' },
    },
  });
  assert.match(custom.markdown, /Mode=B\(custom\)/);
  assert.doesNotMatch(custom.markdown, /TASK:/);
  assert.doesNotMatch(custom.markdown, /AI_RULE:/);
  assert.doesNotMatch(custom.markdown, /## 3\. League Standings/);
  assert.match(custom.markdown, /## 4\. Occupied Blacklist/);
  assert.match(custom.markdown, /RB=Top5, D\/ST=ALL/);
  assert.match(custom.markdown, /暂无图鉴PPG/);
  assert.match(custom.filename, /^JFFL-elite-W15-.*-custom\.md$/);

  // Mode B: Full ALL mode covers all unrostered active players + D/ST
  const allPos = Object.fromEntries(
    IntelCompiler.POSITIONS.map((p) => [p, { enabled: true, depth: 'ALL' }])
  );
  const maxAll = IntelCompiler.compileIntelMarkdown(facts, {
    teamId: sampleTeam.id,
    mode: 'custom',
    includeStandings: true,
    includeBlacklist: true,
    positions: allPos,
  });
  assert.ok(maxAll.bytes > waiver.bytes, 'full ALL pack should exceed default Top10 waiver pack');
  assert.equal(maxAll.warnLargeCopy, true, 'full ALL pack should trigger >8KB download advisory');
});

test('all main pages link AI 情报站 beside datacenter dropdown and Vite discovers intel entry', () => {
  const indexHtml = fs.readFileSync(path.join(SITE_DIR, 'index.html'), 'utf8');
  const atlasHtml = fs.readFileSync(path.join(SITE_DIR, 'atlas', 'index.html'), 'utf8');
  const intelHtml = fs.readFileSync(path.join(SITE_DIR, 'intel', 'index.html'), 'utf8');
  const viteCfg = fs.readFileSync(path.join(ROOT, 'vite.config.mjs'), 'utf8');

  assert.match(indexHtml, /href="intel\/">AI 情报站<\/a>/);
  assert.match(indexHtml, /href="atlas\/\?center=1"[^>]*>球员数据中心/);
  assert.match(indexHtml, /href="atlas\/\?roster=1" role="menuitem">球员图鉴<\/a>/);
  assert.match(atlasHtml, /href="\.\.\/intel\/">AI 情报站<\/a>/);
  assert.match(atlasHtml, /href="\.\/\?center=1"[^>]*>球员数据中心/);
  assert.match(atlasHtml, /href="\.\/\?roster=1" role="menuitem">球员图鉴<\/a>/);
  assert.match(intelHtml, /href="\.\.\/atlas\/\?center=1"[^>]*>球员数据中心/);
  assert.match(intelHtml, /href="\.\.\/atlas\/\?roster=1" role="menuitem">球员图鉴<\/a>/);
  assert.doesNotMatch(indexHtml + atlasHtml + intelHtml, /AI 情报包/);
  assert.match(intelHtml, /src="\.\.\/entries\/intel\.js"/);
  assert.match(intelHtml, /class="nav-dropdown"/);
  assert.match(intelHtml, /id="intel-mode-preset"/);
  assert.match(intelHtml, /id="intel-mode-custom"/);
  assert.match(viteCfg, /'intel'/);
});
