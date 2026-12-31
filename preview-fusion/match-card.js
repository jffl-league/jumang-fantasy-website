'use strict';
const JFFLMatchCard = (() => {
  const _prevUtils = globalThis.JFFLUtils || null;
  const _loadedUtils =
    _prevUtils?.esc && _prevUtils?.tzLabel
      ? _prevUtils
      : typeof require === 'function'
        ? require('./shared/utils.js')
        : null;
  const utils = { ...(_loadedUtils || {}), ...(_prevUtils || {}) };
  if (_prevUtils && _loadedUtils && _prevUtils !== _loadedUtils) globalThis.JFFLUtils = _prevUtils;
  const esc = utils.esc;
  const tzLabel = (v) => utils.tzLabel(v);
  const finite = (n) => typeof n === 'number' && Number.isFinite(n);
  const cents = (n) => Math.round(Number(n.toFixed(2)) * 100);
  const fixed = (n) => (finite(n) ? n.toFixed(2) : '—');
  const pct = (n) => (finite(n) && n >= 0 && n <= 1 ? (n * 100).toFixed(1) + '%' : '—');
  function movement(side) {
    const d = side?.projectionChange?.delta;
    if (!finite(d)) return { tone: 'neutral', label: '首次记录 / 暂无可比值' };
    return d > 0
      ? { tone: 'up', label: `▲ +${fixed(d)}` }
      : d < 0
        ? { tone: 'down', label: `▼ ${fixed(d)}` }
        : { tone: 'neutral', label: '持平' };
  }
  function forecast(match) {
    const h = match.sides.home,
      a = match.sides.away;
    if (!h || !a || !finite(h.projected) || !finite(a.projected)) return null;
    const difference = (cents(h.projected) - cents(a.projected)) / 100;
    return {
      difference,
      teamId: difference > 0 ? h.teamId : difference < 0 ? a.teamId : null,
      margin: Math.abs(difference),
    };
  }
  function probability(match) {
    const p = match.winProbability;
    return p &&
      finite(p.home) &&
      finite(p.away) &&
      p.home >= 0 &&
      p.home <= 1 &&
      p.away >= 0 &&
      p.away <= 1 &&
      Math.abs(p.home + p.away - 1) < 0.021
      ? p
      : null;
  }
  function tierLabel(tier) {
    return (
      {
        NONE: '常规赛',
        WINNERS_BRACKET: '季后赛',
        WINNERS_CONSOLATION_LADDER: '排位赛',
        LOSERS_CONSOLATION_LADDER: '保级赛',
      }[tier] || '季后赛'
    );
  }
  function render(match, { byId, avatar, manager, nickname, week, stamp }) {
    const h = match.sides.home && byId(match.sides.home.teamId),
      a = match.sides.away && byId(match.sides.away.teamId),
      isBye = !h || !a,
      p = isBye ? null : probability(match),
      f = isBye ? null : forecast(match),
      final = match.status === 'final';
    const row = (name, t) => {
      if (!t) return '<div class="matrix-bye">轮空</div>';
      const s = match.sides[name],
        delta = movement(s),
        won = match.winner === name.toUpperCase();
      return `<div class="matrix-team">${avatar(t.logo, t.name)}<div class="matrix-name"><b>${esc(t.name)}</b><small><span class="matrix-side">${name === 'home' ? '主' : '客'}</span> ${esc(t.abbrev || manager(t) || nickname(t))}</small></div><div class="matrix-actual ${won ? 'winner' : ''}"><small>${final ? '最终' : '当前'}得分</small><strong>${fixed(s.points)}</strong></div><div class="matrix-projection"><span>${final ? '最近预计' : '预计终局'} <b class="projection-${delta.tone}">${fixed(s.projected)}</b></span><span class="projection-movement projection-${delta.tone}" title="${finite(s.projectionChange?.previous) ? (s.projectionChange?.baselineAt ? '对比 ' + esc(stamp(s.projectionChange.baselineAt)) + ' ' + esc(tzLabel(s.projectionChange.baselineAt)) + '；基准预计 ' + fixed(s.projectionChange.previous) : '对比本周赛前预计 ' + fixed(s.projectionChange.previous)) : '暂无可比较的赛前预计分'}">${esc(delta.label)}</span></div></div>`;
    };
    const decided = match.winner === 'HOME' ? h : match.winner === 'AWAY' ? a : null;
    const finalMargin =
      finite(match.sides.home?.points) && finite(match.sides.away?.points)
        ? Math.abs(cents(match.sides.home.points) - cents(match.sides.away.points)) / 100
        : null;
    const forecastText = isBye
      ? '本周轮空，直接晋级下一轮'
      : final
        ? decided
          ? `${esc(decided.name)} 获胜${finalMargin !== null ? ` · 分差 ${fixed(finalMargin)}` : ''}`
          : match.winner === 'TIE'
            ? '双方战平'
            : '赛果待确认'
        : !f
          ? '预计分暂不可用'
          : f.teamId === null
            ? '预计双方持平'
            : `${esc(byId(f.teamId).name)} 预计领先 <strong>+${fixed(f.margin)} 分</strong>`;
    return `<button class="match-card matrix-card" data-match="${match.id}" aria-label="查看${esc((h || a)?.name || '球队')}的对阵详情"><div class="match-top"><span>W${week} · ${tierLabel(match.playoffTierType)}</span><span class="status">${isBye ? '轮空' : { pending: '未计分', progress: '未结算', final: '已结束' }[match.status]}</span></div>${row('away', a)}<div class="matrix-probability"><div class="matrix-probability-label"><span>${isBye ? '赛程状态' : final ? '已结算赛果' : 'ESPN 胜率'}</span>${!p && !final && !isBye ? '<small>暂未提供</small>' : ''}</div>${isBye ? '<div class="matrix-result">轮空晋级</div>' : final ? `<div class="matrix-result">${match.winner === 'TIE' ? '平局' : decided ? `${esc(decided.name)} 获胜` : '赛果待确认'}</div>` : `<div class="matrix-odds"><span class="matrix-away">客 <b>${pct(p?.away)}</b></span><span class="matrix-home">主 <b>${pct(p?.home)}</b></span></div>${p ? `<div class="matrix-odds-bar" aria-hidden="true"><span style="width:${p.away * 100}%"></span><span style="width:${p.home * 100}%"></span></div>` : '<div class="matrix-odds-unavailable">等待 ESPN 胜率数据</div>'}`}</div>${row('home', h)}<div class="matrix-forecast"><span>${isBye ? '轮空说明' : final ? '最终结果' : '盘口预测 · 预计分差'}</span><div>${forecastText}</div></div></button>`;
  }
  return { render, movement, forecast, probability, tierLabel };
})();
if (typeof globalThis !== 'undefined') globalThis.JFFLMatchCard = JFFLMatchCard;
if (typeof module !== 'undefined') module.exports = JFFLMatchCard;
