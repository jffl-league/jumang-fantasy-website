/* JFFL AI Intel Pack · Pure compiler turning league/atlas/bye/scoring JSON into compressed MD. */
(function (root) {
  'use strict';

  const scoringMod =
    root.JFFLIntelScoring ||
    (typeof require === 'function' ? require('./scoring-compact.js') : null);

  const POSITIONS = Object.freeze(['QB', 'RB', 'WR', 'TE', 'DL', 'LB', 'DB', 'K', 'D/ST']);
  const DEPTH_OPTIONS = Object.freeze([5, 10, 20, 'ALL']);
  const COPY_WARN_BYTES = 8192;

  const STATUS_CODES = Object.freeze({
    ACTIVE: '-',
    NORMAL: '-',
    QUESTIONABLE: 'Q',
    DOUBTFUL: 'D',
    OUT: 'O',
    INJURY_RESERVE: 'IR',
    IR: 'IR',
    SUSPENSION: 'SUSP',
    PUP: 'PUP',
  });

  function normalizePos(rawPos) {
    const p = String(rawPos || '')
      .trim()
      .toUpperCase();
    if (!p) return '';
    if (p === 'D/ST' || p === 'DST' || p === 'DEF') return 'D/ST';
    if (p === 'QB' || p === 'RB' || p === 'WR' || p === 'TE' || p === 'K') return p;
    if (p === 'DE' || p === 'DT' || p === 'EDGE' || p === 'NT' || p === 'IDL' || p === 'DL') {
      return 'DL';
    }
    if (p === 'LB' || p === 'OLB' || p === 'ILB' || p === 'MLB') return 'LB';
    if (p === 'CB' || p === 'S' || p === 'FS' || p === 'SS' || p === 'DB') return 'DB';
    return '';
  }

  function normalizeNameKey(name, pos) {
    const cleanName = String(name || '')
      .toLowerCase()
      .replace(/[^a-z0-9]/g, '');
    return cleanName ? `${cleanName}|${normalizePos(pos)}` : '';
  }

  function buildByeMap(byeDoc) {
    const teamToBye = new Map();
    const weekToTeams = new Map();
    const weeks = byeDoc && typeof byeDoc.weeks === 'object' ? byeDoc.weeks : {};
    for (const [wkRaw, arr] of Object.entries(weeks || {})) {
      const wk = Number(wkRaw);
      if (!Array.isArray(arr) || !Number.isFinite(wk)) continue;
      const list = [];
      for (const t of arr) {
        const code = String(t || '')
          .trim()
          .toUpperCase();
        if (!code) continue;
        teamToBye.set(code, wk);
        list.push(code);
      }
      weekToTeams.set(wk, list);
    }
    const allNflTeams = Array.from(teamToBye.keys()).sort();
    return { teamToBye, weekToTeams, allNflTeams };
  }

  function formatBjtStamp(isoStr) {
    if (!isoStr) return '未知时间';
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return String(isoStr);
    const bjtMs = d.getTime() + 8 * 3600 * 1000;
    const b = new Date(bjtMs);
    const p2 = (n) => String(n).padStart(2, '0');
    return `${b.getUTCFullYear()}-${p2(b.getUTCMonth() + 1)}-${p2(b.getUTCDate())} ${p2(b.getUTCHours())}:${p2(b.getUTCMinutes())} BJT`;
  }

  function formatLocalStamp(isoStr, opts = {}) {
    if (!isoStr) return '未知时间';
    const d = new Date(isoStr);
    if (Number.isNaN(d.getTime())) return String(isoStr);
    const p2 = (n) => String(n).padStart(2, '0');
    const utcStr = `${d.getUTCFullYear()}/${p2(d.getUTCMonth() + 1)}/${p2(d.getUTCDate())} ${p2(d.getUTCHours())}:${p2(d.getUTCMinutes())}`;
    const utils = root.JFFLUtils;
    let localMain = `${utcStr} UTC`;
    let offset = 'UTC';
    if (utils?.formatLocalStamp && utils?.tzLabel) {
      localMain = utils.formatLocalStamp(d, {
        timeZone: opts.timeZone,
        includeTz: true,
        fallback: '未知时间',
      });
      offset = utils.tzLabel(d, opts.timeZone);
    } else {
      let tz = opts.timeZone;
      if (!tz) {
        try {
          tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
        } catch {
          tz = 'Asia/Shanghai';
        }
      }
      try {
        const parts = new Intl.DateTimeFormat('en-US', {
          timeZone: tz,
          year: 'numeric',
          month: '2-digit',
          day: '2-digit',
          hour: '2-digit',
          minute: '2-digit',
          second: '2-digit',
          hourCycle: 'h23',
        }).formatToParts(d);
        const map = {};
        for (const part of parts) {
          if (part.type !== 'literal') map[part.type] = part.value;
        }
        const hh = map.hour === '24' ? '00' : (map.hour || '00').padStart(2, '0');
        const asUtc = Date.UTC(
          Number(map.year),
          Number(map.month) - 1,
          Number(map.day),
          Number(hh),
          Number(map.minute),
          Number(map.second)
        );
        const realUtc = Date.UTC(
          d.getUTCFullYear(),
          d.getUTCMonth(),
          d.getUTCDate(),
          d.getUTCHours(),
          d.getUTCMinutes(),
          d.getUTCSeconds()
        );
        const diffMin = Math.round((asUtc - realUtc) / 60000);
        if (diffMin === 0) {
          offset = 'UTC';
        } else {
          const sign = diffMin > 0 ? '+' : '-';
          const absMin = Math.abs(diffMin);
          const oh = Math.floor(absMin / 60);
          const om = absMin % 60;
          offset = `UTC${sign}${oh}${om ? ':' + p2(om) : ''}`;
        }
        localMain = `${map.year}/${p2(map.month)}/${p2(map.day)} ${hh}:${p2(map.minute)} ${offset}`;
      } catch {
        localMain = `${utcStr} UTC`;
        offset = 'UTC';
      }
    }
    if (offset === 'UTC') return localMain;
    return `${localMain} (${utcStr} UTC)`;
  }

  function utf8Bytes(str) {
    if (typeof TextEncoder !== 'undefined') return new TextEncoder().encode(str).length;
    return unescape(encodeURIComponent(str)).length;
  }

  function estimateTokens(str) {
    const text = String(str || '');
    const cjkMatches = text.match(/[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]/g);
    const cjkCount = cjkMatches ? cjkMatches.length : 0;
    const restText = text.replace(/[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]/g, '');
    const raw = cjkCount * 1.15 + restText.length * 0.28;
    return Math.max(10, Math.round(raw / 10) * 10);
  }

  function sanitizeFilenamePart(s) {
    return (
      String(s || '')
        .trim()
        .replace(/[\\/:*?"<>|\s]+/g, '_')
        .slice(0, 24) || 'team'
    );
  }

  function fmtScore(v, digits = 1) {
    return Number.isFinite(Number(v)) ? Number(Number(v).toFixed(digits)).toString() : '-';
  }

  function buildLeagueFacts({
    leagueDoc,
    leagueEntry,
    atlasIndex,
    byeDoc,
    scoringRules,
    scoringSource,
    timeZone,
  }) {
    const slug = String(leagueEntry?.slug || 'elite');
    const shortName = String(leagueEntry?.shortName || leagueDoc?.leagueName || slug);
    const season = Number(leagueDoc?.season || leagueEntry?.season || 2026);
    const week = Number(leagueDoc?.week || leagueEntry?.week || 0);
    const phase = String(leagueDoc?.phase || 'current');
    const syncedAtRaw = leagueDoc?.syncedAt || leagueDoc?.lastSync?.syncedAt || '';
    const syncedAtBjt = formatBjtStamp(syncedAtRaw);
    const syncedAtLocal = formatLocalStamp(syncedAtRaw, { timeZone });
    const rosterSlots = Array.isArray(leagueEntry?.rules?.rosterSlots)
      ? leagueEntry.rules.rosterSlots
      : [];

    const bye = buildByeMap(byeDoc);
    const weekByeSet = new Set(bye.weekToTeams.get(week) || []);

    const atlasByEspn = new Map();
    const atlasByNamePos = new Map();
    const atlasRoster = Array.isArray(atlasIndex?.roster) ? atlasIndex.roster : [];
    for (const item of atlasRoster) {
      if (!item || typeof item !== 'object') continue;
      const sc = item.scoresByLeague?.[slug] || null;
      const entry = {
        id: String(item.id || ''),
        espnId: item.espnId != null ? String(item.espnId) : '',
        name: String(item.name || '').trim(),
        pos: normalizePos(item.pos || item.rawPos),
        rawPos: String(item.rawPos || item.pos || '').trim(),
        team: String(item.team || '')
          .trim()
          .toUpperCase(),
        games: Number(sc?.games ?? item.games ?? 0),
        rank: Number(item.rank ?? 9999),
        ppg: Number.isFinite(Number(sc?.ppg)) ? Number(sc.ppg) : null,
        total: Number.isFinite(Number(sc?.total)) ? Number(sc.total) : null,
        p25: Number.isFinite(Number(sc?.p25)) ? Number(sc.p25) : null,
        p90: Number.isFinite(Number(sc?.p90)) ? Number(sc.p90) : null,
      };
      if (entry.espnId) atlasByEspn.set(entry.espnId, entry);
      const nk = normalizeNameKey(entry.name, entry.pos);
      if (nk && !atlasByNamePos.has(nk)) atlasByNamePos.set(nk, entry);
    }

    const teams = Array.isArray(leagueDoc?.teams) ? leagueDoc.teams : [];
    const teamsSorted = teams
      .slice()
      .sort((a, b) => (a.rank ?? 999) - (b.rank ?? 999) || (a.id ?? 0) - (b.id ?? 0));
    const teamById = new Map();
    for (const t of teams) teamById.set(t.id, t);

    const rosteredEspnIds = new Set();
    const rosteredNamePos = new Set();
    const occupiedMap = Object.fromEntries(POSITIONS.map((p) => [p, new Set()]));
    const rosteredDstTeams = new Set();

    for (const team of teams) {
      for (const pl of team.roster || []) {
        if (!pl) continue;
        const pos = normalizePos(pl.position || pl.slot);
        const espnId = pl.id != null ? String(pl.id) : '';
        const name = String(pl.name || '').trim();
        const nflTeam = String(pl.nflTeam || '')
          .trim()
          .toUpperCase();
        if (espnId) rosteredEspnIds.add(espnId);
        const nk = normalizeNameKey(name, pos);
        if (nk) rosteredNamePos.add(nk);
        if (pos === 'D/ST') {
          if (nflTeam && bye.teamToBye.has(nflTeam)) {
            rosteredDstTeams.add(nflTeam);
            occupiedMap['D/ST'].add(nflTeam);
          } else if (name) {
            occupiedMap['D/ST'].add(name);
          }
        } else if (pos && occupiedMap[pos] && name) {
          occupiedMap[pos].add(name);
        }
      }
    }

    const occupiedByPos = {};
    for (const pos of POSITIONS) {
      occupiedByPos[pos] = Array.from(occupiedMap[pos]).sort();
    }

    const availableByPos = {};
    for (const pos of POSITIONS) {
      if (pos === 'D/ST') {
        availableByPos['D/ST'] = bye.allNflTeams
          .filter((code) => !rosteredDstTeams.has(code))
          .map((code) => ({
            team: code,
            bye: bye.teamToBye.get(code) || null,
          }));
      } else {
        const list = [];
        for (const item of atlasRoster) {
          const normPos = normalizePos(item.pos || item.rawPos);
          if (normPos !== pos) continue;
          const espnId = item.espnId != null ? String(item.espnId) : '';
          const nk = normalizeNameKey(item.name, normPos);
          if (espnId && rosteredEspnIds.has(espnId)) continue;
          if (nk && rosteredNamePos.has(nk)) continue;
          const entry = (espnId && atlasByEspn.get(espnId)) || atlasByNamePos.get(nk);
          if (!entry) continue;
          list.push({
            ...entry,
            bye: bye.teamToBye.get(entry.team) || null,
          });
        }
        list.sort(
          (a, b) =>
            (b.ppg ?? -999) - (a.ppg ?? -999) ||
            (b.total ?? -999) - (a.total ?? -999) ||
            (a.rank ?? 9999) - (b.rank ?? 9999)
        );
        availableByPos[pos] = list;
      }
    }

    const matchupByTeamId = new Map();
    for (const m of leagueDoc?.matchups || []) {
      const home = m?.sides?.home || null;
      const away = m?.sides?.away || null;
      if (home && home.teamId != null) {
        matchupByTeamId.set(home.teamId, { matchup: m, mySide: home, oppSide: away });
      }
      if (away && away.teamId != null) {
        matchupByTeamId.set(away.teamId, { matchup: m, mySide: away, oppSide: home });
      }
    }

    const rules = leagueEntry?.rules || {};
    const leagueFormat = {
      divisions: Number(rules.divisions || 1),
      regularSeasonWeeks: Number(rules.regularSeasonWeeks || 14),
      playoffTeams: Number(rules.playoffTeams || 0),
      reseed: Boolean(rules.reseed),
      relegation: rules.relegation || null,
    };

    return {
      slug,
      shortName,
      season,
      week,
      phase,
      syncedAtRaw,
      syncedAtBjt,
      syncedAtLocal,
      rosterSlots,
      leagueFormat,
      scoringRules: scoringRules || {},
      scoringSource: String(scoringSource || '已验证联盟规则'),
      byeMap: bye.teamToBye,
      weekByeSet,
      atlasByEspn,
      atlasByNamePos,
      teams: teamsSorted,
      teamById,
      occupiedByPos,
      rosteredDstCount: rosteredDstTeams.size,
      totalNflTeams: bye.allNflTeams.length || 32,
      availableByPos,
      matchupByTeamId,
    };
  }

  function formatPlayerStatus(pl, weekByeSet) {
    const teamCode = String(pl.nflTeam || '')
      .trim()
      .toUpperCase();
    if (teamCode && weekByeSet.has(teamCode)) return 'B';
    const raw = String(pl.injuryStatus || 'ACTIVE')
      .trim()
      .toUpperCase();
    return STATUS_CODES[raw] || raw;
  }

  function lookupAtlasStats(facts, pl) {
    const espnId = pl.id != null ? String(pl.id) : '';
    if (espnId && facts.atlasByEspn.has(espnId)) return facts.atlasByEspn.get(espnId);
    const nk = normalizeNameKey(pl.name, pl.position || pl.slot);
    return (nk && facts.atlasByNamePos.get(nk)) || null;
  }

  function fmtBound(v) {
    const n = Number(v);
    if (!Number.isFinite(n)) return '-';
    return Math.abs(n) < 10 ? fmtScore(n, 1) : String(Math.round(n));
  }

  function fmtPpgRange(at) {
    if (!at || at.ppg == null) return '-';
    const avg = fmtScore(at.ppg, 1);
    if (at.p25 != null && at.p90 != null) {
      return `${avg}(${fmtBound(at.p25)}-${fmtBound(at.p90)})`;
    }
    return avg;
  }

  function fmtSideState(side) {
    if (!side) return 'BYE';
    const delta = side?.projectionChange?.delta;
    const dStr =
      delta != null && Number.isFinite(Number(delta))
        ? `(Δ${Number(delta) >= 0 ? '+' : ''}${fmtScore(delta, 1)})`
        : '';
    return `Pts ${fmtScore(side.points, 1)}/Proj ${fmtScore(side.projected, 1)}${dStr}`;
  }

  function formatRosterRows(facts, roster, { startersOnly = false } = {}) {
    const order = { starter: 0, bench: 1, ir: 2 };
    const filtered = (roster || [])
      .filter((pl) => pl && (!startersOnly || pl.group === 'starter'))
      .slice()
      .sort((a, b) => (order[a.group] ?? 9) - (order[b.group] ?? 9));

    return filtered.map((pl) => {
      const grp = pl.group === 'starter' ? 'S' : pl.group === 'ir' ? 'I' : 'B';
      const at = lookupAtlasStats(facts, pl);
      const displayPos =
        String(pl.position || at?.rawPos || '')
          .trim()
          .toUpperCase() ||
        normalizePos(pl.slot) ||
        '-';
      const nfl =
        String(pl.nflTeam || '')
          .trim()
          .toUpperCase() || 'FA';
      const st = formatPlayerStatus(pl, facts.weekByeSet);
      const proj = fmtScore(pl.projected, 1);
      const pts =
        pl.points != null && Number.isFinite(Number(pl.points)) ? fmtScore(pl.points) : '-';
      const ppg = fmtPpgRange(at);
      const bye = facts.byeMap.get(nfl) || '-';
      return `${grp}|${pl.slot || '-'}|${pl.name || '-'}|${displayPos}|${nfl}|${st}|${proj}|${pts}|${ppg}|${bye}`;
    });
  }

  function formatPoolSection(facts, selectedPositions) {
    const descParts = [];
    const lines = [];
    for (const pos of POSITIONS) {
      const cfg = selectedPositions[pos];
      if (!cfg || !cfg.enabled) continue;
      const depth = cfg.depth === 'ALL' ? 'ALL' : Number(cfg.depth) || 10;
      const pool = facts.availableByPos[pos] || [];
      const sliced = depth === 'ALL' ? pool : pool.slice(0, depth);
      descParts.push(`${pos}=${depth === 'ALL' ? 'ALL' : `Top${depth}`}`);
      if (pos === 'D/ST') {
        const items = sliced.map((d) => `${d.team}(B${d.bye || '-'})`);
        lines.push(
          `POOL_DST(${depth === 'ALL' ? 'ALL' : `Top${depth}`} · ${sliced.length}/${facts.totalNflTeams}队 · 暂无图鉴PPG): ${items.join(',') || '无'}`
        );
      } else {
        const items = sliced.map((p) => {
          const rPos =
            p.rawPos && p.rawPos.toUpperCase() !== pos ? `,${p.rawPos.toUpperCase()}` : '';
          const ppgStr = fmtPpgRange(p);
          const gStr = p.games > 0 ? p.games : '-';
          return `${p.name}(${p.team || 'FA'}${rPos},${ppgStr},G${gStr},B${p.bye || '-'})`;
        });
        lines.push(
          `POOL_${pos}(${depth === 'ALL' ? 'ALL' : `Top${depth}`} · ${sliced.length}/${pool.length}人): ${items.join(',') || '无'}`
        );
      }
    }
    return { descParts, lines };
  }

  function formatStandingsLines(facts, myTeamId) {
    const lines = ['Rk|Team|W-L-T|PF|PA|ExpW|PO%|St'];
    for (const t of facts.teams) {
      const rec = `${t.wins ?? 0}-${t.losses ?? 0}${t.ties ? `-${t.ties}` : ''}`;
      const po = Number.isFinite(Number(t.playoffOdds))
        ? `${Math.round(Number(t.playoffOdds) * 100)}%`
        : '-';
      const q = t.qualification || {};
      const st = q.eliminated
        ? 'ELIM'
        : q.divisionClinched
          ? 'DIV*'
          : q.playoffClinched
            ? 'PO*'
            : '';
      const mark = t.id === myTeamId ? '*' : '';
      lines.push(
        `${t.rank ?? '-'}|${mark}${t.abbrev || t.name}|${rec}|${fmtScore(t.pointsFor, 0)}|${fmtScore(t.pointsAgainst, 0)}|${fmtScore(t.expectedWins, 1)}|${po}|${st}`
      );
    }
    return lines;
  }

  function formatBlacklistLines(facts) {
    const lines = [];
    for (const pos of POSITIONS) {
      const list = facts.occupiedByPos[pos] || [];
      if (pos === 'D/ST') {
        lines.push(
          `DST(${facts.rosteredDstCount}/${facts.totalNflTeams}): ${list.join(',') || '无'}`
        );
      } else {
        lines.push(`${pos}(${list.length}): ${list.join(',') || '无'}`);
      }
    }
    return lines;
  }

  function compileIntelMarkdown(facts, options = {}) {
    const myTeam = facts.teamById.get(options.teamId) || facts.teams[0] || null;
    const mode = options.mode === 'custom' ? 'custom' : 'preset';
    const presetId = options.presetId === 'waiver' ? 'waiver' : 'lineup';

    let includeStandings = false;
    let includeBlacklist = false;
    const selectedPositions = {};
    let modeTag = '';

    if (mode === 'preset') {
      includeStandings = true;
      if (presetId === 'waiver') {
        includeBlacklist = true;
        for (const pos of POSITIONS) {
          selectedPositions[pos] = { enabled: true, depth: pos === 'D/ST' ? 'ALL' : 10 };
        }
        modeTag = 'waiver';
      } else {
        modeTag = 'lineup';
      }
    } else {
      includeStandings = Boolean(options.includeStandings);
      includeBlacklist = Boolean(options.includeBlacklist);
      const rawPos =
        options.positions && typeof options.positions === 'object' ? options.positions : {};
      for (const pos of POSITIONS) {
        const c = rawPos[pos];
        selectedPositions[pos] = {
          enabled: Boolean(c && c.enabled),
          depth: c && c.depth === 'ALL' ? 'ALL' : Number(c?.depth) || 10,
        };
      }
      modeTag = 'custom';
    }

    const out = [];
    out.push(
      `# JFFL AI Fact Pack | ${facts.slug} | ${facts.season} W${facts.week} (${facts.phase}) | Mode=${mode === 'preset' ? `A(${presetId})` : 'B(custom)'}`
    );
    out.push(
      `> **⚠️ 数据快照时间：${facts.syncedAtLocal || facts.syncedAtBjt}（非实时自由池，临场伤病、最新签人与 Waiver 变动请以 ESPN 实时页面为准）**`
    );
    out.push('');
    out.push('## 0. Glossary & Scope');
    out.push(
      'Grp: S=Starter B=Bench I=IR | St: -=ACTIVE Q=Questionable D=Doubtful O=Out IR=InjRes B=Bye'
    );
    out.push(
      'Cols: Grp|Slot|P|Pos(IDP含细位置)|T|St|Proj=本周预计|Pts=本周实得|PPG(25-90)=场均(下限-上限)|Bye=轮空周 (*我方)'
    );
    out.push(
      'Standings: PF=总得分 PA=总失分 ExpW=模型期望胜场 PO%=季后赛概率 (DIV*=锁分区 PO*=锁季后赛 ELIM=出局)'
    );
    out.push(
      'Scope: 仅含快照内本盟名册/赛制/计分/图鉴/轮空；不含天气、盘口、NFL本周对手防线、临场伤病与Waiver顺位。'
    );

    const scoring = scoringMod.formatCompactScoring(facts.scoringRules);
    const f = facts.leagueFormat || {};
    const rel = f.relegation;
    const relText =
      rel && rel.enabled ? `Bottom${rel.teams || 0}(drop${rel.relegated || 0})` : 'None';
    out.push('');
    out.push(
      `## 1. League Format & Scoring Rules (${scoring.count}/${scoring.expectedCount} Items · Source=${facts.scoringSource})`
    );
    out.push(
      `FORMAT: Teams=${facts.teams.length} Div=${f.divisions || 1} Reg=${f.regularSeasonWeeks || 14}W Playoffs=Top${f.playoffTeams || 0}${f.reseed ? '(reseed)' : ''} Relegation=${relText}`
    );
    if (facts.rosterSlots.length) out.push(`SLOTS: ${facts.rosterSlots.join(' ')}`);
    for (const line of scoring.lines) out.push(line);

    out.push('');
    if (myTeam) {
      const mInfo = facts.matchupByTeamId.get(myTeam.id) || null;
      const oppTeam =
        mInfo && mInfo.oppSide ? facts.teamById.get(mInfo.oppSide.teamId) || null : null;
      const myState = fmtSideState(mInfo?.mySide);
      const poStr = Number.isFinite(Number(myTeam.playoffOdds))
        ? `${Math.round(Number(myTeam.playoffOdds) * 100)}%`
        : '-';
      out.push(
        `## 2. My Roster: ${myTeam.name} (#${myTeam.rank ?? '-'} ${myTeam.wins ?? 0}-${myTeam.losses ?? 0} PO:${poStr}) | Me ${myState} vs ${oppTeam ? `${oppTeam.name} ${fmtSideState(mInfo.oppSide)}` : 'BYE (轮空无对手)'}`
      );
      out.push('Grp|Slot|P|Pos|T|St|Proj|Pts|PPG(25-90)|Bye');
      for (const row of formatRosterRows(facts, myTeam.roster)) out.push(row);
      if (oppTeam) {
        out.push('');
        out.push(`### Opp Starters: ${oppTeam.name} (#${oppTeam.rank ?? '-'})`);
        out.push('Grp|Slot|P|Pos|T|St|Proj|Pts|PPG(25-90)|Bye');
        for (const row of formatRosterRows(facts, oppTeam.roster, { startersOnly: true })) {
          out.push(row);
        }
      }
    } else {
      out.push('## 2. My Roster: (未找到球队)');
    }

    if (includeStandings) {
      out.push('');
      out.push(`## 3. League Standings & PO Odds (${facts.teams.length} Teams)`);
      for (const line of formatStandingsLines(facts, myTeam?.id)) out.push(line);
    }

    if (includeBlacklist) {
      out.push('');
      out.push('## 4. Occupied Blacklist (All 9 Pos · Rostered)');
      for (const line of formatBlacklistLines(facts)) out.push(line);
    }

    const poolOut = formatPoolSection(facts, selectedPositions);
    if (poolOut.lines.length) {
      out.push('');
      out.push(
        `## 5. Available Pools (Snapshot Diff · Non-Realtime · ${poolOut.descParts.join(', ')})`
      );
      out.push('Fmt: Name(Team[,SubPos],PPG(P25-P90),Games,Bye) | D/ST: Team(Bye)');
      for (const line of poolOut.lines) out.push(line);
    }

    const markdown = `${out.join('\n')}\n`;
    const bytes = utf8Bytes(markdown);
    const estTokens = estimateTokens(markdown);
    const filename = `JFFL-${facts.slug}-W${facts.week}-${sanitizeFilenamePart(myTeam?.abbrev || myTeam?.name)}-${modeTag}.md`;
    return {
      markdown,
      bytes,
      estTokens,
      filename,
      warnLargeCopy: bytes > COPY_WARN_BYTES,
      scoringCount: scoring.count,
      summary: {
        mode,
        presetId: mode === 'preset' ? presetId : null,
        includeStandings,
        includeBlacklist,
        enabledPositions: poolOut.descParts,
      },
    };
  }

  const api = {
    POSITIONS,
    DEPTH_OPTIONS,
    COPY_WARN_BYTES,
    normalizePos,
    buildByeMap,
    formatBjtStamp,
    formatLocalStamp,
    estimateTokens,
    buildLeagueFacts,
    compileIntelMarkdown,
  };
  root.JFFLIntelCompiler = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
