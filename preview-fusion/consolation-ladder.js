'use strict';
const JFFLConsolationLadder = (() => {
  const CONSOLATION_TIERS = new Set(['WINNERS_CONSOLATION_LADDER', 'LOSERS_CONSOLATION_LADDER']);

  function isFiniteNum(v) {
    return typeof v === 'number' && Number.isFinite(v);
  }

  function makeTeamSlot(team, opts = {}) {
    return {
      team: team || null,
      placeholder: opts.placeholder || '球队待定',
      sub: opts.sub || '等待对阵确定',
      points: isFiniteNum(opts.points) ? opts.points : null,
      isWinner: Boolean(opts.isWinner),
    };
  }

  function buildSeeds(teams, playoffCount) {
    const startRank = playoffCount + 1;
    const endRank = startRank + 8;
    const ranked = [...(teams || [])]
      .filter((t) => Number.isInteger(t.rank) && t.rank >= startRank && t.rank <= endRank)
      .sort((a, b) => a.rank - b.rank);
    if (ranked.length !== 9 || new Set(ranked.map((t) => t.rank)).size !== 9) return null;
    return ranked;
  }

  function activeGamesForPeriod(matchups, period, rankOf) {
    return (matchups || [])
      .filter(
        (m) =>
          m &&
          m.matchupPeriod === period &&
          (!m.playoffTierType || CONSOLATION_TIERS.has(m.playoffTierType)) &&
          m.sides?.home?.teamId != null &&
          m.sides?.away?.teamId != null
      )
      .sort((a, b) => {
        const ra = Math.min(rankOf(a.sides.home.teamId), rankOf(a.sides.away.teamId));
        const rb = Math.min(rankOf(b.sides.home.teamId), rankOf(b.sides.away.teamId));
        if (ra !== rb) return ra - rb;
        const ma = Math.max(rankOf(a.sides.home.teamId), rankOf(a.sides.away.teamId));
        const mb = Math.max(rankOf(b.sides.home.teamId), rankOf(b.sides.away.teamId));
        if (ma !== mb) return ma - mb;
        return (a.id ?? 0) - (b.id ?? 0);
      });
  }

  function findByeTeam(seeds, activeGames) {
    const activeIds = new Set(
      activeGames.flatMap((m) => [m.sides.home.teamId, m.sides.away.teamId])
    );
    return seeds.find((t) => !activeIds.has(t.id)) || null;
  }

  function matchOutcome(m, byId) {
    if (!m || !m.sides?.home || !m.sides?.away) return { winnerTeam: null, loserTeam: null };
    const homeTeam = byId.get(m.sides.home.teamId) || null;
    const awayTeam = byId.get(m.sides.away.teamId) || null;
    if (m.winner === 'HOME') return { winnerTeam: homeTeam, loserTeam: awayTeam };
    if (m.winner === 'AWAY') return { winnerTeam: awayTeam, loserTeam: homeTeam };
    return { winnerTeam: null, loserTeam: null };
  }

  function toSideSlot(side, isWinner, showScore, byId) {
    const t = side && byId.get(side.teamId);
    if (!t) return makeTeamSlot(null, { placeholder: '球队待定', sub: '等待 ESPN 更新' });
    return makeTeamSlot(t, {
      points: showScore && isFiniteNum(side.points) ? side.points : null,
      isWinner,
    });
  }

  function liveMatchCard(id, label, note, m, byId, tone = 'default') {
    const showScore =
      m.winner !== 'UNDECIDED' ||
      (isFiniteNum(m.sides.home?.points) && m.sides.home.points > 0) ||
      (isFiniteNum(m.sides.away?.points) && m.sides.away.points > 0);
    return {
      id,
      kind: 'match',
      label,
      tone,
      note,
      top: toSideSlot(m.sides.home, m.winner === 'HOME', showScore, byId),
      bottom: toSideSlot(m.sides.away, m.winner === 'AWAY', showScore, byId),
    };
  }

  function slotFromTeamOrWait(team, placeholder, sub) {
    return team ? makeTeamSlot(team) : makeTeamSlot(null, { placeholder, sub });
  }

  function buildPlan(teams, settings, currentPeriod) {
    if (!settings || settings.teamCount !== 7) return null;
    const seeds = buildSeeds(teams, settings.teamCount);
    if (!seeds) return null;

    const regWeeks = Number.isInteger(settings.regularSeasonWeeks)
      ? settings.regularSeasonWeeks
      : 14;
    const first = regWeeks + 1;
    const projected = !Number.isInteger(currentPeriod) || currentPeriod <= regWeeks;

    const byId = new Map(seeds.map((t) => [t.id, t]));
    const byRank = new Map(seeds.map((t) => [t.rank, t]));
    const seed = (r) => byRank.get(r) || null;
    const rankOf = (id) => byId.get(id)?.rank ?? 99;
    const consolation = Array.isArray(settings.consolationMatchups)
      ? settings.consolationMatchups
      : [];

    const w15Active = !projected ? activeGamesForPeriod(consolation, first, rankOf) : [];
    const w16Active = !projected ? activeGamesForPeriod(consolation, first + 1, rankOf) : [];
    const w17Active = !projected ? activeGamesForPeriod(consolation, first + 2, rankOf) : [];
    const hasLiveW15 = w15Active.length === 4;
    const hasLiveW16 = w16Active.length === 4;
    const hasLiveW17 = w17Active.length === 4;

    const r1ByeTeam = hasLiveW15 ? findByeTeam(seeds, w15Active) || seed(8) : seed(8);
    const r1Specs = [
      {
        id: 'c-r1-1',
        label: '排位赛 1 · 9 VS 10',
        note: '胜者进顶组（保级）· 败者打次轮 1',
        pair: [9, 10],
      },
      {
        id: 'c-r1-2',
        label: '排位赛 2 · 11 VS 12',
        note: '胜者进次轮 1 · 败者下沉次轮 2',
        pair: [11, 12],
      },
      {
        id: 'c-r1-3',
        label: '排位赛 3 · 13 VS 14',
        note: '胜者进次轮 2 · 败者进保级半决赛',
        pair: [13, 14],
      },
      {
        id: 'c-r1-4',
        label: '保级首轮 · 15 VS 16',
        note: '胜者进保级半决赛 · 败者落入垫底轮空',
        pair: [15, 16],
      },
    ];
    const r1Slots = [
      {
        id: 'c-r1-0',
        kind: 'bye',
        label: '首轮轮空 · 第八种子',
        tone: 'bye',
        note: 'BYE · 直接晋级 W16 顶组（提前保级）',
        top: makeTeamSlot(r1ByeTeam),
        bottom: null,
      },
      ...r1Specs.map((spec, idx) =>
        hasLiveW15
          ? liveMatchCard(spec.id, spec.label, spec.note, w15Active[idx], byId)
          : {
              id: spec.id,
              kind: 'match',
              label: spec.label,
              tone: 'default',
              note: spec.note,
              top: makeTeamSlot(seed(spec.pair[0])),
              bottom: makeTeamSlot(seed(spec.pair[1])),
            }
      ),
    ];

    const r1Out = hasLiveW15 ? w15Active.map((m) => matchOutcome(m, byId)) : [{}, {}, {}, {}];
    const r2Specs = [
      {
        id: 'c-r2-0',
        label: '第 8 名资格战',
        note: '胜者锁定 #8 · 败者争 #9 / #10',
        top: makeTeamSlot(r1ByeTeam),
        bottom: slotFromTeamOrWait(r1Out[0].winnerTeam, '9 / 10 对阵胜者', '首轮结束后确定'),
      },
      {
        id: 'c-r2-1',
        label: '次轮排位战 1',
        note: '胜者争 #9 / #10 · 败者争 #11 / #12',
        top: slotFromTeamOrWait(r1Out[0].loserTeam, '9 / 10 对阵败者', '首轮结束后确定'),
        bottom: slotFromTeamOrWait(r1Out[1].winnerTeam, '11 / 12 对阵胜者', '首轮结束后确定'),
      },
      {
        id: 'c-r2-2',
        label: '次轮排位战 2',
        note: '胜者争 #11 / #12 · 败者进 #13/#14 生死战',
        top: slotFromTeamOrWait(r1Out[1].loserTeam, '11 / 12 对阵败者', '首轮结束后确定'),
        bottom: slotFromTeamOrWait(r1Out[2].winnerTeam, '13 / 14 对阵胜者', '首轮结束后确定'),
      },
      {
        id: 'c-r2-3',
        label: '保级半决赛',
        note: '胜者进 #13/#14 生死战 · 败者进 #15/#16 垫底战',
        top: slotFromTeamOrWait(r1Out[2].loserTeam, '13 / 14 对阵败者', '首轮结束后确定'),
        bottom: slotFromTeamOrWait(r1Out[3].winnerTeam, '15 / 16 对阵胜者', '首轮结束后确定'),
      },
    ];
    const r2ByeTeam = hasLiveW16 ? findByeTeam(seeds, w16Active) : r1Out[3].loserTeam || null;
    const r2Slots = [
      ...r2Specs.map((spec, idx) =>
        hasLiveW16
          ? liveMatchCard(spec.id, spec.label, spec.note, w16Active[idx], byId)
          : {
              id: spec.id,
              kind: 'match',
              label: spec.label,
              tone: 'default',
              note: spec.note,
              top: spec.top,
              bottom: spec.bottom,
            }
      ),
      {
        id: 'c-r2-4',
        kind: 'bye',
        label: '垫底待定席 · 轮空',
        tone: 'relegation',
        note: 'BYE · 已落入降级区，W17 争 #15 / #16',
        top: slotFromTeamOrWait(r2ByeTeam, '15 / 16 对阵败者', '首轮负后进入垫底战'),
        bottom: null,
      },
    ];

    const r2Out = hasLiveW16 ? w16Active.map((m) => matchOutcome(m, byId)) : [{}, {}, {}, {}];
    const r3ByeTeam = hasLiveW17 ? findByeTeam(seeds, w17Active) : r2Out[0].winnerTeam || null;
    const r3Specs = [
      {
        id: 'c-r3-1',
        label: '第 9 / 10 名排位赛',
        tone: 'default',
        note: '双方均已保级 · 争夺第 9 名',
        top: slotFromTeamOrWait(r2Out[0].loserTeam, 'W16 顶组败者', '次轮结束后确定'),
        bottom: slotFromTeamOrWait(r2Out[1].winnerTeam, 'W16 次轮 1 胜者', '次轮结束后确定'),
      },
      {
        id: 'c-r3-2',
        label: '第 11 / 12 名排位赛',
        tone: 'default',
        note: '双方均已保级 · 争夺第 11 名',
        top: slotFromTeamOrWait(r2Out[1].loserTeam, 'W16 次轮 1 败者', '次轮结束后确定'),
        bottom: slotFromTeamOrWait(r2Out[2].winnerTeam, 'W16 次轮 2 胜者', '次轮结束后确定'),
      },
      {
        id: 'c-r3-3',
        label: '🔥 第 13 / 14 名 · 保级终极生死战',
        tone: 'climax',
        note: '胜者 #13 保级 · 败者 #14 降级',
        top: slotFromTeamOrWait(r2Out[2].loserTeam, 'W16 次轮 2 败者', '次轮结束后确定'),
        bottom: slotFromTeamOrWait(r2Out[3].winnerTeam, 'W16 保级半决赛胜者', '次轮结束后确定'),
      },
      {
        id: 'c-r3-4',
        label: '第 15 / 16 名 · 垫底排位赛',
        tone: 'relegation',
        note: '双方均已降级 · 争夺第 15 名',
        top: slotFromTeamOrWait(r2Out[3].loserTeam, 'W16 保级半决赛败者', '次轮结束后确定'),
        bottom: slotFromTeamOrWait(r2ByeTeam, '15 / 16 首轮败者', 'W16 轮空直接落位'),
      },
    ];
    const r3Slots = [
      {
        id: 'c-r3-0',
        kind: 'bye',
        label: '最终第 8 名 · 收官轮空',
        tone: 'bye',
        note: '排位赛头名 · 已锁定 #8（保级安全）',
        top: slotFromTeamOrWait(r3ByeTeam, 'W16 顶组胜者', '第 8 名最终锁定'),
        bottom: null,
      },
      ...r3Specs.map((spec, idx) =>
        hasLiveW17
          ? liveMatchCard(spec.id, spec.label, spec.note, w17Active[idx], byId, spec.tone)
          : {
              id: spec.id,
              kind: 'match',
              label: spec.label,
              tone: spec.tone,
              note: spec.note,
              top: spec.top,
              bottom: spec.bottom,
            }
      ),
    ];

    const badge = projected
      ? '当前排名推演 · 尚未锁定'
      : hasLiveW15
        ? '排位与保级赛进行中'
        : '等待 ESPN 排位赛程';
    const intro = projected
      ? `<strong>第 8 名轮空 · 相邻种子两两捉对 · 决出 #8–#16 最终名次</strong><span>如果常规赛以当前排名结束，第 ${regWeeks} 周后将按以下相邻排位天梯展开，最终第 14–16 名降级。</span>`
      : hasLiveW15
        ? '<strong>第 8 名轮空 · 相邻捉对厮杀 · 第 13 / 14 名生死战定最后保级名额</strong><span>已同步 ESPN 排位赛实际对阵与比分；每轮胜者保位或上行、败者下沉一档，第 14–16 名降级。</span>'
        : '<strong>第 8 名轮空 · 相邻种子排位赛制</strong><span>正在等待 ESPN 更新本周排位赛对阵，以下暂按常规赛种子推演，第 14–16 名降级。</span>';

    return {
      projected,
      hasLiveW15,
      badge,
      intro,
      weeks: [first, first + 1, first + 2],
      rounds: [r1Slots, r2Slots, r3Slots],
    };
  }

  return { buildPlan };
})();
if (typeof module !== 'undefined') module.exports = JFFLConsolationLadder;
