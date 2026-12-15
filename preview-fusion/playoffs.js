'use strict';
function renderPlayoffs() {
  const settings = league.playoffs,
    root = document.querySelector('#playoff-bracket');
  if (!settings || settings.teamCount !== 7) {
    document.querySelector('#playoff-badge').textContent = '赛制待确认';
    document.querySelector('#playoff-intro').textContent =
      '当前数据未包含适用于此对阵图的七队季后赛设置。';
    root.innerHTML = '';
    return;
  }
  const seeds = [...teams]
    .filter((t) => Number.isInteger(t.rank) && t.rank > 0)
    .sort((a, b) => a.rank - b.rank)
    .slice(0, 7);
  if (seeds.length !== 7 || new Set(seeds.map((t) => t.rank)).size !== 7) {
    document.querySelector('#playoff-badge').textContent = '等待完整种子排名';
    document.querySelector('#playoff-intro').textContent = 'ESPN 当前排名尚不足以生成季后赛形势。';
    root.innerHTML = '';
    return;
  }
  const seed = (n) => seeds.find((t) => t.rank === n),
    first = settings.regularSeasonWeeks + 1;
  const week = (p) => {
    const a = settings.matchupPeriods?.[p];
    return a?.length ? `WEEK ${a.join(' / ')}` : `第 ${p} 轮`;
  };
  const official = settings.officialMatchups || [],
    projected = league.matchupPeriod <= settings.regularSeasonWeeks;
  const teamRow = (t, extra = '', isWinner = false) =>
    `<button class="bracket-team${isWinner ? ' is-winner' : ''}" data-playoff-team="${t.id}" aria-label="查看${esc(t.name)}的球队详情"><span class="bracket-seed">${t.rank}</span>${avatar(t.logo, t.name)}<span class="bracket-name"><b>${esc(t.name)}</b><small>${esc(manager(t))}</small></span>${extra ? `<span class="bracket-score">${extra}</span>` : ''}</button>`;
  const empty = (name, sub) =>
    `<div class="bracket-team bracket-placeholder"><span class="bracket-seed">—</span><span class="bracket-name"><b>${esc(name)}</b><small>${esc(sub)}</small></span></div>`;
  const card = (label, rows, cls = '') =>
    `<div class="bracket-game ${cls}"><div class="bracket-game-label">${label}</div>${rows}</div>`;
  const scheduled = (period) =>
    official.filter((m) => m.matchupPeriod === period && m.sides.home && m.sides.away);
  const actualCard = (m, label, cls = '') =>
    card(
      label,
      ['home', 'away']
        .map((k) => {
          const t = byId(m.sides[k].teamId);
          const showScore =
            m.winner !== 'UNDECIDED' ||
            (typeof m.sides[k].points === 'number' && m.sides[k].points > 0);
          const isWinner = m.winner === k.toUpperCase();
          return t
            ? teamRow(t, showScore ? fixed(m.sides[k].points) : '', isWinner)
            : empty('球队待定', '等待 ESPN 更新');
        })
        .join(''),
      cls
    );
  let firstCards;
  if (!projected && scheduled(first).length === 3) {
    const round = scheduled(first),
      ids = new Set(round.flatMap((m) => [m.sides.home.teamId, m.sides.away.teamId]));
    const bye = seeds.find((t) => !ids.has(t.id));
    firstCards =
      (bye
        ? card(
            '首轮轮空 · 直接晋级半决赛',
            teamRow(bye) + '<div class="bye-note">BYE · 第一种子</div>',
            'bracket-bye'
          )
        : card('首轮轮空', empty('球队待定', '等待 ESPN 确认'), 'bracket-bye')) +
      round.map((m, i) => actualCard(m, `外卡赛 ${i + 1}`)).join('');
  } else {
    firstCards =
      card(
        '首轮轮空 · 第一种子',
        teamRow(seed(1)) + '<div class="bye-note">BYE · 直接晋级半决赛</div>',
        'bracket-bye'
      ) +
      [
        [4, 5],
        [3, 6],
        [2, 7],
      ]
        .map(([a, b], i) =>
          card(`外卡赛 ${i + 1} · ${a} VS ${b}`, teamRow(seed(a)) + teamRow(seed(b)))
        )
        .join('');
  }
  const semi = scheduled(first + 1),
    final = scheduled(first + 2);
  const semiRows =
    semi.length === 2
      ? semi.map((m, i) => actualCard(m, `半决赛 ${i + 1}`)).join('')
      : [
          card(
            '半决赛 1',
            teamRow(seed(1)) +
              empty(
                settings.reseed ? '晋级球队中最低种子' : '4 / 5 对阵胜者',
                settings.reseed ? '首轮结束后按种子重新配对' : '首轮结束后确定'
              )
          ),
          card(
            '半决赛 2',
            empty(
              settings.reseed ? '其余晋级球队 · 较高种子' : '2 / 7 对阵胜者',
              '首轮结束后确定'
            ) +
              empty(
                settings.reseed ? '其余晋级球队 · 较低种子' : '3 / 6 对阵胜者',
                '首轮结束后确定'
              )
          ),
        ].join('');
  const trophy =
    '<svg class="bracket-trophy" viewBox="0 0 64 64" fill="none" aria-hidden="true"><path d="M20 9h24v17c0 10-5 16-12 16S20 36 20 26V9Z M20 15H10v8c0 8 5 12 13 12 M44 15h10v8c0 8-5 12-13 12 M32 42v12 M22 55h20 M18 60h28" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const finalCard = final.length
    ? actualCard(final[0], 'JFFL 冠军赛', 'bracket-final')
    : card(
        'JFFL 冠军赛',
        empty('半决赛 1 胜者', '席位待定') + empty('半决赛 2 胜者', '席位待定'),
        'bracket-final'
      );
  document.querySelector('#playoff-badge').textContent = projected
    ? '当前排名推演 · 尚未锁定'
    : '季后赛进行中';
  document.querySelector('#playoff-intro').innerHTML =
    `<strong>7 支球队 · 1 个轮空席位 · 1 座冠军奖杯</strong><span>${projected ? `如果常规赛以当前排名结束，首轮将形成以下对阵。常规赛至第 ${settings.regularSeasonWeeks} 周结束。` : '已生成的对阵以 ESPN 数据为准，后续席位等待赛果。'}</span>`;
  root.innerHTML = `<p class="bracket-scroll-hint">左右滑动，查看完整晋级路线</p><div class="bracket-scroll" tabindex="0" role="region" aria-label="季后赛晋级图，可左右滚动"><div class="bracket-board"><div class="bracket-head bracket-head-first"><span>${week(first)}</span><h3>外卡赛</h3></div><div class="bracket-head bracket-head-semi"><span>${week(first + 1)}</span><h3>半决赛</h3></div><div class="bracket-head bracket-head-final"><span>${week(first + 2)}</span><h3>冠军赛</h3></div><div class="bracket-round bracket-round-first">${firstCards}</div><div class="bracket-join bracket-reseed"><svg viewBox="0 0 110 560" preserveAspectRatio="none" aria-hidden="true"><path d="M0 64H35V280H55 M0 208H35 M0 352H35 M0 496H35V280 M55 280H75V192H110 M75 280V400H110"/></svg><span class="reseed-tag">${settings.reseed ? '重新排位' : '晋级配对'}</span></div><div class="bracket-round bracket-round-semi">${semiRows}</div><div class="bracket-join bracket-to-final"><svg viewBox="0 0 60 560" preserveAspectRatio="none" aria-hidden="true"><path d="M0 192H30V296H60 M0 400H30V296"/></svg></div><div class="bracket-round bracket-round-final"><div class="championship-mark">${trophy}<span>THE FINAL</span></div>${finalCard}<div class="championship-caption">巨蟒橄榄球范特西联盟<span>2026 CHAMPIONSHIP</span></div></div></div></div>`;
  document.querySelector('#playoff-footnote').innerHTML =
    `<span class="playoff-rule">${settings.reseed ? '重新排位规则' : '晋级规则'}</span>${settings.reseed ? '第一种子在半决赛迎战首轮晋级球队中的最低种子，其余两队交锋。' : '第一种子迎战 4 / 5 对阵胜者，另两组首轮胜者交锋。'}<span class="playoff-source">依据 ESPN 当前种子排位与赛制 · 数据时间 ${stamp(league.syncedAt)}（北京时间）${projected ? ' · 此图不代表球队已锁定季后赛资格。' : ''}</span>`;
  root
    .querySelectorAll('[data-playoff-team]')
    .forEach((b) => (b.onclick = () => openTeam(+b.dataset.playoffTeam)));
  images();
  renderConsolation();
}

