/* PBP window coordinates supplied by the producer; never synthesize intermediate odds. */
(function (root) {
  'use strict';
  const esc = (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    );
  const num = (x) => typeof x === 'number' && Number.isFinite(x),
    pct = (x) => (x * 100).toFixed(1) + '%';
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
      )}<path d="${fill}" fill="#ed9c5f" opacity=".14" clip-path="url(#${uid}-a)"/><path d="${fill}" fill="#62bde6" opacity=".14" clip-path="url(#${uid}-h)"/><path d="${line}" fill="none" stroke="#ed9c5f" stroke-width="2.5" clip-path="url(#${uid}-a)"/><path d="${line}" fill="none" stroke="#62bde6" stroke-width="2.5" clip-path="url(#${uid}-h)"/>${p.map((a) => `<circle cx="${x(a.t)}" cy="${y(a.awayProb)}" r="4" fill="transparent"><title>客 ${pct(a.awayProb)} / 主 ${pct(a.homeProb)} · 比分 ${a.awayScore} : ${a.homeScore}</title></circle>`).join('')}${keys.map((k) => `<g>${k.mvp ? `<circle cx="${x(k.t)}" cy="${y(k.awayProb)}" r="12" fill="none" stroke="#fbbf24" stroke-width="2"/>` : ''}<circle cx="${x(k.t)}" cy="${y(k.awayProb)}" r="8" fill="${tone(k.awayProb)}" stroke="#162236" stroke-width="2"/><text x="${x(k.t)}" y="${y(k.awayProb) + 3.5}" text-anchor="middle" font-size="10" fill="#080d18" font-weight="bold">${k.seq}</text><title>${esc(k.label)} · 客方胜率变动 ${(k.deltaAwayProb * 100).toFixed(1)} 个百分点</title></g>`).join('')}<circle cx="${x(last.t)}" cy="${y(last.awayProb)}" r="5" fill="${tone(last.awayProb)}" stroke="#080d18" stroke-width="2"/></svg></div><ol class="pbp-key-plays">${keys.map((k) => `<li class="${k.mvp ? 'pbp-mvp' : ''}"><span>${k.seq}</span><div>${k.mvp ? '★ ' : ''}[${esc(k.window)}] ${esc(k.label)} <b style="color:${k.beneficiary === 'away' ? '#ed9c5f' : '#62bde6'}">${k.beneficiary === 'away' ? '客队' : '主队'} +${Math.abs(k.deltaAwayProb * 100).toFixed(1)} 个百分点</b><small>${esc(k.nflGame)} · 事件计分 ${k.points.toFixed(2)}</small></div></li>`).join('')}</ol><p class="pbp-model-note">${esc(c.source)} · ${p.length} 个保留节点 · ${esc(stamp(c.computedAt))} 北京时间生成${c.sourceAsOf ? `；比分校准于 ${esc(stamp(c.sourceAsOf))} 北京时间` : ''}${c.checkpoint ? `（P-${esc(c.checkpoint)}）` : ''}。横轴按原始比赛时间窗分配；未来赛段留空。此曲线为 Fantasy 模型估计，不是 ESPN 官方历史胜率。</p></section>`;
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
  root.JFFLPbpChart = { render, decorate };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.JFFLPbpChart;
})(typeof globalThis !== 'undefined' ? globalThis : this);

/* Step 4: independently authenticated static snapshot. Legacy entry stays available
 * when static loading has not been enabled. A failed static load MUST NOT fall
 * back to an unverified curve. No source JSON or league object is mutated. */
(function (root) {
  'use strict';
  const legacy = root.JFFLPbpChart;
  const esc = (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    );
  const finite = (v) => typeof v === 'number' && Number.isFinite(v),
    pct = (v) => (v * 100).toFixed(2) + '%',
    score = (v) => v.toFixed(2);
  let enabled = false,
    snapshot = { matchups: [] },
    pending = null,
    accepted = null,
    activeDir = 'data';
  const dirCache = {};
  const adaptedCurveCache = new WeakMap();
  let resolveLeague;
  let leagueReady = new Promise((resolve) => {
    resolveLeague = resolve;
  });
  function reset() {
    snapshot = { matchups: [] };
    pending = null;
    accepted = null;
    leagueReady = new Promise((resolve) => {
      resolveLeague = resolve;
    });
  }
  function validManifest(m) {
    return (
      m &&
      m.schemaVersion === 1 &&
      Number.isInteger(m.season) &&
      Number.isInteger(m.week) &&
      m.week > 0 &&
      typeof m.snapshotFile === 'string' &&
      /^[A-Za-z0-9][A-Za-z0-9._-]*\.json$/.test(m.snapshotFile) &&
      !m.snapshotFile.includes('..') &&
      typeof m.snapshotSha256 === 'string' &&
      /^[a-f0-9]{64}$/i.test(m.snapshotSha256) &&
      Array.isArray(m.allowedIds) &&
      m.allowedIds.every(Number.isInteger) &&
      new Set(m.allowedIds).size === m.allowedIds.length &&
      (m.eventLabel === undefined || typeof m.eventLabel === 'string')
    );
  }
  function pageReady(signal) {
    return new Promise((resolve, reject) => {
      const abort = () => reject(new DOMException('Timed out', 'AbortError'));
      if (signal.aborted) {
        abort();
        return;
      }
      signal.addEventListener('abort', abort, { once: true });
      leagueReady.then((data) => {
        signal.removeEventListener('abort', abort);
        resolve(data);
      });
    });
  }
  function valid(c) {
    return (
      c &&
      typeof c.calibration?.note === 'string' &&
      Array.isArray(c.points) &&
      c.points.length >= 2 &&
      c.points.every(
        (p, i) =>
          p &&
          ['t', 'homeProb', 'awayProb', 'homeScore', 'awayScore', 'sigma'].every((k) =>
            finite(p[k])
          ) &&
          p.t >= 0 &&
          p.homeProb >= 0 &&
          p.homeProb <= 1 &&
          p.awayProb >= 0 &&
          p.awayProb <= 1 &&
          Math.abs(p.homeProb + p.awayProb - 1) < 0.00001 &&
          (!i || p.t >= c.points[i - 1].t)
      )
    );
  }
  async function loadSnapshot(opts) {
    enabled = true;
    const regActive = root.JFFLLeagueRegistry?.getActive?.();
    const dataDir = String((opts && opts.dataDir) || regActive?.dataDir || 'data').replace(
      /^\/+|\/+$/g,
      ''
    );
    if (dataDir !== activeDir) {
      activeDir = dataDir;
      reset();
    }
    if (dirCache[dataDir]) {
      snapshot = dirCache[dataDir].snapshot;
      accepted = dirCache[dataDir].accepted;
      return Promise.resolve();
    }
    if (pending) return pending;
    pending = (async () => {
      // PBP 快照约 1.4 MB，手机网络可能超过 5 秒；原硬超时会直接中止请求并整块隐藏曲线。
      // 该加载是可选增强且完全不阻塞页面，因此放宽到 90 秒，避免慢网下误判为无数据。
      const ctl = new AbortController(),
        timer = setTimeout(() => ctl.abort(), 90000);
      try {
        const mr = await fetch(`${dataDir}/pbp-manifest.json`, {
          cache: 'no-cache',
          signal: ctl.signal,
        });
        if (!mr.ok) return;
        const manifest = await mr.json();
        if (!validManifest(manifest)) return;
        // displayData is already called by init: wait for the actual selected league,
        // without changing app.js or blocking its API -> static fallback pipeline.
        const page = await pageReady(ctl.signal);
        if (manifest.season !== page.season || manifest.week !== page.week) {
          console.warn('PBP_WEEK_MISMATCH: manifest disabled');
          return;
        }
        const r = await fetch(`${dataDir}/${manifest.snapshotFile}`, {
          cache: 'no-cache',
          signal: ctl.signal,
        });
        if (!r.ok) return;
        const bytes = await r.arrayBuffer();
        if (!root.crypto?.subtle) {
          console.error('PBP_HASH_UNAVAILABLE: static curve disabled');
          return;
        }
        const digest = Array.from(
          new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)),
          (b) => b.toString(16).padStart(2, '0')
        ).join('');
        if (digest !== manifest.snapshotSha256.toLowerCase()) {
          console.error('PBP_HASH_MISMATCH: static curve disabled');
          return;
        }
        const data = JSON.parse(new TextDecoder().decode(bytes));
        if (data.schemaVersion !== 1 || !Array.isArray(data.matchups)) return;
        if (data.season !== manifest.season || data.week !== manifest.week) {
          console.warn('PBP_WEEK_MISMATCH: snapshot disabled');
          return;
        }
        const snapIds = new Set(data.matchups.map((m) => m && m.id));
        if (!manifest.allowedIds.every((id) => snapIds.has(id))) return;
        const ALLOWED = new Set(manifest.allowedIds);
        snapshot = data;
        accepted = { manifest, ALLOWED };
        dirCache[dataDir] = { snapshot, accepted };
      } catch {
        /* Network, timeout and JSON failure are optional-data failures. */
      } finally {
        clearTimeout(timer);
      }
    })();
    return pending;
  }
  function displayMatch(match, data) {
    if (!enabled) return match;
    const view = { ...match };
    delete view.pbpCurve;
    if (
      !accepted?.ALLOWED.has(match.id) ||
      snapshot.season !== data.season ||
      snapshot.week !== data.week
    )
      return view;
    const entry = snapshot.matchups.find((m) => m.id === match.id);
    if (!entry) return view;
    if (
      entry.homeTeamId !== match.sides.home?.teamId ||
      entry.awayTeamId !== match.sides.away?.teamId
    ) {
      console.warn('PBP_TEAM_MISMATCH: ' + match.id);
      return view;
    }
    if (!valid(entry.pbpCurve)) return view;
    // isKeyPlay=false is a view adapter for Fusion.safeCurve, not an invented event.
    let adapted = adaptedCurveCache.get(entry);
    if (!adapted) {
      adapted = {
        ...entry.pbpCurve,
        _verifiedStatic: true,
        points: entry.pbpCurve.points.map((p) => ({ ...p, isKeyPlay: false })),
      };
      adaptedCurveCache.set(entry, adapted);
    }
    view.pbpCurve = adapted;
    view._staticPbp = true;
    view._pbpHome = data.teams.find((t) => t.id === entry.homeTeamId);
    view._pbpAway = data.teams.find((t) => t.id === entry.awayTeamId);
    return view;
  }
  function displayData(data) {
    resolveLeague(data);
    return enabled ? { ...data, matchups: data.matchups.map((m) => displayMatch(m, data)) } : data;
  }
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
  function render(match, stamp) {
    if (!enabled) return legacy.render(match, stamp);
    const c = match.pbpCurve;
    if (!match._staticPbp || !accepted?.ALLOWED.has(match.id) || !valid(c)) return '';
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
    // jumpEvents 是权威事件列表：空数组表示筛选后无合格事件，不回退到旧算法。
    // 仅当快照完全没有该字段时才使用旧的相邻节点挑选逻辑（向后兼容）。
    const hasJumpEvents = Object.prototype.hasOwnProperty.call(c, 'jumpEvents');
    const picked = [];
    if (hasJumpEvents) {
      const seen = new Set();
      // pointIndex 越界时用 event.t 就近映射：事件绝不允许因点数不一致而被静默丢弃。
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
    // 密集区消解：横坐标相距过近的事件分配到不同垂直轨道，并用引线连回真实点位。
    // 圆点不得偏离真实坐标（那会伪造数据），只允许编号牌错位 + 引线。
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
   <p class="pbpx-note">${accepted.manifest.eventLabel?.trim() ? '比分截至 ' + esc(accepted.manifest.eventLabel) + ' 本场 NFL 比赛，非本周 Fantasy 最终分' : '比分截至本场已发布 NFL 比赛，非本周 Fantasy 最终分'}。胜率含未赛球员预计分，是对阵胜率，不是 NFL 球队胜率；曲线终点不代表本周最终结果。</p>
   <p class="pbpx-meta">数据来自 NFLVerse（${esc(c.source)}），提供本场逐档 PBP 胜率曲线。</p>
  </section>`;
  }
  function nearestPointIndex(points, t) {
    if (!Array.isArray(points) || points.length <= 1) return 0;
    if (t <= points[0].t) return 0;
    const last = points.length - 1;
    if (t >= points[last].t) return last;
    let lo = 0,
      hi = last;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (points[mid].t < t) lo = mid + 1;
      else hi = mid;
    }
    if (lo === 0) return 0;
    return Math.abs(points[lo].t - t) <= Math.abs(points[lo - 1].t - t) ? lo : lo - 1;
  }
  function bind(section, curve) {
    const points = curve.points,
      svg = section.querySelector('[data-pbp-svg]'),
      scrollWrap = section.querySelector('.pbpx-scroll'),
      cursor = section.querySelector('[data-pbp-cursor]'),
      ring = section.querySelector('[data-pbp-ring]');
    const dataMax = Number(section.dataset.pbpMax),
      PL = Number(section.dataset.pbpPl),
      PR = Number(section.dataset.pbpPr);
    const xOf = (t) => PL + Math.max(0, Math.min(1, t / dataMax)) * (PR - PL);
    let selected = points.length - 1;
    let cachedRect = null;
    let moveRaf = null;
    let pendingClientX = 0;
    function select(i) {
      selected = Math.max(0, Math.min(points.length - 1, i));
      const p = points[selected],
        x = xOf(p.t);
      if (cursor) {
        cursor.setAttribute('x1', x);
        cursor.setAttribute('x2', x);
      }
      if (ring) {
        ring.setAttribute('cx', x);
        ring.setAttribute('cy', 30 + 180 * (1 - p.awayProb));
      }
    }
    function readRect() {
      if (!cachedRect || cachedRect.width <= 0) {
        cachedRect = svg.getBoundingClientRect();
      }
      return cachedRect;
    }
    function pointAtClientX(clientX) {
      const r = readRect();
      if (!r || r.width <= 0) return;
      const vx = ((clientX - r.left) / r.width) * 1160;
      const t = Math.max(0, Math.min(1, (vx - PL) / (PR - PL))) * dataMax;
      select(nearestPointIndex(points, t));
    }
    // 事件列表 ↔ 曲线圆点联动：点条目/编号或曲线圆点，对应曲线圆点显示黄色高亮。
    // 编号与圆点按同一 picked 顺序生成，直接按序号一一对应。
    const circles = [...section.querySelectorAll('svg circle.pbpx-ev[data-pbp-ev]')];
    const items = [...section.querySelectorAll('.pbpx-events > li[data-pbp-ev]')];
    function clearActive() {
      for (const c of circles) c.classList.remove('sel');
      for (const li of items) {
        li.classList.remove('sel');
        const n = li.querySelector('.pbpx-evnum');
        if (n) n.classList.remove('sel');
      }
    }
    function focusEvent(n) {
      const idx = Number(n) - 1,
        c = circles[idx];
      if (!c) return;
      clearActive();
      c.classList.add('sel');
      const li = items[idx];
      if (li) {
        li.classList.add('sel');
        const badge = li.querySelector('.pbpx-evnum');
        if (badge) badge.classList.add('sel');
      }
      const cx = Number(c.getAttribute('cx')),
        cy = Number(c.getAttribute('cy'));
      if (cursor) {
        cursor.setAttribute('x1', cx);
        cursor.setAttribute('x2', cx);
      }
      if (ring) {
        ring.setAttribute('cx', cx);
        ring.setAttribute('cy', cy);
      }
    }
    items.forEach((li, i) => {
      li.addEventListener('click', () => focusEvent(i + 1));
      li.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          focusEvent(i + 1);
        }
      });
    });
    circles.forEach((c, i) =>
      c.addEventListener('click', (e) => {
        e.stopPropagation();
        focusEvent(i + 1);
      })
    );
    svg.addEventListener('pointerenter', () => {
      cachedRect = svg.getBoundingClientRect();
    });
    if (scrollWrap) {
      scrollWrap.addEventListener(
        'scroll',
        () => {
          cachedRect = null;
        },
        { passive: true }
      );
    }
    svg.addEventListener('pointermove', (e) => {
      if (e.pointerType === 'touch') return;
      pendingClientX = e.clientX;
      if (moveRaf !== null) return;
      moveRaf = requestAnimationFrame(() => {
        moveRaf = null;
        pointAtClientX(pendingClientX);
      });
    });
    svg.addEventListener('click', (e) => {
      cachedRect = svg.getBoundingClientRect();
      pointAtClientX(e.clientX);
    });
    select(selected);
  }

  function decorate(container, match, stamp) {
    if (!enabled) return legacy.decorate(container, match, stamp);
    const html = render(match, stamp);
    if (!html) return false;
    const anchor =
      container.querySelector('.section-note') ||
      container.querySelector('.detail-score') ||
      container.firstElementChild;
    if (!anchor) return false;
    anchor.insertAdjacentHTML('afterend', html);
    bind(anchor.nextElementSibling, match.pbpCurve);
    return true;
  }
  // 无 PBP 曲线时保留「逐档胜率」区块空间，仅显示等待说明，不载入任何数据。
  function placeholder() {
    return `<section class="friend-only pbpx pbp-placeholder" aria-label="逐档胜率待同步"><div class="pbpx-head"><h3>逐档对阵胜率</h3><span>等待比赛与数据同步</span></div><p class="report-muted">本周比赛尚未开始。比赛结束后并完成数据同步后，这里会自动加载逐档胜率走势。</p></section>`;
  }
  root.JFFLPbpChart = {
    render,
    decorate,
    bind,
    nearestPointIndex,
    resolveBands,
    loadSnapshot,
    reset,
    displayMatch,
    displayData,
    legacy,
    placeholder,
    ready: () => pending || Promise.resolve(),
  };
})(typeof globalThis !== 'undefined' ? globalThis : this);
