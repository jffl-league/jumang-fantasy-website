/* JFFL Player Data Center · WB-08 逐周得分展示格式、SVG 折线与周表弹窗渲染。 */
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

  const WEEK_MIN = 1;
  const WEEK_MAX = 18;
  const WEEK_AXIS = Array.from({ length: WEEK_MAX - WEEK_MIN + 1 }, (_, i) => i + WEEK_MIN);

  const STATUS_LABELS = {
    played: '出赛',
    zero: '出赛（0 分，无统计记录）',
    negative: '出赛（负分）',
    bye: '轮空',
    dnp: '未出场（无出场记录）',
    missing: '记录缺失',
    conflict: '记录冲突（已隔离）',
    unsettled: '未结算',
    future: '未来周（未结算）',
  };

  function statusLabel(entry) {
    if (!entry) return '—';
    return entry.label || STATUS_LABELS[entry.status] || '—';
  }

  function validScoreNumber(v) {
    return typeof v === 'number' && Number.isFinite(v);
  }

  // ===== 展示格式（仅展示舍入，计算全程使用原值） =====

  function fmtScore(v) {
    return validScoreNumber(v) ? v.toFixed(2) : '—';
  }

  function fmtPct(ratio) {
    return validScoreNumber(ratio) ? `${(ratio * 100).toFixed(1)}%` : '—';
  }

  function signedNumber(v, digits = 2) {
    if (!validScoreNumber(v)) return '—';
    const fixed = v.toFixed(digits);
    if (Number(fixed) === 0) return (0).toFixed(digits);
    return v > 0 ? `+${fixed}` : fixed;
  }

  function fmtSignedPct(v) {
    if (!validScoreNumber(v)) return '—';
    return `${signedNumber(v, 1)}%`;
  }

  function directionWord(delta) {
    if (!validScoreNumber(delta)) return '';
    if (Math.abs(delta) < 0.5 * 10 ** -2) return '持平';
    return delta > 0 ? '高于' : '低于';
  }

  function fmtDeltaText(delta) {
    if (!validScoreNumber(delta)) return '—';
    return `${signedNumber(delta, 2)}（${directionWord(delta)}）`;
  }

  function deltaVsAvgText(pts, mu) {
    if (!validScoreNumber(pts) || !validScoreNumber(mu)) return '—';
    const d = pts - mu;
    const base = `${signedNumber(d, 2)}（${directionWord(d)}周均）`;
    if (mu > 0) return `${base} · ${fmtSignedPct((d / mu) * 100)}`;
    return base;
  }

  function buildSegments(validEntries) {
    // Only connect observations. Keep their actual week coordinates and never synthesize scores.
    return validEntries.length ? [validEntries] : [];
  }

  function lineTone(valid) {
    if (valid.length < 2) return '#9eb4ce';
    return valid[valid.length - 1].pts >= valid[0].pts ? '#60dec4' : '#ff998f';
  }

  function markerHtml(kind, cx, cy, r) {
    cx = Number(cx);
    cy = Number(cy);
    if (kind === 'neg') {
      const s = r + 0.5;
      return `<polygon class="spark-pt spark-neg" points="${cx},${cy + s} ${cx - s},${cy - s * 0.8} ${cx + s},${cy - s * 0.8}" />`;
    }
    if (kind === 'zero') {
      const s = r + 0.2;
      return `<polygon class="spark-pt spark-zero" points="${cx},${cy - s} ${cx + s},${cy} ${cx},${cy + s} ${cx - s},${cy}" />`;
    }
    return `<circle class="spark-pt spark-pos" cx="${cx}" cy="${cy}" r="${r}" />`;
  }

  function pointKind(pts) {
    if (pts < 0) return 'neg';
    if (Math.abs(pts) <= 1e-12) return 'zero';
    return 'pos';
  }

  /** 小图折线（W1–W18 固定轴；跨缺周连接；零分在零线、负分在下方；形状区分正/零/负）。 */
  function renderSparkSvg(record) {
    const valid = (record?.entries || []).filter((e) => e.valid);
    if (!valid.length) return '';
    const W = 154;
    const H = 42;
    const padX = 5;
    const top = 4;
    const bottom = 37;
    const vals = valid.map((e) => e.pts);
    const lo = Math.min(0, ...vals);
    const hiRaw = Math.max(0, ...vals);
    const hi = hiRaw === lo ? hiRaw + 1 : hiRaw;
    const x = (week) => padX + ((week - WEEK_MIN) / (WEEK_MAX - WEEK_MIN)) * (W - padX * 2);
    const y = (v) => bottom - ((v - lo) / (hi - lo)) * (bottom - top);
    const zeroY = y(0);
    const segments = buildSegments(valid);
    const parts = [];
    parts.push(
      `<line class="spark-zero-line" x1="${padX}" y1="${zeroY.toFixed(2)}" x2="${W - padX}" y2="${zeroY.toFixed(2)}" />`
    );
    for (const seg of segments) {
      if (seg.length >= 2) {
        const pts = seg.map((e) => `${x(e.week).toFixed(2)},${y(e.pts).toFixed(2)}`).join(' ');
        parts.push(`<polyline class="spark-line" points="${pts}" />`);
      }
      for (const e of seg) {
        parts.push(markerHtml(pointKind(e.pts), x(e.week).toFixed(2), y(e.pts).toFixed(2), 2.9));
      }
    }
    return (
      `<svg class="center-wk-spark" style="--wk-tone:${lineTone(valid)}" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" aria-hidden="true" focusable="false">` +
      parts.join('') +
      '</svg>'
    );
  }

  /** 动态列「周分折线」单元格内容：可点击/键盘打开周表。 */
  function renderSparkCellHtml(record, opts = {}) {
    const name = String(opts.name || record?.name || '该球员');
    const stats = record?.stats || {};
    const svg = renderSparkSvg(record);
    if (!svg) return '';
    const missing = (record.entries || [])
      .filter((e) => ['bye', 'dnp', 'missing', 'conflict'].includes(e.status))
      .map((e) => `W${e.week}`);
    const label =
      `${name} 周分折线：有效 ${stats.n} 场，周均 ${fmtScore(stats.mu)}，最高 ${fmtScore(stats.max)}` +
      (missing.length ? `，缺周 ${missing.join('、')}` : '') +
      '；点击或按回车打开 W1–W18 周分明细表';
    return (
      `<button type="button" class="center-wk-spark-btn" data-center-action="weekly-open" data-center-player-key="${esc(record.key)}" aria-label="${esc(label)}" title="${esc(label)}">` +
      svg +
      '</button>'
    );
  }

  /** 周表明细折线（固定 W1–W18 周轴）。 */
  function renderWeekChartSvg(record) {
    const valid = (record?.entries || []).filter((e) => e.valid);
    const W = 340;
    const H = 156;
    const padL = 30;
    const padR = 10;
    const top = 14;
    const bottom = H - 28;
    const vals = valid.map((e) => e.pts);
    const lo = vals.length ? Math.min(0, ...vals) : 0;
    const hiRaw = vals.length ? Math.max(0, ...vals) : 0;
    const hi = hiRaw === lo ? hiRaw + 1 : hiRaw;
    const x = (week) => padL + ((week - WEEK_MIN) / (WEEK_MAX - WEEK_MIN)) * (W - padL - padR);
    const y = (v) => bottom - ((v - lo) / (hi - lo)) * (bottom - top);
    const zeroY = y(0);
    const parts = [];
    parts.push(
      `<rect class="wk-plot-bg" x="${padL}" y="${top}" width="${W - padL - padR}" height="${bottom - top}" rx="4" />`
    );
    for (const [val, cls] of [
      [hiRaw, 'wk-grid-line'],
      [0, 'wk-zero-line'],
      [lo, 'wk-grid-line'],
    ]) {
      const yy = y(val).toFixed(2);
      parts.push(`<line class="${cls}" x1="${padL}" y1="${yy}" x2="${W - padR}" y2="${yy}" />`);
    }
    const axisLabels = [
      [hiRaw, y(hiRaw), 'wk-axis-text'],
      [0, zeroY, 'wk-axis-text wk-zero-text'],
      [lo, y(lo), 'wk-axis-text'],
    ];
    for (const [val, yy, cls] of axisLabels) {
      parts.push(
        `<text class="${cls}" x="${padL - 4}" y="${(yy + 3).toFixed(2)}" text-anchor="end">${esc(fmtScore(val))}</text>`
      );
    }
    const labeled = new Set([1, 3, 5, 7, 9, 11, 13, 15, 18]);
    for (const week of WEEK_AXIS) {
      const xx = x(week).toFixed(2);
      parts.push(
        `<line class="wk-tick" x1="${xx}" y1="${bottom}" x2="${xx}" y2="${bottom + 3.5}" />`
      );
      if (labeled.has(week)) {
        parts.push(
          `<text class="wk-axis-text" x="${xx}" y="${H - 8}" text-anchor="middle">W${week}</text>`
        );
      }
    }
    if (valid.length) {
      const segments = buildSegments(valid);
      for (const seg of segments) {
        if (seg.length >= 2) {
          const pts = seg.map((e) => `${x(e.week).toFixed(2)},${y(e.pts).toFixed(2)}`).join(' ');
          parts.push(`<polyline class="wk-line" points="${pts}" />`);
        }
        for (const e of seg) {
          const cx = x(e.week).toFixed(2);
          const cy = y(e.pts).toFixed(2);
          const kind = pointKind(e.pts);
          const title = `W${e.week}：${fmtScore(e.pts)} 分 · ${statusLabel(e)}${e.opp ? ` · 对手 ${e.opp}` : ''}`;
          parts.push(
            `<g class="wk-pt wk-pt-${kind}" data-week-point="${e.week}"><title>${esc(title)}</title>${markerHtml(kind, cx, cy, 4.4)}</g>`
          );
        }
      }
      const last = valid[valid.length - 1];
      const lx = x(last.week);
      const ly = y(last.pts);
      const anchor = last.week >= 14 ? 'end' : last.week <= 3 ? 'start' : 'middle';
      const lxText = anchor === 'end' ? lx + 4 : anchor === 'start' ? lx - 4 : lx;
      const lyText = Math.max(top + 9, ly - 8);
      parts.push(
        `<text class="wk-last-label" x="${lxText.toFixed(2)}" y="${lyText.toFixed(2)}" text-anchor="${anchor}">W${last.week} ${esc(fmtScore(last.pts))}</text>`
      );
    }
    return (
      `<svg class="center-week-chart" style="--wk-tone:${lineTone(valid)}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(weekChartAria(record))}" preserveAspectRatio="xMidYMid meet">` +
      parts.join('') +
      '</svg>'
    );
  }

  function weekChartAria(record) {
    const stats = record?.stats || {};
    if (!stats.n)
      return `${record?.name || '该球员'} 暂无有效已结算出场，周分折线为空（W1–W18 固定周轴）。`;
    const missing = (record.entries || [])
      .filter((e) => ['bye', 'dnp', 'missing', 'conflict'].includes(e.status))
      .map((e) => `W${e.week}`);
    return (
      `${record.name} W1–W18 逐周得分折线：有效 ${stats.n} 场，周均 ${fmtScore(stats.mu)}，` +
      `最高 ${fmtScore(stats.max)}，最低 ${fmtScore(stats.min)}` +
      (missing.length ? `；缺周 ${missing.join('、')}（跨周连接，不补分）` : '') +
      '；零分位于零线、负分位于零线下方。'
    );
  }

  function fmtSignedAbsAndPct(absDelta, pctDelta) {
    const absText = validScoreNumber(absDelta) ? signedNumber(absDelta, 2) : '—';
    if (!validScoreNumber(pctDelta)) return absText;
    return `${absText}（${fmtSignedPct(pctDelta)}）`;
  }

  function deltaSummaryHtml(record) {
    const stats = record?.stats || {};
    const valid = (record?.entries || []).filter((e) => e.valid);
    if (!stats.n || !valid.length) {
      return '<p class="center-week-delta" data-week-delta="1">暂无可核实的有效出场，无法计算变化。</p>';
    }
    const last = valid[valid.length - 1];
    const prev = valid.length >= 2 ? valid[valid.length - 2] : null;
    const dAvg = last.pts - stats.mu;
    let text = `最近一场 W${last.week}：${fmtScore(last.pts)} 分（${statusLabel(last)}${last.opp ? `，对手 ${last.opp}` : ''}）；较周均 μ ${fmtScore(stats.mu)}：${deltaVsAvgText(last.pts, stats.mu)}（${directionWord(dAvg)}周均）。`;
    if (prev) {
      const dPrev = last.pts - prev.pts;
      const pctPrev = Math.abs(prev.pts) > 1e-9 ? (dPrev / Math.abs(prev.pts)) * 100 : null;
      text += ` 较上一有效场（W${prev.week} ${fmtScore(prev.pts)}）：${fmtSignedAbsAndPct(dPrev, pctPrev)}（${directionWord(dPrev)}上一场）。`;
    }
    if (stats.n >= 5 && validScoreNumber(stats.diff5)) {
      text += ` 近五场相对周均变化：${fmtSignedPct(stats.diff5)}（${directionWord(stats.diff5)}周均）。`;
    }
    return `<p class="center-week-delta" data-week-delta="1">${esc(text)}</p>`;
  }

  function renderWeekTableHtml(record) {
    const stats = record?.stats || {};
    const mu = stats.mu;
    const rows = (record?.entries || [])
      .map((entry) => {
        const valid = entry.valid;
        const deltaText = valid && validScoreNumber(mu) ? deltaVsAvgText(entry.pts, mu) : '—';
        const extra =
          valid && entry.posRank ? `该周同位置第 ${entry.posRank}/${entry.posPool}` : '';
        const note = [entry.note, extra].filter(Boolean).join('；');
        return (
          `<tr class="center-week-row${valid ? ' is-valid' : ' is-invalid'}" data-week="${entry.week}" data-week-status="${esc(entry.status)}">` +
          `<th scope="row" class="wk-col-week">W${entry.week}</th>` +
          `<td class="wk-col-score">${valid ? esc(fmtScore(entry.pts)) : '—'}</td>` +
          `<td class="wk-col-status"><span class="center-wk-status center-wk-status-${esc(entry.status)}">${esc(statusLabel(entry))}</span></td>` +
          `<td class="wk-col-opp">${entry.opp ? esc(`vs ${entry.opp}`) : '—'}</td>` +
          `<td class="wk-col-delta">${esc(deltaText)}</td>` +
          `<td class="wk-col-note">${esc(note || '—')}</td>` +
          '</tr>'
        );
      })
      .join('');
    return (
      '<div class="center-week-table-scroll"><table class="center-week-table" aria-label="W1–W18 逐周得分明细表">' +
      '<thead><tr><th scope="col">周次</th><th scope="col">分数</th><th scope="col">状态</th><th scope="col">对手</th><th scope="col">相对周均</th><th scope="col">说明</th></tr></thead>' +
      `<tbody>${rows}</tbody></table></div>`
    );
  }

  function weeksRangeLabel(weeks) {
    const list = (Array.isArray(weeks) ? weeks : [])
      .map(Number)
      .filter((w) => Number.isFinite(w))
      .sort((a, b) => a - b);
    if (!list.length) return '—';
    return `W${list[0]}–W${list[list.length - 1]}`;
  }

  /** 周分明细弹窗内容：折线（可独立缩放）+ W1–W18 周表 + 来源与口径。 */
  function renderWeekDialogHtml(record, opts = {}) {
    if (!record) return '';
    const zoomRaw = Number(opts.zoom);
    const zoom = [1, 1.5, 2, 2.5].includes(zoomRaw) ? zoomRaw : 1;
    const stats = record.stats || {};
    const season = opts.season ?? opts.docSeason ?? '';
    const source = opts.sourceLine || record.sourceLabel || 'Atlas 逐周分片 × 当前联盟计分规则';
    const settledWeeks = Array.isArray(opts.settledWeeks) ? opts.settledWeeks : [];
    const settledLabel = settledWeeks.length
      ? `${weeksRangeLabel(settledWeeks)}（已结算 ${settledWeeks.length} 周，周轴固定 W1–W18）`
      : '按已结算覆盖显示（周轴固定 W1–W18）';
    const rawGames = record.rawGames;
    const gamesDiff =
      rawGames != null && stats.n !== rawGames
        ? `；赛季汇总出场 ${rawGames} 场，差 ${rawGames - stats.n} 场（见周表状态说明）`
        : rawGames != null
          ? `；与 WB-07 汇总出场 ${rawGames} 场一致`
          : '';
    const n = stats.n || 0;
    const sub =
      `${esc(record.pos || '—')} · ${esc(record.team || '—')} · ${season ? `${esc(String(season))} 赛季` : ''} ` +
      `有效 ${n} 场 / 统计周 ${esc(settledLabel)} · 来源：${esc(source)}`;
    const zoomOutDisabled = zoom <= 1 ? ' disabled' : '';
    const zoomInDisabled = zoom >= 2.5 ? ' disabled' : '';
    const noDataNote = n
      ? ''
      : '<p class="center-week-empty" data-week-empty="1">该球员在当前联盟/赛季无有效已结算出场记录（N=0）：保留球员行并标注缺失，不绘制虚假折线，也不把缺记录当作 0 分。</p>';
    const chart = n
      ? `<div class="center-week-chart-scroll" data-week-chart-scroll="1" style="--week-zoom:${zoom}">${renderWeekChartSvg(record)}</div>` +
        deltaSummaryHtml(record)
      : '';
    return (
      '<div class="center-week-backdrop" data-center-action="weekly-backdrop" aria-hidden="true"></div>' +
      '<div class="center-week-dialog" role="dialog" aria-modal="true" aria-labelledby="center-week-title">' +
      '<div class="center-week-head">' +
      `<div><h2 id="center-week-title">${esc(record.name)} · 逐周得分明细（${esc(String(season || ''))}）</h2>` +
      `<p class="center-week-sub" data-week-sub="1">${sub}</p></div>` +
      '<button type="button" class="center-week-close" data-center-action="weekly-close" aria-label="关闭周分明细并返回列表">×</button>' +
      '</div>' +
      '<div class="center-week-toolbar">' +
      '<span class="center-week-legend">图例：● 正分　◆ 零分（零线）　▲ 负分（零线下方）　连线跨过缺周，不补分。线色比较首末场，近五场变化以周均为基准。</span>' +
      '<span class="center-week-zoom" role="group" aria-label="折线小图独立缩放">' +
      `<button type="button" class="center-week-zoom-btn" data-center-action="weekly-zoom-out" aria-label="缩小折线小图"${zoomOutDisabled}>－</button>` +
      `<span class="center-week-zoom-label" data-week-zoom-label="1">${Math.round(zoom * 100)}%</span>` +
      `<button type="button" class="center-week-zoom-btn" data-center-action="weekly-zoom-in" aria-label="放大折线小图"${zoomInDisabled}>＋</button>` +
      '<button type="button" class="center-week-zoom-btn" data-center-action="weekly-zoom-reset">重置</button>' +
      '</span></div>' +
      noDataNote +
      chart +
      renderWeekTableHtml(record) +
      '<div class="center-week-foot">' +
      `<p>口径：仅计入周号递增的已结算有效出场（n=${n}）；周均 μ = 有效分数和 ÷ n，与 WB-07 赛季场均（总分 ÷ 出场）分开口径，不回写 WB-07${esc(gamesDiff)}。</p>` +
      '<p>分位数按升序 q×(n−1) 相邻线性插值（n≥2）；总体标准差 = √(Σ(x−μ)²/n)（n≥2）；达标 ≥0.8μ、低迷 &lt;0.5μ、爆发 ≥1.5μ（n≥2 且 μ&gt;0，含边界）；连续达标自最近有效场向前计算；近五变化 = (近五均分/μ−1)×100%（n≥5 且 μ&gt;0）；全程不逐步舍入，展示才保留两位/一位百分比。</p>' +
      '</div></div>'
    );
  }

  const api = {
    WEEK_MIN,
    WEEK_MAX,
    WEEK_AXIS,
    STATUS_LABELS,
    statusLabel,
    validScoreNumber,
    fmtScore,
    fmtPct,
    signedNumber,
    fmtSignedPct,
    directionWord,
    fmtDeltaText,
    deltaVsAvgText,
    buildSegments,
    renderSparkSvg,
    renderSparkCellHtml,
    renderWeekChartSvg,
    renderWeekDialogHtml,
    renderWeekTableHtml,
    weeksRangeLabel,
  };
  root.JFFLAtlasCenterWeeklyRender = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : window);
