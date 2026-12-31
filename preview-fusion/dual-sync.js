/* Independent data ages. A timetable is configuration, not proof of a successful run. */
(function (root) {
  'use strict';
  const esc = (v) =>
    String(v ?? '').replace(
      /[&<>"']/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]
    );
  const WEEKDAY_ZH = {
    Sun: '周日',
    Mon: '周一',
    Tue: '周二',
    Wed: '周三',
    Thu: '周四',
    Fri: '周五',
    Sat: '周六',
  };
  // Authoritative recurring checkpoint anchors in UTC (summer EDT week vs winter EST week).
  const SCHEDULE_ANCHORS = [
    ['A', '2026-09-10T10:00:00Z', '2026-12-10T11:00:00Z', null, null, '开新周'],
    [
      'B',
      '2026-09-11T03:55:00Z',
      '2026-12-11T04:55:00Z',
      '2026-09-11T06:30:00Z',
      '2026-12-11T06:30:00Z',
      '周四夜赛',
    ],
    [
      'C',
      '2026-09-14T00:45:00Z',
      '2026-12-14T01:45:00Z',
      '2026-09-14T01:00:00Z',
      '2026-12-14T01:00:00Z',
      '周日下午场',
    ],
    [
      'D',
      '2026-09-14T04:30:00Z',
      '2026-12-14T05:30:00Z',
      '2026-09-14T06:30:00Z',
      '2026-12-14T06:30:00Z',
      '周日夜赛',
    ],
    [
      'E',
      '2026-09-15T04:30:00Z',
      '2026-12-15T05:30:00Z',
      '2026-09-15T06:30:00Z',
      '2026-12-15T06:30:00Z',
      '周一夜赛',
    ],
    [
      'F',
      '2026-09-15T12:00:00Z',
      '2026-12-15T12:00:00Z',
      '2026-09-15T10:00:00Z',
      '2026-12-15T10:00:00Z',
      '全周收官',
    ],
  ];
  function getTz(explicitTz) {
    if (root.JFFLUtils?.resolveTimeZone) return root.JFFLUtils.resolveTimeZone(explicitTz);
    try {
      return explicitTz || Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Shanghai';
    } catch {
      return 'Asia/Shanghai';
    }
  }
  function tzLabel(dateOrIso, explicitTz) {
    if (root.JFFLUtils?.tzLabel) return root.JFFLUtils.tzLabel(dateOrIso, explicitTz);
    return '本地时间';
  }
  function tzDisplay(dateOrIso, explicitTz) {
    if (root.JFFLUtils?.tzDisplay) return root.JFFLUtils.tzDisplay(dateOrIso, explicitTz);
    return getTz(explicitTz);
  }
  function weekdayHmInTz(isoStr, timeZone) {
    const d = new Date(isoStr);
    if (root.JFFLUtils?.getDatePartsInTimeZone) {
      const p = root.JFFLUtils.getDatePartsInTimeZone(d, timeZone);
      return { dayLabel: WEEKDAY_ZH[p.weekday] || p.weekday, hm: `${p.hour}:${p.minute}` };
    }
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone,
      weekday: 'short',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
    }).formatToParts(d);
    const map = {};
    for (const part of parts) {
      if (part.type !== 'literal') map[part.type] = part.value;
    }
    const hh = map.hour === '24' ? '00' : (map.hour || '00').padStart(2, '0');
    return {
      dayLabel: WEEKDAY_ZH[map.weekday] || map.weekday || '',
      hm: `${hh}:${(map.minute || '00').padStart(2, '0')}`,
    };
  }
  function formatWeeklyRange(summerIso, winterIso, timeZone) {
    if (!summerIso) return '—';
    const s = weekdayHmInTz(summerIso, timeZone);
    if (!winterIso) return `${s.dayLabel} ${s.hm}`;
    const w = weekdayHmInTz(winterIso, timeZone);
    if (s.dayLabel === w.dayLabel && s.hm === w.hm) return `${s.dayLabel} ${s.hm}`;
    if (s.dayLabel === w.dayLabel) return `${s.dayLabel} ${s.hm} / ${w.hm}`;
    return `${s.dayLabel} ${s.hm} / ${w.dayLabel} ${w.hm}`;
  }
  function buildSchedule(explicitTz) {
    const tz = getTz(explicitTz);
    return SCHEDULE_ANCHORS.map(([code, es, ew, ps, pw, desc]) => [
      code,
      formatWeeklyRange(es, ew, tz),
      formatWeeklyRange(ps, pw, tz),
      desc,
    ]);
  }
  const schedule = buildSchedule();
  function ages(data) {
    const curves = (data.matchups || [])
      .map((m) => root.JFFLFusion?.safeCurve(m.pbpCurve))
      .filter(Boolean);
    const dates = curves.map((c) => Date.parse(c.computedAt)).filter(Number.isFinite);
    return {
      count: curves.length,
      oldest: dates.length ? new Date(Math.min(...dates)).toISOString() : null,
      newest: dates.length ? new Date(Math.max(...dates)).toISOString() : null,
      checkpoints: [
        ...new Set(curves.map((c) => c.checkpoint).filter((x) => typeof x === 'string')),
      ],
    };
  }
  function render(data, stamp) {
    const target = document.getElementById('dual-sync');
    if (!target) return;
    const a = ages(data),
      when = a.newest ? esc(stamp(a.newest)) : '等待逐档数据';
    const rowsSchedule = buildSchedule();
    const tzShort = tzLabel(data.syncedAt);
    target.innerHTML = `<details class="dual-panel"><summary><span>双轨同步 <small>ESPN 6 节点 · PBP 5 节点</small></span><span class="dual-status">${a.count ? 'PBP ' + a.count + ' / ' + data.matchups.length + ' 组已载入' : 'PBP 待接入'} <span aria-hidden="true">＋</span></span></summary><div class="dual-body"><div class="dual-ages"><div><small>ESPN 基础快照</small><strong>${esc(stamp(data.syncedAt))}</strong><p>${esc(data.lastSync?.checkpoint || '历史快照')} · ${data.phase === 'closed' ? '上周收官' : '本周进行中'} · ${esc(tzShort)}</p></div><div><small>PBP 曲线生成时间</small><strong>${when}</strong><p>${a.count ? (a.checkpoints.length ? '检查点 ' + esc(a.checkpoints.join(' / ')) + ' · ' : '') + esc(tzLabel(a.newest)) : '下一次成功生成后自动显示'}${a.oldest && a.oldest !== a.newest ? ' · 各对阵时间不同，详情内查看' : ''}</p></div></div><div class="dual-scroll" tabindex="0" aria-label="双轨检查点时间表，可横向滑动"><table><thead><tr><th>节点</th><th>ESPN（${esc(tzShort)}）</th><th>PBP（${esc(tzShort)}）</th><th>内容</th></tr></thead><tbody>${rowsSchedule.map((r) => '<tr>' + r.map((v, i) => `<${i ? 'td' : 'th'}>${esc(v)}</${i ? 'td' : 'th'}>`).join('') + '</tr>').join('')}</tbody></table></div><p class="dual-help">已按当前本地时区（${esc(tzDisplay(data.syncedAt))}）换算；若显示两个时间，分别对应美东夏令时 / 冬令时。任务可能排队或等待上游发布。没有新数据时保留上次结果。边缘数据可有约 1 分钟延迟，重新打开页面后读取最新数据。</p><p class="dual-help">此处展示部署包内的计划与已读取的数据，不能据此判断云端任务已经启用。PBP 为确定性模型估计；比分、排名和赛周由 ESPN 轨维护。</p></div></details>`;
  }
  function summarizeHealth(status) {
    if (
      !status ||
      status.schemaVersion !== 1 ||
      !status.latest ||
      typeof status.latest !== 'object'
    )
      return null;
    const latest = status.latest;
    const latestAt = latest.finishedAt || latest.startedAt || status.updatedAt || null;
    const ok = latest.exitCode === 0;
    const triggerMap = { schedule: '定时', workflow_dispatch: '手动', local: '本地' };
    const trigger = typeof latest.trigger === 'string' ? latest.trigger : '';
    const rawHistory =
      Array.isArray(status.history) && status.history.length ? status.history : [latest];
    return {
      ok,
      status: String(latest.status || ''),
      latestAt,
      lastSuccessAt: status.lastSuccessAt || (ok ? latestAt : null),
      checkpoint: typeof latest.checkpoint === 'string' ? latest.checkpoint : null,
      trigger,
      triggerLabel: triggerMap[trigger] || trigger || '—',
      durationSec:
        typeof latest.durationSec === 'number' && Number.isFinite(latest.durationSec)
          ? latest.durationSec
          : null,
      driftMin:
        typeof latest.scheduleDriftMin === 'number' && Number.isFinite(latest.scheduleDriftMin)
          ? latest.scheduleDriftMin
          : null,
      failedStage: typeof latest.failedStage === 'string' ? latest.failedStage : null,
      history: rawHistory.filter((item) => item && typeof item === 'object').slice(0, 5),
    };
  }
  function renderHealth(status, stamp) {
    const h = summarizeHealth(status);
    if (!h) return '';
    const statusMap = {
      SYNCED: '已同步',
      NO_CHANGE: '无变更',
      SKIP_OUTSIDE_WINDOW: '窗口外跳过',
      DRY_RUN: '演练',
    };
    const triggerMap = { schedule: '定时', workflow_dispatch: '手动', local: '本地' };
    const rows = h.history
      .map((item) => {
        const at = item.finishedAt || item.startedAt;
        const ok = item.exitCode === 0;
        const st = String(item.status || (ok ? 'OK' : 'FAILED'));
        const stLabel = statusMap[st] || st;
        const tr = typeof item.trigger === 'string' ? item.trigger : '';
        const dur =
          typeof item.durationSec === 'number' && Number.isFinite(item.durationSec)
            ? item.durationSec.toFixed(1) + 's'
            : '—';
        const drift =
          typeof item.scheduleDriftMin === 'number' && Number.isFinite(item.scheduleDriftMin)
            ? (item.scheduleDriftMin >= 0 ? '+' : '') + item.scheduleDriftMin.toFixed(0) + 'm'
            : '—';
        return `<tr><td>${esc(at ? stamp(at) : '—')}</td><td>${esc(item.checkpoint || '—')}</td><td>${esc(triggerMap[tr] || tr || '—')}</td><td class="${ok ? 'is-ok' : 'is-err'}">${esc(stLabel)}</td><td>${esc(dur)}</td><td>${esc(drift)}</td></tr>`;
      })
      .join('');
    const summaryMeta = [
      h.lastSuccessAt ? '最近成功 ' + stamp(h.lastSuccessAt) : '',
      h.durationSec !== null ? h.durationSec.toFixed(1) + 's' : '',
      !h.ok && h.failedStage ? '失败阶段 ' + h.failedStage : '',
    ]
      .filter(Boolean)
      .join(' · ');
    return `<summary><span class="sync-health-title"><span class="sync-health-dot ${h.ok ? 'is-ok' : 'is-err'}" aria-hidden="true"></span><span>${h.ok ? '云端同步正常' : '最近同步异常'}${h.checkpoint ? ' · 检查点 ' + esc(h.checkpoint) : ''}</span></span><small>${esc(summaryMeta)}</small></summary><div class="sync-health-body"><div class="sync-health-scroll" tabindex="0"><table class="sync-health-table"><thead><tr><th>时间（${esc(tzLabel(h.latestAt))}）</th><th>节点</th><th>触发</th><th>结果</th><th>耗时</th><th>漂移</th></tr></thead><tbody>${rows}</tbody></table></div><p class="sync-health-note">状态来自已脱敏的只读快照 data/sync-status.json（最近 ${h.history.length} 条记录）。</p></div>`;
  }
  const api = { ages, render, schedule, buildSchedule, summarizeHealth, renderHealth };
  root.JFFLDualSync = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
