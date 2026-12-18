/* Shared dual 8-axis polar radar SVG renderer + interactive axis inspector. */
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
  const TIER_COLORS = scoring?.TIER_COLORS || [
    '#98a5b9',
    '#ff8989',
    '#ffb16e',
    '#c7d6eb',
    '#ace577',
    '#54deba',
    '#ffce66',
    '#fff49b',
  ];
  const TIERS = scoring?.TIERS || ['N/A', 'E', 'D', 'C', 'B', 'A', 'S', 'S+'];

  function formatAxisValue(value, unit) {
    if (value == null || !Number.isFinite(Number(value))) return '—';
    const num = Number(value);
    if (unit === 'pct') return `${(num * 100).toFixed(1)}%`;
    return num.toFixed(2);
  }

  function polarPoint(i, r) {
    const angle = (i * Math.PI) / 4;
    return [210 + Math.sin(angle) * r, 175 - Math.cos(angle) * r];
  }

  function pointStr(i, r) {
    const [x, y] = polarPoint(i, r);
    return `${x.toFixed(2)},${y.toFixed(2)}`;
  }

  function vertexRadius(metric) {
    if (!metric || !metric.tierIndex) return 90;
    if (metric.tierIndex >= 7) {
      const over = Math.max(0, Math.min(1, Number(metric.overBoundary) || 0));
      return 100.2 + 25 * over;
    }
    return 15 * metric.tierIndex;
  }

  function renderAxisDetailMarkup(spec, metric) {
    const valText = formatAxisValue(metric?.value, spec.unit);
    const tier = metric?.tier || 'N/A';
    const tierColor = TIER_COLORS[metric?.tierIndex || 0] || TIER_COLORS[0];
    const medText = formatAxisValue(metric?.median, spec.unit);
    const rankLine =
      metric?.tierIndex && metric?.rank != null
        ? `第 ${metric.rank} / ${metric.total} 名 · P${Number(metric.percentile).toFixed(0)} · 中位数 ${medText}`
        : `样本不足，暂不评级${metric?.median != null ? ` · 池中位数 ${medText}` : ''}`;
    return (
      `<b style="color:${tierColor}">${esc(spec.label)} ${esc(valText)} ${esc(tier)}` +
      `${metric?.isBest ? ' · BEST' : ''}</b>` +
      `<div>${esc(rankLine)}</div>` +
      `<small>${esc(spec.description || '')}${spec.description ? ' · ' : ''}样本 ${esc(metric?.sample ?? 0)} / 最低门槛 ${esc(spec.minSample)}</small>`
    );
  }

  function buildRadarCard(groupAxes, ratings, meta) {
    const tone = meta.tone;
    let svg = '';
    for (let k = 6; k >= 1; k -= 1) {
      const pts = groupAxes.map((_, idx) => pointStr(idx, k * 15)).join(' ');
      const fill = k % 2 ? 'var(--atlas-ring-odd, #152338)' : 'var(--atlas-ring-even, #101d2f)';
      svg += `<polygon points="${pts}" stroke="var(--atlas-grid-line, #334860)" fill="${fill}"/>`;
    }
    groupAxes.forEach((_, idx) => {
      svg += `<polyline points="210,175 ${pointStr(idx, 90)}" stroke="var(--atlas-grid-line, #354960)"/>`;
    });
    svg +=
      '<circle cx="210" cy="175" r="90" fill="none" stroke="var(--atlas-outer-line, #8296b7)" stroke-width="1.1"/>';

    const validIndices = groupAxes
      .map((spec, idx) => (ratings[spec.key]?.tierIndex ? idx : -1))
      .filter((idx) => idx >= 0);

    if (validIndices.length === 8) {
      const poly = validIndices
        .map((idx) => pointStr(idx, vertexRadius(ratings[groupAxes[idx].key])))
        .join(' ');
      svg += `<polygon points="${poly}" fill="${tone}" opacity=".16"/>`;
    }

    for (let k = 0; k < validIndices.length; k += 1) {
      const i = validIndices[k];
      const h = validIndices[(k + 1) % validIndices.length];
      const p1 = pointStr(i, vertexRadius(ratings[groupAxes[i].key]));
      const p2 = pointStr(h, vertexRadius(ratings[groupAxes[h].key]));
      const dashed = (h - i + 8) % 8 === 1 ? '' : ' stroke-dasharray="4 5"';
      svg += `<polyline points="${p1} ${p2}" stroke="${tone}" stroke-width="2.1"${dashed}/>`;
    }

    groupAxes.forEach((spec, idx) => {
      const metric = ratings[spec.key] || { tierIndex: 0, tier: 'N/A', sample: 0 };
      const tierIdx = metric.tierIndex || 0;
      const tierColor = TIER_COLORS[tierIdx] || TIER_COLORS[0];
      let [lx, ly] = polarPoint(idx, idx % 2 ? 178 : 152);
      if (idx === 2 || idx === 6) lx += idx === 2 ? 6 : -6;
      const [vx, vy] = tierIdx ? polarPoint(idx, vertexRadius(metric)) : polarPoint(idx, 90);
      if (tierIdx >= 7) {
        svg += `<circle cx="${vx.toFixed(2)}" cy="${vy.toFixed(2)}" r="10" fill="#ffda5530"/>`;
      }
      const bestSvg =
        tierIdx && metric.isBest
          ? '<tspan fill="#ffdb59" font-weight="700" font-style="italic"> BEST</tspan>'
          : '';
      svg +=
        `<g tabindex="0" role="button" data-radar-group="${esc(meta.id)}" data-axis-idx="${idx}" data-axis-key="${esc(spec.key)}" aria-label="${esc(spec.label)}">` +
        `<circle cx="${vx.toFixed(2)}" cy="${vy.toFixed(2)}" r="5" stroke="${tierColor}" fill="${tierIdx ? tierColor : '#101d2f'}"/>` +
        `<rect x="${(lx - 46).toFixed(2)}" y="${(ly - 20).toFixed(2)}" width="92" height="42" fill="transparent"/>` +
        `<text x="${lx.toFixed(2)}" y="${(ly - 3).toFixed(2)}" text-anchor="middle">${esc(spec.label)}` +
        `<tspan x="${lx.toFixed(2)}" dy="18" fill="${tierColor}">${esc(TIERS[tierIdx] || 'N/A')}${bestSvg}</tspan></text></g>`;
    });

    const legend = ['E <20', 'D ≥20', 'C ≥40', 'B ≥60', 'A ≥80', 'S ≥95', 'S+ ≥99']
      .map((label, i) => `<b style="color:${TIER_COLORS[i + 1]}">${label}</b>`)
      .join('');
    const firstSpec = groupAxes[0];
    const firstDetail = renderAxisDetailMarkup(firstSpec, ratings[firstSpec.key] || {});

    return (
      `<section class="atlas-radar-card" style="--atlas-tone:${tone}" data-radar-panel="${esc(meta.id)}">` +
      `<div class="atlas-rh"><h3>${esc(meta.title)}</h3><span>${esc(meta.badge)}</span></div>` +
      `<svg viewBox="0 -8 420 368" role="img" aria-label="${esc(meta.title)}八维雷达图">${svg}</svg>` +
      `<div class="atlas-legend">${legend}</div>` +
      `<div class="atlas-rd" data-radar-detail="${esc(meta.id)}">${firstDetail}</div>` +
      '</section>'
    );
  }

  function renderDualRadarMarkup(player, axes, ratingsOverride) {
    const mergedRatings = { ...(player?.ratings || {}), ...(ratingsOverride || {}) };
    const basicAxes = (axes || []).filter((a) => a.group === 'basic').slice(0, 8);
    const advAxes = (axes || []).filter((a) => a.group === 'advanced').slice(0, 8);
    if (!basicAxes.length || !advAxes.length) {
      return '<p class="empty-state">当前位置暂无双八维雷达配置。</p>';
    }
    return (
      '<div class="atlas-radars">' +
      buildRadarCard(basicAxes, mergedRatings, {
        id: 'basic',
        title: '基础表现',
        badge: 'VOLUME & FLOOR/CEIL',
        tone: '#51dec7',
      }) +
      buildRadarCard(advAxes, mergedRatings, {
        id: 'advanced',
        title: '高阶效率',
        badge: 'EFFICIENCY & CONTEXT',
        tone: '#ffca72',
      }) +
      '</div>'
    );
  }

  function bindRadarInteractions(container, player, axes, ratingsOverride) {
    if (!container) return;
    const mergedRatings = { ...(player?.ratings || {}), ...(ratingsOverride || {}) };
    const specMap = new Map((axes || []).map((a) => [a.key, a]));
    container.querySelectorAll('g[data-axis-key]').forEach((g) => {
      const update = () => {
        const key = g.getAttribute('data-axis-key');
        const groupId = g.getAttribute('data-radar-group');
        const spec = specMap.get(key);
        const detail = container.querySelector(`[data-radar-detail="${groupId}"]`);
        if (spec && detail) {
          detail.innerHTML = renderAxisDetailMarkup(spec, mergedRatings[key] || {});
        }
      };
      g.addEventListener('mouseenter', update);
      g.addEventListener('click', update);
      g.addEventListener('focus', update);
    });
  }

  const api = {
    formatAxisValue,
    renderDualRadarMarkup,
    bindRadarInteractions,
  };

  root.JFFLAtlasRadar = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
