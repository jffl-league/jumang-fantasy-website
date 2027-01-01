/* Pure formatting and HTML rendering helpers for /ops/ active-job heartbeat & outbound network monitor. */
(
  /** @param {any} root */ function (root) {
    'use strict';

    /** @param {string | null | undefined} route */
    function describeRoute(route) {
      const r = String(route || '')
        .trim()
        .toLowerCase();
      if (r === 'direct') return { label: '直连', tone: 'ok' };
      if (r === 'tunnel') return { label: '隧道', tone: 'warn' };
      if (r === 'mirror') return { label: '镜像', tone: 'ok' };
      if (r === 'env_proxy' || r === 'mirror_via_proxy') {
        return { label: '环境代理', tone: 'warn' };
      }
      return { label: r || '未知', tone: 'muted' };
    }

    /** @param {string | null | undefined} outcome */
    function describeOutcome(outcome) {
      const o = String(outcome || '').trim();
      if (o === 'ok' || o === 'FETCHED') return { label: '成功', tone: 'ok' };
      if (o === 'not_modified') return { label: '304 命中', tone: 'muted' };
      if (o === 'timeout') return { label: '超时', tone: 'error' };
      if (o === 'stall') return { label: '低速断流', tone: 'error' };
      if (o === 'http_error') return { label: 'HTTP 错误', tone: 'error' };
      if (o === 'network_error') return { label: '网络错误', tone: 'error' };
      return { label: o || '未知', tone: 'muted' };
    }

    /** @param {string | null | undefined} state */
    function describeActiveJobState(state) {
      const st = String(state || 'idle')
        .trim()
        .toLowerCase();
      if (st === 'running') return { label: '运行中', tone: 'ok' };
      if (st === 'stalled') return { label: '心跳超时', tone: 'warn' };
      if (st === 'orphan') return { label: '进程已退出', tone: 'error' };
      return { label: '空闲', tone: 'muted' };
    }

    /** @param {number | null | undefined} kbps */
    function formatSpeed(kbps) {
      if (typeof kbps !== 'number' || !Number.isFinite(kbps) || kbps <= 0) return '—';
      if (kbps < 1024) return `${kbps.toFixed(1)} KB/s`;
      return `${(kbps / 1024).toFixed(2)} MB/s`;
    }

    /** @param {any} policy */
    function describeTunnelPolicy(policy) {
      if (!policy || typeof policy !== 'object') {
        return { label: '策略未知', tone: 'muted', detail: '' };
      }
      const timeout =
        typeof policy.directTimeoutSec === 'number' && Number.isFinite(policy.directTimeoutSec)
          ? `${policy.directTimeoutSec}s`
          : '20s';
      const workers =
        typeof policy.tunnelRangeWorkers === 'number' && Number.isFinite(policy.tunnelRangeWorkers)
          ? policy.tunnelRangeWorkers
          : 1;
      const envNote = policy.envProxyActive ? ' · 检测到环境代理' : '';
      if (policy.tunnelConfigured) {
        return {
          label: `直连优先 · 备用隧道就绪${policy.envProxyActive ? '（环境代理）' : ''}`,
          tone: policy.envProxyActive ? 'warn' : 'ok',
          detail: `直连超时 ${timeout} · 隧道并发 ${workers}${envNote}`,
        };
      }
      if (policy.envProxyActive) {
        return {
          label: '仅环境代理',
          tone: 'warn',
          detail: `未配置备用隧道 · 直连超时 ${timeout}`,
        };
      }
      return {
        label: '仅直连',
        tone: 'muted',
        detail: `未配置备用隧道 · 直连超时 ${timeout}`,
      };
    }

    /**
     * @param {string} label
     * @param {string} tone
     * @param {(v: any) => string} esc
     */
    function badge(label, tone, esc) {
      return `<span class="ops-badge ops-tone-${esc(tone)}">${esc(label)}</span>`;
    }

    /**
     * Render the top active-job heartbeat banner.
     * @param {any} activeJob
     * @param {any} Fmt
     * @param {(v: any) => string} esc
     */
    function renderActiveJobHtml(activeJob, Fmt, esc) {
      const job = activeJob && typeof activeJob === 'object' ? activeJob : { state: 'idle' };
      const st = String(job.state || 'idle').toLowerCase();
      const info = describeActiveJobState(st);

      if (st === 'idle') {
        const lastParts = [];
        if (job.lastJob) {
          lastParts.push(`上次：${job.lastJob}${job.lastStatus ? ` (${job.lastStatus})` : ''}`);
        }
        if (job.finishedAtUtc) {
          const tz = Fmt.getTimeZoneLabel({ date: job.finishedAtUtc });
          lastParts.push(`${Fmt.formatLocal(job.finishedAtUtc)} (${tz})`);
        }
        const meta = lastParts.length
          ? esc(lastParts.join(' · '))
          : job.exists
            ? '当前无运行中后台任务'
            : '暂无活跃任务快照（任务启动后自动生成）';
        return `
          <div class="ops-job-top">
            <div class="ops-job-title">
              ${badge(info.label, info.tone, esc)}
              <strong>后台任务心跳</strong>
            </div>
            <div class="ops-job-meta">${meta}</div>
          </div>
        `;
      }

      const routeInfo = job.route ? describeRoute(job.route) : null;
      const pct =
        typeof job.progressPct === 'number' && Number.isFinite(job.progressPct)
          ? Math.max(0, Math.min(100, job.progressPct))
          : null;
      const metaItems = [];
      if (job.stage) metaItems.push(`阶段 ${job.stage}`);
      if (job.substep) metaItems.push(`子步 ${job.substep}`);
      if (
        typeof job.bytesDone === 'number' &&
        typeof job.bytesTotal === 'number' &&
        job.bytesTotal > 0
      ) {
        metaItems.push(`${Fmt.formatBytes(job.bytesDone)} / ${Fmt.formatBytes(job.bytesTotal)}`);
      } else if (typeof job.bytesDone === 'number' && job.bytesDone > 0) {
        metaItems.push(Fmt.formatBytes(job.bytesDone));
      }
      if (typeof job.speedKBps === 'number' && job.speedKBps > 0) {
        metaItems.push(formatSpeed(job.speedKBps));
      }
      if (typeof job.etaSec === 'number' && job.etaSec >= 0) {
        metaItems.push(`ETA ${Fmt.formatDuration(job.etaSec)}`);
      }
      if (typeof job.elapsedSec === 'number' && job.elapsedSec >= 0) {
        metaItems.push(`已运行 ${Fmt.formatDuration(job.elapsedSec)}`);
      }

      const hbHtml = job.updatedAtUtc
        ? `心跳 <span data-live-relative="${esc(job.updatedAtUtc)}">${esc(Fmt.formatRelativeTime(job.updatedAtUtc))}</span>`
        : '';

      const barHtml =
        pct !== null
          ? `<div class="ops-job-bar" role="progressbar" aria-valuenow="${esc(pct)}" aria-valuemin="0" aria-valuemax="100">
              <div class="ops-job-bar-fill" style="width:${esc(pct)}%"></div>
            </div>`
          : '';

      return `
        <div class="ops-job-top">
          <div class="ops-job-title">
            ${badge(info.label, info.tone, esc)}
            <strong class="ops-mono">${esc(job.job || '后台任务')}</strong>
            ${routeInfo ? badge(routeInfo.label, routeInfo.tone, esc) : ''}
            ${pct !== null ? `<span class="ops-mono ops-job-pct">${esc(pct.toFixed(1))}%</span>` : ''}
          </div>
          <div class="ops-job-meta">
            ${esc(metaItems.join(' · '))}${metaItems.length && hbHtml ? ' · ' : ''}${hbHtml}
          </div>
        </div>
        ${barHtml}
        ${job.message ? `<div class="ops-job-msg">${esc(job.message)}</div>` : ''}
      `;
    }

    /**
     * Render compact summary KPI strip for outbound network stats.
     * @param {any} data
     * @param {any} Fmt
     * @param {(v: any) => string} esc
     */
    function renderNetworkSummaryBarHtml(data, Fmt, esc) {
      const totals = data && data.totals && typeof data.totals === 'object' ? data.totals : {};
      const totalEvents = typeof totals.totalEvents === 'number' ? totals.totalEvents : 0;
      const rate =
        typeof totals.successRatePct === 'number' && Number.isFinite(totals.successRatePct)
          ? `${totals.successRatePct.toFixed(1)}%`
          : '—';
      const switched = typeof totals.switchedCount === 'number' ? totals.switchedCount : 0;
      const directFailed =
        typeof totals.directFailedCount === 'number' ? totals.directFailedCount : 0;
      const totalBytes = typeof totals.totalBytes === 'number' ? totals.totalBytes : 0;
      const rateTone =
        typeof totals.successRatePct !== 'number'
          ? ''
          : totals.successRatePct >= 95
            ? 'ok'
            : totals.successRatePct >= 80
              ? 'warn'
              : 'error';

      return `
        <div class="ops-net-stat">
          <span class="ops-net-stat-label">请求总数</span>
          <strong class="ops-mono">${esc(totalEvents)}</strong>
        </div>
        <div class="ops-net-stat">
          <span class="ops-net-stat-label">成功率</span>
          <strong class="ops-mono" data-tone="${esc(rateTone)}">${esc(rate)}</strong>
        </div>
        <div class="ops-net-stat">
          <span class="ops-net-stat-label">切换隧道</span>
          <strong class="ops-mono" data-tone="${switched > 0 ? 'warn' : ''}">${esc(switched)}</strong>
        </div>
        <div class="ops-net-stat">
          <span class="ops-net-stat-label">直连失败</span>
          <strong class="ops-mono" data-tone="${directFailed > 0 ? 'error' : ''}">${esc(directFailed)}</strong>
        </div>
        <div class="ops-net-stat">
          <span class="ops-net-stat-label">累计流量</span>
          <strong class="ops-mono">${esc(Fmt.formatBytes(totalBytes))}</strong>
        </div>
      `;
    }

    /**
     * Render either the Host x Route summary table or the detailed events table.
     * @param {any} data
     * @param {'summary' | 'events'} viewMode
     * @param {any} Fmt
     * @param {(v: any) => string} esc
     */
    function renderNetworkTableHtml(data, viewMode, Fmt, esc) {
      if (!data || !data.exists) {
        return '<div class="ops-empty">暂未找到网络路由日志（network-route.jsonl），产生出站请求后自动生成。</div>';
      }

      if (viewMode === 'events') {
        const events = Array.isArray(data.events) ? data.events : [];
        if (!events.length) {
          return '<div class="ops-empty">当前筛选条件下暂无出站网络请求明细。</div>';
        }
        const refTs = events[0] && (events[0].atUtc || events[0].atBjt);
        const tzLabel = Fmt.getTimeZoneLabel({ date: refTs });
        const rows = events
          .map((ev) => {
            const tsIso = ev.atUtc || ev.atBjt;
            const tsText = tsIso ? Fmt.formatLocal(tsIso) : '—';
            const routeInfo = describeRoute(ev.finalRoute);
            const outcomeInfo = describeOutcome(ev.outcome);
            const durText =
              typeof ev.durationSec === 'number' && Number.isFinite(ev.durationSec)
                ? Fmt.formatDuration(ev.durationSec)
                : '—';
            const bytesText =
              typeof ev.bytes === 'number' && Number.isFinite(ev.bytes)
                ? Fmt.formatBytes(ev.bytes)
                : '—';
            const speedText = formatSpeed(ev.speedKBps);
            const attempts = Array.isArray(ev.attempts) ? ev.attempts : [];
            const hasDetail =
              attempts.length > 0 || Boolean(ev.error) || Boolean(ev.switchedToTunnel);

            const attemptItems = attempts
              .map((att, idx) => {
                const aRoute = describeRoute(att.route);
                const aStatus =
                  att.httpStatus !== null && att.httpStatus !== undefined
                    ? `HTTP ${att.httpStatus}`
                    : att.outcome || '—';
                const aDur =
                  typeof att.durationSec === 'number' ? Fmt.formatDuration(att.durationSec) : '—';
                const aErr = att.error ? ` · ${att.error}` : '';
                return `<li><span class="ops-mono">#${idx + 1}</span> ${badge(aRoute.label, aRoute.tone, esc)} <span class="ops-mono">${esc(aStatus)}</span> · <span class="ops-mono">${esc(aDur)}</span>${esc(aErr)}</li>`;
              })
              .join('');

            const detailHtml = hasDetail
              ? `<details class="ops-run-details">
                  <summary>${ev.switchedToTunnel ? '已切隧道 · 详情' : '查看详情'}</summary>
                  ${attempts.length ? `<ul class="ops-attempt-list">${attemptItems}</ul>` : ''}
                  ${ev.error ? `<div class="ops-run-error">${esc(ev.error)}</div>` : ''}
                </details>`
              : '<span class="ops-muted">—</span>';

            return `
              <tr>
                <td class="ops-mono">${esc(tsText)}</td>
                <td class="ops-mono">${esc(ev.module || '—')}</td>
                <td class="ops-mono">${esc(ev.host || '—')}</td>
                <td>${badge(routeInfo.label, routeInfo.tone, esc)}${ev.switchedToTunnel ? ' <span class="ops-muted" title="重试期间切换至隧道">⇄</span>' : ''}</td>
                <td>${badge(outcomeInfo.label, outcomeInfo.tone, esc)}${ev.httpStatus ? ` <span class="ops-muted ops-mono">${esc(ev.httpStatus)}</span>` : ''}</td>
                <td class="ops-num ops-mono">${esc(durText)}</td>
                <td class="ops-num ops-mono">${esc(bytesText)}</td>
                <td class="ops-num ops-mono">${esc(speedText)}</td>
                <td>${detailHtml}</td>
              </tr>`;
          })
          .join('');

        return `
          <div class="ops-table-wrap">
            <table class="ops-table">
              <thead>
                <tr>
                  <th>时间 (${esc(tzLabel)})</th>
                  <th>模块</th>
                  <th>Host</th>
                  <th>路由</th>
                  <th>结果</th>
                  <th class="ops-num">耗时</th>
                  <th class="ops-num">流量</th>
                  <th class="ops-num">均速</th>
                  <th>尝试明细</th>
                </tr>
              </thead>
              <tbody>${rows}</tbody>
            </table>
          </div>
        `;
      }

      const byRoute = Array.isArray(data.byRoute) ? data.byRoute : [];
      if (!byRoute.length) {
        return '<div class="ops-empty">当前时间窗及筛选条件下暂无网络路由统计。</div>';
      }
      const rows = byRoute
        .map((r) => {
          const routeInfo = describeRoute(r.route);
          const rate =
            typeof r.successRatePct === 'number' && Number.isFinite(r.successRatePct)
              ? `${r.successRatePct.toFixed(1)}%`
              : '—';
          const p50 =
            typeof r.p50Sec === 'number' && Number.isFinite(r.p50Sec)
              ? Fmt.formatDuration(r.p50Sec)
              : '—';
          const p95 =
            typeof r.p95Sec === 'number' && Number.isFinite(r.p95Sec)
              ? Fmt.formatDuration(r.p95Sec)
              : '—';
          return `
            <tr>
              <td class="ops-mono">${esc(r.host || '—')}</td>
              <td>${badge(routeInfo.label, routeInfo.tone, esc)}</td>
              <td class="ops-num ops-mono">${esc(r.count ?? 0)}</td>
              <td class="ops-num ops-mono">${esc(rate)}</td>
              <td class="ops-num ops-mono">${esc(r.failed ?? 0)}</td>
              <td class="ops-num ops-mono">${esc(r.switchedToTunnel ?? 0)}</td>
              <td class="ops-num ops-mono">${esc(p50)}</td>
              <td class="ops-num ops-mono">${esc(p95)}</td>
              <td class="ops-num ops-mono">${esc(Fmt.formatBytes(r.totalBytes))}</td>
              <td class="ops-num ops-mono">${esc(formatSpeed(r.avgKBps))}</td>
            </tr>`;
        })
        .join('');

      return `
        <div class="ops-table-wrap">
          <table class="ops-table">
            <thead>
              <tr>
                <th>Host</th>
                <th>路由</th>
                <th class="ops-num">次数</th>
                <th class="ops-num">成功率</th>
                <th class="ops-num">失败</th>
                <th class="ops-num">切隧道</th>
                <th class="ops-num">P50</th>
                <th class="ops-num">P95</th>
                <th class="ops-num">流量</th>
                <th class="ops-num">均速</th>
              </tr>
            </thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      `;
    }

    const api = {
      describeRoute,
      describeOutcome,
      describeActiveJobState,
      formatSpeed,
      describeTunnelPolicy,
      renderActiveJobHtml,
      renderNetworkSummaryBarHtml,
      renderNetworkTableHtml,
    };
    root.JFFLOpsNetwork = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
  }
)(typeof globalThis !== 'undefined' ? globalThis : this);
