'use strict';
const JFFLWinTrend = (() => {
  const stages = [
    ['pregame', '赛前'],
    ['thursday', '周四夜赛后'],
    ['afternoon', '周日下午场后'],
    ['sunday', '周日夜赛后'],
    ['monday', '周一夜赛后'],
    ['correction', '周二收官'],
  ];
  const esc = (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    );
  const valid = (p) => typeof p === 'number' && Number.isFinite(p) && p >= 0 && p <= 1;
  const pct = (p) => (valid(p) ? `${(p * 100).toFixed(0)}%` : '—');
  const score = (p) => (typeof p === 'number' && Number.isFinite(p) ? p.toFixed(1) : '—');
  const tzLabel = (v) =>
    typeof globalThis !== 'undefined' && globalThis.JFFLUtils?.tzLabel
      ? globalThis.JFFLUtils.tzLabel(v)
      : '本地时间';
  const tzDisplay = (v) =>
    typeof globalThis !== 'undefined' && globalThis.JFFLUtils?.tzDisplay
      ? globalThis.JFFLUtils.tzDisplay(v)
      : '本地时间';
  const date = (s) => {
    if (!s) return '待记录';
    if (typeof globalThis !== 'undefined' && globalThis.JFFLUtils?.formatLocalStamp) {
      return globalThis.JFFLUtils.formatLocalStamp(s, {
        includeYear: false,
        fallback: '待记录',
      });
    }
    const d = new Date(s);
    if (Number.isNaN(d.getTime())) return '待记录';
    const parts = new Intl.DateTimeFormat('en-US', {
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    }).formatToParts(d);
    const map = {};
    for (const part of parts) {
      if (part.type !== 'literal') map[part.type] = part.value;
    }
    const hh = map.hour === '24' ? '00' : (map.hour || '00').padStart(2, '0');
    return `${(map.month || '01').padStart(2, '0')}/${(map.day || '01').padStart(2, '0')} ${hh}:${(map.minute || '00').padStart(2, '0')}`;
  };
  function slots(trend) {
    const nodes = Array.isArray(trend?.nodes) ? trend.nodes : [];
    const list = stages.map(([stage, label]) => ({
      stage,
      label,
      node: nodes
        .filter((n) => n.stage === stage)
        .sort((a, b) => Date.parse(b.at) - Date.parse(a.at))[0],
    }));
    // Display legacy/manual observations at their real chronological position.
    // Do not relabel a late observation as the scheduled B checkpoint.
    for (const node of nodes
      .filter((n) => !stages.some(([s]) => s === n.stage))
      .sort((a, b) => Date.parse(a.at) - Date.parse(b.at))) {
      let index = 0;
      for (let i = 0; i < list.length; i++)
        if (list[i].node && Date.parse(list[i].node.at) <= Date.parse(node.at)) index = i + 1;
      list.splice(index, 0, { stage: `${node.stage}:${node.at}`, label: '补充采集', node });
    }
    return list;
  }
  function geometry(items) {
    return items.map((s, i) => ({
      ...s,
      x: 100 + (i * 760) / Math.max(1, items.length - 1),
      y: valid(s.node?.homeProbability) ? 30 + s.node.homeProbability * 180 : null,
    }));
  }
  function paths(points) {
    const segments = [];
    let previous = null,
      previousIndex = -1;
    points.forEach((p, i) => {
      if (p.y === null) return;
      if (previous)
        segments.push({
          line: `M${previous.x},${previous.y} L${p.x},${p.y}`,
          area: `M${previous.x},120 L${previous.x},${previous.y} L${p.x},${p.y} L${p.x},120 Z`,
          gap: i - previousIndex > 1,
        });
      previous = p;
      previousIndex = i;
    });
    return segments;
  }
  function detail(node, h, a) {
    if (!node) return '<span>该节点尚未记录。后续同步后显示胜率、比分与变化。</span>';
    const dp = node.deltaHomeProbability;
    return `<b>${esc(node.label)} · ${esc(date(node.at))} ${esc(tzLabel(node.at))}</b><span>主 ${esc(h.name)} ${pct(node.homeProbability)} / 客 ${esc(a.name)} ${pct(node.awayProbability)} · 比分（主 : 客）${score(node.homeScore)} : ${score(node.awayScore)}</span><span>${typeof dp === 'number' ? `较上一已记录节点，主队胜率 ${dp > 0 ? '+' : ''}${dp.toFixed(1)} 个百分点。` : '首个已记录节点。'} ${esc(node.source)}</span>`;
  }
  function chartTime(at, windows) {
    const t = Date.parse(at);
    if (!Number.isFinite(t)) return null;
    const active = windows.map((w, i) => ({ ...w, i })).filter((w) => w.start && w.end);
    if (!active.length) return null;
    if (t < Date.parse(active[0].start)) return 95;
    let prior = 95;
    for (const w of active) {
      const left = 125 + w.i * 186,
        right = left + 174,
        start = Date.parse(w.start),
        end = Date.parse(w.end);
      if (t < start) return prior;
      if (t <= end)
        return left + 174 * Math.min(1, Math.max(0, (t - start) / Math.max(1, end - start)));
      prior = right;
    }
    return prior;
  }
  function eventList(events, h, a, offset = 0) {
    return events
      .map((e, i) => {
        const own = (e.participants || []).filter((p) => [h.id, a.id].includes(p.teamId));
        const side = own.every((p) => p.teamId === a.id)
          ? 'away'
          : own.every((p) => p.teamId === h.id)
            ? 'home'
            : 'both';
        return `<article class="wt-event-${side}"><span class="wt-event-number">${i + 1 + offset}</span><div><b>Q${esc(e.quarter)} ${esc(e.clock)} · ${esc(e.label)}</b><p>${own.map((p) => `${esc(p.name)}（${p.teamId === h.id ? '主' : '客'}）`).join(' / ')}</p><small>${esc(date(e.at))} ${esc(tzLabel(e.at))} · 胜率影响未量化</small><details><summary>查看 ESPN 事件原文</summary><p>${esc(e.text)}</p></details></div></article>`;
      })
      .join('');
  }
  function render(match, h, a, week) {
    if (!a) return '';
    const trend = match.winTrend || {},
      items = slots(trend),
      observations = (trend.nodes || [])
        .filter((n) => valid(n.homeProbability) && Number.isFinite(Date.parse(n.at)))
        .sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
    const first = observations[0],
      last = observations.at(-1),
      id = `wt-${match.id}`,
      windows = trend.windows || [],
      timed = windows.some((w) => w.start),
      latest = last ? items.findIndex((s) => s.node === last) : -1;
    const points = observations.map((n) => ({
      node: n,
      x: timed
        ? chartTime(n.at, windows)
        : 95 +
          (Math.max(
            0,
            items.findIndex((s) => s.node === n)
          ) *
            950) /
            Math.max(1, items.length - 1),
      y: 30 + n.homeProbability * 180,
    }));
    const lastX = points.at(-1)?.x ?? 95;
    const events = (trend.keyEvents || []).filter(
      (e) => Number.isFinite(Date.parse(e.at)) && Array.isArray(e.participants)
    );
    const marks = events
      .slice(0, 6)
      .map((e, i) => ({ event: e, x: chartTime(e.at, windows), number: i + 1 }))
      .filter((m) => m.x !== null);
    marks.forEach((m, i) => {
      m.labelX = Math.max(m.x, i ? marks[i - 1].labelX + 21 : m.x);
    });
    const axis = timed
      ? windows.map((w, i) => ({
          x: 212 + i * 186,
          label: w.label,
          sub: w.games.length ? (w.completed ? '已完赛' : '待完赛') : '本周无比赛',
          pending: !w.completed,
        }))
      : items.map((s, i) => ({
          x: 95 + (i * 950) / Math.max(1, items.length - 1),
          label: s.label,
          sub: s.node ? `${score(s.node.awayScore)} : ${score(s.node.homeScore)}` : '待记录',
          pending: !s.node,
        }));
    const line = points
        .map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(2)},${p.y.toFixed(2)}`)
        .join(' '),
      area = points.length ? `M${points[0].x},120 ${line.replace(/^M/, 'L')} L${lastX},120 Z` : '';
    const svg = `<svg viewBox="0 0 1120 292" role="img" aria-label="胜率观测图：橙色客队，蓝色主队。虚线仅连接同步时的实测值；底部编号是独立的比赛事件，不代表该时刻的胜率。"><defs><clipPath id="${id}-away"><rect x="90" y="30" width="985" height="90"/></clipPath><clipPath id="${id}-home"><rect x="90" y="120" width="985" height="90"/></clipPath></defs><rect x="90" y="30" width="985" height="180" fill="#202d3b" stroke="#3a4a59"/><rect x="${lastX}" y="30" width="${Math.max(0, 1075 - lastX)}" height="180" fill="#70757b" opacity=".10"/>${[30, 75, 102, 120, 138, 165, 210].map((y, i) => `<line x1="90" x2="1075" y1="${y}" y2="${y}" stroke="${i === 3 ? '#8295a5' : '#354454'}" stroke-dasharray="${i === 3 ? '5 5' : '2 5'}"/><text x="78" y="${y + 4}" text-anchor="end" class="wt-axis ${i === 0 ? 'wt-svg-away' : i === 6 ? 'wt-svg-home' : ''}">${['客 100%', '75%', '60%', '均势 50%', '60%', '75%', '主 100%'][i]}</text>`).join('')}${axis.map((s) => `<line x1="${s.x}" x2="${s.x}" y1="30" y2="210" stroke="#3b4855" stroke-dasharray="3 5"/><text x="${s.x}" y="259" text-anchor="middle" class="wt-label ${s.pending ? 'wt-svg-pending' : ''}">${esc(s.label)}</text><text x="${s.x}" y="277" text-anchor="middle" class="wt-axis ${s.pending ? 'wt-svg-pending' : ''}">${esc(s.sub)}</text>`).join('')}${points.length > 1 ? ['away', 'home'].map((side) => `<g clip-path="url(#${id}-${side})" class="wt-${side}"><path d="${area}" fill="currentColor" opacity=".10"/><path d="${line}" fill="none" stroke="currentColor" stroke-width="2.4" stroke-dasharray="5 4" stroke-linejoin="round"/></g>`).join('') : ''}${points.map((p, i) => `<circle cx="${p.x}" cy="${p.y}" r="${i === points.length - 1 ? 5 : 3.5}" fill="${p.node.homeProbability >= 0.5 ? '#62bde6' : '#ed9c5f'}" stroke="#202d3b" stroke-width="2"><title>${esc(date(p.node.at))} · 客 ${pct(p.node.awayProbability)} / 主 ${pct(p.node.homeProbability)}</title></circle>`).join('')}${marks.map((m) => `<g><line x1="${m.x}" x2="${m.labelX}" y1="211" y2="224" stroke="#718493"/><circle cx="${m.labelX}" cy="232" r="8" fill="#283b4b" stroke="#91a7b8"/><text x="${m.labelX}" y="235" text-anchor="middle" font-size="10" fill="#d4e2ec">${m.number}</text><title>${esc(m.event.label)} · ${esc(date(m.event.at))}，无该时刻胜率</title></g>`).join('')}</svg>`;
    const summary =
      first && last
        ? `赛前/首录 客 ${pct(first.awayProbability)} → 当前 客 ${pct(last.awayProbability)}（${score(last.awayScore)}–${score(last.homeScore)}）`
        : '等待胜率记录';
    return `<section class="win-trend wt-compact" aria-labelledby="${id}-title"><div class="wt-heading"><h4 id="${id}-title">第 ${week} 周胜率走势 <span>客 ${esc(a.name)} vs 主 ${esc(h.name)}</span></h4><span class="wt-source">${summary}</span></div><div class="wt-legend"><span class="wt-away">客 ${esc(a.name)}</span><span class="wt-home">主 ${esc(h.name)}</span></div><div class="wt-chart-scroll" tabindex="0" role="region" aria-label="胜率与比赛事件，可横向滑动">${svg}</div><p class="wt-help">ESPN 实测 ${observations.length} 个胜率节点 · 逐档胜率历史尚未接通；虚线为采样连线，非比赛过程回放。${events.length ? '底部编号标记真实比赛事件的时间，不代表该时刻胜率。' : ''}</p><div class="wt-events"><h5>关键比赛事件 <small>ESPN 逐档记录 · 胜率影响未量化</small></h5>${events.length ? eventList(events.slice(0, 6), h, a) : '<p>暂无与双方当前首发球员匹配的达阵、抄截、射门或擒杀记录。</p>'}${events.length > 6 ? `<details class="wt-more-events"><summary>其余 ${events.length - 6} 条比赛事件</summary>${eventList(events.slice(6), h, a, 6)}</details>` : ''}</div><details class="wt-observations"><summary>查看同步记录 · 已记录 ${items.filter((s) => s.node).length}/${items.length} 个节点</summary><div class="wt-nodes">${items.map((s, i) => `<button type="button" data-trend-index="${i}" aria-pressed="${i === latest}" class="${s.node ? '' : 'wt-pending'}"><b>${esc(s.label)}</b><small>${s.node ? `客 ${pct(s.node.awayProbability)} · 主 ${pct(s.node.homeProbability)}` : '待记录'}</small></button>`).join('')}</div><div class="wt-selected" aria-live="polite">${detail(last, h, a)}</div></details><p class="wt-disclaimer">橙色表示客队占优，蓝色表示主队占优。事件按 ESPN NFL 比赛原文匹配当前首发球员，不将球员得分或 NFL 球队胜率冒充 Fantasy 胜率变化。时间已按本地时区换算（${esc(tzDisplay())}）。</p></section>`;
  }
  function bind(root, match, h, a) {
    const items = slots(match.winTrend);
    root.querySelectorAll('[data-trend-index]').forEach((button) =>
      button.addEventListener('click', () => {
        root
          .querySelectorAll('[data-trend-index]')
          .forEach((b) => b.setAttribute('aria-pressed', String(b === button)));
        root.querySelector('.wt-selected').innerHTML = detail(
          items[+button.dataset.trendIndex].node,
          h,
          a
        );
      })
    );
  }
  return { render, bind, slots, geometry, paths, valid, chartTime };
})();
if (typeof globalThis !== 'undefined') globalThis.JFFLWinTrend = JFFLWinTrend;
if (typeof module !== 'undefined') module.exports = JFFLWinTrend;
