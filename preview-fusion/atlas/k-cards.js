/* Shared 6-card percentile rating grid for Kickers (K). */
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
  const radar =
    root.JFFLAtlasRadar || (typeof require === 'function' ? require('./radar.js') : null);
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
  const formatVal =
    radar?.formatAxisValue ||
    ((v, unit) => {
      if (v == null || !Number.isFinite(Number(v))) return '—';
      return unit === 'pct' ? `${(Number(v) * 100).toFixed(1)}%` : Number(v).toFixed(2);
    });

  function renderKickerCardsMarkup(player, axes, ratingsOverride) {
    const mergedRatings = { ...(player?.ratings || {}), ...(ratingsOverride || {}) };
    const cards = (axes || [])
      .map((spec) => {
        const m = mergedRatings[spec.key] || { tierIndex: 0, tier: 'N/A', sample: 0 };
        const tierIdx = m.tierIndex || 0;
        const color = TIER_COLORS[tierIdx] || TIER_COLORS[0];
        const valText = formatVal(m.value, spec.unit);
        const medText = formatVal(m.median, spec.unit);
        const pct = tierIdx && m.percentile != null ? Math.max(0, Math.min(100, m.percentile)) : 0;
        const rankText =
          tierIdx && m.rank != null
            ? `第 ${m.rank}/${m.total} 名 · P${Number(m.percentile).toFixed(0)} · 中位 ${medText}`
            : `样本 ${m.sample ?? 0} < 门槛 ${spec.minSample}`;
        return (
          `<article class="atlas-k-card" style="--k-tier:${color}">` +
          `<div class="atlas-k-head"><span>${esc(spec.label)}</span>` +
          `<b class="atlas-tier-pill" style="color:${color};border-color:${color}66">${esc(m.tier || 'N/A')}${m.isBest ? ' ★BEST' : ''}</b></div>` +
          `<div class="atlas-k-val">${esc(valText)}</div>` +
          `<div class="atlas-k-track"><span style="width:${pct.toFixed(1)}%;background:${color}"></span></div>` +
          `<div class="atlas-k-meta">${esc(rankText)}</div>` +
          `<small>${esc(spec.description || '')}</small>` +
          '</article>'
        );
      })
      .join('');

    return (
      '<section class="atlas-k-section">' +
      '<div class="atlas-rh"><h3>踢球手六维评级卡</h3><span>KICKER 6-CARD PROFILE</span></div>' +
      `<div class="atlas-k-grid">${cards}</div>` +
      '</section>'
    );
  }

  const api = { renderKickerCardsMarkup };
  root.JFFLAtlasKCards = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