function renderConsolation() {
  const root = document.querySelector('#consolation-bracket'),
    badge = document.querySelector('#consolation-badge'),
    intro = document.querySelector('#consolation-intro'),
    footnote = document.querySelector('#consolation-footnote');
  if (!root || !badge || !intro || !footnote) return;
  const settings = league.playoffs;
  const plan =
    typeof JFFLConsolationLadder !== 'undefined'
      ? JFFLConsolationLadder.buildPlan(teams, settings, league.matchupPeriod)
      : null;
  if (!plan) {
    badge.textContent = '等待完整排名';
    intro.textContent = '当前数据尚不足以生成 #8–#16 排位与保级赛程树。';
    root.innerHTML = '';
    footnote.innerHTML = '';
    return;
  }

  const weekLabel = (p) => {
    const a = settings.matchupPeriods?.[p];
    return a?.length ? `WEEK ${a.join(' / ')}` : `第 ${p} 轮`;
  };
  const slotRow = (slot) => {
    if (!slot) return '';
    if (!slot.team) {
      const rankLabel = Number.isInteger(slot.ladderRank) ? slot.ladderRank : '—';
      return `<div class="bracket-team bracket-placeholder"><span class="bracket-seed">${rankLabel}</span><span class="bracket-name"><b>${esc(slot.placeholder)}</b><small>${esc(slot.sub)}</small></span></div>`;
    }
    const t = slot.team;
    const rankLabel = Number.isInteger(slot.ladderRank) ? slot.ladderRank : t.rank;
    const score = typeof slot.points === 'number' ? fixed(slot.points) : '';
    return `<button class="bracket-team${slot.isWinner ? ' is-winner' : ''}" data-playoff-team="${t.id}" aria-label="查看${esc(t.name)}的球队详情"><span class="bracket-seed">${rankLabel}</span>${avatar(t.logo, t.name)}<span class="bracket-name"><b>${esc(t.name)}</b><small>${esc(manager(t))}</small></span>${score ? `<span class="bracket-score">${score}</span>` : ''}</button>`;
  };
  const card = (slot) => {
    const toneClass =
      slot.tone === 'bye'
        ? 'bracket-bye'
        : slot.tone === 'climax'
          ? 'bracket-climax'
          : slot.tone === 'relegation'
            ? 'bracket-relegation'
            : '';
    const body =
      slot.kind === 'bye'
        ? `${slotRow(slot.top)}<div class="bye-note consolation-note">${esc(slot.note)}</div>`
        : `${slotRow(slot.top)}${slotRow(slot.bottom)}<div class="consolation-note">${esc(slot.note)}</div>`;
    return `<div class="bracket-game consolation-game ${toneClass}"><div class="bracket-game-label">${esc(slot.label)}</div>${body}</div>`;
  };

  const join1 =
    '<svg viewBox="0 0 84 716" preserveAspectRatio="none" aria-hidden="true">' +
    '<path class="join-win" d="M0 46H84 M0 186H54V88H84 M0 332H54V234H84 M0 478H54V380H84 M0 624H54V526H84"/>' +
    '<path class="join-drop" d="M0 234H28V198H84 M0 380H28V344H84 M0 526H28V490H84 M0 672H28V636H84"/>' +
    '</svg>';
  const join2 =
    '<svg viewBox="0 0 84 716" preserveAspectRatio="none" aria-hidden="true">' +
    '<path class="join-win" d="M0 46H84 M0 186H54V234H84 M0 332H54V380H84 M0 478H54V526H84"/>' +
    '<path class="join-drop" d="M0 88H28V198H84 M0 234H28V344H84 M0 380H28V490H84 M0 526H28V636H84 M0 630H54V672H84"/>' +
    '</svg>';

  const r1Html = plan.rounds[0].map(card).join('');
  const r2Html = plan.rounds[1].map(card).join('');
  const r3Html = plan.rounds[2].map(card).join('');

  badge.textContent = plan.badge;
  intro.innerHTML = plan.intro;
  root.innerHTML =
    '<div class="consolation-legend"><span><i class="legend-line is-win"></i>实线：胜者保位 / 上行（含 #8 首轮轮空）</span><span><i class="legend-line is-drop"></i>虚线：败者下沉一档</span><span><i class="legend-dot is-climax"></i>保级半决赛 / 最终保级决战</span><span><i class="legend-dot is-rel"></i>第 14–16 名降级区</span></div>' +
    '<p class="bracket-scroll-hint">左右滑动，查看完整排位与保级路线</p>' +
    `<div class="bracket-scroll" tabindex="0" role="region" aria-label="排位与保级赛程树，可左右滚动"><div class="bracket-board consolation-board"><div class="bracket-head bracket-head-first"><span>${weekLabel(plan.weeks[0])}</span><h3>首轮排位赛</h3></div><div class="bracket-head bracket-head-semi"><span>${weekLabel(plan.weeks[1])}</span><h3>晋级与保级次轮</h3></div><div class="bracket-head bracket-head-final"><span>${weekLabel(plan.weeks[2])}</span><h3>最终定级与生死战</h3></div><div class="bracket-round consolation-round consolation-round-1">${r1Html}</div><div class="bracket-join consolation-join consolation-join-1">${join1}</div><div class="bracket-round consolation-round consolation-round-2">${r2Html}</div><div class="bracket-join consolation-join consolation-join-2">${join2}</div><div class="bracket-round consolation-round consolation-round-3">${r3Html}</div></div></div>`;
  footnote.innerHTML = `<span class="playoff-rule">排位与降级规则</span>第 8 名首轮轮空提前保级；第 9–16 名按相邻阶梯式对阵（次轮 #8 vs 9/10胜、9/10败 vs 11/12胜，以此类推），第 15/16 名仍有三连胜逆袭保级机会，最终第 14–16 名降级至新手盟。<span class="playoff-source">本站锁定常规赛种子并按阶梯规则自主推进（仅精确匹配 ESPN 赛果，未匹配场次暂不更新） · 数据时间 ${stamp(league.syncedAt)}（北京时间）${plan.projected ? ' · 当前为常规赛排名推演，未锁定最终对阵。' : ''}</span>`;
  root
    .querySelectorAll('[data-playoff-team]')
    .forEach((b) => (b.onclick = () => openTeam(+b.dataset.playoffTeam)));
  images();
}
