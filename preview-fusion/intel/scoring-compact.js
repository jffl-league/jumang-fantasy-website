/* JFFL AI Intel Pack · Lossless 69-item JFFL 2026 scoring rule compressor (7 compact lines). */
(function (root) {
  'use strict';

  const GROUPS = Object.freeze([
    {
      label: 'PASS',
      entries: Object.freeze([
        ['Pass Yds', 'Yd'],
        ['Pass TD', 'TD'],
        ['Pass 400+ Bonus', 'B400'],
        ['Pass 2PT', '2PT'],
        ['Pass INT', 'INT'],
        ['QB Sacked', 'SK'],
      ]),
    },
    {
      label: 'RUSH/FUM',
      entries: Object.freeze([
        ['Rush Yds (RB)', 'Yd(RB)'],
        ['Rush Yds (Other)', 'Yd(Oth)'],
        ['Rush TD', 'TD'],
        ['Rush 2PT', '2PT'],
        ['Fumble Rec TD', 'FumRecTD'],
        ['Fumble', 'Fum'],
        ['Fumble Lost', 'FumL'],
      ]),
    },
    {
      label: 'REC',
      entries: Object.freeze([
        ['Rec Yds', 'Yd'],
        ['Rec TD', 'TD'],
        ['Rec 2PT', '2PT'],
        ['Reception (PPR)', 'PPR'],
        ['Rec 200+ Bonus', 'B200'],
      ]),
    },
    {
      label: 'K',
      entries: Object.freeze([
        ['PAT Made', 'PAT'],
        ['PAT Missed', 'PATM'],
        ['FG Missed', 'FGM'],
        ['FG Made (0-39 yds)', 'FG0-39'],
        ['FG Made (40-49 yds)', 'FG40-49'],
        ['FG Made (50-59 yds)', 'FG50-59'],
        ['FG Made (60+ yds)', 'FG60+'],
      ]),
    },
    {
      label: 'IDP',
      entries: Object.freeze([
        ['Solo Tackles', 'Solo'],
        ['Assisted Tackles', 'Ast'],
        ['Total Tackles', 'Tot'],
        ['Sacks', 'SK'],
        ['Passes Defended', 'PD'],
        ['Def INT', 'INT'],
        ['Forced Fumble', 'FF'],
        ['Fumble Rec', 'FR'],
        ['Safety', 'SAF'],
        ['Blocked Kick', 'BLK'],
        ['INT Return TD', 'INTTD'],
        ['Fumble Return TD', 'FRTD'],
        ['Def 2PT Return', '2PT'],
        ['Def 1PT Safety', '1PT'],
      ]),
    },
    {
      label: 'DST',
      entries: Object.freeze([
        ['D/ST Sacks', 'SK'],
        ['D/ST Def INT', 'INT'],
        ['D/ST Forced Fumble', 'FF'],
        ['D/ST Fumble Rec', 'FR'],
        ['D/ST Safety', 'SAF'],
        ['D/ST Blocked Kick', 'BLK'],
        ['Blocked Kick Return TD', 'BLKTD'],
        ['KR TD', 'KRTD'],
        ['PR TD', 'PRTD'],
        ['Kickoff Return Yds', 'KRYd'],
        ['Punt Return Yds', 'PRYd'],
        ['D/ST Def 2PT Return', '2PT'],
        ['D/ST Def 1PT Safety', '1PT'],
      ]),
    },
  ]);

  const PA_ENTRIES = Object.freeze([
    ['D/ST 0 Pts Allowed', '0'],
    ['D/ST 1-6 Pts Allowed', '1-6'],
    ['D/ST 7-13 Pts Allowed', '7-13'],
    ['D/ST 14-17 Pts Allowed', '14-17'],
    ['D/ST 18-27 Pts Allowed', '18-27'],
    ['D/ST 28-34 Pts Allowed', '28-34'],
    ['D/ST 35-45 Pts Allowed', '35-45'],
    ['D/ST 46+ Pts Allowed', '46+'],
  ]);

  const YA_ENTRIES = Object.freeze([
    ['D/ST <100 Yds Allowed', '<100'],
    ['D/ST 100-199 Yds Allowed', '100-199'],
    ['D/ST 200-299 Yds Allowed', '200-299'],
    ['D/ST 300-349 Yds Allowed', '300-349'],
    ['D/ST 350-399 Yds Allowed', '350-399'],
    ['D/ST 400-449 Yds Allowed', '400-449'],
    ['D/ST 450-499 Yds Allowed', '450-499'],
    ['D/ST 500-549 Yds Allowed', '500-549'],
    ['D/ST 550+ Yds Allowed', '550+'],
  ]);

  const KNOWN_KEYS = new Set();
  for (const g of GROUPS) {
    for (const [k] of g.entries) KNOWN_KEYS.add(k);
  }
  for (const [k] of PA_ENTRIES) KNOWN_KEYS.add(k);
  for (const [k] of YA_ENTRIES) KNOWN_KEYS.add(k);

  function fmtNum(val) {
    const n = Number(val);
    if (!Number.isFinite(n)) return 'NA';
    if (Object.is(n, -0)) return '0';
    return String(Number(n.toFixed(4)));
  }

  function formatCompactScoring(rules) {
    const src = rules && typeof rules === 'object' && !Array.isArray(rules) ? rules : {};
    const lines = [];
    let count = 0;
    let missingCount = 0;

    for (const g of GROUPS) {
      const parts = [];
      for (const [key, short] of g.entries) {
        if (Object.prototype.hasOwnProperty.call(src, key) && Number.isFinite(Number(src[key]))) {
          parts.push(`${short}=${fmtNum(src[key])}`);
          count += 1;
        } else {
          missingCount += 1;
        }
      }
      if (parts.length) lines.push(`${g.label}(${parts.length}): ${parts.join(' ')}`);
    }

    const paParts = [];
    for (const [key, short] of PA_ENTRIES) {
      if (Object.prototype.hasOwnProperty.call(src, key) && Number.isFinite(Number(src[key]))) {
        paParts.push(`${short}=${fmtNum(src[key])}`);
        count += 1;
      } else {
        missingCount += 1;
      }
    }
    const yaParts = [];
    for (const [key, short] of YA_ENTRIES) {
      if (Object.prototype.hasOwnProperty.call(src, key) && Number.isFinite(Number(src[key]))) {
        yaParts.push(`${short}=${fmtNum(src[key])}`);
        count += 1;
      } else {
        missingCount += 1;
      }
    }
    if (paParts.length || yaParts.length) {
      const segs = [];
      if (paParts.length) segs.push(`PA[${paParts.join(',')}]`);
      if (yaParts.length) segs.push(`YA[${yaParts.join(',')}]`);
      lines.push(`PA/YA(${paParts.length + yaParts.length}): ${segs.join(' ')}`);
    }

    const extraParts = [];
    for (const key of Object.keys(src)) {
      if (KNOWN_KEYS.has(key)) continue;
      if (Number.isFinite(Number(src[key]))) {
        extraParts.push(`${key}=${fmtNum(src[key])}`);
        count += 1;
      }
    }
    if (extraParts.length) {
      lines.push(`EXTRA(${extraParts.length}): ${extraParts.join(' ')}`);
    }

    return {
      lines,
      count,
      missingCount,
      expectedCount: KNOWN_KEYS.size,
    };
  }

  const api = { formatCompactScoring, EXPECTED_KEY_COUNT: KNOWN_KEYS.size };
  root.JFFLIntelScoring = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
