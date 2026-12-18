/* Interactive full-panel visualizers for Defense IDP (DL/LB/DB) & Kicker (K) Atlas positions. */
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
  const scoring =
    root.JFFLAtlasScoring || (typeof require === 'function' ? require('./scoring.js') : null);

  const KICK_BANDS = [
    ['0_29', '<30 码'],
    ['30_39', '30–39 码'],
    ['40_49', '40–49 码'],
    ['50_59', '50–59 码'],
    ['60_plus', '60+ 码'],
  ];

  const fPct = (v) =>
    v != null && Number.isFinite(Number(v)) ? `${(Number(v) * 100).toFixed(1)}%` : '—';

  function kickBandOf(dist) {
    const d = Number(dist) || 0;
    if (d < 30) return '0_29';
    if (d < 40) return '30_39';
    if (d < 50) return '40_49';
    if (d < 60) return '50_59';
    return '60_plus';
  }

  function scoreSingleFgKick(kick, rules = {}) {
    const res = String(kick?.result || '').toLowerCase();
    if (res !== 'made') return Number(rules['FG Missed'] ?? 0);
    const d = Number(kick?.dist) || 0;
    if (d >= 60) return Number(rules['FG Made (60+ yds)'] ?? rules['FG Made (50-59 yds)'] ?? 6);
    if (d >= 50) return Number(rules['FG Made (50-59 yds)'] ?? 5);
    if (d >= 40) return Number(rules['FG Made (40-49 yds)'] ?? 4);
    return Number(rules['FG Made (0-39 yds)'] ?? 3);
  }

  function renderIdpPanel(player) {
    const p = player.panel || {};
    const t = player.totals || {};
    const s = player.snaps || {};
    const defSnaps = Number(s.defSnaps) || 0;
    const per100 = (val) => (defSnaps > 0 ? ((Number(val || 0) * 100) / defSnaps).toFixed(2) : '—');
    const subPos = scoring?.normalizeSubPos
      ? scoring.normalizeSubPos(player.rawPosition || player.position)
      : player.rawPosition || player.position;

    const totTkl = (Number(t.solo_tackles) || 0) + (Number(t.assisted_tackles) || 0);
    const turnovers =
      (Number(t.def_int) || 0) + (Number(t.forced_fumble) || 0) + (Number(t.fumble_rec) || 0);
    const snapPct = Math.max(0, Math.min(100, (Number(s.defSnapPct) || 0) * 100));

    const cards = [
      ['百档擒抱', per100(totTkl), `独 ${t.solo_tackles || 0} + 协 ${t.assisted_tackles || 0}`],
      ['百档 TFL', per100(t.tfl), `总计 ${t.tfl || 0} 次`],
      ['百档 QB 撞击', per100(t.qb_hits), `总计 ${t.qb_hits || 0} 次`],
      ['擒杀 Sacks', `${t.sacks || 0}`, `百档 ${per100(t.sacks)}`],
      ['破传 PD / 抄截', `${t.passes_defended || 0} / ${t.def_int || 0}`, '防传直接干扰'],
      ['球权制造事件', `${turnovers}`, `造掉 ${t.forced_fumble || 0} · 收掉 ${t.fumble_rec || 0}`],
    ]
      .map(
        ([k, v, sub]) =>
          `<div class="atlas-split-card"><span>${esc(k)}</span><strong>${esc(v)}</strong><small>${esc(sub)}</small></div>`
      )
      .join('');

    const runRate = Math.max(0, Math.min(100, (Number(p.runTackleRate) || 0) * 100));
    const passRate = Math.max(0, Math.min(100, (Number(p.passTackleRate) || 0) * 100));

    return (
      '<section class="atlas-off-section">' +
      `<div class="atlas-rh"><h3>IDP 出勤率与百档产出效率</h3>` +
      `<span class="atlas-subpos-tag">${esc(player.position)} 池 · 工资帽细类 ${esc(subPos)}</span></div>` +
      '<div class="atlas-box-compare">' +
      `<div><div class="atlas-box-row"><span>常规赛防守 Snap：<strong>${defSnaps}</strong> 档（特勤 ${s.stSnaps || 0} 档 · ${s.snapGames || player.games} 场）</span><strong>出勤 ${fPct(s.defSnapPct)}</strong></div>` +
      `<div class="atlas-k-track"><span style="width:${snapPct.toFixed(1)}%;background:#51dec7"></span></div></div>` +
      '</div>' +
      `<div class="atlas-split-grid">${cards}</div>` +
      '</section>' +
      '<div class="atlas-two-col">' +
      '<section class="atlas-off-section"><div class="atlas-rh"><h3>防跑 vs 防传事件分布</h3><span>RUN vs PASS SPLITS</span></div>' +
      '<div class="atlas-box-compare">' +
      `<div><div class="atlas-box-row"><span>防跑擒抱 (${p.runTackles || 0} 次)</span><strong>${fPct(p.runTackleRate)}</strong></div><div class="atlas-k-track"><span style="width:${runRate.toFixed(1)}%;background:#51dec7"></span></div></div>` +
      `<div><div class="atlas-box-row"><span>防接球后擒抱 (${p.passTackles || 0} 次)</span><strong>${fPct(p.passTackleRate)}</strong></div><div class="atlas-k-track"><span style="width:${passRate.toFixed(1)}%;background:#62bde6"></span></div></div>` +
      '</div></section>' +
      '<section class="atlas-off-section"><div class="atlas-rh"><h3>关键档位与防跑 TFL</h3><span>SITUATIONAL IMPACT</span></div>' +
      '<div class="atlas-funnel">' +
      `<div><span>PBP 总擒抱事件</span><strong>${p.tacklesPbp || 0}</strong></div>` +
      `<div><span>防跑 TFL / 全部 TFL</span><strong>${p.runTfl || 0} / ${p.tflTotal || 0} (${fPct(p.runTflRate)})</strong></div>` +
      `<div><span>三档关键事件合计</span><strong>${p.thirdDownEvents || 0}</strong></div>` +
      '</div></section></div>' +
      '<div class="atlas-degraded-note">ℹ 2026 年 <code>pbp_participation</code> 上游尚未发布，防守阵型（2-4-5 / Nickel）留场率与个人对位丢码暂留空，出勤、擒抱、冲传与球权事件全部就绪。</div>'
    );
  }

  function kickResultLabel(res) {
    const low = String(res || '').toLowerCase();
    if (low === 'made') return '命中 Made';
    if (low === 'blocked') return '被封堵 Blocked';
    return '偏出 Missed';
  }

  function kickDetailText(k, rules) {
    if (!k) return '暂无逐脚射门明细';
    const env = k.dome
      ? '室内穹顶'
      : `室外 ${k.temp != null ? `${k.temp}°F` : '—'} / 风 ${k.wind != null ? `${k.wind}mph` : '—'}`;
    const pts = scoreSingleFgKick(k, rules);
    return `第 ${k.week} 周 · ${k.dist} 码 FG · ${kickResultLabel(k.result)} · ${env} · 本盟得分 ${pts >= 0 ? '+' : ''}${pts}`;
  }

  function renderKickerPanel(player, opts = {}) {
    const p = player.panel || {};
    const rules = opts.rules || {};
    const activeBand = opts.band || 'ALL';
    const allKicks = Array.isArray(p.kicks) ? p.kicks : [];
    const kicks =
      activeBand === 'ALL' ? allKicks : allKicks.filter((k) => kickBandOf(k.dist) === activeBand);

    const pills = [['ALL', `全部 (${allKicks.length})`]]
      .concat(KICK_BANDS)
      .map(
        ([k, label]) =>
          `<button type="button" class="atlas-metric-pill${activeBand === k ? ' active' : ''}" data-kick-band="${k}">${esc(label)}</button>`
      )
      .join('');

    const dots = kicks
      .map((k, idx) => {
        const res = String(k.result || '').toLowerCase();
        const isMade = res === 'made';
        const isBlocked = res === 'blocked';
        const distNorm = Math.max(0, Math.min(1, (Number(k.dist) - 18) / 50));
        let cx;
        let cy;
        let fill;
        if (isBlocked) {
          cx = 210 + ((idx % 5) - 2) * 18;
          cy = 176;
          fill = '#ffb16e';
        } else if (isMade) {
          const lane = ((idx * 37) % 130) - 65;
          cx = 210 + lane;
          cy = 136 - distNorm * 92;
          fill = k.dist >= 60 ? '#fff49b' : k.dist >= 50 ? '#ffce66' : '#54deba';
        } else {
          const side = idx % 2 === 0 ? -1 : 1;
          cx = 210 + side * (112 + ((idx * 17) % 36));
          cy = 132 - distNorm * 78;
          fill = '#ff8989';
        }
        return (
          `<circle class="atlas-kick-dot" cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${k.dist >= 50 ? 6 : 4.8}" ` +
          `fill="${fill}" stroke="#0b1421" stroke-width="1.4" tabindex="0" role="button" ` +
          `data-kick-idx="${idx}" aria-label="${esc(`W${k.week} ${k.dist}码 ${kickResultLabel(k.result)}`)}"/>`
        );
      })
      .join('');

    const goalpostSvg =
      '<svg class="atlas-goalpost-svg" viewBox="0 0 420 205" role="img" aria-label="踢球手球门落点示意图">' +
      '<rect x="16" y="12" width="388" height="182" rx="10" fill="var(--atlas-ring-even, #101d2f)" stroke="var(--atlas-grid-line, #334860)"/>' +
      '<line x1="210" y1="154" x2="210" y2="188" stroke="#ffce66" stroke-width="5" stroke-linecap="round"/>' +
      '<line x1="122" y1="154" x2="298" y2="154" stroke="#ffce66" stroke-width="5" stroke-linecap="round"/>' +
      '<line x1="122" y1="30" x2="122" y2="154" stroke="#ffce66" stroke-width="4" stroke-linecap="round"/>' +
      '<line x1="298" y1="30" x2="298" y2="154" stroke="#ffce66" stroke-width="4" stroke-linecap="round"/>' +
      '<text x="210" y="25" text-anchor="middle" fill="#8ea3bd" font-size="10">框内绿=命中 · 金=50+命中 · 红=偏出 · 橙=被封堵</text>' +
      dots +
      '</svg>';

    const bandsHtml = KICK_BANDS.map(([bk, label]) => {
      const b = p.bands?.[bk] || { made: 0, att: 0 };
      const pct = b.att ? (b.made / b.att) * 100 : 0;
      return (
        '<div class="atlas-band-row">' +
        `<span>${esc(label)}</span><strong>${b.made}/${b.att}</strong>` +
        `<div class="atlas-k-track"><span style="width:${pct.toFixed(1)}%;background:#51dec7"></span></div>` +
        `<em>${b.att ? `${pct.toFixed(0)}%` : '—'}</em></div>`
      );
    }).join('');

    const domeKicks = allKicks.filter((k) => k.dome);
    const outKicks = allKicks.filter((k) => !k.dome);
    const splitRate = (arr) =>
      arr.length
        ? `${arr.filter((k) => k.result === 'made').length}/${arr.length} (${((arr.filter((k) => k.result === 'made').length / arr.length) * 100).toFixed(0)}%)`
        : '暂无样本';

    const rowsHtml = kicks
      .slice()
      .reverse()
      .map((k) => {
        const pts = scoreSingleFgKick(k, rules);
        const env = k.dome ? '穹顶' : k.temp != null ? `${k.temp}°F` : '室外';
        return (
          `<tr><td>W${k.week}</td><td>${k.dist} 码</td><td>${esc(kickResultLabel(k.result))}</td>` +
          `<td>${esc(env)}</td><td>${pts >= 0 ? `+${pts}` : pts}</td></tr>`
        );
      })
      .join('');

    return (
      '<section class="atlas-off-section">' +
      `<div class="atlas-rh"><h3>交互球门落点图（按距离分档筛选）</h3><div class="atlas-metric-pills">${pills}</div></div>` +
      goalpostSvg +
      `<div class="atlas-zone-readout" data-kick-readout>${esc(kickDetailText(kicks[kicks.length - 1] || kicks[0], rules))}</div>` +
      '</section>' +
      '<div class="atlas-two-col">' +
      `<section class="atlas-off-section"><div class="atlas-rh"><h3>五档射程命中率</h3><span>FG DISTANCE BANDS</span></div><div class="atlas-band-list">${bandsHtml}</div></section>` +
      '<section class="atlas-off-section"><div class="atlas-rh"><h3>天候环境与 PAT 稳健度</h3><span>DOME vs OUTDOORS</span></div>' +
      '<div class="atlas-funnel">' +
      `<div><span>室内穹顶 FG</span><strong>${esc(splitRate(domeKicks))}</strong></div>` +
      `<div><span>室外球场 FG</span><strong>${esc(splitRate(outKicks))}</strong></div>` +
      `<div><span>附加分 PAT 命中</span><strong>${p.patMade || 0} / ${p.patAtt || 0}</strong></div>` +
      `<div><span>50+ 长距离射门</span><strong>${p.fg50Made || 0} / ${p.fg50Att || 0}</strong></div>` +
      '</div></section></div>' +
      (rowsHtml
        ? '<section class="atlas-off-section"><div class="atlas-rh"><h3>逐脚 FG 明细与当前联盟计分</h3><span>EXACT FG LOG</span></div>' +
          '<div class="atlas-mini-table-wrap"><table class="atlas-mini-table"><thead><tr><th>周次</th><th>距离</th><th>结果</th><th>球场环境</th><th>本脚得分</th></tr></thead>' +
          `<tbody>${rowsHtml}</tbody></table></div></section>`
        : '')
    );
  }

  function renderDefenseKPanelMarkup(player, opts = {}) {
    if (!player) return '';
    if (['DL', 'LB', 'DB'].includes(player.position)) return renderIdpPanel(player);
    if (player.position === 'K') return renderKickerPanel(player, opts);
    return '';
  }

  function bindDefenseKPanelInteractions(container, player, opts = {}) {
    if (!container || !player || player.position !== 'K') return;
    const p = player.panel || {};
    const rules = opts.rules || {};
    const activeBand = opts.band || 'ALL';
    const allKicks = Array.isArray(p.kicks) ? p.kicks : [];
    const kicks =
      activeBand === 'ALL' ? allKicks : allKicks.filter((k) => kickBandOf(k.dist) === activeBand);

    container.querySelectorAll('[data-kick-band]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextBand = btn.getAttribute('data-kick-band') || 'ALL';
        const nextOpts = { ...opts, band: nextBand };
        container.innerHTML = renderDefenseKPanelMarkup(player, nextOpts);
        bindDefenseKPanelInteractions(container, player, nextOpts);
      });
    });

    container.querySelectorAll('[data-kick-idx]').forEach((dot) => {
      const show = () => {
        const idx = Number(dot.getAttribute('data-kick-idx'));
        const readout = container.querySelector('[data-kick-readout]');
        if (readout && kicks[idx]) {
          readout.textContent = kickDetailText(kicks[idx], rules);
        }
      };
      dot.addEventListener('click', show);
      dot.addEventListener('mouseenter', show);
      dot.addEventListener('focus', show);
    });
  }

  const api = {
    KICK_BANDS,
    kickBandOf,
    scoreSingleFgKick,
    renderIdpPanel,
    renderKickerPanel,
    renderDefenseKPanelMarkup,
    bindDefenseKPanelInteractions,
  };

  root.JFFLAtlasDefenseKPanels = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
