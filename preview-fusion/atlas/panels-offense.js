/* Interactive full-panel visualizers for Offense Atlas positions: QB, RB, WR, TE. */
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

  const DEPTH_BINS = [
    ['30_plus', '30+ 码'],
    ['20_29', '20–29 码'],
    ['10_19', '10–19 码'],
    ['0_9', '0–9 码'],
    ['behind', '线后 <0'],
  ];
  const DIRS = [
    ['left', '左路'],
    ['middle', '中路'],
    ['right', '右路'],
  ];
  const RB_LANES = [
    ['left_end', '左外端 LE'],
    ['left_tackle', '左截锋 LT'],
    ['left_guard', '左护锋 LG'],
    ['middle', '中路 C'],
    ['right_guard', '右护锋 RG'],
    ['right_tackle', '右截锋 RT'],
    ['right_end', '右外端 RE'],
  ];

  const fNum = (v, d = 2) => (v != null && Number.isFinite(Number(v)) ? Number(v).toFixed(d) : '—');
  const fPct = (v) =>
    v != null && Number.isFinite(Number(v)) ? `${(Number(v) * 100).toFixed(1)}%` : '—';

  function heatBg(val, maxVal, signed = false) {
    if (val == null || !Number.isFinite(Number(val))) return 'background:#ffffff06';
    const n = Number(val);
    if (signed) {
      const lim = Math.max(0.15, maxVal || 0.5);
      const alpha = (0.08 + 0.34 * Math.min(1, Math.abs(n) / lim)).toFixed(3);
      return n >= 0
        ? `background:rgba(81,222,199,${alpha})`
        : `background:rgba(244,63,94,${alpha})`;
    }
    if (n <= 0 || !maxVal) return 'background:#ffffff06';
    const alpha = (0.08 + 0.36 * Math.min(1, n / maxVal)).toFixed(3);
    return `background:rgba(81,222,199,${alpha})`;
  }

  function zoneValue(z, metric, countKey) {
    if (!z) return null;
    if (metric === 'comp') return z[countKey] ? (z.comp || 0) / z[countKey] : null;
    if (metric === 'epa') return z.epa;
    if (metric === 'cpoe') return z.cpoe;
    if (metric === 'yds') return z.yds;
    return z[countKey];
  }

  function formatZoneCell(z, metric, countKey) {
    const val = zoneValue(z, metric, countKey);
    if (val == null || !Number.isFinite(Number(val))) return '—';
    if (metric === 'comp') return `${(Number(val) * 100).toFixed(0)}%`;
    if (metric === 'epa') return Number(val).toFixed(2);
    if (metric === 'cpoe') return `${Number(val) > 0 ? '+' : ''}${Number(val).toFixed(1)}%`;
    return String(Math.round(Number(val)));
  }

  function zoneDetailText(z, depthLabel, dirLabel, isQb) {
    if (!z) return `${depthLabel} · ${dirLabel}：本季暂无样本`;
    const att = isQb ? z.att || 0 : z.tar || 0;
    const compPct = att ? ((z.comp ?? z.rec ?? 0) / att) * 100 : 0;
    const mainLabel = isQb
      ? `${z.comp || 0}/${att} (${compPct.toFixed(1)}%)`
      : `${z.rec || 0}/${att} 接 (${compPct.toFixed(1)}%)`;
    const extra = isQb ? ` · ${z.int || 0} INT · CPOE ${fNum(z.cpoe, 1)}%` : '';
    return `${depthLabel} · ${dirLabel}：${mainLabel} · ${z.yds || 0} 码 · ${z.td || 0} TD · EPA ${fNum(z.epa, 2)}${extra}`;
  }

  function renderZoneGridSection(zones, opts) {
    const countKey = opts.isQb ? 'att' : 'tar';
    const metric = opts.metric || countKey;
    const map = new Map((zones || []).map((z) => [`${z.depth}:${z.dir}`, z]));
    const signed = metric === 'epa' || metric === 'cpoe';
    const vals = (zones || [])
      .map((z) => zoneValue(z, metric, countKey))
      .filter((v) => v != null && Number.isFinite(Number(v)))
      .map((v) => Math.abs(Number(v)));
    const maxVal = vals.length ? Math.max(...vals) : 1;

    const pills = opts.metrics
      .map(
        ([k, label]) =>
          `<button type="button" class="atlas-metric-pill${metric === k ? ' active' : ''}" data-off-metric="${k}">${esc(label)}</button>`
      )
      .join('');

    const headRow =
      '<div class="atlas-zone-corner">深度 \\ 方向</div>' +
      DIRS.map(([, dLabel]) => `<div class="atlas-zone-colh">${esc(dLabel)}</div>`).join('');

    const bodyRows = DEPTH_BINS.map(([dKey, dLabel]) => {
      const cells = DIRS.map(([dirKey, dirLabel]) => {
        const z = map.get(`${dKey}:${dirKey}`);
        const val = zoneValue(z, metric, countKey);
        const sub = z ? `${z[countKey] || 0}${opts.isQb ? '传' : '标'}` : '0';
        const key = `${dKey}:${dirKey}`;
        return (
          `<button type="button" class="atlas-zone-cell" style="${heatBg(val, maxVal, signed)}" ` +
          `data-zone-key="${key}" data-zone-d="${esc(dLabel)}" data-zone-l="${esc(dirLabel)}">` +
          `<strong>${esc(formatZoneCell(z, metric, countKey))}</strong><small>${esc(sub)}</small></button>`
        );
      }).join('');
      return `<div class="atlas-zone-rowh">${esc(dLabel)}</div>${cells}`;
    }).join('');

    const firstZone = (zones || [])[0];
    const firstDepth = DEPTH_BINS.find(([k]) => k === firstZone?.depth)?.[1] || DEPTH_BINS[3][1];
    const firstDir = DIRS.find(([k]) => k === firstZone?.dir)?.[1] || DIRS[1][1];

    return (
      '<section class="atlas-off-section">' +
      `<div class="atlas-rh"><h3>${esc(opts.title)}</h3><div class="atlas-metric-pills">${pills}</div></div>` +
      `<div class="atlas-zone-grid">${headRow}${bodyRows}</div>` +
      `<div class="atlas-zone-readout" data-zone-readout>${esc(zoneDetailText(firstZone, firstDepth, firstDir, opts.isQb))}</div>` +
      '</section>'
    );
  }

  function renderQbPanel(player, metric = 'att') {
    const p = player.panel || {};
    const zoneHtml = renderZoneGridSection(p.zones || [], {
      isQb: true,
      metric,
      title: '15 区域传球落点热图',
      metrics: [
        ['att', '尝试'],
        ['comp', '完成率'],
        ['yds', '码数'],
        ['epa', 'EPA'],
        ['cpoe', 'CPOE'],
      ],
    });

    const ftnCards = [
      ['假跑真传 Play Action', `${p.paCount || 0} 次`, `EPA ${fNum(p.paEpa, 3)}`],
      ['抗突袭 (5+ Rushers)', `${p.blitzCount || 0} 次`, `EPA ${fNum(p.blitzEpa, 3)}`],
      ['移动出袋 Out of Pocket', `${p.oopCount || 0} 次`, `EPA ${fNum(p.oopEpa, 3)}`],
      ['Screen / RPO', `${p.screenCount || 0} / ${p.rpoCount || 0}`, '屏风传 / RPO 次数'],
      ['自主冲球 Scrambles', `${p.scrambles || 0} 次`, `${p.scrambleYards || 0} 码`],
      ['被擒杀 Sacks', `${p.sacksPbp || 0} 次`, `擒杀率 ${fPct(p.sackRate)}`],
    ]
      .map(
        ([k, v, s]) =>
          `<div class="atlas-split-card"><span>${esc(k)}</span><strong>${esc(v)}</strong><small>${esc(s)}</small></div>`
      )
      .join('');

    const recRows = (p.topReceivers || [])
      .map((r) => {
        const cpct = r.targets ? ((r.rec / r.targets) * 100).toFixed(1) + '%' : '—';
        return (
          `<tr><td><button type="button" class="atlas-link-btn" data-jump-player="${esc(r.playerId)}">${esc(r.name)}</button></td>` +
          `<td>${r.targets}</td><td>${r.rec} (${cpct})</td><td>${r.yds}</td><td>${r.td}</td></tr>`
        );
      })
      .join('');

    return (
      zoneHtml +
      `<section class="atlas-off-section"><div class="atlas-rh"><h3>战术环境与口袋压力拆解</h3><span>FTN CHARTING & PBP</span></div>` +
      `<div class="atlas-split-grid">${ftnCards}</div></section>` +
      (recRows
        ? '<section class="atlas-off-section"><div class="atlas-rh"><h3>头号接球手连线</h3><span>点击姓名跳转</span></div>' +
          '<div class="atlas-mini-table-wrap"><table class="atlas-mini-table"><thead><tr><th>接球手</th><th>目标</th><th>接球</th><th>码数</th><th>TD</th></tr></thead>' +
          `<tbody>${recRows}</tbody></table></div></section>`
        : '')
    );
  }

  function laneVal(item, metric) {
    if (!item) return null;
    if (metric === 'ypc') return item.carries ? (item.yds || 0) / item.carries : null;
    if (metric === 'epa') return item.epa;
    if (metric === 'success') return item.successRate;
    return item.carries;
  }

  function renderRbPanel(player, metric = 'carries') {
    const p = player.panel || {};
    const laneMap = new Map((p.directions || []).map((d) => [d.lane, d]));
    const vals = (p.directions || [])
      .map((d) => laneVal(d, metric))
      .filter((v) => v != null && Number.isFinite(Number(v)))
      .map((v) => Math.abs(Number(v)));
    const maxVal = vals.length ? Math.max(...vals) : 1;
    const signed = metric === 'epa';

    const pills = [
      ['carries', '冲球次'],
      ['ypc', '均码 YPC'],
      ['epa', 'EPA'],
      ['success', '成功率'],
    ]
      .map(
        ([k, l]) =>
          `<button type="button" class="atlas-metric-pill${metric === k ? ' active' : ''}" data-off-metric="${k}">${esc(l)}</button>`
      )
      .join('');

    const lanesHtml = RB_LANES.map(([k, label]) => {
      const d = laneMap.get(k);
      const val = laneVal(d, metric);
      const txt =
        val == null
          ? '—'
          : metric === 'success'
            ? fPct(val)
            : metric === 'carries'
              ? String(Math.round(val))
              : fNum(val, 2);
      return (
        `<button type="button" class="atlas-lane-cell" style="${heatBg(val, maxVal, signed)}" data-lane-key="${k}" data-lane-label="${esc(label)}">` +
        `<span>${esc(label)}</span><strong>${esc(txt)}</strong><small>${d ? `${d.carries}次/${d.yds}码` : '0次'}</small></button>`
      );
    }).join('');

    const firstLane = RB_LANES.map(([k, l]) => [laneMap.get(k), l]).find(([d]) => d);
    const laneSummary = firstLane
      ? `${firstLane[1]}：${firstLane[0].carries} 冲 · ${firstLane[0].yds} 码 · ${firstLane[0].td || 0} TD · EPA ${fNum(firstLane[0].epa, 2)} · 成功率 ${fPct(firstLane[0].successRate)}`
      : '暂无冲球通道样本';

    const lYpc = Number(p.lightBoxYpc) || 0;
    const hYpc = Number(p.heavyBoxYpc) || 0;
    const boxMax = Math.max(4, lYpc, hYpc);

    return (
      '<section class="atlas-off-section">' +
      `<div class="atlas-rh"><h3>七方向冲球通道热图（进攻视角）</h3><div class="atlas-metric-pills">${pills}</div></div>` +
      `<div class="atlas-lane-grid">${lanesHtml}</div>` +
      `<div class="atlas-zone-readout" data-lane-readout>${esc(laneSummary)}</div></section>` +
      '<div class="atlas-two-col">' +
      '<section class="atlas-off-section"><div class="atlas-rh"><h3>FTN 防守箱体人数对抗</h3><span>LIGHT vs HEAVY BOX</span></div>' +
      `<div class="atlas-box-compare">` +
      `<div><div class="atlas-box-row"><span>轻箱 ≤6 人 (${p.lightBoxCarries || 0} 冲)</span><strong>${fNum(p.lightBoxYpc)} YPC</strong></div><div class="atlas-k-track"><span style="width:${((lYpc / boxMax) * 100).toFixed(1)}%;background:#51dec7"></span></div></div>` +
      `<div><div class="atlas-box-row"><span>重箱 8+ 人 (${p.heavyBoxCarries || 0} 冲)</span><strong>${fNum(p.heavyBoxYpc)} YPC</strong></div><div class="atlas-k-track"><span style="width:${((hYpc / boxMax) * 100).toFixed(1)}%;background:#ffca72"></span></div></div>` +
      '</div></section>' +
      '<section class="atlas-off-section"><div class="atlas-rh"><h3>红区门线漏斗与爆发指标</h3><span>OPPORTUNITY & EXPLOSIVE</span></div>' +
      '<div class="atlas-funnel">' +
      `<div><span>全部冲球</span><strong>${p.carriesPbp || 0}</strong></div>` +
      `<div><span>红区 ≤20 码</span><strong>${p.rzCarries || 0}</strong></div>` +
      `<div><span>门线 ≤5 码</span><strong>${p.glCarries || 0}</strong></div>` +
      `<div><span>10+ / 15+ 码</span><strong>${p.explosive10Plus || 0} / ${p.explosive15Plus || 0}</strong></div>` +
      `<div><span>成功率 / 受阻率</span><strong>${fPct(p.successRate)} / ${fPct(p.stuffedRate)}</strong></div>` +
      '</div></section></div>'
    );
  }

  function renderReceiverPanel(player, metric = 'tar') {
    const p = player.panel || {};
    const zoneHtml = renderZoneGridSection(p.zones || [], {
      isQb: false,
      metric,
      title: '15 区域接球目标热图',
      metrics: [
        ['tar', '目标'],
        ['rec', '接球'],
        ['yds', '码数'],
        ['epa', 'EPA'],
      ],
    });

    const ftnCards = [
      ['平均纵深 aDOT', `${fNum(p.adot, 1)} 码`, '目标传球空中距离'],
      ['接球后推进 YAC', `${fNum(p.yacPerRec, 2)} 码`, `超预期 YAC ${fNum(p.yacOe, 2)}`],
      ['FTN 漏接率', fPct(p.dropRate), `${p.drops || 0} / ${p.catchableTargets || 0} 可接目标`],
      [
        'FTN 对抗接球',
        fPct(p.contestedRate),
        `${p.contestedCatches || 0} / ${p.contestedTargets || 0} 对抗`,
      ],
      ['红区目标 / 达阵', `${p.rzTargets || 0} / ${p.rzTds || 0}`, `终结率 ${fPct(p.rzConvRate)}`],
      ['端区目标 / 20+ 大码', `${p.ezTargets || 0} / ${p.bigRec20Plus || 0}`, '端区与爆发机会'],
    ]
      .map(
        ([k, v, s]) =>
          `<div class="atlas-split-card"><span>${esc(k)}</span><strong>${esc(v)}</strong><small>${esc(s)}</small></div>`
      )
      .join('');

    const degNote = p.manZoneDegraded
      ? '<div class="atlas-degraded-note">ℹ 2026 年 <code>pbp_participation</code> 上游尚未发布，盯人/区域覆盖对抗矩阵已自动降级留空，核心纵深、YAC 与 FTN 质量标签全部就绪。</div>'
      : '';

    return (
      zoneHtml +
      `<section class="atlas-off-section"><div class="atlas-rh"><h3>路线纵深、YAC 与红区漏斗</h3><span>PBP & FTN CHARTING</span></div>` +
      `<div class="atlas-split-grid">${ftnCards}</div>${degNote}</section>`
    );
  }

  function renderOffensePanelMarkup(player, opts = {}) {
    if (!player) return '';
    if (player.position === 'QB') return renderQbPanel(player, opts.metric || 'att');
    if (player.position === 'RB') return renderRbPanel(player, opts.metric || 'carries');
    if (player.position === 'WR' || player.position === 'TE') {
      return renderReceiverPanel(player, opts.metric || 'tar');
    }
    return '';
  }

  function bindOffensePanelInteractions(container, player, opts = {}) {
    if (!container || !player) return;
    const p = player.panel || {};
    const zoneMap = new Map((p.zones || []).map((z) => [`${z.depth}:${z.dir}`, z]));
    const laneMap = new Map((p.directions || []).map((d) => [d.lane, d]));

    container.querySelectorAll('[data-off-metric]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const nextMetric = btn.getAttribute('data-off-metric');
        container.innerHTML = renderOffensePanelMarkup(player, { metric: nextMetric });
        bindOffensePanelInteractions(container, player, opts);
      });
    });

    container.querySelectorAll('[data-zone-key]').forEach((cell) => {
      const show = () => {
        const z = zoneMap.get(cell.getAttribute('data-zone-key'));
        const out = container.querySelector('[data-zone-readout]');
        if (out) {
          out.textContent = zoneDetailText(
            z,
            cell.getAttribute('data-zone-d'),
            cell.getAttribute('data-zone-l'),
            player.position === 'QB'
          );
        }
      };
      cell.addEventListener('click', show);
      cell.addEventListener('mouseenter', show);
      cell.addEventListener('focus', show);
    });

    container.querySelectorAll('[data-lane-key]').forEach((cell) => {
      const show = () => {
        const d = laneMap.get(cell.getAttribute('data-lane-key'));
        const out = container.querySelector('[data-lane-readout]');
        const label = cell.getAttribute('data-lane-label') || '';
        if (out) {
          out.textContent = d
            ? `${label}：${d.carries} 冲 · ${d.yds} 码 · ${d.td || 0} TD · EPA ${fNum(d.epa, 2)} · 成功率 ${fPct(d.successRate)}`
            : `${label}：本季暂无冲球样本`;
        }
      };
      cell.addEventListener('click', show);
      cell.addEventListener('mouseenter', show);
      cell.addEventListener('focus', show);
    });

    container.querySelectorAll('[data-jump-player]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const targetId = btn.getAttribute('data-jump-player');
        if (targetId && typeof opts.onJumpPlayer === 'function') opts.onJumpPlayer(targetId);
      });
    });
  }

  const api = {
    DEPTH_BINS,
    DIRS,
    RB_LANES,
    renderQbPanel,
    renderRbPanel,
    renderReceiverPanel,
    renderOffensePanelMarkup,
    bindOffensePanelInteractions,
  };

  root.JFFLAtlasOffensePanels = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
