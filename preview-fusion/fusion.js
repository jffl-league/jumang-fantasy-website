/* Optional friend-data presentation; never computes or fabricates PBP history. */
(function (root) {
  'use strict';
  const esc = (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    );
  const num = (x) => typeof x === 'number' && Number.isFinite(x);
  const date = (x) => typeof x === 'string' && Number.isFinite(Date.parse(x));
  const val = (x) => (num(x) ? x.toFixed(2) : '—');
  const pct = (x) => (num(x) ? (100 * x).toFixed(1) + '%' : '—');
  const tzLabel = (v) => (root.JFFLUtils?.tzLabel ? root.JFFLUtils.tzLabel(v) : '本地时间');
  function safeCurve(c) {
    if (!c) return null;
    const verifiedStatic = c._verifiedStatic === true;
    if (
      !date(c.computedAt) ||
      typeof c.source !== 'string' ||
      !Array.isArray(c.points) ||
      c.points.length < 2 ||
      (!verifiedStatic &&
        (!c.points.every(
          (p, i) =>
            p &&
            num(p.t) &&
            num(p.homeScore) &&
            num(p.awayScore) &&
            num(p.homeProb) &&
            num(p.awayProb) &&
            p.homeProb >= 0 &&
            p.homeProb <= 1 &&
            p.awayProb >= 0 &&
            p.awayProb <= 1 &&
            Math.abs(p.homeProb + p.awayProb - 1) < 0.001 &&
            typeof p.isKeyPlay === 'boolean' &&
            (!i || p.t >= c.points[i - 1].t)
        ) ||
          c.points.at(-1).t <= c.points[0].t))
    ) {
      console.warn('PBP_FIELD_INVALID: pbpCurve');
      return null;
    }
    const validators = {
      windows: (a) =>
        Array.isArray(a) &&
        a.length <= 20 &&
        a.every(
          (w) =>
            w &&
            typeof w.label === 'string' &&
            num(w.x0) &&
            num(w.x1) &&
            w.x1 > w.x0 &&
            num(w.awayScore) &&
            num(w.homeScore) &&
            Number.isInteger(w.awayStarters) &&
            Number.isInteger(w.homeStarters) &&
            typeof w.pending === 'boolean' &&
            typeof w.live === 'boolean'
        ),
      keyPlays: (a) =>
        Array.isArray(a) &&
        a.length <= 12 &&
        a.every(
          (k) =>
            k &&
            num(k.t) &&
            num(k.awayProb) &&
            num(k.deltaAwayProb) &&
            num(k.points) &&
            typeof k.label === 'string' &&
            Number.isInteger(k.seq)
        ),
      topPlays: (a) =>
        Array.isArray(a) &&
        a.length <= 20 &&
        a.every(
          (k) =>
            k &&
            num(k.before) &&
            num(k.after) &&
            num(k.delta) &&
            typeof k.label === 'string' &&
            ['home', 'away'].includes(k.actorSide)
        ),
    };
    c = { ...c };
    for (const [field, valid] of Object.entries(validators))
      if (field in c && !valid(c[field])) {
        console.warn('PBP_FIELD_INVALID: ' + field);
        delete c[field];
      }
    // points 必须原样透传：jumpEvents[].pointIndex 是 1-based 的原始点位索引，
    // 任何降采样都会让 pointIndex 越界从而丢弃事件（PBP 图表按 index 定位）。
    // 旧版 overlay 的圆点渲染在 overlay() 内部单独降采样，不影响此处。
    return { ...c, points: c.points };
  }
  function advancement(t, stamp) {
    const a = t.advancement;
    if (!a) return '';
    if (
      !Number.isInteger(a.tier) ||
      a.tier < 1 ||
      a.tier > 8 ||
      typeof a.label !== 'string' ||
      !num(a.probability) ||
      a.probability < 0 ||
      a.probability > 1 ||
      !date(a.computedAt) ||
      typeof a.source !== 'string'
    ) {
      console.warn('PBP_FIELD_INVALID: advancement');
      return '';
    }
    const tone = [
      '',
      'clinch',
      'clinch',
      'clinch',
      'hot',
      'chasing',
      'contested',
      'contested',
      'out',
    ][a.tier];
    const _labels = [
      '',
      '锁定首轮轮空',
      '锁定分区冠军',
      '锁定季后赛',
      '季后赛区',
      '追赶区',
      '席位混战',
      '逆袭追赶',
      '已出局 / 晋级渺茫',
    ];
    const relegation =
      Number.isInteger(t.rank) && t.rank >= 13
        ? '<small>暂列保级区 · 最终倒数四名参加保级赛</small>'
        : '';
    return `<span class="jffl-badge jffl-badge--${tone}" title="${esc(a.label)} · ${esc(a.source)} · ${esc(stamp(a.computedAt))} ${esc(tzLabel(a.computedAt))}">${esc(a.label)}</span><small>晋级 ${pct(a.probability)}</small>${relegation}`;
  }
  function overlay(match, stamp) {
    const c = safeCurve(match.pbpCurve);
    if (!c) return '';
    // 仅旧版 overlay 需要逐点 <circle>，这里单独降采样以控制 DOM 体积；
    // 采样仅影响显示，不影响 c.points 本身与任何 pointIndex 语义。
    const step = Math.max(1, Math.ceil(c.points.length / 200)),
      src = c.points;
    const p = step === 1 ? src : src.filter((_, i) => i % step === 0 || i === src.length - 1);
    const min = src[0].t,
      max = src.at(-1).t;
    // Raw x has no timestamp/window mapping. Top axis is numeric PBP progress;
    // the unchanged lower axis belongs ONLY to the checkpoint observations.
    const x = (t) => 95 + ((t - min) / (max - min)) * 980,
      y = (v) => 30 + 180 * v;
    const d = p
      .map((v, i) => `${i ? 'L' : 'M'}${x(v.t).toFixed(2)},${y(v.homeProb).toFixed(2)}`)
      .join(' ');
    const uid = 'pbp-' + match.id;
    return `<g class="friend-only pbp-overlay" display="none"><defs><clipPath id="${uid}-upper"><rect x="90" y="30" width="990" height="90"/></clipPath><clipPath id="${uid}-lower"><rect x="90" y="120" width="990" height="90"/></clipPath></defs><path d="${d}" fill="none" stroke="#ed9c5f" stroke-width="2.4" clip-path="url(#${uid}-upper)"/><path d="${d}" fill="none" stroke="#62bde6" stroke-width="2.4" clip-path="url(#${uid}-lower)"/>${p.map((v) => `<circle cx="${x(v.t).toFixed(2)}" cy="${y(v.homeProb).toFixed(2)}" r="${v.isKeyPlay ? 5 : 3}" fill="${v.homeProb > 0.5 ? '#62bde6' : '#ed9c5f'}" stroke="${v.isKeyPlay ? '#fbbf24' : 'none'}" stroke-width="2"><title>PBP 原始 x=${v.t} · 主 ${pct(v.homeProb)} / 客 ${pct(v.awayProb)} · 比分 ${val(v.homeScore)} : ${val(v.awayScore)}${v.isKeyPlay ? ' · 关键节点' : ''} · ${esc(stamp(c.computedAt))} ${esc(tzLabel(c.computedAt))}</title></circle>`).join('')}<text x="95" y="20" fill="#fbbf24" font-size="11">PBP 原始进度 ${min} → ${max}（独立横轴，非比赛时间）</text></g>`;
  }
  function decorate(container, match, stamp) {
    const c = safeCurve(match.pbpCurve);
    if (!c) {
      // 无曲线时保留逐档胜率区块空间：插入占位说明，不注入任何数据。
      if (container.querySelector('.pbp-placeholder')) return;
      const anchor =
        container.querySelector('.section-note') ||
        container.querySelector('.detail-score') ||
        container.firstElementChild;
      if (!anchor) return;
      const holder = document.createElement('div');
      holder.innerHTML = root.JFFLPbpChart?.placeholder?.() || '';
      if (holder.firstElementChild)
        anchor.insertAdjacentElement('afterend', holder.firstElementChild);
      return;
    }
    if (root.JFFLPbpChart?.decorate(container, { ...match, pbpCurve: c }, stamp)) return;
    const svg = container.querySelector('.wt-chart-scroll svg');
    if (!svg) return;
    svg.insertAdjacentHTML('beforeend', overlay(match, stamp));
    const legend = document.createElement('p');
    legend.className = 'friend-only pbp-legend';
    legend.hidden = true;
    legend.textContent = `实线：PBP 逐档（${c.points.length} 点） · 虚线：检查点快照 · 金环：关键节点。PBP 横轴是原始数值进度，不与下方比赛时间一一对应。来源：${c.source}；生成于 ${stamp(c.computedAt)} ${tzLabel(c.computedAt)}。`;
    svg.closest('.wt-chart-scroll').insertAdjacentElement('afterend', legend);
    const oldHelp = container.querySelector('.wt-help');
    if (oldHelp) oldHelp.classList.add('pbp-baseline-help');
  }
  function duelHtml(match) {
    if (!match.duels) return '';
    const player = (p) =>
      p === null ||
      (p &&
        typeof p.name === 'string' &&
        (p.points === null || num(p.points)) &&
        (p.projected === null || num(p.projected)));
    if (
      !Array.isArray(match.duels) ||
      match.duels.length > 40 ||
      !match.duels.every(
        (d) => d && typeof d.slot === 'string' && player(d.away_player) && player(d.home_player)
      )
    ) {
      console.warn('PBP_FIELD_INVALID: duels');
      return '';
    }
    if (!match.duels.length) return '';
    const slotOrder = (s) => {
      const order = ['QB', 'RB', 'WR', 'TE', 'FLEX', 'OP', 'DL', 'LB', 'DB', 'DP', 'D/ST', 'K'];
      const i = order.indexOf(s);
      return i < 0 ? 99 : i;
    };
    const cell = (p) =>
      p === null
        ? '<b>空缺槽位</b><span>—</span>'
        : `<b>${esc(p.name)}</b><span class="${num(p.points) && num(p.projected) ? (p.points > p.projected ? 'metric-positive' : p.points < p.projected ? 'metric-negative' : '') : ''}">${p.points === null ? '待 final 回填' : val(p.points)}</span><small>预计 ${val(p.projected)}</small>`;
    return `<section hidden class="friend-only pbp-duels"><h3>逐槽位对决</h3><p>按首发槽位对齐 · 绿 / 红表示实际得分高于 / 低于预计；比赛未结束时仍为累计得分。</p><div class="pbp-table-scroll" tabindex="0"><table><thead><tr><th>客队球员 / 得分</th><th>槽位</th><th>主队球员 / 得分</th></tr></thead><tbody>${[
      ...match.duels,
    ]
      .sort((a, b) => slotOrder(a.slot) - slotOrder(b.slot))
      .map(
        (d) =>
          `<tr><td>${cell(d.away_player)}</td><th scope="row">${esc(d.slot)}</th><td>${cell(d.home_player)}</td></tr>`
      )
      .join('')}</tbody></table></div></section>`;
  }
  function dstHtml(match) {
    const s = match.pbpCurve?.dstSeries;
    if (!s) return '';
    if (
      !Array.isArray(s) ||
      s.length > 400 ||
      !s.every(
        (p) =>
          p &&
          Number.isInteger(p.teamId) &&
          typeof p.nflTeam === 'string' &&
          num(p.t) &&
          num(p.points) &&
          num(p.deduction)
      )
    ) {
      console.warn('PBP_FIELD_INVALID: dstSeries');
      return '';
    }
    if (!s.length) return '';
    const groups = Array.from(new Set(s.map((p) => `${p.teamId}:${p.nflTeam}`)))
      .map((k) => s.filter((p) => `${p.teamId}:${p.nflTeam}` === k).sort((a, b) => a.t - b.t))
      .filter((g) => g.length >= 2);
    return groups.length
      ? `<section hidden class="friend-only pbp-dst"><h3>D/ST 得分走势</h3>${groups
          .map((g) => {
            const min = g[0].t,
              max = g.at(-1).t,
              lo = Math.min(0, ...g.map((p) => p.points)),
              hi = Math.max(1, ...g.map((p) => p.points));
            return `<div class="wt-chart-scroll"><svg viewBox="0 0 1000 200" role="img" aria-label="${esc(g[0].nflTeam)} 防守组得分"><text x="30" y="20" fill="#94a3b8">${esc(g[0].nflTeam)} · 原始进度 ${min} — ${max} · 得分 ${lo} — ${hi}</text><path d="${g.map((p, i) => `${i ? 'L' : 'M'}${30 + ((p.t - min) / Math.max(1, max - min)) * 940},${170 - ((p.points - lo) / Math.max(1, hi - lo)) * 130}`).join(' ')}" stroke="#62bde6" fill="none" stroke-width="2"/>${g.map((p) => `<circle cx="${30 + ((p.t - min) / Math.max(1, max - min)) * 940}" cy="${170 - ((p.points - lo) / Math.max(1, hi - lo)) * 130}" r="4" fill="#62bde6"><title>x=${p.t} · 得分 ${p.points} · 扣分 ${p.deduction}</title></circle>`).join('')}</svg></div>`;
          })
          .join('')}</section>`
      : '';
  }
  function report(data, { stamp, openMatch }) {
    const target = document.getElementById('fusion-report');
    if (!target) return;
    if (document.body.classList.contains('skin-friend'))
      document
        .querySelectorAll('a[href="#overview"]')
        .forEach((a) => (a.href = '#fusion-overview'));
    const team = (id) => data.teams.find((t) => t.id === id);
    const actual = data.matchups
      .flatMap((m) =>
        ['away', 'home']
          .filter((s) => m.sides?.[s] && m.sides[s].teamId != null)
          .map((s) => ({
            team: team(m.sides[s].teamId),
            score: m.sides[s].points,
            id: m.id,
          }))
      )
      .filter((x) => num(x.score))
      .sort((a, b) => b.score - a.score)[0];
    const close = data.matchups
      .filter((m) => num(m.sides?.home?.projected) && num(m.sides?.away?.projected))
      .map((m) => ({
        m,
        gap:
          Math.abs(
            Math.round(Number(m.sides.home.projected.toFixed(2)) * 100) -
              Math.round(Number(m.sides.away.projected.toFixed(2)) * 100)
          ) / 100,
      }))
      .sort((a, b) => a.gap - b.gap)[0];
    const players = data.teams
      .flatMap((t) =>
        t.roster.filter((p) => p.group === 'starter' && num(p.points)).map((p) => ({ p, t }))
      )
      .sort((a, b) => b.p.points - a.p.points)[0];
    // PBP jumpEvents 是权威事件源，随每次 PBP 同步自动刷新；winTrend.keyEvents 是旧检查点数据，仅在缺 PBP 时回退。
    const events = [],
      seen = new Set();
    for (const m of data.matchups) {
      const jumps = Array.isArray(m.pbpCurve?.jumpEvents) ? m.pbpCurve.jumpEvents : [];
      for (const e of jumps) {
        if (!e || typeof e.label !== 'string') continue;
        const k =
          'p' +
          String(e.gameId || '') +
          ':' +
          String(e.playId ?? '') +
          ':' +
          String(e.pointIndex ?? e.label);
        if (seen.has(k)) continue;
        seen.add(k);
        events.push({
          match: m.id,
          label: e.label,
          actor: e.actor || '',
          team: e.nflTeam || '',
          delta: Number(e.deltaWp) || 0,
          at: data.syncedAt,
          pbp: true,
        });
      }
    }
    if (!events.length) {
      for (const m of data.matchups)
        for (const e of m.winTrend?.keyEvents || []) {
          const k = String(e.id || [e.at, e.text].join('|'));
          if (!seen.has(k)) {
            seen.add(k);
            events.push({ ...e, match: m.id, pbp: false });
          }
        }
      events.sort((a, b) => Date.parse(b.at) - Date.parse(a.at));
    } else events.sort((a, b) => Math.abs(b.delta || 0) - Math.abs(a.delta || 0));
    const count = data.matchups.filter((m) => safeCurve(m.pbpCurve)).length;
    const card = (label, value, description, id) =>
      `<button class="report-card" data-report-match="${id}"><span>${label}</span><strong>${value}</strong><p>${description}</p><small>查看对阵详情</small></button>`;
    // 无数据时仍占位，保持三卡布局；用 div 且无 data-report-match，避免空对局点击报错。
    const cardPending = (label, value, description) =>
      `<div class="report-card"><span>${label}</span><strong>${value}</strong><p>${description}</p><small>等待比赛与数据同步</small></div>`;
    // 原生下载链接：托管环境要求每个资源请求都带 sharecode，否则返回 403。
    // 从当前页面 URL 继承 sharecode，写入链接的 query，点击即可直接下载，不依赖 JS。
    const sharecode = new URLSearchParams(location.search).get('sharecode') || '';
    const dlParams = new URLSearchParams();
    if (sharecode) dlParams.set('sharecode', sharecode);
    const reg = root.JFFLLeagueRegistry;
    const active = reg?.getActive?.();
    const hasLongReport = active?.capabilities ? active.capabilities.longReport !== false : true;
    const longPath = reg?.longReportUrl ? reg.longReportUrl(active) : '周报长图.png';
    const infoPath = reg?.buildInfoUrl ? reg.buildInfoUrl(active) : 'build-info.json';
    const defaultSlug = reg?.getManifest?.()?.defaultLeague || 'elite';
    const dlName =
      active && active.slug && active.slug !== defaultSlug
        ? `JFFL-${active.slug}-W${data.week}-周报长图.png`
        : `JFFL-W${data.week}-周报长图.png`;
    const dlBase = new URL(longPath, document.baseURI);
    dlBase.search = dlParams.toString();
    const dlHref = dlBase.href;
    const dlControl = hasLongReport
      ? `<a id="download-weekly" class="download-weekly" href="${esc(dlHref)}" download="${esc(dlName)}" title="点击直接下载本周完整战报长图">下载本周完整战报</a>`
      : '<button id="download-weekly" class="download-weekly is-pending" type="button" disabled title="待本周比赛开打并生成长图后开放下载">周报长图待生成</button>';
    target.innerHTML = `<div class="report-heading"><div><span class="report-kicker">THE WEEKLY / W${data.week}</span><h2>这一周，值得关注。</h2></div><div class="report-heading-right"><p>快照摘报 · ${esc(stamp(data.syncedAt))}<br>${esc(tzLabel(data.syncedAt))} · ${data.phase === 'closed' ? '赛周已收官' : '赛周进行中'}</p>${dlControl}</div></div><div class="report-cards">${actual ? card('当前最高队分', val(actual.score), esc(actual.team?.name || '未知球队') + ' · 当前累计，并非最终战绩', actual.id) : ''}${close ? card('最接近的预计对局', close.gap.toFixed(2) + ' <em>分</em>', esc(team(close.m.sides.away.teamId)?.name) + ' vs ' + esc(team(close.m.sides.home.teamId)?.name), close.m.id) : ''}${players ? card('全周最高得分', val(players.p.points), esc(players.p.name) + ' · ' + esc(players.t.name), data.matchups.find((m) => [m.sides?.home?.teamId, m.sides?.away?.teamId].includes(players.t.id))?.id) : cardPending('全周最高得分', '0.00', '待定 · 本周尚无比赛数据')}</div><div class="report-body"><div class="report-events"><div class="report-subhead"><h3>比赛中的转折</h3><span>已采集关键事件 · ${events.length}</span></div>${
      events.length
        ? events
            .slice(0, 6)
            .map(
              (e, i) =>
                `<button class="report-event" data-report-match="${e.match}"><span class="event-dot">${i + 1}</span><span><b>${esc(e.label)}${e.pbp ? '' : ' · Q' + esc(e.quarter) + ' ' + esc(e.clock)}</b><small>${esc(e.pbp ? [e.actor, e.team].filter(Boolean).join(' · ') : (e.participants || []).map((p) => p.name).join(' / '))}</small><small>${e.pbp ? '单次事件胜率变动 ' + (e.delta * 100 >= 0 ? '+' : '') + (e.delta * 100).toFixed(1) + ' 个百分点' : esc(stamp(e.at)) + ' ' + esc(tzLabel(e.at)) + ' · 事件对胜率的影响尚未量化'}</small></span></button>`
            )
            .join('')
        : '<p class="report-muted">本周尚无可用关键事件，后续同步后显示。</p>'
    }</div><aside class="report-source"><span class="report-kicker">数据与记录</span><h3>${count ? '逐档记录已导入' : '等待逐档记录'}</h3><p>${count ? `${count} / ${data.matchups.length} 组对阵已有 PBP 曲线，点击对阵查看。` : '现有图表显示检查点实测胜率。朋友的 PBP 文件导入后，才会显示更细的逐档走势。'}</p><dl><div><dt>联赛基础数据</dt><dd>ESPN 快照</dd></div><div><dt>关键比赛事件</dt><dd>NFLVerse 逐档 PBP</dd></div><div><dt>本页摘报</dt><dd>固定统计规则</dd></div><div><dt>完整联盟周报</dt><dd id="friend-report-status">点击下方展开</dd></div></dl><small>上方为快照摘报；下方完整周报由原版程序生成，数据时间单独标注。</small></aside></div>`;
    target
      .querySelectorAll('[data-report-match]')
      .forEach((b) => (b.onclick = () => openMatch(Number(b.dataset.reportMatch))));
    const top = data.matchups
      .flatMap((m) =>
        (safeCurve(m.pbpCurve)?.topPlays || []).map((p) => ({
          ...p,
          match: m.id,
          team: team(m.sides[p.actorSide]?.teamId)?.name,
        }))
      )
      .sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta))
      .slice(0, 10);
    if (top.length) {
      const el = document.createElement('section');
      el.className = 'report-events wpa-summary';
      el.innerHTML =
        '<div class="report-subhead"><h3>本周胜率影响榜</h3><span>PBP 模型 · 单次事件的胜率变动</span></div>' +
        top
          .map(
            (e, i) =>
              `<button class="report-event" data-wpa-match="${e.match}"><span class="event-dot">${i + 1}</span><span><b>${esc(e.label)}</b><small>${esc(e.team)} · ${esc(e.window)} · ${esc(e.nflGame)}</small><small>${pct(e.before)} → ${pct(e.after)} · ${e.delta * 100 >= 0 ? '+' : ''}${(e.delta * 100).toFixed(1)} 个百分点</small></span></button>`
          )
          .join('');
      target.append(el);
      el.querySelectorAll('[data-wpa-match]').forEach(
        (b) => (b.onclick = () => openMatch(Number(b.dataset.wpaMatch)))
      );
    }
    // 给下载链接补版本号：带 sharecode 读取 build-info.json，数据同步后自动指向新图，绕开浏览器缓存。
    if (hasLongReport) {
      (async () => {
        try {
          const infoUrl = new URL(infoPath, document.baseURI);
          infoUrl.search = dlParams.toString();
          const r = await fetch(infoUrl.href, { cache: 'no-cache' });
          if (!r.ok) return;
          const info = await r.json();
          if (!info || typeof info.version !== 'string' || !/^[a-zA-Z0-9_-]+$/.test(info.version))
            return;
          const a = document.getElementById('download-weekly');
          if (!a) return;
          const u = new URL(longPath, document.baseURI);
          u.search = dlParams.toString();
          u.searchParams.set('v', info.version);
          a.href = u.href;
        } catch {}
      })();
    }
    root.JFFLWeekly?.init(data, stamp);
    root.JFFLDualSync?.render(data, stamp);
    document.getElementById('fusion-week').textContent = `${data.season} / 第 ${data.week} 周`;
  }
  // Optional offline seed: the file is absent until an actual friend export is supplied.
  async function loadSeed(data) {
    const reg = root.JFFLLeagueRegistry;
    const seedUrl = reg?.dataUrl
      ? reg.dataUrl(reg.getActive?.(), 'pbp-seed.json')
      : 'data/pbp-seed.json';
    const ctl = new AbortController(),
      timer = setTimeout(() => ctl.abort(), 1800);
    try {
      const r = await fetch(seedUrl, { cache: 'no-cache', signal: ctl.signal });
      if (!r.ok) return data;
      const p = await r.json();
      if (
        p.season !== data.season ||
        p.week !== data.week ||
        (p.report && Date.parse(p.report.sourceAsOf) !== Date.parse(data.syncedAt)) ||
        !Array.isArray(p.matchups) ||
        !Array.isArray(p.teams)
      )
        return data;
      return {
        ...data,
        matchups: data.matchups.map((m) => {
          const x = p.matchups.find((x) => x.id === m.id);
          if (!x) return m;
          return {
            ...m,
            ...(x.pbpCurve && !m.pbpCurve ? { pbpCurve: x.pbpCurve } : {}),
            ...(x.duels && !m.duels ? { duels: x.duels } : {}),
          };
        }),
        teams: data.teams.map((t) => {
          const x = p.teams.find((x) => x.id === t.id);
          return x?.advancement && !t.advancement ? { ...t, advancement: x.advancement } : t;
        }),
      };
    } catch {
      return data;
    } finally {
      clearTimeout(timer);
    }
  }
  const api = { safeCurve, advancement, overlay, decorate, duelHtml, dstHtml, report, loadSeed };
  root.JFFLFusion = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
