/* Legacy PBP window-coordinate chart renderer (pre-static snapshot fallback). */
(function (root) {
  'use strict';

  const esc = (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    );
  const num = (x) => typeof x === 'number' && Number.isFinite(x),
    pct = (x) => (x * 100).toFixed(1) + '%';
  const tzLabel = (v) => (root.JFFLUtils?.tzLabel ? root.JFFLUtils.tzLabel(v) : '本地时间');

  function render(match, stamp) {
    const c = match.pbpCurve,
      w = c?.windows,
      p = c?.points;
    if (
      !Array.isArray(w) ||
      !w.length ||
      !Array.isArray(p) ||
      p.length < 2 ||
      !w.every((a) => num(a.x0) && num(a.x1) && a.x1 > a.x0)
    )
      return '';
    const min = Math.min(p[0].t, ...w.map((a) => a.x0)),
      max = Math.max(p.at(-1).t, ...w.map((a) => a.x1)),
      x = (t) => 95 + ((t - min) / (max - min)) * 980,
      y = (a) => 30 + 180 * (1 - a),
      uid = 'detail-pbp-' + Number(match.id);
    const line = p
        .map((v, i) => `${i ? 'L' : 'M'}${x(v.t).toFixed(2)},${y(v.awayProb).toFixed(2)}`)
        .join(' '),
      fill = line + ` L${x(p.at(-1).t)},120 L${x(p[0].t)},120 Z`;
    const keys = Array.isArray(c.keyPlays) ? c.keyPlays : [],
      last = p.at(-1),
      tone = (a) => (a >= 0.5 ? '#ed9c5f' : '#62bde6');
    return `<section class="friend-only detailed-pbp" hidden><div class="pbp-chart-heading"><h3>逐档胜率走势</h3><p>赛前客 ${pct(p[0].awayProb)} · 当前客 ${pct(last.awayProb)}<br>比分 ${last.awayScore.toFixed(2)} : ${last.homeScore.toFixed(2)}</p></div><div class="wt-chart-scroll"><svg viewBox="0 0 1120 282" role="img" aria-label="双方逐档胜率走势，50% 为中线。下方提供关键事件说明。"><defs><clipPath id="${uid}-a"><rect x="95" y="30" width="980" height="90"/></clipPath><clipPath id="${uid}-h"><rect x="95" y="120" width="980" height="90"/></clipPath></defs><rect x="95" y="30" width="980" height="180" fill="#162236" stroke="#334155"/>${[0, 0.25, 0.5, 0.75, 1].map((a) => `<line x1="95" x2="1075" y1="${y(a)}" y2="${y(a)}" stroke="${a === 0.5 ? '#7890a4' : '#334155'}" stroke-dasharray="${a === 0.5 ? '6 5' : '2 5'}"/>`).join('')}<text x="8" y="36" fill="#ed9c5f" font-size="12">客队 100%</text><text x="8" y="124" fill="#cbd5e1" font-size="12">均势 50%</text><text x="8" y="210" fill="#62bde6" font-size="12">主队 100%</text>${w
      .map((a) => {
        const mid = x((a.x0 + a.x1) / 2);
        return `<line x1="${x(a.x1)}" x2="${x(a.x1)}" y1="30" y2="210" stroke="#475569" stroke-dasharray="3 5"/><text x="${mid}" y="237" text-anchor="middle" fill="${a.pending ? '#fbd473' : '#e2e8f0'}" font-size="12">${esc(a.label)} (${a.awayStarters}v${a.homeStarters})</text><text x="${mid}" y="258" text-anchor="middle" fill="#94a3b8" font-size="11">${a.pending ? '待开赛' : a.awayScore.toFixed(1) + ' : ' + a.homeScore.toFixed(1)}${a.live ? ' · 进行中' : ''}</text>`;
      })
      .join(
        ''
      )}<path d="${fill}" fill="#ed9c5f" opacity=".14" clip-path="url(#${uid}-a)"/><path d="${fill}" fill="#62bde6" opacity=".14" clip-path="url(#${uid}-h)"/><path d="${line}" fill="none" stroke="#ed9c5f" stroke-width="2.5" clip-path="url(#${uid}-a)"/><path d="${line}" fill="none" stroke="#62bde6" stroke-width="2.5" clip-path="url(#${uid}-h)"/>${p.map((a) => `<circle cx="${x(a.t)}" cy="${y(a.awayProb)}" r="4" fill="transparent"><title>客 ${pct(a.awayProb)} / 主 ${pct(a.homeProb)} · 比分 ${a.awayScore} : ${a.homeScore}</title></circle>`).join('')}${keys.map((k) => `<g>${k.mvp ? `<circle cx="${x(k.t)}" cy="${y(k.awayProb)}" r="12" fill="none" stroke="#fbbf24" stroke-width="2"/>` : ''}<circle cx="${x(k.t)}" cy="${y(k.awayProb)}" r="8" fill="${tone(k.awayProb)}" stroke="#162236" stroke-width="2"/><text x="${x(k.t)}" y="${y(k.awayProb) + 3.5}" text-anchor="middle" font-size="10" fill="#080d18" font-weight="bold">${k.seq}</text><title>${esc(k.label)} · 客方胜率变动 ${(k.deltaAwayProb * 100).toFixed(1)} 个百分点</title></g>`).join('')}<circle cx="${x(last.t)}" cy="${y(last.awayProb)}" r="5" fill="${tone(last.awayProb)}" stroke="#080d18" stroke-width="2"/></svg></div><ol class="pbp-key-plays">${keys.map((k) => `<li class="${k.mvp ? 'pbp-mvp' : ''}"><span>${k.seq}</span><div>${k.mvp ? '★ ' : ''}[${esc(k.window)}] ${esc(k.label)} <b style="color:${k.beneficiary === 'away' ? '#ed9c5f' : '#62bde6'}">${k.beneficiary === 'away' ? '客队' : '主队'} +${Math.abs(k.deltaAwayProb * 100).toFixed(1)} 个百分点</b><small>${esc(k.nflGame)} · 事件计分 ${k.points.toFixed(2)}</small></div></li>`).join('')}</ol><p class="pbp-model-note">${esc(c.source)} · ${p.length} 个保留节点 · ${esc(stamp(c.computedAt))} ${esc(tzLabel(c.computedAt))} 生成${c.sourceAsOf ? `；比分校准于 ${esc(stamp(c.sourceAsOf))} ${esc(tzLabel(c.sourceAsOf))}` : ''}${c.checkpoint ? `（P-${esc(c.checkpoint)}）` : ''}。横轴按原始比赛时间窗分配；未来赛段留空。此曲线为 Fantasy 模型估计，不是 ESPN 官方历史胜率。</p></section>`;
  }

  function decorate(container, match, stamp) {
    const html = render(match, stamp);
    if (!html) return false;
    const baseline = container.querySelector('.wt-chart-scroll');
    if (!baseline) return false;
    const section = baseline.closest('.win-trend') || baseline;
    section.insertAdjacentHTML('beforebegin', html);
    section.classList.add('pbp-checkpoints-secondary');
    return true;
  }

  const api = { render, decorate };
  root.JFFLPbpLegacy = api;
  if (!root.JFFLPbpChart) root.JFFLPbpChart = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
