/* Matchup detail dialog, slot duel grid, roster breakdown, and team modal. */
(function (root) {
  'use strict';

  const u = root.JFFLUtils || {};
  const esc =
    u.esc ||
    ((v) =>
      String(v ?? '').replace(
        /[&<>"']/g,
        (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
      ));
  const fixed =
    u.fixed || ((n) => (typeof n === 'number' && Number.isFinite(n) ? n.toFixed(2) : '—'));
  const stamp = u.stamp || ((v) => String(v || ''));
  const tzLabel = u.tzLabel || (() => '本地时间');
  const avatar =
    u.avatar || ((_url, name) => `<span>${esc(String(name || '').slice(0, 1))}</span>`);
  const images = u.images || (() => {});
  const $ = (s) => (typeof document !== 'undefined' ? document.querySelector(s) : null);

  const states = { pending: '未计分', progress: '未结算', final: '已结束' };
  const injuries = {
    ACTIVE: '',
    QUESTIONABLE: '出战存疑',
    DOUBTFUL: '大概率缺席',
    OUT: '缺阵',
    INJURY_RESERVE: '伤病储备',
    IR: '伤病储备',
    SUSPENSION: '停赛',
  };
  const stats = {
    3: '传球码数',
    4: '传球达阵',
    18: '传球 400+ 码奖励',
    19: '传球 2 分转换',
    20: '传球被抄截',
    24: '冲球码数',
    25: '冲球达阵',
    26: '冲球 2 分转换',
    42: '接球码数',
    43: '接球达阵',
    44: '接球 2 分转换',
    53: '接球次数',
    57: '接球 200+ 码奖励',
    63: '掉球回攻达阵',
    64: '被擒杀',
    68: '掉球',
    72: '丢失球权',
    77: '射门命中 (40-49 码)',
    80: '射门命中 (0-39 码)',
    83: '射门命中',
    85: '射门未中',
    86: '附加分命中',
    88: '附加分未中',
    89: 'D/ST 零封对手',
    90: 'D/ST 失 1-6 分',
    91: 'D/ST 失 7-13 分',
    92: 'D/ST 失 14-17 分',
    93: '封堵回攻达阵',
    95: '抄截',
    96: '掉球回收',
    97: '封堵踢球',
    98: '安全分',
    99: '擒杀',
    101: '开球回攻达阵',
    102: '弃踢回攻达阵',
    103: '抄截回攻达阵',
    104: '掉球回攻达阵',
    106: '制造掉球',
    107: '助攻擒抱',
    108: '独立擒抱',
    109: '总擒抱',
    113: '破坏传球',
    114: '开球回攻码数',
    115: '弃踢回攻码数',
    122: 'D/ST 失 18-27 分',
    123: 'D/ST 失 28-34 分',
    124: 'D/ST 失 35-45 分',
    125: 'D/ST 失 46+ 分',
    128: 'D/ST 失码 <100',
    129: 'D/ST 失码 100-199',
    130: 'D/ST 失码 200-299',
    131: 'D/ST 失码 300-349',
    132: 'D/ST 失码 350-399',
    133: 'D/ST 失码 400-449',
    134: 'D/ST 失码 450-499',
    135: 'D/ST 失码 500-549',
    136: 'D/ST 失码 550+',
    198: '射门命中 (50-59 码)',
    201: '射门命中 (60+ 码)',
    206: '防守 2 分回攻',
    209: '防守 1 分安全分',
  };

  const validNum = (n) => typeof n === 'number' && Number.isFinite(n);
  const cents = (n) => Math.round(Number(n.toFixed(2)) * 100);
  const projRank = (p) => (validNum(p?.projected) ? p.projected : -Infinity);
  const byProjDesc = (a, b) =>
    projRank(b) - projRank(a) || String(a?.name || '').localeCompare(String(b?.name || ''));

  function playerPerformance(p) {
    if (!validNum(p.points))
      return validNum(p.projected)
        ? {
            tone: 'projected',
            label: '预计',
            description: `比赛尚未开始，显示 ESPN 预计分 ${p.projected.toFixed(2)}，并非已完赛成绩；赛后同步后自动替换为实际得分`,
          }
        : { tone: 'neutral', label: '', description: '实际得分尚未提供' };
    if (!validNum(p.projected))
      return { tone: 'neutral', label: '', description: '预计得分尚未提供，暂不比较' };
    const delta = (cents(p.points) - cents(p.projected)) / 100;
    return delta > 0
      ? {
          tone: 'up',
          label: `▲ +${delta.toFixed(2)}`,
          description: `实际得分高于预计 ${delta.toFixed(2)} 分`,
        }
      : delta < 0
        ? {
            tone: 'down',
            label: `▼ ${delta.toFixed(2)}`,
            description: `实际得分低于预计 ${Math.abs(delta).toFixed(2)} 分`,
          }
        : { tone: 'neutral', label: '持平', description: '实际得分与预计持平' };
  }

  const shownPoints = (p) =>
    !validNum(p.points) && validNum(p.projected) ? p.projected : p.points;

  function performanceClass(p) {
    const perf = playerPerformance(p);
    return perf.tone === 'up'
      ? 'sd-up'
      : perf.tone === 'down'
        ? 'sd-down'
        : perf.tone === 'projected'
          ? 'sd-projected'
          : '';
  }

  function player(p) {
    const performance = playerPerformance(p);
    const injury = injuries[p.injuryStatus] ?? p.injuryStatus;
    const bye = p.nflTeam && (root.byeTeams instanceof Set ? root.byeTeams.has(p.nflTeam) : false);
    const meta = [p.nflTeam || 'FA', p.position].filter(Boolean).join(' · ');
    const parts = Object.entries(p.scoringContributions || {}).filter(([, v]) => v !== 0);
    const pending = performance.tone === 'projected';
    const value = shownPoints(p);
    const breakdown = pending
      ? '颜色规则：绿色 ▲ 表示实际得分高于预计，红色 ▼ 表示低于预计，与预计持平不着色。'
      : p.points === null || p.points === undefined
        ? 'ESPN 尚未提供该球员本赛周的实际得分。'
        : `本周得分：${fixed(p.points)}${parts.length ? '<ul>' + parts.map(([k, v]) => `<li>${esc(stats[k] || '统计项 ' + k)}：${fixed(v)} 分</li>`).join('') + '</ul>' : ''}`;
    return `<details class="player-row"><summary><span class="slot">${esc(p.slot)}</span>${avatar(p.photo, p.name, 'player-photo')}<span class="player-name"><b>${esc(p.name)}</b><small>${esc(meta)}${bye ? ' <em>轮空</em>' : ''}${injury ? ` <em>${esc(injury)}</em>` : ''}</small></span><span class="player-number">${fixed(p.projected)}</span><strong class="player-number player-actual performance-${performance.tone}" title="${esc(performance.description)}" aria-label="${pending ? '预计得分' : '实际得分'} ${fixed(value)}；${esc(performance.description)}"><span>${fixed(value)}</span>${performance.label ? `<small class="player-performance">${esc(performance.label)}</small>` : ''}</strong></summary><div class="player-breakdown"><div class="performance-${performance.tone}">${esc(performance.description)}。${pending ? '' : `比较基准：本次 ESPN 快照的球员预计得分 ${fixed(p.projected)}。`}</div>${breakdown}<span>按联盟自定义规则，直接使用 ESPN 计分结果。</span></div></details>`;
  }

  function orderStarters(players, rosterSlots) {
    const slots =
      Array.isArray(rosterSlots) && rosterSlots.length
        ? rosterSlots
        : root.JFFLStandings?.resolveLeagueRules?.(root.league)?.rosterSlots || [];
    if (!slots.length) return [...players].sort(byProjDesc);
    const pool = {};
    for (const p of players) {
      const s = String(p?.slot || '');
      (pool[s] = pool[s] || []).push(p);
    }
    for (const list of Object.values(pool)) list.sort(byProjDesc);
    const ordered = [];
    for (const s of slots) {
      const hit = pool[s]?.shift();
      if (hit) ordered.push(hit);
    }
    const leftovers = Object.values(pool).flat().sort(byProjDesc);
    return [...ordered, ...leftovers];
  }

  function roster(t) {
    const managerFn = root.manager || ((x) => (x.managers || []).map((m) => m.name).join(' / '));
    return `<div class="roster-team"><div class="roster-title">${avatar(t.logo, t.name)}<div><h4>${esc(t.name)}</h4><p>${esc(managerFn(t))}</p></div></div><p class="roster-performance-note"><span class="performance-projected">灰色＝预计分（未开赛）</span><span class="performance-up">▲ 高于预计</span><span class="performance-down">▼ 低于预计</span> · 差值 = 实际 − 预计。比赛尚未开始时显示预计分（灰色），赛后同步后自动替换为实际得分；缺失数据不标色。</p>${[
      'starter',
      'bench',
      'ir',
    ]
      .map((g) => {
        const a = (t.roster || []).filter((p) => p.group === g);
        if (!a.length) return '';
        const list = g === 'starter' ? orderStarters(a) : [...a].sort(byProjDesc);
        return `<div class="roster-group-title"><b>${{ starter: '首发阵容', bench: '替补席', ir: '伤病储备' }[g]} · ${a.length}</b><span>预计</span><span>得分/预计</span></div>${list.map(player).join('')}`;
      })
      .join('')}</div>`;
  }

  function fitWideDetailBlocks() {
    if (!$('#detail')?.open) return;
    const scroll = $('#detail-content .sd-scroll'),
      grid = scroll && scroll.querySelector('.sd-grid');
    if (!scroll || !grid) return;
    const avail = Math.max(1, scroll.clientWidth),
      base = 900;
    grid.style.transform = '';
    scroll.style.height = '';
    grid.style.zoom = String(Math.min(1, (avail * 2) / base));
  }

  function show(html, label) {
    $('#detail-content').innerHTML = html;
    $('#detail .eyebrow').textContent = label;
    $('#detail').showModal();
    $('#detail').scrollTop = 0;
    images();
    fitWideDetailBlocks();
  }

  function side(s) {
    const byIdFn = root.byId || (() => null);
    const managerFn = root.manager || ((x) => (x.managers || []).map((m) => m.name).join(' / '));
    const t = s && byIdFn(s.teamId);
    if (!t) return '<div>轮空</div>';
    return `<div>${avatar(t.logo, t.name)}<h3>${esc(t.name)}</h3><p>${esc(managerFn(t))}</p><strong>${fixed(s.points)}</strong><p>预计 ${fixed(s.projected)}</p></div>`;
  }

  function slotDuel(h, a) {
    const photo = (p) => (p ? avatar(p.photo, p.name, 'player-photo') : '');
    const byeSet = root.byeTeams || new Set();
    const statusTag = (p) => {
      const raw = p?.injuryStatus,
        map = {
          QUESTIONABLE: ['出战成疑', 'q'],
          DOUBTFUL: ['大概率缺席', 'd'],
          OUT: ['确定缺席', 'out'],
          INJURY_RESERVE: ['伤病储备', 'ir'],
          IR: ['伤病储备', 'ir'],
          SUSPENSION: ['停赛', 'out'],
        };
      const hit = raw && map[raw];
      const injury = hit
        ? `<span class="sd-status sd-status-${hit[1]}" title="ESPN 伤病状态：${esc(raw)}">${hit[0]}</span>`
        : '';
      const bye =
        p?.nflTeam && byeSet.has(p.nflTeam)
          ? '<span class="sd-status sd-status-bye" title="NFL 本周轮空">轮空</span>'
          : '';
      return injury + bye;
    };
    const nameCell = (p, away) =>
      p
        ? `<div class="sd-name${away ? ' away' : ''}"><b>${esc(p.name)}</b><small>${esc([p.nflTeam || 'FA', p.position].filter(Boolean).join(' · '))}${statusTag(p)}</small></div>`
        : '<div class="sd-name sd-empty">—</div>';
    const ptsCell = (p) =>
      p
        ? `<div class="sd-pts ${performanceClass(p)}" title="${esc(playerPerformance(p).description)}">${fixed(shownPoints(p))}</div>`
        : '<div class="sd-pts sd-empty">—</div>';
    const shortName = (t) => t?.abbrev || t?.name || '—';
    const teamMark = (t) => avatar(t?.logo, shortName(t), 'sd-team-logo');
    const verdictMark = (t, d, tag) =>
      `<div class="sd-verdict">${teamMark(t)}<b>${esc(shortName(t))}</b>${tag === '暂领先' ? `<span class="sd-verdict-tag">暂领先</span>` : `<em>+${d.toFixed(2)}</em>${tag ? `<span class="sd-verdict-tag">${tag}</span>` : ''}`}</div>`;
    const verdict = (ap, hp) => {
      if (!h || !a) return '<div class="sd-verdict sd-verdict-wait">轮空</div>';
      if (!ap && !hp) return '<div class="sd-verdict sd-verdict-wait">待计分</div>';
      const aHasActual = validNum(ap?.points);
      const hHasActual = validNum(hp?.points);
      const aVal = aHasActual ? ap.points : validNum(ap?.projected) ? ap.projected : !ap ? 0 : null;
      const hVal = hHasActual ? hp.points : validNum(hp?.projected) ? hp.projected : !hp ? 0 : null;
      if (validNum(aVal) && validNum(hVal)) {
        const diffCents = cents(aVal) - cents(hVal);
        const bothActual = aHasActual && hHasActual;
        if (diffCents === 0) {
          return `<div class="sd-verdict sd-verdict-tie">${bothActual ? '平手 (TIE)' : '预计平手'}</div>`;
        }
        return verdictMark(
          diffCents > 0 ? a : h,
          Math.abs(diffCents) / 100,
          bothActual ? '' : '预计'
        );
      }
      if (validNum(aVal) || validNum(hVal)) {
        return verdictMark(validNum(aVal) ? a : h, validNum(aVal) ? aVal : hVal, '暂领先');
      }
      return '<div class="sd-verdict sd-verdict-wait">待计分</div>';
    };
    const slots = root.JFFLStandings.resolveLeagueRules(root.league).rosterSlots;
    const groupBySlot = (team) => {
      const pool = {};
      for (const p of team?.roster || []) {
        if (p.group !== 'starter') continue;
        const key = String(p.slot || '');
        (pool[key] = pool[key] || []).push(p);
      }
      for (const list of Object.values(pool)) list.sort(byProjDesc);
      return pool;
    };
    const hPool = groupBySlot(h);
    const aPool = groupBySlot(a);
    const rows = slots
      .map((s) => {
        const hp = hPool[s]?.shift() || null;
        const ap = aPool[s]?.shift() || null;
        return `<div class="sd-row"><div class="sd-photo">${photo(ap)}</div>${nameCell(ap, true)}${ptsCell(ap)}<div class="sd-slot">${esc(s)}</div>${verdict(ap, hp)}${ptsCell(hp)}${nameCell(hp, false)}<div class="sd-photo">${photo(hp)}</div></div>`;
      })
      .join('');
    const plainRow = (ap, hp) =>
      `<div class="sd-row sd-plain"><div class="sd-photo">${photo(ap)}</div>${nameCell(ap, true)}${ptsCell(ap)}<div class="sd-slot-plain"></div><div class="sd-verdict-plain"></div>${ptsCell(hp)}${nameCell(hp, false)}<div class="sd-photo">${photo(hp)}</div></div>`;
    const groupRows = (label, group) => {
      const ar = (a?.roster || []).filter((p) => p.group === group),
        hr = (h?.roster || []).filter((p) => p.group === group);
      if (!ar.length && !hr.length) return '';
      const n = Math.max(ar.length, hr.length);
      return `<div class="sd-group"><div class="sd-group-title">${label}</div>${Array.from({ length: n }, (_, i) => plainRow(ar[i], hr[i])).join('')}</div>`;
    };
    return `<section class="slot-duel friend-only" hidden><h3>逐槽位对决</h3><div class="sd-scroll" tabindex="0"><div class="sd-grid" role="table"><div class="sd-row sd-head" role="row"><div>客队球员</div><div>客队首发</div><div>得分/预计</div><div>槽位</div><div>对决判定</div><div>得分/预计</div><div>主队首发</div><div>主队球员</div></div>${rows}${groupRows('Bench', 'bench')}${groupRows('IR', 'ir')}</div></div></section>`;
  }

  function openMatch(id) {
    const leagueData = root.league;
    const matchList = root.matches || [];
    const byIdFn = root.byId || (() => null);
    const m = matchList.find((x) => x.id === id),
      h = m.sides.home && byIdFn(m.sides.home.teamId),
      a = m.sides.away && byIdFn(m.sides.away.teamId),
      winner = m.winner === 'HOME' ? h : m.winner === 'AWAY' ? a : null;
    show(
      `<div class="detail-score">${side(m.sides.away)}<span>WEEK ${leagueData.week}<br>${states[m.status]}</span>${side(m.sides.home)}</div>${m.status === 'final' ? `<p class="result-line">${winner ? esc(winner.name) + ' 获胜' : '平局'}</p>` : ''}<p class="section-note">快照：${stamp(leagueData.syncedAt)}（${tzLabel(leagueData.syncedAt)}）。点击球员查看得分明细；“—”表示 ESPN 尚未提供数据。</p>${slotDuel(h, a)}<div class="detail-rosters">${a ? roster(a) : ''}${h ? roster(h) : ''}</div>${root.JFFLFusion.dstHtml(m)}`,
      'MATCHUP DETAIL · ESPN'
    );
    root.JFFLFusion.decorate(
      $('#detail-content'),
      root.JFFLPbpChart.displayMatch(m, leagueData),
      stamp
    );
    $('#detail-content').dataset.openMatchId = String(id);
  }

  function openTeam(id) {
    const leagueData = root.league;
    const byIdFn = root.byId || (() => null);
    const managerFn = root.manager || ((x) => (x.managers || []).map((m) => m.name).join(' / '));
    const nicknameFn = root.nickname || (() => '');
    const st = root.JFFLStandings;
    delete $('#detail-content').dataset.openMatchId;
    const t = byIdFn(id);
    if (!t) return;
    const regularSeasonComplete =
      leagueData.oddsModel?.status === 'ready' && leagueData.oddsModel.remainingGames === 0;
    const q = t.qualification || {};
    const playoffLocked = Boolean(
      regularSeasonComplete || q.playoffClinched || q.divisionClinched || q.eliminated
    );
    const divisionLocked = Boolean(regularSeasonComplete || q.divisionClinched || q.eliminated);
    const modelNote = regularSeasonComplete
      ? `常规赛已结束，以上为最终席位结果（${stamp(leagueData.oddsModel?.sourceAsOf)}）。`
      : `基于 ${stamp(leagueData.oddsModel?.sourceAsOf)} 的快照；不代表锁定或出局。`;
    show(
      `<div class="team-profile"><h2>${esc(t.name)}</h2><p>经理：${esc(managerFn(t))}</p><p>ESPN 昵称：${esc(nicknameFn(t) || '未提供')}</p><p>排名 ${t.rank ?? '—'} · ${t.wins} 胜 ${t.losses} 负 ${t.ties} 平</p><p>总得分 ${fixed(t.pointsFor)} · 总失分 ${fixed(t.pointsAgainst)}</p>${leagueData.oddsModel?.status === 'ready' ? `<div class="team-model-summary"><b>JFFL 模型估计</b><p>晋级概率 ${esc(st.oddsLabel(t.playoffOdds, { locked: playoffLocked }))} · 分区冠军 ${esc(st.oddsLabel(t.divisionTitleOdds, { locked: divisionLocked }))}</p><p>最可能战绩 ${st.recordText(t.projectedRecord)} · 平均预期胜场 ${fixed(t.expectedWins)}</p><small>${modelNote}</small></div>` : ''}</div><p class="section-note">第 ${leagueData.week} 周 · ${stamp(leagueData.syncedAt)}（${tzLabel(leagueData.syncedAt)}）</p>${roster(t)}`,
      'TEAM & ROSTER · ESPN'
    );
  }

  const api = {
    playerPerformance,
    shownPoints,
    performanceClass,
    player,
    orderStarters,
    roster,
    fitWideDetailBlocks,
    slotDuel,
    openMatch,
    openTeam,
  };

  root.JFFLMatchDetail = api;
  root.slotDuel = slotDuel;
  root.openMatch = openMatch;
  root.openTeam = openTeam;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
