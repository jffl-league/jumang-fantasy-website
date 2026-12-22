'use strict';
const JFFLConsolationLadder = (() => {
  const CONSOLATION_TIERS = new Set([
    'WINNERS_CONSOLATION_LADDER',
    'LOSERS_CONSOLATION_LADDER',
    'LOSERS_BRACKET',
    'CONSOLATION_LADDER',
  ]);

  function isFiniteNum(v) {
    return typeof v === 'number' && Number.isFinite(v);
  }

  function makeTeamSlot(team, opts = {}) {
    return {
      team: team || null,
      ladderRank: Number.isInteger(opts.ladderRank) ? opts.ladderRank : null,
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

  function findExactPairMatch(consolation, period, topTeam, bottomTeam) {
    if (!topTeam || !bottomTeam) return null;
    const match = (consolation || []).find((m) => {
      if (!m || m.matchupPeriod !== period) return false;
      if (m.playoffTierType && !CONSOLATION_TIERS.has(m.playoffTierType)) return false;
      const hid = m.sides?.home?.teamId;
      const aid = m.sides?.away?.teamId;
      if (hid == null || aid == null) return false;
      return (
        (hid === topTeam.id && aid === bottomTeam.id) ||
        (hid === bottomTeam.id && aid === topTeam.id)
      );
    });
    if (!match) return null;

    const home = match.sides.home;
    const away = match.sides.away;
    const topSide = home.teamId === topTeam.id ? home : away;
    const bottomSide = home.teamId === bottomTeam.id ? home : away;
    const topPts = isFiniteNum(topSide?.points) ? topSide.points : null;
    const bottomPts = isFiniteNum(bottomSide?.points) ? bottomSide.points : null;
    const showScore =
      match.winner !== 'UNDECIDED' ||
      (isFiniteNum(topPts) && topPts > 0) ||
      (isFiniteNum(bottomPts) && bottomPts > 0);
    let winnerTeam = null;
    let loserTeam = null;
    if (match.winner === 'HOME') {
      winnerTeam = home.teamId === topTeam.id ? topTeam : bottomTeam;
      loserTeam = home.teamId === topTeam.id ? bottomTeam : topTeam;
    } else if (match.winner === 'AWAY') {
      winnerTeam = away.teamId === topTeam.id ? topTeam : bottomTeam;
      loserTeam = away.teamId === topTeam.id ? bottomTeam : topTeam;
    }
    return {
      matched: true,
      topPts: showScore ? topPts : null,
      bottomPts: showScore ? bottomPts : null,
      winnerTeam,
      loserTeam,
    };
  }

  function buildMatchCard(
    spec,
    topTeam,
    bottomTeam,
    topPh,
    topSub,
    botPh,
    botSub,
    pairData,
    awaitingSync
  ) {
    const holdBack = Boolean(awaitingSync && topTeam && bottomTeam && !pairData);
    const winnerId = holdBack ? null : (pairData?.winnerTeam?.id ?? null);
    const topRank = Array.isArray(spec.ranks) ? spec.ranks[0] : null;
    const bottomRank = Array.isArray(spec.ranks) ? spec.ranks[1] : null;
    const topSlot = topTeam
      ? makeTeamSlot(topTeam, {
          ladderRank: topRank,
          points: holdBack ? null : (pairData?.topPts ?? null),
          isWinner: winnerId === topTeam.id,
        })
      : makeTeamSlot(null, { ladderRank: topRank, placeholder: topPh, sub: topSub });
    const bottomSlot = bottomTeam
      ? makeTeamSlot(bottomTeam, {
          ladderRank: bottomRank,
          points: holdBack ? null : (pairData?.bottomPts ?? null),
          isWinner: winnerId === bottomTeam.id,
        })
      : makeTeamSlot(null, { ladderRank: bottomRank, placeholder: botPh, sub: botSub });

    return {
      id: spec.id,
      kind: 'match',
      label: spec.label,
      tone: spec.tone || 'default',
      note: holdBack ? '等待 ESPN 同步本场对阵 · 暂不更新赛果' : spec.note,
      pendingSync: holdBack,
      top: topSlot,
      bottom: bottomSlot,
    };
  }

  function buildPlan(teams, settings, currentPeriod) {
    if (!settings || settings.teamCount !== 7) return null;
    const seeds = buildSeeds(teams, settings.teamCount);
    if (!seeds) return null;

    const regWeeks = Number.isInteger(settings.regularSeasonWeeks)
      ? settings.regularSeasonWeeks
      : 14;
    const first = regWeeks + 1;
    const w1 = first;
    const w2 = first + 1;
    const w3 = first + 2;
    const projected = !Number.isInteger(currentPeriod) || currentPeriod <= regWeeks;

    const byRank = new Map(seeds.map((t) => [t.rank, t]));
    const seed = (r) => byRank.get(r) || null;
    const consolation = Array.isArray(settings.consolationMatchups)
      ? settings.consolationMatchups
      : [];

    const seed8 = seed(8);

    // W15: #8 BYE + 9v10, 11v12, 13v14, 15v16
    const r1Specs = [
      {
        id: 'c-r1-1',
        label: '排位赛 1 · 9 VS 10',
        note: `胜者进 W${w2} 顶组（保级）· 败者打次轮 1`,
        pair: [9, 10],
        ranks: [9, 10],
      },
      {
        id: 'c-r1-2',
        label: '排位赛 2 · 11 VS 12',
        note: '胜者进次轮 1（保级）· 败者下沉次轮 2',
        pair: [11, 12],
        ranks: [11, 12],
      },
      {
        id: 'c-r1-3',
        label: '排位赛 3 · 13 VS 14',
        note: '胜者进次轮 2 · 败者进保级半决赛',
        pair: [13, 14],
        ranks: [13, 14],
      },
      {
        id: 'c-r1-4',
        label: '保级首轮 · 15 VS 16',
        note: `胜者进保级半决赛 · 败者直接降级（W${w2} 轮空）`,
        pair: [15, 16],
        ranks: [15, 16],
      },
    ];
    const r1Data = r1Specs.map((spec) =>
      projected
        ? null
        : findExactPairMatch(consolation, first, seed(spec.pair[0]), seed(spec.pair[1]))
    );
    const r1Slots = [
      {
        id: 'c-r1-0',
        kind: 'bye',
        label: '首轮轮空 · 第八种子',
        tone: 'bye',
        note: `BYE · 直接晋级 W${w2} 顶组（提前保级）`,
        top: makeTeamSlot(seed8, { ladderRank: 8 }),
        bottom: null,
      },
      ...r1Specs.map((spec, idx) =>
        buildMatchCard(
          spec,
          seed(spec.pair[0]),
          seed(spec.pair[1]),
          '球队待定',
          '等待数据',
          '球队待定',
          '等待数据',
          r1Data[idx],
          !projected && currentPeriod >= first
        )
      ),
    ];

    const r1Out = r1Data.map((d) => d || { winnerTeam: null, loserTeam: null });

    // W16: #8 vs W(9v10), L(9v10) vs W(11v12), L(11v12) vs W(13v14), L(13v14) vs W(15v16), L(15v16) BYE
    const r2Specs = [
      {
        id: 'c-r2-0',
        label: '第 8 名资格战',
        tone: 'bye',
        note: `胜者锁定 #8（W${w3} 轮空）· 败者争 #9 / #10`,
        ranks: [8, 9],
        top: seed8,
        topPh: '第八种子',
        topSub: '首轮轮空晋级',
        bottom: r1Out[0].winnerTeam,
        botPh: '9 / 10 对阵胜者',
        botSub: '首轮结束后确定',
      },
      {
        id: 'c-r2-1',
        label: '次轮排位战 1 · 均已保级',
        tone: 'default',
        note: '胜者争 #9 / #10 · 败者争 #11 / #12',
        ranks: [10, 11],
        top: r1Out[0].loserTeam,
        topPh: '9 / 10 对阵败者',
        topSub: '首轮结束后确定',
        bottom: r1Out[1].winnerTeam,
        botPh: '11 / 12 对阵胜者',
        botSub: '首轮结束后确定',
      },
      {
        id: 'c-r2-2',
        label: '次轮排位战 2',
        tone: 'default',
        note: '胜者争 #11 / #12（保级）· 败者进 #13/#14 生死战',
        ranks: [12, 13],
        top: r1Out[1].loserTeam,
        topPh: '11 / 12 对阵败者',
        topSub: '首轮结束后确定',
        bottom: r1Out[2].winnerTeam,
        botPh: '13 / 14 对阵胜者',
        botSub: '首轮结束后确定',
      },
      {
        id: 'c-r2-3',
        label: '保级半决赛',
        tone: 'climax',
        note: '胜者进 #13/#14 生死战 · 败者直接降级（#15）',
        ranks: [14, 15],
        top: r1Out[2].loserTeam,
        topPh: '13 / 14 对阵败者',
        topSub: '首轮结束后确定',
        bottom: r1Out[3].winnerTeam,
        botPh: '15 / 16 对阵胜者',
        botSub: '首轮结束后确定',
      },
    ];
    const r2Data = r2Specs.map((spec) =>
      projected ? null : findExactPairMatch(consolation, first + 1, spec.top, spec.bottom)
    );
    const r2Slots = [
      ...r2Specs.map((spec, idx) =>
        buildMatchCard(
          spec,
          spec.top,
          spec.bottom,
          spec.topPh,
          spec.topSub,
          spec.botPh,
          spec.botSub,
          r2Data[idx],
          !projected && currentPeriod >= first + 1
        )
      ),
      {
        id: 'c-r2-4',
        kind: 'bye',
        label: '垫底待定席 · 轮空',
        tone: 'relegation',
        note: `BYE · 已直接降级（#16），W${w3} 打 #15 / #16 排位赛`,
        top: r1Out[3].loserTeam
          ? makeTeamSlot(r1Out[3].loserTeam, { ladderRank: 16 })
          : makeTeamSlot(null, {
              ladderRank: 16,
              placeholder: '15 / 16 对阵败者',
              sub: '首轮负后进入垫底战',
            }),
        bottom: null,
      },
    ];

    const r2Out = r2Data.map((d) => d || { winnerTeam: null, loserTeam: null });

    // W17: W(W16 顶组) BYE, #9/#10, #11/#12, 🔥 #13/#14, #15/#16
    const r3Specs = [
      {
        id: 'c-r3-1',
        label: '第 9 / 10 名排位赛',
        tone: 'default',
        note: '双方均已保级 · 争夺第 9 名',
        ranks: [9, 10],
        top: r2Out[0].loserTeam,
        topPh: `W${w2} 顶组败者`,
        topSub: '次轮结束后确定',
        bottom: r2Out[1].winnerTeam,
        botPh: `W${w2} 次轮 1 胜者`,
        botSub: '次轮结束后确定',
      },
      {
        id: 'c-r3-2',
        label: '第 11 / 12 名排位赛',
        tone: 'default',
        note: '双方均已保级 · 争夺第 11 名',
        ranks: [11, 12],
        top: r2Out[1].loserTeam,
        topPh: `W${w2} 次轮 1 败者`,
        topSub: '次轮结束后确定',
        bottom: r2Out[2].winnerTeam,
        botPh: `W${w2} 次轮 2 胜者`,
        botSub: '次轮结束后确定',
      },
      {
        id: 'c-r3-3',
        label: '🔥 第 13 / 14 名 · 最终保级决战',
        tone: 'climax',
        note: '胜者 #13 惊险保级 · 败者 #14 降级至新手盟',
        ranks: [13, 14],
        top: r2Out[2].loserTeam,
        topPh: `W${w2} 次轮 2 败者`,
        topSub: '次轮结束后确定',
        bottom: r2Out[3].winnerTeam,
        botPh: `W${w2} 保级半决赛胜者`,
        botSub: '次轮结束后确定',
      },
      {
        id: 'c-r3-4',
        label: '第 15 / 16 名 · 垫底排位赛',
        tone: 'relegation',
        note: '双方均已降级 · 争夺最终第 15 名',
        ranks: [15, 16],
        top: r2Out[3].loserTeam,
        topPh: `W${w2} 保级半决赛败者`,
        topSub: '次轮结束后确定',
        bottom: r1Out[3].loserTeam,
        botPh: '15 / 16 首轮败者',
        botSub: `W${w2} 轮空直接落位`,
      },
    ];
    const r3Data = r3Specs.map((spec) =>
      projected ? null : findExactPairMatch(consolation, first + 2, spec.top, spec.bottom)
    );
    const r3Slots = [
      {
        id: 'c-r3-0',
        kind: 'bye',
        label: '最终第 8 名 · 收官轮空',
        tone: 'bye',
        note: '排位赛头名 · 已锁定最终 #8（保级安全）',
        top: r2Out[0].winnerTeam
          ? makeTeamSlot(r2Out[0].winnerTeam, { ladderRank: 8 })
          : makeTeamSlot(null, {
              ladderRank: 8,
              placeholder: `W${w2} 顶组胜者`,
              sub: '第 8 名最终锁定',
            }),
        bottom: null,
      },
      ...r3Specs.map((spec, idx) =>
        buildMatchCard(
          spec,
          spec.top,
          spec.bottom,
          spec.topPh,
          spec.topSub,
          spec.botPh,
          spec.botSub,
          r3Data[idx],
          !projected && currentPeriod >= first + 2
        )
      ),
    ];

    const r1Matched = r1Data.filter(Boolean).length;
    const r2Matched = r2Data.filter(Boolean).length;
    const r3Matched = r3Data.filter(Boolean).length;
    const hasLiveW15 = r1Matched === 4;
    const pendingSync =
      !projected && [...r1Slots, ...r2Slots, ...r3Slots].some((slot) => Boolean(slot.pendingSync));

    const badge = projected
      ? '当前排名推演 · 尚未锁定'
      : pendingSync
        ? '等待 ESPN 同步本周对阵'
        : '排位与保级赛进行中 · 本站锁定赛程';
    const intro = projected
      ? `<strong>第 8 名轮空 · 相邻种子阶梯交锋 · 决出 #8–#16 最终名次</strong><span>如果常规赛以当前排名结束，第 ${regWeeks} 周后将按以下阶梯式排位天梯展开，#15/#16 仍可通过三连胜逆袭保级，最终第 14–16 名降级。</span>`
      : pendingSync
        ? '<strong>第 8 名首轮轮空 · 相邻阶梯自主推进 · 部分场次等待 ESPN 对阵同步</strong><span>已锁定常规赛种子并按阶梯规则推进；与预期对阵尚未匹配的对局暂不更新赛果，待 ESPN 同步后自动填入。</span>'
        : `<strong>第 8 名首轮轮空 · 相邻阶梯自主推进 · 第 13 / 14 名决战定最后保级名额</strong><span>已锁定常规赛种子并按阶梯式规则自主推进 W${w1}–W${w3}（仅精确匹配 ESPN 赛果）；排名越高保级容错越大，第 14–16 名降级。</span>`;

    return {
      projected,
      hasLiveW15,
      matchedCounts: [r1Matched, r2Matched, r3Matched],
      pendingSync,
      badge,
      intro,
      weeks: [first, first + 1, first + 2],
      rounds: [r1Slots, r2Slots, r3Slots],
    };
  }

  return { buildPlan };
})();
if (typeof globalThis !== 'undefined') globalThis.JFFLConsolationLadder = JFFLConsolationLadder;
if (typeof module !== 'undefined') module.exports = JFFLConsolationLadder;
