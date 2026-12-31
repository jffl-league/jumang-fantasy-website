/* Standings table, division cards, playoff odds model note, and rule resolver. */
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
  const stamp = u.stamp || ((v) => String(v || ''));
  const tzLabel = u.tzLabel || (() => '本地时间');
  const avatar =
    u.avatar || ((_url, name) => `<span>${esc(String(name || '').slice(0, 1))}</span>`);
  const images = u.images || (() => {});
  const $ = (s) => (typeof document !== 'undefined' ? document.querySelector(s) : null);

  let _standingsView = 'overall';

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
      rules.seatThresholds && typeof rules.seatThresholds === 'object'
        ? rules.seatThresholds
        : null;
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

  const winRate = (t) => (typeof t.winRate === 'number' ? (t.winRate * 100).toFixed(1) + '%' : '—');
  const rankNumber = (n) => (typeof n === 'number' && Number.isFinite(n) ? n.toFixed(1) : '—');
  const tenths = (n) => Math.round(Number(n.toFixed(1)) * 10);
  const recordText = (r) =>
    r && Number.isInteger(r.wins) && Number.isInteger(r.losses)
      ? `${r.wins} - ${r.losses}${r.ties ? ' - ' + r.ties : ''}`
      : '—';
  const streakText = (t) => {
    const s = t.streak;
    if (!s || !s.streakLength) return '近期：—';
    return `近期：${{ WIN: 'W', LOSS: 'L', TIE: 'T' }[s.streakType] || '—'}${s.streakLength}`;
  };

  function oddsLabel(p, { locked = false } = {}) {
    if (typeof p !== 'number' || !Number.isFinite(p)) return '—';
    if (locked) {
      if (p <= 0) return '0%';
      if (p >= 1) return '100%';
    }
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

  function renderModelNote(leagueData) {
    const model = leagueData?.oddsModel,
      ready = model?.status === 'ready';
    const statusEl = $('#model-status');
    if (statusEl) {
      statusEl.textContent = ready
        ? `JFFL 模型估计 · 数据截至 ${stamp(model.sourceAsOf)}（${tzLabel(model.sourceAsOf)}）。概率为估计值；席位锁定与出局另按战绩边界判断。`
        : '概率暂不可用：' + (model?.reason || '等待完整数据');
    }
    const detailsEl = $('#model-details');
    if (detailsEl) detailsEl.hidden = !ready;
    if (ready && $('#model-run-note')) {
      const exact = model.method === 'exact-enumeration';
      $('#model-run-note').textContent =
        `每次更新共${exact ? '精确枚举' : '抽样模拟'} ${model.simulations.toLocaleString()} 个全联盟赛季结局，所有球队共享这批结局。当前保留 ${model.completedGames} 场已结算赛果，推演 ${model.remainingGames} 场未结算对局。计算时间：${stamp(model.computedAt)}（${tzLabel(model.computedAt)}）。${exact ? '精确枚举无抽样误差；' : '抽样误差的近似95%范围最大约 ±' + model.maxMonteCarlo95HalfWidth + ' 个百分点；'}不包含模型本身的预测误差。${model.partialWeek ? '本周已有比赛数据，尚未结算的 Fantasy 对局按胜负两种结局推演，并非实时胜率。' : ''}`;
    }
  }

  function rankTeam(t, managerFn) {
    return `<button class="team-link" data-team="${t.id}">${avatar(t.logo, t.name)}<span class="team-name"><span class="standings-team-title"><b>${esc(t.name)}</b>${t.abbrev ? ` <span class="team-abbrev">(${esc(t.abbrev)})</span>` : ''}</span><small>${esc(managerFn(t))}</small></span></button>`;
  }

  function standingsRow(t, ctx) {
    const leagueData = ctx?.league || root.league;
    const teamList = ctx?.teams || root.teams || [];
    const managerFn =
      ctx?.manager || root.manager || ((x) => (x.managers || []).map((m) => m.name).join(' / '));
    const rules = resolveLeagueRules(leagueData);
    const division = leagueData.divisions?.find((d) => d.id === t.divisionId),
      delta =
        typeof t.pointsFor === 'number' &&
        Number.isFinite(t.pointsFor) &&
        typeof t.pointsAgainst === 'number' &&
        Number.isFinite(t.pointsAgainst)
          ? (tenths(t.pointsFor) - tenths(t.pointsAgainst)) / 10
          : null;
    const extra = root.JFFLFusion?.advancement ? root.JFFLFusion.advancement(t, stamp) : '';
    const regularSeasonComplete =
      leagueData.oddsModel?.status === 'ready' && leagueData.oddsModel.remainingGames === 0;
    const q = t.qualification || {};
    const playoffLocked = Boolean(
      regularSeasonComplete || q.playoffClinched || q.divisionClinched || q.eliminated
    );
    const divisionLocked = Boolean(regularSeasonComplete || q.divisionClinched || q.eliminated);
    const cutoff = t.rank === leagueData.playoffs?.teamCount,
      relegationCutoff =
        rules.relegationEnabled && t.rank === teamList.length - rules.relegationTeams,
      seat = root.JFFLSeatStatus.classify(t, {
        teamCount: teamList.length,
        playoffPlaces: leagueData.playoffs?.teamCount || 7,
        regularSeasonComplete,
        relegation: rules.relegation,
        thresholds: rules.seatThresholds,
        multiDivision: rules.multiDivision,
      });
    return `<tr class="${cutoff ? 'qualification-cutoff' : ''} ${relegationCutoff ? 'relegation-cutoff' : ''}"><td class="seed-cell">#${t.rank ?? '—'}</td><td>${rankTeam(t, managerFn)}</td><td><strong>${esc(division?.name || '分区待确认')}</strong><small>分区 ${recordText(t.divisionRecord)}</small></td><td><strong>${recordText(t)}</strong> <span>(${winRate(t)})</span><small>${streakText(t)}</small></td><td><strong>${rankNumber(t.pointsFor)}</strong> / ${rankNumber(t.pointsAgainst)}<small class="${delta === null ? '' : delta >= 0 ? 'metric-positive' : 'metric-negative'}">净胜 ${delta === null ? '—' : (delta > 0 ? '+' : '') + rankNumber(delta)}</small></td><td><strong>${recordText(t.projectedRecord)}</strong><small>${typeof t.modelExpectedSeed === 'number' ? '平均种子 #' + t.modelExpectedSeed.toFixed(1) : '模型待更新'}</small></td><td><strong class="${oddsClass(t.playoffOdds)}">${esc(oddsLabel(t.playoffOdds, { locked: playoffLocked }))}</strong>${typeof t.playoffOdds === 'number' ? `<span class="odds-track" aria-hidden="true"><span style="width:${Math.max(0, Math.min(100, t.playoffOdds * 100))}%"></span></span>` : ''}<small>${rules.multiDivision ? '分区冠' : '头名'} ${esc(oddsLabel(t.divisionTitleOdds, { locked: divisionLocked }))}</small></td><td class="seat-cell ${extra ? 'has-advancement' : ''}"><span class="baseline-seat"><span class="seat-label seat-${seat.tone}" title="${esc(seat.reason)}"><span aria-hidden="true">${seat.icon}</span><span>${esc(seat.label)}</span></span><small>${esc(seat.detail)}</small></span>${extra ? `<span hidden class="friend-only">${extra}</span>` : ''}</td></tr>`;
  }

  function renderRanks(ctx) {
    const leagueData = ctx?.league || root.league;
    const teamList = ctx?.teams || root.teams || [];
    const managerFn =
      ctx?.manager || root.manager || ((x) => (x.managers || []).map((m) => m.name).join(' / '));
    const nicknameFn = ctx?.nickname || root.nickname || (() => '');
    const onOpenTeam = ctx?.openTeam || root.openTeam || (() => {});
    if (!leagueData) return;

    const rules = resolveLeagueRules(leagueData);
    const divTab = $('#tab-divisions');
    if (divTab) divTab.hidden = !rules.multiDivision;
    if (!rules.multiDivision && _standingsView === 'divisions') {
      _standingsView = 'overall';
      $('#panel-overall').hidden = false;
      $('#panel-divisions').hidden = true;
    }
    const q = ($('#team-search')?.value || '').trim().toLowerCase(),
      match = (t) =>
        (t.name + ' ' + t.abbrev + ' ' + managerFn(t) + ' ' + nicknameFn(t))
          .toLowerCase()
          .includes(q);
    $('#standings-head').innerHTML = standingsHead();
    renderModelNote(leagueData);
    $('#standings-rule').innerHTML = rules.hasSeparatePlayoffPeriods
      ? `🏁 <b>季后赛资格线</b>：前 ${leagueData.playoffs?.teamCount ?? '—'} 名晋级<span class="context-muted">（常规赛 ${leagueData.playoffs?.regularSeasonWeeks ?? '—'} 周，第 ${(leagueData.playoffs?.regularSeasonWeeks ?? 0) + 1} 周开启季后赛）</span>`
      : `🏁 <b>优胜资格线</b>：前 ${leagueData.playoffs?.teamCount ?? '—'} 名<span class="context-muted">（常规赛 ${leagueData.playoffs?.regularSeasonWeeks ?? '—'} 周，常规赛结束即决出名次）</span>`;

    const rowCtx = { league: leagueData, teams: teamList, manager: managerFn };
    if (_standingsView === 'divisions') {
      const divisions = (leagueData?.divisions || []).map((v) => ({
        ...v,
        teams: teamList
          .filter((t) => t.divisionId === v.id)
          .sort((a, b) => (a.rank ?? 999) - (b.rank ?? 999)),
      }));
      const unassigned = teamList.filter((t) => !divisions.some((v) => v.id === t.divisionId));
      if (unassigned.length)
        divisions.push({ id: 'unknown', name: '分区待确认', teams: unassigned });
      let visible = 0;
      $('#division-rankings').innerHTML = divisions
        .map((v) => {
          const members = v.teams.filter(match);
          if (!members.length) return '';
          visible += members.length;
          return `<article class="division-card" aria-labelledby="division-title-${v.id}"><div class="division-heading"><h3 id="division-title-${v.id}">${esc(v.name)}</h3><span>${q ? members.length + ' / ' : ''}${v.teams.length} 支球队</span></div><div class="division-table-scroll" tabindex="0" role="region" aria-label="${esc(v.name)}分区排名，可左右滚动"><table class="standings-table"><thead>${standingsHead()}</thead><tbody>${members.map((t) => standingsRow(t, rowCtx)).join('')}</tbody></table></div></article>`;
        })
        .join('');
      $('#division-empty').hidden = visible > 0;
    } else {
      const rows = teamList.filter(match);
      $('#rankings').innerHTML = rows.map((t) => standingsRow(t, rowCtx)).join('');
      $('#empty').hidden = !!rows.length;
    }
    $('#ranking-note').textContent = '数据源头来自 ESPN。';
    document
      .querySelectorAll('#standings [data-team]')
      .forEach((b) => (b.onclick = () => onOpenTeam(+b.dataset.team)));
    images();
  }

  function setStandingsView(view, ctx) {
    _standingsView = view;
    document.querySelectorAll('[data-standings-view]').forEach((b) => {
      const active = b.dataset.standingsView === view;
      b.setAttribute('aria-selected', String(active));
      b.tabIndex = active ? 0 : -1;
    });
    $('#panel-overall').hidden = view !== 'overall';
    $('#panel-divisions').hidden = view !== 'divisions';
    renderRanks(ctx);
  }

  function initTabs(getCtx) {
    if (typeof document === 'undefined') return;
    const standingsTabs = Array.from(document.querySelectorAll('[data-standings-view]'));
    standingsTabs.forEach((b, i) => {
      b.onclick = () => setStandingsView(b.dataset.standingsView, getCtx?.());
      b.onkeydown = (e) => {
        let next;
        if (e.key === 'ArrowRight') next = (i + 1) % standingsTabs.length;
        else if (e.key === 'ArrowLeft')
          next = (i + standingsTabs.length - 1) % standingsTabs.length;
        else if (e.key === 'Home') next = 0;
        else if (e.key === 'End') next = standingsTabs.length - 1;
        else return;
        e.preventDefault();
        standingsTabs[next].focus();
        setStandingsView(standingsTabs[next].dataset.standingsView, getCtx?.());
      };
    });
  }

  const api = {
    DEFAULT_ROSTER_SLOTS,
    resolveLeagueRules,
    standingsHead,
    oddsLabel,
    oddsClass,
    winRate,
    rankNumber,
    recordText,
    streakText,
    renderModelNote,
    standingsRow,
    renderRanks,
    setStandingsView,
    initTabs,
  };

  root.JFFLStandings = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
