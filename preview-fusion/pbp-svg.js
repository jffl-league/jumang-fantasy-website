/* Static PBP SVG markup & slate band resolver. */
(function (root) {
  'use strict';

  const esc = (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    );
  const finite = (v) => typeof v === 'number' && Number.isFinite(v),
    pct = (v) => (v * 100).toFixed(2) + '%',
    score = (v) => v.toFixed(2);

  function resolveBands(match, curve) {
    if (
      Array.isArray(curve?.windows) &&
      curve.windows.length &&
      curve.windows.every((w) => w && finite(w.x0) && finite(w.x1) && w.x1 > w.x0)
    ) {
      return curve.windows.map((w, i) => ({
        label: w.label || '窗口' + (i + 1),
        x0: w.x0,
        x1: w.x1,
        completed: !w.pending && !w.live,
        live: !!w.live,
        awayStarters: Number.isInteger(w.awayStarters) ? w.awayStarters : null,
        homeStarters: Number.isInteger(w.homeStarters) ? w.homeStarters : null,
      }));
    }
    const wins = Array.isArray(match?.winTrend?.windows) ? match.winTrend.windows : [];
    if (!wins.length) return [];
    const wts = wins.map((w) => Math.sqrt(Math.max(0.6, (w.games || []).length + 0.6))),
      wsum = wts.reduce((a, b) => a + b, 0) || 1;
    let cur = 0.025;
    return wins.map((w, i) => {
      const x0 = cur,
        x1 = i === wins.length - 1 ? 1 : cur + (wts[i] / wsum) * 0.975;
      cur = x1;
      return {
        label: w.label || '窗口' + (i + 1),
        x0,
        x1,
        completed: !!w.completed,
        live: false,
        awayStarters: null,
        homeStarters: null,
      };
    });
  }

  function renderSvg(match, _stamp, opts) {
    const c = match.pbpCurve;
    const eventLabel = opts?.eventLabel;
    const p = c.points,
      last = p.at(-1),
      uid = 'pbpx-' + Number(match.id);
    const hn = match._pbpHome?.name || '主队',
      an = match._pbpAway?.name || '客队';
    const hs = match._pbpHome?.abbrev || hn,
      as = match._pbpAway?.abbrev || an;
    const bands = resolveBands(match, c);
    const dataMax = Math.max(last.t, ...(bands.length ? bands.map((b) => b.x1) : []), 0.0001),
      PL = 96,
      PR = 1080,
      SW = PR - PL,
      xd = PR;
    const xOf = (t) => PL + Math.max(0, Math.min(1, t / dataMax)) * (PR - PL);
    const yOf = (a) => 30 + 180 * (1 - a);
    const line = p
      .map((v, i) => `${i ? 'L' : 'M'}${xOf(v.t).toFixed(3)},${yOf(v.awayProb).toFixed(3)}`)
      .join(' ');
    const area = line + ` L${xOf(last.t).toFixed(3)},120 L${xOf(p[0].t).toFixed(3)},120 Z`;
    const hasJumpEvents = Object.prototype.hasOwnProperty.call(c, 'jumpEvents');
    const picked = [];
    if (hasJumpEvents) {
      const seen = new Set();
      const nearestByT = (t) => {
        let best = 1;
        for (let i = 2; i < p.length; i++)
          if (Math.abs(p[i].t - t) < Math.abs(p[best].t - t)) best = i;
        return best;
      };
      for (const event of Array.isArray(c.jumpEvents) ? c.jumpEvents : []) {
        if (!event || typeof event.label !== 'string') continue;
        let i = -1;
        if (
          Number.isInteger(event.pointIndex) &&
          event.pointIndex >= 2 &&
          event.pointIndex <= p.length
        )
          i = event.pointIndex - 1;
        else if (finite(event.t)) i = nearestByT(event.t);
        if (i < 1 || i >= p.length) continue;
        const key =
          event.playId !== undefined && event.playId !== null ? 'p:' + event.playId : 'i:' + i;
        if (seen.has(key)) continue;
        seen.add(key);
        const now = p[i],
          prev = p[i - 1];
        picked.push({
          i,
          t: now.t,
          dv: now.awayProb - prev.awayProb,
          ap: now.awayProb,
          ad: now.awayScore - prev.awayScore,
          hd: now.homeScore - prev.homeScore,
          event,
        });
      }
    } else {
      const swings = [];
      for (let i = 1; i < p.length; i++) {
        const dv = p[i].awayProb - p[i - 1].awayProb;
        swings.push({
          i,
          t: p[i].t,
          dv,
          ap: p[i].awayProb,
          ad: p[i].awayScore - p[i - 1].awayScore,
          hd: p[i].homeScore - p[i - 1].homeScore,
        });
      }
      swings.sort((a, b) => Math.abs(b.dv) - Math.abs(a.dv));
      for (const s of swings) {
        if (picked.length >= 6) break;
        if (picked.length >= 4 && Math.abs(s.dv) < 0.018) break;
        if (picked.some((q) => Math.abs(q.t - s.t) < 0.012)) continue;
        picked.push(s);
      }
    }
    picked.sort((a, b) => a.t - b.t || a.i - b.i);
    const bandFor = (t) => {
      for (const b of bands) if (t >= b.x0 && t < b.x1) return b;
      return bands.at(-1) || { label: '已发布赛段', completed: true };
    };
    const desc = (s) => {
      if (s.event) return s.event.label;
      const bits = [];
      if (s.ad >= 0.4) bits.push(`客队得分 +${s.ad.toFixed(1)}`);
      if (s.hd >= 0.4) bits.push(`主队得分 +${s.hd.toFixed(1)}`);
      return bits.length ? bits.join(' · ') : '胜率重估（无新增得分）';
    };
    const badges = (() => {
      const arr = picked.map((s, i) => ({ s, i, cx: xOf(s.t), cy: yOf(s.ap) }));
      const LY = [0, -23, 23, -46, 46],
        placed = [];
      for (const bd of arr) {
        let best = null;
        for (const dy of LY) {
          const y0 = Math.max(17, Math.min(223, bd.cy + dy));
          if (!placed.some((q) => Math.hypot(q.cx - bd.cx, q.cy - y0) < 19)) {
            best = { dy, y0 };
            break;
          }
        }
        if (!best) {
          best = { dy: 0, y0: bd.cy };
        }
        bd.dy = best.dy;
        bd.by = best.y0;
        placed.push({ cx: bd.cx, cy: best.y0 });
      }
      return arr;
    })();
    const evHtml = picked
      .map((s, i) => {
        const ctx = !!(s.event && s.event.isContext === true);
        const evSide = s.event && (s.event.rosterSide || s.event.side);
        const away = evSide ? evSide === 'away' : s.dv > 0;
        const team = ctx ? '阵容外·' + (s.event.nflTeam || 'NFL') : away ? an : hn;
        const unver = !!(s.event && s.event.category !== 'play');
        const det =
          unver && typeof s.event.detail === 'string' ? esc(s.event.detail.split(' | ')[0]) : '';
        const evDelta = Number.isFinite(s.event && s.event.deltaWp)
          ? Math.abs(s.event.deltaWp)
          : Math.abs(s.dv);
        const evImpact = s.event && Number.isFinite(s.event.impact) ? Number(s.event.impact) : 0;
        const sign = evImpact < 0 ? '-' : '+';
        const attribution = ctx
          ? esc(team) + ' · 不归因本对局'
          : esc(team) + ' ' + sign + (evDelta * 100).toFixed(1) + '%';
        return `<li data-pbp-ev="${i + 1}" tabindex="0" role="button"><span class="pbpx-evnum ${ctx ? 'ctx' : away ? 'a' : 'h'}">${i + 1}</span><div><b class="${unver ? 'pbpx-unverified' : ''}">[${esc(bandFor(s.t).label)}] ${esc(desc(s))}</b><span class="${ctx ? 'pbpx-ctx' : away ? 'pbpx-a' : 'pbpx-h'}">${attribution}</span>${det ? `<em class="pbpx-detail">${det}</em>` : ''}</div></li>`;
      })
      .join('');
    return `<section class="friend-only pbpx" hidden data-pbp-match="${match.id}" data-pbp-max="${dataMax}" data-pbp-pl="${PL}" data-pbp-pr="${PR}" data-pbp-xd="${xd}">
   <div class="pbpx-head"><h3>逐档对阵胜率</h3></div>
   <div class="pbpx-legend"><span class="pbpx-a">客 ${esc(an)}</span><span class="pbpx-h">主 ${esc(hn)}</span></div>
   <p class="pbpx-sum">赛前 客 ${pct(p[0].awayProb)} → 当前 客 ${pct(last.awayProb)} · 比分（客 : 主） <strong>${score(last.awayScore)} : ${score(last.homeScore)}</strong></p>
   <div class="pbpx-scroll" tabindex="0" role="region" aria-label="逐档胜率图，可横向滑动">
   <svg viewBox="0 0 1160 300" role="img" aria-label="上方为客队 100% 胜率，中间均势，下方为主队 100% 胜率；浅橙或浅蓝表示占优区间；编号圆圈为胜率跃变事件。" data-pbp-svg>
   <defs><clipPath id="${uid}-a"><rect x="${PL}" y="30" width="${SW}" height="90"/></clipPath><clipPath id="${uid}-h"><rect x="${PL}" y="120" width="${SW}" height="90"/></clipPath></defs>
   <rect class="pbpx-bg" x="${PL}" y="30" width="${SW}" height="180"/>
   ${[
     [1, '客 ' + as + ' 100%'],
     [0.75, '75%'],
     [0.5, '均势 50%'],
     [0.25, '75%'],
     [0, '主 ' + hs + ' 100%'],
   ]
     .map(
       (z) =>
         `<line class="pbpx-grid ${z[0] === 0.5 ? 'mid' : ''}" x1="${PL}" x2="${PR}" y1="${yOf(z[0])}" y2="${yOf(z[0])}"/><text class="pbpx-ylab ${z[0] > 0.5 ? 'a' : z[0] < 0.5 ? 'h' : ''}" x="${PL - 8}" y="${yOf(z[0]) + 4}" text-anchor="end">${z[1]}</text>`
     )
     .join('')}
   ${bands
     .map((b) => {
       const bx = xOf(b.x0),
         bx1 = xOf(b.x1),
         mid = (bx + bx1) / 2,
         bw = bx1 - bx;
       const lab =
         b.awayStarters !== null && b.homeStarters !== null && bw >= 95
           ? `${b.label} (${b.awayStarters}v${b.homeStarters})`
           : b.label;
       const sub = b.live ? '进行中' : b.completed ? '已发布 PBP' : '待开赛';
       return `<line class="pbpx-win ${b.completed ? 'done' : 'pending'}" x1="${bx}" x2="${bx}" y1="30" y2="210"/><text class="pbpx-wlab ${b.completed ? '' : 'pending'}" x="${mid}" y="232" text-anchor="middle">${esc(lab)}</text><text class="pbpx-wsub" x="${mid}" y="249" text-anchor="middle">${sub}</text>`;
     })
     .join('')}
   <path d="${area}" class="pbpx-fill-a" clip-path="url(#${uid}-a)"/><path d="${area}" class="pbpx-fill-h" clip-path="url(#${uid}-h)"/>
   <path d="${line}" class="pbpx-line-a" clip-path="url(#${uid}-a)"/><path d="${line}" class="pbpx-line-h" clip-path="url(#${uid}-h)"/>
   ${badges
     .map((bd) => {
       const { s, i, cx, cy, by } = bd,
         ctx = !!(s.event && s.event.isContext === true);
       const evSide = s.event && (s.event.rosterSide || s.event.side);
       const away = evSide ? evSide === 'away' : s.dv > 0;
       const tip = ctx
         ? ' · 阵容外背景事件（不归因本对局）'
         : ' · ' + (away ? '客' : '主') + ' +' + (Math.abs(s.dv) * 100).toFixed(1) + '%';
       const lead =
         Math.abs(by - cy) > 0.5
           ? `<line class="pbpx-lead" x1="${cx}" y1="${cy}" x2="${cx}" y2="${by}"/><circle class="pbpx-anchor" cx="${cx}" cy="${cy}" r="2.5"/>`
           : '';
       return `<g>${lead}<circle class="pbpx-ev ${ctx ? 'ctx' : away ? 'a' : 'h'}" data-pbp-ev="${i + 1}" cx="${cx}" cy="${by}" r="9"/><text class="pbpx-evtxt" x="${cx}" y="${by + 3.5}" text-anchor="middle">${i + 1}</text><title>${esc(desc(s))}${tip}</title></g>`;
     })
     .join('')}
   <circle class="pbpx-end" cx="${xOf(last.t)}" cy="${yOf(last.awayProb)}" r="5"/>
   <line class="pbpx-cursor" data-pbp-cursor x1="${xOf(last.t)}" x2="${xOf(last.t)}" y1="30" y2="210"/>
   <circle class="pbpx-ring" data-pbp-ring cx="${xOf(last.t)}" cy="${yOf(last.awayProb)}" r="7"/>
   </svg></div>
   <details class="pbpx-events-wrap"><summary>点击展开</summary><ol class="pbpx-events" style="--pbpx-rows:${Math.max(1, Math.ceil(picked.length / 2))}">${evHtml || '<li>当前暂无符合筛选规则的关键事件。</li>'}</ol></details>
   <p class="pbpx-note">${eventLabel?.trim() ? '比分截至 ' + esc(eventLabel) + ' 本场 NFL 比赛，非本周 Fantasy 最终分' : '比分截至本场已发布 NFL 比赛，非本周 Fantasy 最终分'}。胜率含未赛球员预计分，是对阵胜率，不是 NFL 球队胜率；曲线终点不代表本周最终结果。</p>
   <p class="pbp-meta">数据来自 NFLVerse（${esc(c.source)}），提供本场逐档 PBP 胜率曲线。</p>
  </section>`;
  }

  const api = { resolveBands, renderSvg };
  root.JFFLPbpSvg = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
