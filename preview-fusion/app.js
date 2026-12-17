'use strict';
let league,
  teams = [],
  matches = [],
  filter = 'all',
  _standingsView = 'overall';
const $ = (s) => document.querySelector(s);
const esc = (v) =>
  String(v ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
  );
const fixed = (n) => (typeof n === 'number' && Number.isFinite(n) ? n.toFixed(2) : '—');
const stamp = (v) =>
  v
    ? new Intl.DateTimeFormat('zh-CN', {
        timeZone: 'Asia/Shanghai',
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      }).format(new Date(v))
    : '未提供';
const manager = (t) => t.managers.map((m) => m.name).join(' / ');
const nickname = (t) =>
  t.managers
    .map((m) => m.nickname)
    .filter(Boolean)
    .join(' / ');
const byId = (id) => teams.find((t) => t.id === id);
const states = { pending: '未计分', progress: '未结算', final: '已结束' };
function avatar(url, name, cls = 'avatar') {
  return `<span class="${cls}"><span>${esc(name.slice(0, 1))}</span>${url && /^(https:\/\/|assets\/)/.test(url) ? `<img src="${esc(url)}" alt="${esc(name)}" loading="lazy" referrerpolicy="no-referrer">` : ''}</span>`;
}
function images() {
  document.querySelectorAll('.avatar img,.player-photo img').forEach((img) => {
    if (img.dataset.bound) return;
    img.dataset.bound = '1';
    img.addEventListener('error', () => {
      img.hidden = true;
    });
    if (img.complete && !img.naturalWidth) img.hidden = true;
  });
}
function _line(s, win) {
  if (!s) return '<p>轮空</p>';
  const t = byId(s.teamId);
  return `<div class="match-team">${avatar(t.logo, t.name)}<div class="team-name"><b>${esc(t.name)}</b><small>${esc(manager(t))}</small></div><span class="score ${win ? 'winner' : ''}">${fixed(s.points)}</span></div>`;
}
function renderMatches() {
  const list = matches.filter((m) => filter === 'all' || m.status === filter);
  $('#matches').innerHTML = list.length
    ? list
        .map((m) =>
          JFFLMatchCard.render(m, { byId, avatar, manager, nickname, week: league.week, stamp })
        )
        .join('')
    : '<p class="empty-state">此状态下暂无对阵。</p>';
  $('#match-count').textContent = `显示 ${list.length} 组对阵`;
  document
    .querySelectorAll('[data-match]')
    .forEach((b) => (b.onclick = () => openMatch(+b.dataset.match)));
  images();
}
function rankTeam(t) {
  return `<button class="team-link" data-team="${t.id}">${avatar(t.logo, t.name)}<span class="team-name"><span class="standings-team-title"><b>${esc(t.name)}</b>${t.abbrev ? ` <span class="team-abbrev">(${esc(t.abbrev)})</span>` : ''}</span><small>${esc(manager(t))}</small></span></button>`;
}
function winRate(t) {
  return typeof t.winRate === 'number' ? (t.winRate * 100).toFixed(1) + '%' : '—';
}
const rankNumber = (n) => (typeof n === 'number' && Number.isFinite(n) ? n.toFixed(1) : '—');
function recordText(r) {
  return r && Number.isInteger(r.wins) && Number.isInteger(r.losses)
    ? `${r.wins} - ${r.losses}${r.ties ? ' - ' + r.ties : ''}`
    : '—';
}
function streakText(t) {
  const s = t.streak;
  if (!s || !s.streakLength) return '近期：—';
  return `近期：${{ WIN: 'W', LOSS: 'L', TIE: 'T' }[s.streakType] || '—'}${s.streakLength}`;
}
function standingsHead() {
  return (
    '<tr>' +
    [
      '种子',
      '球队 (Team)',
      '所属分区 / 分区战绩',
      '总战绩 / 胜率 / 近况',
      '总得分 PF / 失分 PA',
      '模型预计终局',
      '季后赛概率 / 分区冠',
      '当前席位',
    ]
      .map((x) => `<th scope="col">${x}</th>`)
      .join('') +
    '</tr>'
  );
}
function oddsLabel(p) {
  if (typeof p !== 'number' || !Number.isFinite(p)) return '—';
  if (p < 0.01) return '<1%';
  if (p > 0.99) return '>99%';
  return Math.round(p * 100) + '%';
}
function oddsClass(p) {
  return typeof p !== 'number'
    ? 'unavailable-value'
    : p >= 0.8
      ? 'odds-high'
      : p >= 0.4
        ? 'odds-medium'
        : 'odds-low';
}
function renderModelNote() {
  const model = league.oddsModel,
    ready = model?.status === 'ready';
  $('#model-status').textContent = ready
    ? `JFFL 模型估计 · 数据截至 ${stamp(model.sourceAsOf)}（北京时间）。概率为估计值；席位锁定与出局另按战绩边界判断。`
    : '概率暂不可用：' + (model?.reason || '等待完整数据');
  $('#model-details').hidden = !ready;
  if (ready) {
    const exact = model.method === 'exact-enumeration';
    $('#model-run-note').textContent =
      `每次更新共${exact ? '精确枚举' : '抽样模拟'} ${model.simulations.toLocaleString()} 个全联盟赛季结局，所有球队共享这批结局。当前保留 ${model.completedGames} 场已结算赛果，推演 ${model.remainingGames} 场未结算对局。计算时间：${stamp(model.computedAt)}（北京时间）。${exact ? '精确枚举无抽样误差；' : '抽样误差的近似95%范围最大约 ±' + model.maxMonteCarlo95HalfWidth + ' 个百分点；'}不包含模型本身的预测误差。${model.partialWeek ? '本周已有比赛数据，尚未结算的 Fantasy 对局按胜负两种结局推演，并非实时胜率。' : ''}`;
  }
}
const DEFAULT_ROSTER_SLOTS = [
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
function resolveLeagueRules(data) {
  const rules = (data && data.rules) || {};
  const playoffs = (data && data.playoffs) || {};
  const divs = (data && data.divisions) || [];
  const teamCount = Array.isArray(data?.teams) ? data.teams.length : 16;
  const playoffTeams = Number(playoffs.teamCount || rules.playoffTeams || 7);
  const multiDivision =
    typeof rules.divisions === 'number'
      ? rules.divisions > 1
      : Array.isArray(divs)
        ? divs.length > 1
        : true;
  const hasSeparatePlayoffPeriods =
    playoffs.hasSeparatePlayoffPeriods !== undefined
      ? Boolean(playoffs.hasSeparatePlayoffPeriods)
      : rules.hasSeparatePlayoffPeriods !== undefined
        ? Boolean(rules.hasSeparatePlayoffPeriods)
        : true;
  const relRaw =
    rules.relegation !== undefined
      ? rules.relegation
      : data && data.relegation !== undefined
        ? data.relegation
        : undefined;
  const relegation =
    relRaw === undefined
      ? teamCount >= 16 && playoffTeams === 7
        ? { enabled: true, teams: 4, relegated: 3 }
        : null
      : relRaw;
  const relegationEnabled = Boolean(
    relegation && typeof relegation === 'object' && relegation.enabled !== false
  );
  const relegationTeams =
    relegationEnabled && typeof relegation.teams === 'number' ? relegation.teams : 4;
  const rosterSlots =
    Array.isArray(rules.rosterSlots) && rules.rosterSlots.length
      ? rules.rosterSlots
      : DEFAULT_ROSTER_SLOTS;
  const seatThresholds =
    rules.seatThresholds && typeof rules.seatThresholds === 'object' ? rules.seatThresholds : null;
  return {
    multiDivision,
    hasSeparatePlayoffPeriods,
    relegation,
    relegationEnabled,
    relegationTeams,
    rosterSlots,
    seatThresholds,
  };
}
function standingsRow(t) {
  const rules = resolveLeagueRules(league);
  const division = league.divisions?.find((d) => d.id === t.divisionId),
    delta =
      typeof t.pointsFor === 'number' && typeof t.pointsAgainst === 'number'
        ? t.pointsFor - t.pointsAgainst
        : null;
  const extra = JFFLFusion.advancement(t, stamp);
  const cutoff = t.rank === league.playoffs?.teamCount,
    relegationCutoff = rules.relegationEnabled && t.rank === teams.length - rules.relegationTeams,
    seat = JFFLSeatStatus.classify(t, {
      teamCount: teams.length,
      playoffPlaces: league.playoffs?.teamCount || 7,
      regularSeasonComplete:
        league.oddsModel?.status === 'ready' && league.oddsModel.remainingGames === 0,
      relegation: rules.relegation,
      thresholds: rules.seatThresholds,
      multiDivision: rules.multiDivision,
    });
  return `<tr class="${cutoff ? 'qualification-cutoff' : ''} ${relegationCutoff ? 'relegation-cutoff' : ''}"><td class="seed-cell">#${t.rank ?? '—'}</td><td>${rankTeam(t)}</td><td><strong>${esc(division?.name || '分区待确认')}</strong><small>分区 ${recordText(t.divisionRecord)}</small></td><td><strong>${recordText(t)}</strong> <span>(${winRate(t)})</span><small>${streakText(t)}</small></td><td><strong>${rankNumber(t.pointsFor)}</strong> / ${rankNumber(t.pointsAgainst)}<small class="${delta === null ? '' : delta >= 0 ? 'metric-positive' : 'metric-negative'}">净胜 ${delta === null ? '—' : (delta > 0 ? '+' : '') + rankNumber(delta)}</small></td><td><strong>${recordText(t.projectedRecord)}</strong><small>${typeof t.modelExpectedSeed === 'number' ? '平均种子 #' + t.modelExpectedSeed.toFixed(1) : '模型待更新'}</small></td><td><strong class="${oddsClass(t.playoffOdds)}">${esc(oddsLabel(t.playoffOdds))}</strong>${typeof t.playoffOdds === 'number' ? `<span class="odds-track" aria-hidden="true"><span style="width:${Math.max(0, Math.min(100, t.playoffOdds * 100))}%"></span></span>` : ''}<small>${rules.multiDivision ? '分区冠' : '头名'} ${esc(oddsLabel(t.divisionTitleOdds))}</small></td><td class="seat-cell ${extra ? 'has-advancement' : ''}"><span class="baseline-seat"><span class="seat-label seat-${seat.tone}" title="${esc(seat.reason)}"><span aria-hidden="true">${seat.icon}</span><span>${esc(seat.label)}</span></span><small>${esc(seat.detail)}</small></span>${extra ? `<span hidden class="friend-only">${extra}</span>` : ''}</td></tr>`;
}
function renderRanks() {
  const rules = resolveLeagueRules(league);
  const divTab = $('#tab-divisions');
  if (divTab) divTab.hidden = !rules.multiDivision;
  if (!rules.multiDivision && _standingsView === 'divisions') {
    _standingsView = 'overall';
    $('#panel-overall').hidden = false;
    $('#panel-divisions').hidden = true;
  }
  const q = $('#team-search').value.trim().toLowerCase(),
    match = (t) =>
      (t.name + ' ' + t.abbrev + ' ' + manager(t) + ' ' + nickname(t)).toLowerCase().includes(q);
  $('#standings-head').innerHTML = standingsHead();
  renderModelNote();
  $('#standings-rule').innerHTML = rules.hasSeparatePlayoffPeriods
    ? `🏁 <b>季后赛资格线</b>：前 ${league.playoffs?.teamCount ?? '—'} 名晋级<span class="context-muted">（常规赛 ${league.playoffs?.regularSeasonWeeks ?? '—'} 周，第 ${(league.playoffs?.regularSeasonWeeks ?? 0) + 1} 周开启季后赛）</span>`
    : `🏁 <b>优胜资格线</b>：前 ${league.playoffs?.teamCount ?? '—'} 名<span class="context-muted">（常规赛 ${league.playoffs?.regularSeasonWeeks ?? '—'} 周，常规赛结束即决出名次）</span>`;
  if (_standingsView === 'divisions') {
    const divisions = (league?.divisions || []).map((v) => ({
      ...v,
      teams: teams
        .filter((t) => t.divisionId === v.id)
        .sort((a, b) => (a.rank ?? 999) - (b.rank ?? 999)),
    }));
    const unassigned = teams.filter((t) => !divisions.some((v) => v.id === t.divisionId));
    if (unassigned.length) divisions.push({ id: 'unknown', name: '分区待确认', teams: unassigned });
    let visible = 0;
    $('#division-rankings').innerHTML = divisions
      .map((v) => {
        const members = v.teams.filter(match);
        if (!members.length) return '';
        visible += members.length;
        return `<article class="division-card" aria-labelledby="division-title-${v.id}"><div class="division-heading"><h3 id="division-title-${v.id}">${esc(v.name)}</h3><span>${q ? members.length + ' / ' : ''}${v.teams.length} 支球队</span></div><div class="division-table-scroll" tabindex="0" role="region" aria-label="${esc(v.name)}分区排名，可左右滚动"><table class="standings-table"><thead>${standingsHead()}</thead><tbody>${members.map(standingsRow).join('')}</tbody></table></div></article>`;
      })
      .join('');
    $('#division-empty').hidden = visible > 0;
  } else {
    const rows = teams.filter(match);
    $('#rankings').innerHTML = rows.map(standingsRow).join('');
    $('#empty').hidden = !!rows.length;
  }
  $('#ranking-note').textContent = '数据源头来自 ESPN。';
  document
    .querySelectorAll('#standings [data-team]')
    .forEach((b) => (b.onclick = () => openTeam(+b.dataset.team)));
  images();
}
function setStandingsView(view) {
  _standingsView = view;
  document.querySelectorAll('[data-standings-view]').forEach((b) => {
    const active = b.dataset.standingsView === view;
    b.setAttribute('aria-selected', String(active));
    b.tabIndex = active ? 0 : -1;
  });
  $('#panel-overall').hidden = view !== 'overall';
  $('#panel-divisions').hidden = view !== 'divisions';
  renderRanks();
}
const standingsTabs = Array.from(document.querySelectorAll('[data-standings-view]'));
standingsTabs.forEach((b, i) => {
  b.onclick = () => setStandingsView(b.dataset.standingsView);
  b.onkeydown = (e) => {
    let next;
    if (e.key === 'ArrowRight') next = (i + 1) % standingsTabs.length;
    else if (e.key === 'ArrowLeft') next = (i + standingsTabs.length - 1) % standingsTabs.length;
    else if (e.key === 'Home') next = 0;
    else if (e.key === 'End') next = standingsTabs.length - 1;
    else return;
    e.preventDefault();
    standingsTabs[next].focus();
    setStandingsView(standingsTabs[next].dataset.standingsView);
  };
});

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
function playerPerformance(p) {
  const valid = (n) => typeof n === 'number' && Number.isFinite(n);
  // 未开赛：无实际分块（points=null），得分栏改显预计分并标灰，不参与高低比较。
  if (!valid(p.points))
    return valid(p.projected)
      ? {
          tone: 'projected',
          label: '预计',
          description: `比赛尚未开始，显示 ESPN 预计分 ${p.projected.toFixed(2)}，并非已完赛成绩；赛后同步后自动替换为实际得分`,
        }
      : { tone: 'neutral', label: '', description: '实际得分尚未提供' };
  if (!valid(p.projected))
    return { tone: 'neutral', label: '', description: '预计得分尚未提供，暂不比较' };
  const cents = (n) => Math.round(Number(n.toFixed(2)) * 100),
    delta = (cents(p.points) - cents(p.projected)) / 100;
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
// 得分栏显示值：未开赛显示预计分（灰色），已开赛显示实际分。
const shownPoints = (p) =>
  !Number.isFinite(p.points) && Number.isFinite(p.projected) ? p.projected : p.points;
function player(p) {
  const performance = playerPerformance(p);
  const injury = injuries[p.injuryStatus] ?? p.injuryStatus;
  const parts = Object.entries(p.scoringContributions).filter(([, v]) => v !== 0);
  const pending = performance.tone === 'projected';
  const value = shownPoints(p);
  const breakdown = pending
    ? '颜色规则：绿色 ▲ 表示实际得分高于预计，红色 ▼ 表示低于预计，与预计持平不着色。'
    : p.points === null
      ? 'ESPN 尚未提供该球员本赛周的实际得分。'
      : `本周得分：${fixed(p.points)}${parts.length ? '<ul>' + parts.map(([k, v]) => `<li>${esc(stats[k] || '统计项 ' + k)}：${fixed(v)} 分</li>`).join('') + '</ul>' : ''}`;
  return `<details class="player-row"><summary><span class="slot">${esc(p.slot)}</span>${avatar(p.photo, p.name, 'player-photo')}<span class="player-name"><b>${esc(p.name)}</b><small>${esc(p.nflTeam)} · ${esc(p.position)}${injury ? ` <em>${esc(injury)}</em>` : ''}</small></span><span class="player-number">${fixed(p.projected)}</span><strong class="player-number player-actual performance-${performance.tone}" title="${esc(performance.description)}" aria-label="${pending ? '预计得分' : '实际得分'} ${fixed(value)}；${esc(performance.description)}"><span>${fixed(value)}</span>${performance.label ? `<small class="player-performance">${esc(performance.label)}</small>` : ''}</strong></summary><div class="player-breakdown"><div class="performance-${performance.tone}">${esc(performance.description)}。${pending ? '' : `比较基准：本次 ESPN 快照的球员预计得分 ${fixed(p.projected)}。`}</div>${breakdown}<span>按联盟自定义规则，直接使用 ESPN 计分结果。</span></div></details>`;
}
function orderStarters(players) {
  const flex = players.filter((p) => p.slot === 'FLEX' || p.slotId === 23);
  if (!flex.length) return players;
  const rest = players.filter((p) => p.slot !== 'FLEX' && p.slotId !== 23);
  let after = rest.map((p) => p.slot === 'TE' || p.slotId === 6).lastIndexOf(true);
  if (after < 0) after = rest.map((p) => ['QB', 'RB', 'WR'].includes(p.slot)).lastIndexOf(true);
  return [...rest.slice(0, after + 1), ...flex, ...rest.slice(after + 1)];
}
function roster(t) {
  return `<div class="roster-team"><div class="roster-title">${avatar(t.logo, t.name)}<div><h4>${esc(t.name)}</h4><p>${esc(manager(t))}</p></div></div><p class="roster-performance-note"><span class="performance-projected">灰色＝预计分（未开赛）</span><span class="performance-up">▲ 高于预计</span><span class="performance-down">▼ 低于预计</span> · 差值 = 实际 − 预计。比赛尚未开始时显示预计分（灰色），赛后同步后自动替换为实际得分；缺失数据不标色。</p>${[
    'starter',
    'bench',
    'ir',
  ]
    .map((g) => {
      const a = t.roster.filter((p) => p.group === g);
      return a.length
        ? `<div class="roster-group-title"><b>${{ starter: '首发阵容', bench: '替补席', ir: '伤病储备' }[g]} · ${a.length}</b><span>预计</span><span>得分/预计</span></div>${(g === 'starter' ? orderStarters(a) : a).map(player).join('')}`
        : '';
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
  const t = s && byId(s.teamId);
  if (!t) return '<div>轮空</div>';
  return `<div>${avatar(t.logo, t.name)}<h3>${esc(t.name)}</h3><p>${esc(manager(t))}</p><strong>${fixed(s.points)}</strong><p>预计 ${fixed(s.projected)}</p></div>`;
}
function slotDuel(h, a) {
  const valid = (n) => typeof n === 'number' && Number.isFinite(n);
  const photo = (p) => (p ? avatar(p.photo, p.name, 'player-photo') : '');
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
      p?.nflTeam && byeTeams.has(p.nflTeam)
        ? '<span class="sd-status sd-status-bye" title="NFL 本周轮空">轮空</span>'
        : '';
    return injury + bye;
  };
  const nameCell = (p, away) =>
    p
      ? `<div class="sd-name${away ? ' away' : ''}"><b>${esc(p.name)}</b><small>${esc(p.nflTeam)} · ${esc(p.position)}${statusTag(p)}</small></div>`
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
    const av = ap?.points,
      hv = hp?.points,
      pv = ap?.projected,
      qv = hp?.projected;
    const da = valid(av) && valid(hv) ? Math.abs(av - hv) : null;
    const dp = valid(pv) && valid(qv) ? Math.abs(pv - qv) : null;
    if (da !== null) {
      if (da < 0.005) return '<div class="sd-verdict sd-verdict-tie">平手 (TIE)</div>';
      return verdictMark(av > hv ? a : h, da, '');
    }
    if (dp !== null) {
      if (dp < 0.005) return '<div class="sd-verdict sd-verdict-tie">预计平手</div>';
      return verdictMark(pv > qv ? a : h, dp, '预计');
    }
    if (valid(av) || valid(hv))
      return verdictMark(valid(av) ? a : h, valid(av) ? av : hv, '暂领先');
    return '<div class="sd-verdict sd-verdict-wait">待计分</div>';
  };
  const slots = resolveLeagueRules(league).rosterSlots;
  const seen = {},
    rows = slots
      .map((s) => {
        const i = seen[s] || 0;
        seen[s] = i + 1;
        const hp = (h?.roster || []).filter((p) => p.group === 'starter' && p.slot === s)[i],
          ap = (a?.roster || []).filter((p) => p.group === 'starter' && p.slot === s)[i];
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
function openMatch(id) {
  const m = matches.find((m) => m.id === id),
    h = m.sides.home && byId(m.sides.home.teamId),
    a = m.sides.away && byId(m.sides.away.teamId),
    winner = m.winner === 'HOME' ? h : m.winner === 'AWAY' ? a : null;
  show(
    `<div class="detail-score">${side(m.sides.away)}<span>WEEK ${league.week}<br>${states[m.status]}</span>${side(m.sides.home)}</div>${m.status === 'final' ? `<p class="result-line">${winner ? esc(winner.name) + ' 获胜' : '平局'}</p>` : ''}<p class="section-note">快照：${stamp(league.syncedAt)}（北京时间）。点击球员查看得分明细；“—”表示 ESPN 尚未提供数据。</p>${slotDuel(h, a)}<div class="detail-rosters">${a ? roster(a) : ''}${h ? roster(h) : ''}</div>${JFFLFusion.dstHtml(m)}`,
    'MATCHUP DETAIL · ESPN'
  );
  JFFLFusion.decorate($('#detail-content'), JFFLPbpChart.displayMatch(m, league), stamp);
  $('#detail-content').dataset.openMatchId = String(id);
}
function openTeam(id) {
  delete $('#detail-content').dataset.openMatchId;
  const t = byId(id);
  show(
    `<div class="team-profile"><h2>${esc(t.name)}</h2><p>经理：${esc(manager(t))}</p><p>ESPN 昵称：${esc(nickname(t) || '未提供')}</p><p>排名 ${t.rank ?? '—'} · ${t.wins} 胜 ${t.losses} 负 ${t.ties} 平</p><p>总得分 ${fixed(t.pointsFor)} · 总失分 ${fixed(t.pointsAgainst)}</p>${league.oddsModel?.status === 'ready' ? `<div class="team-model-summary"><b>JFFL 模型估计</b><p>晋级概率 ${esc(oddsLabel(t.playoffOdds))} · 分区冠军 ${esc(oddsLabel(t.divisionTitleOdds))}</p><p>最可能战绩 ${recordText(t.projectedRecord)} · 平均预期胜场 ${fixed(t.expectedWins)}</p><small>基于 ${stamp(league.oddsModel.sourceAsOf)} 的快照；不代表锁定或出局。</small></div>` : ''}</div><p class="section-note">第 ${league.week} 周 · ${stamp(league.syncedAt)}（北京时间）</p>${roster(t)}`,
    'TEAM & ROSTER · ESPN'
  );
}
let leagueDataSource = 'static',
  byeTeams = new Set();
const leagueCache = {};
const byeWeeksCache = {};

function edgeApiEnabled() {
  try {
    return (
      Boolean(window.JFFL_ENABLE_EDGE_API) ||
      new URLSearchParams(location.search).get('edgeApi') === '1'
    );
  } catch {
    return Boolean(window.JFFL_ENABLE_EDGE_API);
  }
}

function seedEnabled() {
  try {
    return edgeApiEnabled() || new URLSearchParams(location.search).get('pbpSeed') === '1';
  } catch {
    return edgeApiEnabled();
  }
}

function debounce(fn, waitMs) {
  let timer = null;
  return (...args) => {
    if (timer !== null) clearTimeout(timer);
    timer = setTimeout(() => {
      timer = null;
      fn(...args);
    }, waitMs);
  };
}

function applyByeWeeks(data, week) {
  const list = data?.weeks?.[String(week)];
  byeTeams = new Set(Array.isArray(list) ? list : []);
}

async function fetchByeWeeksData(entry) {
  const slug = entry?.slug || 'elite';
  if (Object.prototype.hasOwnProperty.call(byeWeeksCache, slug)) {
    return byeWeeksCache[slug];
  }
  const urls = JFFLLeagueRegistry?.byeWeeksUrls
    ? JFFLLeagueRegistry.byeWeeksUrls(entry)
    : ['data/bye-weeks.json'];
  for (const url of urls) {
    try {
      const response = await fetch(url, { cache: 'no-cache' });
      if (!response.ok) continue;
      const data = await response.json();
      byeWeeksCache[slug] = data;
      return data;
    } catch {}
  }
  byeWeeksCache[slug] = null;
  return null;
}

async function loadByeWeeks(entry) {
  byeTeams = new Set();
  const data = await fetchByeWeeksData(entry);
  applyByeWeeks(data, league?.week);
}
async function loadSyncStatus(entry) {
  const host = $('#sync-health');
  if (!host) return;
  const statusUrl = JFFLLeagueRegistry?.syncStatusUrl
    ? JFFLLeagueRegistry.syncStatusUrl(entry)
    : 'data/sync-status.json';
  try {
    const response = await fetch(statusUrl, { cache: 'no-cache' });
    if (!response.ok) {
      host.hidden = true;
      host.innerHTML = '';
      return;
    }
    const data = await response.json();
    const html = JFFLDualSync?.renderHealth?.(data, stamp);
    if (!html) {
      host.hidden = true;
      host.innerHTML = '';
      return;
    }
    host.innerHTML = html;
    host.hidden = false;
  } catch {
    host.hidden = true;
    host.innerHTML = '';
  }
}
function runBackgroundPbpLoad(active, slug) {
  void JFFLPbpChart.loadSnapshot({ dataDir: active?.dataDir }).then(() => {
    if (!league || (JFFLLeagueRegistry?.getActive?.()?.slug || 'elite') !== slug) return;
    JFFLFusion.report(JFFLPbpChart.displayData(league), { stamp, openMatch });
    const current = $('#detail-content').dataset.openMatchId;
    if ($('#detail').open && current && matches.some((m) => m.id === Number(current)))
      openMatch(Number(current));
  });
}
function scheduleBackgroundPbpLoad(active, slug) {
  let immediate = false;
  try {
    immediate = new URLSearchParams(location.search).get('longreport') === '1';
  } catch {}
  if (immediate) {
    runBackgroundPbpLoad(active, slug);
    return;
  }
  const start = () => runBackgroundPbpLoad(active, slug);
  if (typeof window.requestIdleCallback === 'function') {
    window.requestIdleCallback(start, { timeout: 1200 });
  } else {
    setTimeout(start, 0);
  }
}
async function loadLeague(entry) {
  const active = entry || JFFLLeagueRegistry?.getActive?.();
  const slug = active?.slug || 'elite';
  if (leagueCache[slug]) {
    scheduleBackgroundPbpLoad(active, slug);
    return leagueCache[slug];
  }
  scheduleBackgroundPbpLoad(active, slug);
  const staticUrl = JFFLLeagueRegistry?.dataUrl
    ? JFFLLeagueRegistry.dataUrl(active, 'league.json')
    : 'data/league.json';
  const candidates =
    edgeApiEnabled() && (!active || active.dataDir === 'data')
      ? [
          ['/api/league', 'kv'],
          [staticUrl, 'static'],
        ]
      : [[staticUrl, 'static']];
  for (const [url, source] of candidates) {
    const controller = new AbortController(),
      timer = setTimeout(() => controller.abort(), 6000);
    try {
      const response = await fetch(url, { cache: 'no-cache', signal: controller.signal });
      if (!response.ok) continue;
      const data = await response.json();
      if (
        data.schemaVersion !== 1 ||
        !Array.isArray(data.teams) ||
        data.teams.length < 2 ||
        !Array.isArray(data.matchups) ||
        !data.matchups.length
      )
        continue;
      leagueDataSource = ['static', 'kv', 'kv+pbp'].includes(response.headers.get('X-Data-Source'))
        ? response.headers.get('X-Data-Source')
        : source;
      const seeded = seedEnabled() ? await JFFLFusion.loadSeed(data) : data;
      leagueCache[slug] = seeded;
      return seeded;
    } catch {
    } finally {
      clearTimeout(timer);
    }
  }
  throw Error('snapshot_unavailable');
}
function scheduleNote() {
  const phase = league.phase === 'closed' ? '上周收官' : '本周进行中';
  const source = leagueDataSource === 'static' ? '静态备份' : '边缘数据';
  return `${phase} · ${source} · 六个固定检查点；数据以最近同步时间为准，边缘传播约 1 分钟（另有最多 30 秒接口缓存）。重新打开或刷新页面可查看更新。概率模型保留原始时间；走势记录各检查点的真实胜率。`;
}
function applyLeagueBrand(entry, leagueData) {
  const leagueName = leagueData?.leagueName || entry?.name || '巨蟒橄榄球范特西联盟';
  const brandTitle = entry?.brand?.title || leagueName;
  const brandCode = entry?.brand?.code || 'JFFL';
  const established = entry?.brand?.established || 2026;
  const headerTitle = $('header .brand-title');
  if (headerTitle) {
    headerTitle.innerHTML = `${esc(brandTitle)}<small>${esc(brandCode)} · EST. ${esc(established)}</small>`;
  }
  const espnLink = $('#espn-league-link');
  const lid = leagueData?.leagueId || entry?.leagueId;
  if (espnLink && lid) {
    espnLink.setAttribute('href', `https://fantasy.espn.com/football/league?leagueId=${lid}`);
  }
  const teamCount = Array.isArray(leagueData?.teams) ? leagueData.teams.length : 0;
  if (teamCount > 0) {
    const heroTeamCount = $('#hero-team-count');
    if (heroTeamCount) heroTeamCount.textContent = String(teamCount);
    const heroTeamBadge = $('#hero-team-badge');
    if (heroTeamBadge) heroTeamBadge.textContent = `${teamCount} 支球队`;
  }
  if (leagueData?.season) {
    const heroSeason = $('#hero-season');
    if (heroSeason) heroSeason.textContent = `${leagueData.season} 赛季`;
  }
  $('#data-banner').innerHTML =
    `<span class="pill">ESPN 数据</span><span>${esc(leagueName)} · ${leagueData.season} 赛季 · 真实数据快照，非实时比分</span>`;
}
function renderLeagueSwitch(manifest, activeSlug) {
  const host = $('#league-switch');
  if (!host) return;
  const list = Array.isArray(manifest?.leagues) ? manifest.leagues : [];
  if (list.length <= 1) {
    host.hidden = true;
    host.innerHTML = '';
    return;
  }
  host.hidden = false;
  const activeEntry = list.find((item) => item.slug === activeSlug) || list[0];
  host.innerHTML =
    '<span class="ls-label">切换联盟</span>' +
    '<div class="ls-tabs" role="tablist" aria-label="联盟列表">' +
    list
      .map((item) => {
        const isActive = item.slug === activeSlug;
        return `<button type="button" class="ls-tab${isActive ? ' active' : ''}" role="tab" aria-selected="${isActive}" data-league-switch="${esc(item.slug)}">${esc(item.shortName || item.name)}</button>`;
      })
      .join('') +
    '</div>' +
    `<span class="ls-note">当前：${esc(activeEntry.name || activeEntry.slug)}</span>`;
  host.querySelectorAll('[data-league-switch]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const targetSlug = /** @type {HTMLElement} */ (btn).dataset.leagueSwitch;
      if (targetSlug && targetSlug !== activeSlug) void switchLeague(targetSlug);
    });
  });
}
async function renderLeagueData(entry, data, byeData) {
  league = data;
  teams = (league.teams || [])
    .slice()
    .sort((a, b) => (a.rank ?? 999) - (b.rank ?? 999) || (a.id || 0) - (b.id || 0));
  league.teams = teams;
  matches = league.matchups;
  filter = 'all';
  if (byeData !== undefined) {
    applyByeWeeks(byeData, league?.week);
  } else {
    await loadByeWeeks(entry);
  }
  applyLeagueBrand(entry, league);
  $('#week-title').innerHTML =
    `WEEK ${league.week} <span>${matches.every((m) => m.playoffTierType === 'NONE') ? '常规赛' : '季后赛'}</span>`;
  $('#week-stats').innerHTML =
    `<div><strong>${matches.length}</strong><span>组对阵</span></div><div><strong>${teams.length}</strong><span>支球队</span></div><div><strong>${matches.filter((m) => m.status === 'final').length}</strong><span>组已结束</span></div>`;
  $('#sync-note').innerHTML =
    `<span>最近同步：${stamp(league.syncedAt)}${league.lastSync?.checkpoint ? ' · 检查点 ' + esc(league.lastSync.checkpoint) : ''}</span><span>${esc(scheduleNote())}</span><small>页面时间：北京时间 UTC+8</small>`;
  $('#ranking-note').textContent =
    `按 ESPN 当前排位；累计战绩和总得分直接取自 ESPN。排名来源更新时间：${stamp(league.standingsUpdatedAt)}（北京时间）。点击球队查看经理昵称和完整阵容。`;
  $('.filters').innerHTML = [
    ['all', '全部'],
    ['final', '已结束'],
  ]
    .map(
      ([s, n]) =>
        `<button data-filter="${s}" class="${s === 'all' ? 'selected' : ''}" aria-pressed="${s === 'all'}">${n} ${s === 'all' ? matches.length : matches.filter((m) => m.status === s).length}</button>`
    )
    .join('');
  document.querySelectorAll('[data-filter]').forEach(
    (b) =>
      (b.onclick = () => {
        filter = b.dataset.filter;
        document.querySelectorAll('[data-filter]').forEach((x) => {
          x.classList.toggle('selected', x === b);
          x.setAttribute('aria-pressed', String(x === b));
        });
        renderMatches();
      })
  );
  renderMatches();
  renderRanks();
  renderPlayoffs();
  JFFLFusion.report(JFFLPbpChart.displayData(league), { stamp, openMatch });
  void loadSyncStatus(entry);
}
async function switchLeague(slug) {
  if (!JFFLLeagueRegistry) return;
  if ($('#detail')?.open) $('#detail').close();
  const nextEntry = JFFLLeagueRegistry.setActive(slug);
  JFFLLeagueRegistry.updateUrl(nextEntry.slug);
  renderLeagueSwitch(JFFLLeagueRegistry.getManifest(), nextEntry.slug);
  try {
    const [data, byeData] = await Promise.all([
      loadLeague(nextEntry),
      fetchByeWeeksData(nextEntry),
    ]);
    await renderLeagueData(nextEntry, data, byeData);
  } catch {
    $('#data-banner').textContent = `${nextEntry.name || nextEntry.slug} 数据暂时无法加载。`;
    $('#matches').innerHTML = '<p class="empty-state">数据加载失败。</p>';
  }
}
async function init() {
  try {
    const state = JFFLLeagueRegistry?.loadManifest
      ? await JFFLLeagueRegistry.loadManifest()
      : { manifest: null, active: null };
    if (state.manifest && state.active) {
      renderLeagueSwitch(state.manifest, state.active.slug);
    }
    const [data, byeData] = await Promise.all([
      loadLeague(state.active),
      fetchByeWeeksData(state.active),
    ]);
    await renderLeagueData(state.active, data, byeData);
  } catch {
    $('#data-banner').textContent = '联盟数据暂时无法加载，请刷新页面重试。';
    $('#matches').innerHTML = '<p class="empty-state">数据加载失败。</p>';
  }
}
$('#team-search').addEventListener('input', debounce(renderRanks, 120));
const dialog = $('#detail');
$('#close-dialog').onclick = () => dialog.close();
dialog.addEventListener('click', (e) => {
  if (e.target === dialog) {
    const r = dialog.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
      dialog.close();
  }
});
document
  .querySelectorAll('nav a')
  .forEach(
    (a) =>
      (a.onclick = () =>
        document.querySelectorAll('nav a').forEach((n) => n.classList.toggle('active', n === a)))
  );
init();
let _resizeRaf = null;
window.addEventListener(
  'resize',
  () => {
    if (_resizeRaf !== null) return;
    _resizeRaf = requestAnimationFrame(() => {
      _resizeRaf = null;
      fitWideDetailBlocks();
    });
  },
  { passive: true }
);
